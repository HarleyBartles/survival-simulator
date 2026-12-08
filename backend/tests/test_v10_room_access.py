import json
from random import Random
from types import SimpleNamespace

import pytest

from simulation.domain.v4.travel import advance_v4, start_leg
from simulation.domain.versions import functions_for_version, scenario_for_version


def _teach_room_route(state, person, room):
    corridor = next(edge['from'] for edge in state['connections']
                    if edge['to'] == room and state['locations'][edge['from']]['kind'].startswith('corridor'))
    if room not in person['known_locations']:
        person['known_locations'].append(room)
    person['known_room_locations'][room] = {
        'room_id': room, 'source_id': 'observed-arrival', 'source_kind': 'personal_observation',
        'observed_at': state['time'],
    }
    if not any(edge == {'from': corridor, 'to': room} for edge in person['known_connections']):
        person['known_connections'].append({'from': corridor, 'to': room})
    if not any(edge == {'from': room, 'to': corridor} for edge in person['known_connections']):
        person['known_connections'].append({'from': room, 'to': corridor})
    return corridor


def test_v10_snapshots_store_access_state_without_global_master_keys():
    state = scenario_for_version(12, 1701)

    assert state['version'] == 12
    assert state['configuration']['context_semantics_version'] == 'hotel-person-state-v10'
    assert state['room_access_requests'] == {}
    assert state['room_access_grants'] == {}
    assert all('master_key' not in person['possessions'] for person in state['people'].values())
    json.dumps(state)


def test_v9_snapshots_are_rejected_after_the_v10_cutover():
    with pytest.raises(ValueError, match='Unsupported snapshot version: 9'):
        functions_for_version(9)


def test_v10_jev_packet_explains_room_access_is_engine_enforced():
    handlers = functions_for_version(12)
    state = scenario_for_version(12, 1702)

    request = handlers['prepare_decisions'](state)[0]
    contract = request['context']['decision_contract']

    assert contract['id'] == 'hotel-person-state-v10'
    assert 'room_access' in contract['fields']
    assert 'engine' in contract['fields']['room_access']['effect']
    assert 'Jev' in contract['fields']['room_access']['effect']


def test_security_cannot_enter_a_guest_room_with_legacy_master_key_alone():
    state = scenario_for_version(12, 1703)
    security = next(person for person in state['people'].values() if person['role'] == 'security')
    room = next(person['bedroom'] for person in state['people'].values()
                if person['role'] == 'guest' and person.get('bedroom') != security.get('bedroom'))
    security['location'] = 'corridor_1'
    security['possessions'].append('master_key')

    traveling, _ = start_leg(state, security['id'], room, route=[room])
    arrival_at = traveling['people'][security['id']]['activity']['ends_at']
    arrived, events = advance_v4(traveling, arrival_at, Random(31))

    assert arrived['people'][security['id']]['location'] == 'corridor_1'
    assert any(event['kind'] == 'travel_interrupted'
               and event['data'].get('reason') == 'room_access_denied' for event in events)


def test_room_location_knowledge_does_not_authorize_entry_through_an_unlocked_door():
    state = scenario_for_version(12, 1704)
    visitor = next(person for person in state['people'].values() if person['role'] == 'guest')
    room = next(person['bedroom'] for person in state['people'].values()
                if person['role'] == 'guest' and person['bedroom'] != visitor['bedroom'])
    corridor = _teach_room_route(state, visitor, room)
    visitor['location'] = corridor
    door_id = next(edge['door'] for edge in state['connections']
                   if edge['from'] == corridor and edge['to'] == room)
    state['doors'][door_id].update({'locked': False, 'open': False})

    traveling, _ = start_leg(state, visitor['id'], room, route=[room])
    arrival_at = traveling['people'][visitor['id']]['activity']['ends_at']
    arrived, events = advance_v4(traveling, arrival_at, Random(32))

    assert arrived['people'][visitor['id']]['location'] == corridor
    assert any(event['kind'] == 'travel_interrupted'
               and event['data'].get('reason') == 'room_access_denied' for event in events)


def test_assigned_resident_can_exit_a_locked_room_and_door_relocks_after_passage():
    state = scenario_for_version(12, 1705)
    resident = next(person for person in state['people'].values()
                    if person['role'] == 'guest' and person.get('bedroom'))
    room = resident['bedroom']
    corridor = next(edge['to'] for edge in state['connections']
                    if edge['from'] == room
                    and state['locations'][edge['to']]['kind'].startswith('corridor'))
    door_id = next(edge['door'] for edge in state['connections']
                   if edge['from'] == room and edge['to'] == corridor)
    resident['location'] = room
    state['doors'][door_id].update({'locked': True, 'open': False})

    traveling, _ = start_leg(state, resident['id'], corridor, route=[corridor])
    arrival_at = traveling['people'][resident['id']]['activity']['ends_at']
    arrived, _ = advance_v4(traveling, arrival_at, Random(33))

    assert arrived['people'][resident['id']]['location'] == corridor
    assert arrived['doors'][door_id] == {'id': door_id, 'locked': True,
                                         'opens_from_inside': True, 'barricaded': False,
                                         'open': False}


