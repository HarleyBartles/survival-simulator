from copy import deepcopy
from types import SimpleNamespace


from simulation.domain.randomness import restore
from simulation.domain.v1.events import make_event
from simulation.domain.versions import scenario_for_version
from simulation.domain.v4.intentions import available_decisions_v4
from simulation.domain.v4.scheduler import prepare_decisions_v4
from simulation.domain.v4.pressure import advance_pressure, sync_concerns
from simulation.domain.v4.rules import resolve_decisions_v4
from simulation.domain.v4.rules import evolve_moment_v4
from simulation.domain.v4.schedule import _event_is_current
from simulation.domain.v4.interruptions import capture_observations
from simulation.domain.v4.perception import perceive_v4
from simulation.domain.v4.travel import advance_v4
from simulation.domain.v4.approaches import complete_approach, start_approach


def _road_wait_state():
    state = scenario_for_version(4, 32)
    for member in state['people'].values():
        if member['role'] in ('manager', 'receptionist'):
            member['location'] = 'kitchen'
    person = state['people']['person_1']
    person['role'] = 'guest'
    person['location'] = 'reception'
    person['known_locations'] = sorted(set(person['known_locations']) | {'reception'})
    person['intention'] = {'id': 'road', 'kind': 'road_information', 'status': 'active',
                          'started_at': 0, 'reason': 'Find out about the road'}
    person['next_decision_at'] = state['time']
    return state, person


def test_road_wait_is_grounded_in_known_reception_service_not_an_invented_update():
    state, _ = _road_wait_state()
    options = available_decisions_v4(state, 'person_1')
    wait = next(item for item in options if item['id'] == 'wait:person:receptionist')
    assert wait['expectation'] == {'basis': 'known_public_service_point', 'fact': 'reception'}
    assert not any(item['id'].startswith(('wait:information:', 'wait:companion:')) for item in options)

    receptionist = next(item for item in state['people'].values() if item['role'] == 'receptionist')
    receptionist['location'] = 'reception'
    receptionist['hidden'] = False
    receptionist['health'] = 'healthy'
    receptionist['infection']['status'] = 'uninfected'
    assert not any(item['id'] == 'wait:person:receptionist'
                   for item in available_decisions_v4(state, 'person_1'))
    receptionist['location'] = 'kitchen'

    state['people']['person_1']['known_locations'].remove('reception')
    assert not any(item['id'] == 'wait:person:receptionist'
                   for item in available_decisions_v4(state, 'person_1'))


def test_wait_review_uses_purpose_and_patience_then_continues_original_activity():
    state, person = _road_wait_state()
    option_id = 'wait:person:receptionist'
    person['traits']['patience'] = 10
    state, _ = resolve_decisions_v4(state, [{'person_id': 'person_1', 'option_id': option_id}],
                                    restore(state['random_state']))
    activity = state['people']['person_1']['activity']
    assert activity['review_at'] == 900
    assert activity['started_at'] == 0
    assert state['people']['person_1']['history'][-1]['provenance'] == 'simulation'
    assert _event_is_current(state, {'time': activity['review_at'], 'kind': 'activity_end',
                                     'subject': 'person_1', 'payload': {'activity_id': activity['id']}})

    state, events = advance_v4(state, 900, restore(state['random_state']))
    activity = state['people']['person_1']['activity']
    assert activity['status'] == 'review_due'
    assert any(event['kind'] == 'wait_review_due' for event in events)
    assert state['people']['person_1']['decision_reasons'] == ['wait_review']
    from simulation.domain.v4.rules import _continue_wait
    _continue_wait(state, state['people']['person_1'])
    continued = state['people']['person_1']['activity']
    assert continued['started_at'] == 0
    assert continued['review_at'] == 1800
    assert continued['reviews'] == 1
    assert not _event_is_current(state, {'time': 900, 'kind': 'activity_end', 'subject': 'person_1',
                                         'payload': {'activity_id': activity['id']}})


