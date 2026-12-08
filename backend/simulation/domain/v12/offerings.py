"""Scenario-owned hotel offerings and personal knowledge records."""

from copy import deepcopy

from ..v4.travel import _known_route
from ..v8.family_travel import present_dependents
from ..v8.intentions import _proposal


def _offering(offering_id, location_id, activity, purpose, duration_seconds,
              need_thresholds, effects, *, access='public', equipment=(),
              resource_costs=None, requires_power=False):
    return {'id': offering_id, 'location_id': location_id, 'activity': activity,
            'purpose': purpose, 'duration_seconds': duration_seconds, 'access': access,
            'equipment_requirements': list(equipment),
            'resource_costs': dict(resource_costs or {}), 'requires_power': requires_power,
            'need_thresholds': dict(need_thresholds), 'effects': dict(effects)}


def location_offerings(rooms):
    offerings = [
        _offering('restaurant_meal', 'restaurant', 'eat a meal', 'hunger', 1800,
                  {'hunger': 150}, {'hunger': -500}, equipment=('meal_service',),
                  resource_costs={'food': 1}),
        _offering('restaurant_drink', 'restaurant', 'have a drink', 'thirst', 300,
                  {'thirst': 120}, {'thirst': -250}, equipment=('water_service',),
                  resource_costs={'water_litres': 1}),
        _offering('lounge_drink', 'lounge', 'have a drink', 'thirst', 300,
                  {'thirst': 120}, {'thirst': -250}, equipment=('water_service',),
                  resource_costs={'water_litres': 1}),
        _offering('lounge_television', 'lounge', 'watch television', 'leisure', 1800,
                  {'recreation': 30}, {'recreation': -35}, equipment=('television',),
                  requires_power=True),
        _offering('lounge_games', 'lounge', 'play a game', 'leisure', 1800,
                  {'recreation': 30}, {'recreation': -35}, equipment=('games',)),
        _offering('staff_rest', 'staff', 'take a short break', 'rest', 1200,
                  {'fatigue': 20}, {'fatigue': -25}, access='staff_only',
                  equipment=('staff_seating',)),
    ]
    for room_id in rooms:
        offerings.extend([
            _offering(f'{room_id}_rest', room_id, 'rest briefly', 'rest', 1200,
                      {'fatigue': 20}, {'fatigue': -25}, access='assigned_room',
                      equipment=('bed',)),
            _offering(f'{room_id}_sleep', room_id, 'sleep', 'rest', 28800,
                      {'fatigue': 50}, {'fatigue': -100}, access='assigned_room',
                      equipment=('bed',)),
            _offering(f'{room_id}_reading', room_id, 'read', 'leisure', 1800,
                      {'recreation': 30}, {'recreation': -35}, access='assigned_room',
                      equipment=('books',)),
        ])
    return deepcopy(offerings)


def offering_choices(state, person):
    known = {item.get('offering_id') for item in person.get('known_offerings', [])}
    observations = person.get('offering_observations', {})
    activity = person.get('activity') or {}
    if (activity.get('status') == 'travelling'
            or activity.get('kind') == 'offering'
            and activity.get('status') in ('active', 'interrupted')):
        return []
    options = []
    for offering in state.get('location_offerings', []):
        offering_id = offering['id']
        destination = offering['location_id']
        if offering_id not in known:
            continue
        if observations.get(offering_id, {}).get('status') == 'unavailable':
            continue
        if any(person.get('needs', {}).get(need, 0) < threshold
               for need, threshold in offering['need_thresholds'].items()):
            continue
        if (offering['access'] == 'assigned_room' and person.get('bedroom') != destination
                or offering['access'] == 'staff_only' and person.get('role') == 'guest'):
            continue
        if destination == person.get('location'):
            options.append({'id': f"offering:use:{offering_id}",
                            'label': offering['activity'].capitalize(),
                            'kind': 'offering_use', 'offering_id': offering_id,
                            'location_id': destination, 'purpose': 'offering'})
            continue
        if person.get('age', 18) < 13 or destination not in person.get('known_locations', []):
            continue
        if _known_route(state, person, destination) is None:
            continue
        base = {'id': f'offering:travel:{offering_id}',
                'label': f"Go to {destination.replace('_', ' ')} to {offering['activity']}",
                'kind': 'approach', 'approach': 'use_offering', 'target': destination,
                'offering_id': offering_id, 'purpose': 'offering'}
        if present_dependents(state, person['id']):
            proposal = _proposal(state, person, base, destination)
            if proposal:
                proposal.update({'offering_id': offering_id, 'purpose': 'offering',
                                 'selected_option': {'offering_id': offering_id,
                                                     'purpose': 'offering'},
                                 'alternate_destinations': []})
                options.append(proposal)
        else:
            options.append({'id': base['id'], 'label': base['label'],
                            'kind': 'offering_travel', 'offering_id': offering_id,
                            'destination': destination, 'purpose': 'offering'})
    return options
