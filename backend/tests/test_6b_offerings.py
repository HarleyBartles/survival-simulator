from types import SimpleNamespace

import pytest

from simulation.domain.versions import (CURRENT_SIMULATION_VERSION,
                                        SUPPORTED_SIMULATION_VERSIONS,
                                        functions_for_version, scenario_for_version)
from simulation.domain.v14.intentions import available_decisions_v14
from simulation.domain.v8.family_travel import present_dependents
from simulation.domain.v14.simulation import (_start_offering, advance_v14,
                                              evolve_moment_v14)
from simulation.domain.v4.scheduler import eligible_options_v4
from simulation.domain.v4.interruptions import capture_observations
from simulation.domain.v1.events import make_event
from simulation.domain.randomness import restore
from simulation.domain.v14.scheduler import prepare_decisions_v14


def test_v14_is_the_single_registered_snapshot_and_context_contract():
    assert CURRENT_SIMULATION_VERSION == 14
    assert SUPPORTED_SIMULATION_VERSIONS == (14,)
    state = scenario_for_version(14, 42)
    handler = functions_for_version(14)

    assert state['version'] == 14
    assert state['configuration']['context_semantics_version'] == handler['context_semantics_version']
    assert handler['simulation_version'] == 14
    with pytest.raises(ValueError, match='Unsupported snapshot version: 11'):
        functions_for_version(11)


def test_scenario_defines_stable_location_offerings_without_leaking_world_availability():
    state = scenario_for_version(14, 42)
    offerings = {offering['id']: offering for offering in state['location_offerings']}

    public = {'restaurant_meal', 'restaurant_drink', 'lounge_drink', 'lounge_television',
              'lounge_games', 'staff_rest'}
    bedroom = {f"{room}_{activity}" for index in range(1, 41)
               for room in [f'bedroom_{index}'] for activity in ('rest', 'sleep', 'reading')}
    assert set(offerings) == public | bedroom
    assert all(offering['duration_seconds'] > 0 for offering in offerings.values())
    assert offerings['restaurant_meal']['resource_costs'] == {'food': 1}
    assert offerings['restaurant_drink']['resource_costs'] == {'water_litres': 1}
    assert offerings['lounge_television']['requires_power'] is True
    assert offerings['bedroom_1_sleep']['effects'] == {'fatigue': -100}
    assert offerings['bedroom_1_reading']['effects'] == {'recreation': -35}
    assert offerings['restaurant_meal']['need_thresholds'] == {'hunger': 150}
    assert offerings['lounge_games']['location_id'] == 'lounge'
    assert state['resources']['food'] == 2100
    assert state['resources']['water_litres'] == 3000
    assert state['configuration']['motion_observation_base_salience'] == 1.0
    assert state['configuration']['motion_relevant_salience_multiplier'] == 3.0
    assert state['configuration']['motion_active_attention_fraction'] == 0.5
    assert all('available' not in item and 'stock' not in item
               for item in offerings.values())
    assert all('food' not in person['known_offerings'][0]
               for person in state['people'].values() if person['known_offerings'])


def test_offering_knowledge_is_public_or_owner_scoped_and_sourced():
    state = scenario_for_version(14, 42)
    by_id = {person['id']: person for person in state['people'].values()}
    public = {'restaurant_meal', 'restaurant_drink', 'lounge_drink',
              'lounge_television', 'lounge_games'}

    for person in by_id.values():
        known = {item['offering_id']: item for item in person['known_offerings']}
        assert public.issubset(known)
        assert all(item['source'] and item['observed_at'] == 0 for item in known.values())
        assert 'offering_observations' in person
    all_bedroom_offerings = {f'bedroom_{index}_{activity}' for index in range(1, 41)
                             for activity in ('rest', 'sleep', 'reading')}
    for guest in (person for person in by_id.values() if person['role'] == 'guest'):
        known = {item['offering_id'] for item in guest['known_offerings']}
        expected = {f"{guest['bedroom']}_{activity}" for activity in ('rest', 'sleep', 'reading')}
        assert expected.issubset(known)
        assert not (known & {offering_id for offering_id in all_bedroom_offerings
                             if offering_id not in expected})
    for staff in (person for person in by_id.values() if person['role'] != 'guest'):
        known = {item['offering_id'] for item in staff['known_offerings']}
        assert 'staff_rest' in known
        assert not any(item.startswith('bedroom_') for item in known)


def test_jev_context_projects_only_known_offerings_not_live_stock_or_power():
    state = scenario_for_version(14, 42)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person['bedroom'] == 'bedroom_1')
    state['resources']['food'] = 0
    state['resources']['water_litres'] = 0
    state['resources']['power'] = False

    context = functions_for_version(14)['perceive'](state, guest['id'])
    known = {item['id'] for item in context['known_offerings']}

    assert {'restaurant_meal', 'lounge_television', 'bedroom_1_sleep'} <= known
    assert not any(item.startswith('bedroom_2_') for item in known)
    assert context['offering_observations'] == {}
    assert all('available' not in item and 'stock' not in item and 'power_state' not in item
               for item in context['known_offerings'])


