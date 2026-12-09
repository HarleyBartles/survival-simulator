from types import SimpleNamespace

from simulation.domain.v13.intentions import available_decisions_v13
from simulation.domain.v13.scheduler import prepare_decisions_v13
from simulation.domain.v13.simulation import evolve_moment_v13
from simulation.domain.versions import scenario_for_version
from simulation.timing_eval.runner import run_scenario


def _decision_state(role, *, intention_kind, time=340, seed=61308):
    state = scenario_for_version(13, seed)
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

    options = available_decisions_v13(state, receptionist['id'])

    assert 'change:help' not in {option['id'] for option in options}


def test_nonroad_request_to_reception_is_not_removed_as_road_information():
    state, guest = _decision_state('guest', intention_kind='help')
    guest['intention']['reason'] = 'Ask staff for help with a current need'

    options = available_decisions_v13(state, guest['id'])

    request = next(option for option in options
                   if option.get('approach') == 'ask_reception')
    assert request.get('topic') != 'road'


def test_completed_first_aid_check_without_change_is_suppressed_until_retry_or_new_evidence():
    state, housekeeper = _decision_state('housekeeping', intention_kind='duty', time=205)
    housekeeper['location'] = 'staff'
    housekeeper['known_locations'].append('staff')
    housekeeper['attempts'] = [{
        'intention_id': housekeeper['intention']['id'], 'approach': 'check_first_aid',
        'target': 'staff', 'time': 200, 'outcome': 'completed', 'observed_change': None,
    }]

    options = available_decisions_v13(state, housekeeper['id'])
    assert 'approach:check_first_aid:staff' not in {option['id'] for option in options}

    housekeeper['knowledge'].append({'time': 201, 'kind': 'observation', 'topic': 'supplies',
                                     'claim': 'The first-aid kit was restocked'})
    changed_options = available_decisions_v13(state, housekeeper['id'])
    assert 'approach:check_first_aid:staff' in {option['id'] for option in changed_options}


def test_hidden_person_is_not_offered_an_unavailable_child_care_action():
    state = scenario_for_version(13, 61308)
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

    options = available_decisions_v13(state, adult['id'])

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
    resume = next(option for option in available_decisions_v13(state, receptionist['id'])
                  if option['id'] == 'resume_paused:abandon_active')
    decision = SimpleNamespace(request={'person_id': receptionist['id']},
                               answer={'option_id': resume['id']},
                               request_id='resume-under-short-step')

    _, events = evolve_moment_v13(state, [decision])

    deferred = next(event for event in events if event['kind'] == 'decision_review_deferred')
    assert deferred['data']['review_at'] == 640


def test_new_relevant_observation_interrupts_a_deferred_routine_review():
    state, receptionist = _decision_state('receptionist', intention_kind='help')
    receptionist['paused_intention'] = {
        'id': f'intent-{receptionist["id"]}-duty', 'kind': 'duty', 'target': None,
        'status': 'paused', 'started_at': 0,
        'reason': 'Attend to the hotel during the storm',
    }
    resume = next(option for option in available_decisions_v13(state, receptionist['id'])
                  if option['id'] == 'resume_paused:abandon_active')
    decision = SimpleNamespace(request={'person_id': receptionist['id']},
                               answer={'option_id': resume['id']}, request_id='resume-duty')

    state, _ = evolve_moment_v13(state, [decision])
    person = state['people'][receptionist['id']]
    assert person['next_decision_at'] == 640
    state['time'] = 341
    person['pending_observations'].append({
        'event_id': 'event-urgent-341', 'kind': 'turned', 'time': 341,
        'location': person['location'], 'description': 'A nearby person turned',
    })

    requests = prepare_decisions_v13(state)
    request = next(item for item in requests if item['person_id'] == receptionist['id'])

    assert 'perceived_event' in request['context']['decision_reasons']
    assert request['context']['observations'][0]['event_id'] == 'event-urgent-341'
