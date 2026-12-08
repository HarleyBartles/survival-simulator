from copy import deepcopy
from importlib import import_module, util
import json
import random
from types import SimpleNamespace

import pytest

from simulation.domain.v8.scenario import generate_scenario_v8


def _family_travel_api():
    module_name = 'simulation.domain.v8.family_travel'
    spec = util.find_spec(module_name)
    assert spec is not None, 'family travel request behavior is not implemented'
    return import_module(module_name)


def _v8_intentions_api():
    module_name = 'simulation.domain.v8.intentions'
    spec = util.find_spec(module_name)
    assert spec is not None, 'version-eight family travel decisions are not implemented'
    return import_module(module_name)


def _v8_perception_api():
    module_name = 'simulation.domain.v8.perception'
    assert util.find_spec(module_name) is not None, 'version-eight family travel perception is not implemented'
    return import_module(module_name)


def _v8_scheduler_api():
    module_name = 'simulation.domain.v8.scheduler'
    assert util.find_spec(module_name) is not None, 'version-eight decision packets are not implemented'
    return import_module(module_name)


def test_guardian_proposal_waits_for_child_responses_before_starting_travel():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child = state['people'][guardian['dependents'][0]]
    guardian['location'] = child['location'] = 'lobby'
    child['age'] = 10
    options = _v8_intentions_api().available_decisions_v8(state, guardian['id'])
    proposal = next(option for option in options
                    if option.get('kind') == 'family_travel_proposal'
                    and option.get('destination'))
    decision = SimpleNamespace(
        request={'person_id': guardian['id']}, request_id='family-proposal',
        answer={'option_id': proposal['id']})

    from simulation.domain.v8.simulation import evolve_moment_v8
    after, events = evolve_moment_v8(state, [decision])

    request = next(iter(after['family_travel_requests'].values()))
    assert request['status'] == 'awaiting_child_responses'
    assert after['people'][guardian['id']]['location'] == 'lobby'
    assert after['people'][guardian['id']]['activity'] is None
    assert after['people'][child['id']]['location'] == 'lobby'
    assert any(event['kind'] == 'family_travel_proposed' for event in events)


def test_child_refusal_holds_at_origin_until_guardian_explicitly_proceeds_alone():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child = state['people'][guardian['dependents'][0]]
    origin = 'bedroom_2'
    child['location'] = guardian['location'] = origin
    guardian_links = list(child['guardians'])
    child['age'] = 10
    destination = 'lobby'
    family = _family_travel_api()
    state, request = family.begin_family_travel_request(
        state, guardian['id'], destination, 'seek_food')
    stored = state['family_travel_requests'][request['id']]
    stored['selected_target'] = destination
    response = {'id': 'family_travel:refuse', 'kind': 'family_travel_response',
                'request_id': request['id']}

    state, _ = family.resolve_family_option(
        state, child['id'], response, random.Random(812))
    assert stored['status'] == 'awaiting_guardian_review'
    assert state['people'][child['id']]['location'] == origin
    assert _v8_intentions_api().available_decisions_v8(state, child['id']) == []
    review = next(option for option in _v8_intentions_api().available_decisions_v8(
        state, guardian['id']) if option['id'] == 'family_travel:proceed_with_willing_members')

    state, _ = family.resolve_family_option(
        state, guardian['id'], review, random.Random(812))

    assert state['people'][guardian['id']]['activity']['group_journey_id']
    assert state['people'][child['id']]['location'] == origin
    assert state['people'][child['id']]['activity'] is None
    assert state['people'][child['id']]['guardians'] == guardian_links