def test_safety_stay_is_reviewed_without_treating_time_as_safety():
    state, person = _road_wait_state()
    person['intention'] = {'id': 'safety', 'kind': 'safety', 'status': 'active', 'started_at': 0,
                           'reason': 'Stay somewhere that feels safer'}
    person['traits']['patience'] = 5
    wait_id = 'wait:safety:place'
    state, _ = resolve_decisions_v4(state, [{'person_id': person['id'], 'option_id': wait_id}],
                                    restore(state['random_state']))
    activity = state['people']['person_1']['activity']
    assert activity['review_at'] == 3600
    state, events = advance_v4(state, 3600, restore(state['random_state']))
    assert state['people']['person_1']['activity']['status'] == 'review_due'
    assert state['people']['person_1']['intention']['status'] == 'active'
    assert not any(event['kind'] == 'intention_completed' for event in events)


def test_arrival_is_only_observed_by_someone_present_at_the_destination():
    state, waiter = _road_wait_state()
    observer = waiter
    observer['activity'] = {'id': 'wait-1', 'kind': 'wait', 'wait_kind': 'person', 'place': 'reception',
                            'started_at': 0, 'ends_at': 1200, 'review_at': 1200, 'status': 'active'}
    observer['next_decision_at'] = 1200
    newcomer = next(person for person in state['people'].values() if person['id'] != observer['id'])
    newcomer['location'] = 'lobby'
    before = len(observer['pending_observations'])
    state['time'] = 300
    event = make_event(state, 'travel_arrived', [newcomer['id']], 'reception', {'destination': 'reception'})
    capture_observations(state, [event])
    assert len(observer['pending_observations']) == before + 1
    assert observer['activity']['condition_observed_at'] == 300

    observer['pending_observations'].clear()
    observer['activity'].pop('condition_observed_at')
    observer['location'] = 'restaurant'
    state['time'] = 301
    event = make_event(state, 'travel_arrived', [newcomer['id']], 'reception', {'destination': 'reception'})
    capture_observations(state, [event])
    assert observer['pending_observations'] == []

    observer['location'] = 'reception'
    observer['pending_observations'].clear()
    observer['activity']['target'] = 'receptionist'
    newcomer['role'] = 'guest'
    state['time'] = 302
    event = make_event(state, 'travel_arrived', [newcomer['id']], 'reception', {'destination': 'reception'})
    capture_observations(state, [event])
    assert 'condition_observed_at' not in observer['activity']
    observer['pending_observations'].clear()
    newcomer['role'] = 'receptionist'
    state['time'] = 303
    event = make_event(state, 'travel_arrived', [newcomer['id']], 'reception', {'destination': 'reception'})
    capture_observations(state, [event])
    assert observer['activity']['condition_observed_at'] == 303


def test_observed_wait_condition_no_longer_offers_to_continue_waiting_for_it():
    state, waiter = _road_wait_state()
    waiter['location'] = 'reception'
    waiter['intention'] = {'id': 'road-goal', 'kind': 'road_information', 'status': 'active',
                           'started_at': 0, 'reason': 'Ask about the road'}
    waiter['activity'] = {'id': 'wait-for-reception', 'kind': 'wait', 'wait_kind': 'person',
                          'target': 'receptionist', 'place': 'reception', 'started_at': 0,
                          'ends_at': 1200, 'review_at': 1200, 'status': 'active'}
    receptionist = next(person for person in state['people'].values() if person['role'] == 'receptionist')
    receptionist['location'] = 'reception'
    state['time'] = 300
    event = make_event(state, 'travel_arrived', [receptionist['id']], 'reception',
                       {'destination': 'reception'})

    capture_observations(state, [event])
    options = available_decisions_v4(state, waiter['id'])

    assert waiter['activity']['condition_observed_at'] == 300
    assert not any(option['id'] == 'wait_continue' for option in options)
    assert any(option['id'] == 'approach:ask_reception:reception' for option in options)


