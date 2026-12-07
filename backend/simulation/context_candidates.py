"""Generic projection of person-visible decision context into rankable records."""

from copy import deepcopy
import hashlib
import json


MANDATORY_PERSON_FIELDS = ('id', 'name', 'role', 'age', 'gender')
MANDATORY_CONTEXT_FIELDS = {'person', 'location', 'clock', 'decision_reasons', 'concerns', 'decision_contract'}


def _record(value):
    return isinstance(value, dict) and bool(
        {'id', 'event_id'}.intersection(value)
        or {'person_id', 'kind', 'trust'}.issubset(value))


def _candidate_id(path, value):
    stable = None
    if isinstance(value, dict):
        stable = value.get('id') or value.get('event_id')
    if stable is None:
        return f'context:{path}:value'
    section = path.split('.', 1)[0].split('[', 1)[0]
    return f'context:{section}:{stable}:{path}'


def _record_time(value, inherited):
    if isinstance(value, dict):
        for key in ('time', 'observed_at', 'started_at', 'created_at'):
            if isinstance(value.get(key), (int, float)):
                return value[key]
    return inherited


def build_rankable_context(context, options):
    """Return a fixed decision envelope and every other visible context item.

    The traversal follows the data shape rather than a semantic relevance list:
    records in collections remain addressable as records, maps are traversed,
    and scalar values become candidates. Relevance ordering is left to Jev.
    """
    person = context.get('person') or {}
    envelope = {
        'person': {key: deepcopy(person[key]) for key in MANDATORY_PERSON_FIELDS if key in person},
        'location': deepcopy(context.get('location')),
        'clock': deepcopy(context.get('clock')),
        'decision_reasons': deepcopy(context.get('decision_reasons', [])),
        'concerns': deepcopy(context.get('concerns', [])),
        'options': deepcopy(options),
    }
    if 'decision_contract' in context:
        envelope['decision_contract'] = deepcopy(context['decision_contract'])
    candidates = []

    def add(path, value, inherited_time=None):
        observed_time = _record_time(value, inherited_time)
        if isinstance(value, dict):
            if _record(value):
                section = path.split('.', 1)[0].split('[', 1)[0]
                kind = value.get('kind') or section.rstrip('s') or 'context'
                candidates.append({'id': _candidate_id(path, value), 'path': path, 'kind': kind,
                                   'source': value.get('source', value.get('provenance', section)),
                                   'source_kind': ('recorded' if value.get('source') or value.get('provenance')
                                                   or value.get('event_id') else 'section'),
                                   'time': observed_time, 'value': deepcopy(value)})
                return
            for key in sorted(value):
                add(f'{path}.{key}' if path else str(key), value[key], observed_time)
            return
        if isinstance(value, (list, tuple)):
            for index, item in enumerate(value):
                item_path = f'{path}[{index}]'
                if isinstance(item, dict):
                    if _record(item):
                        add(item_path, item, observed_time)
                    else:
                        section = path.split('.', 1)[0].split('[', 1)[0]
                        candidates.append({'id': _candidate_id(item_path, item),
                                           'path': item_path,
                                           'kind': item.get('kind') or section.rstrip('s') or 'record',
                                           'source': item.get('source', item.get('provenance', section)),
                                           'source_kind': ('recorded' if item.get('source')
                                                           or item.get('provenance') else 'section'),
                                           'time': _record_time(item, observed_time),
                                           'value': deepcopy(item)})
                else:
                    add(item_path, item, observed_time)
            return
        candidates.append({'id': _candidate_id(path, value), 'path': path,
                           'kind': path.split('.')[-1].split('[')[0] or 'context',
                           'source': path.split('.', 1)[0], 'time': observed_time,
                           'value': deepcopy(value)})

    for key in sorted(context):
        if key in MANDATORY_CONTEXT_FIELDS:
            if key == 'person':
                for field in sorted(set(person).difference(MANDATORY_PERSON_FIELDS)):
                    add(f'person.{field}', person[field])
            continue
        add(key, context[key])
    return envelope, candidates


def build_lossless_compact_context(context, options):
    """Remove repeated candidate scaffolding while preserving every source fact."""
    envelope, candidates = build_rankable_context(context, options)
    compact = []
    for candidate in candidates:
        value = deepcopy(candidate['value'])
        if isinstance(value, dict):
            for key in ('kind', 'source', 'provenance', 'time'):
                if key in value and value[key] == candidate.get(key):
                    value.pop(key)
        compact.append({key: deepcopy(item) for key, item in candidate.items()
                        if key != 'path'} | {'value': value})
    return envelope, compact


def build_compact_rankable_context(context, options, recent_history=5):
    """Compact candidates and summarize exact repeated older history per person."""
    if not isinstance(recent_history, int) or isinstance(recent_history, bool) or recent_history < 0:
        raise ValueError('recent_history must be a nonnegative integer')
    envelope, compact = build_lossless_compact_context(context, options)
    history = [item for item in compact
               if isinstance(item.get('id'), str) and item['id'].startswith('context:history:')]
    older_ids = {item['id'] for item in history[:max(0, len(history) - recent_history)]}
    grouped = {}
    for item in history:
        if item['id'] not in older_ids:
            continue
        value = item['value'] if isinstance(item.get('value'), dict) else {'value': item.get('value')}
        details = {key: value[key] for key in sorted(value)
                   if key not in {'id', 'event_id', 'time', 'kind', 'source'}
                   and not (key == 'provenance' and value[key] == item.get('source'))}
        signature = json.dumps({'kind': item.get('kind'), 'source': item.get('source'),
                                'source_kind': item.get('source_kind'), 'details': details},
                               sort_keys=True, ensure_ascii=False, separators=(',', ':'))
        grouped.setdefault(signature, []).append((item, details))

    replacements = {}
    skipped = set()
    for rows in grouped.values():
        if len(rows) < 2:
            continue
        source_records, times = [], []
        for item, _details in rows:
            value = item.get('value') or {}
            source_record = {key: value[key] for key in ('id', 'event_id') if value.get(key) is not None}
            source_records.append(source_record)
            if isinstance(item.get('time'), (int, float)) and not isinstance(item.get('time'), bool):
                times.append(item['time'])
        details = rows[0][1]
        identity = json.dumps([item['id'] for item, _details in rows],
                              ensure_ascii=False, separators=(',', ':'))
        summary_id = 'context:history-summary:' + hashlib.sha256(identity.encode('utf-8')).hexdigest()[:16]
        summary = {'id': summary_id, 'kind': 'history_summary', 'source': rows[0][0]['source'],
                   'source_kind': 'summary', 'time': max(times) if times else None,
                   'value': {'activity_kind': rows[0][0]['kind'], 'record_count': len(rows),
                       'record_source_kind': rows[0][0]['source_kind'],
                       'first_time': min(times) if times else None,
                       'last_time': max(times) if times else None,
                       'details': deepcopy(details), 'source_records': source_records}}
        replacements[rows[0][0]['id']] = summary
        skipped.update(item['id'] for item, _details in rows[1:])

    result = []
    for item in compact:
        if item['id'] in replacements:
            result.append(replacements[item['id']])
        elif item['id'] not in skipped:
            result.append(item)
    return envelope, result
