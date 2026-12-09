from copy import deepcopy
import random
from types import SimpleNamespace
from simulation.domain.versions import (CURRENT_SIMULATION_VERSION, functions_for_version,
                                        scenario_for_version)
from simulation.domain.v4.approaches import complete_approach
from simulation.domain.v9.family_care import reconcile_family_care, resolve_care_option
from simulation.domain.v9.intentions import available_decisions_v9
from simulation.domain.v14.intentions import available_decisions_v14
from simulation.domain.v9.simulation import evolve_moment_v9
from simulation.domain.v14.simulation import evolve_moment_v14
from simulation.domain.v4.travel import _known_route
from simulation.domain.v4.interruptions import capture_observations


def test_v9_packets_keep_family_sightings_observer_owned_and_versioned():
    state = scenario_for_version(14, 812)
    observer = state['people']['person_1']
    target_id = next(iter(observer['known_person_locations']))
    old_sighting = deepcopy(observer['known_person_locations'][target_id])
    state['people'][target_id]['location'] = 'car_park'

    context = functions_for_version(14)['perceive'](state, observer['id'])

    assert CURRENT_SIMULATION_VERSION == 14
    assert state['configuration']['context_semantics_version'] == 'hotel-person-state-v14'
    assert context['known_person_locations'][target_id] == old_sighting
    assert context['known_person_locations'][target_id]['source_id']
    assert context['decision_contract']['fields']['known_person_locations']['effect'].startswith(
        'The location is a last sighting')


def test_child_acceptance_starts_attributed_temporary_care_without_replacing_guardians():
    state = scenario_for_version(14, 991)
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
    state = scenario_for_version(14, 431)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    guardian_id = child['guardians'][0]
    guardian = state['people'][guardian_id]
    child['location'] = guardian['location'] = 'lobby'
    event = {'id': 'departure-observed', 'moment': 20, 'kind': 'travel_started',
             'actors': [guardian_id], 'location': 'lobby',
             'data': {'destination': 'restaurant', 'observed_by': [child['id']]}}
    child['history'].append({'event_id': event['id'], 'time': 20})

    events = [event]
    capture_observations(state, events)
    child_options = available_decisions_v9(state, child['id'])

    separation = child['family_separations'][guardian_id]
    assert separation['source_id'] == event['id']
    assert separation['last_seen_location'] == 'lobby'
    assert any(item['kind'] == 'family_member_separated' for item in events)
    assert {option['kind'] for option in child_options} >= {'care_call_help', 'care_wait'}


def test_guardian_observes_dependent_child_departure_as_separation():
    state = scenario_for_version(14, 432)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    guardian = state['people'][child['guardians'][0]]
    child['location'] = guardian['location'] = 'lobby'
    event = {'id': 'child-departure', 'moment': 20, 'kind': 'travel_started',
             'actors': [child['id']], 'location': 'lobby',
             'data': {'destination': 'restaurant', 'observed_by': [guardian['id']]}}

    events = [event]
    capture_observations(state, events)

    assert guardian['family_separations'][child['id']]['source_id'] == event['id']
    assert guardian['known_person_locations'][child['id']]['location'] == 'lobby'
    assert any(row['kind'] == 'family_member_separated'
               and guardian['id'] in row['actors'] for row in events)


def test_confirmed_reception_report_completes_road_goal_and_starts_downtime():
    state = scenario_for_version(14, 35)
    guest = next(person for person in state['people'].values() if person['role'] == 'guest')
    receptionist = next(person for person in state['people'].values() if person['role'] == 'receptionist')
    guest['location'] = receptionist['location'] = 'reception'
    for person in state['people'].values():
        if person['role'] in ('manager', 'receptionist'):
            person['knowledge'] = [item for item in person['knowledge'] if item.get('topic') != 'road']
    guest['intention'] = {'id': 'road-goal', 'kind': 'road_information', 'status': 'active'}
    guest['approach'] = {'id': 'ask-road', 'kind': 'ask_reception', 'target': 'reception',
                         'intention_id': 'road-goal', 'topic': 'road',
                         'inquiry_id': 'road-inquiry-v11',
                         'inquiry_source_id': 'road-question-event',
                         'inquiry_created_at': 5}
    guest['road_inquiry'] = {'id': 'road-inquiry-v11', 'status': 'open',
                             'reason': 'A companion asked about travel',
                             'source_id': 'road-question-event', 'created_at': 5}
    guest['knowledge'].append({'kind': 'known', 'claim': 'The road is blocked by the storm.',
                               'topic': 'road', 'source': 'witness', 'time': 5})
    receptionist['knowledge'].append({'kind': 'known', 'claim': "The road isn't open because of the storm.",
                                      'topic': 'road', 'source': 'witness', 'time': 5})

    state, events = complete_approach(state, guest['id'], random.Random(35))

    assert state['people'][guest['id']]['intention']['status'] == 'completed'
    assert state['people'][guest['id']]['activity']['kind'] == 'downtime'
    assert any(event['kind'] == 'approach_completed' for event in events)


