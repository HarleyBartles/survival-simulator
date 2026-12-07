from types import SimpleNamespace

import pytest

from simulation.domain.v8.family_travel import present_dependents
from simulation.domain.v9.intentions import available_decisions_v9
from simulation.domain.v9.simulation import evolve_moment_v9
from simulation.domain.versions import scenario_for_version


def test_two_guardians_cannot_start_the_same_dependent_in_two_journeys():
    state = scenario_for_version(9, 62103)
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
    state = scenario_for_version(9, 62104)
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
    state = scenario_for_version(9, 62105)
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