def test_unrelated_arrival_is_recorded_without_waking_or_interrupting_diner():
    state = scenario_for_version(14, 42)
    observer = next(person for person in state['people'].values() if person['role'] == 'guest')
    arriver = next(person for person in state['people'].values()
                   if person['role'] == 'guest' and person['id'] != observer['id'])
    observer['location'] = arriver['location'] = 'restaurant'
    observer['activity'] = {'id': 'meal-1', 'kind': 'eating', 'status': 'active',
                            'started_at': 0, 'ends_at': 1800}
    observer['next_decision_at'] = 1800
    observer['pending_observations'] = []
    state['time'] = 30
    event = make_event(state, 'travel_arrived', [arriver['id']], 'restaurant',
                       {'destination': 'restaurant'})
    event['data']['observed_by'] = [observer['id']]

    capture_observations(state, [event])

    assert any(item.get('event_id') == event['id'] for item in observer['history'])
    assert observer['pending_observations'] == []
    assert observer['next_decision_at'] == 1800
    assert observer['activity']['status'] == 'active'
    assert eligible_options_v4(state, observer['id']) is None


def test_arrival_attention_is_deterministic_and_shared_attention_falls_with_crowd():
    def noticed_count(observer_count, active=False):
        state = scenario_for_version(14, 45)
        participants = list(state['people'].values())[:observer_count + 1]
        arriver, *observers = participants
        for person in state['people'].values():
            person['location'] = 'lobby'
        arriver['location'] = 'restaurant'
        for observer in observers:
            observer['location'] = 'restaurant'
        if active:
            observers[0]['activity'] = {'id': 'meal-attention', 'kind': 'eating',
                                       'status': 'active', 'started_at': 0, 'ends_at': 1000}
        count = 0
        for _ in range(200):
            event = make_event(state, 'travel_arrived', [arriver['id']], 'restaurant',
                               {'destination': 'restaurant'})
            capture_observations(state, [event])
            count += observers[0]['id'] in event['data'].get('observed_by', [])
        return count

    less_crowded = noticed_count(2)
    crowded = noticed_count(20)
    assert less_crowded > crowded
    assert less_crowded == noticed_count(2)
    assert crowded == noticed_count(20)
    assert less_crowded > noticed_count(2, active=True)


def test_unobserved_room_entry_outcome_is_not_broadcast_to_every_occupant():
    state = scenario_for_version(14, 46)
    observer = next(person for person in state['people'].values() if person['role'] == 'guest')
    entrant = next(person for person in state['people'].values()
                   if person['role'] == 'housekeeping')
    observer['location'] = entrant['location'] = 'bedroom_1'
    event = make_event(state, 'staff_room_entered', [entrant['id']], 'bedroom_1',
                       {'room_id': 'bedroom_1', 'purpose': 'work_access'})

    assert not any(item.get('event_id') == event['id'] for item in observer['history'])


def test_arrival_of_explicit_companionship_target_interrupts_diner_for_decision():
    state = scenario_for_version(14, 43)
    observer = next(person for person in state['people'].values() if person['role'] == 'guest')
    arriver = next(person for person in state['people'].values()
                   if person['role'] == 'guest' and person['id'] != observer['id'])
    observer['location'] = arriver['location'] = 'restaurant'
    observer['activity'] = {'id': 'meal-2', 'kind': 'eating', 'status': 'active',
                            'started_at': 0, 'ends_at': 1800}
    observer['next_decision_at'] = 1800
    observer['intention'] = {'id': 'meet-companion', 'kind': 'companionship',
                             'target': arriver['id'], 'status': 'active'}
    state['time'] = 40
    event = make_event(state, 'travel_arrived', [arriver['id']], 'restaurant',
                       {'destination': 'restaurant'})
    event['data']['observed_by'] = [observer['id']]

    capture_observations(state, [event])

    assert any(item.get('event_id') == event['id'] for item in observer['pending_observations'])
    assert observer['activity']['status'] == 'interrupted'
    assert observer['next_decision_at'] == 40


def test_arrival_of_separated_family_member_prompts_reunion_decision():
    state = scenario_for_version(14, 44)
    observer = next(person for person in state['people'].values()
                    if person['role'] == 'guest' and (person.get('guardians') or person.get('dependents')))
    related_ids = observer.get('dependents') or observer.get('guardians')
    arriver_id = related_ids[0]
    arriver = state['people'][arriver_id]
    observer['location'] = arriver['location'] = 'restaurant'
    observer['family_separations'][arriver_id] = {
        'person_id': arriver_id, 'last_seen_location': 'corridor_1',
        'last_seen_at': 20, 'source_id': 'separation-event'}
    observer['next_decision_at'] = 1800
    observer['pending_observations'] = []
    state['time'] = 50
    event = make_event(state, 'travel_arrived', [arriver_id], 'restaurant',
                       {'destination': 'restaurant'})
    event['data']['observed_by'] = [observer['id']]

    capture_observations(state, [event])

    assert any(item.get('event_id') == event['id'] for item in observer['pending_observations'])
    assert arriver_id not in observer['family_separations']
    assert observer['next_decision_at'] == 50