def test_uncertain_reception_answer_does_not_complete_road_goal():
    state = scenario_for_version(14, 36)
    guest = next(person for person in state['people'].values() if person['role'] == 'guest')
    receptionist = next(person for person in state['people'].values() if person['role'] == 'receptionist')
    guest['location'] = receptionist['location'] = 'reception'
    for person in state['people'].values():
        if person['role'] in ('manager', 'receptionist'):
            person['knowledge'] = [item for item in person['knowledge'] if item.get('topic') != 'road']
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
    state = scenario_for_version(14, 992)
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
    option = next(option for option in available_decisions_v9(state, caregiver['id'])
                  if option.get('kind') == 'care_move')

    state, events = resolve_care_option(state, caregiver['id'], option, random.Random(992))

    journey_id = next(event['data']['journey_id'] for event in events
                      if event['kind'] == 'family_care_journey_started')
    assert state['family_journeys'][journey_id]['member_ids'] == sorted([caregiver['id'], child['id']])


def test_care_search_travels_to_sourced_sighting_without_reading_hidden_guardian_location():
    state = scenario_for_version(14, 1007)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    caregiver = next(person for person in state['people'].values()
                     if person['role'] == 'guest' and person.get('age', 18) >= 18
                     and person['family_id'] != child['family_id'])
    guardian = state['people'][child['guardians'][0]]
    caregiver['dependents'] = []
    caregiver['location'] = child['location'] = guardian['location'] = 'lobby'
    caregiver['temporary_care'] = {'id': 'care-1007', 'child_id': child['id'],
                                    'caregiver_id': caregiver['id'],
                                    'original_guardian_id': guardian['id'], 'status': 'active'}
    child['temporary_caregiver_id'] = caregiver['id']
    guardian['hidden'] = True
    child['known_person_locations'][guardian['id']] = {
        'person_id': guardian['id'], 'location': 'restaurant', 'observed_at': 1,
        'source_id': 'child-sighting', 'source_kind': 'observed_departure'}
    caregiver['next_decision_at'] = state['time']
    for other in state['people'].values():
        if other['id'] not in (caregiver['id'], child['id'], guardian['id']):
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True

    option = next(item for item in available_decisions_v9(state, caregiver['id'])
                  if item.get('kind') == 'care_search' and item.get('destination') == 'restaurant')
    decision = SimpleNamespace(request={'person_id': caregiver['id']},
                               answer={'option_id': option['id']}, request_id='care-sourced-search')
    state, events = evolve_moment_v9(state, [decision])

    journey = next(iter(state['family_journeys'].values()))
    assert journey['destination'] == 'restaurant'
    assert state['people'][caregiver['id']]['location'] == 'lobby'
    assert state['people'][caregiver['id']]['activity']['kind'] == 'travel'
    assert state['people'][caregiver['id']]['activity']['destination'] == 'restaurant'
    assert state['people'][guardian['id']]['location'] == 'lobby'
    assert state['people'][guardian['id']]['hidden'] is True
    assert any(event['kind'] == 'family_reunion_search_started' for event in events)


