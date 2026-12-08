import pytest

from simulation.domain.versions import (CURRENT_SIMULATION_VERSION,
                                        SUPPORTED_SIMULATION_VERSIONS,
                                        functions_for_version, scenario_for_version)


def test_v12_is_the_single_registered_snapshot_and_context_contract():
    assert CURRENT_SIMULATION_VERSION == 12
    assert SUPPORTED_SIMULATION_VERSIONS == (12,)
    state = scenario_for_version(12, 42)
    handler = functions_for_version(12)

    assert state['version'] == 12
    assert state['configuration']['context_semantics_version'] == handler['context_semantics_version']
    assert handler['simulation_version'] == 12
    with pytest.raises(ValueError, match='Unsupported snapshot version: 11'):
        functions_for_version(11)


def test_scenario_defines_stable_location_offerings_without_leaking_world_availability():
    state = scenario_for_version(12, 42)
    offerings = {offering['id']: offering for offering in state['location_offerings']}

    public = {'restaurant_meal', 'restaurant_drink', 'lounge_drink', 'lounge_television',
              'lounge_games', 'staff_rest'}
    bedroom = {f"{room}_{activity}" for index in range(1, 41)
               for room in [f'bedroom_{index}'] for activity in ('rest', 'sleep', 'reading')}
    assert set(offerings) == public | bedroom
    assert all(offering['duration_seconds'] > 0 for offering in offerings.values())
    assert offerings['restaurant_meal']['resource_costs'] == {'food': 1}
    assert offerings['restaurant_drink']['resource_costs'] == {'water_litres': 1}
    assert offerings['lounge_television']['requires_power'] is True
    assert offerings['bedroom_1_sleep']['effects'] == {'fatigue': -100}
    assert offerings['bedroom_1_reading']['effects'] == {'recreation': -35}
    assert offerings['restaurant_meal']['need_thresholds'] == {'hunger': 150}
    assert offerings['lounge_games']['location_id'] == 'lounge'
    assert state['resources']['food'] == 2100
    assert state['resources']['water_litres'] == 3000
    assert all('available' not in item and 'stock' not in item
               for item in offerings.values())
    assert all('food' not in person['known_offerings'][0]
               for person in state['people'].values() if person['known_offerings'])


def test_offering_knowledge_is_public_or_owner_scoped_and_sourced():
    state = scenario_for_version(12, 42)
    by_id = {person['id']: person for person in state['people'].values()}
    public = {'restaurant_meal', 'restaurant_drink', 'lounge_drink',
              'lounge_television', 'lounge_games'}

    for person in by_id.values():
        known = {item['offering_id']: item for item in person['known_offerings']}
        assert public.issubset(known)
        assert all(item['source'] and item['observed_at'] == 0 for item in known.values())
        assert 'offering_observations' in person
    all_bedroom_offerings = {f'bedroom_{index}_{activity}' for index in range(1, 41)
                             for activity in ('rest', 'sleep', 'reading')}
    for guest in (person for person in by_id.values() if person['role'] == 'guest'):
        known = {item['offering_id'] for item in guest['known_offerings']}
        expected = {f"{guest['bedroom']}_{activity}" for activity in ('rest', 'sleep', 'reading')}
        assert expected.issubset(known)
        assert not (known & {offering_id for offering_id in all_bedroom_offerings
                             if offering_id not in expected})
    for staff in (person for person in by_id.values() if person['role'] != 'guest'):
        known = {item['offering_id'] for item in staff['known_offerings']}
        assert 'staff_rest' in known
        assert not any(item.startswith('bedroom_') for item in known)


def test_jev_context_projects_only_known_offerings_not_live_stock_or_power():
    state = scenario_for_version(12, 42)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person['bedroom'] == 'bedroom_1')
    state['resources']['food'] = 0
    state['resources']['water_litres'] = 0
    state['resources']['power'] = False

    context = functions_for_version(12)['perceive'](state, guest['id'])
    known = {item['id'] for item in context['known_offerings']}

    assert {'restaurant_meal', 'lounge_television', 'bedroom_1_sleep'} <= known
    assert not any(item.startswith('bedroom_2_') for item in known)
    assert context['offering_observations'] == {}
    assert all('available' not in item and 'stock' not in item and 'power_state' not in item
               for item in context['known_offerings'])


def test_v12_needs_have_bounded_seeded_values_and_an_explicit_normalized_scale():
    state = scenario_for_version(12, 42)
    contract = functions_for_version(12)['perceive'](state, 'person_1')['decision_contract']
    recreation = contract['fields']['person.needs.recreation']

    assert all(200 <= person['needs']['hunger'] <= 450 for person in state['people'].values())
    assert all(100 <= person['needs']['thirst'] <= 300 for person in state['people'].values())
    assert all(0 <= person['needs']['fatigue'] <= 15 for person in state['people'].values())
    assert all(0 <= person['needs']['recreation'] <= 10 for person in state['people'].values())
    assert state['configuration']['need_rates_per_hour'] == {
        'hunger': 60, 'thirst': 35, 'fatigue': 5, 'recreation': 3}
    assert state['configuration']['urgent_need_thresholds'] == {
        'hunger': 500, 'thirst': 400, 'fatigue': 100, 'recreation': 30}
    assert recreation['range'] == [0, 1]
    assert recreation['source_range'] == [0, 100]
    assert recreation['normalization'] == 'raw / 100'
    assert 'unmet leisure' in recreation['direction']
