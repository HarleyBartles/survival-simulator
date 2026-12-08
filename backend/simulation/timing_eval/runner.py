"""In-memory timing evaluation against the current event-driven v13 engine."""

import json
from copy import deepcopy
from time import perf_counter
from types import SimpleNamespace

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


def run_scenario(initial_state, *, clock_model, step_seconds, decision_policy, horizon_seconds):
    if clock_model != 'event_driven' or step_seconds is not None:
        raise ValueError('Task 1 implements only the event-driven baseline')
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
            'event_payload_bytes': event_payload_bytes}