def test_young_children_are_included_automatically_in_guardian_journey():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values()
                    if person['dependents']
                    and all(state['people'][child_id]['age'] <= 6
                            for child_id in person['dependents']))
    child_ids = list(guardian['dependents'])
    guardian['location'] = guardian['bedroom']
    for child_id in child_ids:
        state['people'][child_id]['location'] = guardian['bedroom']
    option = {'id': 'family_travel:propose:approach:find_room:bedroom_1',
              'kind': 'family_travel_proposal', 'destination': 'lobby',
              'selected_approach': 'seek_food', 'selected_target': 'lobby'}

    state, events = _family_travel_api().resolve_family_option(
        state, guardian['id'], option, random.Random(812))

    journey = next(iter(state['family_journeys'].values()))
    assert set(journey['member_ids']) == {guardian['id'], *child_ids}
    assert all(state['people'][child_id]['activity']['group_journey_id'] == journey['id']
               for child_id in child_ids)
    assert any(event['kind'] == 'family_travel_started' for event in events)


def test_guardian_accepting_teen_alternate_destination_takes_that_teen_along():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child = state['people'][guardian['dependents'][0]]
    child['age'] = 15
    origin = guardian['bedroom']
    guardian['location'] = child['location'] = origin
    family = _family_travel_api()
    state, request = family.begin_family_travel_request(
        state, guardian['id'], 'lobby', 'seek_food')
    stored = state['family_travel_requests'][request['id']]
    stored.update({'selected_target': 'lobby', 'alternate_destinations': ['restaurant'],
                   'status': 'awaiting_guardian_review',
                   'responses': {child['id']: {'option_id': 'family_travel:negotiate:restaurant',
                                               'alternate_destination': 'restaurant'}}})
    option = {'id': 'family_travel:accept_alternate_destination:restaurant',
              'kind': 'family_travel_review', 'request_id': request['id']}

    state, _ = family.resolve_family_option(
        state, guardian['id'], option, random.Random(812))

    journey = next(iter(state['family_journeys'].values()))
    assert set(journey['member_ids']) == {guardian['id'], child['id']}
    assert journey['destination'] == 'restaurant'
    assert state['people'][guardian['id']]['activity']['target'] == 'restaurant'
    assert state['people'][child['id']]['activity']['target'] == 'restaurant'
    assert state['people'][child['id']]['activity']['group_journey_id'] == journey['id']


def test_teen_refusal_preserves_an_independent_decision_after_guardian_departure():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child = state['people'][guardian['dependents'][0]]
    child['age'] = 16
    origin = guardian['bedroom']
    child['location'] = guardian['location'] = origin
    family = _family_travel_api()
    state, request = family.begin_family_travel_request(
        state, guardian['id'], 'lobby', 'seek_food')
    state['family_travel_requests'][request['id']]['selected_target'] = 'lobby'
    state, _ = family.resolve_family_option(
        state, child['id'], {'id': 'family_travel:refuse', 'kind': 'family_travel_response',
                             'request_id': request['id']}, random.Random(812))
    review = next(option for option in _v8_intentions_api().available_decisions_v8(
        state, guardian['id']) if option['id'] == 'family_travel:proceed_with_willing_members')

    state, _ = family.resolve_family_option(
        state, guardian['id'], review, random.Random(812))
    independent_options = _v8_intentions_api().available_decisions_v8(state, child['id'])

    assert state['people'][child['id']]['location'] == origin
    assert not any(option['kind'] == 'family_travel_response' for option in independent_options)
    assert any(option['kind'] == 'approach' for option in independent_options)


def test_invalidated_request_stays_cancelled_after_temporary_observation_clears():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child_id = guardian['dependents'][0]
    child = state['people'][child_id]
    guardian['location'] = child['location'] = 'lobby'
    child['age'] = 10
    family = _family_travel_api()
    state, request = family.begin_family_travel_request(
        state, guardian['id'], 'restaurant', 'seek_food')
    child = state['people'][child_id]
    child['pending_observations'] = [{'kind': 'turned', 'time': state['time']}]
    offered = _v8_intentions_api().available_decisions_v8(state, child_id)
    normal_choice = next(option for option in offered if option.get('kind') == 'approach')

    from simulation.domain.v8.simulation import evolve_moment_v8
    decision = SimpleNamespace(request={'person_id': child_id}, request_id='clear-observation',
                               answer={'option_id': normal_choice['id']})
    after, _ = evolve_moment_v8(state, [decision])

    assert after['family_travel_requests'][request['id']]['status'] == 'cancelled'
    assert not any(option.get('kind') == 'family_travel_response'
                   for option in _v8_intentions_api().available_decisions_v8(after, child_id))


