import json
from random import Random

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
    return corridor


def test_v10_snapshots_store_access_state_without_global_master_keys():
    state = scenario_for_version(10, 1701)

    assert state['version'] == 10
    assert state['configuration']['context_semantics_version'] == 'hotel-person-state-v8'
    assert state['room_access_requests'] == {}
    assert state['room_access_grants'] == {}
    assert all('master_key' not in person['possessions'] for person in state['people'].values())
    json.dumps(state)


def test_v9_snapshots_are_rejected_after_the_v10_cutover():
    with pytest.raises(ValueError, match='Unsupported snapshot version: 9'):
        functions_for_version(9)


def test_v10_jev_packet_explains_room_access_is_engine_enforced():
    handlers = functions_for_version(10)
    state = scenario_for_version(10, 1702)

    request = handlers['prepare_decisions'](state)[0]
    contract = request['context']['decision_contract']

    assert contract['id'] == 'hotel-person-state-v8'
    assert 'room_access' in contract['fields']
    assert 'engine' in contract['fields']['room_access']['effect']
    assert 'Jev' in contract['fields']['room_access']['effect']


def test_security_cannot_enter_a_guest_room_with_legacy_master_key_alone():
    state = scenario_for_version(10, 1703)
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
    state = scenario_for_version(10, 1704)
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
    state = scenario_for_version(10, 1705)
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
    state = scenario_for_version(10, 1709)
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
    state = scenario_for_version(10, 1710)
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
    state = scenario_for_version(10, 1711)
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


def test_active_visit_grant_allows_only_named_guest_and_resecures_the_door():
    state = scenario_for_version(10, 1706)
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