def test_assigned_resident_can_return_to_own_room_but_assignment_is_not_a_guest_pass():
    state = scenario_for_version(12, 1709)
    guests = [person for person in state['people'].values() if person['role'] == 'guest']
    resident, other = guests[0], next(person for person in guests if person['bedroom'] != guests[0]['bedroom'])
    room = resident['bedroom']
    corridor = _teach_room_route(state, resident, room)
    _teach_room_route(state, other, room)
    resident['location'] = corridor
    other['location'] = corridor
    door_id = next(edge['door'] for edge in state['connections']
                   if edge['from'] == corridor and edge['to'] == room)
    state['doors'][door_id].update({'locked': True, 'open': False})

    returning, _ = start_leg(state, resident['id'], room, route=[room])
    arrival_at = returning['people'][resident['id']]['activity']['ends_at']
    home, _ = advance_v4(returning, arrival_at, Random(36))
    denied, events = start_leg(home, other['id'], room, route=[room])
    denial_time = denied['people'][other['id']]['activity']['ends_at']
    stayed_outside, blocked = advance_v4(denied, denial_time, Random(37))

    assert home['people'][resident['id']]['location'] == room
    assert stayed_outside['people'][other['id']]['location'] == corridor
    assert any(event['kind'] == 'travel_interrupted'
               and event['data'].get('reason') == 'room_access_denied' for event in blocked)


def test_explicit_host_refusal_blocks_even_direct_observed_security_authority():
    state = scenario_for_version(12, 1710)
    host = next(person for person in state['people'].values() if person['role'] == 'guest')
    security = next(person for person in state['people'].values() if person['role'] == 'security')
    room = host['bedroom']
    source_id = 'observed-threat-1'
    security['location'] = next(edge['from'] for edge in state['connections']
                                if edge['to'] == room and state['locations'][edge['from']]['kind'].startswith('corridor'))
    security['room_access_authority'] = {
        'room_id': room, 'kind': 'observed_immediate_threat', 'source_event_id': source_id,
    }
    security['pending_observations'].append({'event_id': source_id})
    state['room_access_requests']['refused-1'] = {
        'id': 'refused-1', 'room_id': room, 'host_ids': [host['id']],
        'responses': {host['id']: 'refuse'}, 'status': 'refused',
    }

    travelling, _ = start_leg(state, security['id'], room, route=[room])
    arrival_at = travelling['people'][security['id']]['activity']['ends_at']
    remained_outside, events = advance_v4(travelling, arrival_at, Random(38))

    assert remained_outside['people'][security['id']]['location'] != room
    assert any(event['kind'] == 'travel_interrupted'
               and event['data'].get('reason') == 'room_access_denied' for event in events)


@pytest.mark.parametrize('request_status,grant_status', [
    ('pending', None),
    ('admitted', 'expired'),
])
def test_absent_host_or_stale_grant_never_authorizes_a_known_room(request_status, grant_status):
    state = scenario_for_version(12, 1711)
    visitor = next(person for person in state['people'].values() if person['role'] == 'guest')
    host = next(person for person in state['people'].values()
                if person['role'] == 'guest' and person['bedroom'] != visitor['bedroom'])
    room = host['bedroom']
    corridor = _teach_room_route(state, visitor, room)
    visitor['location'] = corridor
    state['room_access_requests']['request-1'] = {
        'id': 'request-1', 'room_id': room, 'requester_id': visitor['id'],
        'visitor_ids': [visitor['id']], 'host_ids': [host['id']], 'status': request_status,
        'responses': {}, 'expires_at': 0,
    }
    host['location'] = 'reception'
    if grant_status:
        state['room_access_grants']['grant-1'] = {
            'id': 'grant-1', 'room_id': room, 'visitor_ids': [visitor['id']],
            'status': grant_status, 'expires_at': 0,
        }

    travelling, _ = start_leg(state, visitor['id'], room, route=[room])
    arrival_at = travelling['people'][visitor['id']]['activity']['ends_at']
    stayed_outside, events = advance_v4(travelling, arrival_at, Random(39))

    assert stayed_outside['people'][visitor['id']]['location'] == corridor
    assert any(event['kind'] == 'travel_interrupted'
               and event['data'].get('reason') == 'room_access_denied' for event in events)


