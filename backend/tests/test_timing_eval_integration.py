import json
import hashlib
import os
import uuid

import pytest
from django.core.management import call_command

from simulation.timing_eval.mysql_state import MySqlStateStore
from simulation.timing_eval.mysql_runner import run_mysql_scenario
from simulation.timing_eval.policies import calm_hotel_choice
from simulation.timing_eval.runner import run_scenario
from simulation.timing_eval.scenarios import build_calm_hotel_scenario


def _stable_digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


@pytest.mark.integration
def test_two_hour_timing_evaluation_writes_external_measurements(tmp_path):
    output_dir = tmp_path / 'timing-evaluation'

    call_command('evaluate_timing_models', '--seed', '61308', '--horizon-seconds', '7200',
                 '--repeats', '1', '--model', 'event_driven', '--output-dir', str(output_dir))

    calm_rows = [json.loads(line) for line in (output_dir / 'runs.jsonl').read_text().splitlines()]
    encounter_rows = [json.loads(line) for line in
                      (output_dir / 'comparisons.jsonl').read_text().splitlines()]
    boundary_profiles = [json.loads(line) for line in
                         (output_dir / 'boundary_profiles.jsonl').read_text().splitlines()]
    summary = json.loads((output_dir / 'summary.json').read_text())

    assert len(calm_rows) == 1
    assert calm_rows[0]['simulated_seconds'] == 7200
    assert calm_rows[0]['scripted_choice_count_jev_equivalent'] > 0
    assert len(calm_rows[0]['outcomes']['people']) == 100
    assert calm_rows[0]['boundary_gap_distribution']['boundary_count'] > 0
    assert calm_rows[0]['decision_batch_distribution']['total_decisions'] == calm_rows[0]['scripted_choice_count_jev_equivalent']
    assert boundary_profiles[0]['boundaries']
    assert len(encounter_rows) == 7
    assert summary['seed'] == 61308
    assert summary['horizon_seconds'] == 7200
    assert 'database disk usage' in ' '.join(summary['measurement_limits'])


@pytest.mark.integration
def test_mysql_entity_store_round_trips_independently_addressable_state():
    pymysql = pytest.importorskip('pymysql')
    host = os.environ.get('TIMING_EVAL_MYSQL_HOST')
    if not host:
        pytest.skip('Set TIMING_EVAL_MYSQL_HOST to an isolated disposable MySQL service')
    connection = pymysql.connect(
        host=host, port=int(os.environ.get('TIMING_EVAL_MYSQL_PORT', '3306')),
        user=os.environ['TIMING_EVAL_MYSQL_USER'],
        password=os.environ['TIMING_EVAL_MYSQL_PASSWORD'],
        database=os.environ['TIMING_EVAL_MYSQL_DATABASE'], autocommit=True,
        cursorclass=pymysql.cursors.DictCursor,
    )
    run_id = f'roundtrip-{uuid.uuid4().hex}'
    try:
        state = build_calm_hotel_scenario(seed=61308, horizon_seconds=120)
        person = state['people']['person_1']
        person['relationships'] = [{'person_id': 'person_2', 'kind': 'family',
                                    'trust': 0.82, 'importance': 0.91}]
        person['pending_observations'] = [{
            'event_id': 'event-91', 'kind': 'announcement', 'time': 12,
            'location': person['location'], 'decision_relevant': True,
        }]
        person['known_room_locations'] = {
            'bedroom-1': {'room_id': 'bedroom-1', 'source_id': 'event-91',
                          'source_kind': 'observed_at_door', 'observed_at': 12}}
        person['activity'] = {'id': 'activity-1', 'kind': 'rest', 'status': 'active',
                              'started_at': 5, 'ends_at': 55, 'target': person['location']}
        state['schedule'] = [{
            'id': 'event-000000000123', 'time': 55, 'kind': 'activity_end',
            'subject': 'person_1', 'payload': {'activity_id': 'activity-1'},
        }]
        state['work_tasks'] = {'task-1': {
            'id': 'task-1', 'status': 'scheduled', 'owner_id': 'person_2',
            'due_at': 60, 'review_at': None, 'progress_seconds': 0,
            'room_id': 'bedroom-1', 'source': {'event_id': 'event-91'},
        }}

        store = MySqlStateStore(connection, run_id, event_stream_enabled=True)
        store.ensure_schema()
        store.initialize(state)
        restored = store.load_state()

        assert restored == state
        replacement_owner = MySqlStateStore(
            connection, run_id, lease_owner='timing-evaluator', lease_token='replacement-worker',
            event_stream_enabled=True)
        replacement_owner.acquire_run_lease()
        with pytest.raises(RuntimeError, match='ownership/fencing token mismatch'):
            store.freeze_boundary(1, 0, state['time'], [])
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM timing_eval_person WHERE run_id=%s AND person_id=%s',
                           (run_id, 'person_1'))
        store.rebuild_entity_projections_from_stream()
        assert store.load_state() == state
        assert store.metrics['queries'] > 0
        assert store.explain_paths(12)['due_work']
    finally:
        connection.close()


