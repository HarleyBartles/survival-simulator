"""Deterministic, size-bounded Jev packet construction for offline trials."""

import json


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


def _candidate_values(context):
    if 'context_candidates' in context:
        return context['context_candidates']
    return context.get('observations', [])


def _shareable(item):
    if not isinstance(item, dict) or not isinstance(item.get('time'), (int, float)):
        return False
    source = item.get('source') or (f"event:{item['event_id']}" if item.get('event_id') else None)
    return bool(source)


def _shared_candidates(requests):
    lists = [_candidate_values(item['request']['context']) for item in requests]
    if not lists:
        return [], {}
    shared = {}
    for item in lists[0]:
        if _shareable(item):
            key = _json(item)
            shared[key] = item
    for values in lists[1:]:
        present = {_json(item) for item in values if _shareable(item)}
        shared = {key: item for key, item in shared.items() if key in present}
    common = [shared[key] for key in sorted(shared)]
    by_request = {}
    common_keys = {_json(item) for item in common}
    for row in requests:
        context = row['request']['context']
        values = _candidate_values(context)
        private = [item for item in values if _json(item) not in common_keys]
        if 'context_candidates' in context:
            projected = {**context, 'context_candidates': private}
        else:
            projected = {**context, 'observations': private}
        by_request[row['request_id']] = projected
    return common, by_request


def _choice_packet(requests, mode, shared, byte_limit):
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
        if mode == 'individual':
            instructions = 'Given this person, their knowledge and circumstances, which action do they choose now?'
        else:
            instructions = (f"Choose for person {row['person_id']} only. Use the shared facts and that person's "
                            'labelled private context; choose only among this question\'s offered actions.')
        questions[question_id] = {'type': 'choice', 'instructions': instructions, 'criteria': criteria}
        mapping[question_id] = request_id
        original[request_id] = request['context']
    body = {'model': 'typesafe/jev-1.13', 'state': _json(state), 'questions': questions}
    size = len(_json(body).encode('utf-8'))
    if size > byte_limit:
        offender = requests[0]['request_id'] if len(requests) == 1 else 'group'
        raise PacketTooLarge(f'Packet for {offender} is {size} bytes, above {byte_limit}')
    return {'mode': mode, 'state': state, 'questions': questions,
            'question_to_request': mapping, 'individual_contexts': original,
            'body': body, 'serialized_bytes': size}


def build_packets(group, mode, byte_limit=76_800):
    """Build deterministic individual or grouped Choice bodies within a byte budget."""
    if mode not in {'individual', 'grouped_control', 'grouped_shared'}:
        raise ValueError('Unsupported packet mode')
    if byte_limit <= 0:
        raise ValueError('Packet byte limit must be positive')
    requests = sorted(group['requests'], key=lambda row: row['request_id'])
    if mode == 'individual':
        packets = []
        for row in requests:
            packets.append(_choice_packet([row], mode, group, byte_limit))
        return packets
    packets, chunk = [], []
    for row in requests:
        candidate = [*chunk, row]
        try:
            _choice_packet(candidate, mode, group, byte_limit)
        except PacketTooLarge:
            if not chunk:
                _choice_packet([row], mode, group, byte_limit)
            packets.append(_choice_packet(chunk, mode, group, byte_limit))
            chunk = [row]
            _choice_packet(chunk, mode, group, byte_limit)
        else:
            chunk = candidate
    if chunk:
        packets.append(_choice_packet(chunk, mode, group, byte_limit))
    return packets


def build_score_packets(envelope, candidates, byte_limit=76_800):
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
        body = {'model': 'typesafe/jev-1.13', 'state': _json(state), 'questions': questions}
        size = len(_json(body).encode('utf-8'))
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
