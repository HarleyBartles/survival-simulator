"""Export immutable decision-boundary evidence and group shared observations."""

import hashlib
import json

from simulation.models import Decision, Moment
from simulation.domain.v5.perception import perceive_v5


def _observed_event_ids(request):
    context = request.get('context') or {}
    envelope = context.get('decision_envelope') or {}
    observations = envelope.get('observations', context.get('observations', []))
    return sorted({item['event_id'] for item in observations
                   if isinstance(item, dict) and isinstance(item.get('event_id'), str) and item['event_id']})


def group_boundary(requests, max_size=5):
    """Group requests only when they share a personally observed event."""
    if max_size < 2:
        raise ValueError('A group must support at least two people')
    ordered = sorted(requests, key=lambda item: item['request_id'])
    if len({item['request_id'] for item in ordered}) != len(ordered):
        raise ValueError('Boundary request IDs must be unique')
    boundary_ids = {(item.get('run_id'), item.get('moment_sequence')) for item in ordered}
    if len(boundary_ids) > 1:
        return [], [{'request_id': item['request_id'], 'reason': 'mixed_boundary'} for item in ordered]

    observers = {}
    for item in ordered:
        for event_id in item.get('observed_event_ids', ()):
            observers.setdefault(event_id, []).append(item)
    shared_ids = {event_id for event_id, people in observers.items() if len(people) > 1}
    assignments = {}
    for item in ordered:
        common = sorted(shared_ids.intersection(item.get('observed_event_ids', ())))
        if common:
            assignments[item['request_id']] = common[0]

    assigned = {}
    for item in ordered:
        event_id = assignments.get(item['request_id'])
        if event_id is not None:
            assigned.setdefault(event_id, []).append(item)

    groups, grouped_ids = [], set()
    unmatched = []
    for event_id in sorted(assigned):
        members = assigned[event_id]
        for offset in range(0, len(members), max_size):
            chunk = members[offset:offset + max_size]
            if len(chunk) >= 2:
                groups.append({'event_id': event_id, 'requests': chunk})
                grouped_ids.update(item['request_id'] for item in chunk)
            else:
                unmatched.extend({'request_id': item['request_id'], 'reason': 'group_limit_remainder'}
                                 for item in chunk)
    for item in ordered:
        if item['request_id'] not in grouped_ids and not any(
                row['request_id'] == item['request_id'] for row in unmatched):
            reason = 'assigned_to_other_event' if item['request_id'] in assignments else 'no_shared_event'
            unmatched.append({'request_id': item['request_id'], 'reason': reason})
    return groups, sorted(unmatched, key=lambda item: item['request_id'])


def export_dataset(run_ids):
    """Build a stable dataset from complete, committed frozen decision records."""
    exclusions = {'uncommitted_moments': 0, 'incomplete_moments': 0, 'invalid_requests': 0}
    boundaries = []
    moments = Moment.objects.filter(run_id__in=run_ids).order_by('run_id', 'sequence')
    for moment in moments:
        if moment.status != 'committed':
            exclusions['uncommitted_moments'] += 1
            continue
        decisions = list(Decision.objects.filter(moment=moment).order_by('request_id'))
        if (sorted(moment.expected_requests) != sorted(item.request_id for item in decisions)
                or any(item.answer is None for item in decisions)):
            exclusions['incomplete_moments'] += 1
            continue
        if (moment.snapshot or {}).get('version') != 5:
            exclusions['invalid_requests'] += len(decisions)
            continue
        requests = []
        for decision in decisions:
            request = decision.request
            person_id = request.get('person_id')
            snapshot_people = (moment.snapshot or {}).get('people') or {}
            if (not isinstance(person_id, str) or person_id not in snapshot_people
                    or not isinstance(request.get('context'), dict)
                    or not isinstance(request.get('options'), list) or not request['options']):
                exclusions['invalid_requests'] += 1
                continue
            try:
                ranked_context = perceive_v5(moment.snapshot, person_id)
            except (KeyError, TypeError, ValueError):
                exclusions['invalid_requests'] += 1
                continue
            ranked_request = {**request, 'decision_context_mode': 'jev_score_v1',
                              'context': ranked_context}
            requests.append({'request_id': decision.request_id, 'run_id': str(moment.run_id),
                             'moment_sequence': moment.sequence, 'time': moment.time,
                             'person_id': person_id, 'observed_event_ids': _observed_event_ids(request),
                             'request': request, 'ranked_request': ranked_request,
                             'answer': decision.answer})
        if requests:
            boundaries.append({'run_id': str(moment.run_id), 'moment_sequence': moment.sequence,
                               'time': moment.time, 'requests': requests})
    dataset = {'schema_version': 2, 'context_schema': 'v5-normalized-person-state',
               'boundaries': boundaries, 'exclusions': exclusions,
               'source_counts': {'runs': len(set(str(value) for value in run_ids)),
                                 'boundaries': len(boundaries),
                                 'requests': sum(len(item['requests']) for item in boundaries)}}
    canonical = json.dumps(dataset, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    dataset['content_sha256'] = hashlib.sha256(canonical).hexdigest()
    return dataset