def test_companion_at_known_room_door_can_request_one_named_visit():
    state = scenario_for_version(12, 1712)
    guests = [person for person in state['people'].values()
              if person['role'] == 'guest' and person['age'] >= 18]
    visitor = guests[0]
    host = next(person for person in guests if person['bedroom'] != visitor['bedroom'])
    corridor = _teach_room_route(state, visitor, host['bedroom'])
    visitor['known_person_locations'][host['id']] = {
        'person_id': host['id'], 'location': host['bedroom'], 'observed_at': 0,
        'source_id': 'observed-arrival', 'source_kind': 'personal_observation',
    }
    visitor['relationships'].append({'person_id': host['id'], 'kind': 'companion', 'trust': 7})
    visitor['intention'] = {'id': 'visit-friend', 'kind': 'companionship', 'target': host['id'],
                            'status': 'active', 'started_at': 0, 'reason': 'Spend time together'}
    visitor['location'] = corridor

    options = functions_for_version(12)['available_actions'](state, visitor['id'])

    request = next(option for option in options if option['kind'] == 'room_access_request')
    assert request['room_id'] == host['bedroom']
    assert request['visitor_ids'] == [visitor['id']]


def test_child_does_not_receive_a_solo_route_or_request_into_a_private_room():
    state = scenario_for_version(12, 1718)
    visitor = next(person for person in state['people'].values()
                   if person['role'] == 'guest' and person['age'] < 13)
    host = next(person for person in state['people'].values()
                if person['role'] == 'guest' and person['bedroom'] != visitor['bedroom'])
    _teach_room_route(state, visitor, host['bedroom'])
    visitor['known_person_locations'][host['id']] = {
        'person_id': host['id'], 'location': host['bedroom'], 'observed_at': 0,
        'source_id': 'observed-arrival', 'source_kind': 'personal_observation',
    }
    visitor['relationships'].append({'person_id': host['id'], 'kind': 'companion', 'trust': 7})
    visitor['intention'] = {'id': 'visit-friend', 'kind': 'companionship', 'target': host['id'],
                            'status': 'active', 'started_at': 0, 'reason': 'Spend time together'}

    options = functions_for_version(12)['available_actions'](state, visitor['id'])

    assert not any(option.get('kind') == 'room_access_request'
                   or (option.get('kind') == 'approach' and option.get('approach') == 'meet_companion')
                   for option in options)


def test_only_an_adult_resident_present_at_the_door_gets_admit_or_refuse_choices():
    state = scenario_for_version(12, 1713)
    visitor = next(person for person in state['people'].values() if person['role'] == 'guest')
    host = next(person for person in state['people'].values()
                if person['role'] == 'guest' and person['bedroom'] != visitor['bedroom']
                and person['age'] >= 18)
    visitor['location'] = _teach_room_route(state, visitor, host['bedroom'])
    request_id = 'room-access-1'
    state['room_access_requests'][request_id] = {
        'id': request_id, 'room_id': host['bedroom'], 'requester_id': visitor['id'],
        'visitor_ids': [visitor['id']], 'purpose': 'social_visit', 'requested_at': 0,
        'expires_at': 600, 'host_ids': [host['id']], 'responses': {}, 'status': 'pending',
    }
    host['location'] = host['bedroom']
    host['pending_room_access_request_ids'].append(request_id)

    options = functions_for_version(12)['available_actions'](state, host['id'])

    assert {option['id'] for option in options} >= {
        f'room_access:admit:{request_id}', f'room_access:refuse:{request_id}'
    }
    visitor['location'] = visitor['bedroom']
    assert not any(option['id'].startswith('room_access:')
                   for option in functions_for_version(12)['available_actions'](state, visitor['id']))


def _decision(person_id, option_id):
    return SimpleNamespace(request_id=person_id,
                           request={'person_id': person_id}, answer={'option_id': option_id})