@pytest.mark.integration
def test_mysql_event_loop_recovers_frozen_decisions_and_matches_json_engine():
    pymysql = pytest.importorskip('pymysql')
    host = os.environ.get('TIMING_EVAL_MYSQL_HOST')
    if not host:
        pytest.skip('Set TIMING_EVAL_MYSQL_HOST to an isolated disposable MySQL service')

    def connect():
        return pymysql.connect(
            host=host, port=int(os.environ.get('TIMING_EVAL_MYSQL_PORT', '3306')),
            user=os.environ['TIMING_EVAL_MYSQL_USER'],
            password=os.environ['TIMING_EVAL_MYSQL_PASSWORD'],
            database=os.environ['TIMING_EVAL_MYSQL_DATABASE'], autocommit=True,
            cursorclass=pymysql.cursors.DictCursor,
        )

    horizon = 90
    initial = build_calm_hotel_scenario(seed=61308, horizon_seconds=horizon)
    initial['resources']['food'] = 1
    initial_before = json.loads(json.dumps(initial))
    baseline = run_scenario(
        initial, clock_model='event_driven', step_seconds=None,
        decision_policy=calm_hotel_choice,
        horizon_seconds=horizon)
    run_id = f'recovery-{uuid.uuid4().hex}'
    first_connection = connect()
    try:
        partial = run_mysql_scenario(
            initial, first_connection, run_id=run_id,
            decision_policy=calm_hotel_choice,
            horizon_seconds=horizon, interrupt_after='freeze', checkpoint_interval=1,
            event_stream_enabled=True)
        assert partial['interrupted'] is True
    finally:
        first_connection.close()

    second_connection = connect()
    try:
        provider_attempts = []

        def fail_after_one_answer(request):
            assert second_connection.server_status & 1 == 0
            key = (request['moment'], request['person_id'])
            provider_attempts.append(key)
            if len(provider_attempts) == 2:
                raise RuntimeError('simulated decision provider failure')
            return calm_hotel_choice(request)

        with pytest.raises(RuntimeError, match='simulated decision provider failure'):
            run_mysql_scenario(
                initial, second_connection, run_id=run_id,
                decision_policy=fail_after_one_answer,
                horizon_seconds=horizon, checkpoint_interval=1,
                event_stream_enabled=True)
        assert len(provider_attempts) == 2
        frozen = MySqlStateStore(second_connection, run_id, event_stream_enabled=True).open_boundary()
        answers_by_person = {row['person_id']: row['answer_json'] for row in frozen['decisions']}
        successful_person = provider_attempts[0][1]
        assert answers_by_person[successful_person] is not None
        assert answers_by_person[provider_attempts[1][1]] is None
    finally:
        second_connection.close()

    third_connection = connect()
    try:
        recovered_attempts = []

        def retry_missing_decisions(request):
            assert third_connection.server_status & 1 == 0
            key = (request['moment'], request['person_id'])
            assert key[1] != successful_person, 'A previously saved decision was requested again'
            recovered_attempts.append(key)
            return calm_hotel_choice(request)

        saved_answers = run_mysql_scenario(
            initial, third_connection, run_id=run_id,
            decision_policy=retry_missing_decisions,
            horizon_seconds=horizon, interrupt_after='answers', checkpoint_interval=1,
            event_stream_enabled=True)
        assert saved_answers['interrupted'] is True
        assert recovered_attempts
    finally:
        third_connection.close()

    fourth_connection = connect()
    try:
        def reject_provider_replay(_request):
            raise AssertionError('The persisted decision answer was requested again')

        replayed_batch = run_mysql_scenario(
            initial, fourth_connection, run_id=run_id,
            decision_policy=reject_provider_replay,
            horizon_seconds=horizon, checkpoint_interval=1,
            stop_after_commits=1, event_stream_enabled=True)
        assert replayed_batch['interrupted'] is True
    finally:
        fourth_connection.close()

    fifth_connection = connect()
    try:
        resumed = run_mysql_scenario(
            initial, fifth_connection, run_id=run_id,
            decision_policy=calm_hotel_choice,
            horizon_seconds=horizon, checkpoint_interval=1,
            event_stream_enabled=True)

        assert resumed['simulated_seconds'] == baseline['simulated_seconds'] == horizon
        assert _stable_digest(resumed['decisions']) == _stable_digest(baseline['decisions'])
        assert _stable_digest(resumed['events']) == _stable_digest(baseline['events'])
        assert _stable_digest(resumed['outcomes']) == _stable_digest(baseline['outcomes'])
        assert _stable_digest(resumed['final_random_state']) == _stable_digest(baseline['final_random_state'])
        assert resumed['boundary_count'] == baseline['boundary_count']
        event_kinds = {event['kind'] for event in resumed['events']}
        assert {'travel_arrived', 'offering_unavailable', 'activity_interrupted'} <= event_kinds
        assert resumed['work_dispatches']
        assert any(group['handler'] == 'handle_activity_completion'
                   for dispatch in resumed['work_dispatches']
                   for group in dispatch['groups'])
        assert resumed['mysql']['transactions'] > 0
        assert resumed['peak_python_memory_bytes'] > 0
        store = MySqlStateStore(fifth_connection, run_id, event_stream_enabled=True)
        assert store.load_checkpoint(1) is not None
        assert store.explain_paths(horizon)['due_work']
        store.rebuild_entity_projections_from_stream()
        assert _stable_digest(store.load_events()) == _stable_digest(resumed['events'])
        replayed_decisions = [
            {'time': row['request_json']['moment'], 'person_id': row['person_id'],
             'option_id': row['answer_json']['option_id']}
            for row in store.load_decisions()]
        assert _stable_digest(replayed_decisions) == _stable_digest(resumed['decisions'])
        first_saved = store.load_decisions()[0]
        stream_count_before = store._execute(
            'SELECT COUNT(*) AS n FROM timing_eval_stream WHERE run_id=%s',
            (run_id,), fetch=True)[0]['n']
        store.acquire_run_lease()
        store.save_answers(first_saved['boundary_sequence'], {
            first_saved['person_id']: first_saved['answer_json']})
        stream_count_after = store._execute(
            'SELECT COUNT(*) AS n FROM timing_eval_stream WHERE run_id=%s',
            (run_id,), fetch=True)[0]['n']
        assert stream_count_after == stream_count_before
        conflicting_answer = {**first_saved['answer_json'], 'option_id': '__different__'}
        with pytest.raises(RuntimeError, match='Duplicate decision answer differs'):
            store.save_answers(first_saved['boundary_sequence'], {
                first_saved['person_id']: conflicting_answer})
        stale_owner = MySqlStateStore(
            fifth_connection, run_id, lease_owner='superseded-worker', lease_token='stale')
        with pytest.raises(RuntimeError, match='ownership/fencing token mismatch'):
            stale_owner.save_answers(first_saved['boundary_sequence'], {
                first_saved['person_id']: first_saved['answer_json']})
        final_state = store.load_state()
        final_events = store.load_events()
        with pytest.raises(RuntimeError, match='Stale decision batch'):
            store.commit_boundary(1, 0, final_state, final_state, [])
        assert _stable_digest(store.load_state()) == _stable_digest(final_state)
        assert _stable_digest(store.load_events()) == _stable_digest(final_events)
    finally:
        fifth_connection.close()
    assert initial == initial_before
