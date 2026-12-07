"""Durable help, temporary-care and reunion transitions."""

from copy import deepcopy

from ..v1.events import make_event
from ..v4.rules import _start_wait
from ..v8.family_travel import _start_group_journey


def _end_reunions(state, events):
    for caregiver in state['people'].values():
        care = caregiver.get('temporary_care') or {}
        if care.get('status') != 'active':
            continue
        child = state['people'].get(care.get('child_id'))
        guardian_id = care.get('original_guardian_id')
        guardian = state['people'].get(guardian_id)
        if (child and guardian and caregiver.get('health') != 'dead'
                and not caregiver.get('escaped') and not caregiver.get('hidden')
                and caregiver.get('infection', {}).get('status') not in ('turned', 'inactive')
                and child.get('health') != 'dead' and not child.get('escaped') and not child.get('hidden')
                and child.get('infection', {}).get('status') not in ('turned', 'inactive')
                and guardian.get('health') != 'dead' and not guardian.get('escaped') and not guardian.get('hidden')
                and guardian.get('infection', {}).get('status') not in ('turned', 'inactive')
                and child['location'] == guardian['location']
                and child['location'] == caregiver['location']):
            care.update({'status': 'reunited', 'ended_at': state['time'],
                         'end_reason': 'original_guardian_reached'})
            child['temporary_caregiver_id'] = None
            event = make_event(state, 'family_reunited',
                               [caregiver['id'], child['id'], guardian_id], child['location'],
                               {'care_id': care['id'], 'source_id': care.get('basis_source_id')})
            events.append(event)


def _end_terminal_care(state, events):
    for caregiver in state['people'].values():
        care = caregiver.get('temporary_care') or {}
        if care.get('status') != 'active':
            continue
        child = state['people'].get(care.get('child_id'))
        terminal = next(((person, role, reason) for person, role in (
            (caregiver, 'caregiver'), (child, 'child')) if person
            for reason, condition in (
                ('dead', person.get('health') == 'dead'),
                ('escaped', person.get('escaped')),
                ('turned', person.get('infection', {}).get('status') in ('turned', 'inactive')))
            if condition), None)
        if not terminal:
            continue
        person, role, reason = terminal
        care.update({'status': 'ended', 'ended_at': state['time'],
                     'end_reason': f'{role}_{reason}'})
        if child:
            child['temporary_caregiver_id'] = None
        actors = [caregiver['id']]
        if child:
            actors.append(child['id'])
        events.append(make_event(state, 'family_temporary_care_ended', actors,
                                 child['location'] if child else caregiver['location'],
                                 {'care_id': care['id'], 'end_reason': care['end_reason'],
                                  'terminal_person_id': person['id'],
                                  'original_guardian_id': care.get('original_guardian_id'),
                                  'basis_source_id': care.get('basis_source_id')}))


