from types import SimpleNamespace

from simulation.domain.versions import (CURRENT_SIMULATION_VERSION, scenario_for_version,
                                        functions_for_version)


def _run_first_choice(version):
    state = scenario_for_version(version, 42)
    domain = functions_for_version(version)
    request = domain['prepare_decisions'](state)[0]
    option = request['options'][0]
    request_id = f"0:{request['person_id']}"
    request['request_id'] = request_id
    decision = SimpleNamespace(request_id=request_id, request=request,
                               answer={'request_id': request_id, 'option_id': option['id']})
    resolved, events = domain['evolve_moment'](state, [decision])
    return resolved, events, request_id, option['id'], request


def test_current_rules_decision_emitted_events_have_exact_request_and_choice_links():
    resolved, events, request_id, option_id, request = _run_first_choice(CURRENT_SIMULATION_VERSION)

    assert resolved['version'] == CURRENT_SIMULATION_VERSION
    assert request['simulation_version'] == CURRENT_SIMULATION_VERSION
    assert request['context']['decision_contract']['simulation_version'] == CURRENT_SIMULATION_VERSION
    from simulation.jev import JevClient
    JevClient._validate_context_contract(request)
    assert events
    assert all(event['data']['decision_request_id'] == request_id for event in events)
    assert all(event['data']['decision_option_id'] == option_id for event in events)


def test_v14_replay_keeps_its_original_event_payload_shape():
    from simulation.domain.v14.scenario import generate_scenario_v14
    from simulation.domain.v14.scheduler import prepare_decisions_v14
    from simulation.domain.v14.simulation import evolve_moment_v14

    state = generate_scenario_v14(42)
    request = prepare_decisions_v14(state)[0]
    option = request['options'][0]
    request_id = f"0:{request['person_id']}"
    decision = SimpleNamespace(request_id=request_id, request=request,
                               answer={'request_id': request_id, 'option_id': option['id']})
    _, events = evolve_moment_v14(state, [decision])

    assert events
    assert all('decision_request_id' not in event.get('data', {}) for event in events)
    assert all('decision_option_id' not in event.get('data', {}) for event in events)


def test_bootstrap_rules_version_is_registered_and_preserves_v15_contract():
    from simulation.domain.versions import functions_for_version, scenario_for_version

    state = scenario_for_version(17, 42)
    domain = functions_for_version(17)
    assert state['version'] == domain['simulation_version'] == 17
    request = domain['prepare_decisions'](state)[0]
    assert request['simulation_version'] == 17
    assert request['context_semantics_version'] == 'hotel-person-state-v17'
    assert request['context']['decision_contract']['id'] == 'hotel-person-state-v17'
    assert request['context']['decision_contract']['simulation_version'] == 17
    from simulation.jev import JevClient
    JevClient._validate_context_contract(request)
    resolved, events = domain['evolve_moment'](state, [])
    assert resolved['version'] == 17