def test_dead_invited_child_releases_guardian_and_sibling_to_normal_decisions():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values()
                    if len(person['dependents']) == 2)
    child_ids = guardian['dependents']
    children = [state['people'][child_id] for child_id in child_ids]
    guardian['location'] = 'lobby'
    for child in children:
        child.update({'location': 'lobby', 'age': 10, 'hidden': False})
    family = _family_travel_api()
    state, request = family.begin_family_travel_request(
        state, guardian['id'], 'restaurant', 'seek_food')
    state['people'][child_ids[0]]['health'] = 'dead'

    guardian_options = _v8_intentions_api().available_decisions_v8(state, guardian['id'])
    sibling_options = _v8_intentions_api().available_decisions_v8(state, child_ids[1])

    assert any(option.get('kind') == 'approach' for option in guardian_options)
    assert any(option.get('kind') == 'approach' for option in sibling_options)
    assert all(option.get('kind') != 'family_travel_response' for option in sibling_options)


def test_family_members_share_the_route_and_slowest_first_leg_duration():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child = state['people'][guardian['dependents'][0]]
    child['age'] = 10
    origin = 'bedroom_2'
    child['location'] = guardian['location'] = origin
    destination = 'lobby'
    family = _family_travel_api()
    state, request = family.begin_family_travel_request(
        state, guardian['id'], destination, 'seek_food')
    stored = state['family_travel_requests'][request['id']]
    stored['selected_target'] = destination
    state['people'][child['id']]['health'] = 'injured'
    response = {'id': 'family_travel:follow', 'kind': 'family_travel_response',
                'request_id': request['id']}

    state, events = family.resolve_family_option(
        state, child['id'], response, random.Random(812))
    guardian_activity = state['people'][guardian['id']]['activity']
    child_activity = state['people'][child['id']]['activity']

    assert guardian_activity['group_journey_id'] == child_activity['group_journey_id']
    assert guardian_activity['origin'] == child_activity['origin'] == origin
    assert guardian_activity['destination'] == child_activity['destination']
    assert guardian_activity['ends_at'] == child_activity['ends_at']
    journey = state['family_journeys'][guardian_activity['group_journey_id']]
    request = state['family_travel_requests'][request['id']]
    assert request['status'] == 'travelling'
    assert request['journey_id'] == journey['id']
    assert len(journey['route']) > 1
    json.dumps(state)
    from simulation.domain.v4.travel import _travel_duration
    first_edge_duration = _travel_duration(
        state, state['people'][child['id']], origin, journey['route'][0], guardian_activity['pace'])
    assert child_activity['ends_at'] == state['time'] + first_edge_duration
    assert any(event['kind'] == 'family_travel_started' for event in events)

    from simulation.domain.v4.travel import advance_v4
    state, _ = advance_v4(state, guardian_activity['ends_at'], random.Random(812))
    guardian_activity = state['people'][guardian['id']]['activity']
    child_activity = state['people'][child['id']]['activity']
    assert state['people'][guardian['id']]['location'] == journey['route'][0]
    assert state['people'][child['id']]['location'] == journey['route'][0]
    assert guardian_activity['group_journey_id'] == child_activity['group_journey_id']
    assert guardian_activity['ends_at'] == child_activity['ends_at']
    for _ in journey['route'][1:]:
        if state['family_journeys'][journey['id']]['status'] == 'arrived':
            break
        boundary = max(state['people'][person_id]['activity']['ends_at']
                       for person_id in journey['member_ids'])
        state, _ = advance_v4(state, boundary, random.Random(812))
    assert state['family_journeys'][journey['id']]['status'] == 'arrived'
    assert state['people'][guardian['id']]['location'] == destination
    assert state['people'][child['id']]['location'] == destination