def test_simultaneous_reception_arrival_and_review_make_one_combined_decision():
    state, waiter = _road_wait_state()
    for person in state['people'].values():
        person['next_decision_at'] = 99999
    waiter['next_decision_at'] = 0
    option_id = 'wait:person:receptionist'
    state, _ = resolve_decisions_v4(state, [{'person_id': waiter['id'], 'option_id': option_id}],
                                    restore(state['random_state']))
    state['people']['person_1']['hidden'] = False
    activity = state['people']['person_1']['activity']
    arrive = next(person for person in state['people'].values()
                  if person['id'] not in ('person_1',) and person['role'] not in ('manager', 'receptionist'))
    arrive['role'] = 'receptionist'
    arrive['location'] = 'lobby'
    arrive['health'] = 'healthy'
    arrive['escaped'] = False
    arrive['hidden'] = False
    arrive['infection']['status'] = 'uninfected'
    arrive['activity'] = {'id': 'arrival-activity', 'kind': 'travel', 'status': 'travelling',
                          'origin': 'lobby', 'destination': 'reception', 'target': 'reception',
                          'started_at': 0, 'ends_at': activity['review_at'], 'pace': 'normal',
                          'route_remaining': [], 'blocked_edges': []}
    state, events = advance_v4(state, activity['review_at'], restore(state['random_state']))
    assert any(event['kind'] == 'travel_arrived' for event in events)
    assert state['people']['person_1']['pending_observations'], (events, state['people']['person_1']['location'],
                                                                 state['people']['person_1'].get('hidden'),
                                                                 state['people']['person_1']['history'][-3:])
    requests = prepare_decisions_v4(state)
    waiter_requests = [item for item in requests if item['person_id'] == waiter['id']]
    assert len(waiter_requests) == 1
    assert waiter_requests[0]['context']['decision_reasons'] == ['wait_review', 'perceived_event']
    assert state['people']['person_1']['activity']['condition_observed_at'] == activity['review_at']


def test_perceived_danger_interrupts_a_wait_and_is_retained_for_jev():
    state, waiter = _road_wait_state()
    waiter['activity'] = {'id': 'wait-threat', 'kind': 'wait', 'wait_kind': 'safety',
                          'started_at': 0, 'review_at': 3600, 'ends_at': 3600,
                          'status': 'active', 'place': 'reception'}
    target = state['people']['person_2']
    target['location'] = 'reception'
    event = make_event(state, 'turned', [target['id']], 'reception', {})
    capture_observations(state, [event])
    sync_concerns(state)
    assert waiter['activity']['status'] == 'interrupted'
    assert waiter['activity']['end_reason'] == 'interruption'
    assert waiter['concerns'][0]['kind'] == 'local_threat'
    assert waiter['concerns'][0]['evidence'] == [event['id']]


def test_panic_is_partition_invariant_and_does_not_create_a_decision():
    state = scenario_for_version(4, 33)
    person = state['people']['person_1']
    person['traits']['composure'] = 3
    person['concerns'] = [{'id': 'threat-1', 'kind': 'local_threat', 'status': 'active',
                           'started_at': 0, 'evidence': ['event-1']}]
    split = deepcopy(state)
    advance_pressure(state, 3600)
    for _ in range(6):
        advance_pressure(split, 600)
    assert state['people']['person_1']['panic'] == split['people']['person_1']['panic']
    assert state['people']['person_1']['panic'] > 0
    assert state['people']['person_1']['next_decision_at'] == split['people']['person_1']['next_decision_at']
    assert state['people']['person_1']['decision_reasons'] == split['people']['person_1']['decision_reasons']


def test_panic_uses_composure_cap_and_recovers_when_concerns_end():
    state = scenario_for_version(4, 34)
    low = state['people']['person_1']
    high = state['people']['person_2']
    for person in (low, high):
        person['concerns'] = [{'id': 'many', 'kind': 'local_threat', 'status': 'active',
                              'started_at': 0, 'evidence': ['event-1']}]
    low['traits']['composure'] = 1
    high['traits']['composure'] = 10
    state['configuration']['concern_severity']['local_threat'] = 100
    advance_pressure(state, 60)
    assert low['panic'] == 2.0
    assert high['panic'] == 1.0
    assert low['panic_fixed'] <= 10000

    low['panic'] = 20.0
    low['panic_fixed'] = 2000
    low['concerns'][0]['status'] = 'resolved'
    advance_pressure(state, 600)
    assert low['panic'] == 19.0


def test_information_concern_needs_a_matching_personal_answer_and_deduplicates():
    state = scenario_for_version(4, 35)
    person = state['people']['person_1']
    person['intention'] = {'id': 'road-goal', 'kind': 'road_information', 'status': 'active'}
    sync_concerns(state)
    sync_concerns(state)
    concerns = [item for item in person['concerns'] if item['kind'] == 'important_information']
    assert len(concerns) == 1
    concern = concerns[0]
    person['knowledge'].append({'kind': 'reported', 'source': 'person_2', 'claim': 'Someone is tired'})
    sync_concerns(state)
    assert concern['status'] == 'active'
    person['knowledge'].append({'kind': 'reported', 'source': 'person_2', 'topic': 'road',
                                'claim': 'No update about the road'})
    sync_concerns(state)
    assert concern['status'] == 'resolved'


