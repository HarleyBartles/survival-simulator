"""Create stable, run-local event identifiers from checkpointed state."""


def make_event(state, kind, actors, location, data):
    sequence = state.get('event_sequence', 0) + 1
    state['event_sequence'] = sequence
    event = {'id': f'event-{sequence}', 'moment': state['time'], 'kind': kind,
             'actors': actors, 'location': location, 'data': data}
    descriptions = {'turned': 'A person suddenly became violent and unresponsive',
                    'bitten': 'A person was bitten', 'died': 'A person died',
                    'zombie_moved': 'A violent person moved into the area',
                    'power_lost': 'The power went out',
                    'room_access_requested': 'Asked to enter a guest room',
                    'room_access_admitted': 'A resident admitted a visitor to a guest room',
                    'room_access_refused': 'A resident refused entry to a guest room',
                    'room_access_expired': 'A guest room request expired without entry',
                    'room_access_entered': 'Entered a guest room for an agreed visit',
                    'room_access_exited': 'Left a guest room and ended or continued the visit',
                    'staff_room_entered': 'Entered a guest room for assigned work',
                    'security_room_entered': 'Entered a guest room after observing an immediate threat'}
    for person in state['people'].values():
        if person.get('escaped') or person['health'] == 'dead':
            continue
        involved = person['id'] in actors or person['id'] == data.get('recipient')
        if (kind in ('travel_started', 'travel_arrived') and person['id'] not in actors
                and (person.get('activity') or {}).get('status') == 'travelling'):
            continue
        if kind in ('belief_formed', 'observed', 'message_not_delivered', 'help_contacted'):
            observed = person['id'] in actors
        elif kind == 'message_shared':
            observed = involved
        elif state.get('version', 0) >= 14 and kind.startswith('guest_service_request_'):
            observed = involved
        elif state.get('version', 0) >= 13 and kind in (
                'travel_started', 'travel_arrived', 'room_access_entered', 'room_access_exited',
                'staff_room_entered', 'security_room_entered', 'family_member_separated'):
            # Version 13 resolves these observers explicitly after attention and
            # same-boundary movement state are known.
            observed = involved
        elif kind == 'power_lost':
            observed = involved or (state['locations'][person['location']]['kind'] not in
                                     ('car_park', 'road', 'boundary'))
        else:
            observed = involved or person['location'] == location
        if observed:
            person['history'].append({'event_id': event['id'], 'time': state['time'],
                                      'description': descriptions.get(kind, kind.replace('_', ' ')),
                                      'actors': list(actors)})
    return event
