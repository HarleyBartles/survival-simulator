"""Coordinate stable admission of same-time travelers to personal bedrooms."""


def _travel_reaches_destination_at_time(activity, batch_time, destination_id):
    if (activity["status"] not in ("running", "waiting_resource")
            or activity.get("stage") != "travel"
            or activity.get("_stage_due_at") != batch_time):
        return False
    route = activity.get("route", [])
    index = activity.get("route_index", 0)
    for route_position in range(index, len(route)):
        segment = route[route_position]
        if route_position > index and segment.get("seconds") != 0:
            return False
        segment_destination = segment.get("to") or segment.get("destination")
        if segment_destination == destination_id:
            return True
    return False


class BedroomAdmissionCoordinator:
    """Order same-boundary room admissions on the caller-owned SimPy stream."""

    def __init__(self, env, people, active, personal_room_occupants,
                 events, on_capacity_failure):
        self._env = env
        self._people = people
        self._active = active
        self._personal_room_occupants = personal_room_occupants
        self._events = events
        self._on_capacity_failure = on_capacity_failure
        self._batches = {}

    def queue_bedroom_admission(self, person, activity, location):
        batch_time = self._env.now
        batch_key = (batch_time, location["id"])
        batch = self._batches.get(batch_key)
        if batch is None:
            batch = {"candidates": []}
            self._batches[batch_key] = batch
            self._env.process(self._resolve_batch(batch_key, batch))
        candidate = {"person": person, "activity": activity, "location": location,
                     "admitted": None, "resolved": False, "done": self._env.event()}
        batch["candidates"].append(candidate)
        yield candidate["done"]
        return candidate["admitted"]

    def _resolve_batch(self, batch_key, batch):
        batch_time, room_id = batch_key
        last_wait_signature = None
        unchanged_waits = 0
        while True:
            yield self._env.timeout(0)
            queued = [item for item in batch["candidates"] if not item["resolved"]]
            batch_activity_ids = {item["activity"]["id"] for item in batch["candidates"]}
            pending_travel = [
                activity
                for activity in self._active
                if activity["id"] not in batch_activity_ids
                and activity["status"] in ("running", "waiting_resource")
                and _travel_reaches_destination_at_time(activity, batch_time, room_id)
            ]
            pending_keys = [(activity["person_id"], str(activity["id"]))
                            for activity in pending_travel]
            first_pending_key = min(pending_keys, default=None)
            eligible = [item for item in queued
                        if first_pending_key is None
                        or (item["person"]["id"], str(item["activity"]["id"]))
                        < first_pending_key]
            if not eligible:
                if not queued:
                    # A higher-key traveler may reach this room later, but no
                    # queued decision depends on it now. Retire this resolver;
                    # that traveler will start a fresh batch when it arrives.
                    self._batches.pop(batch_key, None)
                    return
                signature = (
                    tuple(sorted((item["person"]["id"], str(item["activity"]["id"]))
                                 for item in queued)),
                    tuple(sorted((activity["person_id"], str(activity["id"]),
                                  activity.get("route_index"), activity.get("status"),
                                  activity.get("stage"), activity.get("_stage_due_at"),
                                  self._people[activity["person_id"]].get("location_id"))
                                 for activity in pending_travel)),
                    len(self._events),
                )
                if signature == last_wait_signature:
                    unchanged_waits += 1
                else:
                    unchanged_waits = 0
                    last_wait_signature = signature
                if unchanged_waits >= max(8, len(self._active) * 2):
                    raise RuntimeError(
                        "Bedroom admission stalled while waiting for a lower-priority same-time traveler"
                    )
                continue
            last_wait_signature = None
            unchanged_waits = 0
            for candidate in sorted(eligible, key=lambda item: (
                    item["person"]["id"], str(item["activity"]["id"]))):
                person = candidate["person"]
                activity = candidate["activity"]
                location = candidate["location"]
                occupants = self._personal_room_occupants[location["id"]]
                if len(occupants) >= location["occupant_capacity"]:
                    self._on_capacity_failure(person, activity, location, batch_time)
                    candidate["admitted"] = False
                else:
                    occupants.add(person["id"])
                    candidate["admitted"] = True
                candidate["resolved"] = True
                candidate["done"].succeed()
