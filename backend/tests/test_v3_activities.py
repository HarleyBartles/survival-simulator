import pytest
from types import SimpleNamespace

from simulation.domain.v3.rules import evolve_moment_v3
from simulation.domain.v3.scenario import generate_scenario_v3
from simulation.domain.v3.schedule import schedule_event
from simulation.domain.v3.travel import advance_v3, start_leg
from simulation.domain.v3.approaches import complete_approach, start_approach
from simulation.domain.v3.scheduler import prepare_decisions_v3
from simulation.domain.v3.intentions import available_decisions_v3
from random import Random
from simulation.domain.v1.events import make_event
from simulation.domain.v3.interruptions import capture_observations


def test_waiting_person_is_not_reasked_until_wait_activity_ends():
    state = generate_scenario_v3(41)
    person_id = 'person_1'
    for other_id, person in state['people'].items():
        if other_id != person_id:
            person['next_decision_at'] = 99999
    request = {'person_id': person_id, 'options': [{'id': 'wait'}]}
    decision = SimpleNamespace(request=request, answer={'option_id': 'wait'})

    after, events = evolve_moment_v3(state, [decision])

    assert after['time'] == state['configuration']['repeat_wait_seconds']
    assert after['people'][person_id]['activity'] is None
    assert any(event['kind'] == 'activity_completed' for event in events)
    next_request = next(item for item in prepare_decisions_v3(after) if item['person_id'] == person_id)
    assert next_request['context']['decision_reasons'] == ['wait_expired']


def test_wait_after_an_old_attempt_starts_a_new_full_wait():
    state = generate_scenario_v3(41)
    state['schedule'] = []
    for person in state['people'].values():
        person['next_decision_at'] = 99999
        person['decision_reasons'] = []
    person = state['people']['person_1']
    person['intention'] = {'id': 'road-1', 'kind': 'road_information', 'status': 'active'}
    person['attempts'] = [{'intention_id': 'road-1', 'approach': 'ask_reception',
                           'target': 'reception', 'time': 0, 'outcome': 'delivered'}]
    state['time'] = 950
    person['next_decision_at'] = 950
    decision = SimpleNamespace(request={'person_id': person['id']}, answer={'option_id': 'wait'})

    after, events = evolve_moment_v3(state, [decision])

    assert after['time'] == 950 + state['configuration']['repeat_wait_seconds']
    assert any(event['kind'] == 'activity_completed' and event['data']['kind'] == 'wait' for event in events)
    assert person['id'] in {item['person_id'] for item in prepare_decisions_v3(after)}


def test_arrival_at_turning_time_places_witness_before_world_event():
    state = generate_scenario_v3(41)
    infected = state['people']['person_1']
    witness = state['people']['person_2']
    state['schedule'] = []
    state['schedule_sequence'] = 0
    infected['location'] = 'corridor_1'
    infected['infection'] = {'status': 'bitten', 'turn_at': 20}
    schedule_event(state, 20, 'turn', infected['id'])
    state, _ = start_leg(state, witness['id'], 'corridor_1', 'normal', Random(1))

    after, events = advance_v3(state, 20, Random(2))

    assert after['people'][witness['id']]['location'] == 'corridor_1'
    assert [event['kind'] for event in events][:2] == ['travel_arrived', 'turned']
    assert any(item.get('kind') == 'observed_turning' and item['subject'] == infected['id']
               for item in after['people'][witness['id']]['knowledge'])


def test_multiple_travel_legs_complete_without_an_intermediate_decision():
    state = generate_scenario_v3(17)
    for person in state['people'].values():
        person['next_decision_at'] = 10000
        person['decision_reasons'] = []
    state, _ = start_leg(state, 'person_1', 'lobby', 'normal', Random(1))

    after, events = advance_v3(state, 125, Random(2))

    assert after['people']['person_1']['location'] == 'lobby'
    assert after['people']['person_1']['activity'] is None
    assert [event['kind'] for event in events].count('travel_arrived') == 3
    assert after['time'] == 125


def test_local_information_attempt_takes_time_before_outcome_is_recorded():
    state = generate_scenario_v3(41)
    person = state['people']['person_1']
    person['decision_reasons'] = []
    person['location'] = 'reception'
    state, started = start_approach(state, person['id'], 'ask_reception', 'reception', Random(1))

    before, early = advance_v3(state, 29, Random(2))
    after, completed = advance_v3(before, 30, Random(2))

    assert before['people'][person['id']]['activity']['kind'] == 'interaction'
    assert not any(event['kind'].startswith('approach_') for event in early)
    assert started[0]['data']['ends_at'] == 30
    assert any(event['kind'] == 'approach_completed' for event in completed)


