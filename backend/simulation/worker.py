"""Lease and execute one durable decision boundary at a time."""

import json
import logging
import math
import time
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
logger = logging.getLogger(__name__)


def _timed_call(function, request):
    started = time.perf_counter()
    try:
        return function(request), time.perf_counter() - started, None
    except Exception as error:
        return None, time.perf_counter() - started, error


def _latency_summary(samples):
    if not samples:
        return {'count': 0, 'total_seconds': 0.0, 'p50_seconds': None,
                'p95_seconds': None, 'max_seconds': None}
    ordered = sorted(samples)
    return {
        'count': len(ordered),
        'total_seconds': round(sum(ordered), 6),
        'p50_seconds': round(ordered[math.ceil(len(ordered) * 0.50) - 1], 6),
        'p95_seconds': round(ordered[math.ceil(len(ordered) * 0.95) - 1], 6),
        'max_seconds': round(ordered[-1], 6),
    }


def _log_boundary_timing(run_id, moment, metrics, status):
    metrics['status'] = status
    metrics['run_id'] = str(run_id)
    metrics['moment_sequence'] = moment.sequence if moment else None
    logger.info('simulation_boundary_timing %s', json.dumps(metrics, sort_keys=True))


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
    services.prune_terminal_runs_after_commit(run.status)


