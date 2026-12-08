import json

import pytest

from simulation.domain.versions import functions_for_version, scenario_for_version


def test_v10_snapshots_store_access_state_without_global_master_keys():
    state = scenario_for_version(10, 1701)

    assert state['version'] == 10
    assert state['configuration']['context_semantics_version'] == 'hotel-person-state-v8'
    assert state['room_access_requests'] == {}
    assert state['room_access_grants'] == {}
    assert all('master_key' not in person['possessions'] for person in state['people'].values())
    json.dumps(state)


def test_v9_snapshots_are_rejected_after_the_v10_cutover():
    with pytest.raises(ValueError, match='Unsupported snapshot version: 9'):
        functions_for_version(9)


def test_v10_jev_packet_explains_room_access_is_engine_enforced():
    handlers = functions_for_version(10)
    state = scenario_for_version(10, 1702)

    request = handlers['prepare_decisions'](state)[0]
    contract = request['context']['decision_contract']

    assert contract['id'] == 'hotel-person-state-v8'
    assert 'room_access' in contract['fields']
    assert 'engine' in contract['fields']['room_access']['effect']
    assert 'Jev' in contract['fields']['room_access']['effect']
