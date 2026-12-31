"""Shared route validation for durable staff travel to accepted work."""

from world.v3.routing import shortest_route


def saved_work_route_is_current(run, origin_id: int, target_id: int, *,
                                saved_route: list[str], started_at: int,
                                arrival_at: int) -> bool:
    """Require the open deterministic route and its duration to match acceptance."""
    route, travel_seconds = shortest_route(run, origin_id, target_id)
    return (route is not None and route == saved_route
            and travel_seconds == arrival_at - started_at)
