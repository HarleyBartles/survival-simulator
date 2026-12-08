"""Version-nine owner-scoped family sighting and care context."""

from copy import deepcopy

from ..v4.perception import perceive_v4
from ..v8.perception import _family_travel_context
from .context_history import compact_history_for_context
from .person_state import normalize_person_context


def perceive_v9(state, person_id):
    context = perceive_v4(state, person_id)
    person = state['people'][person_id]
    context['person'].update({
        'given_name': person.get('given_name'), 'surname': person.get('surname'),
        'family_role': person.get('family_role'), 'guardians': deepcopy(person.get('guardians', [])),
        'dependents': deepcopy(person.get('dependents', [])),
    })
    context['history'] = compact_history_for_context(context.get('history', []))
    family_context = _family_travel_context(state, person_id)
    if family_context is not None:
        context['family_travel'] = family_context
    context['known_person_locations'] = deepcopy(person.get('known_person_locations', {}))
    context['temporary_care'] = deepcopy(person.get('temporary_care'))
    context['family_separations'] = deepcopy(person.get('family_separations', {}))
    context['care_offers'] = [deepcopy(offer) for offer in person.get('care_offers', [])
                              if offer.get('status') == 'pending']
    context = normalize_person_context(context, state)
    context['decision_contract']['fields']['known_person_locations'] = {
        'source': 'this person\'s observations or named reports only',
        'shape': '{person_id, location, observed_at, source_id, source_kind}',
        'effect': 'The location is a last sighting, not a claim about current world location.'}
    context['decision_contract']['fields']['temporary_care'] = {
        'source': 'recorded accepted temporary-care transfer',
        'effect': 'Does not replace the original guardian relationship.'}
    return context