def test_temporary_care_trip_arrival_does_not_start_an_unrequested_rest():
    state = scenario_for_version(14, 1006)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    caregiver = next(person for person in state['people'].values()
                     if person['role'] == 'guest' and person.get('age', 18) >= 18
                     and person['family_id'] != child['family_id'])
    guardian_id = child['guardians'][0]
    caregiver['dependents'] = []
    caregiver['location'] = child['location'] = 'lobby'
    caregiver['temporary_care'] = {'id': 'care-1006', 'child_id': child['id'],
                                    'caregiver_id': caregiver['id'],
                                    'original_guardian_id': guardian_id, 'status': 'active'}
    child['temporary_caregiver_id'] = caregiver['id']
    caregiver['next_decision_at'] = state['time']
    for other in state['people'].values():
        if other['id'] not in (caregiver['id'], child['id']):
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True

    option = next(item for item in available_decisions_v9(state, caregiver['id'])
                  if item.get('kind') == 'care_move' and item.get('destination') == 'restaurant')
    decision = SimpleNamespace(request={'person_id': caregiver['id']},
                               answer={'option_id': option['id']}, request_id='care-move-arrival')
    state, events = evolve_moment_v9(state, [decision])
    for _ in range(5):
        if state['people'][caregiver['id']]['location'] == 'restaurant':
            break
        state, advanced = evolve_moment_v9(state, [])
        events.extend(advanced)

    assert state['people'][caregiver['id']]['location'] == 'restaurant'
    assert state['people'][caregiver['id']]['activity'] is None
    assert state['people'][child['id']]['location'] == 'restaurant'
    assert not any(event['kind'] == 'rest_started' for event in events)


def test_care_journey_advances_time_without_same_time_followup_decisions():
    state = scenario_for_version(14, 1001)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    caregiver = next(person for person in state['people'].values()
                     if person['role'] == 'guest' and person.get('age', 18) >= 18
                     and person['family_id'] != child['family_id'])
    caregiver['location'] = child['location'] = 'lobby'
    caregiver['temporary_care'] = {'id': 'care-advance', 'child_id': child['id'],
                                    'caregiver_id': caregiver['id'],
                                    'original_guardian_id': child['guardians'][0], 'status': 'active'}
    child['temporary_caregiver_id'] = caregiver['id']
    option = next(option for option in available_decisions_v9(state, caregiver['id'])
                  if option.get('kind') == 'care_move')
    caregiver['next_decision_at'] = child['next_decision_at'] = state['time']
    for other in state['people'].values():
        if other['id'] not in (caregiver['id'], child['id']):
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True
    decision = SimpleNamespace(request={'person_id': caregiver['id']},
                               answer={'option_id': option['id']}, request_id='care-journey')

    state, events = evolve_moment_v9(state, [decision])

    assert state['time'] > 0
    assert state['same_time_boundary_count'] == 0
    assert any(event['kind'] == 'family_care_journey_started' for event in events)


def test_temporary_caregiver_cannot_overwrite_their_responsibility_for_another_child():
    state = scenario_for_version(14, 1002)
    children = [person for person in state['people'].values()
                if 7 <= person.get('age', 18) <= 12][:2]
    caregiver = next(person for person in state['people'].values()
                     if person['role'] == 'guest' and person.get('age', 18) >= 18
                     and person['family_id'] not in {child['family_id'] for child in children})
    first, second = children
    caregiver['location'] = second['location'] = 'lobby'
    caregiver['temporary_care'] = {'id': 'care-first', 'child_id': first['id'],
                                    'caregiver_id': caregiver['id'], 'status': 'active'}
    first['temporary_caregiver_id'] = caregiver['id']
    assert not any(option.get('kind') == 'care_offer' and option.get('child_id') == second['id']
                   for option in available_decisions_v9(state, caregiver['id']))
    offer = {'id': 'offer-second', 'adult_id': caregiver['id'], 'child_id': second['id'],
             'place': 'lobby', 'offered_at': 0, 'basis_source_id': 'visible-second-child',
             'status': 'pending'}
    second['care_offers'] = [offer]
    response = {'id': f"care:accept:{offer['id']}", 'kind': 'care_response', 'offer_id': offer['id']}

    state, events = resolve_care_option(state, second['id'], response, random.Random(1002))

    assert caregiver['temporary_care']['child_id'] == first['id']
    assert first['temporary_caregiver_id'] == caregiver['id']
    assert second.get('temporary_caregiver_id') is None
    assert offer['status'] == 'expired'
    assert events[0]['kind'] == 'family_help_offer_expired'


