from types import SimpleNamespace

import pytest

from simulation.domain.v8.family_travel import begin_family_travel_request, present_dependents
from simulation.domain.v8.intentions import cancel_invalid_family_travel_requests
from simulation.domain.v9.intentions import available_decisions_v9
from simulation.domain.v9.simulation import evolve_moment_v9
from simulation.domain.versions import scenario_for_version


def test_two_guardians_cannot_start_the_same_dependent_in_two_journeys():
    state = scenario_for_version(12, 62103)
    child = next(person for person in state['people'].values()
                 if person.get('age') == 6 and len(person.get('guardians', [])) == 2)
    guardians = [state['people'][person_id] for person_id in child['guardians']]
    active_ids = {child['id'], *(guardian['id'] for guardian in guardians)}
    for person in state['people'].values():
        if person['id'] not in active_ids:
            person['next_decision_at'] = state['time'] + 100000
            person['pending_observations'] = []
            person['hidden'] = True
    child['location'] = 'lounge'
    decisions = []
    for guardian in guardians:
        guardian['location'] = child['location']
        guardian['next_decision_at'] = state['time']
        option = next(option for option in available_decisions_v9(state, guardian['id'])
                      if option.get('kind') == 'family_travel_proposal'
                      and option.get('destination') == 'restaurant')
        decisions.append(SimpleNamespace(
            request={'person_id': guardian['id']},
            answer={'option_id': option['id']},
            request_id=f"0:{guardian['id']}",
        ))

    advanced, events = evolve_moment_v9(state, decisions)

    journeys_with_child = [journey for journey in advanced['family_journeys'].values()
                           if child['id'] in journey['member_ids']]
    assert len(journeys_with_child) == 1
    assert len([event for event in events if event['kind'] == 'family_travel_started']) == 2
    assert sum(child['id'] in request['participant_ids']
               for request in advanced['family_travel_requests'].values()) == 1


@pytest.mark.parametrize('journey_status', ['arrived', 'interrupted', 'cancelled'])
def test_finished_family_journey_releases_child_reservation(journey_status):
    state = scenario_for_version(12, 62104)
    child = next(person for person in state['people'].values()
                 if person.get('age') == 6 and person.get('guardians'))
    guardian = state['people'][child['guardians'][0]]
    guardian['location'] = child['location'] = 'lounge'
    state['family_travel_requests'] = {
        'family-travel-test': {'status': 'travelling',
                               'participant_ids': [guardian['id'], child['id']]}}
    state['family_journeys'] = {
        'family-journey-test': {'request_id': 'family-travel-test',
                                'status': journey_status,
                                'member_ids': [guardian['id'], child['id']]}}

    assert child['id'] in present_dependents(state, guardian['id'])


def test_only_actual_members_of_an_active_journey_are_reserved():
    state = scenario_for_version(12, 62105)
    child = next(person for person in state['people'].values()
                 if person.get('age') == 6 and person.get('guardians'))
    guardian = state['people'][child['guardians'][0]]
    guardian['location'] = child['location'] = 'lounge'
    state['family_travel_requests'] = {
        'family-travel-test': {'status': 'travelling',
                               'participant_ids': [guardian['id'], child['id']]}}
    state['family_journeys'] = {
        'family-journey-test': {'request_id': 'family-travel-test',
                                'status': 'travelling',
                                'member_ids': [guardian['id']]}}

    assert child['id'] in present_dependents(state, guardian['id'])


def test_invalidated_family_request_does_not_change_frozen_guardian_options():
    state = scenario_for_version(12, 62100)
    guardian = state['people']['person_31']
    younger, older = (state['people'][person_id] for person_id in guardian['dependents'])
    guardian['location'] = younger['location'] = older['location'] = 'lobby'
    older_id = older['id']
    state, request = begin_family_travel_request(
        state, guardian['id'], 'restaurant', 'seek_food')
    state['people'][older_id]['location'] = 'corridor_1'

    offered_before_cancellation = {
        option['id'] for option in available_decisions_v9(state, guardian['id'])}
    cancelled_state, events = cancel_invalid_family_travel_requests(state)
    offered_after_cancellation = {
        option['id'] for option in available_decisions_v9(cancelled_state, guardian['id'])}

    assert cancelled_state['family_travel_requests'][request['id']]['status'] == 'cancelled'
    assert events[0]['kind'] == 'family_travel_cancelled'
    assert offered_before_cancellation == offered_after_cancellation
    option = next(option for option in available_decisions_v9(state, guardian['id'])
                  if option['id'] in offered_before_cancellation)
    decision = SimpleNamespace(
        request={'person_id': guardian['id']},
        answer={'option_id': option['id']},
        request_id=f"0:{guardian['id']}",
    )

    advanced, emitted = evolve_moment_v9(state, [decision])

    assert advanced['family_travel_requests'][request['id']]['status'] == 'cancelled'
    assert any(event['kind'] == 'family_travel_cancelled' for event in emitted)
