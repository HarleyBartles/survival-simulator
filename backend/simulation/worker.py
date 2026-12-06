"""Lease and execute one durable decision boundary at a time."""

import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import services
from .jev import JevError
from .models import Decision, SimulationRun

LEASE_SECONDS = 180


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
    run.error = {'request_id': request_id, 'code': getattr(error, 'code', 'invalid_answer'),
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
        decisions = Decision.objects.filter(moment=moment, answer__isnull=True).order_by('request_id')
        for decision in decisions:
            renew_lease(run_id, token)
            try:
                answer = client.decide(decision.request)
                services.record_answer(run_id, answer, lease_token=token)
            except (JevError, services.InvalidAnswer) as error:
                fail_decision(run_id, token, decision.request_id, error)
                return
        renew_lease(run_id, token)
        services.commit_moment(run_id, lease_token=token)
    finally:
        release_lease(run_id, token)