def test_arrival_of_family_member_without_existing_separation_is_passive():
    state = scenario_for_version(14, 47)
    observer = next(person for person in state['people'].values()
                    if person['role'] == 'guest' and person.get('dependents'))
    arriver = state['people'][observer['dependents'][0]]
    observer['location'] = arriver['location'] = 'restaurant'
    observer['activity'] = {'id': 'family-meal', 'kind': 'eating', 'status': 'active',
                            'started_at': 0, 'ends_at': 1800}
    observer['next_decision_at'] = 1800
    observer['pending_observations'] = []
    state['time'] = 60
    event = make_event(state, 'travel_arrived', [arriver['id']], 'restaurant',
                       {'destination': 'restaurant'})
    event['data']['observed_by'] = [observer['id']]

    capture_observations(state, [event])

    assert any(item.get('event_id') == event['id'] for item in observer['history'])
    assert observer['pending_observations'] == []
    assert observer['next_decision_at'] == 1800
    assert observer['activity']['status'] == 'active'


def test_passive_material_event_is_recorded_without_interrupting_rest_or_waking_jev():
    state = scenario_for_version(14, 948)
    observer = state['people']['person_1']
    observer['location'] = 'lounge'
    observer['activity'] = {'id': 'rest-passive', 'kind': 'rest', 'status': 'active',
                            'started_at': 0, 'ends_at': 3600}
    observer['next_decision_at'] = 3600
    observer['pending_observations'] = []
    state['time'] = 30
    event = make_event(state, 'power_lost', [], 'lounge', {})

    resolved = capture_observations(state, [event])
    requests = prepare_decisions_v14(resolved)

    person = resolved['people'][observer['id']]
    assert any(item['event_id'] == event['id'] for item in person['history'])
    assert all(item.get('event_id') != event['id'] for item in person['pending_observations'])
    assert person['activity']['status'] == 'active'
    assert person['next_decision_at'] == 3600
    assert observer['id'] not in {request['person_id'] for request in requests}


def test_power_loss_stops_only_an_active_power_dependent_offering():
    state = scenario_for_version(14, 951)
    watcher = next(person for person in state['people'].values() if person['role'] == 'guest')
    watcher['location'] = 'lounge'
    started, _ = _start_offering(state, watcher['id'], 'lounge_television')
    state = started
    watcher = state['people'][watcher['id']]
    watcher['next_decision_at'] = watcher['activity']['ends_at']
    state['time'] = 30
    state['resources']['power'] = False
    event = make_event(state, 'power_lost', [], 'lounge', {})
    events = [event]

    resolved = capture_observations(state, events)
    requests = prepare_decisions_v14(resolved)

    person = resolved['people'][watcher['id']]
    request = next(item for item in requests if item['person_id'] == watcher['id'])
    assert person['activity'] is None
    assert person.get('approach') is None
    assert person['next_decision_at'] == state['time']
    assert any(item['event_id'] == event['id'] for item in person['pending_observations'])
    assert any(item['kind'] == 'offering_interrupted'
               and item['data']['source_event_id'] == event['id']
               and item['data']['offering_id'] == 'lounge_television'
               for item in events)
    assert not any(option.get('offering_id') == 'lounge_television'
                   for option in request['options'])


def test_witnessed_immediate_threat_interrupts_rest_with_source_linked_response_choices():
    state = scenario_for_version(14, 950)
    observer, target = state['people']['person_1'], state['people']['person_2']
    observer['location'] = target['location'] = 'lounge'
    observer['intention'] = {'id': 'intent-safety', 'kind': 'safety', 'target': 'room_1',
                             'status': 'active', 'started_at': 0, 'reason': 'seeking shelter'}
    observer['activity'] = {'id': 'rest-threat', 'kind': 'rest', 'status': 'active',
                            'started_at': 0, 'ends_at': 3600}
    observer['next_decision_at'] = 3600
    observer['pending_observations'] = []
    target['infection'] = {'status': 'turned', 'turn_at': 20}
    state['time'] = 40
    event = make_event(state, 'turned', [target['id']], 'lounge', {})

    resolved = capture_observations(state, [event])
    request = next(item for item in prepare_decisions_v14(resolved)
                   if item['person_id'] == observer['id'])
    person = resolved['people'][observer['id']]

    assert any(item['event_id'] == event['id'] for item in person['history'])
    assert any(item['event_id'] == event['id'] for item in person['pending_observations'])
    assert person['activity']['status'] == 'interrupted'
    assert person['next_decision_at'] == state['time']
    assert any(option['id'] == 'continue' for option in request['options'])
    assert any(option['id'] == 'hide' for option in request['options'])


def test_threat_resolution_wakes_only_observer_with_matching_active_concern():
    state = scenario_for_version(14, 949)
    concerned, unconcerned, target = (state['people'][person_id]
                                      for person_id in ('person_1', 'person_2', 'person_3'))
    for person in (concerned, unconcerned):
        person['location'] = 'lounge'
        person['activity'] = {'id': f"rest-{person['id']}", 'kind': 'rest', 'status': 'active',
                              'started_at': 0, 'ends_at': 3600}
        person['next_decision_at'] = 3600
        person['pending_observations'] = []
    target['location'] = 'lounge'
    concerned['concerns'] = [{'id': f"local_threat:{target['id']}", 'kind': 'local_threat',
                              'subject': target['id'], 'status': 'active', 'started_at': 10,
                              'evidence': ['event-threat']}]
    unconcerned['concerns'] = []
    state['time'] = 40
    event = make_event(state, 'attacker_stopped', [target['id']], 'lounge',
                       {'target': target['id']})

    resolved = capture_observations(state, [event])
    requests = prepare_decisions_v14(resolved)
    requested_ids = {request['person_id'] for request in requests}

    for observer in (concerned, unconcerned):
        person = resolved['people'][observer['id']]
        assert any(item['event_id'] == event['id'] for item in person['history'])
    assert any(item['event_id'] == event['id']
               for item in resolved['people'][concerned['id']]['pending_observations'])
    assert not any(item.get('event_id') == event['id']
                   for item in resolved['people'][unconcerned['id']]['pending_observations'])
    assert concerned['id'] in requested_ids
    assert unconcerned['id'] not in requested_ids