def test_approved_room_visit_records_request_admission_and_named_entry():
    handlers = functions_for_version(12)
    state = scenario_for_version(12, 1714)
    guests = [person for person in state['people'].values()
              if person['role'] == 'guest' and person['age'] >= 18]
    visitor = guests[0]
    host = next(person for person in guests if person['bedroom'] != visitor['bedroom'])
    corridor = _teach_room_route(state, visitor, host['bedroom'])
    visitor['known_person_locations'][host['id']] = {
        'person_id': host['id'], 'location': host['bedroom'], 'observed_at': 0,
        'source_id': 'observed-arrival', 'source_kind': 'personal_observation',
    }
    visitor['relationships'].append({'person_id': host['id'], 'kind': 'companion', 'trust': 7})
    visitor['intention'] = {'id': 'visit-friend', 'kind': 'companionship', 'target': host['id'],
                            'status': 'active', 'started_at': 0, 'reason': 'Spend time together'}
    visitor['location'] = corridor
    host['location'] = host['bedroom']

    request_option = next(option for option in handlers['available_actions'](state, visitor['id'])
                          if option['kind'] == 'room_access_request')
    state, requested = handlers['evolve_moment'](state, [_decision(visitor['id'], request_option['id'])])
    request_id = next(event['data']['request_id'] for event in requested
                      if event['kind'] == 'room_access_requested')
    wait = state['people'][visitor['id']]['activity']
    assert wait['kind'] == 'wait'
    assert wait['condition'] == {'kind': 'room_access_response', 'request_id': request_id}
    assert wait['ends_at'] == state['room_access_requests'][request_id]['expires_at']
    visitor_packet = handlers['perceive'](state, visitor['id'])['room_access']['requests'][0]
    host_packet = handlers['perceive'](state, host['id'])['room_access']['requests'][0]
    assert visitor_packet['stated_reason'] == 'Spend time together'
    assert 'host_ids' not in visitor_packet
    assert host_packet['visitors'] == [{'person_id': visitor['id'], 'name': visitor['name']}]
    assert 'host_ids' not in host_packet
    host_options = handlers['available_actions'](state, host['id'])
    admit = next(option for option in host_options if option.get('request_id') == request_id
                 and option.get('response') == 'admit')
    state, admitted = handlers['evolve_moment'](state, [_decision(host['id'], admit['id'])])
    assert any(event['kind'] == 'travel_started' and visitor['id'] in event['actors']
               for event in admitted)
    arrival_at = state['people'][visitor['id']]['activity']['ends_at']
    state, entry_events = advance_v4(state, arrival_at, Random(40))

    assert any(event['kind'] == 'room_access_admitted' for event in admitted)
    assert any(event['kind'] == 'room_access_entered' for event in entry_events)
    assert state['people'][visitor['id']]['location'] == host['bedroom']
    request = state['room_access_requests'][request_id]
    assert request['visitor_ids'] == [visitor['id']]
    exit_corridor = next(edge['to'] for edge in state['connections']
                         if edge['from'] == host['bedroom']
                         and state['locations'][edge['to']]['kind'].startswith('corridor'))
    leaving, _ = start_leg(state, visitor['id'], exit_corridor, route=[exit_corridor])
    exit_at = leaving['people'][visitor['id']]['activity']['ends_at']
    outside, exit_events = advance_v4(leaving, exit_at, Random(41))
    assert outside['room_access_grants'][request['grant_id']]['status'] == 'expired'
    assert any(event['kind'] == 'room_access_exited' for event in exit_events)
    reentry, _ = start_leg(outside, visitor['id'], host['bedroom'], route=[host['bedroom']])
    reentry_at = reentry['people'][visitor['id']]['activity']['ends_at']
    remained_outside, blocked = advance_v4(reentry, reentry_at, Random(45))
    assert remained_outside['people'][visitor['id']]['location'] == exit_corridor
    assert any(event['kind'] == 'travel_interrupted'
               and event['data'].get('reason') == 'room_access_denied' for event in blocked)


def test_request_without_a_present_adult_expires_without_granting_entry():
    handlers = functions_for_version(12)
    state = scenario_for_version(12, 1715)
    guests = [person for person in state['people'].values()
              if person['role'] == 'guest' and person['age'] >= 18]
    visitor = guests[0]
    host = next(person for person in guests if person['bedroom'] != visitor['bedroom'])
    corridor = _teach_room_route(state, visitor, host['bedroom'])
    visitor['known_person_locations'][host['id']] = {
        'person_id': host['id'], 'location': host['bedroom'], 'observed_at': 0,
        'source_id': 'observed-arrival', 'source_kind': 'personal_observation',
    }
    visitor['relationships'].append({'person_id': host['id'], 'kind': 'companion', 'trust': 7})
    visitor['intention'] = {'id': 'visit-friend', 'kind': 'companionship', 'target': host['id'],
                            'status': 'active', 'started_at': 0, 'reason': 'Spend time together'}
    visitor['location'] = corridor
    host['location'] = 'reception'

    option = next(option for option in handlers['available_actions'](state, visitor['id'])
                  if option['kind'] == 'room_access_request')
    state, requested = handlers['evolve_moment'](state, [_decision(visitor['id'], option['id'])])
    request_id = next(event['data']['request_id'] for event in requested
                      if event['kind'] == 'room_access_requested')
    assert not state['room_access_requests'][request_id]['host_ids']
    state['time'] = state['room_access_requests'][request_id]['expires_at']
    from simulation.domain.v11.simulation import _expire_room_requests
    expired = _expire_room_requests(state)

    assert state['room_access_requests'][request_id]['status'] == 'expired'
    assert state['room_access_grants'] == {}
    assert expired[0]['kind'] == 'room_access_expired'
    assert not any(option.get('kind') == 'room_access_response'
                   for option in handlers['available_actions'](state, visitor['id']))