def test_companion_concern_requires_observed_departure_and_expectation_then_reunion_resolves_it():
    state = scenario_for_version(4, 36)
    person = state['people']['person_1']
    companion = state['people']['person_2']
    person['location'] = 'reception'
    person['relationships'].append({'person_id': companion['id'], 'kind': 'companion', 'trust': 8})
    person['knowledge'].append({'kind': 'companion_expectation', 'person_id': companion['id'],
                                'place': 'reception', 'event_id': 'expect-1'})
    person['pending_observations'] = [{'event_id': 'departure-1', 'kind': 'travel_started',
                                       'time': 10, 'actors': [companion['id']]}]
    sync_concerns(state)
    sync_concerns(state)
    concern = next(item for item in person['concerns'] if item['kind'] == 'missing_companion')
    assert concern['status'] == 'active'
    assert concern['evidence'] == ['departure-1']
    person['pending_observations'] = [{'event_id': 'arrival-1', 'kind': 'person_arrived',
                                       'time': 20, 'location': 'reception', 'actors': [companion['id']]}]
    sync_concerns(state)
    assert concern['status'] == 'resolved'
    assert concern['evidence'] == ['departure-1', 'arrival-1']


def test_unrelated_departure_does_not_interrupt_or_create_a_missing_companion_concern():
    state, person = _road_wait_state()
    person['activity'] = {'id': 'safety-wait', 'kind': 'wait', 'wait_kind': 'safety',
                          'started_at': 0, 'review_at': 3600, 'ends_at': 3600, 'status': 'active'}
    traveler = state['people']['person_2']
    traveler['location'] = 'reception'
    event = make_event(state, 'travel_started', [traveler['id']], 'reception', {'destination': 'lobby'})
    capture_observations(state, [event])
    sync_concerns(state)
    assert person['pending_observations'] == []
    assert person['activity']['status'] == 'active'
    assert not any(item['kind'] == 'missing_companion' for item in person['concerns'])


def test_new_companionship_intention_targets_and_travels_to_a_personally_known_companion():
    state = scenario_for_version(4, 41)
    person = state['people']['person_1']
    companion_id = person['relationships'][0]['person_id']
    companion = state['people'][companion_id]
    person['location'] = 'reception'
    person['relationships'] = [{'person_id': companion_id, 'kind': 'companion', 'trust': 8}]
    person['known_person_locations'][companion_id] = 'lobby'
    companion['location'] = 'restaurant'
    person['intention'] = None

    choice = next(item for item in available_decisions_v4(state, person['id'])
                  if item['id'] == 'new_intention:companionship')
    state, _ = resolve_decisions_v4(state, [{'person_id': person['id'], 'option_id': choice['id']}],
                                    restore(state['random_state']))
    assert state['people'][person['id']]['intention']['target'] == companion_id

    option = next((item for item in available_decisions_v4(state, person['id'])
                   if item.get('approach') == 'meet_companion' and item.get('target') == companion_id), None)
    assert option is not None
    assert option['known_location'] == 'lobby'

    traveling, _ = start_approach(state, person['id'], option['approach'], option['target'], restore(state['random_state']))

    assert traveling['people'][person['id']]['activity']['kind'] == 'travel'
    assert traveling['people'][person['id']]['activity']['destination'] == 'lobby'
    assert traveling['people'][person['id']]['approach']['target'] == companion_id


