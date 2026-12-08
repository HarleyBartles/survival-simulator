"""Version-eleven scenario with grounded communication and room knowledge."""

from copy import deepcopy

from ..v9.scenario import generate_scenario_v9
from .person_state import CONTEXT_SEMANTICS_VERSION


def generate_scenario_v11(seed):
    state = generate_scenario_v9(seed)
    state['version'] = 11
    state['configuration']['context_semantics_version'] = CONTEXT_SEMANTICS_VERSION
    state['room_access_requests'] = {}
    state['room_access_grants'] = {}
    state['room_access_sequence'] = 0
    bedrooms = sorted(room_id for room_id, location in state['locations'].items()
                      if location.get('kind') == 'bedroom')
    for person in state['people'].values():
        intention = person.get('intention') or {}
        # During the opening shelter period nobody has an individual reason to
        # investigate leaving. Keep the storm's closed-road fact local to staff
        # who answer questions at reception rather than giving every guest a
        # road-information goal.
        if intention.get('kind') == 'road_information':
            if person.get('role') in ('manager', 'receptionist'):
                intention.update({'kind': 'duty', 'target': None,
                                  'reason': 'Attend to the hotel during the storm'})
            else:
                intention.update({'kind': 'rest', 'target': None,
                                  'reason': 'Rest while the hotel shelters from the storm'})
        if person.get('role') in ('manager', 'receptionist'):
            person.setdefault('knowledge', []).append({
                'kind': 'reported', 'topic': 'road',
                'claim': 'The road is closed because of the storm.',
                'source': 'storm_closure_briefing', 'time': 0,
                'visibility': 'shareable',
            })
        if person.get('role') == 'manager':
            person['known_locations'] = sorted(set(person.get('known_locations', [])) | set(bedrooms))
            known = set(person['known_locations'])
            person['known_connections'] = [
                {'from': edge['from'], 'to': edge['to']}
                for edge in state['connections']
                if edge['from'] in known and edge['to'] in known
            ]
        person['known_room_locations'] = {}
        for room in person.get('known_locations', []):
            if state['locations'].get(room, {}).get('kind') != 'bedroom':
                continue
            person['known_room_locations'][room] = {
                'room_id': room,
                'source_id': 'initial-role-or-party-knowledge',
                'source_kind': 'assigned_room' if room == person.get('bedroom') else 'role_knowledge',
                'observed_at': 0,
            }
        person['known_room_locations'].update({
            room: {'room_id': room, 'source_id': 'initial-party-placement',
                   'source_kind': 'assigned_room', 'observed_at': 0}
            for room in [person.get('bedroom')] if room
        })
        person.setdefault('pending_room_access_request_ids', [])
        person.setdefault('communication_requests', [])
        person.setdefault('sent_messages', [])
        person['possessions'] = [item for item in person.get('possessions', [])
                                 if item != 'master_key']
    return deepcopy(state)
