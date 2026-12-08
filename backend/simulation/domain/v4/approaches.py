"""Execute structured, knowledge-bounded approaches and record their outcomes."""

from copy import deepcopy

from ..v1.events import make_event
from .schedule import schedule_event
from .travel import start_leg


def _shareable_claim(person, topic=None):
    return next((item['claim'] for item in reversed(person['knowledge'])
                 if item.get('claim') and item.get('visibility') != 'private'
                 and (topic is None or item.get('topic') == topic)), None)


def _confirmed_road_report(claim):
    text = (claim or '').lower()
    if any(term in text for term in ('may ', 'might ', 'possibly', 'perhaps', 'unknown',
                                     'no confirmed update', "don't know", 'do not know')):
        return False
    return any(term in text for term in ('road is open', 'road is blocked', 'road is closed',
                                         'road is impassable', 'road is not open',
                                         "road isn't open", 'road isn’t open'))


def _start_activity(state, person_id, kind, duration, rng=None):
    person = state['people'][person_id]
    activity_id = f"activity-{person_id}-{state['event_sequence'] + 1}"
    activity = {'id': activity_id, 'kind': kind, 'started_at': state['time'],
                'ends_at': state['time'] + duration, 'status': 'active',
                'progress_seconds': 0, 'benefit_applied': 0}
    person['activity'] = activity
    person['next_decision_at'] = activity['ends_at']
    schedule_event(state, activity['ends_at'], 'activity_end', person_id,
                   {'activity_id': activity_id, 'kind': kind})
    event = make_event(state, 'activity_started', [person_id], person['location'], deepcopy(activity))
    from .history import record_person_history
    record_person_history(person, event, f"{kind}_started")
    return state, [event]


def start_approach(state, person_id, approach, target, rng, *, selected_option=None):
    person = state['people'][person_id]
    intention = person.get('intention') or {}
    kind = intention.get('kind')
    person['approach'] = {'id': f"approach-{person_id}-{state['event_sequence'] + 1}",
                          'kind': approach, 'target': target,
                          'intention_id': intention.get('id'), 'chosen_at': state['time']}
    if approach == 'tell_person' and selected_option and selected_option.get('message'):
        person['approach']['message'] = deepcopy(selected_option['message'])
    if selected_option:
        for field in ('topic', 'inquiry_id', 'inquiry_reason', 'inquiry_source_id', 'inquiry_created_at',
                      'offering_id', 'purpose'):
            if field in selected_option:
                person['approach'][field] = deepcopy(selected_option[field])
    if target in state['people']:
        if state['people'][target]['location'] != person['location']:
            known_value = person.get('known_person_locations', {}).get(target)
            known_location = known_value.get('location') if isinstance(known_value, dict) else known_value
            if (approach == 'meet_companion' and known_location
                    and known_location in person['known_locations']):
                person['approach']['known_location'] = known_location
                if known_location == person['location']:
                    return _start_activity(state, person_id, 'interaction',
                                           state['configuration']['interaction_seconds'], rng)
                result, events = start_leg(state, person_id, known_location, 'normal', rng)
                result['people'][person_id]['approach'] = deepcopy(person['approach'])
                result['people'][person_id]['activity']['approach_id'] = person['approach']['id']
                return result, events
            return complete_approach(state, person_id, rng)
    elif target in state['locations'] and person['location'] != target:
        result, events = start_leg(state, person_id, target, 'normal', rng)
        result['people'][person_id]['approach'] = deepcopy(person['approach'])
        result['people'][person_id]['activity']['approach_id'] = person['approach']['id']
        return result, events
    if approach == 'find_room' and person['location'] == target:
        return _start_activity(state, person_id, 'rest', state['configuration']['rest_seconds'], rng)
    if approach in ('rest_here', 'find_room'):
        return _start_activity(state, person_id, 'rest', state['configuration']['rest_seconds'], rng)
    if approach == 'seek_food' and person['location'] == target:
        return complete_approach(state, person_id, rng)
    return _start_activity(state, person_id, 'interaction', state['configuration']['interaction_seconds'], rng)