def test_searching_a_companions_last_known_current_place_records_the_absence():
    state = scenario_for_version(4, 41)
    person = state['people']['person_1']
    companion_id = person['relationships'][0]['person_id']
    companion = state['people'][companion_id]
    person['location'] = 'reception'
    person['known_locations'] = sorted(set(person['known_locations']) | {'reception'})
    person['relationships'] = [{'person_id': companion_id, 'kind': 'companion', 'trust': 8}]
    person['known_person_locations'] = {companion_id: 'reception'}
    companion['location'] = 'restaurant'
    person['intention'] = {'id': 'companionship-1', 'kind': 'companionship',
                           'status': 'active', 'target': companion_id}

    option = next(item for item in available_decisions_v4(state, person['id'])
                  if item.get('approach') == 'meet_companion')
    searching, _ = start_approach(state, person['id'], option['approach'], option['target'],
                                  restore(state['random_state']))
    assert searching['people'][person['id']]['activity']['kind'] == 'interaction'
    searching['time'] = searching['people'][person['id']]['activity']['ends_at']
    searched, _ = complete_approach(searching, person['id'], restore(searching['random_state']))

    assert searched['people'][person['id']]['attempts'][-1]['outcome'] == 'unattended'
    assert searched['people'][person['id']]['known_person_locations'][companion_id] is None
    assert not any(item['id'] == 'change:companionship'
                   for item in available_decisions_v4(searched, person['id']))


def test_retry_cooldown_follows_failed_target_across_intention_changes():
    state, person = _road_wait_state()
    person['attempts'] = [{'intention_id': 'old-road-goal', 'approach': 'ask_reception',
                           'target': 'reception', 'time': 0, 'outcome': 'unattended'}]
    person['intention']['id'] = 'new-road-goal'
    state['time'] = 60

    options = available_decisions_v4(state, person['id'])

    assert 'approach:ask_reception:reception' not in {item['id'] for item in options}


def test_person_without_active_intention_can_share_known_information():
    state, person = _road_wait_state()
    recipient = state['people']['person_2']
    recipient['location'] = person['location']
    recipient['hidden'] = False
    person['intention'] = None
    person['knowledge'].append({'kind': 'observation', 'claim': 'The road is blocked.',
                                'topic': 'road', 'source': 'witnessed', 'time': 0})
    option = next(item for item in available_decisions_v4(state, person['id'])
                  if item['id'] == f"approach:tell_person:{recipient['id']}")

    sharing, _ = start_approach(state, person['id'], option['approach'], option['target'],
                                restore(state['random_state']))
    sharing['time'] = sharing['people'][person['id']]['activity']['ends_at']
    shared, _ = complete_approach(sharing, person['id'], restore(sharing['random_state']))

    assert shared['people'][person['id']]['attempts'][-1]['outcome'] == 'delivered'
    assert shared['people'][recipient['id']]['knowledge'][-1]['claim'] == 'The road is blocked.'


def test_new_intention_gets_an_approach_before_it_can_be_abandoned_or_replaced():
    state, person = _road_wait_state()
    person['intention'] = None
    choice = next(item for item in available_decisions_v4(state, person['id'])
                  if item['id'] == 'new_intention:road_information')
    state, _ = resolve_decisions_v4(state, [{'person_id': person['id'], 'option_id': choice['id']}],
                                    restore(state['random_state']))

    options = {item['id'] for item in available_decisions_v4(state, person['id'])}

    assert 'approach:ask_reception:reception' in options
    assert 'abandon' not in options
    assert not any(option.startswith('change:') for option in options)


def test_abandoning_an_intention_enters_downtime_before_another_goal_decision():
    state, person = _road_wait_state()
    state['time'] = 60
    person['next_decision_at'] = state['time']
    state, _ = resolve_decisions_v4(state, [{'person_id': person['id'], 'option_id': 'abandon'}],
                                    restore(state['random_state']))

    abandoned = state['people'][person['id']]
    assert abandoned['intention'] is None
    assert abandoned['activity']['kind'] == 'downtime'
    assert abandoned['activity']['ends_at'] == state['time'] + state['configuration']['downtime_seconds']
    assert person['id'] not in {item['person_id'] for item in prepare_decisions_v4(state)}


def test_observed_companion_arrival_updates_only_the_observers_last_known_location():
    state = scenario_for_version(4, 41)
    observer = state['people']['person_1']
    companion_id = observer['relationships'][0]['person_id']
    observer['relationships'] = [{'person_id': companion_id, 'kind': 'companion', 'trust': 8}]
    observer['location'] = 'lobby'
    observer['known_person_locations'][companion_id] = 'bedroom_1'
    state['people'][companion_id]['location'] = 'lobby'
    event = {'id': 'event-seen-arrival', 'moment': 60, 'kind': 'travel_arrived',
             'actors': [companion_id], 'location': 'lobby',
             'data': {'origin': 'reception', 'destination': 'lobby'}}
    observer['history'].append({'event_id': event['id'], 'time': 60, 'actors': [companion_id]})
    unrelated = state['people']['person_3']
    unrelated['known_person_locations'] = {companion_id: 'bedroom_1'}

    capture_observations(state, [event])

    assert observer['known_person_locations'][companion_id] == 'lobby'
    assert unrelated['known_person_locations'][companion_id] == 'bedroom_1'


