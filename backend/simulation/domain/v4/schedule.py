"""Serializable, stable event scheduling for version-four runs."""

from copy import deepcopy


def schedule_event(state, time, kind, subject=None, payload=None):
    if not isinstance(time, int) or isinstance(time, bool) or time < state['time']:
        raise ValueError('Scheduled event time must be an integer at or after current game time')
    sequence = state.get('schedule_sequence', 0) + 1
    event = {'id': f'event-{sequence:012d}', 'time': time, 'kind': kind,
             'subject': subject, 'payload': deepcopy(payload or {})}
    state.setdefault('schedule', []).append(event)
    state['schedule_sequence'] = sequence
    return event


def _event_is_current(state, event):
    owner = event.get('payload', {}).get('activity_id')
    if owner is None:
        return True
    person = state.get('people', {}).get(event.get('subject'))
    activity = person.get('activity') if person else None
    activity = activity or {}
    return bool(person and activity.get('id') == owner
                and activity.get('status') not in ('cancelled', 'completed', 'arrived', 'interrupted', 'review_due')
                and (event.get('kind') != 'activity_end'
                     or event['time'] == activity.get('ends_at')))


def next_need_boundary_for_person(state, person):
    now = state['time']
    rates = state['configuration'].get(
        'need_rates_per_hour', {'hunger': 10, 'thirst': 15, 'fatigue': 5})
    boundaries = []
    thresholds = {need: [threshold] for need, threshold in
                  state['configuration'].get('urgent_need_thresholds', {}).items()}
    for need in ('hunger', 'thirst', 'fatigue', 'recreation'):
        fatal = state['configuration'].get(f'fatal_{need}')
        if fatal is not None:
            thresholds.setdefault(need, []).append(fatal)
    if (person.get('escaped') or person['health'] == 'dead'
            or person['infection']['status'] in ('turned', 'inactive')):
        return None
    elapsed = person.get('need_elapsed', 0)
    for need, levels in thresholds.items():
        if need not in rates or need not in person.get('needs', {}):
            continue
        current = person['needs'][need]
        for threshold in levels:
            if current < threshold:
                hours = (threshold - current + rates[need] - 1) // rates[need]
                boundaries.append(now + max(0, hours * 3600 - elapsed))
    return min(boundaries) if boundaries else None


def next_need_boundary(state):
    boundaries = [boundary for person in state.get('people', {}).values()
                  if (boundary := next_need_boundary_for_person(state, person)) is not None]
    return min(boundaries) if boundaries else None


def next_boundary(state):
    end = state['configuration']['duration_seconds']
    now = state['time']
    valid = [event['time'] for event in state.get('schedule', ())
             if event['time'] >= now and _event_is_current(state, event)]
    if state.get('version') in (13, 14):
        for task in state.get('work_tasks', {}).values():
            if task.get('status') == 'scheduled':
                valid.append(max(now, task.get('due_at', now)))
            elif task.get('status') == 'deferred' and task.get('review_at') is not None:
                valid.append(max(now, task['review_at']))
    if state.get('version') == 14:
        for request in state.get('guest_service_requests', {}).values():
            if (request.get('status') in ('at_reception', 'forwarded')
                    and isinstance(request.get('expires_at'), int)):
                valid.append(max(now, request['expires_at']))
            elif request.get('status') == 'deferred' and isinstance(request.get('review_at'), int):
                valid.append(max(now, request['review_at']))
    for person in state.get('people', {}).values():
        activity = person.get('activity') or {}
        if activity.get('ends_at', now) > now:
            valid.append(activity['ends_at'])
        elif person.get('next_decision_at', now) > now:
            valid.append(person['next_decision_at'])
    need_boundary = next_need_boundary(state)
    if need_boundary is not None:
        valid.append(need_boundary)
    return min([time for time in valid if now <= time] + [end])


def pop_due_events(state):
    due = [event for event in state.get('schedule', ()) if event['time'] <= state['time']]
    state['schedule'] = [event for event in state.get('schedule', ()) if event['time'] > state['time']]
    return sorted((event for event in due if _event_is_current(state, event)),
                  key=lambda event: (event['time'], event['id']))


def remove_events(state, subject, kinds):
    kinds = set(kinds)
    state['schedule'] = [event for event in state.get('schedule', ())
                         if not (event.get('subject') == subject and event.get('kind') in kinds)]
