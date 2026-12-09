"""Seeded, sparse ordinary-day lead-up ending at the live 18:00 boundary."""

from copy import deepcopy
import hashlib
import random

from .v4.travel import _known_route, _travel_duration
from .v4.schedule import schedule_event
from .v15 import generate_scenario_v15
from .v17_contract import CONTEXT_SEMANTICS_VERSION, SIMULATION_VERSION

BOOTSTRAP_START = 0
BOOTSTRAP_HANDOFF = 18 * 60 * 60
STORM_START = 16 * 60 * 60
NEED_RATES_PER_HOUR = {'hunger': 60, 'thirst': 35, 'fatigue': 5, 'recreation': 3}
STAFF_DUTY_LOCATIONS = {
    'manager': 'reception', 'receptionist': 'reception', 'kitchen': 'kitchen',
    'restaurant': 'restaurant', 'housekeeping': 'corridor_1',
    'maintenance': 'service', 'security': 'lobby', 'first_aid': 'lobby',
}
WET_DRYING_SECONDS = 30 * 60
BOOTSTRAP_LUNCH_HOURS = (12, 13, 14)


def _wetness_for_arrival(arrival):
    """Return the bootstrap and live-clock wetness lifecycle for an arrival."""
    if arrival < STORM_START or arrival > BOOTSTRAP_HANDOFF:
        return None
    dry_at = arrival + WET_DRYING_SECONDS
    if dry_at <= BOOTSTRAP_HANDOFF:
        return {'started_at': arrival, 'dried_at': dry_at, 'clear_at': None}
    return {'started_at': arrival, 'dried_at': None,
            'clear_at': dry_at - BOOTSTRAP_HANDOFF}
BOOTSTRAP_REST_THRESHOLD = 50


def _person_rng(seed, person_id):
    digest = hashlib.sha256(f'hotel-bootstrap-v17:{seed}:{person_id}'.encode()).digest()
    return random.Random(int.from_bytes(digest[:8], 'big'))


def _disable_minor_live_paths(state, seed):
    """Keep the current population adult-only until child behavior is reintroduced deliberately."""
    minor_ids = {person_id for person_id, person in state['people'].items()
                 if person.get('age', 18) < 18}
    for person_id, person in state['people'].items():
        if person_id in minor_ids:
            person['age'] = _person_rng(seed, person_id).randint(18, 30)
        if person.get('family_role') in ('child', 'guardian'):
            person['family_role'] = None
        person['guardians'] = []
        person['dependents'] = []
        for relationship in person.get('relationships', []):
            relationship['care_role'] = None
            if relationship.get('relationship_role') in ('parent', 'child') and (
                    person_id in minor_ids or relationship.get('person_id') in minor_ids):
                relationship['relationship_role'] = 'friend'


def _record(state, person, sequence, time, kind, description, *, participants=None, location=None, data=None):
    person_id = person['id']
    event_id = f'bootstrap-{sequence:06d}'
    event = {'id': event_id, 'sequence': sequence, 'time': time, 'kind': kind,
             'participants': sorted(participants or [person_id]),
             'location': location, 'data': deepcopy(data or {}), 'provenance': 'bootstrap',
             'clock_domain': state['bootstrap']['clock_domain']}
    state['bootstrap']['events'].append(event)
    person['history'].append({
        'id': f'history-{event_id}-{person_id}', 'event_id': event_id, 'kind': kind,
        'time': time, 'participants': event['participants'], 'provenance': 'bootstrap',
        'clock_domain': state['bootstrap']['clock_domain'],
        'description': description, 'location': location,
    })
    return sequence + 1


