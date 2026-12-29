"""Run-scoped route finding over directed, currently unlocked connections."""

from heapq import heappop, heappush

from world.models import Run


def shortest_route(
        run: Run, origin_id: int, target_id: int,
) -> tuple[list[str] | None, int | None]:
    """Return the existing deterministic shortest path, or ``(None, None)``."""
    graph = _open_route_graph(run)
    frontier = [(0, (origin_id,), origin_id)]
    best = {origin_id: (0, (origin_id,))}
    while frontier:
        distance, path, location_id = heappop(frontier)
        if best.get(location_id) != (distance, path):
            continue
        if location_id == target_id:
            codes = dict(run.locations.filter(pk__in=path).values_list("id", "code"))
            return [codes[item] for item in path], distance
        for destination, seconds in graph.get(location_id, ()):
            candidate = (distance + seconds, path + (destination,))
            if candidate < best.get(destination, (float("inf"), ())):
                best[destination] = candidate
                heappush(frontier, (candidate[0], candidate[1], destination))
    return None, None


def reachable_distances(run: Run, origin_id: int) -> dict[int, int]:
    """Return shortest travel seconds to locations reachable from ``origin_id``."""
    graph = _open_route_graph(run)
    distances = {origin_id: 0}
    frontier = [(0, origin_id)]
    while frontier:
        distance, location_id = heappop(frontier)
        if distance != distances[location_id]:
            continue
        for destination_id, seconds in graph.get(location_id, ()):
            candidate = distance + seconds
            if candidate < distances.get(destination_id, float("inf")):
                distances[destination_id] = candidate
                heappush(frontier, (candidate, destination_id))
    return distances


def _open_route_graph(run: Run) -> dict[int, list[tuple[int, int]]]:
    graph: dict[int, list[tuple[int, int]]] = {}
    for origin_id, destination_id, seconds in run.connections.filter(
            is_locked=False,
    ).values_list("origin_id", "destination_id", "travel_seconds"):
        graph.setdefault(origin_id, []).append((destination_id, seconds))
    return graph
