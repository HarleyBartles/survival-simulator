from importlib.util import find_spec
from random import Random
from copy import deepcopy


def _lifecycle_api():
    assert find_spec('simulation.domain.v2.scheduler') is not None, 'Version-2 intention lifecycle is missing'
    from simulation.domain.v2.approaches import complete_approach
    from simulation.domain.v2.intentions import available_decisions_v2
    from simulation.domain.v2.interruptions import apply_announcement_v2
    from simulation.domain.v2.intentions import summarize_attempts
    from simulation.domain.v2.scenario import generate_scenario_v2
    from simulation.domain.v2.scheduler import prepare_decisions_v2
    from simulation.domain.v2.rules import resolve_decisions_v2
    from simulation.domain.v2.travel import advance_v2
    return (generate_scenario_v2, available_decisions_v2, prepare_decisions_v2,
            resolve_decisions_v2, complete_approach, apply_announcement_v2, advance_v2,
            summarize_attempts)


def test_information_intention_travels_to_reception_records_unattended_then_offers_alternatives():
    generate, available, prepare, resolve, _, _, advance, _ = _lifecycle_api()
    state = generate(17)
    person_id = 'person_1'
    person = state['people'][person_id]
    person['intention'] = {'id': 'intent-road', 'kind': 'road_information', 'target': 'road',
                           'status': 'active', 'started_at': 0, 'reason': 'storm uncertainty'}
    for other in state['people'].values():
        if other['role'] in ('manager', 'receptionist'):
            other['location'] = 'lounge'
    state, events = resolve(state, [{'person_id': person_id,
                                     'option_id': 'approach:ask_reception:reception'}], Random(1))
    for other_id, other in state['people'].items():
        if other_id != person_id:
            other['next_decision_at'] = 999999

    state, travel_events = advance(state, 146, Random(1))
    choices = available(state, person_id)
    requests = [request for request in prepare(state) if request['person_id'] == person_id]
    assert len(requests) == 1
    request = requests[0]

    assert state['people'][person_id]['location'] == 'reception'
    assert state['people'][person_id]['attempts'][-1]['outcome'] == 'unattended'
    assert not any('road_blocked' in item.get('claim', '') for item in state['people'][person_id]['knowledge'])
    assert not any(option.get('approach') == 'ask_reception' for option in choices)
    assert any(option['id'] == 'wait' for option in request['options'])
    assert any(event['kind'] == 'approach_failed' for event in travel_events)


def test_wait_suppresses_identical_retry_until_configured_time_or_new_information():
    generate, available, _, resolve, _, _, advance, _ = _lifecycle_api()
    state = generate(17)
    person = state['people']['person_1']
    person['intention'] = {'id': 'intent-road', 'kind': 'road_information', 'target': 'road',
                           'status': 'active', 'started_at': 0, 'reason': 'storm uncertainty'}
    state, _ = resolve(state, [{'person_id': person['id'],
                                'option_id': 'approach:ask_reception:reception'}], Random(1))
    for other_id, other in state['people'].items():
        if other_id != person['id']:
            other['next_decision_at'] = 999999
    state, _ = advance(state, 145, Random(1))
    person = state['people'][person['id']]
    attempt_at = person['attempts'][-1]['time']

    state, _ = resolve(state, [{'person_id': person['id'], 'option_id': 'wait'}], Random(1))
    state, _ = advance(state, attempt_at + 899, Random(1))
    person = state['people'][person['id']]
    assert not any(option.get('approach') == 'ask_reception' for option in available(state, person['id']))
    state, _ = advance(state, attempt_at + 900, Random(1))
    person = state['people'][person['id']]
    assert any(option.get('approach') == 'ask_reception' for option in available(state, person['id']))
    changed = deepcopy(state)
    changed['time'] = attempt_at + 1
    changed_person = changed['people'][person['id']]
    changed_person['activity'] = None
    changed_person['knowledge'].append({'kind': 'reported', 'claim': 'A guest heard the road may be open',
                                        'source': 'person_2', 'time': changed['time']})
    assert any(option.get('approach') == 'ask_reception'
               for option in available(changed, person['id']))


