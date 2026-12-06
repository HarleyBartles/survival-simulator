from importlib.util import find_spec
import json
from random import Random


def _travel_api():
    assert find_spec('simulation.domain.v2.travel') is not None, 'Timed travel rules are missing'
    from simulation.domain.v2.scenario import generate_scenario_v2
    from simulation.domain.v2.travel import advance_v2, start_leg
    return generate_scenario_v2, start_leg, advance_v2


def test_bedroom_traveller_stays_at_origin_until_the_recorded_arrival():
    generate_scenario_v2, start_leg, advance_v2 = _travel_api()
    state = generate_scenario_v2(17)
    person_id = 'person_1'
    state, started = start_leg(state, person_id, 'corridor_1', 'normal', Random(1))
    json.dumps(state)

    before, early = advance_v2(state, 19, Random(2))
    arrived, events = advance_v2(before, 20, Random(2))

    assert before['people'][person_id]['location'] == 'bedroom_1'
    assert before['people'][person_id]['activity']['ends_at'] == 20
    assert not any(event['kind'] == 'travel_arrived' for event in early)
    assert arrived['people'][person_id]['location'] == 'corridor_1'
    assert [event['kind'] for event in events] == ['travel_arrived']
    assert started[0]['data']['origin'] == 'bedroom_1'
    assert events[0]['moment'] == 20


def test_multi_connection_journey_occupies_corridors_and_stairs_without_decisions():
    generate_scenario_v2, start_leg, advance_v2 = _travel_api()
    state = generate_scenario_v2(17)
    state, _ = start_leg(state, 'person_1', 'lobby', 'normal', Random(1))

    at_corridor, first_events = advance_v2(state, 20, Random(2))
    at_stairs, second_events = advance_v2(at_corridor, 80, Random(2))
    at_lobby, last_events = advance_v2(at_stairs, 125, Random(2))

    assert at_corridor['people']['person_1']['location'] == 'corridor_1'
    assert at_corridor['people']['person_1']['activity']['destination'] == 'stairs'
    assert at_stairs['people']['person_1']['location'] == 'stairs'
    assert at_lobby['people']['person_1']['location'] == 'lobby'
    assert at_lobby['people']['person_1']['activity'] is None
    assert [event['kind'] for event in first_events].count('travel_arrived') == 1
    assert [event['kind'] for event in second_events].count('travel_arrived') == 1
    assert [event['kind'] for event in last_events].count('travel_arrived') == 1
    assert all(event['kind'] != 'decision_requested' for event in first_events + second_events + last_events)


def test_travel_time_uses_saved_pace_injury_and_fatigue_percentages():
    generate_scenario_v2, start_leg, _ = _travel_api()
    state = generate_scenario_v2(17)
    state['people']['person_1']['needs']['fatigue'] = 100
    state['people']['person_1']['health'] = 'injured'

    state, _ = start_leg(state, 'person_1', 'corridor_1', 'hurry', Random(1))

    assert state['people']['person_1']['activity']['ends_at'] == 51


def test_injury_during_a_leg_reschedules_only_the_remaining_travel_time():
    generate_scenario_v2, start_leg, advance_v2 = _travel_api()
    state = generate_scenario_v2(17)
    state, _ = start_leg(state, 'person_1', 'corridor_1', 'normal', Random(1))
    state, _ = advance_v2(state, 10, Random(2))
    state['people']['person_1']['health'] = 'injured'

    rescheduled, events = advance_v2(state, 10, Random(2))

    assert rescheduled['people']['person_1']['activity']['ends_at'] == 25
    assert [event['kind'] for event in events] == ['travel_rescheduled']
    assert events[0]['data']['remaining_seconds'] == 15


