"""Deterministic, size-bounded Jev packet construction for offline trials."""

import json
import hashlib

from simulation.context_candidates import build_rankable_context


SCORE_LEVELS = [
    'This fact does not help this person choose among the available actions now.',
    'This fact provides background, but is unlikely to change the person\'s current choice.',
    'This fact materially affects the person\'s current options, concerns, needs or relationships.',
    'This fact is essential to the immediate decision or directly changes its likely outcome.',
]


class PacketTooLarge(ValueError):
    pass


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _wire_size(body):
    """Use the same outer JSON serialization as JevClient's HTTP transport."""
    return len(json.dumps(body, ensure_ascii=False).encode('utf-8'))


def _candidate_values(context):
    if 'context_candidates' in context:
        return context['context_candidates']
    if 'selected_context' in context:
        return context['selected_context']
    return context.get('observations', [])


def _shareable(item):
    if not isinstance(item, dict) or not isinstance(item.get('time'), (int, float)):
        return False
    source = item.get('source') or (f"event:{item['event_id']}" if item.get('event_id') else None)
    value = item.get('value')
    explicit = (item.get('source_kind') == 'recorded'
                or bool(item.get('event_id'))
                or isinstance(value, dict) and bool(value.get('event_id') or value.get('source')
                                                     or value.get('provenance')))
    return bool(source and explicit)


def _fact_key(item):
    if isinstance(item, dict) and 'value' in item:
        return _json({'kind': item.get('kind'), 'source': item.get('source'),
                      'time': item.get('time'), 'value': item['value']})
    return _json(item)


def _shared_value(item):
    if 'value' not in item:
        return item
    key = _fact_key(item)
    return {'id': f"shared:{hashlib.sha256(key.encode('utf-8')).hexdigest()[:16]}",
            'kind': item.get('kind'), 'source': item.get('source'),
            'time': item.get('time'), 'value': item['value']}


def _shared_candidates(requests):
    lists = [_candidate_values(item.get('ranked_request', item['request'])['context']) for item in requests]
    if not lists:
        return [], {}
    shared = {}
    for item in lists[0]:
        if _shareable(item):
            key = _fact_key(item)
            shared[key] = item
    for values in lists[1:]:
        present = {_fact_key(item) for item in values if _shareable(item)}
        shared = {key: item for key, item in shared.items() if key in present}
    common = [_shared_value(shared[key]) for key in sorted(shared)]
    by_request = {}
    common_keys = set(shared)
    for row in requests:
        context = row.get('ranked_request', row['request'])['context']
        values = _candidate_values(context)
        private = [item for item in values if not _shareable(item) or _fact_key(item) not in common_keys]
        if 'selected_context' in context:
            projected = {**context, 'selected_context': private}
        elif 'context_candidates' in context:
            projected = {**context, 'context_candidates': private}
        else:
            projected = {**context, 'observations': private}
        by_request[row['request_id']] = projected
    return common, by_request


def _choice_packet(requests, mode, shared, byte_limit, model='typesafe/jev-1.13'):
    if mode == 'individual':
        state = requests[0]['request']['context']
    else:
        common, private = _shared_candidates(requests) if mode == 'grouped_shared' else ([], {})
        state = {'event_id': shared.get('event_id'), 'shared_candidates': common,
                 'people': {row['person_id']: {'context': private.get(
                     row['request_id'], row['request']['context'])} for row in requests}}
    questions, mapping, original = {}, {}, {}
    for index, row in enumerate(requests):
        request = row['request']
        request_id = row['request_id']
        question_id = f'question_{index}'
        options = request.get('options') or []
        criteria = {option['id']: option['label'] for option in options}
        if not criteria or len(criteria) != len(options):
            raise ValueError(f'Decision {request_id} has empty or duplicate options')
        if mode != 'individual' and len(criteria) > 255:
            raise PacketTooLarge(f'Grouped choice for {request_id} exceeds the 255-option provider limit')
        if mode == 'individual':
            instructions = 'Given this person, their knowledge and circumstances, which action do they choose now?'
        else:
            instructions = (f"Choose for person {row['person_id']} only. Use the shared facts and that person's "
                            'labelled private context; choose only among this question\'s offered actions.')
        questions[question_id] = {'type': 'choice', 'instructions': instructions, 'criteria': criteria}
        mapping[question_id] = request_id
        original[request_id] = request['context']
    body = {'model': model, 'state': _json(state), 'questions': questions}
    size = _wire_size(body)
    if size > byte_limit:
        offender = requests[0]['request_id'] if len(requests) == 1 else 'group'
        raise PacketTooLarge(f'Packet for {offender} is {size} bytes, above {byte_limit}')
    return {'mode': mode, 'state': state, 'questions': questions,
            'question_to_request': mapping, 'individual_contexts': original,
            'body': body, 'serialized_bytes': size}


def build_packets(group, mode, byte_limit=76_800, model='typesafe/jev-1.13'):
    """Build deterministic individual or grouped Choice bodies within a byte budget."""
    if mode not in {'individual', 'grouped_control', 'grouped_shared'}:
        raise ValueError('Unsupported packet mode')
    if byte_limit <= 0:
        raise ValueError('Packet byte limit must be positive')
    requests = sorted(group['requests'], key=lambda row: row['request_id'])
    if mode == 'individual':
        packets = []
        for row in requests:
            packets.append(_choice_packet([row], mode, group, byte_limit, model))
        return packets
    packets, chunk = [], []
    for row in requests:
        candidate = [*chunk, row]
        try:
            _choice_packet(candidate, mode, group, byte_limit, model)
        except PacketTooLarge:
            if not chunk:
                _choice_packet([row], mode, group, byte_limit, model)
            packets.append(_choice_packet(chunk, mode, group, byte_limit, model))
            chunk = [row]
            _choice_packet(chunk, mode, group, byte_limit, model)
        else:
            chunk = candidate
    if chunk:
        packets.append(_choice_packet(chunk, mode, group, byte_limit, model))
    return packets