def test_blocked_shared_edge_interrupts_every_member_without_moving_anyone():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child = state['people'][guardian['dependents'][0]]
    child['age'] = 10
    origin = 'bedroom_2'
    child['location'] = guardian['location'] = origin
    family = _family_travel_api()
    state, request = family.begin_family_travel_request(
        state, guardian['id'], 'lobby', 'seek_food')
    stored = state['family_travel_requests'][request['id']]
    stored['selected_target'] = 'lobby'
    response = {'id': 'family_travel:follow', 'kind': 'family_travel_response',
                'request_id': request['id']}
    state, _ = family.resolve_family_option(state, child['id'], response, random.Random(812))
    journey = next(iter(state['family_journeys'].values()))
    first_destination = journey['route'][0]
    edge = next(item for item in state['connections']
                if item['from'] == origin and item['to'] == first_destination)
    assert edge.get('door')
    state['doors'][edge['door']]['barricaded'] = True

    from simulation.domain.v4.travel import advance_v4
    state, events = advance_v4(
        state, state['people'][guardian['id']]['activity']['ends_at'], random.Random(812))

    assert state['family_journeys'][journey['id']]['status'] == 'interrupted'
    assert state['family_travel_requests'][request['id']]['status'] == 'interrupted'
    assert all(state['people'][person_id]['location'] == origin for person_id in journey['member_ids'])
    assert all(state['people'][person_id]['activity'] is None for person_id in journey['member_ids'])
    assert any(event['kind'] == 'family_travel_interrupted' for event in events)


def test_newly_observed_threat_interrupts_the_whole_family_journey():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child = state['people'][guardian['dependents'][0]]
    child['age'] = 10
    origin = 'bedroom_2'
    child['location'] = guardian['location'] = origin
    family = _family_travel_api()
    state, request = family.begin_family_travel_request(
        state, guardian['id'], 'lobby', 'seek_food')
    state['family_travel_requests'][request['id']]['selected_target'] = 'lobby'
    state, _ = family.resolve_family_option(
        state, child['id'], {'id': 'family_travel:follow', 'kind': 'family_travel_response',
                             'request_id': request['id']}, random.Random(812))
    journey = next(iter(state['family_journeys'].values()))

    from simulation.domain.v1.events import make_event
    from simulation.domain.v4.interruptions import capture_observations
    threat = make_event(state, 'zombie_moved', ['infected'], origin, {})
    events = [threat]
    capture_observations(state, events)

    assert state['family_journeys'][journey['id']]['status'] == 'interrupted'
    assert state['family_travel_requests'][request['id']]['status'] == 'interrupted'
    assert all(state['people'][person_id]['activity'] is None for person_id in journey['member_ids'])
    assert any(event['kind'] == 'family_travel_interrupted'
               and event['data']['reason'] == 'member_observed_event' for event in events)