def test_same_boundary_motion_attention_is_independent_of_event_order(monkeypatch):
    import simulation.domain.v4.interruptions as interruptions

    monkeypatch.setattr(interruptions, '_motion_notice_roll',
                        lambda _state, event, _person_id: {'arrival-a': 0.0,
                                                           'arrival-b': 0.75}[event['id']])

    def run_in_order(event_order):
        state = scenario_for_version(14, 48)
        observer, arriving_a, arriving_b = list(state['people'].values())[:3]
        for person in state['people'].values():
            person['location'] = 'bedroom_1'
        for person in (observer, arriving_a, arriving_b):
            person['location'] = 'restaurant'
            person['guardians'] = []
            person['dependents'] = []
        observer['knowledge'] = []
        observer['relationships'] = []
        arriving_a['activity'] = {'kind': 'travel', 'status': 'travelling'}
        arriving_b['activity'] = {'kind': 'travel', 'status': 'travelling'}
        observer['activity'] = {'id': 'active-meal', 'kind': 'eating', 'status': 'active',
                                'started_at': 0, 'ends_at': 1800}
        observer['next_decision_at'] = 1800
        observer['intention'] = {'id': 'meet-a', 'kind': 'companionship',
                                 'target': arriving_a['id'], 'status': 'active'}
        state['time'] = 60
        events = {
            'arrival-a': make_event(state, 'travel_arrived', [arriving_a['id']], 'restaurant',
                                    {'destination': 'restaurant'}),
            'arrival-b': make_event(state, 'travel_arrived', [arriving_b['id']], 'restaurant',
                                    {'destination': 'restaurant'}),
        }
        for event_id, event in events.items():
            event['id'] = event_id

        capture_observations(state, [events[event_id] for event_id in event_order])
        return ({event_id: events[event_id]['data']['observed_by'] for event_id in events},
                observer['activity']['status'], observer['pending_observations'])

    forward = run_in_order(('arrival-a', 'arrival-b'))
    reverse = run_in_order(('arrival-b', 'arrival-a'))

    assert forward == reverse
    assert forward[0]['arrival-a']
    assert forward[0]['arrival-b'] == []
    assert forward[1] == 'interrupted'


def test_v14_needs_have_bounded_seeded_values_and_an_explicit_normalized_scale():
    state = scenario_for_version(14, 42)
    contract = functions_for_version(14)['perceive'](state, 'person_1')['decision_contract']
    recreation = contract['fields']['person.needs.recreation']

    assert all(200 <= person['needs']['hunger'] <= 450 for person in state['people'].values())
    assert all(100 <= person['needs']['thirst'] <= 300 for person in state['people'].values())
    assert all(0 <= person['needs']['fatigue'] <= 15 for person in state['people'].values())
    assert all(0 <= person['needs']['recreation'] <= 10 for person in state['people'].values())
    assert state['configuration']['need_rates_per_hour'] == {
        'hunger': 60, 'thirst': 35, 'fatigue': 5, 'recreation': 3}
    assert state['configuration']['urgent_need_thresholds'] == {
        'hunger': 500, 'thirst': 400, 'fatigue': 100, 'recreation': 30}
    assert recreation['range'] == [0, 1]
    assert recreation['source_range'] == [0, 100]
    assert recreation['normalization'] == 'raw / 100'
    assert 'unmet leisure' in recreation['direction']


def test_choices_use_known_offerings_and_need_thresholds_without_revealing_stock():
    state = scenario_for_version(14, 21)
    guest = state['people']['person_1']
    guest['location'] = 'restaurant'
    guest['needs'].update({'hunger': 150, 'thirst': 119, 'recreation': 29})
    state['resources']['food'] = 0
    state['resources']['water_litres'] = 0
    state['resources']['power'] = False

    options = available_decisions_v14(state, guest['id'])

    meal = next(option for option in options if option.get('offering_id') == 'restaurant_meal')
    assert meal['kind'] == 'offering_use'
    assert meal['location_id'] == 'restaurant'
    assert not any(option.get('offering_id') == 'restaurant_drink' for option in options)
    assert not any(option.get('kind') in ('recreation', 'recreation_travel')
                   or option.get('approach') in ('seek_food', 'rest_here', 'find_room')
                   for option in options)


def test_remote_offering_travel_is_route_and_age_bounded():
    state = scenario_for_version(14, 21)
    child, guardian = state['people']['person_4'], state['people']['person_3']
    child['needs']['hunger'] = guardian['needs']['hunger'] = 500
    child['location'] = guardian['location'] = 'bedroom_2'

    child_options = available_decisions_v14(state, child['id'])
    guardian_options = available_decisions_v14(state, guardian['id'])

    assert child['age'] < 13
    assert not any(option.get('kind') == 'offering_travel' for option in child_options)
    proposal = next(option for option in guardian_options
                    if option.get('kind') == 'family_travel_proposal'
                    and option.get('offering_id') == 'restaurant_meal')
    assert proposal['destination'] == 'restaurant'
    assert proposal['purpose'] == 'offering'
    assert proposal['selected_option']['offering_id'] == 'restaurant_meal'
    assert proposal['alternate_destinations'] == []
    assert child['id'] in present_dependents(state, guardian['id'])


