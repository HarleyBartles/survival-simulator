from types import SimpleNamespace

from simulation.domain.v8.family_travel import begin_family_travel_request
from simulation.domain.v14.intentions import available_decisions_v14
from simulation.domain.v14.scheduler import prepare_decisions_v14
from simulation.domain.v14.simulation import evolve_moment_v14
from simulation.domain.versions import scenario_for_version


def _silence_unrelated_people(state, active_ids):
    for person in state['people'].values():
        if person['id'] not in active_ids:
            person['next_decision_at'] = state['time'] + 100000
            person['pending_observations'] = []
            person['hidden'] = True


def test_pending_family_choice_does_not_force_a_resting_child_into_empty_boundaries():
    state = scenario_for_version(14, 62101)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    guardian = state['people'][child['guardians'][0]]
    guardian['location'] = child['location'] = 'lobby'
    state, request = begin_family_travel_request(state, guardian['id'], 'restaurant', 'travel_to')
    child = state['people'][child['id']]
    child['next_decision_at'] = state['time']
    child['activity'] = {'id': 'resting-child', 'kind': 'rest', 'status': 'active',
                         'started_at': state['time'], 'ends_at': state['time'] + 1800}
    child['pending_observations'] = []
    _silence_unrelated_people(state, {guardian['id'], child['id']})

    assert any(option.get('kind') == 'family_travel_response'
               for option in available_decisions_v14(state, child['id']))

    advanced, _ = evolve_moment_v14(state, [])

    assert advanced['time'] == child['activity']['ends_at']
    assert advanced['same_time_boundary_count'] == 0
    assert advanced['family_travel_requests'][request['id']]['status'] == 'awaiting_child_responses'


def test_family_travel_request_interrupts_a_childs_timed_activity_for_their_response():
    state = scenario_for_version(14, 62102)
    child = next(person for person in state['people'].values()
                 if 7 <= person.get('age', 18) <= 12)
    guardian = state['people'][child['guardians'][0]]
    guardian['location'] = child['location'] = 'lobby'
    guardian['next_decision_at'] = state['time']
    child['activity'] = {'id': 'resting-child', 'kind': 'rest', 'status': 'active',
                         'started_at': state['time'], 'ends_at': state['time'] + 1800}
    child['next_decision_at'] = state['time'] + 1800
    _silence_unrelated_people(state, {guardian['id'], child['id']})
    proposal = next(option for option in available_decisions_v14(state, guardian['id'])
                    if option.get('kind') == 'family_travel_proposal')
    decision = SimpleNamespace(request={'person_id': guardian['id']},
                               answer={'option_id': proposal['id']}, request_id='interrupt-resting-child')

    state, _ = evolve_moment_v14(state, [decision])
    child_requests = [request for request in prepare_decisions_v14(state)
                      if request['person_id'] == child['id']]

    assert len(child_requests) == 1
    assert {option['id'] for option in child_requests[0]['options']} >= {
        'family_travel:follow', 'family_travel:hesitate', 'family_travel:refuse'}
    assert any(observation.get('kind') == 'family_travel_request'
               for observation in state['people'][child['id']]['pending_observations'])
