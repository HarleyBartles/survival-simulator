from simulation.domain.v11.intentions import available_decisions_v11
from simulation.domain.v11.scenario import generate_scenario_v11
from simulation.domain.v4.approaches import complete_approach, start_approach
from simulation.domain.randomness import restore
from simulation.domain.v4.rules import resolve_decisions_v4
from simulation.domain.v4.travel import advance_v4, _known_route
from simulation.domain.v8.family_travel import (begin_family_travel_request,
                                                 present_dependents, resolve_family_option)
from simulation.domain.v11.simulation import evolve_moment_v11
from types import SimpleNamespace
import pytest


def test_opening_world_keeps_road_report_with_front_desk_and_has_no_escape_goals():
    for seed in range(12):
        state = generate_scenario_v11(seed)
        staff = [person for person in state['people'].values()
                 if person['role'] in ('manager', 'receptionist')]
        guests = [person for person in state['people'].values() if person['role'] == 'guest']

        assert staff
        assert all(any(item.get('topic') == 'road'
                       and item.get('claim') == 'The road is closed because of the storm.'
                       for item in person['knowledge']) for person in staff)
        assert all(any(item.get('topic') == 'road'
                       and item.get('source') == 'storm_closure_briefing'
                       and item.get('time') == 0 for item in person['knowledge']) for person in staff)
        assert all(not any(item.get('topic') == 'road' for item in person['knowledge'])
                   for person in guests)
        assert all(person['intention']['kind'] != 'road_information'
                   for person in state['people'].values())
        food_paths = []
        rest_paths = []
        for person in state['people'].values():
            choices = available_decisions_v11(state, person['id'])
            assert not any(option.get('approach') == 'start_escape'
                           or option.get('intention_kind') in ('leave', 'road_information')
                           for option in choices)
            if person['role'] == 'guest' and person['intention']['kind'] == 'rest':
                rest_paths.extend(option.get('approach') in ('rest_here', 'find_room') for option in choices)
            if person['role'] == 'guest' and person['intention']['kind'] == 'food_water':
                food_paths.extend(option.get('approach') == 'seek_food' for option in choices)
        assert not any(option.get('approach') == 'ask_reception' for person in guests
                       for option in available_decisions_v11(state, person['id']))
        assert any(rest_paths)
        assert any(food_paths)


def test_front_desk_staff_are_not_offered_to_ask_their_own_reception_desk():
    state = generate_scenario_v11(610823)
    staff = [person for person in state['people'].values()
             if person['role'] in ('manager', 'receptionist')]
    assert staff

    for person in staff:
        person['location'] = 'reception'
        person['intention'] = {'id': 'duty-1', 'kind': 'duty', 'status': 'active'}
        options = available_decisions_v11(state, person['id'])
        assert not any(option.get('approach') == 'ask_reception' for option in options)


def test_reception_staff_do_not_get_self_query_option_for_actionable_inquiry():
    state = generate_scenario_v11(21)
    staff = next(person for person in state['people'].values() if person['role'] == 'receptionist')
    staff['location'] = 'reception'
    staff['intention'] = {'id': 'staff-duty', 'kind': 'duty', 'status': 'active'}
    staff['knowledge'] = [item for item in staff['knowledge'] if item.get('topic') != 'road']
    staff['road_inquiry'] = {'id': 'staff-inquiry', 'status': 'open',
                             'reason': 'A guest asked whether they can travel',
                             'source_id': 'guest-question', 'created_at': state['time']}

    assert not any(option.get('approach') == 'ask_reception'
                   for option in available_decisions_v11(state, staff['id']))


def test_young_child_cannot_turn_a_grounded_inquiry_into_solo_reception_travel():
    state = generate_scenario_v11(21)
    child = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person['age'] <= 6
                 and person['location'] != 'reception' and _known_route(state, person, 'reception'))
    child['road_inquiry'] = {'id': 'child-inquiry', 'status': 'open',
                             'reason': 'A family member asked about travel',
                             'source_id': 'question-event', 'created_at': state['time']}

    assert not any(option.get('approach') == 'ask_reception'
                   or option.get('selected_approach') == 'ask_reception'
                   for option in available_decisions_v11(state, child['id']))


