"""Versioned, Jev-facing person-state scales for simulation version 14."""

from copy import deepcopy
import math


CONTEXT_SEMANTICS_VERSION = 'hotel-person-state-v14'
SIMULATION_VERSION = 14
DECISION_CONTEXT_MODE = 'jev_choice_v2'

TRAIT_FIELDS = {
    'assertiveness': ('Stable preference from unassertive to assertive; informs choice but has no separate engine effect.',
                      "This stable preference may inform the person's choice; it does not change which options are feasible."),
    'composure': ('Stable ability to remain deliberate under pressure.',
                  'Higher composure lowers deterministic panic growth for the same unresolved concern.'),
    'patience': ('Stable tolerance for waiting.',
                 'The engine multiplies the purpose-specific wait review base by 0.5 + raw patience / 10.'),
    'risk_tolerance': ('Stable preference from cautious to risk tolerant.',
                       'This preference may inform choice but does not change option eligibility.'),
    'trust': ('Stable general social disposition from distrustful to trusting.',
              'This trait is not relationship-specific and grants no knowledge or consent.'),
}


def _number(value, label, minimum, maximum, *, clamp=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f'{label} must be a finite number')
    number = float(value)
    if not math.isfinite(number) or number < minimum or (not clamp and number > maximum):
        raise ValueError(f'{label} must be between {minimum} and {maximum}')
    return round(min(number, maximum) / maximum, 3)


def _trait(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f'trait {field} must be a finite number')
    number = float(value)
    if not math.isfinite(number) or number < 1 or number > 10:
        raise ValueError(f'trait {field} must be between 1 and 10')
    return round((number - 1) / 9, 3)


def _positive_config(config, key):
    value = config.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError(f'configuration {key} must be a finite positive number')
    return value


