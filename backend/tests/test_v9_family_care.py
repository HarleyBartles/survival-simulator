from copy import deepcopy
import random
from simulation.domain.versions import (CURRENT_SIMULATION_VERSION, functions_for_version,
                                        scenario_for_version)
from simulation.domain.v4.approaches import complete_approach
from simulation.domain.v9.family_care import reconcile_family_care, resolve_care_option
from simulation.domain.v9.intentions import available_decisions_v9
from simulation.domain.v4.travel import _known_route
from simulation.domain.v4.interruptions import capture_observations


def test_v9_packets_keep_family_sightings_observer_owned_and_versioned():
    state = scenario_for_version(9, 812)
    observer = state['people']['person_1']
    target_id = next(iter(observer['known_person_locations']))
    old_sighting = deepcopy(observer['known_person_locations'][target_id])
    state['people'][target_id]['location'] = 'car_park'

    context = functions_for_version(9)['perceive'](state, observer['id'])

    assert CURRENT_SIMULATION_VERSION == 9
    assert state['configuration']['context_semantics_version'] == 'hotel-person-state-v6'
    assert context['known_person_locations'][target_id] == old_sighting
    assert context['known_person_locations'][target_id]['source_id']
    assert context['decision_contract']['fields']['known_person_locations']['effect'].startswith(
        'The location is a last sighting')


def test_child_acceptance_starts_attributed_temporary_care_without_replacing_guardians():
    state = scenario_for_version(9, 991)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    guardian_ids = list(child['guardians'])
    guardian = state['people'][guardian_ids[0]]
    caregiver = next(person for person in state['people'].values()
                     if person['role'] == 'guest' and person.get('age', 18) >= 18
                     and person['family_id'] != child['family_id'])
    child['location'] = caregiver['location'] = 'lobby'
    guardian['location'] = 'restaurant'

    offer = next(option for option in available_decisions_v9(state, caregiver['id'])
                 if option.get('kind') == 'care_offer' and option['child_id'] == child['id'])
    state, events = resolve_care_option(state, caregiver['id'], offer, random.Random(991))
    response = next(option for option in available_decisions_v9(state, child['id'])
                    if option['kind'] == 'care_response' and option['id'].startswith('care:accept:'))
    original_links = list(state['people'][child['id']]['guardians'])
    state, care_events = resolve_care_option(state, child['id'], response, random.Random(991))

    care = state['people'][caregiver['id']]['temporary_care']
    assert care['status'] == 'active'
    assert care['child_id'] == child['id']
    assert care['original_guardian_id'] == guardian_ids[0]
    assert child['temporary_caregiver_id'] == caregiver['id']
    assert child['guardians'] == original_links
    assert any(event['kind'] == 'family_help_offered' for event in events)
    assert any(event['kind'] == 'family_temporary_care_started' for event in care_events)
    caregiver_options = available_decisions_v9(state, caregiver['id'])
    child_options = available_decisions_v9(state, child['id'])
    assert any(option.get('kind') == 'care_move' for option in caregiver_options)
    assert not any(option.get('kind') == 'family_travel_proposal'
                   or (option.get('kind') == 'approach'
                       and option.get('target') in state['locations']
                       and option.get('target') != caregiver['location'])
                   for option in caregiver_options)
    assert child_options == []


def test_observed_guardian_departure_creates_child_only_age_appropriate_responses():
    state = scenario_for_version(9, 431)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    guardian_id = child['guardians'][0]
    guardian = state['people'][guardian_id]
    child['location'] = guardian['location'] = 'lobby'
    event = {'id': 'departure-observed', 'moment': 20, 'kind': 'travel_started',
             'actors': [guardian_id], 'location': 'lobby',
             'data': {'destination': 'restaurant'}}
    child['history'].append({'event_id': event['id'], 'time': 20})

    events = [event]
    capture_observations(state, events)
    child_options = available_decisions_v9(state, child['id'])

    separation = child['family_separations'][guardian_id]
    assert separation['source_id'] == event['id']
    assert separation['last_seen_location'] == 'lobby'
    assert any(item['kind'] == 'family_member_separated' for item in events)
    assert {option['kind'] for option in child_options} >= {'care_call_help', 'care_wait'}


def test_confirmed_reception_report_completes_road_goal_and_starts_downtime():
    state = scenario_for_version(9, 35)
    guest = next(person for person in state['people'].values() if person['role'] == 'guest')
    receptionist = next(person for person in state['people'].values() if person['role'] == 'receptionist')
    guest['location'] = receptionist['location'] = 'reception'
    guest['intention'] = {'id': 'road-goal', 'kind': 'road_information', 'status': 'active'}
    guest['approach'] = {'id': 'ask-road', 'kind': 'ask_reception', 'target': 'reception',
                         'intention_id': 'road-goal'}
    guest['knowledge'].append({'kind': 'known', 'claim': 'The road is blocked by the storm.',
                               'topic': 'road', 'source': 'witness', 'time': 5})
    receptionist['knowledge'].append({'kind': 'known', 'claim': 'The road is blocked by the storm.',
                                      'topic': 'road', 'source': 'witness', 'time': 5})

    state, events = complete_approach(state, guest['id'], random.Random(35))

    assert state['people'][guest['id']]['intention']['status'] == 'completed'
    assert state['people'][guest['id']]['activity']['kind'] == 'downtime'
    assert any(event['kind'] == 'approach_completed' for event in events)


