from collections import Counter, defaultdict

from simulation.domain.randomness import restore
from simulation.domain.versions import functions_for_version, scenario_for_version
from simulation.domain.v4.scenario import generate_scenario_v4


def test_version_8_builds_the_declared_guest_parties_and_age_bands():
    state = scenario_for_version(14, 812)
    people = state['people']
    guests = [person for person in people.values() if person['role'] == 'guest']
    staff = [person for person in people.values() if person['role'] != 'guest']

    assert len(people) == 100
    assert set(people) == {f'person_{index}' for index in range(1, 101)}
    assert len(guests) == 80
    assert len(staff) == 20
    assert all(person['age'] >= 18 for person in staff)
    assert all(person['given_name'] and person['surname'] for person in people.values())
    assert all(person['name'] == f"{person['given_name']} {person['surname']}"
               for person in people.values())
    assert len({person['given_name'] for person in people.values()}) >= 30
    assert len({person['name'] for person in people.values()}) == len(people)
    assert {person['gender'] for person in people.values()} <= {'female', 'male', 'nonbinary'}

    parties = defaultdict(list)
    for person in guests:
        parties[person['party_id']].append(person)
    assert Counter(map(len, parties.values())) == Counter({1: 12, 2: 18, 3: 8, 4: 2})
    assert len({person['bedroom'] for person in guests}) == 40
    guest_rooms = {person['bedroom'] for person in guests}
    for party_members in parties.values():
        assert len({person['location'] for person in party_members}) == 1
        assert len({person['bedroom'] for person in party_members}) == 1
    for person in guests:
        other_guest_rooms = guest_rooms - {person['bedroom']}
        assert person['bedroom'] in person['known_locations']
        assert not other_guest_rooms.intersection(person['known_locations'])
    guest_requests = [request for request in functions_for_version(14)['prepare_decisions'](state)
                      if people[request['person_id']]['role'] == 'guest']
    for request in guest_requests:
        other_guest_rooms = guest_rooms - {people[request['person_id']]['bedroom']}
        assert not any(option.get('target') in other_guest_rooms for option in request['options'])
    for person in people.values():
        assert person['location'] in person['known_locations']
        assert all(edge['from'] in person['known_locations'] and edge['to'] in person['known_locations']
                   for edge in person['known_connections'])

    children = [person for person in guests if person['age'] < 18]
    assert len(children) == 15
    assert Counter((0 if person['age'] <= 6 else 1 if person['age'] <= 12 else 2)
                   for person in children) == Counter({0: 5, 1: 5, 2: 5})
    for child in children:
        assert child['guardians']
        for guardian_id in child['guardians']:
            guardian = people[guardian_id]
            assert guardian['age'] >= 18
            assert guardian['party_id'] == child['party_id']
            assert child['id'] in guardian['dependents']


def test_version_8_keeps_infection_pair_together_and_limits_shared_surnames_to_relatives():
    state = scenario_for_version(14, 812)
    people = state['people']
    infected, companion = people['person_1'], people['person_2']

    assert infected['infection']['status'] == 'bitten'
    assert infected['age'] >= 18 and companion['age'] >= 18
    assert infected['bedroom'] == companion['bedroom']
    assert infected['party_id'] == companion['party_id']
    assert infected['relationships'] and companion['relationships']

    surname_owners = defaultdict(list)
    for person in people.values():
        surname_owners[person['surname'].casefold()].append(person)
    for owners in surname_owners.values():
        for index, owner in enumerate(owners):
            for other in owners[index + 1:]:
                assert owner['party_id'] is not None
                assert owner['party_id'] == other['party_id']
                assert any(edge['person_id'] == other['id'] for edge in owner['relationships'])

    strained = [relation for owner in people.values() for relation in owner['relationships']
                if 'argument' in relation['description'] or 'disagreement' in relation['description']]
    assert len(strained) >= 2
    assert all(relation['trust'] <= 5 for relation in strained)

    for owner in people.values():
        for relation in owner['relationships']:
            assert 1 <= relation['trust'] <= 10
            assert relation['importance'] == 0.5
            assert relation['importance_source'] == 'neutral_initialization'
            assert relation['relationship_role']
            assert relation['description']


def test_version_8_seed_replays_population_and_background_without_advancing_world_randomness():
    first = scenario_for_version(14, 812)
    second = scenario_for_version(14, 812)
    another_seed = scenario_for_version(14, 813)
    legacy = generate_scenario_v4(812)

    assert first == second
    assert [(person['name'], person['age'], person['gender']) for person in first['people'].values()] != [
        (person['name'], person['age'], person['gender']) for person in another_seed['people'].values()]
    assert first['configuration']['population_generator'] == {
        'id': 'survival-simulator-v8-population', 'faker_version': '40.69.0'}
    assert restore(first['random_state']).random() == restore(legacy['random_state']).random()


def test_version_8_stores_owner_scoped_background_with_shared_ids_and_prestart_times():
    state = scenario_for_version(14, 812)
    people = state['people']
    shared = defaultdict(list)

    for person in people.values():
        assert person['history']
        assert all(item['provenance'] == 'generated_background' for item in person['history'])
        assert all(item['time'] < 0 for item in person['history'])
        assert [item['time'] for item in person['history']] == sorted(item['time'] for item in person['history'])
        for item in person['history']:
            assert set(item['participants']) >= {person['id']}
            if len(item['participants']) > 1:
                shared[item['event_id']].append((person['id'], item))

    assert shared
    for event_id, rows in shared.items():
        participant_sets = {tuple(row['participants']) for _, row in rows}
        assert len(participant_sets) == 1
        participants = set(next(iter(participant_sets)))
        assert {owner_id for owner_id, _ in rows} == participants
        assert all(row['event_id'] == event_id for _, row in rows)
        assert len({people[owner_id]['party_id'] for owner_id in participants}) == 1