def test_person_specific_unavailability_suppresses_only_that_offering():
    state = scenario_for_version(14, 22)
    guest = state['people']['person_1']
    guest['location'] = 'lounge'
    guest['needs']['thirst'] = 400
    guest['offering_observations']['lounge_drink'] = {
        'status': 'unavailable', 'observed_at': 10, 'source_event_id': 'event-empty-lounge'}

    options = available_decisions_v14(state, guest['id'])

    assert not any(option.get('offering_id') == 'lounge_drink' for option in options)
    assert any(option.get('offering_id') == 'restaurant_drink'
               and option.get('kind') == 'offering_travel' for option in options)


def test_offering_travel_requires_personal_place_and_route_knowledge():
    state = scenario_for_version(14, 23)
    guest = state['people']['person_1']
    guest['needs']['thirst'] = 400
    guest['location'] = 'lounge'
    guest['known_offerings'] = [item for item in guest['known_offerings']
                                if item['offering_id'] != 'restaurant_drink']

    assert not any(option.get('offering_id') == 'restaurant_drink'
                   for option in available_decisions_v14(state, guest['id']))
    guest['known_offerings'].append({'offering_id': 'restaurant_drink',
                                     'source': 'hotel_orientation', 'observed_at': 0})
    guest['known_connections'] = []
    assert not any(option.get('offering_id') == 'restaurant_drink'
                   for option in available_decisions_v14(state, guest['id']))


def test_offering_choice_competes_with_staff_duty_without_replacing_it():
    state = scenario_for_version(14, 24)
    staff = next(person for person in state['people'].values()
                 if person['role'] == 'housekeeping')
    staff['location'] = 'restaurant'
    staff['intention'] = {'id': 'duty-1', 'kind': 'duty', 'status': 'active',
                          'reason': 'Continue the scheduled hotel duty'}
    staff['needs']['hunger'] = 500

    options = available_decisions_v14(state, staff['id'])

    assert any(option.get('offering_id') == 'restaurant_meal' for option in options)
    assert staff['intention']['kind'] == 'duty'
    assert any(option.get('intention_kind') == 'safety' for option in options)


def test_staff_can_meet_a_need_then_reconsider_their_existing_duty():
    state = scenario_for_version(14, 92)
    staff = next(person for person in state['people'].values()
                 if person['role'] == 'housekeeping')
    staff['location'] = 'restaurant'
    staff['needs']['hunger'] = 500
    staff['intention'] = {'id': 'duty-92', 'kind': 'duty', 'status': 'active',
                          'reason': 'Continue scheduled work'}
    staff['next_decision_at'] = state['time']
    for other in state['people'].values():
        if other['id'] != staff['id']:
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True
    meal = next(option for option in available_decisions_v14(state, staff['id'])
                if option.get('offering_id') == 'restaurant_meal')

    resolved, _ = evolve_moment_v14(state, [SimpleNamespace(
        request_id=staff['id'], request={'person_id': staff['id']},
        answer={'option_id': meal['id']})])

    after = resolved['people'][staff['id']]
    assert resolved['time'] == 1800
    assert after['intention']['id'] == 'duty-92'
    assert after['intention']['status'] == 'active'
    assert after['activity'] is None
    assert 'offering_completed' in after['decision_reasons']


def test_family_offering_travel_carries_selected_offering_into_the_journey():
    state = scenario_for_version(14, 21)
    guardian, child = state['people']['person_3'], state['people']['person_4']
    guardian['location'] = child['location'] = 'bedroom_2'
    guardian['needs']['hunger'] = 500
    proposal = next(option for option in available_decisions_v14(state, guardian['id'])
                    if option.get('kind') == 'family_travel_proposal'
                    and option.get('offering_id') == 'restaurant_meal')

    state, events = evolve_moment_v14(state, [SimpleNamespace(
        request_id=guardian['id'], request={'person_id': guardian['id']},
        answer={'option_id': proposal['id']})])

    journey = next(iter(state['family_journeys'].values()))
    assert journey['destination'] == 'restaurant'
    assert child['id'] in journey['member_ids']
    assert state['people'][guardian['id']]['approach']['offering_id'] == 'restaurant_meal'
    assert any(event['kind'] == 'family_travel_started' for event in events)

    arrived = state
    arrival_events = []
    for _ in range(5):
        if arrived['people'][guardian['id']]['location'] == 'restaurant':
            break
        guardian_activity = arrived['people'][guardian['id']]['activity']
        arrived, segment_events = advance_v14(
            arrived, guardian_activity['ends_at'], restore(arrived['random_state']))
        arrival_events.extend(segment_events)
    arrived_guardian = arrived['people'][guardian['id']]
    assert arrived_guardian['location'] == 'restaurant'
    assert arrived_guardian['activity']['kind'] == 'offering'
    assert arrived_guardian['activity']['offering_id'] == 'restaurant_meal'
    assert any(event['kind'] == 'offering_started'
               and event['actors'] == [guardian['id']]
               for event in arrival_events)