def test_repeated_delivered_message_counts_deliveries_without_marking_them_failed():
    generate, _, _, resolve, _, _, _, summarize = _lifecycle_api()
    state = generate(17)
    sender, recipient = state['people']['person_1'], state['people']['person_2']
    sender['location'] = recipient['location'] = 'lobby'
    sender['intention'] = {'id': 'intent-share', 'kind': 'road_information', 'target': 'road',
                           'status': 'active', 'started_at': 0, 'reason': 'share a road report'}
    sender['knowledge'].append({'kind': 'reported', 'claim': 'The road might be open',
                                'source': 'person_3', 'time': 0})

    first, _ = resolve(state, [{'person_id': sender['id'],
                                'option_id': f"approach:tell_person:{recipient['id']}"}], Random(1))
    second, _ = resolve(first, [{'person_id': sender['id'],
                                 'option_id': f"approach:tell_person:{recipient['id']}"}], Random(1))

    summary = summarize(second['people'][sender['id']]['attempts'], 'intent-share',
                        'tell_person', recipient['id'])
    assert summary['attempt_count'] == 2
    assert summary['successful_delivery_count'] == 2
    assert summary['failed_delivery_count'] == 0
    assert second['people'][recipient['id']]['knowledge'][-1]['source'] == sender['id']
    assert second['outside']['road_blocked'] is True
    assert second['people'][recipient['id']]['knowledge'][-1]['claim'] == 'The road might be open'


def test_material_perceived_event_interrupts_travel_but_routine_neighbour_motion_does_not():
    generate, _, prepare, resolve, _, _, advance, _ = _lifecycle_api()
    state = generate(17)
    person_id = 'person_1'
    person = state['people'][person_id]
    person['intention'] = {'id': 'intent-road', 'kind': 'road_information', 'target': 'road',
                           'status': 'active', 'started_at': 0, 'reason': 'storm uncertainty'}
    state, _ = resolve(state, [{'person_id': person_id,
                                'option_id': 'approach:ask_reception:reception'}], Random(1))
    for other_id, other in state['people'].items():
        if other_id not in (person_id, 'person_2'):
            other['next_decision_at'] = 999999
    person['history'].append({'event_id': 'nearby-motion', 'time': 1,
                              'description': 'A person moved into the area', 'actors': ['person_2']})
    assert not any(request['person_id'] == person_id for request in prepare(state))

    state['people']['person_2']['infection'] = {'status': 'bitten', 'turn_at': 20}
    state['people']['person_2']['location'] = person['location']
    state['scheduled_events'] = [{'time': 20, 'kind': 'turn', 'person_id': 'person_2'}]
    state, _ = advance(state, 20, Random(1))
    request = next(request for request in prepare(state) if request['person_id'] == person_id)

    assert any(option['id'] == 'continue' for option in request['options'])
    assert any(option['id'] == 'pause' for option in request['options'])
    assert any('person_2' in observation['actors'] for observation in request['context']['observations'])


def test_paused_intention_can_be_resumed_or_abandoned_and_second_pause_requires_slot_choice():
    generate, available, _, resolve, _, _, _, _ = _lifecycle_api()
    state = generate(17)
    person = state['people']['person_1']
    original = {'id': 'intent-original', 'kind': 'rest', 'target': None,
                'status': 'active', 'started_at': 0, 'reason': 'tired'}
    person['intention'] = original

    paused, _ = resolve(state, [{'person_id': person['id'], 'option_id': 'change:safety'}], Random(1))
    assert paused['people'][person['id']]['paused_intention']['id'] == 'intent-original'
    assert paused['people'][person['id']]['intention']['kind'] == 'safety'
    choices = available(paused, person['id'])
    assert any(option['id'] == 'resume_paused:abandon_active' for option in choices)
    resumed, _ = resolve(paused, [{'person_id': person['id'],
                                   'option_id': 'resume_paused:abandon_active'}], Random(1))
    assert resumed['people'][person['id']]['intention']['id'] == 'intent-original'
    assert resumed['people'][person['id']]['intention']['status'] == 'active'
    assert resumed['people'][person['id']]['paused_intention'] is None

    occupied, _ = resolve(state, [{'person_id': person['id'], 'option_id': 'change:safety'}], Random(1))
    second, _ = resolve(occupied, [{'person_id': person['id'], 'option_id': 'change:help'}], Random(1))
    assert second['people'][person['id']]['paused_intention']['id'] == 'intent-original'
    assert any(option['id'] == 'change:help:replace_paused'
               for option in available(occupied, person['id']))


