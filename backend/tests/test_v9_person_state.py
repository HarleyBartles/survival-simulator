import copy
from copy import deepcopy
import json

import pytest

from simulation import services
from simulation.domain.versions import CURRENT_SIMULATION_VERSION, functions_for_version, scenario_for_version
from simulation.domain.v14.scheduler import prepare_decisions_v14
from simulation.jev import JevClient
from simulation.models import Decision, SimulationRun


pytestmark = pytest.mark.django_db(transaction=True)


def test_v12_is_the_current_registered_person_state_contract():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 17)
    domain = functions_for_version(CURRENT_SIMULATION_VERSION)

    assert CURRENT_SIMULATION_VERSION == domain['simulation_version'] == state['version']
    assert state['configuration']['context_semantics_version'] == 'hotel-person-state-v14'
    assert domain['context_semantics_version'] == 'hotel-person-state-v14'
    assert domain['decision_context_mode'] == 'jev_choice_v2'


def test_v12_projection_normalizes_modeled_values_and_preserves_engine_state():
    state = scenario_for_version(14, 17)
    person = state['people']['person_1']
    person['traits'] = {'risk_tolerance': 1, 'trust': 10, 'assertiveness': 5,
                        'patience': 1, 'composure': 10}
    person['panic'] = 50
    person['needs'] = {'hunger': 500, 'thirst': 400, 'fatigue': 100, 'stress': 0}
    person['relationships'] = [{'person_id': 'person_2', 'kind': 'companion', 'trust': 7,
                                'importance': 0.75}]
    raw = copy.deepcopy(person)

    context = functions_for_version(14)['perceive'](state, 'person_1')

    assert context['person']['traits'] == {
        'risk_tolerance': 0.0, 'trust': 1.0, 'assertiveness': 0.444,
        'patience': 0.0, 'composure': 1.0,
    }
    assert context['person']['panic'] == 0.5
    assert context['person']['needs'] == {'hunger': 0.25, 'thirst': 0.267, 'fatigue': 1.0}
    assert context['relationships'] == [{'person_id': 'person_2', 'kind': 'companion',
                                         'trust': 0.667, 'importance': 0.75,
                                         'owner_person_id': 'person_1'}]
    assert context['decision_contract']['id'] == 'hotel-person-state-v14'
    assert context['decision_contract']['thresholds'] == {
        'urgent_need': {'hunger': 500, 'thirst': 400, 'fatigue': 100, 'recreation': 30},
        'fatal_need': {'hunger': 2000, 'thirst': 1500}, 'travel_fatigue': 100,
    }
    assert context['person']['age'] == raw['age']
    assert context['person']['given_name'] == raw['given_name']
    assert context['person']['surname'] == raw['surname']
    assert context['person']['family_role'] == raw['family_role']
    assert context['person']['guardians'] == raw['guardians']
    assert context['person']['dependents'] == raw['dependents']
    assert context['person']['role'] == raw['role']
    assert context['decision_contract']['fields']['person.gender']['values'] == ['female', 'male', 'nonbinary']
    assert context['clock']['elapsed_seconds'] == state['time']
    assert person == raw


@pytest.mark.parametrize(('field', 'value'), [
    ('patience', 11), ('patience', True), ('panic', 101), ('hunger', 2001),
    ('thirst', -1), ('fatigue', float('nan')),
])
def test_v12_projection_rejects_invalid_dimensionless_source_values(field, value):
    state = scenario_for_version(14, 17)
    person = state['people']['person_1']
    if field in ('patience',):
        person['traits'][field] = value
    elif field == 'panic':
        person[field] = value
    else:
        person['needs'][field] = value

    with pytest.raises(ValueError):
        functions_for_version(14)['perceive'](state, 'person_1')


@pytest.mark.parametrize(('field', 'value'), [
    ('age', True), ('age', -1), ('gender', 'unknown'), ('family_role', 'unrelated'),
])
def test_v12_projection_rejects_undefined_family_profile_values(field, value):
    state = scenario_for_version(14, 17)
    state['people']['person_1'][field] = value

    with pytest.raises(ValueError):
        functions_for_version(14)['perceive'](state, 'person_1')


def test_person_context_contains_only_background_for_its_owner_and_known_party():
    state = scenario_for_version(14, 812)
    context = functions_for_version(14)['perceive'](state, 'person_1')
    unrelated = state['people']['person_3']
    unrelated_event_ids = {item['event_id'] for item in unrelated['history']}

    assert context['history']
    assert all('person_1' in item['participants'] for item in context['history'])
    assert not unrelated_event_ids.intersection(item['event_id'] for item in context['history'])


def test_person_context_contains_only_background_for_its_owner_and_known_party():
    state = scenario_for_version(14, 812)
    context = functions_for_version(14)['perceive'](state, 'person_1')
    unrelated = state['people']['person_3']
    unrelated_event_ids = {item['event_id'] for item in unrelated['history']}

    assert context['history']
    assert all('person_1' in item['participants'] for item in context['history'])
    assert not unrelated_event_ids.intersection(item['event_id'] for item in context['history'])


def test_v12_projection_caps_fatigue_after_travel_slowdown_threshold():
    state = scenario_for_version(14, 17)
    state['people']['person_1']['needs']['fatigue'] = 160

    context = functions_for_version(14)['perceive'](state, 'person_1')

    assert context['person']['needs']['fatigue'] == 1.0


def test_v12_projection_rejects_a_stale_context_semantics_tag_in_snapshot():
    state = scenario_for_version(14, 17)
    state['configuration']['context_semantics_version'] = 'hotel-person-state-v1'

    with pytest.raises(ValueError, match='context semantics'):
        functions_for_version(14)['perceive'](state, 'person_1')


