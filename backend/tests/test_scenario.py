from collections import Counter

from simulation.domain.scenario import generate_scenario


def test_generated_hotel_population_and_relationships_are_coherent():
    world = generate_scenario(17)
    people = world['people']
    assert len(people) == 100
    assert Counter(p['role'] for p in people.values()) == {
        'guest': 80, 'manager': 1, 'receptionist': 3, 'kitchen': 4,
        'restaurant': 3, 'housekeeping': 4, 'maintenance': 2,
        'security': 2, 'first_aid': 1,
    }
    bitten = [p for p in people.values() if p['infection']['status'] == 'bitten']
    assert len(bitten) == 1
    guest = bitten[0]
    assert any(item['kind'] == 'bitten' and item['source'] == 'experienced' for item in guest['knowledge'])
    companion = people[guest['relationships'][0]['person_id']]
    assert guest['location'] == companion['location'] == guest['bedroom'] == companion['bedroom']
    assert any(r['person_id'] == guest['id'] for r in companion['relationships'])
    assert 4 * 3600 <= guest['infection']['turn_at'] <= 30 * 3600
    for person in people.values():
        assert person['location'] in world['locations']
        for relation in person['relationships']:
            assert any(r['person_id'] == person['id'] for r in people[relation['person_id']]['relationships'])
    for edge in world['connections']:
        assert edge['from'] in world['locations'] and edge['to'] in world['locations']


def test_generation_is_repeatable_and_seed_changes_the_population():
    assert generate_scenario(17) == generate_scenario(17)
    assert generate_scenario(17) != generate_scenario(18)


def test_guests_include_individuals_and_groups_in_multiple_evening_locations():
    state = generate_scenario(17)
    guests = [p for p in state['people'].values() if p['role'] == 'guest']
    assert any(not person['relationships'] for person in guests)
    assert any(len(person['relationships']) > 1 for person in guests)
    assert len({person['location'] for person in guests}) > 3
    assert any(person['skills'] for person in guests)
    assert len({person['priorities'][0] for person in guests}) > 1
