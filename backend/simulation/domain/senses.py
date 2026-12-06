"""Propagate sound and light over the hotel graph with attenuation."""

from heapq import heappop, heappush


def perceived_signals(state, listener):
    # A room graph is small; Dijkstra produces the least attenuated path.
    distances = {listener: 0}
    frontier = [(0, listener)]
    while frontier:
        cost, location = heappop(frontier)
        if cost != distances[location]:
            continue
        for edge in state['connections']:
            if edge['from'] != location:
                continue
            door = state['doors'].get(edge['door'])
            attenuation = 1 + (4 if door and not door.get('open', False) else 0)
            new_cost = cost + attenuation
            if new_cost < distances.get(edge['to'], float('inf')):
                distances[edge['to']] = new_cost
                heappush(frontier, (new_cost, edge['to']))
    signals = {}
    for location, cost in distances.items():
        source = state['locations'][location]
        occupants = sum(1 for person in state['people'].values()
                        if person['location'] == location and not person.get('escaped') and not person.get('hidden')
                        and person['infection']['status'] not in ('turned', 'inactive')
                        and person['health'] != 'dead')
        electric_light = source.get('light', 0) if state['resources']['power'] else 0
        signals[location] = {'sound': max(0, source.get('noise', 0) + occupants - cost),
                             'light': max(0, electric_light - cost)}
    return signals


def accessible_first_step(state, origin, destination):
    """Find the shortest walk through open connections; a zombie cannot open doors."""
    frontier = [(origin, None)]
    visited = {origin}
    while frontier:
        current, first = frontier.pop(0)
        if current == destination:
            return first
        for edge in state['connections']:
            if edge['from'] != current or edge['to'] in visited:
                continue
            door = state['doors'].get(edge['door'])
            if door and (not door.get('open', False) or door.get('barricaded', False)):
                continue
            visited.add(edge['to'])
            frontier.append((edge['to'], first or edge['to']))
    return None