def test_meal_choice_consumes_shared_food_and_completes_with_need_effect():
    state = scenario_for_version(14, 83)
    person = state['people']['person_1']
    person['location'] = 'restaurant'
    person['needs']['hunger'] = 500
    person['next_decision_at'] = state['time']
    for other in state['people'].values():
        if other['id'] != person['id']:
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True
    meal = next(option for option in available_decisions_v14(state, person['id'])
                if option.get('offering_id') == 'restaurant_meal')

    resolved, events = evolve_moment_v14(state, [SimpleNamespace(
        request_id=person['id'], request={'person_id': person['id']},
        answer={'option_id': meal['id']})])

    assert resolved['time'] == 1800
    assert resolved['resources']['food'] == state['resources']['food'] - 1
    assert resolved['people'][person['id']]['needs']['hunger'] < 500
    assert any(event['kind'] == 'offering_completed'
               and event['data']['offering_id'] == 'restaurant_meal' for event in events)


def test_remote_offering_choice_starts_travel_before_the_activity():
    state = scenario_for_version(14, 86)
    person = state['people']['person_1']
    person['location'] = 'lounge'
    person['needs']['hunger'] = 500
    person['next_decision_at'] = state['time']
    for other in state['people'].values():
        if other['id'] != person['id']:
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True
    trip = next(option for option in available_decisions_v14(state, person['id'])
                if option.get('kind') == 'offering_travel'
                and option.get('offering_id') == 'restaurant_meal')

    resolved, events = evolve_moment_v14(state, [SimpleNamespace(
        request_id=person['id'], request={'person_id': person['id']},
        answer={'option_id': trip['id']})])

    traveler = resolved['people'][person['id']]
    assert traveler['activity']['kind'] == 'travel'
    assert traveler['activity']['target'] == 'restaurant'
    assert traveler['needs']['hunger'] == 500
    assert not any(event['kind'] == 'offering_started' for event in events)

    arrived, arrival_events = advance_v14(
        resolved, traveler['activity']['ends_at'], restore(resolved['random_state']))

    assert arrived['people'][person['id']]['location'] == 'restaurant'
    assert arrived['people'][person['id']]['activity']['kind'] == 'offering'
    assert any(event['kind'] == 'offering_started'
               and event['data']['offering_id'] == 'restaurant_meal'
               for event in arrival_events)
    completed, completion_events = advance_v14(
        arrived, arrived['people'][person['id']]['activity']['ends_at'],
        restore(arrived['random_state']))
    assert completed['people'][person['id']]['needs']['hunger'] < 500
    assert any(event['kind'] == 'offering_completed'
               and event['data']['offering_id'] == 'restaurant_meal'
               for event in completion_events)


def test_public_offering_records_only_visible_co_present_observers():
    state = scenario_for_version(14, 95)
    user = state['people']['person_1']
    witness = state['people']['person_2']
    hidden = state['people']['person_3']
    user['location'] = witness['location'] = hidden['location'] = 'restaurant'
    user['needs']['hunger'] = 500
    user['next_decision_at'] = state['time']
    witness['next_decision_at'] = hidden['next_decision_at'] = 100000
    hidden['hidden'] = True
    for other in state['people'].values():
        if other['id'] not in (user['id'], witness['id'], hidden['id']):
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True
    meal = next(option for option in available_decisions_v14(state, user['id'])
                if option.get('offering_id') == 'restaurant_meal')

    resolved, events = evolve_moment_v14(state, [SimpleNamespace(
        request_id=user['id'], request={'person_id': user['id']},
        answer={'option_id': meal['id']})])

    start = next(event for event in events if event['kind'] == 'offering_started')
    observed = resolved['people'][witness['id']]['pending_observations']
    witness_history = resolved['people'][witness['id']]['history']
    assert start['data']['participant_ids'] == [user['id']]
    assert start['data']['observed_by'] == [witness['id']]
    assert not any(item.get('event_id') == start['id'] for item in observed)
    assert eligible_options_v4(resolved, witness['id'], options_for=available_decisions_v14) is None
    assert all(item.get('event_id') != start['id'] for item in observed)
    assert any(item['event_id'] == start['id'] and start['id'] in item['evidence']
               and item['participants'] == [user['id']] for item in witness_history)
    assert resolved['people'][witness['id']]['next_decision_at'] == 100000
    assert not any(item.get('event_id') == start['id']
                   for item in resolved['people'][hidden['id']]['pending_observations'])


def test_interrupted_person_is_not_offered_an_offering_while_one_is_active():
    state = scenario_for_version(14, 96)
    person = state['people']['person_1']
    person['location'] = 'restaurant'
    person['needs']['hunger'] = 600
    person['next_decision_at'] = state['time']
    for other in state['people'].values():
        if other['id'] != person['id']:
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True
    person['pending_observations'] = [{'event_id': 'urgent-hunger', 'kind': 'urgent_need',
                                       'time': state['time'], 'needs': ['hunger']}]
    active, _ = _start_offering(state, person['id'], 'restaurant_meal')
    diner = active['people'][person['id']]
    assert not any(item.get('event_id') == 'urgent-hunger'
                   for item in diner['pending_observations'])
    diner['next_decision_at'] = active['time']
    diner['pending_observations'].append({'event_id': 'arrival-event', 'kind': 'person_arrived',
                                          'time': active['time'], 'location': 'restaurant'})

    options = available_decisions_v14(active, person['id'])

    assert diner['activity']['status'] == 'active'
    assert not any(option.get('offering_id') == 'restaurant_meal' for option in options)