def test_moved_adult_offer_expires_instead_of_separating_child_from_caregiver():
    state = scenario_for_version(14, 994)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    caregiver = next(person for person in state['people'].values()
                     if person['role'] == 'guest' and person.get('age', 18) >= 18
                     and person['family_id'] != child['family_id'])
    child['location'] = caregiver['location'] = 'lobby'
    offer = {'id': 'offer-moved', 'adult_id': caregiver['id'], 'child_id': child['id'],
             'place': 'lobby', 'offered_at': 0, 'basis_source_id': 'visible-event', 'status': 'pending'}
    child['care_offers'] = [offer]
    caregiver['location'] = 'car_park'
    response = {'id': f"care:accept:{offer['id']}", 'kind': 'care_response', 'offer_id': offer['id']}

    state, events = resolve_care_option(state, child['id'], response, random.Random(994))

    assert offer['status'] == 'expired'
    assert child.get('temporary_caregiver_id') is None
    assert caregiver.get('temporary_care') is None
    assert events[0]['kind'] == 'family_help_offer_expired'


def test_existing_care_and_pending_offer_block_another_caregiver():
    state = scenario_for_version(14, 995)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    caregiver = next(person for person in state['people'].values()
                     if person['role'] == 'guest' and person.get('age', 18) >= 18
                     and person['family_id'] != child['family_id'])
    other_adult = next(person for person in state['people'].values()
                       if person['role'] == 'guest' and person.get('age', 18) >= 18
                       and person['id'] != caregiver['id'] and person['family_id'] != child['family_id'])
    caregiver['location'] = other_adult['location'] = child['location'] = 'lobby'
    child['care_offers'] = [{'id': 'pending-first', 'adult_id': caregiver['id'], 'child_id': child['id'],
                             'place': 'lobby', 'offered_at': 0, 'basis_source_id': 'visible-event',
                             'status': 'pending'}]

    assert not any(option.get('kind') == 'care_offer'
                   for option in available_decisions_v9(state, other_adult['id']))

    child['care_offers'][0]['status'] = 'accepted'
    child['temporary_caregiver_id'] = caregiver['id']
    caregiver['temporary_care'] = {'id': 'care-live', 'child_id': child['id'], 'status': 'active'}
    assert not any(option.get('kind') == 'care_offer'
                   for option in available_decisions_v9(state, other_adult['id']))


def test_accepting_one_offer_expires_other_frozen_offers_for_same_child():
    state = scenario_for_version(14, 1000)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    adults = [person for person in state['people'].values()
              if person['role'] == 'guest' and person.get('age', 18) >= 18
              and person['family_id'] != child['family_id']][:2]
    for adult in adults:
        adult['location'] = 'lobby'
    child['location'] = 'lobby'
    child['care_offers'] = [
        {'id': f'offer-{index}', 'adult_id': adult['id'], 'child_id': child['id'], 'place': 'lobby',
         'offered_at': 0, 'basis_source_id': f'event-{index}', 'status': 'pending'}
        for index, adult in enumerate(adults)]
    option = {'id': 'care:accept:offer-0', 'kind': 'care_response', 'offer_id': 'offer-0'}

    state, events = resolve_care_option(state, child['id'], option, random.Random(1000))

    active = [person for person in state['people'].values()
              if (person.get('temporary_care') or {}).get('status') == 'active'
              and (person.get('temporary_care') or {}).get('child_id') == child['id']]
    assert [person['id'] for person in active] == [adults[0]['id']]
    assert child['temporary_caregiver_id'] == adults[0]['id']
    assert child['care_offers'][1]['status'] == 'expired'
    assert any(event['kind'] == 'family_help_offer_expired' for event in events)


def test_adult_staff_can_offer_help_to_a_visible_unaccompanied_child():
    state = scenario_for_version(14, 999)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    staff = next(person for person in state['people'].values() if person['role'] != 'guest')
    child['location'] = staff['location'] = 'lobby'
    state['people'][child['guardians'][0]]['location'] = 'restaurant'

    assert any(option.get('kind') == 'care_offer' and option.get('child_id') == child['id']
               for option in available_decisions_v9(state, staff['id']))