@pytest.mark.parametrize('event_kind', ['travel_started', 'travel_arrived'])
def test_arrival_or_departure_at_departed_location_does_not_interrupt_travelling_family(event_kind):
    from simulation.domain.versions import scenario_for_version

    state = scenario_for_version(10, 812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child = state['people'][guardian['dependents'][0]]
    child['age'] = 10
    origin = 'lobby'
    destination = 'reception'
    child['location'] = guardian['location'] = origin
    family = _family_travel_api()
    state, request = family.begin_family_travel_request(
        state, guardian['id'], destination, 'seek_food')
    state['family_travel_requests'][request['id']]['selected_target'] = destination
    state, _ = family.resolve_family_option(
        state, child['id'], {'id': 'family_travel:follow', 'kind': 'family_travel_response',
                             'request_id': request['id']}, random.Random(812))
    journey = next(iter(state['family_journeys'].values()))
    guardian = state['people'][guardian['id']]
    arrival_person = next(person for person in state['people'].values()
                          if person['id'] not in journey['member_ids'])
    arrival_person['location'] = origin
    if event_kind == 'travel_started':
        guardian.setdefault('relationships', []).append(
            {'person_id': arrival_person['id'], 'kind': 'companion'})
        guardian.setdefault('knowledge', []).append(
            {'kind': 'companion_expectation', 'person_id': arrival_person['id'], 'place': origin})

    from simulation.domain.v1.events import make_event
    from simulation.domain.v4.interruptions import capture_observations
    movement = make_event(state, event_kind, [arrival_person['id']], origin,
                          {'destination': origin, 'group_journey_id': 'unrelated-journey'})
    events = [movement]
    capture_observations(state, events)
    from simulation.domain.versions import functions_for_version
    decision_context = functions_for_version(10)['perceive'](state, guardian['id'])

    assert state['family_journeys'][journey['id']]['status'] == 'travelling'
    assert state['family_travel_requests'][request['id']]['status'] == 'travelling'
    assert all(state['people'][person_id]['activity']['status'] == 'travelling'
               for person_id in journey['member_ids'])
    assert not any(item.get('event_id') == movement['id']
                   for item in guardian['history'])
    assert not any(item.get('event_id') == movement['id']
                   for item in decision_context['history'])
    assert not any(item.get('event_id') == movement['id']
                   for item in guardian.get('pending_observations', []))
    assert not any(event['kind'] == 'family_travel_interrupted' for event in events)


def test_member_becoming_unable_to_travel_interrupts_the_whole_group():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child = state['people'][guardian['dependents'][0]]
    child['age'] = 10
    origin = 'bedroom_2'
    child['location'] = guardian['location'] = origin
    family = _family_travel_api()
    state, request = family.begin_family_travel_request(
        state, guardian['id'], 'lobby', 'seek_food')
    state['family_travel_requests'][request['id']]['selected_target'] = 'lobby'
    state, _ = family.resolve_family_option(
        state, child['id'], {'id': 'family_travel:follow', 'kind': 'family_travel_response',
                             'request_id': request['id']}, random.Random(812))
    journey = next(iter(state['family_journeys'].values()))
    state['people'][child['id']]['health'] = 'dead'

    from simulation.domain.v4.travel import advance_v4
    state, events = advance_v4(
        state, state['people'][guardian['id']]['activity']['ends_at'], random.Random(812))

    assert state['family_journeys'][journey['id']]['status'] == 'interrupted'
    assert state['people'][child['id']]['location'] == origin
    assert state['people'][guardian['id']]['location'] == journey['route'][0]
    assert all(state['people'][person_id]['activity'] is None for person_id in journey['member_ids'])
    assert any(event['kind'] == 'family_travel_interrupted'
               and event['data']['reason'] == 'member_unable_to_travel' for event in events)


def test_present_dependents_excludes_absent_dead_hidden_and_unrelated_children():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    present_id = guardian['dependents'][0]
    present = state['people'][present_id]
    absent_id, dead_id, hidden_id = (
        'test-absent-dependent', 'test-dead-dependent', 'test-hidden-dependent')
    absent, dead, hidden = deepcopy(present), deepcopy(present), deepcopy(present)
    absent.update({'id': absent_id, 'guardians': [guardian['id']], 'dependents': []})
    dead.update({'id': dead_id, 'guardians': [guardian['id']], 'dependents': []})
    hidden.update({'id': hidden_id, 'guardians': [guardian['id']], 'dependents': [], 'hidden': True})
    state['people'][absent_id] = absent
    state['people'][dead_id] = dead
    state['people'][hidden_id] = hidden
    guardian['dependents'] = [present_id, absent_id, dead_id, hidden_id]
    present['location'] = guardian['location']
    present['hidden'] = False
    absent['location'] = 'lobby' if guardian['location'] != 'lobby' else 'restaurant'
    dead['location'] = guardian['location']
    dead['health'] = 'dead'
    hidden['location'] = guardian['location']
    dependent_ids = set(guardian['dependents'])
    unrelated = next(person for person in state['people'].values()
                     if person['role'] == 'guest' and person['age'] < 18
                     and person['id'] not in dependent_ids)
    unrelated['location'] = guardian['location']

    actual = _family_travel_api().present_dependents(state, guardian['id'])

    assert actual == [present_id]


def test_child_options_follow_age_band_and_not_gender_or_personality():
    api = _family_travel_api()
    request = {'destination': 'lobby', 'alternate_destinations': ['restaurant', 'stairs']}
    child = {'age': 10, 'gender': 'female', 'traits': {'assertiveness': 1}}
    other_profile = {**child, 'gender': 'nonbinary', 'traits': {'assertiveness': 10}}
    expected_school_age = [
        'family_travel:follow',
        'family_travel:hesitate',
        'family_travel:refuse',
    ]
    expected_teen = [
        'family_travel:follow',
        'family_travel:negotiate:restaurant',
        'family_travel:negotiate:stairs',
        'family_travel:hesitate',
        'family_travel:refuse',
        'family_travel:independent',
    ]

    assert api.child_travel_options({'age': 5}, request) == []
    assert api.child_travel_options(child, request) == expected_school_age
    assert api.child_travel_options(other_profile, request) == expected_school_age
    assert api.child_travel_options({'age': 16}, request) == expected_teen


def test_beginning_request_is_replay_safe_and_does_not_move_people_or_consume_rng():
    api = _family_travel_api()
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    guardian['location'] = 'lobby'
    guardian['known_locations'] = sorted(set(guardian['known_locations']) | {'lobby'})
    for child_id in guardian['dependents']:
        child = state['people'][child_id]
        child['location'] = 'lobby'
        child['hidden'] = False
    state['time'] = 7200
    state['family_travel_requests'] = {}
    before = deepcopy(state)

    changed, request = api.begin_family_travel_request(
        state, guardian['id'], 'restaurant', 'approach:seek_food:restaurant')
    repeated, repeated_request = api.begin_family_travel_request(
        state, guardian['id'], 'restaurant', 'approach:seek_food:restaurant')

    assert state == before
    assert changed['random_state'] == before['random_state']
    assert [changed['people'][person_id]['location'] for person_id in request['participant_ids']] == [
        'lobby' for _ in request['participant_ids']]
    assert request == repeated_request
    assert changed['family_travel_requests'][request['id']] == request
    assert repeated == changed
    assert request['guardian_id'] == guardian['id']
    assert request['destination'] == 'restaurant'


def test_guardian_travel_choice_becomes_a_child_response_proposal():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child = state['people'][guardian['dependents'][0]]
    guardian.update({'location': 'lobby',
                     'intention': {'id': 'intent-food', 'kind': 'food_water', 'status': 'active'}})
    child.update({'location': 'lobby', 'hidden': False})

    options = _v8_intentions_api().available_decisions_v8(state, guardian['id'])
    by_id = {option['id']: option for option in options}

    assert 'approach:seek_food:restaurant' not in by_id
    proposal = by_id['family_travel:propose:approach:seek_food:restaurant']
    assert proposal['kind'] == 'family_travel_proposal'
    assert proposal['destination'] == 'restaurant'
    assert proposal['source_option_id'] == 'approach:seek_food:restaurant'


def test_child_and_guardian_only_receive_choices_for_their_pending_request_phase():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child_id = guardian['dependents'][0]
    child = state['people'][child_id]
    guardian.update({'location': 'lobby', 'known_locations': sorted(set(guardian['known_locations']) | {'lobby'})})
    child.update({'location': 'lobby', 'hidden': False, 'age': 10})
    state['family_travel_requests'] = {
        'family-travel-request-1': {
            'id': 'family-travel-request-1', 'guardian_id': guardian['id'],
            'origin': 'lobby', 'destination': 'restaurant', 'alternate_destinations': ['stairs'],
            'participant_ids': [guardian['id'], child_id], 'response_ids': [child_id],
            'responses': {}, 'status': 'awaiting_child_responses', 'created_at': 0,
        }
    }
    api = _v8_intentions_api()

    assert api.available_decisions_v8(state, guardian['id']) == []
    child_options = api.available_decisions_v8(state, child_id)
    assert [option['id'] for option in child_options] == [
        'family_travel:follow', 'family_travel:hesitate', 'family_travel:refuse']
    assert all(option['kind'] == 'family_travel_response' for option in child_options)

    request = state['family_travel_requests']['family-travel-request-1']
    request.update({'status': 'awaiting_guardian_review',
                    'responses': {child_id: {'choice': 'family_travel:hesitate'}}})
    guardian_options = api.available_decisions_v8(state, guardian['id'])
    assert {option['id'] for option in guardian_options} == {
        'family_travel:proceed_with_willing_members',
        'family_travel:stay_with_dependents',
    }
    unrelated_child = next(person for person in state['people'].values()
                           if person['role'] == 'guest' and person['age'] < 18
                           and person['id'] not in guardian['dependents'])
    unrelated_child.update({'location': 'lobby', 'age': 10, 'hidden': False})
    unrelated_options = api.available_decisions_v8(state, unrelated_child['id'])
    assert not any(option['kind'] == 'family_travel_response' for option in unrelated_options)


def test_teen_can_propose_only_engine_supplied_alternate_destinations():
    options = _family_travel_api().child_travel_options(
        {'age': 16}, {'destination': 'lobby', 'alternate_destinations': ['restaurant']})

    assert 'family_travel:negotiate:restaurant' in options
    assert 'family_travel:negotiate:bedroom_1' not in options


def test_child_under_seven_cannot_start_a_solo_trip_but_can_rest_where_they_are():
    state = generate_scenario_v8(812)
    child = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person['age'] <= 6)
    child.update({'location': 'lobby',
                  'intention': {'id': 'intent-rest', 'kind': 'rest', 'status': 'active'}})

    options = _v8_intentions_api().available_decisions_v8(state, child['id'])

    assert 'approach:rest_here:lobby' in {option['id'] for option in options}
    assert not any(option.get('approach') == 'find_room' for option in options)


