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


def perceive_v7(state, person_id):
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
    return normalize_person_context(context, state)
