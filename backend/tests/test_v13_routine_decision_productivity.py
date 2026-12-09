from types import SimpleNamespace

from simulation.domain.v14.intentions import available_decisions_v14
from simulation.domain.v14.scheduler import prepare_decisions_v14
from simulation.domain.v14.simulation import evolve_moment_v14
from simulation.domain.versions import scenario_for_version
from simulation.timing_eval.runner import run_scenario


def _decision_state(role, *, intention_kind, time=340, seed=61308):
    state = scenario_for_version(14, seed)
    state['time'] = time
    state['configuration']['duration_seconds'] = time + 600
    person = next(item for item in state['people'].values() if item['role'] == role)
    person.update({
        'location': 'restaurant' if role in ('receptionist', 'housekeeping') else 'lobby',
        'activity': None,
        'approach': None,
        'paused_intention': None,
        'next_decision_at': time,
        'decision_reasons': ['pursue_intention'],
        'pending_observations': [],
        'attempts': [],
    })
    person['intention'] = {
        'id': f'intent-{person["id"]}-test', 'kind': intention_kind, 'target': None,
        'status': 'active', 'started_at': 0,
        'reason': 'Attend to the hotel during the storm',
    }
    for other in state['people'].values():
        if other['id'] == person['id']:
            continue
        other['next_decision_at'] = time + 600
        other['decision_reasons'] = []
        other['pending_observations'] = []
    return state, person


def test_receptionist_needs_a_feasible_help_step_before_help_can_be_selected():
    state, receptionist = _decision_state('receptionist', intention_kind='duty')

    options = available_decisions_v14(state, receptionist['id'])

    assert 'change:help' not in {option['id'] for option in options}


def test_legacy_reception_option_is_not_offered_as_a_nonroad_request():
    state, guest = _decision_state('guest', intention_kind='help')
    guest['intention']['reason'] = 'Ask staff for help with a current need'

    options = available_decisions_v14(state, guest['id'])

    assert not any(option.get('approach') == 'ask_reception' for option in options)


def test_family_wrapped_reception_option_is_not_offered_without_typed_request():
    state, guardian = _guardian_state()
    guardian['intention']['kind'] = 'help'

    options = available_decisions_v14(state, guardian['id'])

    assert not any(option.get('approach') == 'ask_reception'
                   or option.get('selected_approach') == 'ask_reception'
                   for option in options)


def test_sourced_road_inquiry_still_creates_a_typed_reception_choice():
    state, guest = _guardian_state()
    guest['intention'] = {'id': 'intent-road-test', 'kind': 'help', 'target': None,
                          'status': 'active', 'started_at': 0,
                          'reason': 'Ask reception about the road'}
    guest['known_locations'] = list(state['locations'])
    guest['known_connections'] = [dict(edge) for edge in state['connections']]
    guest['road_inquiry'] = {
        'id': 'road-inquiry-test', 'status': 'open',
        'reason': 'The road closure has not been confirmed',
        'source_id': 'event-road-closure', 'created_at': state['time'] - 10,
    }

    options = available_decisions_v14(state, guest['id'])

    road_requests = [option for option in options
                     if option.get('selected_approach') == 'ask_reception']
    assert len(road_requests) == 1
    road_request = road_requests[0]
    assert road_request['topic'] == 'road'
    assert road_request['inquiry_id'] == guest['road_inquiry']['id']


def test_sourced_road_inquiry_without_dependents_stays_a_direct_choice():
    state, guest = _decision_state('guest', intention_kind='help')
    guest['dependents'] = []
    guest['known_locations'] = list(dict.fromkeys([*guest['known_locations'], 'reception']))
    guest['road_inquiry'] = {
        'id': 'road-inquiry-direct-test', 'status': 'open',
        'reason': 'The road closure has not been confirmed',
        'source_id': 'event-road-closure', 'created_at': state['time'] - 10,
    }

    options = available_decisions_v14(state, guest['id'])

    road_request = next(option for option in options
                        if option.get('approach') == 'ask_reception')
    assert road_request['topic'] == 'road'
    assert road_request['inquiry_id'] == guest['road_inquiry']['id']