def test_blocked_solo_inquiry_retains_identity_and_suppresses_same_retry():
    state = generate_scenario_v11(21)
    person = state['people']['person_1']
    person['location'] = person['bedroom']
    person['intention'] = {'id': 'ordinary-rest', 'kind': 'rest', 'status': 'active'}
    person['road_inquiry'] = {'id': 'blocked-inquiry', 'status': 'open',
                              'reason': 'A family member asked whether they can travel',
                              'source_id': 'question-event', 'created_at': state['time']}
    route = _known_route(state, person, 'reception')
    edge = next(edge for edge in state['connections']
                if edge['from'] == person['location'] and edge['to'] == route[0])
    state['doors'][edge['door']]['barricaded'] = True
    option = next(option for option in available_decisions_v11(state, person['id'])
                  if option.get('inquiry_id') == 'blocked-inquiry')
    decision = SimpleNamespace(request_id=person['id'], request={'person_id': person['id']},
                               answer={'option_id': option['id']})

    state, _ = evolve_moment_v11(state, [decision])
    end = state['people'][person['id']]['activity']['ends_at']
    state, events = advance_v4(state, end, restore(state['random_state']))

    failed = next(event for event in events if event['kind'] == 'approach_failed')
    assert failed['data']['inquiry_id'] == 'blocked-inquiry'
    assert state['people'][person['id']]['attempts'][-1]['inquiry_id'] == 'blocked-inquiry'
    assert not any(option.get('inquiry_id') == 'blocked-inquiry'
                   and (option.get('approach') == 'ask_reception'
                        or option.get('selected_approach') == 'ask_reception')
                   for option in available_decisions_v11(state, person['id']))


def test_information_request_interrupts_guardian_and_child_as_one_group():
    state = generate_scenario_v11(21)
    asker, guardian, child = (state['people'][f'person_{number}'] for number in (1, 3, 4))
    for person in (asker, guardian, child):
        person['location'] = 'bedroom_2'
        person['known_locations'] = list(state['locations'])
        person['known_connections'] = [{'from': edge['from'], 'to': edge['to']}
                                       for edge in state['connections']]
        person['intention'] = {'id': f"ordinary-rest-{person['id']}", 'kind': 'rest', 'status': 'active'}
    asker['relationships'].append({'kind': 'companion', 'person_id': guardian['id'],
                                   'trust': 8, 'importance': 0.5})
    asker['road_inquiry'] = {'id': 'ask-guardian', 'status': 'open',
                             'reason': 'Where is the road report?', 'source_id': 'event-ask',
                             'created_at': state['time']}
    guardian['road_inquiry'] = {'id': 'guardian-inquiry', 'status': 'open',
                                'reason': 'A family member asked about travel',
                                'source_id': 'event-family', 'created_at': state['time']}
    ask = next(option for option in available_decisions_v11(state, asker['id'])
               if option.get('approach') == 'ask_person' and option['target'] == guardian['id'])
    travel = next(option for option in available_decisions_v11(state, guardian['id'])
                  if option.get('selected_approach') == 'ask_reception')
    state, _ = evolve_moment_v11(state, [SimpleNamespace(
        request_id=asker['id'], request={'person_id': asker['id']},
        answer={'option_id': ask['id']})])
    state, _ = advance_v4(state, 25, restore(state['random_state']))
    state, _ = evolve_moment_v11(state, [SimpleNamespace(
        request_id=guardian['id'], request={'person_id': guardian['id']},
        answer={'option_id': travel['id']})])
    state, events = advance_v4(state, 30, restore(state['random_state']))

    journey = next(iter(state['family_journeys'].values()))
    assert journey['status'] == 'interrupted'
    assert all(state['people'][person_id]['activity'] is None for person_id in (guardian['id'], child['id']))
    assert any(event['kind'] == 'family_travel_interrupted' for event in events)


def test_reply_delivery_interrupts_guardian_and_child_as_one_group():
    state = generate_scenario_v11(21)
    sender, guardian, child = (state['people'][f'person_{number}'] for number in (1, 3, 4))
    for person in (sender, guardian, child):
        person['location'] = 'bedroom_2'
        person['known_locations'] = list(state['locations'])
        person['known_connections'] = [{'from': edge['from'], 'to': edge['to']}
                                       for edge in state['connections']]
        person['intention'] = {'id': f"ordinary-rest-{person['id']}", 'kind': 'rest', 'status': 'active'}
    guardian['road_inquiry'] = {'id': 'guardian-inquiry', 'status': 'open',
                                'reason': 'A family member asked about travel',
                                'source_id': 'event-family', 'created_at': state['time']}
    sender['knowledge'].append({'id': 'road-report', 'kind': 'reported', 'topic': 'road',
                                'claim': 'The road is closed.', 'source': 'receptionist-1',
                                'time': state['time'], 'visibility': 'shareable'})
    sender['communication_requests'] = [{
        'id': 'reply-request', 'recipient_id': guardian['id'], 'topic': 'road',
        'source_event_id': 'question-event', 'created_at': state['time'], 'status': 'pending'}]
    travel = next(option for option in available_decisions_v11(state, guardian['id'])
                  if option.get('selected_approach') == 'ask_reception')
    state, _ = evolve_moment_v11(state, [SimpleNamespace(
        request_id=guardian['id'], request={'person_id': guardian['id']},
        answer={'option_id': travel['id']})])
    tell = next(option for option in available_decisions_v11(state, sender['id'])
                if option.get('message', {}).get('request_id') == 'reply-request')
    state, _ = evolve_moment_v11(state, [SimpleNamespace(
        request_id=sender['id'], request={'person_id': sender['id']},
        answer={'option_id': tell['id']})])
    end = state['people'][sender['id']]['activity']['ends_at']
    state['time'] = end
    state, events = complete_approach(state, sender['id'])

    journey = next(iter(state['family_journeys'].values()))
    assert journey['status'] == 'interrupted'
    assert all(state['people'][person_id]['activity'] is None for person_id in (guardian['id'], child['id']))
    assert any(event['kind'] == 'family_travel_interrupted'
               and event['data']['reason'] == 'message_received' for event in events)


