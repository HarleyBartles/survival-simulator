"""Pure person movement route-selection mechanics."""

import heapq


def route_between(graph, origin_id, destination_id):
    if origin_id == destination_id:
        return []
    costs = {origin_id: 0}
    previous = {}
    queue = [(0, origin_id)]
    while queue:
        cost, current = heapq.heappop(queue)
        if cost != costs[current]:
            continue
        if current == destination_id:
            break
        for neighbor, seconds in graph.get(current, []):
            candidate = cost + seconds
            if candidate < costs.get(neighbor, float("inf")):
                costs[neighbor] = candidate
                previous[neighbor] = (current, seconds)
                heapq.heappush(queue, (candidate, neighbor))
    if destination_id not in previous:
        return None
    path = []
    current = destination_id
    while current != origin_id:
        parent, seconds = previous[current]
        path.append({"to": current, "seconds": seconds})
        current = parent
    return list(reversed(path))