def test_help_call_starts_purposeful_wait_and_is_not_reoffered_immediately():
    state = scenario_for_version(14, 996)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    guardian_id = child['guardians'][0]
    child['family_separations'] = {guardian_id: {'person_id': guardian_id,
        'last_seen_at': 0, 'last_seen_location': child['location'], 'source_id': 'observed-departure',
        'source_kind': 'observed_family_departure'}}
    option = next(item for item in available_decisions_v9(state, child['id'])
                  if item.get('kind') == 'care_call_help')

    state, events = resolve_care_option(state, child['id'], option, random.Random(996))

    child = state['people'][child['id']]
    assert child['activity']['kind'] == 'wait'
    assert child['activity']['purpose'] == 'Wait for an adult to respond to my call for help'
    assert child['next_decision_at'] == child['activity']['review_at'] > state['time']
    assert not any(item.get('kind') == 'care_call_help'
                   for item in available_decisions_v9(state, child['id']))
    assert events[0]['kind'] == 'family_help_called'


def test_dead_separated_child_has_no_family_decisions():
    state = scenario_for_version(14, 997)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    child['health'] = 'dead'
    child['family_separations'] = {child['guardians'][0]: {
        'last_seen_location': child['location'], 'source_id': 'observed-departure'}}
    assert available_decisions_v9(state, child['id']) == []


def test_hidden_guardian_cannot_trigger_reunion_from_shared_coordinates():
    state = scenario_for_version(14, 998)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    caregiver = next(person for person in state['people'].values()
                     if person['role'] == 'guest' and person.get('age', 18) >= 18
                     and person['family_id'] != child['family_id'])
    guardian = state['people'][child['guardians'][0]]
    caregiver['temporary_care'] = {'id': 'care-hidden', 'child_id': child['id'],
                                    'original_guardian_id': guardian['id'], 'status': 'active'}
    child['temporary_caregiver_id'] = caregiver['id']
    child['location'] = caregiver['location'] = guardian['location'] = 'lobby'
    guardian['hidden'] = True
    events = []

    reconcile_family_care(state, events)

    assert caregiver['temporary_care']['status'] == 'active'
    assert child['temporary_caregiver_id'] == caregiver['id']
    assert not any(event['kind'] == 'family_reunited' for event in events)


def test_deceased_child_closes_temporary_care_as_recorded_terminal_outcome():
    state = scenario_for_version(14, 993)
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


def test_leisure_choices_reflect_known_offerings_without_leaking_power_state():
    state = scenario_for_version(14, 78)
    person = state['people']['person_1']
    person['location'] = 'lounge'
    person['needs']['recreation'] = 40
    person['needs']['thirst'] = 0
    person['decision_reasons'] = ['downtime_expired']

    options = available_decisions_v14(state, person['id'])
    assert {option['offering_id'] for option in options if option.get('kind') == 'offering_use'} == {
        'lounge_television', 'lounge_games'}

    state['resources']['power'] = False
    options_without_power = available_decisions_v14(state, person['id'])
    assert {option['offering_id'] for option in options_without_power
            if option.get('kind') == 'offering_use'} == {'lounge_television', 'lounge_games'}


def test_reception_downtime_can_travel_to_known_lounge_for_leisure():
    state = scenario_for_version(14, 79)
    person = next(person for person in state['people'].values() if person['role'] == 'guest')
    person['location'] = 'reception'
    person['decision_reasons'] = ['downtime_expired']
    person['next_decision_at'] = state['time']
    for other in state['people'].values():
        if other['id'] != person['id']:
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True

    options = available_decisions_v9(state, person['id'])

    travel = next(option for option in options
                  if option.get('kind') == 'recreation_travel' and option.get('destination') == 'lounge')
    decision = SimpleNamespace(request={'person_id': person['id']},
                               answer={'option_id': travel['id']}, request_id='leisure-travel')

    state, events = evolve_moment_v9(state, [decision])
    for _ in range(5):
        if state['people'][person['id']]['location'] == 'lounge':
            break
        state, advanced = evolve_moment_v9(state, [])
        events.extend(advanced)

    arrived = state['people'][person['id']]
    assert arrived['location'] == 'lounge'
    assert 'leisure_arrived' in arrived['decision_reasons']
    assert {option.get('kind') for option in available_decisions_v9(state, person['id'])} >= {'recreation'}
    assert any(event['kind'] == 'travel_arrived' and event['location'] == 'lounge' for event in events)
    assert arrived['activity'] is None
    assert not any(event['kind'] == 'rest_started' for event in events)