def test_blocked_family_inquiry_records_identity_and_suppresses_same_retry():
    state = generate_scenario_v11(21)
    guardian, child = state['people']['person_3'], state['people']['person_4']
    guardian['intention'] = {'id': 'ordinary-rest', 'kind': 'rest', 'status': 'active'}
    guardian['road_inquiry'] = {'id': 'blocked-family-inquiry', 'status': 'open',
                                'reason': 'A family member asked whether they can travel',
                                'source_id': 'family-question', 'created_at': state['time']}
    route = _known_route(state, guardian, 'reception')
    edge = next(edge for edge in state['connections']
                if edge['from'] == guardian['location'] and edge['to'] == route[0])
    state['doors'][edge['door']]['barricaded'] = True
    proposal = next(option for option in available_decisions_v11(state, guardian['id'])
                    if option.get('inquiry_id') == 'blocked-family-inquiry')
    state, _ = evolve_moment_v11(state, [SimpleNamespace(
        request_id=guardian['id'], request={'person_id': guardian['id']},
        answer={'option_id': proposal['id']})])
    end = state['people'][guardian['id']]['activity']['ends_at']
    state, events = advance_v4(state, end, restore(state['random_state']))

    interrupted = next(event for event in events if event['kind'] == 'family_travel_interrupted')
    assert interrupted['data']['inquiry_id'] == 'blocked-family-inquiry'
    guardian, child = state['people'][guardian['id']], state['people'][child['id']]
    assert guardian['attempts'][-1]['inquiry_id'] == 'blocked-family-inquiry'
    assert child['activity'] is None
    assert not any(option.get('inquiry_id') == 'blocked-family-inquiry'
                   and (option.get('approach') == 'ask_reception'
                        or option.get('selected_approach') == 'ask_reception')
                   for option in available_decisions_v11(state, guardian['id']))


def test_road_inquiry_requires_a_recorded_reason_and_unknown_answer():
    state = generate_scenario_v11(21)
    person = next(person for person in state['people'].values() if person['role'] == 'guest')
    person['intention'] = {'id': 'ordinary-rest', 'kind': 'rest', 'status': 'active'}
    person['road_inquiry'] = {'id': 'inquiry-1', 'status': 'open',
                              'reason': 'A family member asked whether they can travel',
                              'source_id': 'question-event-1', 'created_at': 0}

    options = available_decisions_v11(state, person['id'])

    inquiry = next(option for option in options if option.get('inquiry_id') == 'inquiry-1')
    assert inquiry['approach'] == 'ask_reception'
    assert inquiry['inquiry_source_id'] == 'question-event-1'
    assert inquiry['inquiry_created_at'] == 0
    assert not any(option.get('approach') == 'ask_reception'
                   and not option.get('inquiry_id') for option in options)
    person['road_inquiry'].pop('created_at')
    assert not any(option.get('inquiry_id') == 'inquiry-1'
                   for option in available_decisions_v11(state, person['id']))
    person['road_inquiry']['created_at'] = 0
    person['knowledge'].append({'kind': 'reported', 'topic': 'road',
                                'claim': 'The road is closed because of the storm.',
                                'source': 'person_99', 'time': state['time']})
    assert not any(option.get('inquiry_id') == 'inquiry-1'
                   for option in available_decisions_v11(state, person['id']))


def test_perceived_local_danger_keeps_personal_shelter_choice_without_escape():
    state = generate_scenario_v11(22)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and not present_dependents(state, person['id']))
    guest['intention'] = {'id': 'ordinary-rest', 'kind': 'rest', 'status': 'active'}
    known_room = next(person['bedroom'] for person in state['people'].values()
                      if person['role'] == 'guest' and person['bedroom'] != guest['bedroom'])
    guest['location'] = 'lobby'
    guest['known_locations'] = sorted(set(guest['known_locations']) | {known_room})
    guest['known_room_locations'][known_room] = {'room_id': known_room,
                                                  'source_id': 'previous-visit',
                                                  'source_kind': 'observed', 'observed_at': 0}
    guest['known_connections'] = [{'from': edge['from'], 'to': edge['to']}
                                  for edge in state['connections']]
    guest['pending_observations'] = [{'event_id': 'threat-1', 'kind': 'zombie_attack',
                                      'time': state['time'], 'location': guest['location'],
                                      'description': 'A nearby person was attacked'}]

    options = available_decisions_v11(state, guest['id'])

    shelter = [option for option in options if option.get('purpose') == 'emergency_shelter']
    assert shelter
    guest['pending_observations'] = []
    assert not any(option.get('purpose') == 'emergency_shelter'
                   for option in available_decisions_v11(state, guest['id']))
    assert not any(option.get('approach') == 'start_escape'
                   or option.get('intention_kind') == 'leave' for option in options)


