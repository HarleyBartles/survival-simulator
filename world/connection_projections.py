"""Connection identity and current-state snapshot projections."""

from world.codex import ScenarioEventName


def _connection_door_identity(origin_code, destination_code):
    if {origin_code, destination_code} == {"corridor-f0", "restaurant"}:
        return "restaurant-entrance:corridor-f0:restaurant"
    return f"connection-door:{min(origin_code, destination_code)}:{max(origin_code, destination_code)}"


def _connection_lock_source_map(run, door_ids):
    if not door_ids:
        return {}
    latest = {}
    for event in run.events.filter(
            kind__in=(ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                      ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value,
                      ScenarioEventName.CONNECTION_DOOR_SECURED.value,
                      ScenarioEventName.CONNECTION_DOOR_REOPENED.value),
            payload__door_id__in=door_ids).order_by("simulation_time", "sequence"):
        door_id = event.payload.get("door_id")
        if event.kind in (ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                          ScenarioEventName.CONNECTION_DOOR_SECURED.value):
            latest[door_id] = (event.sequence, event.payload.get("event_key"))
        else:
            latest.pop(door_id, None)
    return latest


def _connection_state_snapshot(run):
    edges = list(run.connections.select_related("origin", "destination").order_by("id"))
    door_ids = {
        _connection_door_identity(edge.origin.code, edge.destination.code)
        for edge in edges if edge.is_locked and edge.door
    }
    lock_sources = _connection_lock_source_map(run, door_ids)
    return [{
        "origin": edge.origin.code,
        "destination": edge.destination.code,
        "travel_seconds": edge.travel_seconds,
        "door": edge.door,
        "is_locked": edge.is_locked,
        "lock_source_sequence": lock_sources.get(
            _connection_door_identity(edge.origin.code, edge.destination.code), (None, None))[0],
        "lock_source_event_key": lock_sources.get(
            _connection_door_identity(edge.origin.code, edge.destination.code), (None, None))[1],
    } for edge in edges]
