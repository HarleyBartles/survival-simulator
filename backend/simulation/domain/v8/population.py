"""Seeded family identities and owner-scoped background for version 8."""

import hashlib
from importlib.metadata import version
import random

from faker import Faker

from ..v2.perception import known_places_for


POPULATION_GENERATOR_ID = 'survival-simulator-v8-population'
GENDERS = ('female', 'male', 'nonbinary')


def _seeded_generators(seed):
    seed_material = f'{POPULATION_GENERATOR_ID}:{seed}'.encode('utf-8')
    population_seed = int.from_bytes(hashlib.sha256(seed_material).digest(), 'big')
    fake = Faker(['en_GB', 'en_US', 'en_CA', 'en_AU'], use_weighting=False)
    fake.seed_instance(population_seed)
    return fake, random.Random(population_seed)


def _party_specs(rng):
    specs = [{'kind': 'partner_family', 'adults': 2, 'children': 0}]
    specs.extend({'kind': 'parent_child', 'adults': 1, 'children': 1} for _ in range(5))
    specs.extend({'kind': 'family', 'adults': 2, 'children': 1} for _ in range(6))
    specs.extend({'kind': 'family', 'adults': 2, 'children': 2} for _ in range(2))
    specs.extend({'kind': 'solo', 'adults': 1, 'children': 0} for _ in range(12))
    adult_pairs = ['partner_family'] * 5 + ['friends'] * 7
    rng.shuffle(adult_pairs)
    specs.extend({'kind': kind, 'adults': 2, 'children': 0} for kind in adult_pairs)
    specs.extend({'kind': 'friends', 'adults': 3, 'children': 0} for _ in range(2))
    return specs


def _unique_surname(fake):
    return fake.unique.last_name()


def _add_history(person, event_id, kind, time, participants, description):
    person['history'].append({
        'id': f"history-{event_id}-{person['id']}", 'event_id': event_id, 'kind': kind,
        'time': time, 'participants': sorted(participants),
        'provenance': 'generated_background', 'description': description,
    })


def _relationship_description(rng, relation_role, strained):
    if strained:
        options = (
            'cares about them but is upset after their disagreement',
            'still cares for them but keeps some distance after an argument',
        )
    elif relation_role in ('parent', 'child'):
        options = ('close and protective', 'usually supportive and dependable')
    elif relation_role == 'partner':
        options = ('close and affectionate', 'usually supportive and dependable')
    elif relation_role == 'sibling':
        options = ('close despite occasional rivalry', 'usually supportive and familiar')
    else:
        options = ('a trusted friend', 'usually gets along well')
    return rng.choice(options)


def _relationship_trust(rng, strained):
    return rng.randint(2, 5) if strained else rng.randint(5, 10)


def _add_relationship(people, owner_id, target_id, role, care_role, rng, strained):
    people[owner_id]['relationships'].append({
        'person_id': target_id, 'kind': 'companion', 'relationship_role': role,
        'care_role': care_role, 'trust': _relationship_trust(rng, strained),
        'importance': 0.5, 'importance_source': 'neutral_initialization',
        'description': _relationship_description(rng, role, strained),
    })


def _connect_party(people, member_ids, guardian_ids, child_ids, kind, rng, strained_pair):
    guardians = set(guardian_ids)
    children = set(child_ids)
    for owner_id in member_ids:
        owner = people[owner_id]
        owner['guardians'] = sorted(guardians - {owner_id}) if owner_id in children else []
        owner['dependents'] = sorted(children) if owner_id in guardians else []
        owner['relationships'] = []
        for target_id in member_ids:
            if owner_id == target_id:
                continue
            if owner_id in guardians and target_id in children:
                role, care_role = 'child', 'guardian'
            elif owner_id in children and target_id in guardians:
                role, care_role = 'parent', 'dependent'
            elif owner_id in children and target_id in children:
                role, care_role = 'sibling', None
            elif kind in ('partner_family', 'family') and owner_id in guardians and target_id in guardians:
                role, care_role = 'partner', None
            elif kind == 'partner_family':
                role, care_role = 'partner', None
            elif kind in ('friends', 'solo'):
                role, care_role = 'friend', None
            else:
                role, care_role = 'friend', None
            pair = frozenset((owner_id, target_id))
            _add_relationship(people, owner_id, target_id, role, care_role, rng,
                              pair == strained_pair)


def _set_guest_intentions(state, rng):
    replacement_kinds = ('rest', 'food_water', 'road_information', 'safety')
    reasons = {'rest': 'Tired from travel and the storm delay',
               'food_water': 'Get something to eat or drink',
               'road_information': 'Find out whether the road is open',
               'safety': 'Feel secure while the storm passes'}
    people = state['people']
    for person in people.values():
        companion_ids = [item['person_id'] for item in person['relationships']
                         if item.get('kind') == 'companion']
        person['known_person_locations'] = {
            target_id: people[target_id]['location'] for target_id in companion_ids
        }
        intention = person.get('intention') or {}
        if person['role'] != 'guest' or intention.get('kind') != 'companionship':
            continue
        if companion_ids:
            intention['target'] = rng.choice(companion_ids)
        else:
            kind = rng.choice(replacement_kinds)
            intention.update({'kind': kind, 'target': None, 'reason': reasons[kind]})