def test_family_grounded_road_inquiry_keeps_children_in_the_proposal():
    state = generate_scenario_v11(21)
    guardian = state['people']['person_3']
    guardian['intention'] = {'id': 'ordinary-rest', 'kind': 'rest', 'status': 'active'}
    guardian['road_inquiry'] = {'id': 'family-inquiry', 'status': 'open',
                                'reason': 'A family member asked whether they can travel',
                                'source_id': 'family-question', 'created_at': state['time']}

    options = available_decisions_v11(state, guardian['id'])
    proposal = next(option for option in options if option.get('inquiry_id') == 'family-inquiry')

    assert proposal['kind'] == 'family_travel_proposal'
    assert proposal['selected_approach'] == 'ask_reception'
    assert proposal['destination'] == 'reception'
    assert proposal['selected_option']['inquiry_source_id'] == 'family-question'
    assert not any(option.get('approach') == 'ask_reception' for option in options)
    state, _ = resolve_family_option(state, guardian['id'], proposal,
                                     restore(state['random_state']))
    approach = state['people'][guardian['id']]['approach']
    assert approach['kind'] == 'ask_reception'
    assert approach['inquiry_id'] == 'family-inquiry'
    assert approach['inquiry_source_id'] == 'family-question'


def test_guardian_has_no_new_choices_while_waiting_for_child_response():
    state = generate_scenario_v11(0)
    guardian = state['people']['person_5']
    child = state['people']['person_6']
    guardian['road_inquiry'] = {'id': 'family-inquiry', 'status': 'open',
                                'reason': 'A family member asked whether they can travel',
                                'source_id': 'family-question', 'created_at': state['time']}
    state, request = begin_family_travel_request(state, guardian['id'], 'reception', 'ask_reception')

    options = available_decisions_v11(state, guardian['id'])

    assert state['family_travel_requests'][request['id']]['status'] == 'awaiting_child_responses'
    assert child['id'] in request['response_ids']
    assert options == []


def test_guardian_alternate_destination_overrides_original_inquiry_approach():
    state = generate_scenario_v11(0)
    guardian, child = state['people']['person_5'], state['people']['person_6']
    guardian['location'] = child['location'] = 'lobby'
    for person in (guardian, child):
        person['known_locations'] = sorted(state['locations'])
        person['known_connections'] = [{'from': edge['from'], 'to': edge['to']}
                                       for edge in state['connections']]
    guardian['intention'] = {'id': 'rest', 'kind': 'rest', 'status': 'active'}
    guardian['road_inquiry'] = {'id': 'alternate-inquiry', 'status': 'open',
                                'reason': 'A family member asked about travel',
                                'source_id': 'alternate-question', 'created_at': state['time']}
    proposal = next(option for option in available_decisions_v11(state, guardian['id'])
                    if option.get('inquiry_id') == 'alternate-inquiry')
    assert proposal['kind'] == 'family_travel_proposal'
    assert 'lounge' in proposal['alternate_destinations']
    state, request = begin_family_travel_request(
        state, guardian['id'], proposal['destination'], proposal['selected_approach'],
        selected_option=proposal['selected_option'])
    request = state['family_travel_requests'][request['id']]
    request.update({'selected_target': proposal['selected_target'],
                    'alternate_destinations': ['lounge'], 'status': 'awaiting_guardian_review',
                    'responses': {child['id']: {'option_id': 'family_travel:negotiate:lounge',
                                                'alternate_destination': 'lounge'}}})
    option = {'id': 'family_travel:accept_alternate_destination:lounge',
              'kind': 'family_travel_review', 'request_id': request['id']}

    state, _ = resolve_family_option(state, guardian['id'], option, restore(state['random_state']))

    journey = next(iter(state['family_journeys'].values()))
    approach = state['people'][guardian['id']]['approach']
    assert journey['destination'] == 'lounge'
    assert approach['kind'] == 'travel_to'
    assert approach['target'] == 'lounge'


def test_family_reception_inquiry_retry_is_scoped_to_its_inquiry():
    state = generate_scenario_v11(21)
    guardian = state['people']['person_3']
    guardian['location'] = 'reception'
    state['people']['person_4']['location'] = 'reception'
    guardian['road_inquiry'] = {'id': 'family-road-inquiry', 'status': 'open',
                                'reason': 'A family member asked whether they can travel',
                                'source_id': 'family-road-question', 'created_at': state['time']}
    guardian['attempts'].append({'approach': 'ask_reception', 'target': 'reception',
                                 'inquiry_id': 'family-road-inquiry', 'time': state['time'],
                                 'outcome': 'unattended'})

    assert not any(option.get('inquiry_id') == 'family-road-inquiry'
                   and (option.get('approach') == 'ask_reception'
                        or option.get('selected_approach') == 'ask_reception')
                   for option in available_decisions_v11(state, guardian['id']))
    guardian['road_inquiry'] = {**guardian['road_inquiry'], 'id': 'new-family-road-inquiry',
                                'source_id': 'new-family-question'}
    proposal = next(option for option in available_decisions_v11(state, guardian['id'])
                    if option.get('inquiry_id') == 'new-family-road-inquiry'
                    and option.get('selected_approach') == 'ask_reception')

    assert proposal['kind'] == 'family_travel_proposal'