def test_unattended_reception_result_triggers_immediate_reconsideration():
    state = generate_scenario_v3(41)
    person = state['people']['person_1']
    person['decision_reasons'] = []
    person['intention'] = {'id': 'road-1', 'kind': 'road_information', 'status': 'active'}
    person['location'] = 'reception'
    person['known_locations'].append('reception')
    for staff in state['people'].values():
        if staff['role'] in ('manager', 'receptionist') and staff['id'] != person['id']:
            staff['location'] = 'staff'
    state, _ = start_approach(state, person['id'], 'ask_reception', 'reception', Random(1))
    after, events = advance_v3(state, 30, Random(2))
    request = next(item for item in prepare_decisions_v3(after) if item['person_id'] == person['id'])

    assert after['people'][person['id']]['attempts'][-1]['outcome'] == 'unattended'
    assert any(event['kind'] == 'approach_failed' for event in events)
    assert 'approach:ask_reception:reception' not in {option['id'] for option in request['options']}
    assert 'approach_outcome' in request['context']['decision_reasons']


def test_failed_companion_meeting_is_not_reoffered_before_retry_deadline():
    state = generate_scenario_v3(41)
    person = state['people']['person_1']
    companion_id = person['relationships'][0]['person_id']
    companion = state['people'][companion_id]
    person['intention'] = {'id': 'companion-1', 'kind': 'companionship', 'status': 'active',
                           'target': companion_id}
    person['location'] = companion['location']
    person['attempts'] = [{'intention_id': 'companion-1', 'approach': 'meet_companion',
                          'target': companion_id, 'time': 0, 'outcome': 'unhelpful_answer'}]
    state['time'] = state['configuration']['interaction_seconds']

    options = available_decisions_v3(state, person['id'])

    assert 'approach:meet_companion:' + companion_id not in {option['id'] for option in options}


def test_active_intention_path_is_not_due_until_a_perceived_change():
    state = generate_scenario_v3(41)
    person = state['people']['person_1']
    person['decision_reasons'] = []
    person['activity'] = {'id': 'rest-1', 'kind': 'rest', 'started_at': 0,
                          'ends_at': 3600, 'status': 'active'}
    person['next_decision_at'] = 0

    untouched = prepare_decisions_v3(state)
    person['pending_observations'] = [{'kind': 'turn', 'time': 10, 'actors': ['person_4']}]
    interrupted = prepare_decisions_v3(state)
    request = next(item for item in interrupted if item['person_id'] == person['id'])

    assert person['id'] not in {item['person_id'] for item in untouched}
    assert request['context']['decision_reasons'] == ['perceived_event']


def test_multiple_same_boundary_reasons_become_one_personal_request():
    state = generate_scenario_v3(41)
    person = state['people']['person_1']
    person['decision_reasons'] = ['initial_approach', 'perceived_event']
    person['pending_observations'] = [{'kind': 'turned', 'time': 0}, {'kind': 'bitten', 'time': 0}]

    requests = [item for item in prepare_decisions_v3(state) if item['person_id'] == person['id']]

    assert len(requests) == 1
    assert requests[0]['context']['decision_reasons'] == ['initial_approach', 'perceived_event']


def test_need_threshold_interrupts_a_long_quiet_advance_at_the_crossing_second():
    state = generate_scenario_v3(41)
    for other in state['people'].values():
        other['next_decision_at'] = 99999
        other['decision_reasons'] = []
        other['needs'].update(hunger=0, thirst=0, fatigue=0)
    person = state['people']['person_1']
    person['needs']['hunger'] = 490

    after, events = advance_v3(state, 7200, Random(1))

    urgent = next(event for event in events if event['kind'] == 'urgent_need')
    assert after['time'] == 3600
    assert urgent['actors'] == [person['id']]
    assert after['people'][person['id']]['pending_observations'][-1]['kind'] == 'urgent_need'