def _record_party_background(people, party_id, member_ids, kind, rng, strained_pair):
    participants = sorted(member_ids)
    shared_time = -86400 - rng.randint(0, 3600)
    event_id = f'background-{party_id}-shared'
    if len(participants) < 2:
        return
    description = ('They travelled to the hotel together before the storm worsened.'
                   if kind != 'friends' else 'They travelled to the hotel together as friends.')
    shared_kind = 'shared_family_memory' if kind in ('partner_family', 'parent_child', 'family') else 'shared_companion_memory'
    for person_id in participants:
        _add_history(people[person_id], event_id, shared_kind, shared_time, participants, description)
    if strained_pair:
        pair = sorted(strained_pair)
        disagreement_id = f'background-{party_id}-disagreement'
        disagreement_time = -rng.randint(3600, 7200)
        disagreement = 'They argued during the drive but remained together.'
        for person_id in pair:
            _add_history(people[person_id], disagreement_id, 'shared_disagreement',
                         disagreement_time, pair, disagreement)


def _refresh_knowledge_maps(state):
    for person in state['people'].values():
        person['known_locations'] = known_places_for(state, person)
        known = set(person['known_locations'])
        person['known_connections'] = [
            {'from': edge['from'], 'to': edge['to']}
            for edge in state['connections']
            if edge['from'] in known and edge['to'] in known
        ]


def build_population(state, seed):
    """Assign identities, relationships and background without using world RNG."""
    fake, rng = _seeded_generators(seed)
    people = state['people']
    specs = _party_specs(rng)
    child_ages = ([rng.randint(0, 6) for _ in range(5)]
                  + [rng.randint(7, 12) for _ in range(5)]
                  + [rng.randint(13, 17) for _ in range(5)])
    rng.shuffle(child_ages)
    child_age_index = 0
    guest_index = 1

    for party_number, spec in enumerate(specs, 1):
        party_id = f'party_{party_number:02d}'
        bedroom = f'bedroom_{party_number}'
        member_count = spec['adults'] + spec['children']
        member_ids = [f'person_{index}' for index in range(guest_index, guest_index + member_count)]
        guest_index += member_count
        adult_ids = member_ids[:spec['adults']]
        child_ids = member_ids[spec['adults']:]
        family = spec['kind'] in ('partner_family', 'parent_child', 'family')
        family_id = party_id if family else None
        child_party_ages = child_ages[child_age_index:child_age_index + spec['children']]
        child_age_index += spec['children']
        adult_minimum = max(21, max(child_party_ages, default=0) + 18)
        adult_ages = [rng.randint(adult_minimum, 65) for _ in adult_ids]
        ages = adult_ages + child_party_ages
        start_location = bedroom if party_number == 1 or rng.random() < 0.65 else rng.choice(
            ('lobby', 'lounge', 'restaurant'))

        base_surname = _unique_surname(fake) if family else None
        for index, person_id in enumerate(member_ids):
            if spec['kind'] in ('friends', 'solo'):
                surname = _unique_surname(fake)
            elif index == 0 or index >= spec['adults']:
                surname = base_surname
            elif family and rng.random() < 0.35:
                surname = _unique_surname(fake)
            else:
                surname = base_surname
            person = people[person_id]
            given_name = fake.unique.first_name()
            person.update({
                'given_name': given_name, 'surname': surname,
                'name': f'{given_name} {surname}', 'age': ages[index],
                'gender': rng.choice(GENDERS), 'party_id': party_id,
                'family_id': family_id,
                'family_role': ('child' if person_id in child_ids else
                                'guardian' if family and spec['children'] else
                                'partner' if spec['kind'] == 'partner_family' else None),
                'guardians': [], 'dependents': [], 'relationships': [], 'history': [],
                'bedroom': bedroom, 'location': start_location,
                'possessions': [f'door_{party_number}'],
            })
            personal_event_id = f'background-{person_id}-personal'
            personal_time = -172800 - rng.randint(0, 86400)
            _add_history(person, personal_event_id, 'personal_baseline', personal_time, [person_id],
                         'Had an uneventful day before the storm.')

        strained_pair = None
        if child_ids and party_number == 2:
            strained_pair = frozenset((adult_ids[0], child_ids[0]))
        elif member_count > 1 and rng.random() < 0.12:
            strained_pair = frozenset(rng.sample(member_ids, 2))
        _connect_party(people, member_ids, adult_ids if child_ids else [], child_ids,
                       spec['kind'], rng, strained_pair)

        if family:
            for person_id in member_ids:
                people[person_id]['family_id'] = family_id
        _record_party_background(people, party_id, member_ids, spec['kind'], rng, strained_pair)

    if guest_index != 81 or child_age_index != 15:
        raise ValueError('Version 7 population party sizes do not match the declared guest population')

    for person_id in (f'person_{index}' for index in range(81, 101)):
        person = people[person_id]
        given_name, surname = fake.unique.first_name(), _unique_surname(fake)
        person.update({
            'given_name': given_name, 'surname': surname, 'name': f'{given_name} {surname}',
            'age': rng.randint(18, 80), 'gender': rng.choice(GENDERS), 'party_id': None,
            'family_id': None, 'family_role': None, 'guardians': [], 'dependents': [],
            'relationships': [], 'known_person_locations': {},
            'history': [],
        })
        event_id = f'background-{person_id}-personal'
        personal_time = -172800 - rng.randint(0, 86400)
        _add_history(person, event_id, 'personal_baseline', personal_time, [person_id],
                     'Had an uneventful day before the storm.')

    _refresh_knowledge_maps(state)
    for person in people.values():
        person['history'].sort(key=lambda item: (item['time'], item['event_id']))
    _set_guest_intentions(state, rng)
    state['configuration']['population_generator'] = {
        'id': POPULATION_GENERATOR_ID, 'faker_version': version('Faker')}
    return state