def test_failed_reception_inquiry_is_suppressed_until_new_information():
    state = generate_scenario_v11(21)
    asker = state['people']['person_1']
    asker['location'] = 'reception'
    asker['intention'] = {'id': 'ordinary-rest', 'kind': 'rest', 'status': 'active'}
    asker['road_inquiry'] = {'id': 'reception-inquiry', 'status': 'open',
                             'reason': 'A family member asked whether they can travel',
                             'source_id': 'reception-question', 'created_at': state['time']}
    for staff in state['people'].values():
        if staff['role'] in ('manager', 'receptionist'):
            staff['location'] = 'lounge'
    option = next(option for option in available_decisions_v11(state, asker['id'])
                  if option.get('inquiry_id') == 'reception-inquiry')
    state, _ = start_approach(state, asker['id'], 'ask_reception', 'reception', None,
                              selected_option=option)
    state['time'] = state['people'][asker['id']]['activity']['ends_at']
    state, events = complete_approach(state, asker['id'])

    assert events[0]['data']['outcome'] == 'unattended'
    assert not any(option.get('inquiry_id') == 'reception-inquiry'
                   for option in available_decisions_v11(state, asker['id']))
    asker['pending_observations'].append({'event_id': 'new-update', 'kind': 'conversation',
                                          'time': state['time'] + 1})
    state['time'] += 1
    assert any(option.get('inquiry_id') == 'reception-inquiry'
               for option in available_decisions_v11(state, asker['id']))


def test_turned_sender_cannot_choose_or_complete_a_reply():
    state = generate_scenario_v11(45)
    sender, recipient = state['people']['person_1'], state['people']['person_2']
    sender['location'] = recipient['location'] = 'lobby'
    sender['knowledge'].append({'id': 'report-turned-sender', 'kind': 'reported', 'topic': 'road',
                                'claim': 'The road is closed.', 'source': 'receptionist-1',
                                'time': 0, 'visibility': 'shareable'})
    sender['communication_requests'] = [{'id': 'request-turned-sender', 'recipient_id': recipient['id'],
                                         'topic': 'road', 'source_event_id': 'question-turned-sender',
                                         'created_at': 0, 'status': 'pending'}]
    option = next(item for item in available_decisions_v11(state, sender['id'])
                  if item.get('approach') == 'tell_person')
    state, _ = start_approach(state, sender['id'], 'tell_person', recipient['id'], None,
                              selected_option=option)
    state['people'][sender['id']]['infection']['status'] = 'turned'
    assert not any(item.get('approach') == 'tell_person'
                   for item in available_decisions_v11(state, sender['id']))
    state['time'] = state['people'][sender['id']]['activity']['ends_at']
    state, events = complete_approach(state, sender['id'])

    assert events[0]['data']['outcome'] == 'not_delivered'
    assert sender['communication_requests'][0]['status'] == 'pending'
    assert sender['sent_messages'] == []
    assert not any(item.get('claim') == 'The road is closed.' for item in recipient['knowledge'])


