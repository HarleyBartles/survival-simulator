"""Version-7 person context with bounded, deterministic history compaction."""

from copy import deepcopy
import hashlib
import json

from ..v4.perception import perceive_v4
from .person_state import normalize_person_context

RECENT_HISTORY_LIMIT = 30


def _history_signature(item):
    return json.dumps({key: value for key, value in item.items()
                       if key not in {'id', 'event_id', 'time', 'timestamp'}},
                      ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _compact_history(history):
    if len(history) <= RECENT_HISTORY_LIMIT:
        return deepcopy(history)
    older, recent = history[:-RECENT_HISTORY_LIMIT], history[-RECENT_HISTORY_LIMIT:]
    groups = {}
    order = []
    for item in older:
        signature = _history_signature(item)
        if signature not in groups:
            groups[signature] = []
            order.append(signature)
        groups[signature].append(item)
    compacted = []
    for signature in order:
        records = groups[signature]
        if len(records) == 1:
            compacted.append(deepcopy(records[0]))
            continue
        times = [item.get('time') for item in records
                 if isinstance(item.get('time'), (int, float)) and not isinstance(item.get('time'), bool)]
        identity = '|'.join(str(item.get('event_id') or item.get('id') or '') for item in records)
        summary = {key: deepcopy(value) for key, value in records[0].items()
                   if key not in {'id', 'event_id', 'time', 'timestamp'}}
        summary['summary_kind'] = summary.get('kind', 'recorded activity')
        summary.update({'id': 'history-summary-' + hashlib.sha256(identity.encode('utf-8')).hexdigest()[:16],
                        'kind': 'history_summary', 'record_count': len(records),
                        'first_time': min(times) if times else None,
                        'last_time': max(times) if times else None,
                        'source_event_ids': [item['event_id'] for item in records if item.get('event_id')]})
        compacted.append(summary)
    return compacted + deepcopy(recent)


def _family_travel_context(state, person_id):
    request = next((item for item in state.get('family_travel_requests', {}).values()
                    if item.get('status') in ('awaiting_child_responses', 'awaiting_guardian_review')
                    and (item.get('guardian_id') == person_id
                         or person_id in item.get('participant_ids', []))), None)
    if request is None:
        return None
    guardian = state['people'].get(request['guardian_id'])
    if person_id == request['guardian_id']:
        children = []
        for child_id in request.get('participant_ids', []):
            if child_id == person_id:
                continue
            child = state['people'].get(child_id)
            if not child or child.get('location') != request.get('origin'):
                continue
            response = request.get('responses', {}).get(child_id)
            children.append({'id': child_id, 'name': child['name'], 'age': child.get('age'),
                             'health': child.get('health'),
                             'response': deepcopy(response) if response else None})
        return {'request_id': request['id'], 'destination': request['destination'],
                'children': sorted(children, key=lambda item: item['id'])}
    if guardian is None:
        return None
    response = request.get('responses', {}).get(person_id)
    return {'request_id': request['id'], 'guardian': {'id': guardian['id'], 'name': guardian['name']},
            'destination': request['destination'],
            'alternate_destinations': deepcopy(request.get('alternate_destinations', [])),
            'response': deepcopy(response) if response else None}


def perceive_v8(state, person_id):
    context = perceive_v4(state, person_id)
    person = state['people'][person_id]
    context['person'].update({
        'given_name': person.get('given_name'),
        'surname': person.get('surname'),
        'family_role': person.get('family_role'),
        'guardians': deepcopy(person.get('guardians', [])),
        'dependents': deepcopy(person.get('dependents', [])),
    })
    context['history'] = _compact_history(context.get('history', []))
    family_context = _family_travel_context(state, person_id)
    if family_context is not None:
        context['family_travel'] = family_context
    return normalize_person_context(context, state)
