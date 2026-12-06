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
    return {
        'person': {key: deepcopy(person[key]) for key in (
            'id', 'name', 'age', 'role', 'traits', 'skills', 'priorities', 'needs',
            'health', 'relationships', 'knowledge', 'history', 'possessions', 'activity')},
        'location': deepcopy(state['locations'][location]),
        'people_here': visible,
        'exits': [{'to': edge['to'], 'door': edge['door']} for edge in state['connections']
                  if edge['from'] == location],
    }
