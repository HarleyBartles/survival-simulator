from random import Random

from simulation.domain.v8.family_travel import resolve_family_option
from simulation.domain.v9.intentions import available_decisions_v9
from simulation.domain.v9.scheduler import prepare_decisions_v9
from simulation.domain.versions import scenario_for_version


def test_guardian_does_not_repeat_trip_immediately_after_child_disagreement():
    state = scenario_for_version(9, 62100)
    guardian = state['people']['person_31']
    child = state['people']['person_34']
    guardian['location'] = child['location'] = 'lobby'
    guardian['intention'] = {'id': 'intent-family-retry', 'kind': 'food_water',
                             'reason': 'Get something to eat or drink',
                             'status': 'active', 'started_at': state['time'],
                             'target': None}
    guardian['next_decision_at'] = state['time']
    child['next_decision_at'] = state['time']

    proposal = next(option for option in available_decisions_v9(state, guardian['id'])
                    if option.get('kind') == 'family_travel_proposal'
                    and option.get('destination') == 'restaurant')
    state, events = resolve_family_option(state, guardian['id'], proposal, Random(1))
    request_id = events[0]['data']['request_id']
    response = next(option for option in available_decisions_v9(state, child['id'])
                    if option.get('kind') == 'family_travel_response'
                    and option['id'] == 'family_travel:hesitate')
    state, _ = resolve_family_option(state, child['id'], response, Random(1))
    stay = next(option for option in available_decisions_v9(state, guardian['id'])
                if option['id'] == 'family_travel:stay_with_dependents')
    state, _ = resolve_family_option(state, guardian['id'], stay, Random(1))

    proposals = [option for option in available_decisions_v9(state, guardian['id'])
                 if option.get('kind') == 'family_travel_proposal']
    assert not any(option.get('destination') == 'restaurant'
                   and option.get('selected_approach') == 'seek_food'
                   for option in proposals)
    assert proposals
    assert state['people'][guardian['id']]['attempts'][-1] == {
        'intention_id': 'intent-family-retry', 'approach': 'seek_food',
        'target': 'restaurant', 'time': state['time'],
        'outcome': 'family_disagreement', 'observed_change': {
            'child_responses': [{'person_id': child['id'],
                                 'choice': 'family_travel:hesitate'}],
            'guardian_choice': 'stay_with_dependents'}}
    assert state['family_travel_requests'][request_id]['status'] == 'cancelled'
    request = next(request for request in prepare_decisions_v9(state)
                   if request['person_id'] == guardian['id'])
    assert any(attempt['approach'] == 'seek_food'
               and attempt['outcome'] == 'family_disagreement'
               for attempt in request['context']['attempts'])
    state['time'] += state['configuration']['repeat_wait_seconds']
    assert any(option.get('kind') == 'family_travel_proposal'
               and option.get('destination') == 'restaurant'
               and option.get('selected_approach') == 'seek_food'
               for option in available_decisions_v9(state, guardian['id']))
