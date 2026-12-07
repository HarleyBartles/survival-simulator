"""Generic projection of person-visible decision context into rankable records."""

from copy import deepcopy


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
