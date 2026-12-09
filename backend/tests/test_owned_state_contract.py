from copy import deepcopy
from types import SimpleNamespace

from simulation.domain.v14.intentions import available_decisions_v14
from simulation.domain.v14.scheduler import prepare_decisions_v14
from simulation.domain.v14.scenario import generate_scenario_v14
from simulation.domain.v14.simulation import evolve_moment_v14
from simulation.domain.ownership import OwnedSimulationState


def _meal_competition(seed=61308):
    state = generate_scenario_v14(seed)
    decisions = []
    for person_id in ('person_1', 'person_2'):
        person = state['people'][person_id]
        person['location'] = 'restaurant'
        person['needs']['hunger'] = 500
        person['next_decision_at'] = state['time']
        meal = next(option for option in available_decisions_v14(state, person_id)
                    if option.get('offering_id') == 'restaurant_meal')
        decisions.append(SimpleNamespace(
            request_id=f"{state['time']}:{person_id}",
            request={'person_id': person_id}, answer={'option_id': meal['id']}))
    state['resources']['food'] = 1
    return state, decisions


def test_domain_evolution_does_not_mutate_its_frozen_input():
    state, decisions = _meal_competition()
    frozen = deepcopy(state)

    evolve_moment_v14(state, decisions)

    assert state == frozen


def test_shared_resource_conflict_is_independent_of_answer_arrival_order():
    state, decisions = _meal_competition(seed=89)

    first_state, first_events = evolve_moment_v14(deepcopy(state), decisions)
    reverse_state, reverse_events = evolve_moment_v14(deepcopy(state), list(reversed(decisions)))
    owned_state, owned_events = evolve_moment_v14(OwnedSimulationState.from_snapshot(state), decisions)
    owned_reverse, owned_reverse_events = evolve_moment_v14(
        OwnedSimulationState.from_snapshot(state), list(reversed(decisions)))

    assert reverse_state == first_state
    assert reverse_events == first_events
    assert owned_state == first_state
    assert owned_events == first_events
    assert owned_reverse == first_state
    assert owned_reverse_events == first_events
    assert first_state['resources']['food'] == 0
    assert (first_state['people']['person_1']['activity'] or {}).get('kind') == 'offering'
    assert first_state['people']['person_2']['needs']['hunger'] == 500


def test_owned_transitions_match_snapshot_when_advancing_time():
    state = generate_scenario_v14(61308)
    for person in state['people'].values():
        person['hidden'] = True
        person['next_decision_at'] = 100000
        person['pending_observations'] = []
    person = state['people']['person_1']
    person.update({'hidden': False, 'location': 'restaurant', 'next_decision_at': state['time']})
    person['needs']['hunger'] = 500
    meal = next(option for option in available_decisions_v14(state, person['id'])
                if option.get('offering_id') == 'restaurant_meal')
    decisions = [SimpleNamespace(request_id='0:person_1', request={'person_id': 'person_1'},
                                 answer={'option_id': meal['id']})]

    snapshot_result, snapshot_events = evolve_moment_v14(deepcopy(state), decisions)
    owned_result, owned_events = evolve_moment_v14(OwnedSimulationState.from_snapshot(state), decisions)

    assert owned_result == snapshot_result
    assert owned_events == snapshot_events
    assert snapshot_result['time'] == 1800
    assert snapshot_result['same_time_boundary_count'] == 0


def test_two_run_owners_from_one_nested_starting_state_are_isolated():
    source = generate_scenario_v14(441)
    first = OwnedSimulationState.from_snapshot(source)
    second = OwnedSimulationState.from_snapshot(source)
    first['people']['person_1']['needs']['hunger'] = 999
    first['people']['person_1']['history'].append({'kind': 'only_first_run'})

    assert second['people']['person_1']['needs']['hunger'] == source['people']['person_1']['needs']['hunger']
    assert second['people']['person_1']['history'] == source['people']['person_1']['history']
    assert source['people']['person_1']['needs']['hunger'] != 999
    assert all(item.get('kind') != 'only_first_run'
               for item in source['people']['person_1']['history'])


def test_prepared_decision_packets_remain_detached_from_later_world_changes():
    state = generate_scenario_v14(61308)
    state['people']['person_1']['known_person_locations']['person_2'] = {
        'location': 'lobby', 'observed_at': state['time'], 'source_id': 'known-before-boundary'}
    requests = prepare_decisions_v14(state)
    packet = deepcopy(requests[0])
    person_id = packet['person_id']
    location_id = packet['context']['location']['id']

    state['people'][person_id]['needs']['hunger'] = -999
    state['people'][person_id]['known_person_locations']['person_2']['location'] = 'road'
    state['locations'][location_id].setdefault('amenities', []).clear()
    state['people'][person_id]['history'].append({'kind': 'later_world_event'})

    assert requests[0] == packet
