"""Build a person's view without exposing global state or private timers."""

from copy import deepcopy


def perceive(state, person_id):
    person = state['people'][person_id]
    location = person['location']
    visible = []
    for other in state['people'].values():
        if other['location'] != location or other.get('escaped') or (other.get('hidden') and other['id'] != person_id):
            continue
        behaviour = 'violent and unresponsive' if other['infection']['status'] == 'turned' else 'no unusual behaviour observed'
        visible.append({'id': other['id'], 'name': other['name'], 'role': other['role'],
                        'health': other['health'], 'behaviour': behaviour})
    profile = {key: deepcopy(person[key]) for key in (
            'id', 'name', 'age', 'role', 'traits', 'skills', 'priorities', 'needs',
            'health', 'relationships', 'possessions', 'activity')}
    # Full history stays in the world; the provider receives a bounded recent view.
    for key in ('knowledge', 'history'):
        profile[key] = deepcopy(person[key][-30:])
    profile['omitted_context'] = {key: max(0, len(person[key]) - 30) for key in ('knowledge', 'history')}
    local_conditions = deepcopy(state['locations'][location])
    if not state['resources']['power']:
        local_conditions['light'] = 0
    return {
        'person': profile,
        'location': local_conditions,
        'people_here': visible,
        'exits': [{'to': edge['to'], 'door': edge['door']} for edge in state['connections']
                  if edge['from'] == location],
    }
