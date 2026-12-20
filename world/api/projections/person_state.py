"""Pure projections over normalized person history events."""

from world.codex import ActivityEventName, PersonHistoryEventName


def reduce_person_state_events(events):
    """Reduce only normalized source events; never consult current Person/Activity rows."""
    location = {"state": "unknown", "value": None}
    activity = {"state": "unknown", "value": None}
    initialized = False
    active_activity_id = None
    terminal_activity_ids = set()
    paused_activities = {}

    for event in events:
        payload = event.payload or {}
        if event.kind == PersonHistoryEventName.INITIALIZED.value:
            if initialized or event.person_id is None or event.location is None:
                return None, None, "invalid_or_duplicate_baseline"
            if payload.get("activity_state") != "none":
                return None, None, "unsupported_baseline_activity"
            initialized = True
            location = {"state": "at_location", "value": event.location.code}
            activity = {"state": "none", "value": None}
            continue

        if not initialized:
            return None, None, "missing_baseline"

        if event.kind == PersonHistoryEventName.DEPARTED.value:
            origin = payload.get("from_location_code")
            destination = payload.get("to_location_code")
            if (location["state"] != "at_location" or not origin or not destination
                    or origin != location["value"] or event.location is None
                    or event.location.code != origin):
                return None, None, "invalid_departure"
            location = {"state": "in_transit", "value": {"from": origin, "to": destination}}
            continue

        if event.kind == PersonHistoryEventName.ARRIVED.value:
            destination = event.location.code if event.location is not None else None
            expected_destination = (location["value"].get("to")
                                    if location["state"] == "in_transit" else None)
            if not destination or destination != expected_destination:
                return None, None, "invalid_arrival"
            location = {"state": "at_location", "value": destination}
            continue

        if event.kind == ActivityEventName.INTERRUPTED.value:
            if event.person_id is None or event.activity_pk is None:
                return None, None, "missing_interrupted_activity_identity"
            if active_activity_id == event.activity_pk:
                current = activity["value"]
                paused_activities[event.activity_pk] = {**current, "status": "interrupted"}
                active_activity_id = None
                activity = {"state": "none", "value": None}
                if location["state"] == "in_transit":
                    location = {"state": "unknown", "value": None}
            elif not (active_activity_id is None and event.activity_pk in paused_activities):
                return None, None, "interrupted_activity_identity_mismatch"
            continue

        if event.kind in {ActivityEventName.COMPLETED.value,
                          ActivityEventName.FAILED.value,
                          ActivityEventName.CANCELLED.value}:
            if event.person_id is None or event.activity_pk is None:
                return None, None, "missing_terminal_activity_identity"
            if active_activity_id == event.activity_pk:
                active_activity_id = None
                terminal_activity_ids.add(event.activity_pk)
                activity = {"state": "none", "value": None}
                if location["state"] == "in_transit":
                    location = {"state": "unknown", "value": None}
            elif event.activity_pk in paused_activities:
                del paused_activities[event.activity_pk]
                terminal_activity_ids.add(event.activity_pk)
            elif event.activity_pk not in terminal_activity_ids:
                return None, None, "terminal_activity_identity_mismatch"
            continue

        if event.kind not in {
                ActivityEventName.STARTED.value,
                ActivityEventName.RESUMED.value,
                ActivityEventName.STATE_CHANGED.value,
        }:
            continue

        if event.person_id is None or event.activity_pk is None:
            return None, None, "missing_activity_identity"
        if event.kind == ActivityEventName.STARTED.value:
            if active_activity_id is not None:
                return None, None, "overlapping_activity_starts"
            code = payload.get("activity_code")
            status = payload.get("to_status")
            if not code or not status:
                return None, None, "incomplete_activity_start"
            active_activity_id = event.activity_pk
            terminal_activity_ids.discard(event.activity_pk)
            activity = {"state": "active", "value": {
                "id": event.activity_pk,
                "kind": payload.get("activity_kind"),
                "code": code,
                "status": status,
                "stage": payload.get("to_stage"),
                "wait_reason": payload.get("to_wait_reason", ""),
            }}
            continue

        current = activity.get("value") if activity.get("state") == "active" else None
        is_resuming_paused = (
            current is None and event.kind == ActivityEventName.RESUMED.value
            and event.activity_pk in paused_activities
            and payload.get("from_status") == paused_activities[event.activity_pk].get("status")
        )
        if is_resuming_paused:
            current = paused_activities.pop(event.activity_pk)
        elif (current is None or active_activity_id != event.activity_pk
              or payload.get("from_status") != current.get("status")):
            return None, None, "activity_transition_identity_or_status_mismatch"
        next_status = payload.get("to_status")
        if not next_status:
            return None, None, "incomplete_activity_transition"
        next_state = {
            "id": event.activity_pk,
            "kind": payload.get("activity_kind", current.get("kind")),
            "code": payload.get("activity_code", current.get("code")),
            "status": next_status,
            "stage": payload.get("to_stage", current.get("stage")),
            "wait_reason": payload.get("to_wait_reason", current.get("wait_reason", "")),
        }
        if next_status == "interrupted":
            paused_activities[event.activity_pk] = {**next_state}
            active_activity_id = None
            terminal_activity_ids.discard(event.activity_pk)
            activity = {"state": "none", "value": None}
            if location["state"] == "in_transit":
                location = {"state": "unknown", "value": None}
        elif next_status in {"complete", "failed", "cancelled"}:
            active_activity_id = None
            terminal_activity_ids.add(event.activity_pk)
            paused_activities.pop(event.activity_pk, None)
            activity = {"state": "none", "value": None}
            if location["state"] == "in_transit":
                location = {"state": "unknown", "value": None}
        else:
            active_activity_id = event.activity_pk
            activity = {"state": "active", "value": next_state}

    if not initialized:
        return None, None, "missing_baseline"
    return location, activity, None
