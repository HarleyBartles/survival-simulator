"""Version-nine search, help and temporary-care choices."""

from ..v8.intentions import _proposal, _request_for, available_decisions_v8
from ..v8.family_travel import present_dependents
from ..v4.travel import _known_route


def _sighting(person, target_id):
    value = person.get('known_person_locations', {}).get(target_id)
    return value.get('location') if isinstance(value, dict) else value


def _add_separation_options(state, person, options):
    for target_id, separation in sorted(person.get('family_separations', {}).items()):
        if target_id not in person.get('guardians', []) and target_id not in person.get('dependents', []):
            continue
        target = state['people'].get(target_id)
        if not target or separation.get('last_seen_location') not in person.get('known_locations', []):
            continue
        if person.get('age', 18) <= 12:
            if 'help_requested_at' not in separation:
                options.append({'id': f'care:call_help:{target_id}',
                                'label': 'Call for an adult to help find my family',
                                'kind': 'care_call_help', 'target_person_id': target_id,
                                'source_id': separation['source_id']})
            options.append({'id': f'care:wait_for:{target_id}',
                            'label': f"Wait here in case {target['name']} comes back",
                            'kind': 'care_wait', 'target_person_id': target_id,
                            'place': person['location'], 'source_id': separation['source_id']})
        else:
            sighting = _sighting(person, target_id)
            if (sighting and sighting in person.get('known_locations', [])
                    and (sighting == person['location']
                         or _known_route(state, person, sighting) is not None)
                    and not any(option.get('id') == f'approach:meet_companion:{target_id}'
                                for option in options)):
                options.append({'id': f'approach:meet_companion:{target_id}',
                                'label': f"Look for {target['name']} at their last known location",
                                'kind': 'approach', 'approach': 'meet_companion',
                                'target': target_id, 'known_location': sighting,
                                'source_id': separation['source_id']})


