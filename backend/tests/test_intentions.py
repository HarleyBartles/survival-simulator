from importlib.util import find_spec


def _v2_api():
    assert find_spec('simulation.domain.v2') is not None, 'Version-2 simulation domain is missing'
    from simulation.domain.v2.intentions import summarize_attempts
    from simulation.domain.v2.perception import perceive_v2
    from simulation.domain.v2.scenario import generate_scenario_v2
    return generate_scenario_v2, perceive_v2, summarize_attempts


def test_seeded_scenario_assigns_deterministic_initial_intentions_without_provider_calls():
    generate_scenario_v2, _, _ = _v2_api()
    first = generate_scenario_v2(17)
    second = generate_scenario_v2(17)
    other = generate_scenario_v2(18)

    assert first == second
    assert first != other
    assert first['version'] == 2
    assert len(first['people']) == 100
    assert first['people']['person_1']['infection']['status'] == 'bitten'
    assert any(item['person_id'] == 'person_2' for item in first['people']['person_1']['relationships'])
    assert all(person.get('intention', {}).get('status') == 'active' for person in first['people'].values())
    assert all(person.get('activity') is None for person in first['people'].values())
    assert len({person['intention']['kind'] for person in first['people'].values()
                if person['role'] == 'guest'}) > 1

    from simulation.domain.versions import CURRENT_SIMULATION_VERSION, scenario_for_version
    current = scenario_for_version(CURRENT_SIMULATION_VERSION, 17)
    assert current['version'] == CURRENT_SIMULATION_VERSION == 13
    assert current != scenario_for_version(CURRENT_SIMULATION_VERSION, 18)
    assert current['configuration']['start_time_seconds'] == 18 * 60 * 60
    import pytest
    with pytest.raises(ValueError, match='Unsupported snapshot version'):
        scenario_for_version(2, 17)


def test_guest_and_staff_context_expose_only_their_known_hotel_spaces():
    generate_scenario_v2, perceive_v2, _ = _v2_api()
    state = generate_scenario_v2(17)
    guest_context = perceive_v2(state, 'person_1')
    guest = state['people']['person_1']
    manager_id = next(person_id for person_id, person in state['people'].items() if person['role'] == 'manager')
    manager_context = perceive_v2(state, manager_id)

    assert guest['bedroom'] in guest['known_locations']
    assert 'lobby' in guest['known_locations']
    assert 'kitchen' not in guest['known_locations']
    assert not any(place.startswith('bedroom_') and place != guest['bedroom']
                   for place in guest_context['known_locations'])
    assert 'kitchen' in state['people'][manager_id]['known_locations']
    assert guest_context['known_locations'] == guest['known_locations']
    assert 'first_aid_kits' not in guest_context
    other = next(person for person in state['people'].values() if person['id'] != 'person_1')
    other['infection'] = {'status': 'bitten', 'turn_at': 100}
    other['location'] = guest['location']
    assert all('infection' not in visible for visible in perceive_v2(state, 'person_1')['people_here'])
    assert manager_context['known_locations'] == state['people'][manager_id]['known_locations']


def test_attempt_summary_retains_counts_and_distinguishes_delivery_from_failure():
    _, _, summarize_attempts = _v2_api()
    attempts = [
        {'intention_id': 'intent-1', 'approach': 'ask_reception', 'target': 'reception',
         'time': index * 10, 'outcome': 'delivered' if index == 4 else 'unattended',
         'observed_change': None}
        for index in range(5)
    ]

    summary = summarize_attempts(attempts, 'intent-1', 'ask_reception', 'reception')

    assert summary['attempt_count'] == 5
    for count in (2, 3, 4, 5):
        assert summarize_attempts(attempts[:count], 'intent-1', 'ask_reception',
                                  'reception')['attempt_count'] == count
    assert summary['last_attempt_at'] == 40
    assert summary['last_outcome'] == 'delivered'
    assert summary['failed_delivery_count'] == 4
    assert summary['successful_delivery_count'] == 1
    assert summary['outcomes'] == ['unattended', 'unattended', 'unattended', 'unattended', 'delivered']


def test_approach_menu_is_structured_and_target_specific():
    generate_scenario_v2, _, _ = _v2_api()
    from simulation.domain.v2.intentions import available_decisions_v2

    state = generate_scenario_v2(17)
    person = state['people']['person_1']
    person['intention'] = {'id': 'intent-road', 'kind': 'road_information', 'target': 'road',
                           'status': 'active', 'started_at': 0, 'reason': 'storm uncertainty'}

    options = available_decisions_v2(state, person['id'])

    assert options
    assert all({'id', 'label', 'kind'} <= option.keys() for option in options)
    assert any(option.get('approach') == 'ask_reception' and option.get('target') == 'reception'
               for option in options)
    assert not any(option.get('target') == 'bedroom_2' for option in options)


def test_first_aid_staff_can_follow_known_route_from_staff_room_to_reception():
    generate_scenario_v2, _, _ = _v2_api()
    from simulation.domain.v2.travel import _known_route

    state = generate_scenario_v2(17)
    first_aid = next(person for person in state['people'].values() if person['role'] == 'first_aid')

    assert first_aid['location'] == 'staff'
    assert _known_route(state, first_aid, 'reception') == ['kitchen', 'restaurant', 'lobby', 'reception']
    first_aid['intention'] = {'id': 'intent-help', 'kind': 'help', 'status': 'active'}
    from simulation.domain.v2.intentions import available_decisions_v2
    for option in available_decisions_v2(state, first_aid['id']):
        target = option.get('target')
        if target in state['locations']:
            assert _known_route(state, first_aid, target) is not None


def test_hidden_people_are_not_visible_or_offered_as_conversation_targets():
    generate_scenario_v2, perceive_v2, _ = _v2_api()
    from simulation.domain.v2.intentions import available_decisions_v2

    state = generate_scenario_v2(17)
    observer, hidden = state['people']['person_1'], state['people']['person_2']
    observer['location'] = hidden['location'] = 'lobby'
    observer['intention'] = {'id': 'intent-road', 'kind': 'road_information', 'target': None,
                             'status': 'active', 'started_at': 0, 'reason': 'Check the road'}
    hidden['hidden'] = True

    context = perceive_v2(state, observer['id'])
    options = available_decisions_v2(state, observer['id'])

    assert all(person['id'] != hidden['id'] for person in context['people_here'])
    assert not any(option.get('target') == hidden['id'] for option in options)
