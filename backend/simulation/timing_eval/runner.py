"""In-memory timing evaluation against the current event-driven v13 engine."""

import json
from copy import deepcopy
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

from simulation.domain.v4 import rules as rules_v4
from simulation.domain.v13 import simulation as simulation_v13
from simulation.domain.v13.scheduler import prepare_decisions_v13
from simulation.domain.v13.simulation import evolve_moment_v13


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

    def advance_one_tick(current, until, rng):
        _quantize_deadlines(current, until, scheduled_lateness,
                            activity_lateness, other_deadline_lateness)
        return advance_eventually(current, until, rng)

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


def run_scenario(initial_state, *, clock_model, step_seconds, decision_policy, horizon_seconds):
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

    state = deepcopy(initial_state)
    if horizon_seconds <= state['time']:
        raise ValueError('The evaluation horizon must be after the initial simulation time')
    state['configuration']['duration_seconds'] = horizon_seconds
    events = []
    decisions = []
    boundary_count = 0
    checkpoint_payload_bytes = 0
    event_payload_bytes = 0
    scheduled_event_lateness = []
    activity_lateness = []
    other_deadline_lateness = []
    stepped_boundary_count = 0
    started = perf_counter()

    while state['time'] < horizon_seconds:
        requests = prepare_decisions_v13(state)
        answers = []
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

        previous_time = state['time']
        use_fixed_step = (clock_model == 'fixed_step'
                          or clock_model == 'hybrid' and _encounter_is_active(state))
        if use_fixed_step:
            fixed_patch, advance_patch = _fixed_step_context(
                step_seconds, horizon_seconds, scheduled_event_lateness,
                activity_lateness, other_deadline_lateness)
            with fixed_patch, advance_patch:
                state, boundary_events = evolve_moment_v13(state, answers)
            stepped_boundary_count += 1
        else:
            state, boundary_events = evolve_moment_v13(state, answers)
        boundary_count += 1
        events.extend(boundary_events)
        checkpoint_payload_bytes += _payload_size(state)
        event_payload_bytes += sum(_payload_size(event) for event in boundary_events)

        if boundary_count > MAX_EVALUATION_BOUNDARIES:
            raise RuntimeError(f'Timing evaluation exceeded {MAX_EVALUATION_BOUNDARIES} boundaries')
        if state['time'] == previous_time and not answers:
            raise RuntimeError(f'Event-driven clock made no progress at t={state["time"]} without decisions')

    return {'clock_model': clock_model, 'step_seconds': step_seconds,
            'horizon_seconds': horizon_seconds, 'simulated_seconds': state['time'],
            'boundary_count': boundary_count, 'decision_count': len(decisions),
            'decisions': decisions, 'events': events, 'outcomes': _outcomes(state),
            'wall_seconds': perf_counter() - started,
            'checkpoint_payload_bytes': checkpoint_payload_bytes,
            'event_payload_bytes': event_payload_bytes,
            'stepped_boundary_count': stepped_boundary_count,
            'scheduled_event_lateness_seconds': scheduled_event_lateness,
            'activity_lateness_seconds': activity_lateness,
            'other_deadline_lateness_seconds': other_deadline_lateness,
            'max_event_lateness_seconds': max(
                (item['lateness_seconds'] for item in scheduled_event_lateness), default=0)}