def test_guardian_packet_shows_child_age_and_health_without_hidden_infection_state():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child = state['people'][guardian['dependents'][0]]
    child['infection'] = {'status': 'bitten', 'turn_at': 7200}
    child['health'] = 'injured'
    request = {
        'id': 'family-travel-request-2', 'guardian_id': guardian['id'],
        'origin': guardian['location'], 'destination': 'lobby',
        'participant_ids': [guardian['id'], child['id']],
        'response_ids': [child['id']], 'responses': {},
        'status': 'awaiting_child_responses', 'created_at': 0,
    }
    state['family_travel_requests'] = {request['id']: request}

    context = _v8_perception_api().perceive_v8(state, guardian['id'])
    child_summary = context['family_travel']['children'][0]

    assert child_summary == {'id': child['id'], 'name': child['name'], 'age': child['age'],
                             'health': 'injured', 'response': None}
    assert 'infection' not in child_summary
    assert 'turn_at' not in str(context['family_travel'])


def test_scheduler_sends_the_request_to_the_child_with_only_observed_family_context():
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child_id = guardian['dependents'][0]
    child = state['people'][child_id]
    guardian.update({'location': 'lobby',
                     'intention': {'id': 'intent-food', 'kind': 'food_water', 'status': 'active'}})
    child.update({'location': 'lobby', 'hidden': False, 'age': 10})
    state['family_travel_requests'] = {
        'family-travel-request-3': {
            'id': 'family-travel-request-3', 'guardian_id': guardian['id'], 'origin': 'lobby',
            'destination': 'restaurant', 'participant_ids': [guardian['id'], child_id],
            'response_ids': [child_id], 'responses': {},
            'status': 'awaiting_child_responses', 'created_at': 0,
        }
    }

    requests = _v8_scheduler_api().prepare_decisions_v8(state)
    child_request = next(request for request in requests if request['person_id'] == child_id)

    assert [option['id'] for option in child_request['options']] == [
        'family_travel:follow', 'family_travel:hesitate', 'family_travel:refuse']
    assert child_request['context']['family_travel'] == {
        'request_id': 'family-travel-request-3',
        'guardian': {'id': guardian['id'], 'name': guardian['name']},
        'destination': 'restaurant', 'alternate_destinations': [], 'response': None,
    }
    assert all('infection' not in option for option in child_request['options'])