def available_decisions_v9(state, person_id):
    person = state['people'][person_id]
    if (person.get('escaped') or person.get('health') == 'dead'
            or person.get('infection', {}).get('status') in ('turned', 'inactive')):
        return []
    activity = person.get('activity') or {}
    travelling = activity.get('status') == 'travelling'
    if travelling and not person.get('pending_observations'):
        return []
    pending = next((offer for offer in person.get('care_offers', [])
                    if offer.get('status') == 'pending'), None)
    if pending:
        if person.get('age', 18) <= 6:
            return []
        return [
            {'id': f"care:accept:{pending['id']}", 'label': 'Accept help and stay with them',
             'kind': 'care_response', 'offer_id': pending['id']},
            {'id': f"care:refuse:{pending['id']}", 'label': 'Refuse this offer of help',
             'kind': 'care_response', 'offer_id': pending['id']},
        ]

    if person.get('temporary_caregiver_id'):
        caregiver = state['people'].get(person['temporary_caregiver_id'])
        care = caregiver.get('temporary_care') if caregiver else None
        if care and care.get('status') == 'active' and care.get('child_id') == person_id:
            return []

    options = available_decisions_v8(state, person_id)
    if _request_for(state, person_id):
        return options
    leisure_due = bool({'downtime_expired', 'recreation_completed', 'leisure_arrived'}
                       .intersection(person.get('decision_reasons', [])))
    care = person.get('temporary_care')
    active_care = bool(care and care.get('status') == 'active')
    if leisure_due and not travelling and not active_care and person.get('age', 18) >= 18:
        amenities = state['locations'][person['location']].get('amenities', [])
        if 'books' in amenities:
            options.append({'id': 'recreation:read', 'label': 'Read quietly for a while',
                            'kind': 'recreation', 'activity': 'reading', 'duration_seconds': 1800})
        if 'television' in amenities and state['resources'].get('power'):
            options.append({'id': 'recreation:watch_tv', 'label': 'Watch television for a while',
                            'kind': 'recreation', 'activity': 'watching_television',
                            'duration_seconds': 1800})
        if not amenities:
            for destination, location in sorted(state['locations'].items()):
                destination_amenities = location.get('amenities', [])
                if not ('books' in destination_amenities
                        or ('television' in destination_amenities and state['resources'].get('power'))):
                    continue
                if destination in person.get('known_locations', []) and _known_route(state, person, destination) is not None:
                    base = {'id': f'recreation_travel:{destination}',
                            'label': f"Go to {destination.replace('_', ' ')} for some leisure time",
                            'kind': 'approach', 'approach': 'travel_to', 'target': destination}
                    dependents = (present_dependents(state, person_id)
                                  if person.get('role') == 'guest' else [])
                    if dependents:
                        proposal = _proposal(state, person, base, destination)
                        if proposal is not None:
                            proposal['purpose'] = 'leisure'
                            options.append(proposal)
                    else:
                        options.append({'id': f'recreation:travel:{destination}',
                                        'label': base['label'], 'kind': 'recreation_travel',
                                        'destination': destination})
    if not travelling:
        _add_separation_options(state, person, options)
    if person.get('age', 18) < 18:
        return options

    if care and care.get('status') == 'active':
        options = [option for option in options
                   if (option.get('kind') != 'family_travel_proposal'
                       or option.get('purpose') == 'temporary_care')
                   and not (option.get('kind') == 'approach'
                            and ((option.get('target') in state.get('locations', {})
                                  and option.get('target') != person['location'])
                                 or option.get('approach') == 'meet_companion'))]
        child = state['people'].get(care['child_id'])
        guardian_id = care.get('original_guardian_id')
        immediate_danger = any(other['location'] == person['location']
                               and other.get('infection', {}).get('status') == 'turned'
                               and other['id'] not in (person_id, care.get('child_id'))
                               for other in state['people'].values())
        immediate_danger = immediate_danger or any(
            observation.get('kind') in {'bitten', 'turned', 'zombie_attack', 'defence_failed'}
            for observation in person.get('pending_observations', []))
        own_dependents = present_dependents(state, person_id)
        if not travelling and child and guardian_id and guardian_id in state['people']:
            sighting = _sighting(child, guardian_id)
            if (not immediate_danger and sighting and sighting != person['location']
                    and _known_route(state, person, sighting) is not None):
                if own_dependents:
                    base = {'id': f"care:search:{child['id']}:{sighting}",
                            'label': f"Take {child['name']} to their guardian's last known location",
                            'kind': 'approach', 'approach': 'travel_to', 'target': sighting}
                    proposal = _proposal(state, person, base, sighting)
                    if proposal is not None:
                        proposal.update({'purpose': 'temporary_care', 'care_id': care['id'],
                                         'care_child_id': child['id'],
                                         'additional_participant_ids': [child['id']],
                                         'care_search_destination': sighting})
                        options.append(proposal)
                else:
                    options.append({'id': f"care:search:{child['id']}:{sighting}",
                                    'label': f"Take {child['name']} to their guardian's last known location",
                                    'kind': 'care_search', 'child_id': child['id'],
                                    'guardian_id': guardian_id, 'destination': sighting})
        for destination in sorted(set(person.get('known_locations', [])) - {person['location']}):
            if not travelling and _known_route(state, person, destination) is not None:
                if own_dependents:
                    base = {'id': f'care:move:{child["id"]}:{destination}',
                            'label': f"Take {child['name']} to {destination.replace('_', ' ')}",
                            'kind': 'approach', 'approach': 'travel_to', 'target': destination}
                    proposal = _proposal(state, person, base, destination)
                    if proposal is not None:
                        proposal.update({'purpose': 'temporary_care', 'care_id': care['id'],
                                         'care_child_id': child['id'],
                                         'additional_participant_ids': [child['id']]})
                        options.append(proposal)
                else:
                    options.append({'id': f"care:move:{child['id']}:{destination}",
                                    'label': f"Take {child['name']} to {destination.replace('_', ' ')}",
                                    'kind': 'care_move', 'child_id': child['id'],
                                    'destination': destination})

    has_active_care = bool(active_care)
    for child in state['people'].values():
        existing_caregiver = state['people'].get(child.get('temporary_caregiver_id'))
        child_care = (existing_caregiver or {}).get('temporary_care') or {}
        child_is_in_care = child_care.get('status') == 'active' and child_care.get('child_id') == child['id']
        has_pending_offer = any(offer.get('status') == 'pending'
                                for offer in child.get('care_offers', []))
        if (child['id'] == person_id or child.get('age', 18) >= 18
                or child['location'] != person['location'] or child.get('escaped')
                or child.get('hidden') or child.get('health') == 'dead'
                or child.get('infection', {}).get('status') in ('turned', 'inactive')
                or has_active_care or child_is_in_care or has_pending_offer
                or child.get('temporary_caregiver_id') or travelling
                or any(state['people'].get(gid, {}).get('location') == child['location']
                       and not state['people'].get(gid, {}).get('escaped')
                       for gid in child.get('guardians', []))):
            continue
        if child.get('family_id') == person.get('family_id'):
            continue
        options.append({'id': f"care:offer:{child['id']}",
                        'label': f"Offer to help {child['name']}",
                        'kind': 'care_offer', 'child_id': child['id']})
    return options