def test_host_refusal_records_outcome_and_leaves_visitor_outside_without_a_grant():
    handlers = functions_for_version(12)
    state = scenario_for_version(12, 1716)
    visitor = next(person for person in state['people'].values() if person['role'] == 'guest')
    host = next(person for person in state['people'].values()
                if person['role'] == 'guest' and person['bedroom'] != visitor['bedroom']
                and person['age'] >= 18)
    room = host['bedroom']
    corridor = _teach_room_route(state, visitor, room)
    visitor['location'] = corridor
    host['location'] = room
    request_id = 'room-access-refusal'
    state['room_access_requests'][request_id] = {
        'id': request_id, 'room_id': room, 'requester_id': visitor['id'],
        'visitor_ids': [visitor['id']], 'purpose': 'social_visit', 'requested_at': 0,
        'expires_at': 600, 'host_ids': [host['id']], 'responses': {}, 'status': 'pending',
    }
    host['pending_room_access_request_ids'].append(request_id)
    refuse = next(option for option in handlers['available_actions'](state, host['id'])
                  if option.get('request_id') == request_id and option.get('response') == 'refuse')

    state, events = handlers['evolve_moment'](state, [_decision(host['id'], refuse['id'])])

    assert state['room_access_requests'][request_id]['status'] == 'refused'
    assert state['room_access_grants'] == {}
    assert state['people'][visitor['id']]['location'] == corridor
    assert any(event['kind'] == 'room_access_refused' for event in events)


def test_request_option_routes_to_known_door_and_creates_request_only_on_arrival():
    handlers = functions_for_version(12)
    state = scenario_for_version(12, 1717)
    guests = [person for person in state['people'].values()
              if person['role'] == 'guest' and person['age'] >= 18]
    visitor = guests[0]
    host = next(person for person in guests if person['bedroom'] != visitor['bedroom'])
    corridor = _teach_room_route(state, visitor, host['bedroom'])
    visitor['known_person_locations'][host['id']] = {
        'person_id': host['id'], 'location': host['bedroom'], 'observed_at': 0,
        'source_id': 'observed-arrival', 'source_kind': 'personal_observation',
    }
    visitor['relationships'].append({'person_id': host['id'], 'kind': 'companion', 'trust': 7})
    visitor['intention'] = {'id': 'visit-friend', 'kind': 'companionship', 'target': host['id'],
                            'status': 'active', 'started_at': 0, 'reason': 'Spend time together'}
    visitor['location'] = 'lobby'

    option = next(option for option in handlers['available_actions'](state, visitor['id'])
                  if option['kind'] == 'room_access_request')
    state, started = handlers['evolve_moment'](state, [_decision(visitor['id'], option['id'])])
    assert not state['room_access_requests']
    assert any(event['kind'] == 'travel_started' for event in started)
    arrival_events = []
    for _ in range(10):
        activity = state['people'][visitor['id']].get('activity') or {}
        if activity.get('kind') != 'travel' or activity.get('status') != 'travelling':
            break
        state, events = advance_v4(state, activity['ends_at'], Random(42))
        from simulation.domain.v11.simulation import _complete_room_access_arrivals
        arrival_events.extend([*events, *_complete_room_access_arrivals(state, events)])

    assert state['people'][visitor['id']]['location'] == corridor
    assert len(state['room_access_requests']) == 1
    assert any(event['kind'] == 'room_access_requested' for event in arrival_events)