@pytest.mark.parametrize('invalidator', [
    'guardian_moved', 'child_moved', 'child_hidden', 'child_dead', 'child_turned',
    'guardian_turned', 'immediate_danger', 'cancelled',
])
def test_stale_child_request_does_not_offer_the_old_response(invalidator):
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child_id = guardian['dependents'][0]
    child = state['people'][child_id]
    guardian.update({'location': 'lobby', 'known_locations': sorted(set(guardian['known_locations']) | {'lobby'})})
    child.update({'location': 'lobby', 'age': 10, 'hidden': False})
    request = {
        'id': 'family-travel-request-stale', 'guardian_id': guardian['id'], 'origin': 'lobby',
        'destination': 'restaurant', 'participant_ids': [guardian['id'], child_id],
        'response_ids': [child_id], 'responses': {},
        'status': 'cancelled' if invalidator == 'cancelled' else 'awaiting_child_responses',
        'created_at': 0,
    }
    state['family_travel_requests'] = {request['id']: request}
    if invalidator == 'guardian_moved':
        guardian['location'] = 'reception'
    elif invalidator == 'child_moved':
        child['location'] = 'reception'
    elif invalidator == 'child_hidden':
        child['hidden'] = True
    elif invalidator == 'child_dead':
        child['health'] = 'dead'
    elif invalidator == 'child_turned':
        child['infection']['status'] = 'turned'
    elif invalidator == 'guardian_turned':
        guardian['infection']['status'] = 'turned'
    elif invalidator == 'immediate_danger':
        child['pending_observations'] = [{'kind': 'turned', 'time': 0}]

    options = _v8_intentions_api().available_decisions_v8(state, child_id)

    assert not any(option['kind'] == 'family_travel_response' for option in options)