def test_observed_expected_departure_is_decided_before_time_advances():
    state, waiter = _road_wait_state()
    companion = state['people']['person_2']
    companion['role'] = 'guest'
    companion['location'] = 'reception'
    companion['intention'] = {'id': 'rest', 'kind': 'rest', 'status': 'active', 'started_at': 0,
                              'reason': 'Rest after the trip'}
    waiter['relationships'].append({'person_id': companion['id'], 'kind': 'companion', 'trust': 8})
    waiter['knowledge'].append({'kind': 'companion_expectation', 'person_id': companion['id'],
                                'place': 'reception', 'event_id': 'expect-1'})
    for person in state['people'].values():
        person['next_decision_at'] = 99999
    companion['next_decision_at'] = 0
    options = available_decisions_v4(state, companion['id'])
    selected = next(option['id'] for option in options
                    if option['id'] == f"approach:find_room:{companion['bedroom']}")
    decision = SimpleNamespace(request={'person_id': companion['id']}, answer={'option_id': selected})
    after, _ = evolve_moment_v4(state, [decision])
    assert after['time'] == state['time']
    requests = prepare_decisions_v4(after)
    assert any(item['person_id'] == waiter['id'] for item in requests)
    assert after['people'][waiter['id']]['pending_observations'][0]['kind'] == 'travel_started'


def test_jev_context_contains_personal_wait_pressure_and_excludes_world_truth():
    state, person = _road_wait_state()
    person['panic'] = 21.5
    person['history'] = [{'event_id': 'event-local', 'time': 12,
                          'description': 'Heard a local report', 'actors': ['person_2']}]
    person['concerns'] = [{'id': 'local-1', 'kind': 'local_threat', 'reason': 'Saw movement',
                           'status': 'active', 'evidence': ['event-local']}]
    context = perceive_v4(state, 'person_1')
    assert context['clock'] == {'start_time_seconds': 64800, 'elapsed_seconds': 0}
    assert context['person']['traits']['patience'] == person['traits']['patience']
    assert context['person']['panic'] == 21.5
    assert context['concerns'][0]['evidence'] == ['event-local']
    assert context['last_break']['status'] == 'unknown'
    assert context['history'][0]['id'] == 'history-event-local'
    assert context['history'][0]['provenance'] == 'simulation'
    assert context['history'][0]['participants'] == ['person_2']
    assert 'outside' not in context
    assert 'resources' not in context


def test_jev_context_keeps_recent_relevant_history_and_omits_newer_unrelated_records():
    state, person = _road_wait_state()
    person['intention']['id'] = 'road-goal'
    relevant = [{'id': f'relevant-{index}', 'intention_id': 'road-goal', 'time': index,
                 'kind': 'road_question', 'provenance': 'simulation'} for index in range(25)]
    unrelated = [{'id': f'unrelated-{index}', 'time': 100 + index,
                  'kind': 'unrelated_activity', 'provenance': 'simulation'} for index in range(5)]
    person['history'] = relevant + unrelated
    person['attempts'] = [
        {'time': index, 'intention_id': 'road-goal', 'approach': 'ask_person',
         'target': 'person_2', 'outcome': 'no_answer'} for index in range(22)
    ] + [
        {'time': 30 + index, 'intention_id': 'old-goal', 'approach': 'rest_here',
         'target': 'lounge', 'outcome': 'completed'} for index in range(5)
    ]

    context = perceive_v4(state, person['id'])

    assert context['selected_history_ids'] == [f'relevant-{index}' for index in range(5, 25)]
    assert context['history_truncated'] is True
    assert len(context['activity_history']) == 20
    assert context['selected_attempt_ids'] == [f'attempt-{index}' for index in range(2, 22)]
    assert len(context['attempts']) == 1
    assert context['attempts'][0]['intention_id'] == 'road-goal'
    assert context['attempts'][0]['attempt_count'] == 22
    assert context['attempts'][0]['outcomes_truncated'] is True
    assert len(context['attempts'][0]['outcomes']) == 20