def _guardian_state():
    state = scenario_for_version(14, 61308)
    state['time'] = 340
    guardian = next(person for person in state['people'].values()
                    if person['role'] == 'guest' and person['dependents'])
    guardian.update({'location': 'lobby', 'activity': None, 'approach': None,
                     'intention': {'id': 'intent-guardian-test', 'kind': 'safety',
                                   'target': None, 'status': 'active', 'started_at': 0,
                                   'reason': 'Stay safe with the children'},
                     'paused_intention': None, 'attempts': [],
                     'decision_reasons': ['pursue_intention'], 'pending_observations': [],
                     'known_locations': list(state['locations']),
                     'known_connections': [dict(edge) for edge in state['connections']]})
    for child_id in guardian['dependents']:
        state['people'][child_id].update({'location': 'lobby', 'age': 6})
    return state, guardian


def test_companionship_switch_is_kept_for_a_known_companion():
    state, guest = _decision_state('guest', intention_kind='safety')
    companion = state['people']['person_2']
    guest['location'] = companion['location'] = 'lobby'
    guest['known_locations'] = list(dict.fromkeys([*guest['known_locations'], 'lobby']))
    guest['relationships'] = [{'person_id': companion['id'], 'kind': 'companion'}]
    guest['known_person_locations'][companion['id']] = {'location': 'lobby', 'time': state['time']}

    options = available_decisions_v14(state, guest['id'])

    assert 'change:companionship' in {option['id'] for option in options}


def test_generated_treatment_action_keeps_a_feasible_help_intention():
    state, receptionist = _decision_state('receptionist', intention_kind='safety')
    patient = next(person for person in state['people'].values()
                   if person['role'] == 'guest' and person['age'] >= 18)
    for other in state['people'].values():
        other.update({'location': 'restaurant', 'next_decision_at': state['time'] + 600,
                      'pending_observations': [], 'decision_reasons': []})
    receptionist.update({'location': 'lobby', 'intention': {
        'id': 'intent-safety-active', 'kind': 'safety', 'target': None,
        'status': 'active', 'started_at': 0, 'reason': 'Stay safe'},
        'paused_intention': {'id': 'intent-help-paused', 'kind': 'help',
                             'target': None, 'status': 'paused', 'started_at': 0,
                             'reason': 'Help an injured guest'},
        'next_decision_at': state['time'], 'decision_reasons': ['pursue_intention'],
        'attempts': [], 'dependents': [], 'possessions': ['first_aid_kit'],
        'known_locations': ['lobby'], 'known_offerings': []})
    patient.update({'location': 'lobby', 'health': 'injured', 'hidden': False})
    state['work_tasks'] = {}

    options = available_decisions_v14(state, receptionist['id'])

    assert f"treat:{patient['id']}" in {option['id'] for option in options}
    assert 'change:help' in {option['id'] for option in options}
    resume = next(option for option in options
                  if option['id'] == 'resume_paused:abandon_active')
    decision = SimpleNamespace(request={'person_id': receptionist['id']},
                               answer={'option_id': resume['id']},
                               request_id='resume-treatment-help')

    updated, events = evolve_moment_v14(state, [decision])

    assert updated['people'][receptionist['id']]['intention']['kind'] == 'help'
    assert not any(event['kind'] == 'decision_review_deferred' for event in events)
    assert updated['time'] == state['time']
    assert f"treat:{patient['id']}" in {
        option['id'] for option in available_decisions_v14(updated, receptionist['id'])}