def test_announcement_only_prompts_recipients_and_does_not_force_compliance():
    generate, _, prepare, _, _, announce, _, _ = _lifecycle_api()
    state = generate(17)
    intentions_before = {person_id: deepcopy(person['intention'])
                         for person_id, person in state['people'].items()}
    state, event = announce(state, {'kind': 'request', 'text': 'Please gather in the lounge.'})
    recipients = event['data']['recipients']
    requests = {request['person_id'] for request in prepare(state)}

    assert recipients
    assert requests == set(recipients)
    assert all(state['people'][person_id]['intention'] == intentions_before[person_id]
               for person_id in recipients)
    assert all(any(item.get('source') == 'public_announcement' for item in state['people'][person_id]['knowledge'])
               for person_id in recipients)


def test_urgent_need_threshold_is_saved_and_prompts_only_the_affected_person():
    generate, _, prepare, _, _, _, advance, _ = _lifecycle_api()
    state = generate(17)
    person = state['people']['person_2']
    person['needs']['hunger'] = 490
    person['need_elapsed'] = 0
    for other in state['people'].values():
        other['next_decision_at'] = 999999

    after, events = advance(state, 3600, Random(1))
    requests = prepare(after)

    assert after['configuration']['urgent_need_thresholds']['hunger'] == 500
    assert after['people'][person['id']]['needs']['hunger'] == 500
    assert [request['person_id'] for request in requests] == [person['id']]
    assert any(event['kind'] == 'urgent_need' and event['actors'] == [person['id']] for event in events)


def test_distant_turning_does_not_interrupt_or_enter_an_unaware_persons_context():
    generate, _, prepare, _, _, _, advance, _ = _lifecycle_api()
    state = generate(17)
    target = state['people']['person_3']
    target['location'] = 'lounge'
    target['infection'] = {'status': 'bitten', 'turn_at': 20}
    state['scheduled_events'] = [{'time': 20, 'kind': 'turn', 'person_id': target['id']}]
    for person in state['people'].values():
        person['next_decision_at'] = 999999

    after, _ = advance(state, 20, Random(1))
    requests = prepare(after)

    assert all(request['person_id'] != 'person_1' for request in requests)
    assert after['people']['person_1']['pending_observations'] == []


def test_simultaneous_answers_use_the_options_frozen_for_their_shared_moment():
    generate, available, _, resolve, *_ = _lifecycle_api()
    state = generate(17)
    state['resources']['food'] = 1
    state['resources']['water_litres'] = 0
    people = [state['people'][person_id] for person_id in ('person_1', 'person_2')]
    answers = []
    for person in people:
        person['location'] = 'restaurant'
        person['known_locations'].append('restaurant')
        person['intention'] = {'id': f"intent-{person['id']}", 'kind': 'food_water',
                               'target': None, 'status': 'active', 'started_at': 0,
                               'reason': 'Find supplies'}
        person['next_decision_at'] = 0
        options = available(state, person['id'])
        option = next(option for option in options
                      if option.get('approach') == 'seek_food')
        answers.append({'person_id': person['id'], 'option_id': option['id']})

    after, events = resolve(state, answers, Random(17))

    outcomes = {event['actors'][0]: event['data']['outcome'] for event in events
                if event['kind'] in ('approach_completed', 'approach_failed')}
    assert outcomes == {'person_1': 'completed', 'person_2': 'unavailable'}
    assert after['resources']['food'] == 0


def test_escape_arrival_completes_the_leave_approach_and_intention():
    generate, available, _, resolve, _, _, advance, _ = _lifecycle_api()
    state = generate(17)
    person = state['people']['person_1']
    person['location'] = 'road'
    person['intention'] = {'id': 'intent-leave', 'kind': 'leave', 'target': 'boundary',
                           'status': 'active', 'started_at': 0, 'reason': 'Leave the hotel'}
    person['next_decision_at'] = 0
    person['activity'] = None
    state['outside']['road_blocked'] = False
    state['outside']['storm'] = False
    option = next(item for item in available(state, person['id'])
                  if item['id'] == 'approach:start_escape:boundary')
    travelling, _ = resolve(state, [{'person_id': person['id'], 'option_id': option['id']}], Random(17))

    escaped, events = advance(travelling, 60, Random(18))
    person = escaped['people']['person_1']

    assert person['escaped'] is True
    assert person['activity'] is None
    assert person['approach'] is None
    assert person['attempts'][-1]['outcome'] == 'completed'
    assert person['intention']['status'] == 'completed'
    assert [event['kind'] for event in events][-2:] == ['travel_arrived', 'approach_completed']
