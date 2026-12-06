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
