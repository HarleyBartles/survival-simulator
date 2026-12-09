"""Deterministic, evaluator-only index of future simulation work."""

import heapq
from copy import deepcopy
from time import perf_counter

from simulation.domain.v4.schedule import _event_is_current, next_need_boundary
from simulation.domain.v4.schedule import next_boundary
from simulation.domain.v4.scheduler import eligible_options_v4
from simulation.domain.v13.intentions import available_decisions_v13


_PHASE_ORDER = {'task': 0, 'need': 1, 'activity': 2, 'world': 3,
                'post_world': 4, 'observation': 5, 'decision': 6}


class WorkQueue:
    """In-memory work index rebuilt from a canonical simulation snapshot."""

    def __init__(self, now=0):
        if not isinstance(now, int) or isinstance(now, bool) or now < 0:
            raise ValueError('Queue time must be a non-negative integer')
        self.now = now
        self._heap = []
        self._items = {}
        self._generations = {}
        self._sequence = 0

    @classmethod
    def from_snapshot(cls, state, *, include_needs=True):
        queue = cls(state['time'])
        scheduled_activity_ids = set()
        events = sorted((event for event in state.get('schedule', [])
                         if event.get('time', -1) >= queue.now
                         and _event_is_current(state, event)),
                        key=lambda event: (event['time'], event['id']))
        for event in events:
            payload = event.get('payload') or {}
            activity_id = payload.get('activity_id')
            if event.get('kind') == 'activity_end' and activity_id:
                scheduled_activity_ids.add(activity_id)
            phase = 'activity' if event.get('kind') == 'activity_end' else 'world'
            queue.schedule(
                f"event:{event['id']}", event['time'], phase, event['kind'],
                event.get('subject'), payload,
            )

        for person_id, person in sorted(state.get('people', {}).items()):
            activity = person.get('activity') or {}
            ends_at = activity.get('ends_at')
            if (isinstance(ends_at, int) and not isinstance(ends_at, bool)
                    and ends_at > queue.now and activity.get('id') not in scheduled_activity_ids):
                activity_id = activity.get('id') or person_id
                queue.schedule(f'activity:{person_id}:{activity_id}', ends_at, 'activity',
                               'activity_end', person_id, {'activity_id': activity_id})
            next_decision_at = person.get('next_decision_at', queue.now)
            if (isinstance(next_decision_at, int) and not isinstance(next_decision_at, bool)
                    and next_decision_at > queue.now
                    and not (activity and isinstance(ends_at, int) and ends_at > queue.now)):
                queue.schedule(f'decision-deadline:{person_id}', next_decision_at, 'decision',
                               'decision_deadline', person_id)

            for reason in person.get('decision_reasons', []):
                queue.enqueue_decision(person_id, reason)
            for observation in person.get('pending_observations', []):
                if observation.get('decision_relevant') is False or observation.get('passive') is True:
                    continue
                kind = observation.get('kind', 'new_observation')
                reason = ('urgent_need' if kind == 'urgent_need'
                          else 'announcement' if kind == 'announcement'
                          else 'perceived_event')
                queue.enqueue_decision(person_id, reason, observation.get('event_id'))
            if next_decision_at <= queue.now and _can_receive_decision(person, queue.now):
                queue.enqueue_decision(person_id, 'decision_deadline')

        for task_id, task in sorted(state.get('work_tasks', {}).items()):
            due_at = task.get('due_at')
            if task.get('status') == 'scheduled' and isinstance(due_at, int) and not isinstance(due_at, bool):
                phase = 'task' if due_at <= queue.now else 'post_world'
                queue.schedule(f'task-due:{task_id}', max(queue.now, due_at), phase,
                               'work_task_due', task.get('owner_id'), {'task_id': task_id})
            elif (task.get('status') == 'deferred' and isinstance(task.get('review_at'), int)
                  and not isinstance(task.get('review_at'), bool)):
                phase = 'task' if task['review_at'] <= queue.now else 'post_world'
                queue.schedule(f'task-review:{task_id}', max(queue.now, task['review_at']),
                               phase, 'work_task_review', task.get('owner_id'),
                               {'task_id': task_id})

        if include_needs:
            need_at = next_need_boundary(state)
            if need_at is not None and need_at >= queue.now:
                queue.schedule('needs:next-threshold', need_at, 'need', 'need_threshold')
        end = state.get('configuration', {}).get('duration_seconds')
        if isinstance(end, int) and not isinstance(end, bool) and end >= queue.now:
            queue.schedule('scenario:end', end, 'world', 'scenario_end')
        return queue

    def schedule(self, key, time, phase, kind, person_id=None, payload=None):
        if not isinstance(key, str) or not key:
            raise ValueError('Work key must be a non-empty string')
        if not isinstance(time, int) or isinstance(time, bool) or time < self.now:
            raise ValueError('Work time must be an integer at or after queue time')
        if phase not in _PHASE_ORDER:
            raise ValueError(f'Unknown work phase: {phase}')
        if not isinstance(kind, str) or not kind:
            raise ValueError('Work kind must be a non-empty string')
        generation = self._generations.get(key, 0) + 1
        self._generations[key] = generation
        self._sequence += 1
        item = {'key': key, 'time': time, 'phase': phase, 'kind': kind,
                'person_id': person_id, 'payload': deepcopy(payload or {}),
                'generation': generation, 'sequence': self._sequence}
        self._items[key] = item
        heapq.heappush(self._heap, (time, _PHASE_ORDER[phase], key, generation,
                                    self._sequence))
        return deepcopy(item)

    def enqueue_decision(self, person_id, reason, source_event_id=None):
        if not isinstance(person_id, str) or not person_id:
            raise ValueError('Decision work requires a person ID')
        if not isinstance(reason, str) or not reason:
            raise ValueError('Decision work requires a reason')
        key = f'decision:{self.now}:{person_id}'
        existing = self._items.get(key)
        if existing:
            provenance = {'reason': reason, 'source_event_id': source_event_id}
            reason_sources = existing['payload']['reason_sources']
            if provenance not in reason_sources:
                reason_sources.append(provenance)
            return deepcopy(existing)
        return self.schedule(key, self.now, 'decision', 'decision_wakeup', person_id,
                             {'reason_sources': [{'reason': reason,
                                                  'source_event_id': source_event_id}]})

    def cancel(self, key):
        self._items.pop(key, None)
        self._generations[key] = self._generations.get(key, 0) + 1

    def _discard_stale_heap_heads(self):
        while self._heap:
            _, _, key, generation, _ = self._heap[0]
            current = self._items.get(key)
            if current and current['generation'] == generation:
                break
            heapq.heappop(self._heap)

    def next_time(self):
        self._discard_stale_heap_heads()
        return self._heap[0][0] if self._heap else None

    def pop_boundary(self):
        """Return due items in deterministic phase/key order for discovery only.

        Same-phase ordering is an index order, not a promise to reproduce the
        simulation engine's event-resolution or random contention order.
        """
        boundary_time = self.next_time()
        if boundary_time is None:
            return None
        items = []
        while self._heap and self._heap[0][0] == boundary_time:
            _, _, key, generation, _ = heapq.heappop(self._heap)
            item = self._items.get(key)
            if not item or item['generation'] != generation:
                continue
            self._items.pop(key)
            items.append(item)
        self.now = boundary_time
        items.sort(key=lambda item: (_PHASE_ORDER[item['phase']], item['key']))
        return {'time': boundary_time, 'items': deepcopy(items)}

    def pending_items(self):
        return deepcopy(sorted(self._items.values(),
                               key=lambda item: (item['time'], _PHASE_ORDER[item['phase']],
                                                 item['key'])))


