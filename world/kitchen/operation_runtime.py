"""Kitchen-owned SimPy operation mechanics for a Run-owned runtime."""

from world.codex import (
    ActivityStageName,
    ActivityStatusName,
    MealPreparationStatusName,
    MealRequestStatusName,
    MealServiceEventName,
    StaffWorkName,
    StaffWorkStatusName,
)


class KitchenPreparationRuntime:
    """Kitchen preparation lifecycle operating on the Run's shared SimPy graph."""

    def __init__(self, *, environment, state, people, work_tasks, active,
                 meal_preparations, meal_requests, meal_ready_events,
                 scheduled_preparation_ids):
        self.environment = environment
        self.state = state
        self.people = people
        self.work_tasks = work_tasks
        self.active = active
        self.meal_preparations = meal_preparations
        self.meal_requests = meal_requests
        self.meal_ready_events = meal_ready_events
        self.scheduled_preparation_ids = scheduled_preparation_ids

    def start_cook_task_service(self, person, activity, staff_task):
        """Record service entry when this cook can work preparation for the task."""
        task_preparations = [item for item in self.meal_preparations
                             if item["task_id"] == staff_task["id"]
                             and item["status"] in (MealPreparationStatusName.PREPARING.value,
                                                     MealPreparationStatusName.PAUSED.value)]
        unassigned_preparations = [item for item in task_preparations
                                   if item.get("cook_person_id") is None]
        task_orders = [item for item in self.meal_requests.values()
                       if item.get("service_location_code") == staff_task["meal_service_location_id"]
                       and (staff_task.get("meal_service_window") is None
                            or (item.get("service_window") == staff_task.get("meal_service_window")
                                and item.get("occurrence_open_at")
                                == staff_task.get("meal_window_open_at")
                                and item.get("occurrence_close_at")
                                == staff_task.get("meal_window_close_at")))
                       and item["status"] == MealRequestStatusName.PENDING.value]
        should_start = (bool(unassigned_preparations)
                        or any(item["status"] == MealPreparationStatusName.PAUSED.value
                               for item in task_preparations)
                        or (not task_preparations and bool(task_orders)))
        if should_start:
            self.state["events"].append({
                "kind": MealServiceEventName.PREPARATION_STARTED.value, "time": self.environment.now,
                "person_id": person["id"], "task_id": staff_task["id"],
                "task_code": staff_task["template_code"],
                "activity_id": activity["id"],
                "location_id": activity["target_location_id"],
                "causal_event_sequence": staff_task.get("causal_event_sequence"),
            })
        return bool(task_preparations or task_orders)

    def register_active_preparation_timers(self, now):
        active_preparations = [item for item in self.meal_preparations
                               if item["status"] == MealPreparationStatusName.PREPARING.value]
        for preparation in sorted(active_preparations, key=lambda item: (
                (item["due_at"] if item.get("due_at") is not None
                 else now + item.get("remaining_seconds", 0)),
                item.get("sequence", 0), item["id"])):
            def prepare_order(item=preparation):
                remaining = item.get("remaining_seconds")
                if remaining is None:
                    remaining = max(0, item["due_at"] - now)
                item["remaining_seconds"] = remaining
                if item.get("due_at") is None:
                    item["due_at"] = now + remaining
                yield self.environment.timeout(remaining)

            self.environment.process(prepare_order())
            self.scheduled_preparation_ids.add(preparation["id"])

    def project_elapsed_time(self, elapsed):
        for preparation in self.meal_preparations:
            if preparation["status"] == MealPreparationStatusName.PREPARING.value:
                preparation["remaining_seconds"] = max(0, preparation["remaining_seconds"] - elapsed)

    def settle_due_preparations(self, at):
        due = sorted(
            (item for item in self.meal_preparations
             if item["status"] == MealPreparationStatusName.PREPARING.value
             and item.get("due_at") is not None and item["due_at"] <= at),
            key=lambda item: (item.get("sequence", 0), item["id"]),
        )
        for item in due:
            task = self.work_tasks.get(item["task_id"])
            cook = self.people.get(item.get("cook_person_id")) if item.get("cook_person_id") else None
            activity = next((candidate for candidate in self.active
                             if candidate.get("staff_task_id") == item["task_id"]
                             and candidate.get("person_id") == item.get("cook_person_id")
                             and candidate.get("status") == ActivityStatusName.RUNNING.value
                             and candidate.get("stage") == ActivityStageName.SERVICE.value
                             and task is not None
                             and candidate.get("target_location_id") == task.get("target_location_id")), None)
            attended = bool(
                cook is not None and task is not None
                and cook.get("location_id") == task.get("target_location_id")
                and task.get("owner_person_id") == cook["id"]
                and task.get("status") == StaffWorkStatusName.CLAIMED.value
                and activity is not None and item.get("slot_number") is not None
            )
            kind = (MealServiceEventName.ORDER_READY.value if attended
                    else MealServiceEventName.PREPARATION_BURNT.value)
            item["status"] = (MealPreparationStatusName.COMPLETE.value if attended
                              else MealPreparationStatusName.FAILED.value)
            item["remaining_seconds"] = 0
            item["completed_at"] = at if attended else None
            meal_request = self.meal_requests.get(str(item["activity_id"]))
            if attended:
                if meal_request is None:
                    raise ValueError("A meal preparation must identify its durable meal request")
                meal_request["status"] = MealRequestStatusName.READY.value
                ready_event = self.meal_ready_events.get(str(item["activity_id"]))
                if ready_event is not None and not ready_event.triggered:
                    ready_event.succeed()
            elif meal_request is not None:
                meal_request["status"] = MealRequestStatusName.PENDING.value
            self.state["events"].append({
                "kind": kind, "time": at,
                "preparation_id": item["id"], "task_id": item["task_id"],
                "request_id": item.get("request_id"), "scheduled_due_at": item.get("due_at"),
                "activity_id": item["activity_id"], "person_id": item["person_id"],
                "location_id": item["location_id"],
                "cook_person_id": item.get("cook_person_id"),
                "slot_number": item.get("slot_number"),
                "causal_event_sequence": item.get("causal_event_sequence"),
            })

    def reconcile_committed_projection(self, projection, visible_state, delivery_ledger):
        """Apply committed SQL facts to the paused in-memory kitchen projection."""
        env = self.environment
        internal_preparations = self.meal_preparations
        internal_requests = self.meal_requests
        ready_events = self.meal_ready_events
        scheduled_ids = self.scheduled_preparation_ids
        for fact in projection.preparations:
            fact_key = (projection.revision, fact.preparation_id)
            prior_fact = delivery_ledger.get(fact_key)
            if prior_fact is not None:
                if prior_fact != fact:
                    raise RuntimeError("Conflicting committed kitchen facts for one revision")
                continue

            activity_id = str(fact.activity_id)
            request = internal_requests.get(activity_id)
            if request is None:
                raise RuntimeError("Committed preparation has no retained meal request")
            if request.get("request_id") not in (None, fact.request_id):
                raise RuntimeError("Committed preparation conflicts with its retained request")
            if (request.get("status") != MealRequestStatusName.READY.value
                    and ready_events.get(activity_id) is None):
                raise RuntimeError("Committed preparation has no retained meal-ready event")

            item = next((candidate for candidate in internal_preparations
                         if candidate["id"] == fact.preparation_id), None)
            is_new = item is None
            if is_new:
                item = {"id": fact.preparation_id}
                internal_preparations.append(item)
            previous_due_at = item.get("due_at")
            if (not is_new and fact.preparation_id in scheduled_ids
                    and previous_due_at != fact.due_at):
                raise RuntimeError("A scheduled preparation changed its absolute due time")
            item.update({
                "sequence": fact.sequence,
                "task_id": fact.task_id,
                "request_id": fact.request_id,
                "activity_id": activity_id,
                "person_id": fact.person_id,
                "cook_person_id": fact.cook_person_id,
                "location_id": fact.location_id,
                "status": fact.status,
                "slot_number": fact.slot_number,
                "due_at": fact.due_at,
                "remaining_seconds": fact.remaining_seconds,
                "duration_seconds": fact.duration_seconds,
                "causal_event_sequence": fact.causal_event_sequence,
            })
            request.update({
                "request_id": fact.request_id,
                "preparation_id": fact.preparation_id,
                "status": fact.request_status,
            })

            self_item = next((candidate for candidate in visible_state.get("meal_preparations", [])
                              if candidate["id"] == fact.preparation_id), None)
            if self_item is None:
                self_item = {"id": fact.preparation_id}
                visible_state.setdefault("meal_preparations", []).append(self_item)
            self_item.update(item)
            visible_request = next((candidate for candidate in visible_state.get("meal_requests", [])
                                    if str(candidate.get("activity_id")) == activity_id), None)
            if visible_request is None:
                raise RuntimeError("Committed preparation has no visible retained request")
            visible_request.update(request)

            if is_new:
                def prepare_order(preparation=item):
                    remaining = max(0, preparation["due_at"] - env.now)
                    yield env.timeout(remaining)

                env.process(prepare_order())
                scheduled_ids.add(fact.preparation_id)
            delivery_ledger[fact_key] = fact