def resolve_care_option(state, person_id, option, rng):
    kind = option.get('kind')
    person = state['people'][person_id]
    if kind == 'care_call_help':
        target_id = option['target_person_id']
        separation = person.get('family_separations', {}).get(target_id)
        if not separation or separation.get('source_id') != option.get('source_id'):
            raise ValueError('The family separation report is no longer current')
        recipients = []
        for other in state['people'].values():
            if (other['id'] != person_id and other['location'] == person['location']
                    and not other.get('hidden') and not other.get('escaped')
                    and other.get('health') != 'dead'):
                recipients.append(other['id'])
        event = make_event(state, 'family_help_called', [person_id], person['location'],
                           {'target_person_id': target_id, 'source_id': separation['source_id'],
                            'recipients': sorted(recipients)})
        separation['help_requested_at'] = state['time']
        separation['help_source_id'] = event['id']
        for recipient_id in recipients:
            recipient = state['people'][recipient_id]
            recipient.setdefault('pending_observations', []).append({
                'event_id': event['id'], 'kind': 'family_help_called', 'time': state['time'],
                'location': person['location'], 'actors': [person_id],
                'target_person_id': target_id, 'description': f"{person['name']} called for help finding family"})
            recipient['next_decision_at'] = state['time']
        wait = _start_wait(state, person, {
            'wait_kind': 'safety', 'purpose': 'Wait for an adult to respond to my call for help',
            'place': person['location'], 'expectation': {'basis': 'family_help_called',
                                                         'fact': event['id']}})
        return state, [event, wait]

    if kind == 'care_wait':
        target_id = option['target_person_id']
        separation = person.get('family_separations', {}).get(target_id)
        if not separation or separation.get('source_id') != option.get('source_id'):
            raise ValueError('The family separation report is no longer current')
        wait_option = {'wait_kind': 'person', 'purpose': 'Wait in case my family member returns',
                       'target': target_id, 'place': option['place'],
                       'expectation': {'basis': 'observed_family_departure',
                                       'fact': separation['source_id']}}
        return state, [_start_wait(state, person, wait_option)]

    if kind == 'care_offer':
        child = state['people'][option['child_id']]
        own_care = person.get('temporary_care') or {}
        adult_already_caring = own_care.get('status') == 'active'
        active_care = any((other.get('temporary_care') or {}).get('status') == 'active'
                          and (other.get('temporary_care') or {}).get('child_id') == child['id']
                          for other in state['people'].values())
        pending_offer = any(offer.get('status') == 'pending' for offer in child.get('care_offers', []))
        if (person.get('age', 18) < 18 or person.get('health') == 'dead' or person.get('escaped')
                or person.get('hidden') or person.get('infection', {}).get('status') in ('turned', 'inactive')
                or adult_already_caring
                or child['location'] != person['location'] or child.get('health') == 'dead'
                or child.get('escaped') or child.get('hidden') or active_care or pending_offer
                or child.get('infection', {}).get('status') in ('turned', 'inactive')
                or child.get('temporary_caregiver_id')):
            event = make_event(state, 'family_help_offer_unavailable', [person_id, child['id']],
                               person['location'], {'reason': 'child_no_longer_available'})
            return state, [event]
        sequence = state.get('care_offer_sequence', 0) + 1
        state['care_offer_sequence'] = sequence
        offer = {'id': f"care-offer-{sequence}", 'adult_id': person_id, 'child_id': child['id'],
                 'place': person['location'], 'offered_at': state['time'], 'status': 'pending'}
        child.setdefault('care_offers', []).append(offer)
        encounter = make_event(state, 'family_child_encountered', [person_id, child['id']],
                               person['location'], {'basis': 'visible_unaccompanied_child'})
        offer['basis_source_id'] = encounter['id']
        events = [encounter, make_event(state, 'family_help_offered', [person_id, child['id']],
                                        person['location'], {'offer_id': offer['id'],
                                                             'basis_source_id': encounter['id']})]
        if child.get('age', 18) <= 6:
            events.extend(_accept_offer(state, offer, child['id']))
        else:
            child['next_decision_at'] = state['time']
            child['pending_observations'] = []
        return state, events

    if kind == 'care_response':
        offer = next((item for item in person.get('care_offers', [])
                      if item.get('id') == option.get('offer_id') and item.get('status') == 'pending'), None)
        if not offer:
            raise ValueError('The help offer is no longer pending')
        caregiver = state['people'].get(offer['adult_id'])
        child = state['people'][offer['child_id']]
        viable_adult = bool(caregiver and caregiver.get('health') != 'dead' and not caregiver.get('escaped')
                            and not caregiver.get('hidden')
                            and caregiver.get('infection', {}).get('status') not in ('turned', 'inactive'))
        if (not viable_adult or person['location'] != offer['place']
                or child['location'] != offer['place'] or caregiver['location'] != offer['place']
                or person.get('health') == 'dead' or person.get('escaped') or person.get('hidden')
                or person.get('infection', {}).get('status') in ('turned', 'inactive')):
            offer.update({'status': 'expired', 'responded_at': state['time']})
            event = make_event(state, 'family_help_offer_expired', [offer['adult_id'], person_id],
                               person['location'], {'offer_id': offer['id'],
                                                    'basis_source_id': offer['basis_source_id']})
            person['pending_observations'] = []
            return state, [event]
        caregiver_care = caregiver.get('temporary_care') or {}
        if (caregiver_care.get('status') == 'active'
                and caregiver_care.get('child_id') != person_id):
            offer.update({'status': 'expired', 'responded_at': state['time']})
            event = make_event(state, 'family_help_offer_expired', [offer['adult_id'], person_id],
                               person['location'], {'offer_id': offer['id'],
                                                    'basis_source_id': offer['basis_source_id'],
                                                    'reason': 'caregiver_already_responsible_for_child'})
            person['pending_observations'] = []
            return state, [event]
        active_care = any((other.get('temporary_care') or {}).get('status') == 'active'
                          and (other.get('temporary_care') or {}).get('child_id') == person_id
                          for other in state['people'].values())
        if active_care or person.get('temporary_caregiver_id'):
            offer.update({'status': 'expired', 'responded_at': state['time']})
            event = make_event(state, 'family_help_offer_expired', [offer['adult_id'], person_id],
                               person['location'], {'offer_id': offer['id'],
                                                    'basis_source_id': offer['basis_source_id'],
                                                    'reason': 'child_already_in_temporary_care'})
            person['pending_observations'] = []
            return state, [event]
        if option['id'].startswith('care:accept:'):
            events = _accept_offer(state, offer, person_id)
        else:
            offer.update({'status': 'refused', 'responded_at': state['time']})
            events = [make_event(state, 'family_help_refused', [person_id, offer['adult_id']], person['location'],
                                 {'offer_id': offer['id'], 'basis_source_id': offer['basis_source_id']})]
        person['pending_observations'] = []
        return state, events

    if kind in ('care_search', 'care_move'):
        care = person.get('temporary_care') or {}
        if care.get('status') != 'active' or care.get('child_id') != option['child_id']:
            raise ValueError('The temporary-care relationship is no longer active')
        child = state['people'][option['child_id']]
        if person['location'] != child['location']:
            raise ValueError('The child must be with the caregiver before searching')
        guardian_id = option.get('guardian_id')
        if kind == 'care_search':
            known = child.get('known_person_locations', {}).get(guardian_id)
            if not isinstance(known, dict) or known.get('location') != option['destination']:
                raise ValueError('The guardian location is not in the child’s sourced knowledge')
        request_id = f"care-search-{care['id']}-{state['time']}"
        request = {'id': request_id, 'guardian_id': person_id, 'destination': option['destination'],
                   'origin': person['location'],
                   'selected_approach': 'meet_companion' if kind == 'care_search' else 'travel_to',
                   'selected_target': guardian_id if kind == 'care_search' else option['destination'],
                   'participant_ids': [person_id, child['id']],
                   'automatically_included_ids': [child['id']], 'response_ids': [], 'responses': {},
                   'status': 'ready_to_travel', 'created_at': state['time']}
        state.setdefault('family_travel_requests', {})[request_id] = request
        state, events = _start_group_journey(state, request, [person_id, child['id']], rng)
        care = state['people'][person_id]['temporary_care']
        journey_id = f"family-journey-{request_id}"
        care['last_search_at'] = state['time']
        care['search_destination'] = option['destination'] if kind == 'care_search' else None
        events.append(make_event(state, 'family_reunion_search_started' if kind == 'care_search'
                                 else 'family_care_journey_started', [person_id, child['id']],
                                 person['location'], {'care_id': care['id'], 'journey_id': journey_id,
                                                      'destination': option['destination']}))
        return state, events
    return None