def test_offering_activity_advances_to_completion_without_same_time_jev_choice():
    state = scenario_for_version(14, 80)
    person = next(person for person in state['people'].values() if person['role'] == 'guest')
    person['location'] = 'lounge'
    person['needs']['recreation'] = 40
    person['needs']['thirst'] = 0
    person['next_decision_at'] = state['time']
    person['decision_reasons'] = ['downtime_expired']
    for other in state['people'].values():
        if other['id'] != person['id']:
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True
    recreation = next(option for option in available_decisions_v14(state, person['id'])
                      if option.get('offering_id') == 'lounge_games')
    decision = SimpleNamespace(request={'person_id': person['id']},
                               answer={'option_id': recreation['id']}, request_id='recreation-choice')

    state, events = evolve_moment_v14(state, [decision])

    completed = state['people'][person['id']]
    assert state['time'] == 1800
    assert completed['activity'] is None
    assert 'offering_completed' in completed['decision_reasons']
    assert any(event['kind'] == 'offering_completed' for event in events)


def test_minor_cannot_take_a_solo_leisure_trip():
    state = scenario_for_version(14, 1003)
    child = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('age', 18) < 18)
    child['location'] = 'reception'
    child['decision_reasons'] = ['downtime_expired']

    assert not any(option.get('kind') == 'recreation_travel'
                   for option in available_decisions_v9(state, child['id']))


def test_guardian_leisure_trip_uses_child_response_and_group_route():
    state = scenario_for_version(14, 1004)
    child = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and 7 <= person.get('age', 18) <= 12)
    guardian = state['people'][child['guardians'][0]]
    guardian['location'] = child['location'] = 'reception'
    guardian['next_decision_at'] = state['time']
    guardian['decision_reasons'] = ['downtime_expired']
    for other in state['people'].values():
        if other['id'] not in (guardian['id'], child['id']):
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True

    proposal = next(option for option in available_decisions_v9(state, guardian['id'])
                    if option.get('kind') == 'family_travel_proposal'
                    and option.get('destination') == 'lounge' and option.get('purpose') == 'leisure')
    decision = SimpleNamespace(request={'person_id': guardian['id']},
                               answer={'option_id': proposal['id']}, request_id='family-leisure-proposal')
    state, events = evolve_moment_v9(state, [decision])
    request = next(item for item in state['family_travel_requests'].values()
                   if item.get('purpose') == 'leisure')
    assert request['status'] == 'awaiting_child_responses'
    follow = next(option for option in available_decisions_v9(state, child['id'])
                  if option.get('id') == 'family_travel:follow')
    child_decision = SimpleNamespace(request={'person_id': child['id']},
                                     answer={'option_id': follow['id']}, request_id='family-leisure-child')

    state, travel_events = evolve_moment_v9(state, [child_decision])

    journey = next(item for item in state['family_journeys'].values()
                   if item.get('request_id') == request['id'])
    assert journey['member_ids'] == sorted([guardian['id'], child['id']])
    assert state['people'][guardian['id']]['leisure_destination'] == 'lounge'
    assert any(event['kind'] == 'family_travel_started' for event in travel_events)

    for _ in range(5):
        if state['people'][guardian['id']]['location'] == 'lounge':
            break
        state, arrived_events = evolve_moment_v9(state, [])
        travel_events.extend(arrived_events)

    assert state['people'][guardian['id']]['location'] == 'lounge'
    assert state['people'][guardian['id']]['activity'] is None
    assert not any(event['kind'] == 'rest_started' for event in travel_events)