def test_v12_projection_rejects_undefined_dimensionless_traits():
    state = scenario_for_version(14, 17)
    state['people']['person_1']['traits']['charisma'] = 8

    with pytest.raises(ValueError, match='unsupported person traits'):
        functions_for_version(14)['perceive'](state, 'person_1')


@pytest.mark.parametrize('importance', [True, -0.01, 1.01, float('nan')])
def test_v12_projection_rejects_invalid_relationship_importance(importance):
    state = scenario_for_version(14, 17)
    state['people']['person_1']['relationships'][0]['importance'] = importance

    with pytest.raises(ValueError, match='relationship importance'):
        functions_for_version(14)['perceive'](state, 'person_1')


def test_live_v8_request_uses_one_direct_choice_with_relationship_scale_contract():
    run_id = services.create_run(19)
    services.resume_run(run_id)
    moment = services.prepare_moment(run_id, person_ids=['person_1'])
    request = Decision.objects.get(moment=moment).request
    run = SimulationRun.objects.get(pk=run_id)
    bodies = []

    def transport(endpoint, body, headers, timeout):
        bodies.append(json.loads(json.dumps(body)))
        question_id, question = next(iter(body['questions'].items()))
        choice = next(iter(question['criteria']))
        answers = {question_id: {
            'type': 'choice', 'choice': choice,
            'probabilities': {option: float(option == choice) for option in question['criteria']},
            'confidence': 1,
        }}
        return 200, {'model': 'jev-test', 'answers': answers, 'usage': {}}

    JevClient(route='openrouter', api_key='test', transport=transport).decide(request)

    assert run.initial_state['version'] == run.checkpoint['version'] == CURRENT_SIMULATION_VERSION
    assert run.initial_state['configuration']['context_semantics_version'] == 'hotel-person-state-v14'
    assert request['simulation_version'] == CURRENT_SIMULATION_VERSION
    assert request['context_semantics_version'] == 'hotel-person-state-v14'
    assert request['context']['decision_contract']['id'] == 'hotel-person-state-v14'
    assert request['context']['decision_contract']['simulation_version'] == CURRENT_SIMULATION_VERSION
    assert len(bodies) == 1
    assert [question['type'] for question in bodies[0]['questions'].values()] == ['choice']
    assert bodies[0]['questions'][request['id']]['criteria'] == {
        option['id']: option['label'] for option in request['options']}
    projected = json.loads(bodies[0]['state'])
    assert projected['decision_contract'] == request['context']['decision_contract']
    assert projected['decision_contract']['fields']['relationships[].importance']['range'] == [0, 1]
    assert projected['relationships']
    assert all(item['importance'] == 0.5 for item in projected['relationships'])


def test_v12_summarizes_old_history_and_keeps_recent_events_exact():
    state = scenario_for_version(14, 17)
    person = state['people']['person_1']
    person['history'] = [{'id': f'history-{index}', 'event_id': f'event-{index}', 'time': index,
                          'kind': 'heard_noise', 'description': 'Heard a noise',
                          'participants': ['person_2'], 'provenance': 'simulation'}
                         for index in range(1, 36)]

    context = functions_for_version(14)['perceive'](state, 'person_1')

    summaries = [item for item in context['history'] if item['kind'] == 'history_summary']
    assert len(summaries) == 1
    assert summaries[0]['record_count'] == 5
    assert summaries[0]['summary_kind'] == 'heard_noise'
    assert summaries[0]['first_time'] == 1
    assert summaries[0]['last_time'] == 5
    assert summaries[0]['participants'] == ['person_2']
    assert 'source_event_ids' not in summaries[0]
    assert [item['event_id'] for item in context['history'][-30:]] == [f'event-{index}' for index in range(6, 36)]


def test_live_choice_with_large_history_fits_the_provider_request_limit():
    state = scenario_for_version(14, 317)
    person = state['people']['person_1']
    original = [{'id': f'history-{index}', 'event_id': f'event-{index}', 'time': index,
                 'kind': f'observed_kind_{index % 20}', 'outcome': f'outcome_{index % 3}',
                 'description': f'Observed a detailed change involving person_{(index % 99) + 1}.',
                 'participants': [person['id'], f'person_{(index % 99) + 1}'],
                 'location': f'location_{index % 17}', 'provenance': 'simulation'}
                for index in range(700)]
    expected_history = deepcopy(original)
    person['history'] = original
    request = next(item for item in prepare_decisions_v14(state)
                   if item['person_id'] == person['id'])
    request['id'] = 'context-size-test'
    bodies = []

    def transport(endpoint, body, headers, timeout):
        bodies.append(json.loads(json.dumps(body)))
        question_id, question = next(iter(body['questions'].items()))
        choice = next(iter(question['criteria']))
        return 200, {'model': 'jev-test', 'answers': {question_id: {
            'type': 'choice', 'choice': choice,
            'probabilities': {option: float(option == choice) for option in question['criteria']},
            'confidence': 1}}, 'usage': {}}

    client = JevClient(route='openrouter', api_key='test', transport=transport)
    client.decide(request)
    projected = json.loads(bodies[0]['state'])

    assert len(bodies) == 1
    assert len(json.dumps(bodies[0], ensure_ascii=False).encode()) <= client.request_byte_limit
    assert bodies[0]['questions'][request['id']]['criteria'] == {
        option['id']: option['label'] for option in request['options']}
    assert [item['event_id'] for item in projected['history'][-30:]] == [
        f'event-{index}' for index in range(670, 700)]
    assert len(projected['history']) < 100
    assert person['history'] == expected_history
