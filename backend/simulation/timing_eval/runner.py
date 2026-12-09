"""In-memory timing evaluation against the current event-driven v13 engine."""

import json
from hashlib import sha256
from collections import Counter
from copy import deepcopy
from statistics import median
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

from simulation.domain.v4 import rules as rules_v4
from simulation.domain.v4 import scheduler as scheduler_v4
from simulation.domain.v4.schedule import next_boundary as schedule_next_boundary
from simulation.domain.v13 import simulation as simulation_v13
from simulation.domain.v13.scheduler import prepare_decisions_v13
from simulation.domain.v13.simulation import evolve_moment_v13
from simulation.domain.v13.work_delta import BoundaryWorkDelta
from .incremental_work_index import IncrementalWorkIndex
from simulation.domain.ownership import OwnedSimulationState
from .work_queue import WorkQueue, compare_queue_with_scan


MAX_EVALUATION_BOUNDARIES = 20_000


def _payload_size(payload):
    return len(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode('utf-8'))


def _outcomes(state):
    people = []
    for person_id, person in sorted(state['people'].items()):
        activity = person.get('activity') or {}
        intention = person.get('intention') or {}
        people.append({'person_id': person_id, 'location': person['location'],
                       'health': person['health'], 'infection_status': person['infection']['status'],
                       'needs': deepcopy(person.get('needs', {})),
                       'intention': {'kind': intention.get('kind'), 'status': intention.get('status')},
                       'activity': {'kind': activity.get('kind'), 'status': activity.get('status'),
                                    'ends_at': activity.get('ends_at')},
                       'active_work_task_id': person.get('active_work_task_id')})
    tasks = [{'id': task_id, 'status': task.get('status'),
              'progress_seconds': task.get('progress_seconds'),
              'completed_by': task.get('completed_by')}
             for task_id, task in sorted(state.get('work_tasks', {}).items())]
    return {'people': people, 'work_tasks': tasks}