@pytest.mark.parametrize('invalidator', [
    'guardian_moved', 'child_moved', 'child_dead', 'child_turned', 'immediate_danger',
])
def test_stale_guardian_review_does_not_offer_the_old_trip_choice(invalidator):
    state = generate_scenario_v8(812)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child_id = guardian['dependents'][0]
    child = state['people'][child_id]
    guardian['location'] = child['location'] = 'lobby'
    child['age'] = 10
    request = {
        'id': 'family-travel-review-stale', 'guardian_id': guardian['id'], 'origin': 'lobby',
        'destination': 'restaurant', 'participant_ids': [guardian['id'], child_id],
        'response_ids': [child_id],
        'responses': {child_id: {'choice': 'family_travel:refuse'}},
        'status': 'awaiting_guardian_review', 'created_at': 0,
    }
    state['family_travel_requests'] = {request['id']: request}
    if invalidator == 'guardian_moved':
        guardian['location'] = 'reception'
    elif invalidator == 'child_moved':
        child['location'] = 'reception'
    elif invalidator == 'child_dead':
        child['health'] = 'dead'
    elif invalidator == 'child_turned':
        child['infection']['status'] = 'turned'
    elif invalidator == 'immediate_danger':
        child['pending_observations'] = [{'kind': 'zombie_moved', 'time': 0}]

    options = _v8_intentions_api().available_decisions_v8(state, guardian['id'])

    assert not any(option['kind'] == 'family_travel_review' for option in options)