def run_once(run_id, token, client):
    if token is None:
        raise services.RunStateError('No worker lease')
    started = time.perf_counter()
    moment = None
    status = 'failed'
    metrics = {'configured_provider_concurrency': MAX_PROVIDER_CONCURRENCY,
               'lease_renewal_seconds': 0.0, 'choice_wave_elapsed_seconds': 0.0,
               'choice_provider_wave_count': 0, 'choice_largest_wave_size': 0,
               'choice_attempt_count': 0, 'choice_retry_count': 0,
               'choice_response_persistence_seconds': 0.0,
               'relationship_wave_elapsed_seconds': 0.0, 'relationship_provider_wave_count': 0,
               'relationship_largest_wave_size': 0,
               'relationship_attempt_count': 0, 'relationship_retry_count': 0,
               'relationship_response_persistence_seconds': 0.0,
               'provisional_evolution_seconds': 0.0, 'relationship_request_build_seconds': 0.0,
               'commit_seconds': 0.0}
    choice_latencies, relationship_latencies = [], []
    try:
        phase_started = time.perf_counter()
        renew_lease(run_id, token)
        metrics['lease_renewal_seconds'] += time.perf_counter() - phase_started
        phase_started = time.perf_counter()
        moment = services.prepare_moment(run_id)
        metrics['prepare_moment_seconds'] = time.perf_counter() - phase_started
        phase_started = time.perf_counter()
        decisions = list(Decision.objects.filter(moment=moment, answer__isnull=True).order_by('request_id'))
        metrics['choice_request_count'] = len(decisions)
        metrics['load_choice_requests_seconds'] = time.perf_counter() - phase_started
        failure = None
        for offset in range(0, len(decisions), MAX_PROVIDER_CONCURRENCY):
            batch = decisions[offset:offset + MAX_PROVIDER_CONCURRENCY]
            metrics['choice_provider_wave_count'] += 1
            metrics['choice_largest_wave_size'] = max(metrics['choice_largest_wave_size'], len(batch))
            wave_started = time.perf_counter()
            with ThreadPoolExecutor(max_workers=len(batch)) as pool:
                futures = {pool.submit(_timed_call, client.decide, decision.request): decision
                           for decision in batch}
                for future in as_completed(futures):
                    decision = futures[future]
                    answer, latency, error = future.result()
                    choice_latencies.append(latency)
                    attempts = (getattr(error, 'attempts', 0) if error is not None
                                else (answer.get('evidence', {}).get('attempts', 1)
                                      if isinstance(answer, dict) else 1))
                    metrics['choice_attempt_count'] += attempts
                    metrics['choice_retry_count'] += max(0, attempts - 1)
                    persist_started = time.perf_counter()
                    lease_started = time.perf_counter()
                    renew_lease(run_id, token)
                    metrics['lease_renewal_seconds'] += time.perf_counter() - lease_started
                    try:
                        if error is not None:
                            raise error
                        services.record_answer(run_id, answer, lease_token=token)
                    except (JevError, services.InvalidAnswer) as error:
                        failure = failure or (decision.request_id, error)
                    finally:
                        metrics['choice_response_persistence_seconds'] += (
                            time.perf_counter() - persist_started)
            metrics['choice_wave_elapsed_seconds'] += time.perf_counter() - wave_started
            if failure:
                break
        metrics['choice_call_latency'] = _latency_summary(choice_latencies)
        if failure:
            request_id, error = failure
            fail_decision(run_id, token, request_id, error)
            status = 'decision_failed'
            return
        phase_started = time.perf_counter()
        renew_lease(run_id, token)
        metrics['lease_renewal_seconds'] += time.perf_counter() - phase_started
        phase_started = time.perf_counter()
        all_decisions = list(Decision.objects.filter(moment=moment).order_by('request_id'))
        provisional_state, event_delta = services.evolve_owned_moment(moment.snapshot, all_decisions)
        metrics['provisional_evolution_seconds'] = time.perf_counter() - phase_started
        phase_started = time.perf_counter()
        update_requests = build_relationship_update_requests(
            moment.snapshot, provisional_state, all_decisions, event_delta)
        del provisional_state, event_delta
        metrics['relationship_request_build_seconds'] = time.perf_counter() - phase_started
        metrics['relationship_request_count'] = len(update_requests)
        for offset in range(0, len(update_requests), MAX_PROVIDER_CONCURRENCY):
            batch = update_requests[offset:offset + MAX_PROVIDER_CONCURRENCY]
            metrics['relationship_provider_wave_count'] += 1
            metrics['relationship_largest_wave_size'] = max(
                metrics['relationship_largest_wave_size'], len(batch))
            wave_started = time.perf_counter()
            with ThreadPoolExecutor(max_workers=len(batch)) as pool:
                futures = {}
                updater = getattr(client, 'update_relationship_importance', None)
                for request in batch:
                    if callable(updater):
                        futures[pool.submit(_timed_call, updater, request)] = request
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
                    evidence, latency, error = future.result()
                    relationship_latencies.append(latency)
                    attempts = (getattr(error, 'attempts', 0) if error is not None
                                else (evidence.get('attempts', 1) if isinstance(evidence, dict) else 1))
                    metrics['relationship_attempt_count'] += attempts
                    metrics['relationship_retry_count'] += max(0, attempts - 1)
                    persist_started = time.perf_counter()
                    lease_started = time.perf_counter()
                    renew_lease(run_id, token)
                    metrics['lease_renewal_seconds'] += time.perf_counter() - lease_started
                    try:
                        if error is not None:
                            raise error
                    except Exception as error:
                        evidence = {'status': 'failed', 'request_id': request['id'],
                                    'code': getattr(error, 'code', 'auxiliary_update_error'),
                                    'message': str(error), 'attempts': getattr(error, 'attempts', 0),
                                    'requested_edges': request['edges'],
                                    'source_event_ids': request['source_event_ids']}
                    services.record_relationship_importance_update(
                        run_id, request['decision_request_id'], evidence, lease_token=token)
                    metrics['relationship_response_persistence_seconds'] += (
                        time.perf_counter() - persist_started)
            metrics['relationship_wave_elapsed_seconds'] += time.perf_counter() - wave_started
        metrics['relationship_call_latency'] = _latency_summary(relationship_latencies)
        phase_started = time.perf_counter()
        renew_lease(run_id, token)
        metrics['lease_renewal_seconds'] += time.perf_counter() - phase_started
        phase_started = time.perf_counter()
        services.commit_moment(run_id, lease_token=token)
        metrics['commit_seconds'] = time.perf_counter() - phase_started
        status = 'committed'
    except Exception as error:
        open_moment_id = (SimulationRun.objects.get(pk=run_id).moments.filter(status='open')
                          .values_list('id', flat=True).first())
        open_moment = Moment.objects.only('expected_requests').filter(pk=open_moment_id).first()
        request_id = (open_moment.expected_requests[0]
                      if open_moment and open_moment.expected_requests else 'simulation')
        fail_decision(run_id, token, request_id, error)
        status = 'decision_failed'
    finally:
        release_lease(run_id, token)
        metrics['total_seconds'] = round(time.perf_counter() - started, 6)
        for key, value in list(metrics.items()):
            if key.endswith('_seconds') and isinstance(value, (int, float)):
                metrics[key] = round(value, 6)
        _log_boundary_timing(run_id, moment, metrics, status)