def test_guardian_can_resume_companionship_for_known_companion_room_visit():
    state, guardian = _guardian_state()
    companion = next(person for person in state['people'].values()
                     if person['age'] >= 18
                     and person['id'] not in [guardian['id'], *guardian['dependents']])
    room = next(location_id for location_id, location in state['locations'].items()
                if location['kind'] == 'bedroom'
                and location_id != guardian.get('bedroom'))
    companion.update({'location': room, 'hidden': False})
    guardian['relationships'] = [{'person_id': companion['id'], 'kind': 'companion'}]
    guardian['known_person_locations'] = {
        companion['id']: {'location': room, 'time': state['time'] - 40}}
    guardian['known_room_locations'][room] = {'source': 'observed'}
    guardian['paused_intention'] = {
        'id': 'intent-paused-companionship', 'kind': 'companionship',
        'target': companion['id'], 'status': 'paused', 'started_at': 0,
        'reason': 'Visit a known companion',
    }

    options = available_decisions_v14(state, guardian['id'])

    assert 'change:companionship' in {option['id'] for option in options}
    resume = next(option for option in options
                  if option['id'] == 'resume_paused:abandon_active')
    decision = SimpleNamespace(request={'person_id': guardian['id']},
                               answer={'option_id': resume['id']},
                               request_id='resume-room-companionship')

    updated, events = evolve_moment_v14(state, [decision])

    assert updated['people'][guardian['id']]['intention']['target'] == companion['id']
    assert not any(event['kind'] == 'decision_review_deferred' for event in events)
    assert updated['time'] == state['time']


def test_family_room_access_proposal_only_matches_its_companion_host():
    from simulation.domain.v14.intentions import _step_matches_intention

    state, guardian = _guardian_state()
    companion = next(person for person in state['people'].values()
                     if person['age'] >= 18
                     and person['id'] not in [guardian['id'], *guardian['dependents']])
    room = next(location_id for location_id, location in state['locations'].items()
                if location['kind'] == 'bedroom'
                and location_id != guardian.get('bedroom'))
    guardian['known_person_locations'] = {
        companion['id']: {'location': room, 'time': state['time'] - 40}}
    proposal = {'kind': 'family_travel_proposal', 'selected_approach': 'travel_to',
                'selected_target': 'corridor_1', 'purpose': 'room_access',
                'room_access_room_id': room, 'room_access_host_id': companion['id']}

    assert _step_matches_intention(state, proposal, 'companionship', companion['id'],
                                   guardian['id'])
    assert not _step_matches_intention(state, proposal, 'companionship', 'other-companion',
                                       guardian['id'])


def test_companionship_switch_is_not_kept_for_an_unknown_unavailable_companion():
    state, guest = _decision_state('guest', intention_kind='safety')
    companion = state['people']['person_2']
    guest['location'] = 'lobby'
    guest['relationships'] = [{'person_id': companion['id'], 'kind': 'companion'}]
    guest['known_person_locations'].pop(companion['id'], None)
    guest['knowledge'] = [item for item in guest['knowledge']
                          if item.get('person_id') != companion['id']]
    companion.update({'location': 'room_301', 'hidden': True})

    options = available_decisions_v14(state, guest['id'])

    assert 'change:companionship' not in {option['id'] for option in options}


def test_resuming_companionship_preserves_target_and_does_not_defer_a_valid_step():
    state, guest = _decision_state('guest', intention_kind='safety')
    companion = state['people']['person_2']
    guest['location'] = companion['location'] = 'lobby'
    guest['known_locations'] = list(dict.fromkeys([*guest['known_locations'], 'lobby']))
    guest['relationships'] = [{'person_id': companion['id'], 'kind': 'companion'}]
    guest['known_person_locations'][companion['id']] = {'location': 'lobby', 'time': state['time']}
    guest['paused_intention'] = {
        'id': f'intent-{guest["id"]}-companionship', 'kind': 'companionship',
        'target': companion['id'], 'status': 'paused', 'started_at': 0,
        'reason': 'Spend time with someone they care about',
    }
    resume = next(option for option in available_decisions_v14(state, guest['id'])
                  if option['id'] == 'resume_paused:abandon_active')
    decision = SimpleNamespace(request={'person_id': guest['id']},
                               answer={'option_id': resume['id']},
                               request_id='resume-companionship')

    updated, events = evolve_moment_v14(state, [decision])

    assert updated['people'][guest['id']]['intention']['target'] == companion['id']
    assert not any(event['kind'] == 'decision_review_deferred' for event in events)
    assert 'approach:ask_companion:person_2' in {
        option['id'] for option in available_decisions_v14(updated, guest['id'])}


