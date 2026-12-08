"""Scenario-owned hotel offerings and personal knowledge records."""

from copy import deepcopy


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