def build_group_score_packets(group, mode='grouped_control', byte_limit=76_800,
                              model='typesafe/jev-1.13'):
    """Build grouped Score chunks while mapping every rating to one person and candidate."""
    if mode not in {'grouped_control', 'grouped_shared'}:
        raise ValueError('Unsupported grouped rating mode')
    if byte_limit <= 0:
        raise ValueError('Packet byte limit must be positive')
    requests = sorted(group['requests'], key=lambda row: row['request_id'])
    try:
        return _build_group_score_packets(group, requests, mode, byte_limit, model)
    except PacketTooLarge:
        if len(requests) <= 1:
            raise
        midpoint = len(requests) // 2
        left = {**group, 'requests': requests[:midpoint]}
        right = {**group, 'requests': requests[midpoint:]}
        return (build_group_score_packets(left, mode, byte_limit, model)
                + build_group_score_packets(right, mode, byte_limit, model))


def _build_group_score_packets(group, requests, mode, byte_limit, model):
    """Try a group at its current size; the public wrapper splits on mandatory overflow."""
    if len({row['person_id'] for row in requests}) != len(requests):
        raise ValueError('A grouped boundary can contain only one request per person')
    projected = {}
    for row in requests:
        source_request = row.get('ranked_request', row['request'])
        envelope, candidates = build_rankable_context(source_request['context'], source_request['options'])
        projected[row['request_id']] = {'row': row, 'envelope': envelope, 'candidates': candidates}
    packets, chunk = [], []

    def make(entries):
        start = sum(len(item['candidate_to_question']) for item in packets)
        people = {item['person_id']: {'decision_envelope': projected[item['request_id']]['envelope'],
                                      'candidates': []} for item in requests}
        questions, mapping = {}, {}
        for offset, entry in enumerate(entries):
            question_id = f'score_{start + offset}'
            person_id, request_id, candidate = entry['person_id'], entry['request_id'], entry['candidate']
            people[person_id]['candidates'].append(candidate)
            questions[question_id] = {'type': 'score',
                'instructions': (f"Rate candidate {candidate['id']} for person {person_id} only, "
                                 'using that person\'s decision envelope and context.'),
                'criteria': SCORE_LEVELS}
            mapping[question_id] = {'request_id': request_id, 'person_id': person_id,
                                    'candidate_id': candidate['id']}
        # Each person's copy is rated against that person's envelope. Choice
        # phase factoring is separate; duplicating a scored fact in both a
        # shared pool and the owner's inventory obscures this mapping.
        state = {'event_id': group.get('event_id'), 'people': people}
        body = {'model': model, 'state': _json(state), 'questions': questions}
        size = _wire_size(body)
        if size > byte_limit:
            offender = entries[0]['request_id'] if len(entries) == 1 else 'group'
            raise PacketTooLarge(f'Score packet for {offender} is {size} bytes, above {byte_limit}')
        return {'state': state, 'questions': questions, 'candidate_to_question': mapping,
                'body': body, 'serialized_bytes': size}

    entries = [{'request_id': request_id, 'person_id': person_id, 'candidate': candidate}
               for request_id, item in projected.items()
               for person_id in [item['row']['person_id']] for candidate in item['candidates']]
    for entry in entries:
        try:
            make([*chunk, entry])
        except PacketTooLarge:
            if not chunk:
                make([entry])
            packets.append(make(chunk))
            chunk = [entry]
            make(chunk)
        else:
            chunk.append(entry)
    if chunk:
        packets.append(make(chunk))
    return packets


def build_score_packets(envelope, candidates, byte_limit=76_800, model='typesafe/jev-1.13'):
    """Create Score question chunks; every candidate is included exactly once."""
    packets, chunk = [], []
    def make(rows):
        start = sum(len(item['candidate_to_question']) for item in packets)
        questions, mapping = {}, {}
        for offset, candidate in enumerate(rows):
            question_id = f'score_{start + offset}'
            questions[question_id] = {
                'type': 'score',
                'instructions': (f"Rate only the context candidate with stable ID {candidate['id']} for "
                                 'its usefulness to the decision described in the fixed decision envelope.'),
                'criteria': SCORE_LEVELS,
            }
            mapping[question_id] = candidate['id']
        state = {'decision_envelope': envelope, 'candidates': rows}
        body = {'model': model, 'state': _json(state), 'questions': questions}
        size = _wire_size(body)
        if size > byte_limit:
            candidate_id = rows[0]['id'] if len(rows) == 1 else 'chunk'
            raise PacketTooLarge(f'Score packet for {candidate_id} is {size} bytes, above {byte_limit}')
        return {'state': state, 'questions': questions, 'candidate_to_question': mapping,
                'body': body, 'serialized_bytes': size}

    for candidate in candidates:
        try:
            make([*chunk, candidate])
        except PacketTooLarge:
            if not chunk:
                make([candidate])
            packets.append(make(chunk))
            chunk = [candidate]
            make(chunk)
        else:
            chunk.append(candidate)
    if chunk:
        packets.append(make(chunk))
    return packets