def test_legacy_food_and_rest_actions_do_not_prevent_same_time_review_deferral():
    state, receptionist = _decision_state('receptionist', intention_kind='rest', time=340,
                                          seed=61308)
    receptionist['needs'] = {'hunger': 0, 'thirst': 0, 'fatigue': 0, 'recreation': 0}

    def alternate_unproductive_intentions(request):
        options = {option['id'] for option in request['options']}
        if 'change:food_water' in options:
            return 'change:food_water'
        if 'resume_paused:abandon_active' in options:
            return 'resume_paused:abandon_active'
        return request['options'][0]['id']

    result = run_scenario(state, clock_model='event_driven', step_seconds=None,
                          decision_policy=alternate_unproductive_intentions,
                          horizon_seconds=940)

    assert result['simulated_seconds'] == 940
    person_decisions = [item for item in result['decisions']
                        if item['person_id'] == receptionist['id']]
    assert 'change:food_water' not in [item['option_id'] for item in person_decisions]
    assert [item['time'] for item in person_decisions] == sorted(
        item['time'] for item in person_decisions)


def test_actual_rest_offering_counts_as_a_feasible_rest_step():
    from simulation.domain.v14.intentions import _step_matches_intention

    state, staff = _decision_state('housekeeping', intention_kind='duty')
    staff['location'] = 'staff'
    staff['known_offerings'] = [{'offering_id': 'staff_rest', 'location_id': 'staff'}]
    staff['needs']['fatigue'] = 30
    option = {'kind': 'offering_use', 'offering_id': 'staff_rest'}

    assert _step_matches_intention(state, option, 'rest')

    options = available_decisions_v14(state, staff['id'])

    assert 'change:rest' in {option['id'] for option in options}


def test_completed_first_aid_check_without_change_is_suppressed_until_retry_or_new_evidence():
    state, housekeeper = _decision_state('housekeeping', intention_kind='duty', time=205)
    housekeeper['location'] = 'staff'
    housekeeper['known_locations'].append('staff')
    housekeeper['attempts'] = [{
        'intention_id': housekeeper['intention']['id'], 'approach': 'check_first_aid',
        'target': 'staff', 'time': 200, 'outcome': 'completed', 'observed_change': None,
    }]

    options = available_decisions_v14(state, housekeeper['id'])
    assert 'approach:check_first_aid:staff' not in {option['id'] for option in options}

    housekeeper['knowledge'].append({'time': 201, 'kind': 'observation', 'topic': 'supplies',
                                     'claim': 'The first-aid kit was restocked'})
    changed_options = available_decisions_v14(state, housekeeper['id'])
    assert 'approach:check_first_aid:staff' in {option['id'] for option in changed_options}


def test_hidden_person_is_not_offered_an_unavailable_child_care_action():
    state = scenario_for_version(14, 61308)
    adult = state['people']['person_42']
    child = state['people']['person_12']
    adult.update({'age': 24, 'location': 'restaurant', 'hidden': True,
                  'activity': None, 'approach': None, 'temporary_care': None})
    adult['family_id'] = 'unrelated-adult'
    child.update({'age': 16, 'location': 'restaurant', 'hidden': False,
                  'temporary_caregiver_id': None, 'temporary_care': None,
                  'care_offers': [], 'family_id': 'unaccompanied-child'})
    for guardian_id in child.get('guardians', []):
        state['people'][guardian_id]['location'] = 'reception'
    for person in state['people'].values():
        person['temporary_care'] = None

    options = available_decisions_v14(state, adult['id'])

    assert not any(option.get('kind') == 'care_offer'
                   and option.get('child_id') == child['id'] for option in options)


def test_receptionist_does_not_oscillate_between_help_and_paused_duty_at_one_time():
    state, receptionist = _decision_state('receptionist', intention_kind='duty')

    def alternating_choice(request):
        option_ids = {option['id'] for option in request['options']}
        if 'change:help' in option_ids:
            return 'change:help'
        if 'resume_paused:abandon_active' in option_ids:
            return 'resume_paused:abandon_active'
        if 'offering:use:restaurant_meal' in option_ids:
            return 'offering:use:restaurant_meal'
        return request['options'][0]['id']

    result = run_scenario(state, clock_model='event_driven', step_seconds=None,
                          decision_policy=alternating_choice, horizon_seconds=940)

    assert result['simulated_seconds'] == 940
    person_decisions = [item for item in result['decisions']
                        if item['person_id'] == receptionist['id']]
    assert len(person_decisions) == 1
    assert person_decisions[0]['option_id'] == 'offering:use:restaurant_meal'


