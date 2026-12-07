"""Lease and execute one durable decision boundary at a time."""

import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import services
from .domain.versions import functions_for_version
from .jev import JevError
from .models import Decision, Moment, SimulationRun

# Covers the bounded provider retry window for grouped, staged Jev choices.
LEASE_SECONDS = 360
MAX_PROVIDER_CONCURRENCY = 8


def build_relationship_update_requests(snapshot, resolved_state, decisions, events):
    """Resolve the correct relationship updater from the snapshot's version."""
    domain = functions_for_version(snapshot.get('version'))
    return domain['build_relationship_update_requests'](snapshot, resolved_state, decisions, events)


@transaction.atomic
def claim_run(run_id):
    run = SimulationRun.objects.select_for_update().get(pk=run_id)
    now = timezone.now()
    if run.status != 'running' or (run.lease_token and run.lease_until and run.lease_until > now):
        return None
    token = uuid.uuid4()
    run.lease_token = token
    run.lease_until = now + timedelta(seconds=LEASE_SECONDS)
    run.save(update_fields=['lease_token', 'lease_until'])
    return token


@transaction.atomic
def renew_lease(run_id, token):
    run = SimulationRun.objects.select_for_update().get(pk=run_id)
    services._assert_lease(run, token)
    run.lease_until = timezone.now() + timedelta(seconds=LEASE_SECONDS)
    run.save(update_fields=['lease_until'])


@transaction.atomic
def release_lease(run_id, token):
    run = SimulationRun.objects.select_for_update().get(pk=run_id)
    if run.lease_token == token:
        run.lease_token = None
        run.lease_until = None
        run.save(update_fields=['lease_token', 'lease_until'])


@transaction.atomic
def fail_decision(run_id, token, request_id, error):
    run = SimulationRun.objects.select_for_update().get(pk=run_id)
    services._assert_lease(run, token)
    run.status = 'stopped' if run.stop_requested else 'decision_failed'
    run.stop_requested = False
    code = getattr(error, 'code', None)
    if code is None:
        code = 'invalid_answer' if isinstance(error, services.InvalidAnswer) else 'worker_error'
    run.error = {'request_id': request_id, 'code': code,
                 'message': str(error), 'attempts': getattr(error, 'attempts', 0)}
    run.lease_token = None
    run.lease_until = None
    run.save(update_fields=['status', 'error', 'stop_requested', 'lease_token', 'lease_until'])


def run_once(run_id, token, client):
    if token is None:
        raise services.RunStateError('No worker lease')
    renew_lease(run_id, token)
    try:
        moment = services.prepare_moment(run_id)
        decisions = list(Decision.objects.filter(moment=moment, answer__isnull=True).order_by('request_id'))
        failure = None
        for offset in range(0, len(decisions), MAX_PROVIDER_CONCURRENCY):
            batch = decisions[offset:offset + MAX_PROVIDER_CONCURRENCY]
            with ThreadPoolExecutor(max_workers=len(batch)) as pool:
                futures = {pool.submit(client.decide, decision.request): decision for decision in batch}
                for future in as_completed(futures):
                    decision = futures[future]
                    renew_lease(run_id, token)
                    try:
                        answer = future.result()
                        services.record_answer(run_id, answer, lease_token=token)
                    except (JevError, services.InvalidAnswer) as error:
                        failure = failure or (decision.request_id, error)
            if failure:
                break
        if failure:
            request_id, error = failure
            fail_decision(run_id, token, request_id, error)
            return
        renew_lease(run_id, token)
        all_decisions = list(Decision.objects.filter(moment=moment).order_by('request_id'))
        provisional_state, event_delta = services.evolve_moment(moment.snapshot, all_decisions)
        update_requests = build_relationship_update_requests(
            moment.snapshot, provisional_state, all_decisions, event_delta)
        for offset in range(0, len(update_requests), MAX_PROVIDER_CONCURRENCY):
            batch = update_requests[offset:offset + MAX_PROVIDER_CONCURRENCY]
            with ThreadPoolExecutor(max_workers=len(batch)) as pool:
                futures = {}
                updater = getattr(client, 'update_relationship_importance', None)
                for request in batch:
                    if callable(updater):
                        futures[pool.submit(updater, request)] = request
                    else:
                        services.record_relationship_importance_update(run_id,
                            request['decision_request_id'],
                            {'status': 'failed', 'request_id': request['id'],
                             'code': 'auxiliary_update_unsupported',
                             'message': 'Jev client does not support relationship updates',
                             'attempts': 0, 'requested_edges': request['edges'],
                             'source_event_ids': request['source_event_ids']}, lease_token=token)
                for future in as_completed(futures):
                    request = futures[future]
                    renew_lease(run_id, token)
                    try:
                        evidence = future.result()
                    except Exception as error:
                        evidence = {'status': 'failed', 'request_id': request['id'],
                                    'code': getattr(error, 'code', 'auxiliary_update_error'),
                                    'message': str(error), 'attempts': getattr(error, 'attempts', 0),
                                    'requested_edges': request['edges'],
                                    'source_event_ids': request['source_event_ids']}
                    services.record_relationship_importance_update(
                        run_id, request['decision_request_id'], evidence, lease_token=token)
        renew_lease(run_id, token)
        services.commit_moment(run_id, lease_token=token)
    except Exception as error:
        open_moment_id = (SimulationRun.objects.get(pk=run_id).moments.filter(status='open')
                          .values_list('id', flat=True).first())
        open_moment = Moment.objects.only('expected_requests').filter(pk=open_moment_id).first()
        request_id = (open_moment.expected_requests[0]
                      if open_moment and open_moment.expected_requests else 'simulation')
        fail_decision(run_id, token, request_id, error)
    finally:
        release_lease(run_id, token)
