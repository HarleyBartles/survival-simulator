"""Ephemeral sidecar for work made due by one simulation boundary."""

from copy import deepcopy


class BoundaryWorkDelta:
    """Record changed people and person-scoped observation work, not world state."""

    def __init__(self):
        self.touched_people = set()
        self.decision_wakeups = {}
        self.passive_observations = []
        self.schedule_changes = []
        self.task_changes = []

    def record_decision_wakeup(self, person_id, reason, source_event_id):
        self.touched_people.add(person_id)
        sources = self.decision_wakeups.setdefault(person_id, [])
        source = {'reason': reason, 'source_event_id': source_event_id}
        if source not in sources:
            sources.append(source)

    def record_person_changed(self, person_id):
        self.touched_people.add(person_id)

    def record_task_change(self, task_id, source_event_id, event_kind):
        change = {'task_id': task_id, 'source_event_id': source_event_id,
                  'event_kind': event_kind}
        if change not in self.task_changes:
            self.task_changes.append(change)

    def record_passive_observation(self, person_id, source_event_id):
        self.touched_people.add(person_id)
        observation = {'person_id': person_id, 'source_event_id': source_event_id}
        if observation not in self.passive_observations:
            self.passive_observations.append(observation)

    def record_schedule_changes(self, before, after):
        previous_by_id = {event['id']: event for event in before}
        current_by_id = {event['id']: event for event in after}
        changes = []

        for event_id in sorted(previous_by_id.keys() - current_by_id.keys()):
            changes.append({'operation': 'cancelled', 'event_id': event_id,
                            'event': deepcopy(previous_by_id[event_id])})
        for event_id in sorted(current_by_id.keys() - previous_by_id.keys()):
            changes.append({'operation': 'added', 'event_id': event_id,
                            'event': deepcopy(current_by_id[event_id])})
        for event_id in sorted(previous_by_id.keys() & current_by_id.keys()):
            previous = previous_by_id[event_id]
            current = current_by_id[event_id]
            if previous != current:
                changes.append({'operation': 'rescheduled', 'event_id': event_id,
                                'previous': deepcopy(previous), 'event': deepcopy(current)})
        self.schedule_changes.extend(changes)

    def as_dict(self):
        return {'touched_people': sorted(self.touched_people),
                'decision_wakeups': deepcopy(self.decision_wakeups),
                'passive_observations': deepcopy(self.passive_observations),
                'schedule_changes': deepcopy(self.schedule_changes),
                'task_changes': deepcopy(self.task_changes)}