def test_repeated_zero_time_decisions_hit_a_visible_cycle_guard():
    state = generate_scenario_v3(41)
    state['configuration']['duration_seconds'] = 0
    state['schedule'] = []
    state['configuration']['same_time_boundary_limit'] = 1
    options = available_decisions_v3(state, 'person_1')
    decision = SimpleNamespace(request={'person_id': 'person_1', 'options': options},
                               answer={'option_id': 'abandon'})
    state, _ = evolve_moment_v3(state, [decision])
    options = available_decisions_v3(state, 'person_1')
    decision = SimpleNamespace(request={'person_id': 'person_1', 'options': options},
                               answer={'option_id': options[0]['id']})

    with pytest.raises(ValueError, match='same-time decision cycle'):
        evolve_moment_v3(state, [decision])


def test_changing_intention_keeps_follow_up_decision_at_the_same_game_time():
    state = generate_scenario_v3(41)
    state['configuration']['duration_seconds'] = 7200
    state['configuration']['urgent_need_thresholds'] = {}
    state['configuration']['fatal_hunger'] = 100000
    state['configuration']['fatal_thirst'] = 100000
    state['schedule'] = []
    for person in state['people'].values():
        person['next_decision_at'] = 99999
        person['activity'] = None
        person['approach'] = None
    person = state['people']['person_1']
    person['intention'] = None
    person['next_decision_at'] = state['time']
    options = available_decisions_v3(state, person['id'])
    decision = SimpleNamespace(request={'person_id': person['id'], 'options': options},
                               answer={'option_id': 'new_intention:food_water'})

    after, _ = evolve_moment_v3(state, [decision])

    follow_up = next(item for item in prepare_decisions_v3(after) if item['person_id'] == person['id'])
    assert after['time'] == state['time']
    assert follow_up['context']['intention']['kind'] == 'food_water'
    assert 'approach:seek_food:restaurant' in {item['id'] for item in follow_up['options']}


def test_resuming_paused_intention_cancels_superseded_active_activity():
    state = generate_scenario_v3(41)
    state['configuration']['duration_seconds'] = 7200
    state['schedule'] = []
    for other in state['people'].values():
        other['next_decision_at'] = 99999
        other['decision_reasons'] = []
    person = state['people']['person_1']
    person['intention'] = {'id': 'active-1', 'kind': 'rest', 'status': 'active'}
    person['paused_intention'] = {'id': 'paused-1', 'kind': 'road_information', 'status': 'paused'}
    person['activity'] = {'id': 'rest-1', 'kind': 'rest', 'started_at': 0, 'ends_at': 1200,
                          'status': 'interrupted'}
    person['approach'] = {'id': 'approach-1', 'kind': 'rest_here', 'target': person['location'],
                          'intention_id': 'active-1'}
    person['pending_observations'] = [{'kind': 'turned', 'time': 0}]
    person['next_decision_at'] = state['time']
    options = available_decisions_v3(state, person['id'])
    decision = SimpleNamespace(request={'person_id': person['id'], 'options': options},
                               answer={'option_id': 'resume_paused:abandon_active'})

    after, _ = evolve_moment_v3(state, [decision])

    resumed = after['people'][person['id']]
    assert resumed['intention']['id'] == 'paused-1'
    assert resumed['activity'] is None
    assert resumed['approach'] is None
    assert after['time'] == state['time']


def test_delivered_message_interrupts_recipient_and_makes_them_decision_eligible():
    state = generate_scenario_v3(41)
    sender, recipient = state['people']['person_1'], state['people']['person_2']
    recipient['location'] = sender['location']
    state['time'] = 30
    sender['intention'] = {'id': 'tell-1', 'kind': 'road_information', 'status': 'active'}
    sender['knowledge'].append({'kind': 'observation', 'claim': 'A violent attacker is nearby.'})
    sender['approach'] = {'id': 'tell-approach', 'kind': 'tell_person', 'target': recipient['id'],
                          'intention_id': 'tell-1'}
    sender['activity'] = {'id': 'talk-1', 'kind': 'interaction', 'started_at': 0,
                          'ends_at': 30, 'status': 'active'}
    recipient['intention'] = {'id': 'eat-1', 'kind': 'food_water', 'status': 'active'}
    recipient['approach'] = {'id': 'eat-approach', 'kind': 'seek_food', 'target': 'restaurant',
                             'intention_id': 'eat-1'}
    recipient['activity'] = {'id': 'eat-activity', 'kind': 'eating', 'started_at': 0,
                             'ends_at': 1200, 'status': 'active'}
    recipient['next_decision_at'] = 1200

    after, events = complete_approach(state, sender['id'], Random(1))

    delivered = next(event for event in events if event['kind'] == 'approach_completed')
    informed = after['people'][recipient['id']]
    assert informed['activity']['status'] == 'interrupted'
    assert informed['next_decision_at'] == 30
    assert informed['pending_observations'][-1]['event_id'] == delivered['id']
    assert recipient['id'] in {item['person_id'] for item in prepare_decisions_v3(after)}