def complete_approach(state, person_id, rng=None):
    person = state['people'][person_id]
    approach = person.get('approach')
    if not approach:
        return state, []
    activity = person.get('activity') or {}
    if activity.get('kind') == 'offering':
        if activity['ends_at'] > state['time']:
            return state, []
        activity['status'] = 'completed'
        person['activity'] = None
        person['approach'] = None
        person['next_decision_at'] = state['time']
        person.setdefault('decision_reasons', []).append('offering_completed')
        event = make_event(state, 'offering_completed', [person_id], person['location'],
                           {'activity_id': activity['id'], 'offering_id': activity['offering_id'],
                            'label': activity['label'], 'progress_seconds': activity['progress_seconds'],
                            'effects': deepcopy(activity['benefit_applied'])})
        from .history import record_person_history
        record_person_history(person, event, 'offering_completed', activity['label'])
        return state, [event]
    if activity.get('kind') == 'eating':
        if activity['ends_at'] > state['time']:
            return state, []
        resource = 'food' if state['resources']['food'] > 0 else 'water_litres'
        if state['resources'][resource] > 0:
            state['resources'][resource] -= 1
            need = 'hunger' if resource == 'food' else 'thirst'
            person['needs'][need] = max(0, person['needs'][need] - (100 - activity.get('benefit_applied', 0)))
            outcome, detail = 'completed', {'resource': resource}
        else:
            outcome, detail = 'unavailable', {}
        person['activity'] = None
    elif activity.get('kind') == 'rest':
        if person['activity']['ends_at'] > state['time']:
            return state, []
        person['needs']['fatigue'] = max(0, person['needs']['fatigue'] - (30 - activity.get('benefit_applied', 0)))
        person['activity'] = None
        outcome, detail = 'completed', {'activity': activity['kind']}
    else:
        if activity.get('kind') == 'interaction' and activity['ends_at'] > state['time']:
            return state, []
        kind, target = approach['kind'], approach['target']
        if kind == 'find_room' and person['location'] == target:
            return _start_activity(state, person_id, 'rest', state['configuration']['rest_seconds'], rng)
        outcome, detail = 'completed', {}
        if kind == 'ask_reception':
            available_staff = [other for other in state['people'].values()
                          if other['location'] == 'reception' and other['role'] in ('manager', 'receptionist')
                          and other['health'] != 'dead' and not other.get('hidden')
                          and other['infection']['status'] not in ('turned', 'inactive')]
            staff = next((other for other in available_staff
                          if _shareable_claim(other, topic='road')), None) or next(iter(available_staff), None)
            if not staff:
                outcome = 'unattended'
            else:
                road_claim = _shareable_claim(staff, topic='road')
                if (not road_claim
                        and (approach.get('topic') == 'road'
                             or (person.get('intention') or {}).get('kind') == 'road_information')):
                    outcome = 'unhelpful_answer'
                    staff = None
                else:
                    claim = road_claim or 'Staff have no confirmed update about the road.'
                    confirmed = _confirmed_road_report(road_claim)
                    person['knowledge'].append({'kind': 'reported', 'claim': claim,
                                                'source': staff['id'], 'time': state['time'], 'topic': 'road'})
                    outcome, detail = 'delivered', {'source': staff['id'], 'claim': claim,
                                                    'topic': 'road', 'confirmed': confirmed}
        elif kind in ('ask_person', 'ask_companion', 'meet_companion'):
            other = state['people'].get(target)
            if (not other or other['location'] != person['location'] or other.get('escaped')
                    or other.get('hidden') or other.get('health') == 'dead'
                    or other.get('infection', {}).get('status') in ('turned', 'inactive')):
                outcome = 'unattended'
            else:
                claim = _shareable_claim(other, topic=approach.get('topic'))
                if claim:
                    person['knowledge'].append({'kind': 'reported', 'claim': claim,
                                                'source': other['id'], 'time': state['time'],
                                                **({'topic': approach['topic']} if approach.get('topic') else {})})
                    detail = {'source': other['id'], 'claim': claim,
                              **({'topic': approach['topic']} if approach.get('topic') else {})}
                    outcome = 'delivered'
                else:
                    outcome = 'unhelpful_answer'
            if kind == 'meet_companion' and other:
                if outcome == 'unattended':
                    known_value = person.get('known_person_locations', {}).get(target)
                    fallback = known_value.get('location') if isinstance(known_value, dict) else known_value
                    place = approach.get('known_location') or fallback
                    if place == person['location']:
                        known_locations = person.setdefault('known_person_locations', {})
                        if isinstance(known_locations.get(target), dict):
                            known_locations[target] = {**known_locations[target], 'location': None,
                                                        'observed_at': state['time'],
                                                        'source_kind': 'failed_search'}
                        else:
                            known_locations[target] = None
                        person['knowledge'].append({'kind': 'observation', 'target': target,
                                                    'claim': f"Could not find {other['name']} at their last known location.",
                                                    'source': 'witnessed', 'time': state['time'],
                                                    'place': place})
                elif outcome in ('delivered', 'unhelpful_answer'):
                    known_locations = person.setdefault('known_person_locations', {})
                    existing = known_locations.get(target)
                    if isinstance(existing, dict):
                        known_locations[target] = {**existing, 'location': person['location'],
                                                   'observed_at': state['time'],
                                                   'source_kind': 'direct_interaction'}
                    else:
                        known_locations[target] = person['location']
        elif kind == 'tell_person':
            other = state['people'].get(target)
            message = approach.get('message') or {}
            if not message:
                # The active v10 menu no longer offers generic messages. Keep
                # the inherited low-level v4 helper usable by its isolated
                # historical domain tests and callers.
                claim = next((item['claim'] for item in reversed(person['knowledge'])
                              if item.get('claim') and item.get('visibility') != 'private'), None)
                if (not other or other['location'] != person['location'] or other.get('escaped')
                        or other.get('hidden') or not claim):
                    outcome = 'not_delivered'
                else:
                    other['knowledge'].append({'kind': 'reported', 'claim': claim,
                                               'source': person_id, 'time': state['time'],
                                               'visibility': 'shared'})
                    detail = {'recipient': other['id'], 'claim': claim}
                    outcome = 'delivered'
                claim_record = None
                request = None
            else:
                from .intentions import _claim_id
                claim_record = next((item for item in person['knowledge']
                                     if item.get('claim') == message.get('claim')
                                     and item.get('topic') == message.get('topic')
                                     and item.get('source') == message.get('claim_source')
                                     and item.get('time') == message.get('claim_time')
                                     and _claim_id(item) == message.get('claim_id')
                                     and item.get('visibility') != 'private'), None)
                request = next((item for item in person.get('communication_requests', [])
                                if item.get('id') == message.get('request_id')
                                and item.get('status') == 'pending'
                                and item.get('source_event_id') == message.get('request_source_event_id')
                                and item.get('topic') == message.get('topic')
                                and item.get('recipient_id') == target), None)
            if message:
                detail = {'request_id': message.get('request_id'), 'claim_id': message.get('claim_id'),
                          'requested_recipient_id': message.get('recipient_id')}
                if (person.get('escaped') or person.get('hidden') or person.get('health') == 'dead'
                        or person.get('infection', {}).get('status') in ('turned', 'inactive')
                        or not other or other['location'] != person['location'] or other.get('escaped')
                        or other.get('hidden') or other.get('health') == 'dead'
                        or other.get('infection', {}).get('status') in ('turned', 'inactive')
                        or not claim_record or not request):
                    outcome = 'not_delivered'
                else:
                    claim = claim_record['claim']
                    other['knowledge'].append({'kind': 'reported', 'topic': message['topic'],
                                               'claim': claim, 'source': person_id,
                                               'original_source': claim_record.get('source'),
                                               'original_time': claim_record.get('time'),
                                               'time': state['time'], 'visibility': 'shared'})
                    request['status'] = 'answered'
                    request['answered_at'] = state['time']
                    person.setdefault('sent_messages', []).append({
                        'request_id': message['request_id'], 'claim_id': message['claim_id'],
                        'recipient_id': other['id'], 'sent_at': state['time'], 'outcome': 'delivered',
                    })
                    detail = {'recipient': other['id'], 'claim': claim, 'topic': message['topic'],
                              'claim_id': message['claim_id'], 'request_id': message['request_id'],
                              'request_source_event_id': message['request_source_event_id'],
                              'source': claim_record.get('source'), 'source_time': claim_record.get('time')}
                    outcome = 'delivered'
        elif kind == 'observe_outside':
            if person['location'] != 'car_park':
                outcome = 'not_observable'
            else:
                claim = ('I can see that the road is blocked.' if state['outside']['road_blocked']
                         else 'From here, the road appears passable.')
                person['knowledge'].append({'kind': 'observation', 'claim': claim,
                                            'source': 'witnessed', 'time': state['time'], 'topic': 'road'})
                detail = {'claim': claim}
        elif kind == 'seek_food':
            resource = 'food' if state['resources']['food'] > 0 else 'water_litres'
            if person['location'] != 'restaurant' or state['resources'][resource] <= 0:
                outcome = 'unavailable'
            else:
                return _start_activity(state, person_id, 'eating',
                                       state['configuration']['eating_seconds'], rng)
        elif kind == 'check_first_aid':
            if person['location'] != 'staff' or state['resources']['first_aid_kits'] <= 0:
                outcome = 'unavailable'
            else:
                person['possessions'].append('first_aid_kit')
                state['resources']['first_aid_kits'] -= 1
        elif kind == 'start_escape':
            outcome = 'completed'
        elif kind in ('stay_safe', 'wait'):
            outcome = 'completed'
        person['activity'] = None
    attempt = {'approach_id': approach.get('id'), 'intention_id': approach['intention_id'],
               'approach': approach['kind'],
               'target': approach['target'], 'time': state['time'], 'outcome': outcome,
               'observed_change': detail.get('claim') or detail.get('reason'),
               **({'inquiry_id': approach['inquiry_id']} if approach.get('inquiry_id') else {})}
    person['attempts'].append(attempt)
    person['last_approach_result'] = deepcopy(attempt)
    person['approach'] = None
    if outcome in ('delivered', 'completed') and approach['kind'] in (
            'rest_here', 'find_room', 'seek_food', 'stay_safe', 'start_escape'):
        person['intention']['status'] = 'completed'
        person['intention']['ended_at'] = state['time']
        person['intention']['end_reason'] = f"Approach {approach['kind']} completed"
    if (outcome == 'delivered' and approach.get('topic') == 'road'
            and _confirmed_road_report(detail.get('claim'))):
        inquiry_id = approach.get('inquiry_id')
        if inquiry_id and person.get('road_inquiry', {}).get('id') == inquiry_id:
            person['road_inquiry'].update({'status': 'answered', 'answered_at': state['time'],
                                           'answer_event_id': f"event-{state['event_sequence'] + 1}"})
            if (person.get('intention') or {}).get('kind') == 'road_information':
                person['intention'].update({'status': 'completed', 'ended_at': state['time'],
                                            'end_reason': 'Received a confirmed road report'})
    if (outcome == 'delivered' and approach['kind'] == 'tell_person'
            and approach.get('message', {}).get('topic') == 'road'
            and _confirmed_road_report(detail.get('claim'))):
        recipient = state['people'].get(detail.get('recipient'))
        inquiry_id = approach.get('message', {}).get('inquiry_id')
        if inquiry_id and recipient and recipient.get('road_inquiry', {}).get('id') == inquiry_id:
            recipient['road_inquiry'].update({'status': 'answered', 'answered_at': state['time'],
                                              'answer_event_id': f"event-{state['event_sequence'] + 1}"})
            if (recipient.get('intention') or {}).get('kind') == 'road_information':
                recipient['intention'].update({'status': 'completed', 'ended_at': state['time'],
                                               'end_reason': 'Received a confirmed road report'})
    person['next_decision_at'] = state['time']
    event_kind = 'approach_completed' if outcome in ('delivered', 'completed') else 'approach_failed'
    actors = [person_id]
    if detail.get('recipient'):
        actors.append(detail['recipient'])
    event = make_event(state, event_kind, actors, person['location'],
                       {'approach_id': attempt.get('approach_id'),
                        'intention_id': attempt['intention_id'], 'approach': attempt['approach'],
                        'target': attempt['target'],
                        'outcome': outcome,
                        **{field: deepcopy(approach[field]) for field in
                           ('inquiry_id', 'inquiry_source_id', 'inquiry_created_at')
                           if field in approach},
                        **detail})
    communication_events = []
    if (approach['kind'] == 'ask_person' and approach.get('topic')
            and outcome == 'unhelpful_answer' and approach['target'] in state['people']
            and not any(item.get('status') == 'pending'
                        and item.get('recipient_id') == person_id
                        and item.get('topic') == approach['topic']
                        and item.get('inquiry_id') == approach.get('inquiry_id')
                        for item in state['people'][approach['target']].get('communication_requests', []))):
        responder = state['people'][approach['target']]
        inquiry_id = approach.get('inquiry_id')
        request_event = make_event(state, 'information_requested', [person_id, responder['id']],
                                   person['location'], {
                                       'topic': approach['topic'],
                                       'question': approach.get('inquiry_reason'),
                                       'requester_id': person_id,
                                       'source_event_id': approach.get('inquiry_source_id'),
                                       'inquiry_id': inquiry_id,
                                       'approach_event_id': event['id'],
                                   })
        request = {'id': f"communication-request:{request_event['id']}",
                   'recipient_id': person_id, 'topic': approach['topic'],
                   'question': approach.get('inquiry_reason'),
                   'source_event_id': request_event['id'],
                   'request_source_event_id': approach.get('inquiry_source_id'),
                   'inquiry_id': inquiry_id,
                   'created_at': state['time'], 'status': 'pending'}
        responder.setdefault('communication_requests', []).append(request)
        responder.setdefault('pending_observations', []).append({
            'event_id': request_event['id'], 'kind': 'information_requested',
            'time': state['time'], 'location': person['location'],
            'actors': [person_id], 'description': f"{person['name']} asked about {approach['topic']}",
        })
        responder['decision_reasons'] = list(dict.fromkeys(
            [*responder.get('decision_reasons', []), 'information_requested']))
        responder['next_decision_at'] = state['time']
        communication_events.append(request_event)
        responder_activity = responder.get('activity')
        if responder_activity and responder_activity.get('status') in ('travelling', 'active'):
            if responder_activity.get('group_journey_id'):
                from .travel import _interrupt_group_journey
                communication_events.extend(_interrupt_group_journey(
                    state, responder_activity['group_journey_id'], 'information_requested'))
            else:
                responder_activity['status'] = 'interrupted'
                responder_activity['interrupted_at'] = state['time']
                responder_activity['interruption_event_id'] = request_event['id']
        from .history import record_person_history
        record_person_history(responder, request_event, 'information_requested')
    if approach['kind'] == 'meet_companion':
        known = person.setdefault('known_person_locations', {}).get(approach['target'])
        if isinstance(known, dict):
            known['source_id'] = event['id']
            known['observed_at'] = state['time']
            known['source_kind'] = ('searched_without_finding'
                                    if outcome == 'unattended' else 'direct_interaction')
        if outcome in ('delivered', 'unhelpful_answer'):
            person.setdefault('family_separations', {}).pop(approach['target'], None)
    from .history import record_person_history
    record_person_history(person, event, attempt['approach'], outcome)
    if detail.get('recipient'):
        recipient = state['people'][detail['recipient']]
        observation = {'event_id': event['id'], 'kind': 'message_received', 'time': state['time'],
                       'location': person['location'], 'actors': [person_id],
                       'description': 'Received a shared message'}
        recipient.setdefault('pending_observations', []).append(observation)
        from .history import record_person_history
        record_person_history(recipient, event, 'message_received', 'delivered')
        recipient['next_decision_at'] = state['time']
        activity = recipient.get('activity')
        if activity and activity.get('status') in ('travelling', 'active'):
            if activity.get('group_journey_id'):
                from .travel import _interrupt_group_journey
                communication_events.extend(_interrupt_group_journey(
                    state, activity['group_journey_id'], 'message_received'))
            else:
                activity['status'] = 'interrupted'
                activity['interrupted_at'] = state['time']
                activity['interruption_event_id'] = event['id']
                if activity.get('kind') == 'travel':
                    activity['progress_seconds'] = min(
                        activity['ends_at'] - activity['started_at'],
                        max(0, state['time'] - activity['started_at']))
    activity_events = []
    if person.get('intention') and person['intention'].get('status') == 'completed':
        person['approach'] = None
        state, activity_events = _start_activity(state, person_id, 'downtime',
                                                 state['configuration']['downtime_seconds'], rng)
    return state, [event, *communication_events, *activity_events]
