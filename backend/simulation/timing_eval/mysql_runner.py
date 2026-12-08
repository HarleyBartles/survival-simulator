"""Opt-in execution through the evaluator's MySQL-backed due-work index."""

from copy import deepcopy
import tracemalloc
from uuid import uuid4
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

from simulation.domain.v4 import rules as rules_v4
from simulation.domain.v13.scheduler import prepare_decisions_v13
from simulation.domain.v13.simulation import evolve_moment_v13

from .runner import _outcomes
from .scenarios import build_calm_hotel_scenario
from .mysql_state import MySqlStateStore, _loads


_HANDLER_BY_PHASE = {
    'task': 'handle_due_task',
    'need': 'handle_need_threshold',
    'activity': 'handle_activity_completion',
    'world': 'resolve_world_event',
    'post_world': 'run_post_world_work',
    'observation': 'resolve_observation',
    'decision': 'request_person_decision',
}


def run_mysql_scenario(initial_state, connection, *, run_id, decision_policy,
                       horizon_seconds, interrupt_after=None, checkpoint_interval=5,
                       stop_after_commits=None, event_stream_enabled=False,
                       lease_owner='timing-evaluator', lease_token=None):
    """Run the existing rules while MySQL owns current state and due-work dispatch.

    `interrupt_after` can be `freeze` or `answers` to exercise restart recovery.
    The rules engine remains the event handler; this adapter dispatches the SQL
    due-time group into its established same-time phase pipeline.
    """
    if not callable(decision_policy):
        raise TypeError('decision_policy must be callable')
    if not isinstance(horizon_seconds, int) or isinstance(horizon_seconds, bool) or horizon_seconds <= 0:
        raise ValueError('The evaluation horizon must be a positive integer')

    lease_token = lease_token or uuid4().hex
    store = MySqlStateStore(connection, run_id, lease_owner=lease_owner,
                            lease_token=lease_token,
                            event_stream_enabled=event_stream_enabled)
    store.ensure_schema()
    if not store.run_exists():
        initial = deepcopy(initial_state)
        initial['configuration']['duration_seconds'] = horizon_seconds
        store.initialize(initial)
    else:
        store.acquire_run_lease()

    dispatches = []
    store.dispatches = dispatches
    started = perf_counter()
    tracemalloc.start()
    interrupted = False
    committed_this_call = 0
    while True:
        state = store.load_state()
        if state['time'] >= horizon_seconds:
            break
        expected_version = store.entity_version
        boundary = store.open_boundary()
        prepared_state = deepcopy(state)
        requests = prepare_decisions_v13(prepared_state)
        reasons = {request['person_id']: list(
            prepared_state['people'][request['person_id']].get('decision_reasons', []))
                   for request in requests}

        if boundary is None:
            sequence = store.next_boundary_sequence()
            store.freeze_boundary(sequence, expected_version, state['time'], requests, reasons)
            boundary = store.open_boundary()
            if interrupt_after == 'freeze':
                interrupted = True
                break
        else:
            sequence = boundary['sequence_no']
            if boundary['run_version'] != expected_version or boundary['sim_time'] != state['time']:
                raise RuntimeError('Frozen MySQL decision batch belongs to a stale boundary')
            frozen_requests = [_loads(row['request_json']) for row in boundary['decisions']]
            if frozen_requests != requests:
                raise RuntimeError('Rebuilt decision packets differ from the frozen batch')

        frozen = boundary['decisions']
        saved_answers = {row['person_id']: (_loads(row['answer_json']) if row['answer_json'] else None)
                         for row in frozen}
        for request in requests:
            person_id = request['person_id']
            if saved_answers.get(person_id) is not None:
                continue
            if connection.server_status & 1:
                raise RuntimeError('A database transaction is open during decision evaluation')
            try:
                option_id = decision_policy(request)
            except Exception:
                tracemalloc.stop()
                raise
            if not any(option['id'] == option_id for option in request['options']):
                raise ValueError(f'Script selected an unoffered option for {person_id}: {option_id}')
            answer = {'option_id': option_id}
            store.save_answers(sequence, {person_id: answer})
            saved_answers[person_id] = answer
        if not frozen:
            store.save_answers(sequence, {})
        if interrupt_after == 'answers':
            interrupted = True
            break

        answered_rows = store.open_boundary()['decisions']
        answers = [SimpleNamespace(
            request_id=f"{state['time']}:{row['person_id']}",
            request={'person_id': row['person_id']},
            answer=_loads(row['answer_json']),
        ) for row in answered_rows]

        original_next_boundary = rules_v4.next_boundary

        def mysql_next_boundary(candidate_state):
            due_time = store.begin_sql_dispatch(sequence, expected_version, candidate_state)
            work_rows = store._execute(
                "SELECT work_id, due_at, phase, kind, subject_id, causal_id, status FROM timing_eval_work_queue WHERE run_id=%s AND boundary_sequence=%s ORDER BY phase_rank, sequence_no, work_id",
                (store.run_id, sequence), fetch=True)
            dispatches.append({
                'boundary_sequence': sequence, 'due_time': due_time,
                'groups': [{'phase': phase, 'handler': _HANDLER_BY_PHASE[phase],
                            'work_ids': [row['work_id'] for row in work_rows
                                         if row['phase'] == phase]}
                           for phase in dict.fromkeys(row['phase'] for row in work_rows)],
                'work_items': work_rows,
            })
            return due_time

        try:
            with patch.object(rules_v4, 'next_boundary', mysql_next_boundary):
                after_state, events = evolve_moment_v13(prepared_state, answers)
            store.commit_boundary(sequence, expected_version, state, after_state, events,
                                  checkpoint_interval=checkpoint_interval)
            committed_this_call += 1
            if stop_after_commits is not None and committed_this_call >= stop_after_commits:
                interrupted = True
                break
        except Exception:
            store.rollback_dispatch()
            raise

    peak_memory = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    final_state = store.load_state()
    decisions = store.load_decisions()
    events = store.load_events()
    metrics = dict(store.metrics)
    return {
        'run_id': store.run_id, 'interrupted': interrupted,
        'simulated_seconds': final_state['time'],
        'boundary_count': store._execute(
            "SELECT COUNT(*) AS n FROM timing_eval_boundary WHERE run_id=%s AND status='committed'",
            (store.run_id,), fetch=True)[0]['n'],
        'decisions': [{'time': row['request_json']['moment'],
                       'person_id': row['person_id'],
                       'option_id': row['answer_json']['option_id']}
                      for row in decisions],
        'events': events,
        'outcomes': _outcomes(final_state),
        'final_random_state': final_state['random_state'],
        'wall_seconds': perf_counter() - started,
        'peak_python_memory_bytes': peak_memory,
        'mysql': metrics,
        'work_dispatches': dispatches,
        'explain': store.explain_paths(final_state['time']),
    }
