"""Export immutable decision-boundary evidence and group shared observations."""

import hashlib
import json
from copy import deepcopy

from simulation.models import Decision, Moment
from simulation.domain.v4.intentions import available_decisions_v4
from simulation.domain.v4.scheduler import prepare_decisions_v4
from simulation.domain.v5.perception import perceive_v5
from simulation.domain.v5.person_state import CONTEXT_SEMANTICS_VERSION, DECISION_CONTEXT_MODE
from simulation.domain.versions import CURRENT_SIMULATION_VERSION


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


def _evaluation_snapshot(snapshot):
    """Project a frozen v4 source snapshot to v5 without changing stored run data."""
    version = (snapshot or {}).get('version')
    state = deepcopy(snapshot)
    if version == 4:
        configuration = state.get('configuration')
        if not isinstance(configuration, dict):
            raise ValueError('v4 evaluation snapshot has no configuration')
        state['version'] = CURRENT_SIMULATION_VERSION
        configuration['context_semantics_version'] = CONTEXT_SEMANTICS_VERSION
    elif version != CURRENT_SIMULATION_VERSION:
        raise ValueError(f'Unsupported evaluation snapshot version: {version}')
    return state, version


def _option_signature(options):
    if not isinstance(options, list):
        return None
    signature = {}
    for option in options:
        if not isinstance(option, dict) or not isinstance(option.get('id'), str):
            return None
        if option['id'] in signature:
            return None
        signature[option['id']] = option.get('label')
    return signature


def export_dataset(run_ids):
    """Build a stable dataset from committed records under the current v5 decision contract."""
    exclusions = {'uncommitted_moments': 0, 'incomplete_moments': 0, 'invalid_requests': 0,
                  'non_equivalent_options': 0}
    projected_versions = {'4': 0, '5': 0}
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
        try:
            state, source_version = _evaluation_snapshot(moment.snapshot)
        except (KeyError, TypeError, ValueError):
            exclusions['invalid_requests'] += len(decisions)
            continue
        prepared_state = deepcopy(state)
        prepared_people = {row['person_id'] for row in prepare_decisions_v4(prepared_state)}
        requests = []
        for decision in decisions:
            request = decision.request
            person_id = request.get('person_id')
            snapshot_people = (moment.snapshot or {}).get('people') or {}
            if (not isinstance(person_id, str) or person_id not in snapshot_people
                    or person_id not in prepared_people
                    or not isinstance(request.get('context'), dict)
                    or not isinstance(request.get('options'), list) or not request['options']):
                exclusions['invalid_requests'] += 1
                continue
            try:
                ranked_context = perceive_v5(prepared_state, person_id)
                actual_options = available_decisions_v4(prepared_state, person_id)
            except (KeyError, TypeError, ValueError):
                exclusions['invalid_requests'] += 1
                continue
            if source_version == 4:
                actual = _option_signature(actual_options)
                recorded = _option_signature(request['options'])
                if actual is None or actual != recorded:
                    exclusions['non_equivalent_options'] += 1
                    continue
            elif (request.get('simulation_version') != CURRENT_SIMULATION_VERSION
                    or request.get('context_semantics_version') != CONTEXT_SEMANTICS_VERSION
                    or request.get('decision_context_mode') != DECISION_CONTEXT_MODE
                    or not isinstance(request['context'].get('decision_contract'), dict)
                    or request['context']['decision_contract'].get('id') != CONTEXT_SEMANTICS_VERSION
                    or request['context'] != ranked_context
                    or _option_signature(actual_options) != _option_signature(request['options'])):
                exclusions['invalid_requests'] += 1
                continue
            evaluated_request = {**request, 'simulation_version': CURRENT_SIMULATION_VERSION,
                'context_semantics_version': CONTEXT_SEMANTICS_VERSION,
                'decision_context_mode': DECISION_CONTEXT_MODE,
                'context': ranked_context}
            ranked_request = {**evaluated_request, 'decision_context_mode': DECISION_CONTEXT_MODE}
            projected_versions[str(source_version)] += 1
            requests.append({'request_id': decision.request_id, 'run_id': str(moment.run_id),
                             'moment_sequence': moment.sequence, 'time': moment.time,
                             'person_id': person_id, 'observed_event_ids': _observed_event_ids(request),
                             'source_snapshot_version': source_version,
                             'request': evaluated_request, 'ranked_request': ranked_request,
                             'source_answer': decision.answer,
                             'source_answer_simulation_version': source_version})
        if requests:
            boundaries.append({'run_id': str(moment.run_id), 'moment_sequence': moment.sequence,
                               'time': moment.time, 'requests': requests})
    dataset = {'schema_version': 2, 'context_schema': 'v5-normalized-person-state',
               'projection': {'target_simulation_version': CURRENT_SIMULATION_VERSION,
                              'context_semantics_version': CONTEXT_SEMANTICS_VERSION,
                              'source_snapshot_versions': projected_versions},
               'boundaries': boundaries, 'exclusions': exclusions,
               'source_counts': {'runs': len(set(str(value) for value in run_ids)),
                                 'boundaries': len(boundaries),
                                 'requests': sum(len(item['requests']) for item in boundaries)}}
    canonical = json.dumps(dataset, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    dataset['content_sha256'] = hashlib.sha256(canonical).hexdigest()
    return dataset