def test_reception_delivers_its_sourced_closed_road_report_only_when_staff_is_present():
    state = generate_scenario_v11(34)
    guest = next(person for person in state['people'].values() if person['role'] == 'guest')
    guest['location'] = 'reception'
    guest['intention'] = {'id': 'road-question', 'kind': 'road_information', 'status': 'active'}
    guest['road_inquiry'] = {'id': 'road-inquiry-1', 'status': 'open',
                             'reason': 'A companion asked about travel',
                             'source_id': 'question-event-1', 'created_at': state['time']}
    for person in state['people'].values():
        if person['role'] in ('manager', 'receptionist'):
            person['location'] = 'lounge'
    receptionist = next(person for person in state['people'].values()
                        if person['role'] == 'receptionist')
    receptionist['location'] = 'reception'

    selected = {'topic': 'road', 'inquiry_id': 'road-inquiry-1',
                'inquiry_reason': guest['road_inquiry']['reason'],
                'inquiry_source_id': 'question-event-1',
                'inquiry_created_at': state['time']}
    state, _ = start_approach(state, guest['id'], 'ask_reception', 'reception', None,
                              selected_option=selected)
    ends_at = state['people'][guest['id']]['activity']['ends_at']
    assert not any(item.get('topic') == 'road' for item in guest['knowledge'])
    state['time'] = ends_at - 1
    state, events = complete_approach(state, guest['id'])
    assert events == []
    assert not any(item.get('topic') == 'road' for item in state['people'][guest['id']]['knowledge'])
    state['time'] = ends_at
    state, events = complete_approach(state, guest['id'])

    report = state['people'][guest['id']]['knowledge'][-1]
    assert report['claim'] == 'The road is closed because of the storm.'
    assert report['source'] == receptionist['id']
    assert events[0]['data']['confirmed'] is True
    assert state['outside']['road_blocked'] is True
    assert guest['road_inquiry']['status'] == 'answered'
    assert guest['intention']['status'] == 'completed'

    unattended = generate_scenario_v11(35)
    asker = next(person for person in unattended['people'].values() if person['role'] == 'guest')
    asker['location'] = 'reception'
    asker['intention'] = {'id': 'road-question', 'kind': 'road_information', 'status': 'active'}
    for person in unattended['people'].values():
        if person['role'] in ('manager', 'receptionist'):
            person['location'] = 'lounge'
    unattended, _ = start_approach(unattended, asker['id'], 'ask_reception', 'reception', None)
    unattended['time'] = unattended['people'][asker['id']]['activity']['ends_at']
    unattended, events = complete_approach(unattended, asker['id'])

    assert events[0]['data']['outcome'] == 'unattended'
    assert not any(item.get('topic') == 'road'
                   for item in unattended['people'][asker['id']]['knowledge'])

    uninformed = generate_scenario_v11(36)
    asker = next(person for person in uninformed['people'].values() if person['role'] == 'guest')
    asker['location'] = 'reception'
    asker['intention'] = {'id': 'road-question', 'kind': 'road_information', 'status': 'active'}
    for person in uninformed['people'].values():
        if person['role'] == 'manager':
            person['location'] = 'lounge'
        elif person['role'] == 'receptionist':
            person['location'] = 'reception'
            person['knowledge'] = [item for item in person['knowledge'] if item.get('topic') != 'road']
    uninformed, _ = start_approach(uninformed, asker['id'], 'ask_reception', 'reception', None)
    uninformed['time'] = uninformed['people'][asker['id']]['activity']['ends_at']
    uninformed, events = complete_approach(uninformed, asker['id'])

    assert events[0]['data']['outcome'] == 'unhelpful_answer'
    assert uninformed['people'][asker['id']]['intention']['status'] == 'active'
    assert not any(item.get('topic') == 'road'
                   for item in uninformed['people'][asker['id']]['knowledge'])


def test_messages_answer_sender_recorded_requests_with_a_frozen_claim_and_no_private_leak():
    state = generate_scenario_v11(44)
    sender, recipient = state['people']['person_1'], state['people']['person_2']
    sender['location'] = recipient['location'] = 'lobby'
    sender['knowledge'].extend([
        {'id': 'road-closed-v1', 'kind': 'reported', 'topic': 'road',
         'claim': 'The road is closed.', 'source': 'receptionist-1', 'time': 10,
         'visibility': 'shareable'},
        {'id': 'private-road-rumour', 'kind': 'reported', 'topic': 'road',
         'claim': 'A private rumour.', 'source': 'person_3', 'time': 11,
         'visibility': 'private'},
        {'id': 'food-v1', 'kind': 'reported', 'topic': 'supplies',
         'claim': 'The restaurant has food.', 'source': 'person_4', 'time': 12,
         'visibility': 'shareable'},
    ])
    sender['communication_requests'] = [{
        'id': 'request-road-1', 'recipient_id': recipient['id'], 'topic': 'road',
        'question': 'Is the road open?', 'source_event_id': 'question-event-1',
        'created_at': state['time'], 'status': 'pending',
    }]
    recipient['knowledge'].append({'claim': 'Recipient-only private fact', 'visibility': 'private'})

    options = available_decisions_v11(state, sender['id'])
    messages = [option for option in options if option.get('approach') == 'tell_person']

    assert len(messages) == 1
    option = messages[0]
    assert option['message']['claim_id'] == 'road-closed-v1'
    assert option['message']['claim'] == 'The road is closed.'
    assert option['message']['request_source_event_id'] == 'question-event-1'
    selected_intention_id = sender['intention']['id']
    recipient['knowledge'].append({'claim': 'Another hidden fact', 'visibility': 'private'})
    assert [item['id'] for item in available_decisions_v11(state, sender['id'])
            if item.get('approach') == 'tell_person'] == [option['id']]

    state, _ = resolve_decisions_v4(
        state, [{'person_id': sender['id'], 'option_id': option['id']}],
        restore(state['random_state']), options_for=available_decisions_v11)
    sender, recipient = state['people'][sender['id']], state['people'][recipient['id']]
    sender['knowledge'].append({'id': 'road-open-v2', 'kind': 'reported', 'topic': 'road',
                                'claim': 'The road has reopened.', 'source': 'new-source',
                                'time': 13, 'visibility': 'shareable'})
    state['time'] = sender['activity']['ends_at']
    state, events = complete_approach(state, sender['id'])

    delivered = state['people'][recipient['id']]['knowledge'][-1]
    assert delivered['claim'] == 'The road is closed.'
    assert delivered['source'] == sender['id']
    assert delivered['original_source'] == 'receptionist-1'
    assert events[0]['data']['claim_id'] == 'road-closed-v1'
    assert events[0]['data']['approach_id']
    assert events[0]['data']['intention_id'] == selected_intention_id
    assert sender['sent_messages'] == [{
        'request_id': 'request-road-1', 'claim_id': 'road-closed-v1',
        'recipient_id': recipient['id'], 'sent_at': state['time'], 'outcome': 'delivered',
    }]
    assert sender['communication_requests'][0]['status'] == 'answered'
    with pytest.raises(ValueError, match='Decision was not offered'):
        resolve_decisions_v4(
            state, [{'person_id': sender['id'], 'option_id': option['id']}],
            restore(state['random_state']), options_for=available_decisions_v11)
    assert not any(option.get('message', {}).get('request_id') == 'request-road-1'
                   for option in available_decisions_v11(state, sender['id']))
    sender['communication_requests'].append({
        'id': 'request-road-again', 'recipient_id': recipient['id'], 'topic': 'road',
        'source_event_id': 'question-event-again', 'created_at': state['time'], 'status': 'pending',
    })
    assert any(option.get('message', {}).get('request_id') == 'request-road-again'
               for option in available_decisions_v11(state, sender['id']))