def _record_shared(state, person, sequence, time, kind, description, *, location, data):
    """Record one shared occurrence and link it from each participant history."""
    event_key = (kind, time)
    event = state['bootstrap'].setdefault('_shared_events', {}).get(event_key)
    if event is None:
        event_id = f'bootstrap-shared-{kind}-{time:06d}'
        event = {'id': event_id, 'sequence': sequence, 'time': time, 'kind': kind,
                 'participants': [], 'location': location, 'data': deepcopy(data),
                 'provenance': 'bootstrap',
                 'clock_domain': state['bootstrap']['clock_domain']}
        state['bootstrap']['events'].append(event)
        state['bootstrap']['_shared_events'][event_key] = event
        sequence += 1
    elif event['location'] != location or event['data'] != data:
        raise ValueError('Shared bootstrap event participants must agree on activity details')

    person_id = person['id']
    if person_id not in event['participants']:
        event['participants'].append(person_id)
        event['participants'].sort()
    for participant_id in event['participants']:
        participant = state['people'][participant_id]
        linked_history = next((item for item in participant['history']
                               if item.get('event_id') == event['id']), None)
        if linked_history:
            linked_history['participants'] = list(event['participants'])
    if not any(item.get('event_id') == event['id'] for item in person['history']):
        person['history'].append({
            'id': f"history-{event['id']}-{person_id}", 'event_id': event['id'],
            'kind': kind, 'time': time, 'participants': list(event['participants']),
            'provenance': 'bootstrap', 'clock_domain': state['bootstrap']['clock_domain'],
            'description': description, 'location': location,
        })
    return sequence


def _advance_needs(person, elapsed_seconds, *, asleep=False):
    """Apply fixed-point hourly need rates without losing partial hours."""
    if elapsed_seconds < 0:
        raise ValueError('Bootstrap needs cannot advance backwards in time')
    remainders = person.setdefault('bootstrap_need_remainders', {})
    for need, rate in NEED_RATES_PER_HOUR.items():
        numerator = remainders.get(need, 0) + rate * elapsed_seconds
        delta, remainders[need] = divmod(numerator, 3600)
        if need == 'fatigue' and asleep:
            delta = -min(person['needs'][need], max(1, delta * 2))
        person['needs'][need] += delta
        if need == 'recreation':
            person['needs'][need] = min(100, person['needs'][need])


def _apply_effects(person, *, meal=None, drink=0):
    applied = {}
    if meal:
        before = person['needs']['hunger']
        person['needs']['hunger'] = max(0, person['needs']['hunger'] - meal)
        applied['hunger'] = person['needs']['hunger'] - before
    if drink:
        before = person['needs']['thirst']
        person['needs']['thirst'] = max(0, person['needs']['thirst'] - drink)
        applied['thirst'] = person['needs']['thirst'] - before
    return applied


def _route_to(state, person, destination):
    route = _known_route(state, person, destination)
    if route is None:
        raise ValueError(f"Bootstrap person {person['id']} has no known route to {destination}")
    location = person['location']
    duration = 0
    for next_location in route:
        duration += _travel_duration(state, person, location, next_location, 'normal')
        location = next_location
    return route, duration


def _travel_person(state, person, sequence, previous_time, destination, *, arrive_at=None):
    route, duration = _route_to(state, person, destination)
    if not route:
        return sequence, previous_time
    depart_at = arrive_at - duration if arrive_at is not None else previous_time
    arrival_time = arrive_at if arrive_at is not None else depart_at + duration
    if depart_at < previous_time:
        raise ValueError('Bootstrap schedule leaves too little time for known-route travel')
    _advance_needs(person, depart_at - previous_time)
    _advance_needs(person, duration)
    origin = person['location']
    person['location'] = destination
    sequence = _record(
        state, person, sequence, arrival_time, 'bootstrap_travel',
        f'Travelled from {origin} to {destination}.', location=destination,
        data={'origin': origin, 'destination': destination, 'route': route,
              'departed_at': depart_at, 'arrived_at': arrival_time,
              'duration_seconds': duration})
    return sequence, arrival_time