def _can_receive_decision(person, now):
    if (person.get('escaped') or person.get('health') == 'dead'
            or person.get('infection', {}).get('status') in ('turned', 'inactive')):
        return False
    activity = person.get('activity') or {}
    if activity.get('status') == 'travelling' and not person.get('pending_observations'):
        return False
    if (activity.get('kind') in ('wait', 'rest') and activity.get('ends_at', 0) > now
            and not person.get('pending_observations')):
        return False
    return True


def compare_queue_with_scan(state, requests, *, discovered_queue=None, queue_build_ms=0):
    """Compare pre-scan queue candidates with scan readiness and scheduled time."""
    started = perf_counter()
    queue = discovered_queue or WorkQueue.from_snapshot(state)
    build_ms = queue_build_ms
    pending = queue.pending_items()
    filter_started = perf_counter()
    candidate_ids = sorted({item['person_id'] for item in pending
                            if item['kind'] == 'decision_wakeup' and item['time'] == state['time']})
    eligible_ids = []
    for person_id in candidate_ids:
        options = eligible_options_v4(state, person_id, options_for=available_decisions_v13)
        if options is not None:
            eligible_ids.append(person_id)
    candidate_filter_ms = (perf_counter() - filter_started) * 1000
    scan_ids = sorted({request['person_id'] for request in requests})
    boundary_check_started = perf_counter()
    queue_boundary = min((item['time'] for item in pending
                          if item['kind'] != 'decision_wakeup'), default=None)
    scan_boundary = next_boundary(state)
    boundary_check_ms = (perf_counter() - boundary_check_started) * 1000
    coalesced_reasons = sum(max(0, len({source['reason'] for source in
                                        item['payload'].get('reason_sources', [])}) - 1)
                            for item in pending if item['kind'] == 'decision_wakeup')
    comparison_ms = (perf_counter() - started) * 1000
    return {
        'queue_rebuild_ms': build_ms,
        'queue_candidate_filter_ms': candidate_filter_ms,
        'next_boundary_comparison_ms': boundary_check_ms,
        'queue_comparison_ms': comparison_ms,
        'queue_diagnostic_total_ms': build_ms + comparison_ms,
        'queue_item_count': len(pending),
        'queue_due_work_count': sum(item['time'] == state['time'] for item in pending),
        'queue_decision_candidate_count': len(candidate_ids),
        'coalesced_decision_reason_count': coalesced_reasons,
        'queue_due_people': eligible_ids,
        'scan_due_people': scan_ids,
        'decision_readiness_matches': eligible_ids == scan_ids,
        'queue_next_scheduled_boundary': queue_boundary,
        'scan_next_scheduled_boundary': scan_boundary,
        'scheduled_boundary_matches': queue_boundary == scan_boundary,
    }
