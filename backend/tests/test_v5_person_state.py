import copy
import json

import pytest

from simulation import services
from simulation.domain.versions import CURRENT_SIMULATION_VERSION, functions_for_version, scenario_for_version
from simulation.jev import JevClient
from simulation.models import Decision, SimulationRun


pytestmark = pytest.mark.django_db(transaction=True)


def test_v5_is_the_current_registered_person_state_contract():
    state = scenario_for_version(5, 17)
    domain = functions_for_version(5)

    assert CURRENT_SIMULATION_VERSION == 5
    assert state['version'] == 5
    assert state['configuration']['context_semantics_version'] == 'hotel-person-state-v2'
    assert domain['context_semantics_version'] == 'hotel-person-state-v2'
    assert domain['decision_context_mode'] == 'jev_score_v1'


def test_v5_projection_normalizes_modeled_values_and_preserves_engine_state():
    state = scenario_for_version(5, 17)
    person = state['people']['person_1']
    person['traits'] = {'risk_tolerance': 1, 'trust': 10, 'assertiveness': 5,
                        'patience': 1, 'composure': 10}
    person['panic'] = 50
    person['needs'] = {'hunger': 500, 'thirst': 400, 'fatigue': 100, 'stress': 0}
    person['relationships'] = [{'person_id': 'person_2', 'kind': 'companion', 'trust': 7}]
    raw = copy.deepcopy(person)

    context = functions_for_version(5)['perceive'](state, 'person_1')

    assert context['person']['traits'] == {
        'risk_tolerance': 0.0, 'trust': 1.0, 'assertiveness': 0.444,
        'patience': 0.0, 'composure': 1.0,
    }
    assert context['person']['panic'] == 0.5
    assert context['person']['needs'] == {'hunger': 0.25, 'thirst': 0.267, 'fatigue': 1.0}
    assert context['relationships'] == [{'person_id': 'person_2', 'kind': 'companion',
                                         'trust': 0.667, 'owner_person_id': 'person_1'}]
    assert context['decision_contract']['id'] == 'hotel-person-state-v2'
    assert context['decision_contract']['thresholds'] == {
        'urgent_need': {'hunger': 500, 'thirst': 400, 'fatigue': 100},
        'fatal_need': {'hunger': 2000, 'thirst': 1500}, 'travel_fatigue': 100,
    }
    assert context['person']['age'] == raw['age']
    assert context['person']['role'] == raw['role']
    assert context['clock']['elapsed_seconds'] == state['time']
    assert person == raw


@pytest.mark.parametrize(('field', 'value'), [
    ('patience', 11), ('patience', True), ('panic', 101), ('hunger', 2001),
    ('thirst', -1), ('fatigue', float('nan')),
])
def test_v5_projection_rejects_invalid_dimensionless_source_values(field, value):
    state = scenario_for_version(5, 17)
    person = state['people']['person_1']
    if field in ('patience',):
        person['traits'][field] = value
    elif field == 'panic':
        person[field] = value
    else:
        person['needs'][field] = value

    with pytest.raises(ValueError):
        functions_for_version(5)['perceive'](state, 'person_1')


def test_v5_projection_caps_fatigue_after_travel_slowdown_threshold():
    state = scenario_for_version(5, 17)
    state['people']['person_1']['needs']['fatigue'] = 160

    context = functions_for_version(5)['perceive'](state, 'person_1')

    assert context['person']['needs']['fatigue'] == 1.0


def test_v5_projection_rejects_a_stale_context_semantics_tag_in_snapshot():
    state = scenario_for_version(5, 17)
    state['configuration']['context_semantics_version'] = 'hotel-person-state-v1'

    with pytest.raises(ValueError, match='context semantics'):
        functions_for_version(5)['perceive'](state, 'person_1')


def test_v5_projection_rejects_undefined_dimensionless_traits():
    state = scenario_for_version(5, 17)
    state['people']['person_1']['traits']['charisma'] = 8

    with pytest.raises(ValueError, match='unsupported person traits'):
        functions_for_version(5)['perceive'](state, 'person_1')


def test_frozen_v5_request_sends_one_fixed_semantics_descriptor_to_score_and_choice():
    run_id = services.create_run(19)
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1'])
    request = Decision.objects.get(moment=moment).request
    run = SimulationRun.objects.get(pk=run_id)
    bodies = []

    def transport(endpoint, body, headers, timeout):
        bodies.append(json.loads(json.dumps(body)))
        if all(question['type'] == 'score' for question in body['questions'].values()):
            answers = {question_id: {
                'type': 'score', 'score': 0, 'confidence': 1,
                'probabilities': {'0': 1, '1': 0, '2': 0, '3': 0},
            } for question_id in body['questions']}
        else:
            question_id, question = next(iter(body['questions'].items()))
            choice = next(iter(question['criteria']))
            answers = {question_id: {
                'type': 'choice', 'choice': choice,
                'probabilities': {option: float(option == choice) for option in question['criteria']},
                'confidence': 1,
            }}
        return 200, {'model': 'jev-test', 'answers': answers, 'usage': {}}

    JevClient(route='openrouter', api_key='test', transport=transport).decide(request)

    assert run.initial_state['version'] == run.checkpoint['version'] == 5
    assert run.initial_state['configuration']['context_semantics_version'] == 'hotel-person-state-v2'
    assert request['simulation_version'] == 5
    assert request['context_semantics_version'] == 'hotel-person-state-v2'
    assert request['context']['decision_contract']['id'] == 'hotel-person-state-v2'
    score_envelopes = [json.loads(body['state'])['decision_envelope'] for body in bodies
                       if all(question['type'] == 'score' for question in body['questions'].values())]
    choice_envelopes = [json.loads(body['state'])['decision_envelope'] for body in bodies
                        if all(question['type'] == 'choice' for question in body['questions'].values())]
    assert score_envelopes and choice_envelopes
    assert all(envelope['decision_contract'] == request['context']['decision_contract']
               for envelope in score_envelopes + choice_envelopes)
    assert all('decision_contract' not in item for envelope in score_envelopes
               for item in envelope.get('candidates', []))