def decision_contract(state):
    config = state['configuration']
    if state.get('version') != SIMULATION_VERSION:
        raise ValueError(f'context projection requires simulation version {SIMULATION_VERSION}')
    if config.get('context_semantics_version') != CONTEXT_SEMANTICS_VERSION:
        raise ValueError('snapshot context semantics do not match the current simulation version')
    fatal_hunger = _positive_config(config, 'fatal_hunger')
    fatal_thirst = _positive_config(config, 'fatal_thirst')
    fatigue_threshold = _positive_config(config, 'travel_fatigue_threshold')
    urgent = config.get('urgent_need_thresholds')
    if not isinstance(urgent, dict):
        raise ValueError('configuration urgent_need_thresholds must be a mapping')
    thresholds = {
        'hunger': _positive_config(urgent, 'hunger'),
        'thirst': _positive_config(urgent, 'thirst'),
        'fatigue': _positive_config(urgent, 'fatigue'),
        'recreation': _positive_config(urgent, 'recreation'),
    }
    fatal = {'hunger': fatal_hunger, 'thirst': fatal_thirst}
    if any(thresholds[name] > fatal[name] for name in fatal):
        raise ValueError('urgent need thresholds cannot exceed fatal need thresholds')
    if thresholds['fatigue'] != fatigue_threshold:
        raise ValueError('fatigue urgent and travel thresholds must match')
    if thresholds['recreation'] > 100:
        raise ValueError('recreation urgent threshold cannot exceed 100')
    rates = config.get('need_rates_per_hour')
    if not isinstance(rates, dict) or set(rates) != {'hunger', 'thirst', 'fatigue', 'recreation'}:
        raise ValueError('configuration need_rates_per_hour must define all supported needs')
    rates = {name: _positive_config(rates, name)
             for name in ('hunger', 'thirst', 'fatigue', 'recreation')}
    fields = {
        'person.panic': {'range': [0, 1], 'source_range': [0, 100], 'normalization': 'panic / 100',
                         'direction': 'none to overwhelming pressure',
                         'effect': 'informs Jev urgency; never triggers a decision or forces an action'},
        'person.traits': {'range': [0, 1], 'source_range': [1, 10],
                          'normalization': '(raw - 1) / 9', 'direction': 'declared per trait',
                          'definitions': {name: {'meaning': details[0], 'effect': details[1]}
                                          for name, details in TRAIT_FIELDS.items()}},
        'person.needs.hunger': {'range': [0, 1], 'source_range': [0, fatal_hunger],
                                'normalization': 'raw / fatal_hunger',
                                'direction': 'satisfied to fatal',
                                'urgent_at': round(thresholds['hunger'] / fatal_hunger, 3),
                                'effect': 'urgent threshold offers a decision reason; fatal threshold kills'},
        'person.needs.thirst': {'range': [0, 1], 'source_range': [0, fatal_thirst],
                                'normalization': 'raw / fatal_thirst',
                                'direction': 'satisfied to fatal',
                                'urgent_at': round(thresholds['thirst'] / fatal_thirst, 3),
                                'effect': 'urgent threshold offers a decision reason; fatal threshold kills'},
        'person.needs.fatigue': {'range': [0, 1], 'source_range': [0, None],
                                 'saturation_threshold': fatigue_threshold,
                                 'normalization': 'min(raw / travel_fatigue_threshold, 1)',
                                 'direction': 'rested to travel penalty threshold',
                                 'urgent_at': 1.0,
                                 'effect': 'crossing the threshold offers an urgent-need reason and multiplies travel time by 2.25'},
        'person.needs.recreation': {'range': [0, 1], 'source_range': [0, 100],
                                   'normalization': 'raw / 100',
                                   'direction': 'satisfied to high unmet leisure',
                                   'urgent_at': round(thresholds['recreation'] / 100, 3),
                                   'effect': 'crossing the threshold offers known leisure activities; leisure effects reduce the pressure'},
        'relationships[].trust': {'range': [0, 1], 'source_range': [1, 10],
                                  'normalization': '(raw - 1) / 9',
                                  'direction': 'low to high relationship trust',
                                  'effect': 'relationship opinion only; does not grant knowledge or consent'},
        'relationships[].importance': {'range': [0, 1], 'source_range': [0, 1],
                                       'normalization': 'stored directly',
                                       'direction': 'low to high influence on the owner’s choices',
                                       'effect': 'subjective decision context; does not change eligibility or mechanics'},
        'person.age': {'unit': 'years', 'type': 'non-negative integer',
                       'effect': 'informs age-appropriate choices; guardianship is represented separately'},
        'person.gender': {'type': 'named categorical value', 'values': ['female', 'male', 'nonbinary'],
                          'effect': 'descriptive profile only; does not determine behavior'},
        'person.family_role': {'values': ['guardian', 'child', 'partner', None],
                               'effect': 'describes the person\'s role in their guest party'},
        'relationships[].relationship_role': {'values': ['parent', 'child', 'sibling', 'partner', 'friend'],
                                               'direction': 'target role relative to owner'},
        'relationships[].care_role': {'values': ['guardian', 'dependent', None],
                                      'direction': 'owner responsibility toward target'},
        'history[].provenance': {'value': 'generated_background',
                                 'effect': 'marks seeded pre-start memories; these are owner-scoped observations'},
        'history': {
            'scope': 'this person\'s generated background and observed simulation events',
            'recent_detail_limit': 30,
            'older_simulation_summary': 'grouped by event kind and outcome with record count, time range, and up to '
                                        'five participant and location examples',
            'effect': 'summaries describe older patterns, not an exact event sequence; full history remains stored',
        },
        'family_travel': {'source': 'current recorded request involving this person',
                          'effect': 'describes the guardian request, visible child profile and recorded responses; '
                                    'does not reveal hidden health causes or locations'},
        'room_access': {'source': 'only room requests this person can perceive and visit permissions granted to them',
                        'effect': 'The engine enforces room access and door state; Jev chooses only among the visitor or host choices supplied to this person.'},
    }
    return {'id': CONTEXT_SEMANTICS_VERSION, 'simulation_version': SIMULATION_VERSION,
            'normalized_range': [0, 1], 'maximum_decimal_places': 3,
            'fields': fields,
            'family_travel': {
                'guardian_choices': ['proceed_with_willing_members', 'stay_with_dependents',
                                     'accept_alternate_destination'],
                'age_bands': {
                    '0-6': 'The engine includes a present dependent with the guardian without a Jev response.',
                    '7-12': 'The child can follow, hesitate or refuse the current request.',
                    '13-17': 'The teenager can follow, propose a feasible alternate destination, hesitate, refuse '
                             'or choose an independent next action.',
                },
                'engine_authority': 'The engine determines who is present, legal destinations, movement, pace and outcomes.',
            },
            'thresholds': {'urgent_need': thresholds, 'fatal_need': fatal,
                           'travel_fatigue': fatigue_threshold},
            'need_rates_per_hour': rates,
            'natural_units': {'age': 'years', 'time': 'seconds', 'counts': 'integers'},
            'categorical_values': 'named values, unchanged',
            'engine_authority': 'The engine determines eligibility, timing, movement, needs, infection and outcomes.'}