def test_resuming_an_intention_without_a_feasible_step_schedules_a_future_review():
    state, receptionist = _decision_state('receptionist', intention_kind='help')
    receptionist['intention']['reason'] = 'Help someone who needs it'
    receptionist['paused_intention'] = {
        'id': f'intent-{receptionist["id"]}-duty', 'kind': 'duty', 'target': None,
        'status': 'paused', 'started_at': 0,
        'reason': 'Attend to the hotel during the storm',
    }

    def resume_then_eat(request):
        option_ids = {option['id'] for option in request['options']}
        if 'resume_paused:abandon_active' in option_ids:
            return 'resume_paused:abandon_active'
        if 'offering:use:restaurant_meal' in option_ids:
            return 'offering:use:restaurant_meal'
        return request['options'][0]['id']

    result = run_scenario(state, clock_model='event_driven', step_seconds=None,
                          decision_policy=resume_then_eat, horizon_seconds=940)
    person_decisions = [item for item in result['decisions']
                        if item['person_id'] == receptionist['id']]

    assert result['simulated_seconds'] == 940
    assert [item['option_id'] for item in person_decisions] == [
        'resume_paused:abandon_active', 'offering:use:restaurant_meal',
    ]
    assert [item['time'] for item in person_decisions] == [340, 640]
    assert any(event['kind'] == 'decision_review_deferred'
               and event['actors'] == [receptionist['id']]
               and event['data']['review_at'] == 640
               for event in result['events'])


def test_intention_review_delay_is_independent_of_transient_scheduler_step():
    state, receptionist = _decision_state('receptionist', intention_kind='help')
    state['configuration']['routine_step_seconds'] = 1
    state['configuration']['intention_review_seconds'] = 300
    receptionist['paused_intention'] = {
        'id': f'intent-{receptionist["id"]}-duty', 'kind': 'duty', 'target': None,
        'status': 'paused', 'started_at': 0,
        'reason': 'Attend to the hotel during the storm',
    }
    resume = next(option for option in available_decisions_v14(state, receptionist['id'])
                  if option['id'] == 'resume_paused:abandon_active')
    decision = SimpleNamespace(request={'person_id': receptionist['id']},
                               answer={'option_id': resume['id']},
                               request_id='resume-under-short-step')

    _, events = evolve_moment_v14(state, [decision])

    deferred = next(event for event in events if event['kind'] == 'decision_review_deferred')
    assert deferred['data']['review_at'] == 640


def test_new_relevant_observation_interrupts_a_deferred_routine_review():
    state, receptionist = _decision_state('receptionist', intention_kind='help')
    receptionist['paused_intention'] = {
        'id': f'intent-{receptionist["id"]}-duty', 'kind': 'duty', 'target': None,
        'status': 'paused', 'started_at': 0,
        'reason': 'Attend to the hotel during the storm',
    }
    resume = next(option for option in available_decisions_v14(state, receptionist['id'])
                  if option['id'] == 'resume_paused:abandon_active')
    decision = SimpleNamespace(request={'person_id': receptionist['id']},
                               answer={'option_id': resume['id']}, request_id='resume-duty')

    state, _ = evolve_moment_v14(state, [decision])
    person = state['people'][receptionist['id']]
    assert person['next_decision_at'] == 640
    state['time'] = 341
    person['pending_observations'].append({
        'event_id': 'event-urgent-341', 'kind': 'turned', 'time': 341,
        'location': person['location'], 'description': 'A nearby person turned',
    })

    requests = prepare_decisions_v14(state)
    request = next(item for item in requests if item['person_id'] == receptionist['id'])

    assert 'perceived_event' in request['context']['decision_reasons']
    assert request['context']['observations'][0]['event_id'] == 'event-urgent-341'