def test_frozen_meal_choice_fails_if_shared_food_was_taken_first():
    state = scenario_for_version(14, 84)
    person = state['people']['person_1']
    person['location'] = 'restaurant'
    person['needs']['hunger'] = 500
    person['next_decision_at'] = state['time']
    for other in state['people'].values():
        if other['id'] != person['id']:
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True
    meal = next(option for option in available_decisions_v14(state, person['id'])
                if option.get('offering_id') == 'restaurant_meal')
    state['resources']['food'] = 0

    resolved, events = evolve_moment_v14(state, [SimpleNamespace(
        request_id=person['id'], request={'person_id': person['id']},
        answer={'option_id': meal['id']})])

    failed = resolved['people'][person['id']]
    assert resolved['resources']['food'] == 0
    assert failed['needs']['hunger'] >= 500
    assert failed['offering_observations']['restaurant_meal']['status'] == 'unavailable'
    assert failed['attempts'][-1]['outcome'] == 'unavailable'
    assert any(event['kind'] == 'offering_unavailable'
               and event['data']['reason'] == 'resource' for event in events)


def test_two_people_contesting_last_meal_cannot_overdraw_or_both_benefit():
    from random import Random
    from simulation.domain.v4.travel import advance_v4

    state = scenario_for_version(14, 89)
    decisions = []
    for person_id in ('person_1', 'person_2'):
        person = state['people'][person_id]
        person['location'] = 'restaurant'
        person['needs']['hunger'] = 500
        person['next_decision_at'] = state['time']
        option = next(item for item in available_decisions_v14(state, person_id)
                      if item.get('offering_id') == 'restaurant_meal')
        decisions.append(SimpleNamespace(request_id=person_id,
                                         request={'person_id': person_id},
                                         answer={'option_id': option['id']}))
    state['resources']['food'] = 1

    resolved, events = evolve_moment_v14(state, decisions)

    assert resolved['resources']['food'] == 0
    assert resolved['people']['person_1']['activity']['kind'] == 'offering'
    assert resolved['people']['person_2']['needs']['hunger'] == 500
    assert [event['kind'] for event in events].count('offering_unavailable') == 1
    resolved['people']['person_2']['next_decision_at'] = 100000
    resolved, completed = advance_v4(resolved, 1800, Random(89))
    assert resolved['people']['person_1']['needs']['hunger'] < 500
    assert resolved['people']['person_2']['needs']['hunger'] == 500
    assert any(event['kind'] == 'offering_completed' for event in completed)


def test_interrupted_meal_keeps_only_effect_earned_from_elapsed_progress():
    from random import Random
    from simulation.domain.v4.rules import _cancel_travel
    from simulation.domain.v4.travel import advance_v4
    from simulation.domain.v14.simulation import _start_offering

    state = scenario_for_version(14, 91)
    person = state['people']['person_1']
    person['location'] = 'restaurant'
    person['needs']['hunger'] = 500
    _start_offering(state, person['id'], 'restaurant_meal')

    partial, _ = advance_v4(state, 900, Random(91))
    interrupted_events = _cancel_travel(partial, partial['people'][person['id']], 'urgent_safety')
    after, later_events = advance_v4(partial, 1800, Random(92))

    assert partial['people'][person['id']]['needs']['hunger'] == 250
    assert any(event['kind'] == 'activity_interrupted'
               and event['data']['activity']['progress_seconds'] == 900
               for event in interrupted_events)
    assert after['people'][person['id']]['needs']['hunger'] == 250
    assert not any(event['kind'] == 'offering_completed' for event in later_events)


def test_replaying_the_same_offering_decision_reproduces_state_and_events():
    from copy import deepcopy

    state = scenario_for_version(14, 93)
    person = state['people']['person_1']
    person['location'] = 'restaurant'
    person['needs']['hunger'] = 500
    person['need_elapsed'] = 0
    person['next_decision_at'] = state['time']
    for other in state['people'].values():
        if other['id'] != person['id']:
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True
    meal = next(option for option in available_decisions_v14(state, person['id'])
                if option.get('offering_id') == 'restaurant_meal')
    decision = SimpleNamespace(request_id=person['id'],
                               request={'person_id': person['id']},
                               answer={'option_id': meal['id']})

    first_state, first_events = evolve_moment_v14(deepcopy(state), [decision])
    replay_state, replay_events = evolve_moment_v14(deepcopy(state), [decision])

    assert replay_state == first_state
    assert replay_events == first_events


def test_known_television_fails_at_use_when_power_is_unavailable():
    state = scenario_for_version(14, 87)
    person = state['people']['person_1']
    person['location'] = 'lounge'
    person['needs']['recreation'] = 40
    person['next_decision_at'] = state['time']
    for other in state['people'].values():
        if other['id'] != person['id']:
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True
    television = next(option for option in available_decisions_v14(state, person['id'])
                      if option.get('offering_id') == 'lounge_television')
    state['resources']['power'] = False

    resolved, events = evolve_moment_v14(state, [SimpleNamespace(
        request_id=person['id'], request={'person_id': person['id']},
        answer={'option_id': television['id']})])

    unavailable = resolved['people'][person['id']]
    assert unavailable['activity'] is None
    assert unavailable['needs']['recreation'] == 40
    assert unavailable['offering_observations']['lounge_television']['status'] == 'unavailable'
    assert any(event['kind'] == 'offering_unavailable'
               and event['data']['reason'] == 'power' for event in events)