def test_turning_at_the_arrival_second_observes_origin_and_cancels_the_leg():
    generate_scenario_v2, start_leg, advance_v2 = _travel_api()
    state = generate_scenario_v2(17)
    person = state['people']['person_1']
    person['infection'] = {'status': 'bitten', 'turn_at': 20}
    state['scheduled_events'] = [{'time': 20, 'kind': 'turn', 'person_id': person['id']}]
    state, _ = start_leg(state, person['id'], 'corridor_1', 'normal', Random(1))

    after, events = advance_v2(state, 20, Random(2))

    assert events[0]['kind'] == 'turned'
    assert events[0]['location'] == 'bedroom_1'
    assert after['people'][person['id']]['location'] == 'bedroom_1'
    assert after['people'][person['id']]['activity']['status'] == 'cancelled'
    assert not any(event['kind'] == 'travel_arrived' for event in events)


def test_blocked_edge_records_obstruction_without_revealing_it_before_arrival():
    generate_scenario_v2, start_leg, advance_v2 = _travel_api()
    state = generate_scenario_v2(17)
    state['doors']['door_1']['barricaded'] = True
    state, _ = start_leg(state, 'person_1', 'corridor_1', 'normal', Random(1))

    before, early = advance_v2(state, 19, Random(2))
    after, events = advance_v2(before, 20, Random(2))

    assert not any(event['kind'] == 'travel_interrupted' for event in early)
    assert after['people']['person_1']['location'] == 'bedroom_1'
    assert after['people']['person_1']['activity']['status'] == 'interrupted'
    assert [event['kind'] for event in events] == ['travel_interrupted']
    assert events[0]['data']['observed_obstacle'] == 'door_1'


def test_blocked_known_connection_reroutes_over_an_alternative_known_path():
    generate_scenario_v2, start_leg, advance_v2 = _travel_api()
    state = generate_scenario_v2(17)
    person = state['people']['person_81']
    person['location'] = 'lobby'
    door_id = 'door_lobby_car_park'
    state['doors'][door_id] = {'id': door_id, 'locked': True,
                               'opens_from_inside': False, 'barricaded': True}
    for edge in state['connections']:
        if {edge['from'], edge['to']} == {'lobby', 'car_park'}:
            edge['door'] = door_id
    person['known_connections'] = [
        {'from': edge['from'], 'to': edge['to']}
        for edge in state['connections']
        if edge['from'] in person['known_locations'] and edge['to'] in person['known_locations']
    ]
    state, _ = start_leg(state, person['id'], 'road', 'normal', Random(1))

    rerouted, events = advance_v2(state, 60, Random(2))
    activity = rerouted['people'][person['id']]['activity']

    assert [event['kind'] for event in events] == ['travel_interrupted', 'travel_started']
    assert events[0]['data']['observed_obstacle'] == door_id
    assert activity['status'] == 'travelling'
    assert activity['destination'] == 'restaurant'
    assert activity['origin'] == 'lobby'


def test_private_room_connection_cannot_be_used_without_role_knowledge():
    generate_scenario_v2, start_leg, _ = _travel_api()
    state = generate_scenario_v2(17)

    try:
        start_leg(state, 'person_1', 'bedroom_2', 'normal', Random(1))
    except ValueError as error:
        assert 'not known' in str(error)
    else:
        raise AssertionError('A guest should not route through a stranger’s private room')


def test_split_and_unsplit_travel_advance_preserve_rng_and_event_order():
    generate_scenario_v2, start_leg, advance_v2 = _travel_api()
    state = generate_scenario_v2(17)
    state, _ = start_leg(state, 'person_1', 'lobby', 'normal', Random(1))
    for person in state['people'].values():
        person['next_decision_at'] = 999999
    one_rng, split_rng = Random(33), Random(33)

    whole, whole_events = advance_v2(state, 125, one_rng)
    middle, first_events = advance_v2(state, 57, split_rng)
    split, later_events = advance_v2(middle, 125, split_rng)

    assert whole == split
    assert whole_events == first_events + later_events
    assert one_rng.getstate() == split_rng.getstate()