def _accept_offer(state, offer, child_id):
    child = state['people'][child_id]
    caregiver_id = offer['adult_id']
    caregiver = state['people'][caregiver_id]
    guardian_id = next((gid for gid in child.get('guardians', []) if gid in state['people']), None)
    care_id = f"temporary-care-{offer['id']}"
    offer.update({'status': 'accepted', 'responded_at': state['time']})
    care = {'id': care_id, 'child_id': child_id, 'caregiver_id': caregiver_id,
            'original_guardian_id': guardian_id, 'started_at': state['time'],
            'basis_source_id': offer['basis_source_id'], 'status': 'active'}
    caregiver['temporary_care'] = deepcopy(care)
    child['temporary_caregiver_id'] = caregiver_id
    sighting = child.get('known_person_locations', {}).get(guardian_id)
    report_events = []
    if isinstance(sighting, dict) and sighting.get('location'):
        report = make_event(state, 'family_sighting_reported', [caregiver_id, child_id], child['location'],
                            {'target_person_id': guardian_id, 'location': sighting['location'],
                             'source_sighting_id': sighting.get('source_id'),
                             'source_sighting_kind': sighting.get('source_kind')})
        caregiver.setdefault('known_person_locations', {})[guardian_id] = {
            **deepcopy(sighting), 'source_id': report['id'],
            'source_kind': 'reported_by_child', 'reported_at': state['time']}
        report_events.append(report)
    caregiver['intention'] = {'id': f"intent-{care_id}-reunite", 'kind': 'reunification',
                              'target': child_id, 'status': 'active', 'started_at': state['time'],
                              'reason': 'Keep the child safe and try to reunite them with their guardian'}
    event = make_event(state, 'family_temporary_care_started', [caregiver_id, child_id], child['location'],
                       {'care_id': care_id, 'original_guardian_id': guardian_id,
                        'basis_source_id': offer['basis_source_id']})
    caregiver.setdefault('history', []).append({'event_id': event['id'], 'time': state['time'],
        'kind': 'temporary_care_started', 'participants': [child_id], 'provenance': 'simulation',
        'description': f"Took temporary care of {child['name']}", 'source_id': offer['basis_source_id']})
    events = [*report_events, event]
    _cancel_competing_offers(state, offer, events)
    return events


