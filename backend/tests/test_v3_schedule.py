import json

from simulation.domain.v3.schedule import next_boundary, schedule_event


def test_event_schedule_serializes_and_returns_earliest_stable_boundary():
    state = {'time': 10, 'configuration': {'duration_seconds': 1000}, 'schedule': [],
             'schedule_sequence': 0}

    schedule_event(state, 40, 'activity_end', 'person_2', {'activity_id': 'a2'})
    schedule_event(state, 25, 'turn', 'person_1', {})
    schedule_event(state, 25, 'arrival', 'person_3', {'activity_id': 'a3'})

    restored = json.loads(json.dumps(state))
    assert next_boundary(restored) == 25
    assert [event['kind'] for event in sorted(restored['schedule'], key=lambda event: (event['time'], event['id']))] == [
        'turn', 'arrival', 'activity_end']


def test_empty_event_schedule_advances_to_scenario_end():
    assert next_boundary({'time': 10, 'configuration': {'duration_seconds': 1000}, 'schedule': []}) == 1000


def test_cancelled_activity_event_is_ignored_even_after_checkpoint_restore():
    state = {'time': 10, 'configuration': {'duration_seconds': 1000, 'fatal_hunger': 1000,
             'fatal_thirst': 1000}, 'schedule': [],
             'schedule_sequence': 0,
             'people': {'person_1': {'activity': {'id': 'new-activity', 'status': 'active'},
                                     'escaped': False, 'health': 'healthy',
                                     'infection': {'status': 'uninfected'},
                                     'needs': {'hunger': 0, 'thirst': 0, 'fatigue': 0}}}}
    schedule_event(state, 20, 'activity_end', 'person_1', {'activity_id': 'old-activity'})

    assert next_boundary(json.loads(json.dumps(state))) == 1000


def test_quiet_need_accrual_stops_at_exact_urgent_threshold():
    state = {'time': 0, 'configuration': {'duration_seconds': 100_000,
             'urgent_need_thresholds': {'hunger': 500}, 'fatal_hunger': 1000, 'fatal_thirst': 1000}, 'schedule': [],
             'people': {'person_1': {'escaped': False, 'health': 'healthy',
                 'infection': {'status': 'uninfected'}, 'needs': {'hunger': 490, 'thirst': 0, 'fatigue': 0},
                 'need_elapsed': 0}}}

    assert next_boundary(state) == 3600


def test_unfired_world_event_keeps_its_identifier_across_an_advance():
    from random import Random

    from simulation.domain.v3.scenario import generate_scenario_v3
    from simulation.domain.v3.travel import advance_v3

    state = generate_scenario_v3(41)
    event_id = next(item['id'] for item in state['schedule'] if item['kind'] == 'turn')
    turn_at = next(item['time'] for item in state['schedule'] if item['id'] == event_id)

    after, _ = advance_v3(state, 1, Random(1))

    assert {'id': event_id, 'time': turn_at, 'kind': 'turn', 'subject': 'person_1', 'payload': {}} in after['schedule']
