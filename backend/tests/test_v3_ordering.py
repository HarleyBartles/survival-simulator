from random import Random

from simulation.domain.v3.scenario import generate_scenario_v3
from simulation.domain.v3.schedule import schedule_event
from simulation.domain.v3.travel import advance_v3, start_leg


def _meal_race(seed):
    state = generate_scenario_v3(41)
    state['schedule'] = []
    state['schedule_sequence'] = 0
    state['resources']['food'] = 1
    state['resources']['water_litres'] = 0
    for person_id in ('person_1', 'person_2'):
        person = state['people'][person_id]
        person['location'] = 'restaurant'
        person['intention'] = {'id': f'intent-{person_id}', 'kind': 'food_water', 'status': 'active'}
        person['approach'] = {'id': f'approach-{person_id}', 'kind': 'seek_food',
                              'target': 'restaurant', 'intention_id': person['intention']['id']}
        person['activity'] = {'id': f'meal-{person_id}', 'kind': 'eating', 'started_at': 0,
                              'ends_at': 1200, 'status': 'active'}
        schedule_event(state, 1200, 'activity_end', person_id,
                       {'activity_id': person['activity']['id'], 'kind': 'eating'})

    after, events = advance_v3(state, 1200, Random(seed))
    winner = next(event['actors'][0] for event in events
                  if event['kind'] == 'approach_completed' and event['data'].get('resource') == 'food')
    loser = next(event['actors'][0] for event in events
                 if event['kind'] == 'approach_failed' and event['data']['outcome'] == 'unavailable')
    return winner, loser, after


def test_simultaneous_meal_completion_uses_seeded_tie_break_and_records_loser():
    outcomes = [_meal_race(seed) for seed in range(1, 9)]

    assert len({winner for winner, _, _ in outcomes}) == 2
    assert all(winner != loser for winner, loser, _ in outcomes)
    assert all(state['resources']['food'] == 0 for _, _, state in outcomes)


def test_arriving_diner_loses_to_a_meal_that_finishes_at_the_same_boundary():
    state = generate_scenario_v3(41)
    state['schedule'] = []
    state['schedule_sequence'] = 0
    state['resources']['food'] = 1
    state['resources']['water_litres'] = 0
    eater = state['people']['person_1']
    eater['location'] = 'restaurant'
    eater['intention'] = {'id': 'meal-1', 'kind': 'food_water', 'status': 'active'}
    eater['approach'] = {'id': 'approach-1', 'kind': 'seek_food', 'target': 'restaurant',
                         'intention_id': 'meal-1'}
    eater['activity'] = {'id': 'meal-1', 'kind': 'eating', 'started_at': 0,
                         'ends_at': 1200, 'status': 'active'}
    schedule_event(state, 1200, 'activity_end', eater['id'],
                   {'activity_id': 'meal-1', 'kind': 'eating'})
    arrival = state['people']['person_2']
    arrival['location'] = 'kitchen'
    arrival['known_locations'].append('kitchen')
    arrival['known_locations'].append('restaurant')
    arrival['known_connections'] = list(state['connections'])
    arrival['intention'] = {'id': 'meal-2', 'kind': 'food_water', 'status': 'active'}
    arrival['approach'] = {'id': 'approach-2', 'kind': 'seek_food', 'target': 'restaurant',
                           'intention_id': 'meal-2'}
    state, _ = start_leg(state, arrival['id'], 'restaurant', 'normal', Random(1))
    state['people'][arrival['id']]['activity']['ends_at'] = 1200

    after, events = advance_v3(state, 1200, Random(2))
    arrival_outcome = next(event['data']['outcome'] for event in events
                           if event['kind'] == 'approach_failed' and event['actors'] == [arrival['id']])

    assert events[0]['kind'] == 'travel_arrived'
    assert arrival_outcome == 'unavailable'
    assert after['resources']['food'] == 0
