"""Reconcile ordered engine door transitions with paired SQL connections."""

from world.codex import ScenarioEventName
from world.decision import DecisionError


def reconcile_connection_door_state(
    current_run,
    event_rows,
    result,
    locations_by_code,
    *,
    connection_model,
    door_identity,
    doorway_geometry,
):
    """Validate and persist connection state inside the caller's Run transaction."""
    connection_rows = list(current_run.connections.select_for_update().select_related(
        "origin", "destination",
    ))
    connections_by_direction = {
        (edge.origin.code, edge.destination.code): edge for edge in connection_rows
    }
    connection_states = {}
    for source in sorted(
            (row for row in event_rows if row.kind in (
                ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value,
                ScenarioEventName.CONNECTION_DOOR_SECURED.value,
                ScenarioEventName.CONNECTION_DOOR_REOPENED.value,
            )), key=lambda row: (row.simulation_time, row.sequence)):
        origin = source.payload.get("origin_code")
        destination = source.payload.get("destination_code")
        if not isinstance(origin, str) or not isinstance(destination, str) or origin == destination:
            raise DecisionError("invalid_connection_door_transition",
                                "A connection-door source must identify two distinct endpoints")
        forward = connections_by_direction.get((origin, destination))
        reverse = connections_by_direction.get((destination, origin))
        expected_door = door_identity(origin, destination)
        is_restaurant_event = source.kind in (
            ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
            ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value,
        )
        if is_restaurant_event and {origin, destination} != {"corridor-f0", "restaurant"}:
            raise DecisionError("invalid_restaurant_entrance_transition",
                                "Restaurant entrance events must identify the restaurant entrance")
        try:
            expected_geometry = doorway_geometry(
                locations_by_code[origin].map_geometry,
                locations_by_code[destination].map_geometry,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise DecisionError("invalid_connection_door_geometry",
                                "A connection-door transition requires static doorway geometry") from exc
        state_key = (origin, destination)
        reverse_key = (destination, origin)
        if state_key not in connection_states and forward is not None and reverse is not None:
            connection_states[state_key] = forward.is_locked
            connection_states[reverse_key] = reverse.is_locked
        target_locked = source.kind in (
            ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
            ScenarioEventName.CONNECTION_DOOR_SECURED.value,
        )
        expected_prior_locked = not target_locked
        if (source.run_id != current_run.pk
                or source.payload.get("door_id") != expected_door
                or forward is None or reverse is None
                or forward.run_id != current_run.pk or reverse.run_id != current_run.pk
                or forward.door != expected_geometry or reverse.door != expected_geometry
                or forward.door != reverse.door
                or connection_states.get(state_key) != expected_prior_locked
                or connection_states.get(reverse_key) != expected_prior_locked):
            raise DecisionError(
                ("invalid_restaurant_entrance_transition" if is_restaurant_event
                 else "invalid_connection_door_transition"),
                "The connection-door transition must match its same-run pair, static geometry and prior state",
            )
        connection_states[state_key] = target_locked
        connection_states[reverse_key] = target_locked
    for item in result.get("connections", []):
        direction = (item["origin"], item["destination"])
        reverse_direction = (item["destination"], item["origin"])
        if direction not in connection_states:
            continue
        edge = connections_by_direction.get(direction)
        reciprocal = connections_by_direction.get(reverse_direction)
        result_reciprocal = next((row for row in result.get("connections", [])
                                  if (row.get("origin"), row.get("destination"))
                                  == reverse_direction), None)
        if (edge is None or reciprocal is None or result_reciprocal is None
                or bool(item.get("is_locked")) != bool(result_reciprocal.get("is_locked"))
                or bool(item.get("is_locked")) != connection_states[direction]):
            raise DecisionError("invalid_connection_door_state",
                                "The persisted connection pair must match its validated source transitions")
        edge.is_locked = bool(item.get("is_locked"))
        reciprocal.is_locked = bool(item.get("is_locked"))
    connection_model.objects.bulk_update(connection_rows, ["is_locked"])