def test_failed_message_delivery_keeps_request_open_and_records_no_receipt():
    state = generate_scenario_v11(45)
    sender, recipient = state['people']['person_1'], state['people']['person_2']
    sender['location'] = recipient['location'] = 'lobby'
    sender['knowledge'].append({'id': 'report-1', 'kind': 'reported', 'topic': 'road',
                                'claim': 'The road is closed.', 'source': 'receptionist-1',
                                'time': 0, 'visibility': 'shareable'})
    sender['communication_requests'] = [{'id': 'request-1', 'recipient_id': recipient['id'],
                                         'topic': 'road', 'source_event_id': 'question-event-2',
                                         'created_at': 0, 'status': 'pending'}]
    option = next(item for item in available_decisions_v11(state, sender['id'])
                  if item.get('approach') == 'tell_person')

    state, _ = start_approach(state, sender['id'], 'tell_person', recipient['id'], None,
                              selected_option=option)
    state['people'][recipient['id']]['location'] = 'restaurant'
    state['time'] = sender['activity']['ends_at']
    state, events = complete_approach(state, sender['id'])

    assert events[0]['data']['outcome'] == 'not_delivered'
    assert events[0]['data']['request_id'] == 'request-1'
    assert events[0]['data']['claim_id'] == 'report-1'
    assert events[0]['data']['requested_recipient_id'] == recipient['id']
    assert sender['communication_requests'][0]['status'] == 'pending'
    assert sender['sent_messages'] == []
    assert not any(item.get('claim') == 'The road is closed.'
                   for item in state['people'][recipient['id']]['knowledge'])
    state['people'][recipient['id']]['location'] = 'lobby'
    assert any(option.get('message', {}).get('request_id') == 'request-1'
               for option in available_decisions_v11(state, sender['id']))


def test_message_selected_before_recipient_dies_is_not_delivered():
    state = generate_scenario_v11(47)
    sender, recipient = state['people']['person_1'], state['people']['person_2']
    sender['location'] = recipient['location'] = 'lobby'
    sender['knowledge'].append({'id': 'report-2', 'kind': 'reported', 'topic': 'road',
                                'claim': 'The road is closed.', 'source': 'receptionist-1',
                                'time': 0, 'visibility': 'shareable'})
    sender['communication_requests'] = [{'id': 'request-2', 'recipient_id': recipient['id'],
                                         'topic': 'road', 'source_event_id': 'question-event-3',
                                         'created_at': 0, 'status': 'pending'}]
    option = next(item for item in available_decisions_v11(state, sender['id'])
                  if item.get('approach') == 'tell_person')
    state, _ = start_approach(state, sender['id'], 'tell_person', recipient['id'], None,
                              selected_option=option)
    state['people'][recipient['id']]['infection']['status'] = 'turned'
    state['time'] = state['people'][sender['id']]['activity']['ends_at']
    state, events = complete_approach(state, sender['id'])

    assert events[0]['data']['outcome'] == 'not_delivered'
    assert events[0]['data']['request_id'] == 'request-2'
    assert events[0]['data']['claim_id'] == 'report-2'
    assert events[0]['data']['requested_recipient_id'] == recipient['id']
    assert sender['communication_requests'][0]['status'] == 'pending'
    assert sender['sent_messages'] == []
    assert not any(item.get('claim') == 'The road is closed.'
                   for item in state['people'][recipient['id']]['knowledge'])


