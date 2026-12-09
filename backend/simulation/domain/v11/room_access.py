"""Engine-owned room entry authorization for simulation version 11."""


def _active_visit_grant(state, person_id, room_id):
    return next((grant for grant in state.get('room_access_grants', {}).values()
                 if grant.get('status') == 'active'
                 and grant.get('room_id') == room_id
                 and person_id in grant.get('visitor_ids', [])
                 and person_id not in grant.get('exited_visitor_ids', [])), None)


def _has_observed_security_authority(state, person, room_id):
    authority = person.get('room_access_authority') or {}
    if (person.get('role') != 'security' or authority.get('room_id') != room_id
            or authority.get('kind') != 'observed_immediate_threat'):
        return False
    source_id = authority.get('source_event_id')
    observation = next((item for item in person.get('pending_observations', [])
                        if item.get('event_id') == source_id), None)
    observed_at = (observation or {}).get('time', state['time'])
    return bool(source_id and observation
                and 0 <= state['time'] - observed_at <= 300)


def _has_capable_resident_refused(state, room_id):
    for request in state.get('room_access_requests', {}).values():
        if request.get('room_id') != room_id or request.get('status') != 'refused':
            continue
        responses = request.get('responses') or {}
        for resident_id in request.get('host_ids', []):
            resident = state.get('people', {}).get(resident_id)
            if (resident and resident.get('bedroom') == room_id and resident.get('age', 18) >= 13
                    and responses.get(resident_id) == 'refuse'):
                return True
    return False


def can_enter_room(state, person_id, room_id):
    person = state['people'][person_id]
    if person.get('bedroom') == room_id:
        return True
    if _active_visit_grant(state, person_id, room_id):
        return True
    if _has_capable_resident_refused(state, room_id):
        return False
    authority = person.get('room_access_authority') or {}
    if (authority.get('kind') == 'work_access' and authority.get('room_id') == room_id
            and person.get('role') in ('housekeeping', 'manager')
            and (person.get('intention') or {}).get('kind') == 'duty'):
        return True
    approach = person.get('approach') or {}
    intention = person.get('intention') or {}
    if (person.get('role') in ('housekeeping', 'manager')
            and approach.get('purpose') == 'work_access'
            and intention.get('kind') == 'duty'):
        return True
    if _has_observed_security_authority(state, person, room_id):
        return True
    return False


def room_entry_denied(state, person_id, origin, destination):
    if (state.get('version') not in (11, 12, 13, 14)
            or state['locations'].get(destination, {}).get('kind') != 'bedroom'
            or state['locations'].get(origin, {}).get('kind') == 'bedroom'):
        return None
    return None if can_enter_room(state, person_id, destination) else 'room_access_denied'