def normalize_person_context(context, state):
    result = deepcopy(context)
    profile = result['person']
    traits = profile.get('traits') or {}
    if not isinstance(traits, dict):
        raise ValueError('person traits must be a mapping')
    unknown_traits = set(traits).difference(TRAIT_FIELDS)
    if unknown_traits:
        raise ValueError(f'unsupported person traits: {sorted(unknown_traits)}')
    profile['traits'] = {name: _trait(value, name) for name, value in traits.items()}
    profile['panic'] = _number(profile.get('panic', 0), 'panic', 0, 100)
    age = profile.get('age')
    if age is not None and (isinstance(age, bool) or not isinstance(age, int) or age < 0):
        raise ValueError('person age must be a non-negative integer in years')
    gender = profile.get('gender')
    if gender is not None and gender not in ('female', 'male', 'nonbinary'):
        raise ValueError('person gender must be a declared categorical value')
    family_role = profile.get('family_role')
    if family_role not in (None, 'guardian', 'child', 'partner'):
        raise ValueError('person family_role must be a declared categorical value')

    config = state['configuration']
    fatal_hunger = _positive_config(config, 'fatal_hunger')
    fatal_thirst = _positive_config(config, 'fatal_thirst')
    fatigue_threshold = _positive_config(config, 'travel_fatigue_threshold')
    needs = profile.get('needs') or {}
    if not isinstance(needs, dict):
        raise ValueError('person needs must be a mapping')
    needs.pop('stress', None)
    supported_needs = {'hunger', 'thirst', 'fatigue', 'recreation'}
    unknown_needs = set(needs).difference(supported_needs)
    if unknown_needs:
        raise ValueError(f'unsupported person needs: {sorted(unknown_needs)}')
    scales = {'hunger': fatal_hunger, 'thirst': fatal_thirst,
              'fatigue': fatigue_threshold, 'recreation': 100}
    profile['needs'] = {name: _number(value, f'need {name}', 0, scales[name],
                                      clamp=name == 'fatigue')
                        for name, value in needs.items()}

    relationships = result.get('relationships', [])
    if not isinstance(relationships, list):
        raise ValueError('person relationships must be a list')
    for relationship in relationships:
        if not isinstance(relationship, dict):
            raise ValueError('each person relationship must be a mapping')
        if relationship.get('relationship_role') not in (None, 'parent', 'child', 'sibling', 'partner', 'friend'):
            raise ValueError('relationship role must be a declared categorical value')
        if relationship.get('care_role') not in (None, 'guardian', 'dependent'):
            raise ValueError('relationship care_role must be a declared categorical value')
        if 'trust' in relationship:
            relationship['trust'] = _trait(relationship['trust'], 'relationship trust')
            relationship['owner_person_id'] = profile['id']
        importance = relationship.get('importance', 0.5)
        if isinstance(importance, bool) or not isinstance(importance, (int, float)):
            raise ValueError('relationship importance must be a finite number')
        importance = float(importance)
        if not math.isfinite(importance) or not 0 <= importance <= 1:
            raise ValueError('relationship importance must be between 0 and 1')
        relationship['importance'] = round(importance, 3)
        relationship['owner_person_id'] = profile['id']
    result['decision_contract'] = decision_contract(state)
    return result