def test_topic_specific_ask_does_not_request_information_from_turned_companion():
    state = generate_scenario_v11(48)
    asker = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('relationships'))
    companion_id = next(item['person_id'] for item in asker['relationships']
                        if item.get('kind') == 'companion')
    responder = state['people'][companion_id]
    asker['location'] = responder['location'] = 'lobby'
    asker['road_inquiry'] = {'id': 'inquiry-turned', 'status': 'open',
                             'reason': 'A companion asked about travel',
                             'source_id': 'question-event-turned', 'created_at': state['time']}
    option = next(item for item in available_decisions_v11(state, asker['id'])
                  if item.get('inquiry_id') == 'inquiry-turned'
                  and item.get('target') == companion_id)
    state, _ = resolve_decisions_v4(
        state, [{'person_id': asker['id'], 'option_id': option['id']}],
        restore(state['random_state']), options_for=available_decisions_v11)
    state['people'][companion_id]['infection']['status'] = 'turned'
    state['time'] = state['people'][asker['id']]['activity']['ends_at']
    state, events = complete_approach(state, asker['id'])

    assert events[0]['data']['outcome'] == 'unattended'
    assert not state['people'][companion_id]['communication_requests']


def test_companion_question_creates_a_replyable_request_that_uses_later_knowledge():
    state = generate_scenario_v11(46)
    asker = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('relationships'))
    companion_id = next(relation['person_id'] for relation in asker['relationships']
                        if relation.get('kind') == 'companion')
    responder = state['people'][companion_id]
    asker['location'] = responder['location'] = 'lobby'
    asker['intention'] = {'id': 'road-question', 'kind': 'road_information', 'status': 'active'}
    asker['road_inquiry'] = {'id': 'inquiry-from-family', 'status': 'open',
                             'reason': 'A family member asked whether they can travel',
                             'source_id': 'family-question-event', 'created_at': state['time']}
    ask_option = next(option for option in available_decisions_v11(state, asker['id'])
                      if option.get('approach') == 'ask_person' and option.get('target') == responder['id'])

    state, _ = resolve_decisions_v4(
        state, [{'person_id': asker['id'], 'option_id': ask_option['id']}],
        restore(state['random_state']), options_for=available_decisions_v11)
    asker, responder = state['people'][asker['id']], state['people'][responder['id']]
    state['time'] = asker['activity']['ends_at']
    state, events = complete_approach(state, asker['id'])

    assert events[1]['kind'] == 'information_requested'
    request = responder['communication_requests'][0]
    assert request['recipient_id'] == asker['id']
    assert request['source_event_id'] == events[1]['id']
    assert request['inquiry_id'] == 'inquiry-from-family'
    assert any(observation['event_id'] == events[1]['id']
               for observation in responder['pending_observations'])
    assert not any(option.get('inquiry_id') == 'inquiry-from-family'
                   and option.get('target') == responder['id']
                   for option in available_decisions_v11(state, asker['id']))
    asker['pending_observations'].append({'event_id': 'new-event', 'kind': 'conversation',
                                          'time': state['time'] + 1})
    state['time'] += 1
    new_option = next(option for option in available_decisions_v11(state, asker['id'])
                      if option.get('inquiry_id') == 'inquiry-from-family'
                      and option.get('target') == responder['id'])
    state, _ = resolve_decisions_v4(
        state, [{'person_id': asker['id'], 'option_id': new_option['id']}],
        restore(state['random_state']), options_for=available_decisions_v11)
    asker = state['people'][asker['id']]
    state['time'] = asker['activity']['ends_at']
    state, retry_events = complete_approach(state, asker['id'])
    assert retry_events[0]['data']['outcome'] == 'unhelpful_answer'
    assert len(state['people'][responder['id']]['communication_requests']) == 1
    asker['road_inquiry'] = {**asker['road_inquiry'], 'id': 'new-inquiry',
                             'source_id': 'new-question-event'}
    assert any(option.get('inquiry_id') == 'new-inquiry'
               and option.get('target') == responder['id']
               for option in available_decisions_v11(state, asker['id']))
    asker['road_inquiry'] = {**asker['road_inquiry'], 'id': 'inquiry-from-family',
                             'source_id': 'family-question-event'}

    responder = state['people'][responder['id']]
    responder['knowledge'].append({'id': 'later-road-report', 'kind': 'reported', 'topic': 'road',
                                   'claim': 'The road is closed.', 'source': 'receptionist-1',
                                   'time': state['time'], 'visibility': 'shareable'})
    answer_option = next(option for option in available_decisions_v11(state, responder['id'])
                         if option.get('approach') == 'tell_person')
    assert answer_option['message']['request_id'] == request['id']
    state, _ = resolve_decisions_v4(
        state, [{'person_id': responder['id'], 'option_id': answer_option['id']}],
        restore(state['random_state']), options_for=available_decisions_v11)
    responder = state['people'][responder['id']]
    state['time'] = responder['activity']['ends_at']
    state, delivered_events = complete_approach(state, responder['id'])

    assert delivered_events[0]['data']['outcome'] == 'delivered'
    assert state['people'][asker['id']]['knowledge'][-1]['claim'] == 'The road is closed.'
    assert responder['communication_requests'][0]['status'] == 'answered'
    assert state['people'][asker['id']]['road_inquiry']['status'] == 'answered'
    assert state['people'][asker['id']]['intention']['status'] == 'completed'
