from random import Random

import pytest

from simulation.domain.v8.family_travel import resolve_family_option
from simulation.domain.v14.intentions import available_decisions_v14
from simulation.domain.v14.scheduler import prepare_decisions_v14
from simulation.domain.versions import scenario_for_version


@pytest.mark.parametrize(('need', 'offering_id', 'destination'), [
    ('hunger', 'restaurant_meal', 'restaurant'),
    ('fatigue', 'bedroom_13_rest', 'bedroom_13'),
])
def test_guardian_does_not_repeat_trip_immediately_after_child_disagreement(
        need, offering_id, destination):
    state = scenario_for_version(14, 62100)
    guardian = state['people']['person_31']
    child = state['people']['person_34']
    guardian['location'] = child['location'] = 'lobby'
    guardian['needs'][need] = 500 if need == 'hunger' else 100
    guardian['intention'] = {'id': 'intent-family-retry', 'kind': 'safety',
                             'reason': 'Keep the family together', 'status': 'active',
                             'started_at': state['time'], 'target': None}
    approach = 'use_offering'
    guardian['next_decision_at'] = state['time']
    child['next_decision_at'] = state['time']

    proposal = next(option for option in available_decisions_v14(state, guardian['id'])
                    if option.get('kind') == 'family_travel_proposal'
                    and option.get('destination') == destination
                    and option.get('selected_approach') == approach
                    and option.get('offering_id') == offering_id)
    state, events = resolve_family_option(state, guardian['id'], proposal, Random(1))
    request_id = events[0]['data']['request_id']
    response = next(option for option in available_decisions_v14(state, child['id'])
                    if option.get('kind') == 'family_travel_response'
                    and option['id'] == 'family_travel:hesitate')
    state, _ = resolve_family_option(state, child['id'], response, Random(1))
    stay = next(option for option in available_decisions_v14(state, guardian['id'])
                if option['id'] == 'family_travel:stay_with_dependents')
    state, _ = resolve_family_option(state, guardian['id'], stay, Random(1))

    guardian_options = available_decisions_v14(state, guardian['id'])
    assert not any(option.get('kind') == 'family_travel_proposal'
                   and option.get('destination') == destination
                   and option.get('selected_approach') == approach
                   for option in guardian_options)
    assert guardian_options
    assert state['people'][guardian['id']]['attempts'][-1] == {
        'intention_id': 'intent-family-retry', 'approach': approach,
        'target': destination, 'time': state['time'],
        'outcome': 'family_disagreement', 'observed_change': {
            'child_responses': [{'person_id': child['id'],
                                 'choice': 'family_travel:hesitate'}],
            'guardian_choice': 'stay_with_dependents'}}
    assert state['family_travel_requests'][request_id]['status'] == 'cancelled'
    request = next(request for request in prepare_decisions_v14(state)
                   if request['person_id'] == guardian['id'])
    assert any(attempt['approach'] == approach
               and attempt['outcome'] == 'family_disagreement'
               for attempt in request['context']['attempts'])
    state['time'] += state['configuration']['repeat_wait_seconds']
    assert any(option.get('kind') == 'family_travel_proposal'
               and option.get('destination') == destination
               and option.get('selected_approach') == approach
               and option.get('offering_id') == offering_id
               for option in available_decisions_v14(state, guardian['id']))


def test_temporary_care_family_trip_respects_disagreement_retry():
    state = scenario_for_version(14, 62100)
    caregiver = state['people']['person_31']
    child = state['people']['person_34']
    care_child = next(person for person in state['people'].values()
                      if person['role'] == 'guest' and person.get('age', 18) >= 7
                      and person['family_id'] != caregiver['family_id'] and person.get('guardians'))
    original_guardian_id = care_child['guardians'][0]
    for person in (caregiver, child, care_child):
        person['location'] = 'lobby'
    caregiver['temporary_care'] = {
        'id': 'care-retry', 'child_id': care_child['id'],
        'caregiver_id': caregiver['id'], 'original_guardian_id': original_guardian_id,
        'status': 'active'}
    care_child['temporary_caregiver_id'] = caregiver['id']
    care_child['known_person_locations'][original_guardian_id] = {
        'person_id': original_guardian_id, 'location': 'restaurant',
        'observed_at': state['time'], 'source_id': 'care-retry-sighting',
        'source_kind': 'observed_departure'}

    proposal = next(option for option in available_decisions_v14(state, caregiver['id'])
                    if option.get('kind') == 'family_travel_proposal'
                    and option.get('purpose') == 'temporary_care'
                    and option.get('care_search_destination') == 'restaurant')
    state, events = resolve_family_option(state, caregiver['id'], proposal, Random(1))
    request_id = events[0]['data']['request_id']
    response = next(option for option in available_decisions_v14(state, child['id'])
                    if option.get('kind') == 'family_travel_response'
                    and option['id'] == 'family_travel:hesitate')
    state, _ = resolve_family_option(state, child['id'], response, Random(1))
    stay = next(option for option in available_decisions_v14(state, caregiver['id'])
                if option['id'] == 'family_travel:stay_with_dependents')
    state, _ = resolve_family_option(state, caregiver['id'], stay, Random(1))

    options = available_decisions_v14(state, caregiver['id'])
    assert not any(option.get('kind') == 'family_travel_proposal'
                   and option.get('purpose') == 'temporary_care'
                   and option.get('care_search_destination') == 'restaurant'
                   for option in options)
    assert any(option.get('kind') == 'family_travel_proposal'
               and option.get('purpose') == 'temporary_care'
               and option.get('destination') != 'restaurant'
               for option in options)
    assert state['family_travel_requests'][request_id]['status'] == 'cancelled'
