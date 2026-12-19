"""Pure stable ordering for events produced at one simulation time."""

from collections import defaultdict
from heapq import heapify, heappop, heappush


def stable_same_time_event_order(events, destination_arrival_priorities):
    """Keep actor order while applying each destination's meaningful arrival order."""
    outgoing = [set() for _ in events]
    incoming = [0 for _ in events]

    def add_order(before, after):
        if before != after and after not in outgoing[before]:
            outgoing[before].add(after)
            incoming[after] += 1

    actor_events = defaultdict(list)
    for index, event in enumerate(events):
        actors = set(event.get("actor_ids", []))
        if event.get("person_id") is not None:
            actors.add(event["person_id"])
        for actor in actors:
            actor_events[actor].append(index)
    for indices in actor_events.values():
        for before, after in zip(indices, indices[1:]):
            add_order(before, after)

    for indices in destination_arrival_priorities:
        for before, after in zip(indices, indices[1:]):
            add_order(before, after)

    ready = [index for index, degree in enumerate(incoming) if degree == 0]
    heapify(ready)
    ordered_indices = []
    while ready:
        current = heappop(ready)
        ordered_indices.append(current)
        for following in outgoing[current]:
            incoming[following] -= 1
            if incoming[following] == 0:
                heappush(ready, following)
    if len(ordered_indices) != len(events):
        raise RuntimeError("Same-time actor and destination ordering constraints conflict")
    return ordered_indices