def test_uncertain_reception_answer_does_not_complete_road_goal():
    state = scenario_for_version(9, 36)
    guest = next(person for person in state['people'].values() if person['role'] == 'guest')
    receptionist = next(person for person in state['people'].values() if person['role'] == 'receptionist')
    guest['location'] = receptionist['location'] = 'reception'
    guest['intention'] = {'id': 'road-goal', 'kind': 'road_information', 'status': 'active'}
    guest['approach'] = {'id': 'ask-road', 'kind': 'ask_reception', 'target': 'reception',
                         'intention_id': 'road-goal'}
    receptionist['knowledge'].append({'kind': 'known', 'claim': 'The road might be open soon.',
                                      'topic': 'road', 'source': 'witness', 'time': 5})

    state, events = complete_approach(state, guest['id'], random.Random(36))

    assert state['people'][guest['id']]['intention']['status'] == 'active'
    assert state['people'][guest['id']]['activity'] is None
    assert events[-1]['data']['confirmed'] is False


def test_care_move_starts_one_group_journey_for_caregiver_and_child():
    state = scenario_for_version(9, 992)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    caregiver = next(person for person in state['people'].values()
                     if person['role'] == 'guest' and person.get('age', 18) >= 18
                     and person['family_id'] != child['family_id'])
    guardian_id = child['guardians'][0]
    caregiver['location'] = child['location'] = 'lobby'
    caregiver['known_person_locations'][guardian_id] = {
        'person_id': guardian_id, 'location': 'restaurant', 'observed_at': 1,
        'source_id': 'guardian-report', 'source_kind': 'reported_by_child'}
    caregiver['temporary_care'] = {'id': 'care-1', 'child_id': child['id'],
                                    'caregiver_id': caregiver['id'],
                                    'original_guardian_id': guardian_id, 'status': 'active'}
    child['temporary_caregiver_id'] = caregiver['id']
    reachable = next(location for location in caregiver['known_locations']
                     if location != caregiver['location']
                     and _known_route(state, caregiver, location) is not None)
    option = {'id': f"care:move:{child['id']}:{reachable}", 'kind': 'care_move',
              'child_id': child['id'], 'destination': reachable}

    state, events = resolve_care_option(state, caregiver['id'], option, random.Random(992))

    journey_id = next(event['data']['journey_id'] for event in events
                      if event['kind'] == 'family_care_journey_started')
    assert state['family_journeys'][journey_id]['member_ids'] == sorted([caregiver['id'], child['id']])


def test_deceased_child_closes_temporary_care_as_recorded_terminal_outcome():
    state = scenario_for_version(9, 993)
    child = next(person for person in state['people'].values()
                 if person.get('age', 18) < 18 and person.get('guardians'))
    caregiver = next(person for person in state['people'].values()
                     if person['role'] == 'guest' and person.get('age', 18) >= 18
                     and person['family_id'] != child['family_id'])
    care = {'id': 'care-terminal', 'child_id': child['id'], 'caregiver_id': caregiver['id'],
            'original_guardian_id': child['guardians'][0], 'basis_source_id': 'offer-event',
            'status': 'active'}
    caregiver['temporary_care'] = care
    child['temporary_caregiver_id'] = caregiver['id']
    child['health'] = 'dead'
    events = []

    reconcile_family_care(state, events)

    assert care['status'] == 'ended'
    assert care['end_reason'] == 'child_dead'
    assert child['temporary_caregiver_id'] is None
    assert events[0]['kind'] == 'family_temporary_care_ended'
    assert events[0]['actors'] == [caregiver['id'], child['id']]


def test_downtime_expiry_offers_only_amenity_and_power_supported_leisure():
    state = scenario_for_version(9, 78)
    person = state['people']['person_1']
    person['location'] = 'lounge'
    person['decision_reasons'] = ['downtime_expired']

    options = available_decisions_v9(state, person['id'])
    assert {option['id'] for option in options if option.get('kind') == 'recreation'} == {
        'recreation:read', 'recreation:watch_tv'}

    state['resources']['power'] = False
    options_without_power = available_decisions_v9(state, person['id'])
    assert {option['id'] for option in options_without_power if option.get('kind') == 'recreation'} == {
        'recreation:read'}