def test_temporary_care_trip_keeps_caregivers_own_dependent_in_family_response():
    state = scenario_for_version(14, 1005)
    dependent = next(person for person in state['people'].values()
                     if person['role'] == 'guest' and 7 <= person.get('age', 18) <= 12)
    caregiver = state['people'][dependent['guardians'][0]]
    cared_child = next(person for person in state['people'].values()
                       if person['role'] == 'guest' and 7 <= person.get('age', 18) <= 12
                       and person['family_id'] != dependent['family_id'])
    caregiver['location'] = dependent['location'] = cared_child['location'] = 'lobby'
    caregiver['temporary_care'] = {'id': 'care-1005', 'child_id': cared_child['id'],
                                   'caregiver_id': caregiver['id'], 'status': 'active',
                                   'original_guardian_id': cared_child['guardians'][0]}
    cared_child['temporary_caregiver_id'] = caregiver['id']
    caregiver['next_decision_at'] = state['time']
    for other in state['people'].values():
        if other['id'] not in (caregiver['id'], dependent['id'], cared_child['id']):
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True

    option = next(item for item in available_decisions_v9(state, caregiver['id'])
                  if item.get('kind') == 'family_travel_proposal'
                  and item.get('purpose') == 'temporary_care'
                  and item.get('care_child_id') == cared_child['id'])
    assert option['additional_participant_ids'] == [cared_child['id']]
    proposal = SimpleNamespace(request={'person_id': caregiver['id']},
                               answer={'option_id': option['id']}, request_id='care-family-proposal')
    state, events = evolve_moment_v9(state, [proposal])
    request = next(item for item in state['family_travel_requests'].values()
                   if item.get('purpose') == 'temporary_care')
    assert request['status'] == 'awaiting_child_responses'
    assert request['purpose'] == 'temporary_care'
    assert cared_child['id'] in request['automatically_included_ids']
    assert dependent['id'] in request['response_ids']

    follow = next(item for item in available_decisions_v9(state, dependent['id'])
                  if item.get('kind') == 'family_travel_response'
                  and item['id'] == 'family_travel:follow')
    child_decision = SimpleNamespace(request={'person_id': dependent['id']},
                                     answer={'option_id': follow['id']}, request_id='care-family-follow')
    state, travel_events = evolve_moment_v9(state, [child_decision])
    journey = next(item for item in state['family_journeys'].values()
                   if item.get('request_id') == request['id'])
    current_request = state['family_travel_requests'][request['id']]

    assert journey['member_ids'] == sorted([caregiver['id'], dependent['id'], cared_child['id']])
    assert current_request.get('purpose') == 'temporary_care'
    assert any(event['kind'] in ('family_care_journey_started', 'family_reunion_search_started')
               and set(event['actors']) == set(journey['member_ids']) for event in travel_events), {
                   'care_events': [(event['kind'], event['actors'], event['location'])
                                   for event in travel_events
                                   if 'care' in event['kind'] or 'reunion' in event['kind']],
                   'care_id': current_request.get('care_id'),
                   'guardian_id': current_request.get('guardian_id'),
                   'care': state['people'][caregiver['id']].get('temporary_care')}


def test_pending_family_travel_request_suppresses_new_temporary_care_proposals():
    state = scenario_for_version(14, 1008)
    dependent = next(person for person in state['people'].values()
                     if person['role'] == 'guest' and 7 <= person.get('age', 18) <= 12)
    caregiver = state['people'][dependent['guardians'][0]]
    cared_child = next(person for person in state['people'].values()
                       if person['role'] == 'guest' and 7 <= person.get('age', 18) <= 12
                       and person['family_id'] != dependent['family_id'])
    caregiver['location'] = dependent['location'] = cared_child['location'] = 'lobby'
    caregiver['temporary_care'] = {'id': 'care-1008', 'child_id': cared_child['id'],
                                   'caregiver_id': caregiver['id'], 'status': 'active',
                                   'original_guardian_id': cared_child['guardians'][0]}
    cared_child['temporary_caregiver_id'] = caregiver['id']
    caregiver['next_decision_at'] = state['time']
    for other in state['people'].values():
        if other['id'] not in (caregiver['id'], dependent['id'], cared_child['id']):
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True

    first_proposal = next(option for option in available_decisions_v9(state, caregiver['id'])
                          if option.get('kind') == 'family_travel_proposal'
                          and option.get('purpose') == 'temporary_care'
                          and option.get('destination') == 'lounge')
    decision = SimpleNamespace(request={'person_id': caregiver['id']},
                               answer={'option_id': first_proposal['id']}, request_id='pending-care-trip')
    state, _ = evolve_moment_v9(state, [decision])

    request = next(item for item in state['family_travel_requests'].values()
                   if item.get('purpose') == 'temporary_care')
    assert request['status'] == 'awaiting_child_responses'
    assert available_decisions_v9(state, caregiver['id']) == []