def test_guardian_travels_with_young_child_and_requests_access_for_both():
    handlers = functions_for_version(12)
    state = scenario_for_version(12, 1719)
    guardian = next(person for person in state['people'].values()
                    if person['role'] == 'guest' and person.get('dependents'))
    child_id = next(child_id for child_id in guardian['dependents']
                    if guardian['id'] in state['people'][child_id].get('guardians', []))
    child = state['people'][child_id]
    child['age'] = 6
    host = next(person for person in state['people'].values()
                if person['role'] == 'guest' and person['age'] >= 18
                and person['bedroom'] != guardian['bedroom'])
    room = host['bedroom']
    visitor_corridor = _teach_room_route(state, guardian, room)
    guardian['location'] = child['location'] = 'lobby'
    host['location'] = room
    guardian['known_person_locations'][host['id']] = {
        'person_id': host['id'], 'location': room, 'observed_at': 0,
        'source_id': 'observed-arrival', 'source_kind': 'personal_observation',
    }
    guardian['relationships'].append({'person_id': host['id'], 'kind': 'companion', 'trust': 7})
    guardian['intention'] = {'id': 'visit-friend', 'kind': 'companionship', 'target': host['id'],
                             'status': 'active', 'started_at': 0, 'reason': 'Visit our friend'}
    guardian['location'] = child['location'] = 'lobby'
    option = next(option for option in handlers['available_actions'](state, guardian['id'])
                  if option.get('kind') == 'family_travel_proposal'
                  and option.get('purpose') == 'room_access')

    state, started = handlers['evolve_moment'](state, [_decision(guardian['id'], option['id'])])
    assert any(event['kind'] == 'family_travel_started' for event in started)
    events = []
    for _ in range(12):
        activity = state['people'][guardian['id']].get('activity') or {}
        if activity.get('kind') != 'travel' or activity.get('status') != 'travelling':
            break
        state, travel_events = advance_v4(state, activity['ends_at'], Random(43))
        events.extend(travel_events)
        from simulation.domain.v11.simulation import _complete_room_access_arrivals
        events.extend(_complete_room_access_arrivals(state, travel_events))

    request = next(iter(state['room_access_requests'].values()))
    assert state['people'][guardian['id']]['location'] == visitor_corridor
    assert state['people'][child_id]['location'] == visitor_corridor
    assert request['visitor_ids'] == [guardian['id'], child_id]
    assert request['family_member_ids'] == [guardian['id'], child_id]
    assert state['people'][child_id]['activity']['condition']['kind'] == 'room_access_response'
    assert any(event['kind'] == 'room_access_requested' for event in events)
    host_options = handlers['available_actions'](state, host['id'])
    admit = next(option for option in host_options if option.get('request_id') == request['id']
                 and option.get('response') == 'admit')
    state, admitted = handlers['evolve_moment'](state, [_decision(host['id'], admit['id'])])
    request = state['room_access_requests'][request['id']]
    assert set(state['room_access_grants'][request['grant_id']]['visitor_ids']) == {
        guardian['id'], child_id,
    }
    assert all(state['people'][member_id]['activity']['kind'] == 'travel'
               for member_id in (guardian['id'], child_id))
    arrived_at = max(state['people'][member_id]['activity']['ends_at']
                     for member_id in (guardian['id'], child_id))
    state, entry_events = advance_v4(state, arrived_at, Random(44))
    assert all(state['people'][member_id]['location'] == room
               for member_id in (guardian['id'], child_id))
    assert {event['actors'][0] for event in entry_events
            if event['kind'] == 'room_access_entered'} == {guardian['id'], child_id}
    grant_id = request['grant_id']
    leaving, _ = start_leg(state, guardian['id'], visitor_corridor,
                           route=[visitor_corridor])
    left_room_at = leaving['people'][guardian['id']]['activity']['ends_at']
    state, _ = advance_v4(leaving, left_room_at, Random(46))
    assert state['room_access_grants'][grant_id]['status'] == 'active'
    leaving, _ = start_leg(state, child_id, visitor_corridor, route=[visitor_corridor])
    child_exit_at = leaving['people'][child_id]['activity']['ends_at']
    state, final_exit_events = advance_v4(leaving, child_exit_at, Random(47))
    assert state['room_access_grants'][grant_id]['status'] == 'expired'
    assert any(event.get('data', {}).get('visit_closed') is True for event in final_exit_events
               if event['kind'] == 'room_access_exited')


def test_teenager_makes_an_independent_choice_before_joining_guardians_visit():
    state = scenario_for_version(12, 1720)
    guests = [person for person in state['people'].values() if person['role'] == 'guest']
    teen = next(person for person in guests if 13 <= person['age'] < 18)
    guardian = next(person for person in guests if person['id'] in teen.get('guardians', []))
    room = next(person['bedroom'] for person in guests
                if person['bedroom'] != guardian['bedroom'])
    corridor = _teach_room_route(state, teen, room)
    teen['location'] = corridor
    guardian['location'] = corridor
    teen['known_room_locations'][room] = {
        'room_id': room, 'source_id': 'family-door-observation',
        'source_kind': 'observed_at_door', 'observed_at': 0,
    }
    request_id = 'guardian-room-request'
    state['room_access_requests'][request_id] = {
        'id': request_id, 'room_id': room, 'requester_id': guardian['id'],
        'visitor_ids': [guardian['id']], 'family_member_ids': [guardian['id'], teen['id']],
        'purpose': 'social_visit', 'requested_at': 0, 'expires_at': 600,
        'host_ids': [], 'responses': {}, 'status': 'pending',
    }

    options = functions_for_version(12)['available_actions'](state, teen['id'])

    join = next(option for option in options if option.get('kind') == 'room_access_request')
    assert join['visitor_ids'] == [teen['id']]
    assert join['room_id'] == room
    assert 'Decide' in join['label']