def test_known_game_offering_fails_if_required_equipment_is_missing():
    state = scenario_for_version(14, 90)
    person = state['people']['person_1']
    person['location'] = 'lounge'
    person['needs']['recreation'] = 40
    person['next_decision_at'] = state['time']
    for other in state['people'].values():
        if other['id'] != person['id']:
            other['next_decision_at'] = 100000
            other['pending_observations'] = []
            other['hidden'] = True
    games = next(option for option in available_decisions_v14(state, person['id'])
                 if option.get('offering_id') == 'lounge_games')
    state['locations']['lounge']['amenities'].remove('games')

    resolved, events = evolve_moment_v14(state, [SimpleNamespace(
        request_id=person['id'], request={'person_id': person['id']},
        answer={'option_id': games['id']})])

    unavailable = resolved['people'][person['id']]
    assert unavailable['activity'] is None
    assert unavailable['needs']['recreation'] == 40
    assert any(event['kind'] == 'offering_unavailable'
               and event['data']['reason'] == 'equipment' for event in events)


@pytest.mark.parametrize(('offering_id', 'location_id', 'role', 'need', 'duration', 'effect', 'cost'), [
    ('restaurant_meal', 'restaurant', 'guest', 'hunger', 1800, -500, {'food': 1}),
    ('restaurant_drink', 'restaurant', 'guest', 'thirst', 300, -250, {'water_litres': 1}),
    ('lounge_drink', 'lounge', 'guest', 'thirst', 300, -250, {'water_litres': 1}),
    ('lounge_television', 'lounge', 'guest', 'recreation', 1800, -35, {}),
    ('lounge_games', 'lounge', 'guest', 'recreation', 1800, -35, {}),
    ('staff_rest', 'staff', 'housekeeping', 'fatigue', 1200, -25, {}),
    ('bedroom_1_rest', 'bedroom_1', 'guest', 'fatigue', 1200, -25, {}),
    ('bedroom_1_sleep', 'bedroom_1', 'guest', 'fatigue', 28800, -100, {}),
    ('bedroom_1_reading', 'bedroom_1', 'guest', 'recreation', 1800, -35, {}),
])
def test_each_offering_applies_its_recorded_effect_over_its_duration(
        offering_id, location_id, role, need, duration, effect, cost):
    from simulation.domain.v14.simulation import _start_offering
    from simulation.domain.v4.travel import _accrue_activity_progress

    state = scenario_for_version(14, 88)
    person = (state['people']['person_1'] if role == 'guest'
              else next(item for item in state['people'].values() if item['role'] == role))
    person['location'] = location_id
    if need == 'recreation':
        person['needs'][need] = 80
    elif need == 'fatigue':
        person['needs'][need] = 80
    else:
        person['needs'][need] = 800
    before = person['needs'][need]
    offering = next(item for item in state['location_offerings'] if item['id'] == offering_id)
    assert offering['duration_seconds'] == duration
    assert offering['effects'][need] == effect
    assert offering['resource_costs'] == cost

    _start_offering(state, person['id'], offering_id)
    _accrue_activity_progress(state, state['time'] + offering['duration_seconds'])

    expected = max(0, before + offering['effects'][need])
    assert state['people'][person['id']]['needs'][need] == expected


def test_need_rates_advance_configured_values_and_only_recreation_is_capped():
    from random import Random
    from simulation.domain.v4.travel import _advance_elapsed, advance_v4

    state = scenario_for_version(14, 85)
    person = state['people']['person_1']
    person['needs'].update({'hunger': 500, 'thirst': 300, 'fatigue': 20, 'recreation': 99})
    person['need_elapsed'] = 0
    person['needs']['hunger'] = 490
    for other in state['people'].values():
        other['next_decision_at'] = 100000
        other['decision_reasons'] = []

    advanced, _ = _advance_elapsed(state, 3600)

    assert {name: advanced['people'][person['id']]['needs'][name]
            for name in ('hunger', 'thirst', 'fatigue', 'recreation')} == {
        'hunger': 550, 'thirst': 335, 'fatigue': 25, 'recreation': 100}
    advanced, events = advance_v4(state, 3600, Random(85))
    crossings = [event for event in events if event['kind'] == 'urgent_need'
                 and person['id'] in event['actors'] and 'hunger' in event['data']['needs']]
    assert len(crossings) == 1
    _, repeated = advance_v4(advanced, 7200, Random(86))
    assert not any(event['kind'] == 'urgent_need' and person['id'] in event['actors']
                   and 'hunger' in event['data']['needs'] for event in repeated)

    quiet = scenario_for_version(14, 94)
    for other in quiet['people'].values():
        other['next_decision_at'] = 100000
        other['needs']['hunger'] = 100
        other['need_elapsed'] = 0
    quiet, quiet_events = advance_v4(quiet, 3600, Random(94))
    assert quiet['time'] == 3600
    assert not any(event['kind'] == 'urgent_need' for event in quiet_events)
