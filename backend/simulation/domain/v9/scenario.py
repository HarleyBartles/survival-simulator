"""Version-9 scenario with sourced initial family-location knowledge."""

from ..v8.scenario import generate_scenario_v8
from .person_state import CONTEXT_SEMANTICS_VERSION


def generate_scenario_v9(seed):
    state = generate_scenario_v8(seed)
    state['version'] = 9
    state['configuration']['context_semantics_version'] = CONTEXT_SEMANTICS_VERSION
    state['locations']['lounge']['amenities'] = ['books', 'television']
    for person in state['people'].values():
        person['known_person_locations'] = {
            target_id: {'person_id': target_id, 'location': location, 'observed_at': 0,
                        'source_id': 'initial-party-placement', 'source_kind': 'known_initial_party'}
            for target_id, location in person.get('known_person_locations', {}).items()
        }
        person.setdefault('temporary_care', None)
        person.setdefault('care_offers', [])
        person.setdefault('family_separations', {})
    state.setdefault('care_offer_sequence', 0)
    return state