def test_housekeeping_on_duty_gets_work_access_choice_but_unrelated_staff_do_not():
    state = scenario_for_version(12, 1721)
    housekeeper = next(person for person in state['people'].values()
                       if person['role'] == 'housekeeping')
    room = next(room_id for room_id, location in state['locations'].items()
                if location['kind'] == 'bedroom')
    housekeeper['intention'] = {'id': 'clean-rooms', 'kind': 'duty', 'target': None,
                                'status': 'active', 'started_at': 0, 'reason': 'Clean guest rooms'}
    housekeeper['location'] = 'corridor_1'
    work_choices = functions_for_version(12)['available_actions'](state, housekeeper['id'])

    assert any(option.get('kind') == 'room_access_work' and option.get('room_id') == room
               for option in work_choices)
    work = next(option for option in work_choices if option.get('kind') == 'room_access_work')
    state, _ = functions_for_version(12)['evolve_moment'](
        state, [_decision(housekeeper['id'], work['id'])])
    arrival_at = state['people'][housekeeper['id']]['activity']['ends_at']
    state, events = advance_v4(state, arrival_at, Random(48))
    assert state['people'][housekeeper['id']]['location'] == room
    assert any(event['kind'] == 'staff_room_entered' for event in events)
    assert 'room_access_authority' not in state['people'][housekeeper['id']]
    kitchen = next(person for person in state['people'].values() if person['role'] == 'kitchen')
    kitchen['possessions'].append('master_key')
    corridor = _teach_room_route(state, kitchen, room)
    kitchen['location'] = corridor
    kitchen['intention'] = {'id': 'kitchen-duty', 'kind': 'duty', 'target': None,
                            'status': 'active', 'started_at': 0, 'reason': 'Prepare food'}
    assert not any(option.get('kind') == 'room_access_work'
                   for option in functions_for_version(12)['available_actions'](state, kitchen['id']))
    travelling, _ = start_leg(state, kitchen['id'], room, route=[room])
    arrival_at = travelling['people'][kitchen['id']]['activity']['ends_at']
    blocked, events = advance_v4(travelling, arrival_at, Random(49))
    assert blocked['people'][kitchen['id']]['location'] == corridor
    assert any(event['kind'] == 'travel_interrupted'
               and event['data'].get('reason') == 'room_access_denied' for event in events)


def test_security_needs_a_current_direct_observation_to_choose_emergency_entry():
    state = scenario_for_version(12, 1722)
    security = next(person for person in state['people'].values() if person['role'] == 'security')
    room = next(person['bedroom'] for person in state['people'].values()
                if person['role'] == 'guest' and person['bedroom'])
    corridor = _teach_room_route(state, security, room)
    security['location'] = corridor
    security['intention'] = {'id': 'protect-guests', 'kind': 'safety', 'target': None,
                             'status': 'active', 'started_at': 0, 'reason': 'Keep people safe'}

    no_evidence = functions_for_version(12)['available_actions'](state, security['id'])
    assert not any(option.get('kind') == 'security_room_entry' for option in no_evidence)
    source_id = 'observed-room-threat'
    security['pending_observations'].append({
        'event_id': source_id, 'kind': 'zombie_attack', 'time': state['time'],
        'location': room, 'actors': ['person_1'], 'description': 'A violent attack in the room',
    })
    options = functions_for_version(12)['available_actions'](state, security['id'])

    entry = next(option for option in options if option.get('kind') == 'security_room_entry')
    assert entry['room_id'] == room
    assert entry['source_event_id'] == source_id
    state, _ = functions_for_version(12)['evolve_moment'](
        state, [_decision(security['id'], entry['id'])])
    arrival_at = state['people'][security['id']]['activity']['ends_at']
    state, events = advance_v4(state, arrival_at, Random(50))
    assert state['people'][security['id']]['location'] == room
    assert any(event['kind'] == 'security_room_entered' for event in events)
    assert 'room_access_authority' not in state['people'][security['id']]


def test_manager_receives_room_work_choice_only_during_a_duty_intention():
    state = scenario_for_version(12, 1724)
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    manager['location'] = 'reception'
    choices = functions_for_version(12)['available_actions'](state, manager['id'])
    assert not any(option.get('kind') == 'room_access_work' for option in choices)

    manager['intention'] = {'id': 'inspect-rooms', 'kind': 'duty', 'target': None,
                            'status': 'active', 'started_at': 0, 'reason': 'Inspect guest rooms'}
    choices = functions_for_version(12)['available_actions'](state, manager['id'])

    assert any(option.get('kind') == 'room_access_work' for option in choices)