def reconcile_family_care(state, events):
    _expire_invalid_offers(state, events)
    _end_terminal_care(state, events)
    for event in events:
        if event.get('kind') != 'travel_arrived':
            continue
        actors = set(event.get('actors', []))
        for caregiver in state['people'].values():
            care = caregiver.get('temporary_care') or {}
            child_id = care.get('child_id')
            guardian_id = care.get('original_guardian_id')
            child = state['people'].get(child_id)
            if (care.get('status') != 'active' or not child_id or not guardian_id
                    or not actors.intersection({caregiver['id'], child_id})
                    or event.get('location') != care.get('search_destination')):
                continue
            guardian = state['people'].get(guardian_id)
            if not guardian or guardian['location'] == event['location']:
                continue
            for observer in (caregiver, child):
                observer.setdefault('known_person_locations', {})[guardian_id] = {
                    'person_id': guardian_id, 'location': None, 'observed_at': event['moment'],
                    'source_id': event['id'], 'source_kind': 'searched_without_finding'}
            care['search_destination'] = None
    _end_reunions(state, events)


def _expire_invalid_offers(state, events):
    for child in state['people'].values():
        for offer in child.get('care_offers', []):
            if offer.get('status') != 'pending':
                continue
            caregiver = state['people'].get(offer.get('adult_id'))
            viable = bool(caregiver and caregiver.get('health') != 'dead'
                          and not caregiver.get('escaped') and not caregiver.get('hidden')
                          and caregiver.get('infection', {}).get('status') not in ('turned', 'inactive'))
            if (viable and caregiver['location'] == offer['place']
                    and child['location'] == offer['place'] and child.get('health') != 'dead'
                    and not child.get('escaped') and not child.get('hidden')
                    and child.get('infection', {}).get('status') not in ('turned', 'inactive')):
                continue
            offer.update({'status': 'expired', 'responded_at': state['time']})
            actors = [offer['adult_id'], child['id']]
            events.append(make_event(state, 'family_help_offer_expired', actors,
                                     child['location'], {'offer_id': offer['id'],
                                                        'basis_source_id': offer.get('basis_source_id')}))


def _cancel_competing_offers(state, accepted_offer, events):
    child = state['people'][accepted_offer['child_id']]
    for offer in child.get('care_offers', []):
        if offer is accepted_offer or offer.get('status') != 'pending':
            continue
        offer.update({'status': 'expired', 'responded_at': state['time']})
        events.append(make_event(state, 'family_help_offer_expired',
                                 [offer['adult_id'], child['id']], child['location'],
                                 {'offer_id': offer['id'], 'reason': 'another_adult_accepted',
                                  'basis_source_id': offer.get('basis_source_id')}))