def _next_tick(time, step_seconds, horizon_seconds):
    return min(((time // step_seconds) + 1) * step_seconds, horizon_seconds)


def _record_deadline_lateness(records, kind, subject, due_at, resolved_at):
    records.append({'kind': kind, 'subject': subject, 'scheduled_at': due_at,
                    'resolved_at': resolved_at,
                    'lateness_seconds': resolved_at - due_at})


def _quantize_deadlines(state, until, scheduled_lateness, activity_lateness,
                        other_deadline_lateness):
    now = state['time']
    for item in state.get('schedule', []):
        due_at = item['time']
        if now < due_at <= until:
            _record_deadline_lateness(scheduled_lateness, item['kind'], item.get('subject'),
                                      due_at, until)
            item['time'] = until
            if item['kind'] == 'turn' and item.get('subject') in state['people']:
                infection = state['people'][item['subject']].get('infection') or {}
                if infection.get('status') == 'bitten':
                    infection['turn_at'] = until

    for person_id, person in state.get('people', {}).items():
        activity = person.get('activity') or {}
        due_at = activity.get('ends_at')
        if isinstance(due_at, int) and now < due_at <= until:
            _record_deadline_lateness(activity_lateness, activity.get('kind'), person_id,
                                      due_at, until)
            activity['ends_at'] = until
        due_at = person.get('next_decision_at')
        if isinstance(due_at, int) and now < due_at <= until:
            _record_deadline_lateness(other_deadline_lateness, 'decision', person_id,
                                      due_at, until)
            person['next_decision_at'] = until

    for task in state.get('work_tasks', {}).values():
        for key in ('due_at', 'review_at'):
            due_at = task.get(key)
            if isinstance(due_at, int) and now < due_at <= until:
                _record_deadline_lateness(other_deadline_lateness, f"task_{key}", task.get('id'),
                                          due_at, until)
                task[key] = until


def _fixed_step_context(step_seconds, horizon_seconds, scheduled_lateness,
                        activity_lateness, other_deadline_lateness):
    def next_tick_boundary(current):
        return _next_tick(current['time'], step_seconds, horizon_seconds)

    advance_eventually = simulation_v13.advance_v13

    def advance_one_tick(current, until, rng, *, work_delta=None):
        _quantize_deadlines(current, until, scheduled_lateness,
                            activity_lateness, other_deadline_lateness)
        return advance_eventually(current, until, rng, work_delta=work_delta)

    return (patch.object(rules_v4, 'next_boundary', next_tick_boundary),
            patch.object(simulation_v13, 'advance_v13', advance_one_tick))


def _encounter_is_active(state):
    return any(person.get('infection', {}).get('status') == 'turned'
               for person in state.get('people', {}).values())


def _event_order_signature(events):
    return [(event.get('kind'), tuple(event.get('actors', ())), event.get('location'))
            for event in events]


def compare_clock_results(reference, candidate):
    reference_order = _event_order_signature(reference['events'])
    candidate_order = _event_order_signature(candidate['events'])
    differences = []
    for index in range(max(len(reference_order), len(candidate_order))):
        before = reference_order[index] if index < len(reference_order) else None
        after = candidate_order[index] if index < len(candidate_order) else None
        if before != after:
            differences.append({'index': index, 'event_driven': before, 'candidate': after})
            if len(differences) == 10:
                break
    return {'changed': bool(differences), 'first_differences': differences}


def _percentile(values, percentile):
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((len(ordered) * percentile + 0.999999)) - 1))
    return ordered[index]


def _decision_reasons(state, requests):
    counts = Counter()
    for request in requests:
        reasons = state['people'][request['person_id']].get('decision_reasons') or ['unspecified']
        counts.update(reasons)
    return dict(sorted(counts.items()))


def _motion_observation_counts(events, state):
    observed = passive = wakeups = 0
    for event in events:
        if event.get('kind') not in ('travel_started', 'travel_arrived'):
            continue
        event_id = event.get('id')
        for person_id in event.get('data', {}).get('observed_by', []):
            observed += 1
            person = state.get('people', {}).get(person_id) or {}
            pending = any(item.get('event_id') == event_id
                          for item in person.get('pending_observations', []))
            if pending:
                wakeups += 1
            elif any(item.get('event_id') == event_id for item in person.get('history', [])):
                passive += 1
    return {'motion_observations': observed,
            'passive_motion_observations': passive,
            'motion_observation_wakeups': wakeups}


def _boundary_profiles(boundaries, window_seconds=1800):
    gaps = [item['elapsed_simulated_seconds'] for item in boundaries]
    decision_counts = [item['decision_count'] for item in boundaries]
    gap_distribution = {
        'boundary_count': len(boundaries),
        'zero_second_gaps': sum(gap == 0 for gap in gaps),
        'one_second_gaps': sum(gap == 1 for gap in gaps),
        'longer_gaps': sum(gap > 1 for gap in gaps),
        'min_gap_seconds': min(gaps) if gaps else None,
        'median_gap_seconds': median(gaps) if gaps else None,
        'p95_gap_seconds': _percentile(gaps, 0.95),
        'max_gap_seconds': max(gaps) if gaps else None,
    }
    decision_distribution = {
        'total_decisions': sum(decision_counts),
        'boundaries_with_no_decisions': sum(count == 0 for count in decision_counts),
        'boundaries_with_decisions': sum(count > 0 for count in decision_counts),
        'mean_decisions_per_boundary': (sum(decision_counts) / len(decision_counts)
                                        if decision_counts else 0),
        'median_decisions_per_boundary': median(decision_counts) if decision_counts else None,
        'p95_decisions_per_boundary': _percentile(decision_counts, 0.95),
        'max_decisions_per_boundary': max(decision_counts) if decision_counts else 0,
    }
    windows = {}
    for item in boundaries:
        start = item['time_before'] // window_seconds * window_seconds
        window = windows.setdefault(start, {'start_seconds': start,
                                             'end_seconds': start + window_seconds,
                                             'boundary_count': 0, 'zero_second_gaps': 0,
                                             'one_second_gaps': 0, 'longer_gaps': 0,
                                             'decisions': 0, 'max_decisions_per_boundary': 0,
                                             'events': 0, 'motion_observations': 0,
                                             'passive_motion_observations': 0,
                                             'motion_observation_wakeups': 0,
                                             'decision_collection_ms': 0.0,
                                             'scripted_choice_ms': 0.0,
                                             'engine_evolve_ms': 0.0,
                                             'boundary_total_ms': 0.0,
                                             'next_boundary_ms': 0.0,
                                             'post_choice_readiness_ms': 0.0,
                                             'advance_readiness_ms': 0.0})
        gap = item['elapsed_simulated_seconds']
        window['boundary_count'] += 1
        window['zero_second_gaps'] += gap == 0
        window['one_second_gaps'] += gap == 1
        window['longer_gaps'] += gap > 1
        window['decisions'] += item['decision_count']
        window['max_decisions_per_boundary'] = max(
            window['max_decisions_per_boundary'], item['decision_count'])
        window['events'] += item['event_count']
        for key in ('decision_collection_ms', 'scripted_choice_ms',
                    'engine_evolve_ms', 'boundary_total_ms', 'next_boundary_ms',
                    'post_choice_readiness_ms', 'advance_readiness_ms'):
            window[key] += item[key]
        for key in ('motion_observations', 'passive_motion_observations',
                    'motion_observation_wakeups'):
            window[key] += item[key]
    return {'gap_distribution': gap_distribution,
            'decision_distribution': decision_distribution,
            'time_windows': [windows[key] for key in sorted(windows)]}


def run_scenario(initial_state, *, clock_model, step_seconds, decision_policy, horizon_seconds,
                 queue_diagnostics=False, state_ownership='snapshot',
                 decision_discovery='scan'):
    if clock_model not in ('event_driven', 'fixed_step', 'hybrid'):
        raise ValueError(f'Unknown clock model: {clock_model}')
    if clock_model == 'event_driven' and step_seconds is not None:
        raise ValueError('The event-driven clock does not take a step size')
    if clock_model != 'event_driven' and (not isinstance(step_seconds, int)
                                          or isinstance(step_seconds, bool) or step_seconds <= 0):
        raise ValueError('Fixed-step and hybrid clocks require a positive integer step size')
    if not callable(decision_policy):
        raise TypeError('decision_policy must be callable')
    if not isinstance(horizon_seconds, int) or isinstance(horizon_seconds, bool) or horizon_seconds <= 0:
        raise ValueError('The timing evaluation horizon must be a positive integer number of seconds')
    if state_ownership not in ('snapshot', 'owned'):
        raise ValueError(f'Unknown state ownership mode: {state_ownership}')
    if decision_discovery not in ('scan', 'incremental'):
        raise ValueError(f'Unknown decision discovery mode: {decision_discovery}')

    owned_state = None
    if state_ownership == 'owned':
        owned_state = OwnedSimulationState.from_snapshot(initial_state)
        state = owned_state
    else:
        state = deepcopy(initial_state)
    if horizon_seconds <= state['time']:
        raise ValueError('The evaluation horizon must be after the initial simulation time')
    state['configuration']['duration_seconds'] = horizon_seconds
    started = perf_counter()
    index_seed_started = perf_counter()
    work_index = IncrementalWorkIndex(state) if decision_discovery == 'incremental' else None
    index_seed_time_ms = ((perf_counter() - index_seed_started) * 1000
                          if work_index is not None else 0.0)
    events = []
    decisions = []
    decision_request_digests = []
    boundary_count = 0
    checkpoint_payload_bytes = 0
    event_payload_bytes = 0
    scheduled_event_lateness = []
    activity_lateness = []
    other_deadline_lateness = []
    stepped_boundary_count = 0
    boundary_metrics = []
    boundary_work_deltas = []
    queue_comparisons = []
    next_boundary_total_ms = 0.0
    scheduler_scan_metrics = {
        'post_choice_readiness': {'calls': 0, 'total_ms': 0.0},
        'advance_readiness': {'calls': 0, 'total_ms': 0.0},
    }
    incremental_discovery_metrics = {
        'index_seed_time_ms': index_seed_time_ms,
        'candidate_time_ms': 0.0, 'index_update_time_ms': 0.0,
        'need_boundary_recomputations': 0, 'stale_items_discarded': 0,
        'candidate_people_total': 0, 'max_candidate_people_at_boundary': 0,
    }
    while state['time'] < horizon_seconds:
        boundary_started = perf_counter()
        boundary_time = state['time']
        discovered_queue = None
        queue_build_ms = 0
        if queue_diagnostics:
            queue_build_started = perf_counter()
            discovered_queue = WorkQueue.from_snapshot(state)
            queue_build_ms = (perf_counter() - queue_build_started) * 1000
        decision_collection_started = perf_counter()
        if work_index is None:
            requests = prepare_decisions_v13(state)
        else:
            candidate_ids = work_index.due_person_ids(state['time'], state)
            incremental_discovery_metrics['candidate_people_total'] += len(candidate_ids)
            incremental_discovery_metrics['max_candidate_people_at_boundary'] = max(
                incremental_discovery_metrics['max_candidate_people_at_boundary'],
                len(candidate_ids))
            requests = prepare_decisions_v13(state, person_ids=candidate_ids)
            work_index.record_preparation_result(candidate_ids, requests)
        decision_collection_ms = (perf_counter() - decision_collection_started) * 1000
        decision_request_digests.extend(
            sha256(json.dumps(request, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
            for request in requests)
        queue_comparison = (compare_queue_with_scan(
            state, requests, discovered_queue=discovered_queue,
            queue_build_ms=queue_build_ms)
                            if queue_diagnostics else None)
        if queue_comparison:
            queue_comparisons.append(queue_comparison)
        reasons = _decision_reasons(state, requests)
        answers = []
        scripted_choice_started = perf_counter()
        for request in requests:
            option_id = decision_policy(request)
            if not any(option['id'] == option_id for option in request['options']):
                raise ValueError(f"Script selected an unoffered option for {request['person_id']}: {option_id}")
            request_id = f"{request['moment']}:{request['person_id']}"
            answers.append(SimpleNamespace(request_id=request_id,
                                           request={'person_id': request['person_id']},
                                           answer={'option_id': option_id}))
            decisions.append({'time': request['moment'], 'person_id': request['person_id'],
                              'option_id': option_id})
        scripted_choice_ms = (perf_counter() - scripted_choice_started) * 1000
        boundary_work_delta = BoundaryWorkDelta() if work_index is not None else None

        previous_time = state['time']
        engine_started = perf_counter()
        next_boundary_before = next_boundary_total_ms
        scheduler_scan_before = {
            name: metrics['total_ms']
            for name, metrics in scheduler_scan_metrics.items()
        }

        def time_scheduler_scan(name, function):
            def timed(*args, **kwargs):
                scan_started = perf_counter()
                scheduler_scan_metrics[name]['calls'] += 1
                try:
                    return function(*args, **kwargs)
                finally:
                    scheduler_scan_metrics[name]['total_ms'] += (
                        perf_counter() - scan_started) * 1000
            return timed

        readiness_patch = patch.object(
            scheduler_v4, 'has_due_decision_v4',
            time_scheduler_scan('post_choice_readiness',
                                scheduler_v4.has_due_decision_v4))
        advance_patch = patch.object(
            scheduler_v4, 'prepare_decisions_v2',
            time_scheduler_scan('advance_readiness', scheduler_v4.prepare_decisions_v2))
        use_fixed_step = (clock_model == 'fixed_step'
                          or clock_model == 'hybrid' and _encounter_is_active(state))
        with readiness_patch, advance_patch:
            if use_fixed_step:
                fixed_patch, advance_clock_patch = _fixed_step_context(
                    step_seconds, horizon_seconds, scheduled_event_lateness,
                    activity_lateness, other_deadline_lateness)
                with fixed_patch, advance_clock_patch:
                    if boundary_work_delta is None:
                        state, boundary_events = evolve_moment_v13(state, answers)
                    else:
                        state, boundary_events = evolve_moment_v13(
                            state, answers, work_delta=boundary_work_delta)
                stepped_boundary_count += 1
            else:
                def timed_next_boundary(candidate_state):
                    nonlocal next_boundary_total_ms
                    scan_started = perf_counter()
                    try:
                        return schedule_next_boundary(candidate_state)
                    finally:
                        next_boundary_total_ms += (perf_counter() - scan_started) * 1000

                with patch.object(rules_v4, 'next_boundary', timed_next_boundary):
                    if boundary_work_delta is None:
                        state, boundary_events = evolve_moment_v13(state, answers)
                    else:
                        state, boundary_events = evolve_moment_v13(
                            state, answers, work_delta=boundary_work_delta)
        boundary_next_boundary_ms = next_boundary_total_ms - next_boundary_before
        if owned_state is not None and state is not owned_state:
            raise RuntimeError('The owned working-state root was replaced during evolution')
        if work_index is not None:
            work_index.update_after_boundary(state, boundary_work_delta.as_dict())
            incremental_discovery_metrics.update({
                'candidate_time_ms': work_index.candidate_time_ms,
                'index_update_time_ms': work_index.update_time_ms,
                'need_boundary_recomputations': work_index.need_boundary_recomputations,
                'stale_items_discarded': work_index.stale_items_discarded,
                'max_pending_items': work_index.max_pending_items,
            })
        engine_evolve_ms = (perf_counter() - engine_started) * 1000
        boundary_total_ms = (perf_counter() - boundary_started) * 1000
        boundary_count += 1
        events.extend(boundary_events)
        if boundary_work_delta is not None:
            boundary_work_deltas.append(boundary_work_delta.as_dict())
        checkpoint_payload_bytes += _payload_size(state)
        event_payload_bytes += sum(_payload_size(event) for event in boundary_events)
        boundary_metrics.append({
            'index': boundary_count,
            'time_before': boundary_time,
            'time_after': state['time'],
            'elapsed_simulated_seconds': state['time'] - boundary_time,
            'decision_collection_ms': decision_collection_ms,
            'scripted_choice_ms': scripted_choice_ms,
            'engine_evolve_ms': engine_evolve_ms,
            'boundary_total_ms': boundary_total_ms,
            'next_boundary_ms': boundary_next_boundary_ms,
            'post_choice_readiness_ms': (
                scheduler_scan_metrics['post_choice_readiness']['total_ms']
                - scheduler_scan_before['post_choice_readiness']),
            'advance_readiness_ms': (
                scheduler_scan_metrics['advance_readiness']['total_ms']
                - scheduler_scan_before['advance_readiness']),
            'event_count': len(boundary_events),
            'decision_count': len(requests),
            'decision_reasons': reasons,
            **_motion_observation_counts(boundary_events, state),
            **({'work_queue_comparison': queue_comparison} if queue_comparison else {}),
        })

        if boundary_count > MAX_EVALUATION_BOUNDARIES:
            raise RuntimeError(f'Timing evaluation exceeded {MAX_EVALUATION_BOUNDARIES} boundaries')
        if state['time'] == previous_time and not answers:
            raise RuntimeError(f'Event-driven clock made no progress at t={state["time"]} without decisions')

    profile = _boundary_profiles(boundary_metrics)
    work_queue_summary = None
    if queue_comparisons:
        work_queue_summary = {
            'boundary_count': len(queue_comparisons),
            'decision_readiness_mismatch_boundaries': sum(
                not item['decision_readiness_matches'] for item in queue_comparisons),
            'scheduled_boundary_mismatch_boundaries': sum(
                not item['scheduled_boundary_matches'] for item in queue_comparisons),
            'queue_rebuild_total_ms': sum(item['queue_rebuild_ms'] for item in queue_comparisons),
            'queue_rebuild_mean_ms': (sum(item['queue_rebuild_ms'] for item in queue_comparisons)
                                      / len(queue_comparisons)),
            'queue_diagnostic_total_ms': sum(
                item['queue_diagnostic_total_ms'] for item in queue_comparisons),
            'queue_diagnostic_mean_ms': (sum(
                item['queue_diagnostic_total_ms'] for item in queue_comparisons)
                / len(queue_comparisons)),
            'queue_candidate_filter_total_ms': sum(
                item['queue_candidate_filter_ms'] for item in queue_comparisons),
            'next_boundary_comparison_total_ms': sum(
                item['next_boundary_comparison_ms'] for item in queue_comparisons),
            'queue_item_total': sum(item['queue_item_count'] for item in queue_comparisons),
            'queue_due_work_total': sum(item['queue_due_work_count'] for item in queue_comparisons),
            'queue_decision_candidate_total': sum(
                item['queue_decision_candidate_count'] for item in queue_comparisons),
            'coalesced_decision_reason_total': sum(
                item['coalesced_decision_reason_count'] for item in queue_comparisons),
            'zero_decision_boundary_count': sum(
                item['decision_count'] == 0 for item in boundary_metrics),
        }
    return {'clock_model': clock_model, 'step_seconds': step_seconds,
            'horizon_seconds': horizon_seconds, 'simulated_seconds': state['time'],
            'boundary_count': boundary_count, 'decision_count': len(decisions),
            'decisions': decisions, 'events': events, 'outcomes': _outcomes(state),
            'boundary_work_deltas': boundary_work_deltas,
            'wall_seconds': perf_counter() - started,
            'next_boundary_total_ms': next_boundary_total_ms,
            'scheduler_scan_metrics': scheduler_scan_metrics,
            'decision_discovery': {
                'mode': decision_discovery,
                **incremental_discovery_metrics,
                'pending_items': (len(work_index.queue._items) if work_index else None),
                'index_bytes': (_payload_size(work_index.queue._items) if work_index else 0),
            },
            'decision_request_digests': decision_request_digests,
            'checkpoint_payload_bytes': checkpoint_payload_bytes,
            'event_payload_bytes': event_payload_bytes,
            'stepped_boundary_count': stepped_boundary_count,
            'final_random_state': state['random_state'],
            'work_queue_summary': work_queue_summary,
            'scheduled_event_lateness_seconds': scheduled_event_lateness,
            'activity_lateness_seconds': activity_lateness,
            'other_deadline_lateness_seconds': other_deadline_lateness,
            'max_event_lateness_seconds': max(
                (item['lateness_seconds'] for item in scheduled_event_lateness), default=0),
            'state_ownership': {
                'mode': state_ownership,
                'full_world_copy_elisions': (owned_state.transition_clone_elisions
                                             if owned_state is not None else 0),
            },
            'boundary_metrics': boundary_metrics,
            'boundary_gap_distribution': profile['gap_distribution'],
            'decision_batch_distribution': profile['decision_distribution'],
            'boundary_time_windows': profile['time_windows']}