def test_perceived_turn_interrupts_rest_and_jevs_choice_preserves_partial_recovery():
    state = generate_scenario_v3(41)
    person = state['people']['person_1']
    person['needs']['fatigue'] = 50
    person['intention'] = {'id': 'rest-1', 'kind': 'rest', 'status': 'active'}
    person['approach'] = {'id': 'approach-1', 'kind': 'rest_here', 'target': person['location'],
                          'intention_id': 'rest-1'}
    person['activity'] = {'id': 'rest-activity', 'kind': 'rest', 'started_at': 0,
                          'ends_at': 3600, 'status': 'active'}
    person['next_decision_at'] = 3600
    state['schedule'] = []
    state, _ = advance_v3(state, 1800, Random(1))
    person = state['people']['person_1']
    state['configuration']['duration_seconds'] = 1800
    event = make_event(state, 'turned', ['person_2'], person['location'], {})
    capture_observations(state, [event])
    options = available_decisions_v3(state, person['id'])

    assert person['activity']['status'] == 'interrupted'
    assert 'continue' in {option['id'] for option in options}
    change = next(option for option in options if option['id'] == 'change:food_water')
    after, _ = evolve_moment_v3(state, [SimpleNamespace(request={'person_id': person['id'], 'options': options},
                                      answer={'option_id': change['id']})])

    assert after['people'][person['id']]['needs']['fatigue'] == 35
    assert after['people'][person['id']]['activity'] is None


def test_interrupted_eating_applies_only_the_benefit_for_food_actually_consumed():
    state = generate_scenario_v3(41)
    for other in state['people'].values():
        other['next_decision_at'] = 99999
        other['decision_reasons'] = []
    person = state['people']['person_1']
    person['location'] = 'restaurant'
    person['needs']['hunger'] = 300
    person['intention'] = {'id': 'food-1', 'kind': 'food_water', 'status': 'active'}
    person['approach'] = {'id': 'approach-1', 'kind': 'seek_food', 'target': 'restaurant',
                          'intention_id': 'food-1'}
    person['activity'] = {'id': 'meal-1', 'kind': 'eating', 'started_at': 0,
                          'ends_at': 1200, 'status': 'active', 'progress_seconds': 0,
                          'benefit_applied': 0}
    state['resources']['food'] = 1
    state['resources']['water_litres'] = 0
    state['schedule'] = []
    state, _ = advance_v3(state, 600, Random(1))
    state['configuration']['duration_seconds'] = 600
    event = make_event(state, 'turned', ['person_2'], person['location'], {})
    capture_observations(state, [event])
    options = available_decisions_v3(state, person['id'])
    hide = next(option for option in options if option['id'] == 'hide')

    after, events = evolve_moment_v3(state, [SimpleNamespace(request={'person_id': person['id'], 'options': options},
                                      answer={'option_id': hide['id']})])

    assert after['resources']['food'] == 0
    assert after['people'][person['id']]['needs']['hunger'] == 250
    assert after['people'][person['id']]['last_approach_result']['outcome'] == 'partial'
    assert any(event['kind'] == 'activity_interrupted' and event['data']['benefit'] == 50 for event in events)


def test_relevant_observation_allows_retry_before_the_retry_deadline():
    state = generate_scenario_v3(41)
    person = state['people']['person_1']
    person['intention'] = {'id': 'road-1', 'kind': 'road_information', 'status': 'active'}
    person['attempts'] = [{'intention_id': 'road-1', 'approach': 'ask_reception',
                          'target': 'reception', 'time': 0, 'outcome': 'unattended'}]
    person['location'] = 'reception'
    person['known_locations'].append('reception')
    state['time'] = 60
    person['pending_observations'] = [{'kind': 'turned', 'time': 60, 'actors': ['person_3']}]

    options = available_decisions_v3(state, person['id'])

    assert 'approach:ask_reception:reception' in {option['id'] for option in options}
