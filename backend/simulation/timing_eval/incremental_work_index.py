"""Evaluator-only in-memory index updated from simulation boundary deltas."""

from collections import defaultdict
from time import perf_counter

from simulation.domain.v4.schedule import next_need_boundary_for_person
from simulation.timing_eval.work_queue import WorkQueue, _can_receive_decision


class IncrementalWorkIndex:
    """Maintain decision candidates and deadlines without rescanning all people."""

    def __init__(self, state):
        self.queue = WorkQueue.from_snapshot(state, include_needs=False)
        self.person_order = {person_id: index
                             for index, person_id in enumerate(state['people'])}
        self._keys_by_person = defaultdict(set)
        self.deferred_decision_ids = set()
        for key, item in self.queue._items.items():
            if item['person_id'] is not None:
                self._keys_by_person[item['person_id']].add(key)
        self.need_boundary_recomputations = 0
        self.stale_items_discarded = 0
        self.update_time_ms = 0.0
        self.candidate_time_ms = 0.0
        self.max_pending_items = len(self.queue._items)
        for person_id in state['people']:
            self._sync_person_need(state, person_id)

    def _schedule(self, key, time, phase, kind, person_id=None, payload=None):
        self._cancel(key)
        item = self.queue.schedule(key, time, phase, kind, person_id, payload)
        if person_id is not None:
            self._keys_by_person[person_id].add(key)
        return item

    def _cancel(self, key):
        item = self.queue._items.get(key)
        if item and item['person_id'] is not None:
            self._keys_by_person[item['person_id']].discard(key)
        self.queue.cancel(key)

    def _sync_person_need(self, state, person_id):
        key = f'need-threshold:{person_id}'
        self._cancel(key)
        person = state['people'].get(person_id)
        need_at = next_need_boundary_for_person(state, person) if person else None
        self.need_boundary_recomputations += 1
        if need_at is not None and need_at >= self.queue.now:
            self._schedule(key, need_at, 'need', 'need_threshold', person_id)

    def due_person_ids(self, now, state):
        started = perf_counter()
        self.queue.now = now
        decision_ids = set()
        while self.queue.next_time() is not None and self.queue.next_time() < now:
            stale = self.queue.pop_boundary()
            self.queue.now = now
            self.stale_items_discarded += len(stale['items'])
            for item in stale['items']:
                if item['kind'] in ('decision_deadline', 'decision_wakeup'):
                    if item['person_id'] is not None:
                        decision_ids.add(item['person_id'])
                elif item['kind'] == 'need_threshold' and item['person_id'] is not None:
                    self._sync_person_need(state, item['person_id'])
        items = []
        if self.queue.next_time() == now:
            items = self.queue.pop_boundary()['items']
        for item in items:
            if item['kind'] in ('decision_deadline', 'decision_wakeup'):
                if item['person_id'] is not None:
                    decision_ids.add(item['person_id'])
            elif item['kind'] == 'need_threshold' and item['person_id'] is not None:
                self._sync_person_need(state, item['person_id'])
        decision_ids.update(self.deferred_decision_ids)
        candidates = sorted(decision_ids,
                            key=lambda person_id: self.person_order.get(person_id, len(self.person_order)))
        self.candidate_time_ms += (perf_counter() - started) * 1000
        return candidates

    def record_preparation_result(self, candidate_ids, requests):
        prepared = {request['person_id'] for request in requests}
        self.deferred_decision_ids.difference_update(prepared)
        self.deferred_decision_ids.update(set(candidate_ids) - prepared)

    def _sync_person(self, state, person_id, decision_wakeups=()):
        self._sync_person_need(state, person_id)
        person = state['people'].get(person_id)
        prefixes = ('decision:', 'decision-deadline:', 'activity:')
        for key in tuple(self._keys_by_person.get(person_id, ())):
            item = self.queue._items.get(key)
            if item and (key.startswith(prefixes)
                         or item['kind'] == 'decision_wakeup'):
                self._cancel(key)
            elif not item:
                self._keys_by_person[person_id].discard(key)
        if not person:
            return

        activity = person.get('activity') or {}
        ends_at = activity.get('ends_at')
        active_future_activity = isinstance(ends_at, int) and ends_at > self.queue.now
        if active_future_activity:
            activity_id = activity.get('id') or person_id
            existing_event = any(
                (item := self.queue._items.get(key))
                and item['kind'] == 'activity_end'
                and item['payload'].get('activity_id') == activity_id
                for key in self._keys_by_person.get(person_id, ())
            )
            if not existing_event:
                self._schedule(f'activity:{person_id}:{activity_id}', ends_at, 'activity',
                               'activity_end', person_id, {'activity_id': activity_id})

        next_decision_at = person.get('next_decision_at', self.queue.now)
        if (isinstance(next_decision_at, int) and next_decision_at > self.queue.now
                and not active_future_activity):
            self._schedule(f'decision-deadline:{person_id}', next_decision_at,
                           'decision', 'decision_deadline', person_id)

        explicit_reasons = set()
        decision_key = f'decision:{self.queue.now}:{person_id}'
        for wakeup in decision_wakeups:
            reason = wakeup['reason']
            item = self.queue.enqueue_decision(
                person_id, reason, wakeup.get('source_event_id'))
            self._keys_by_person[person_id].add(item['key'])
            explicit_reasons.add(reason)
        for reason in person.get('decision_reasons', []):
            if reason not in explicit_reasons:
                item = self.queue.enqueue_decision(person_id, reason)
                self._keys_by_person[person_id].add(item['key'])
        for observation in person.get('pending_observations', []):
            if observation.get('decision_relevant') is False or observation.get('passive') is True:
                continue
            kind = observation.get('kind', 'new_observation')
            reason = ('urgent_need' if kind == 'urgent_need'
                      else 'announcement' if kind == 'announcement' else 'perceived_event')
            item = self.queue.enqueue_decision(person_id, reason, observation.get('event_id'))
            self._keys_by_person[person_id].add(item['key'])
        if (next_decision_at <= self.queue.now and _can_receive_decision(person, self.queue.now)
                and decision_key not in self.queue._items):
            item = self.queue.enqueue_decision(person_id, 'decision_deadline')
            self._keys_by_person[person_id].add(item['key'])

    def _sync_task(self, state, task_id):
        due_key = f'task-due:{task_id}'
        review_key = f'task-review:{task_id}'
        self._cancel(due_key)
        self._cancel(review_key)
        task = state.get('work_tasks', {}).get(task_id)
        if not task:
            return
        due_at = task.get('due_at')
        if task.get('status') == 'scheduled' and isinstance(due_at, int):
            phase = 'task' if due_at <= self.queue.now else 'post_world'
            self._schedule(due_key, max(self.queue.now, due_at), phase,
                           'work_task_due', task.get('owner_id'), {'task_id': task_id})
        elif task.get('status') == 'deferred' and isinstance(task.get('review_at'), int):
            review_at = task['review_at']
            phase = 'task' if review_at <= self.queue.now else 'post_world'
            self._schedule(review_key, max(self.queue.now, review_at), phase,
                           'work_task_review', task.get('owner_id'), {'task_id': task_id})

    def update_after_boundary(self, state, delta):
        started = perf_counter()
        self.queue.now = state['time']

        for change in delta['schedule_changes']:
            event_id = change['event_id']
            key = f'event:{event_id}'
            self._cancel(key)
            if change['operation'] == 'cancelled':
                continue
            event = change['event']
            phase = 'activity' if event.get('kind') == 'activity_end' else 'world'
            self._schedule(key, event['time'], phase, event['kind'],
                           event.get('subject'), event.get('payload'))

        for task_change in delta['task_changes']:
            self._sync_task(state, task_change['task_id'])
        decision_wakeups = delta['decision_wakeups']
        touched_people = set(delta['touched_people']) | set(decision_wakeups)
        for person_id in sorted(touched_people,
                                key=lambda item: self.person_order.get(item, len(self.person_order))):
            self._sync_person(state, person_id, decision_wakeups.get(person_id, ()))
            person = state['people'].get(person_id)
            if not person or not _can_receive_decision(person, self.queue.now):
                self.deferred_decision_ids.discard(person_id)

        self.max_pending_items = max(self.max_pending_items, len(self.queue._items))
        self.update_time_ms += (perf_counter() - started) * 1000

    def next_time(self):
        return self.queue.next_time()