def generate_bootstrap_scenario(seed, *, lunch_hours=BOOTSTRAP_LUNCH_HOURS):
    if (not lunch_hours or any(type(hour) is not int or not 11 <= hour <= 14
                               for hour in lunch_hours)):
        raise ValueError('Bootstrap lunch hours must be a nonempty list of hours from 11 to 14')
    lunch_hours = tuple(sorted(set(lunch_hours)))
    state = generate_scenario_v15(seed)
    _disable_minor_live_paths(state, seed)
    state['version'] = SIMULATION_VERSION
    state['configuration']['context_semantics_version'] = CONTEXT_SEMANTICS_VERSION
    state['configuration']['need_rates_per_hour'] = deepcopy(NEED_RATES_PER_HOUR)
    state['configuration']['bootstrap_lunch_hours'] = list(lunch_hours)
    state['configuration']['bootstrap_rest_threshold'] = BOOTSTRAP_REST_THRESHOLD
    state['configuration']['children_enabled'] = False
    state['configuration']['start_time_seconds'] = BOOTSTRAP_HANDOFF
    state['bootstrap'] = {
        'start_time': BOOTSTRAP_START,
        'handoff_time': BOOTSTRAP_HANDOFF,
        'storm_start_time': STORM_START,
        'events': [],
        'baseline': {},
        'clock_domain': 'day_one_seconds_before_live_start',
    }
    sequence = 1
    for person_id in sorted(state['people']):
        person = state['people'][person_id]
        rng = _person_rng(seed, person_id)
        person['intention'] = None
        person['paused_intention'] = None
        person['approach'] = None
        person['activity'] = None
        person['needs'].update({
            'hunger': rng.randint(60, 140), 'thirst': rng.randint(30, 90),
            'fatigue': rng.randint(10, 30), 'recreation': rng.randint(0, 12),
        })
        home_location = person.get('bedroom') if person['role'] == 'guest' else person['location']
        if person['role'] == 'guest':
            person['location'] = home_location
            person['check_in_status'] = 'checked_in_before_bootstrap'
            person['checked_in_at'] = 0
        late_arrival = (person['role'] == 'guest' and person.get('party_id') != 'party_01'
                        and rng.random() < 0.12)
        start_location = 'off_grid' if late_arrival else home_location
        person['location'] = start_location
        state['bootstrap']['baseline'][person_id] = {
            'time': BOOTSTRAP_START, 'clock_domain': state['bootstrap']['clock_domain'],
            'location': person['location'],
            'activity': {'kind': 'sleep', 'started_before_midnight': True},
            'needs': deepcopy(person['needs']),
        }
        person['history'].append({
            'id': f'baseline-sleep-{person_id}', 'event_id': None,
            'kind': 'sleep_in_progress_at_midnight', 'time': BOOTSTRAP_START,
            'participants': [person_id], 'provenance': 'generated_baseline',
            'clock_domain': state['bootstrap']['clock_domain'],
            'description': ('Was asleep away from the hotel when Day 1 began.'
                            if start_location == 'off_grid' else
                            'Was asleep at the hotel when Day 1 began.'),
            'location': person['location'],
        })
        person['need_elapsed'] = 0
        person['bootstrap_need_remainders'] = {need: 0 for need in NEED_RATES_PER_HOUR}
        person['bootstrap_history'] = []
        previous_time = BOOTSTRAP_START
        sequence = _record(state, person, sequence, 0, 'bootstrap_day_started',
                           ('Began the day away from the hotel.' if start_location == 'off_grid'
                            else 'Began the day at the hotel.'), location=start_location)

        sleep_end = rng.randint(5 * 3600, 8 * 3600)
        _advance_needs(person, sleep_end - previous_time, asleep=True)
        previous_time = sleep_end
        person['needs']['fatigue'] = max(0, person['needs']['fatigue'] - rng.randint(15, 30))
        sequence = _record(state, person, sequence, sleep_end, 'sleep_completed',
                           'Finished sleeping and began the day.', location=start_location)

        if late_arrival:
            arrival_time = rng.randint(max(8 * 3600, sleep_end), 12 * 3600)
            _advance_needs(person, arrival_time - previous_time)
            previous_time = arrival_time
            person['location'] = 'lobby'
            sequence = _record(state, person, sequence, arrival_time, 'guest_arrived_at_hotel',
                               'Arrived at the hotel before the storm.', location='lobby',
                               data={'party_id': person['party_id']})
            person['check_in_status'] = 'checked_in'
            person['checked_in_at'] = arrival_time
            sequence = _record(state, person, sequence, arrival_time, 'guest_checked_in',
                               'Checked into the assigned guest room.', location='lobby',
                               data={'room_id': home_location, 'party_id': person['party_id']})
            sequence, previous_time = _travel_person(
                state, person, sequence, previous_time, home_location)

        wake_hour = (sleep_end + 3599) // 3600
        _, breakfast_duration = _route_to(state, person, 'restaurant')
        breakfast_slots = [hour * 3600 for hour in (7, 8, 9)
                           if hour >= wake_hour
                           and hour * 3600 - breakfast_duration >= previous_time]
        meal_times = ([(rng.choice(breakfast_slots), 'breakfast')]
                      if breakfast_slots else [])
        for meal_time, meal_name in meal_times:
            if person['location'] != 'restaurant':
                sequence, previous_time = _travel_person(
                    state, person, sequence, previous_time, 'restaurant', arrive_at=meal_time)
            else:
                _advance_needs(person, meal_time - previous_time)
                previous_time = meal_time
            sequence = _record_shared(state, person, sequence, meal_time, 'meal_eaten',
                                      f'Ate {meal_name}.', location='restaurant',
                                      data={'meal': meal_name})
            person['history'][-1]['needs_at_start'] = deepcopy(person['needs'])
            meal_end = meal_time + 30 * 60
            _advance_needs(person, meal_end - meal_time)
            effects_applied = _apply_effects(person, meal=500, drink=250)
            sequence = _record_shared(state, person, sequence, meal_end, 'meal_completed',
                                      f'Finished {meal_name}.', location='restaurant',
                                      data={'meal': meal_name,
                                            'configured_effects': {'hunger': -500, 'thirst': -250}})
            person['history'][-1]['effects_applied'] = effects_applied
            previous_time = meal_end
            sequence, previous_time = _travel_person(
                state, person, sequence, previous_time, home_location)

        _, lunch_duration = _route_to(state, person, 'restaurant')
        lunch_slots = [hour * 3600 for hour in state['configuration']['bootstrap_lunch_hours']
                       if hour * 3600 - lunch_duration >= previous_time]
        lunch_time = rng.choice(lunch_slots or [max(lunch_hours) * 3600])
        if person['location'] != 'restaurant':
            sequence, previous_time = _travel_person(
                state, person, sequence, previous_time, 'restaurant', arrive_at=lunch_time)
        else:
            _advance_needs(person, lunch_time - previous_time)
            previous_time = lunch_time
        sequence = _record_shared(state, person, sequence, lunch_time, 'meal_eaten',
                                  'Ate lunch.', location='restaurant', data={'meal': 'lunch'})
        person['history'][-1]['needs_at_start'] = deepcopy(person['needs'])
        lunch_end = lunch_time + 30 * 60
        _advance_needs(person, lunch_end - lunch_time)
        effects_applied = _apply_effects(person, meal=500, drink=250)
        sequence = _record_shared(state, person, sequence, lunch_end, 'meal_completed',
                                  'Finished lunch.', location='restaurant',
                                  data={'meal': 'lunch',
                                        'configured_effects': {'hunger': -500, 'thirst': -250}})
        person['history'][-1]['effects_applied'] = effects_applied
        previous_time = lunch_end
        sequence, previous_time = _travel_person(
            state, person, sequence, previous_time, home_location)

        goes_out = rng.random() < 0.28
        if not goes_out and person['role'] == 'guest':
            activity_start = rng.randint(max(14 * 3600 + 30 * 60, previous_time),
                                         15 * 3600)
            _advance_needs(person, activity_start - previous_time)
            if person['needs']['fatigue'] >= BOOTSTRAP_REST_THRESHOLD:
                activity, need, effect = 'rest', 'fatigue', -25
                started_kind, completed_kind = 'bootstrap_rest_started', 'bootstrap_rest_completed'
            else:
                activity, need, effect = 'recreation', 'recreation', -35
                started_kind, completed_kind = ('bootstrap_recreation_started',
                                                'bootstrap_recreation_completed')
            started = activity_start
            completed = started + 30 * 60
            start_location = person['location']
            sequence = _record(state, person, sequence, started, started_kind,
                               f'Started {activity}.', location=start_location,
                               data={'activity': activity, 'duration_seconds': 30 * 60})
            _advance_needs(person, completed - started)
            before = person['needs'][need]
            person['needs'][need] = max(0, before + effect)
            sequence = _record(state, person, sequence, completed, completed_kind,
                               f'Finished {activity}.', location=start_location,
                               data={'activity': activity, 'need': need,
                                     'need_before': before, 'need_after': person['needs'][need],
                                     'effect': effect})
            previous_time = completed

        if goes_out:
            away_start = rng.randint(max(10 * 3600, lunch_time + 60 * 60),
                                     15 * 3600 + 59 * 60)
            arrival = rng.randint(STORM_START, BOOTSTRAP_HANDOFF)
            _advance_needs(person, away_start - previous_time)
            previous_time = away_start
            sequence = _record(state, person, sequence, away_start, 'left_hotel_for_day_out',
                               'Left the hotel for part of the day.', location=person['location'],
                               data={'destination': 'off_grid'})
            person['location'] = 'off_grid'
            _advance_needs(person, arrival - previous_time)
            previous_time = arrival
            sequence = _record(state, person, sequence, arrival, 'storm_return_started',
                               'Started back to the hotel as the storm worsened.',
                               location='boundary')
            person['location'] = 'lobby'
            person['needs']['fatigue'] += max(1, (arrival - away_start) // 3600 * 5)
            person['conditions'] = person.get('conditions', [])
            wetness = _wetness_for_arrival(arrival)
            wet_condition = {'kind': 'wet', 'started_at': wetness['started_at'],
                             'source_event_id': f'bootstrap-{sequence - 1:06d}',
                             'provenance': 'bootstrap',
                             'clock_domain': state['bootstrap']['clock_domain']}
            person['conditions'].append(wet_condition)
            sequence = _record(state, person, sequence, arrival, 'person_arrived_wet',
                               'Returned to shelter wet from the storm.', location='lobby')
            if wetness['dried_at'] is not None:
                _advance_needs(person, wetness['dried_at'] - previous_time)
                previous_time = wetness['dried_at']
                person['conditions'].remove(wet_condition)
                sequence = _record(state, person, sequence, wetness['dried_at'], 'dried_off_indoors',
                                   'Dried off after spending time inside.', location='lobby',
                                   data={'source_event_id': wet_condition['source_event_id']})
            else:
                wet_condition['clear_at'] = wetness['clear_at']
                wet_condition['clear_at_clock_domain'] = 'live_elapsed_seconds_from_1800'
                schedule_event(state, wet_condition['clear_at'], 'condition_clear', person['id'],
                               {'condition': 'wet',
                                'source_event_id': wet_condition['source_event_id'],
                                'reason': 'indoors_drying'})
        else:
            _advance_needs(person, STORM_START - previous_time)
            previous_time = STORM_START
            sequence = _record(state, person, sequence, STORM_START, 'storm_shelter_started',
                               'Was inside the hotel when the storm worsened.', location=person['location'])

        if person['role'] != 'guest':
            duty_location = STAFF_DUTY_LOCATIONS.get(person['role'], 'staff')
            if rng.random() < 0.2:
                shift_status = 'scheduled'
                shift_start = rng.randint(19 * 3600, 22 * 3600)
            elif rng.random() < 0.2:
                shift_status = 'off_shift'
                shift_start = rng.randint(8 * 3600, 10 * 3600)
            else:
                shift_status = 'on_shift'
                shift_start = rng.randint(8 * 3600, 10 * 3600)
            person['shift'] = {'status': shift_status,
                               'started_at': (shift_start - BOOTSTRAP_HANDOFF
                                              if shift_status != 'scheduled' else shift_start),
                               'review_at': shift_start - BOOTSTRAP_HANDOFF
                               if shift_status == 'scheduled' else 0}
            person['duty_status'] = person['shift']['status']
            if shift_status == 'on_shift':
                person['location'] = duty_location
                sequence = _record(state, person, sequence, shift_start,
                                   'staff_shift_started', 'Started a hotel shift.',
                                   location=person['location'])
            elif shift_status == 'scheduled':
                person['shift']['started_at'] = shift_start - BOOTSTRAP_HANDOFF
                person['shift']['review_at'] = shift_start - BOOTSTRAP_HANDOFF
                person['next_shift_at'] = shift_start - BOOTSTRAP_HANDOFF
                person['location'] = 'staff'
            else:
                person['location'] = 'staff'

        _advance_needs(person, BOOTSTRAP_HANDOFF - previous_time)
        person['need_elapsed'] = 0
        person.pop('bootstrap_need_remainders', None)
        person['bootstrap_history'] = [item for item in person['history']
                                       if item.get('provenance') == 'bootstrap']
        person['history'].sort(key=lambda item: (item.get('time', 0), item.get('event_id') or ''))
        person['bootstrap_history'].sort(
            key=lambda item: (item.get('time', 0), item.get('event_id', '')))
        person['next_decision_at'] = 0
        person['decision_reasons'] = ['initial_approach']

    state['bootstrap'].pop('_shared_events', None)
    state['bootstrap']['events'].sort(key=lambda event: (event['time'], event['sequence']))
    state['bootstrap']['event_sequence'] = sequence - 1
    state['time'] = 0
    return state