@pytest.mark.parametrize('role', ['kitchen', 'restaurant', 'maintenance', 'first_aid'])
def test_roles_without_routine_room_access_cannot_use_a_legacy_key(role):
    state = scenario_for_version(12, 1725)
    worker = next(person for person in state['people'].values() if person['role'] == role)
    room = next(person['bedroom'] for person in state['people'].values()
                if person['role'] == 'guest' and person['bedroom'] != worker.get('bedroom'))
    corridor = _teach_room_route(state, worker, room)
    worker['location'] = corridor
    worker['possessions'].append('master_key')
    worker['intention'] = {'id': 'staff-duty', 'kind': 'duty', 'target': None,
                           'status': 'active', 'started_at': 0, 'reason': 'Perform assigned work'}

    travelling, _ = start_leg(state, worker['id'], room, route=[room])
    arrival_at = travelling['people'][worker['id']]['activity']['ends_at']
    remained_outside, events = advance_v4(travelling, arrival_at, Random(51))

    assert remained_outside['people'][worker['id']]['location'] == corridor
    assert any(event['kind'] == 'travel_interrupted'
               and event['data'].get('reason') == 'room_access_denied' for event in events)


def test_emergency_shelter_request_requires_observed_threat_and_reports_only_what_visitor_saw():
    handlers = functions_for_version(12)
    state = scenario_for_version(12, 1723)
    guests = [person for person in state['people'].values()
              if person['role'] == 'guest' and person['age'] >= 18]
    visitor = guests[0]
    host = next(person for person in guests if person['bedroom'] != visitor['bedroom'])
    room = host['bedroom']
    corridor = _teach_room_route(state, visitor, room)
    visitor['location'] = corridor
    host['location'] = room
    no_evidence = handlers['available_actions'](state, visitor['id'])
    assert not any(option.get('purpose') == 'emergency_shelter' for option in no_evidence)
    observation = {'event_id': 'visible-threat-1', 'kind': 'zombie_attack', 'time': state['time'],
                   'location': corridor, 'actors': ['person_2'],
                   'description': 'A violent attack in the corridor'}
    visitor['pending_observations'].append(observation)

    options = handlers['available_actions'](state, visitor['id'])

    request_option = next(option for option in options
                          if option.get('kind') == 'room_access_request'
                          and option.get('purpose') == 'emergency_shelter'
                          and option.get('room_id') == room)
    state, events = handlers['evolve_moment'](
        state, [_decision(visitor['id'], request_option['id'])])
    request = next(iter(state['room_access_requests'].values()))
    host_context = handlers['perceive'](state, host['id'])['room_access']['requests'][0]

    assert request['source_id'] == observation['event_id']
    assert 'violent attack in the corridor' in host_context['stated_reason']
    assert 'host_ids' not in handlers['perceive'](state, visitor['id'])['room_access']['requests'][0]
    assert any(event['kind'] == 'room_access_requested' for event in events)


def test_active_visit_grant_allows_only_named_guest_and_resecures_the_door():
    state = scenario_for_version(12, 1706)
    visitors = [person for person in state['people'].values() if person['role'] == 'guest']
    visitor, outsider = visitors[0], visitors[-1]
    room = next(person['bedroom'] for person in visitors if person['bedroom'] != visitor['bedroom'])
    corridor = _teach_room_route(state, visitor, room)
    _teach_room_route(state, outsider, room)
    visitor['location'] = outsider['location'] = corridor
    door_id = next(edge['door'] for edge in state['connections']
                   if edge['from'] == corridor and edge['to'] == room)
    state['room_access_grants']['grant-1'] = {
        'id': 'grant-1', 'room_id': room, 'visitor_ids': [visitor['id']],
        'purpose': 'social_visit', 'started_at': 0, 'status': 'active',
    }

    traveling, _ = start_leg(state, visitor['id'], room, route=[room])
    arrival_at = traveling['people'][visitor['id']]['activity']['ends_at']
    entered, _ = advance_v4(traveling, arrival_at, Random(34))
    outsider_travel, _ = start_leg(entered, outsider['id'], room, route=[room])
    outsider_arrival = outsider_travel['people'][outsider['id']]['activity']['ends_at']
    remained_outside, events = advance_v4(outsider_travel, outsider_arrival, Random(35))

    assert entered['people'][visitor['id']]['location'] == room
    assert entered['doors'][door_id]['locked'] is True
    assert entered['doors'][door_id].get('open', False) is False
    assert remained_outside['people'][outsider['id']]['location'] == corridor
    assert any(event['kind'] == 'travel_interrupted'
               and event['data'].get('reason') == 'room_access_denied' for event in events)
