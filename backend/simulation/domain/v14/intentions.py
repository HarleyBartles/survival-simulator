"""Version-fourteen choices add location offerings and scheduled work tasks."""

from copy import deepcopy

from ..v4.intentions import (_claim_id, _retry_suppressed,
                             known_companion_targets)
from ..v4.approaches import _confirmed_road_report
from ..v9.intentions import available_decisions_v9
from ..v4.travel import _known_route
from ..v8.family_travel import present_dependents
from ..v8.intentions import _proposal, _request_for
from .offerings import offering_choices
from .tasks import TASK_REVIEW_DELAY_SECONDS, available_tasks


def _known_sighting(person, target_id):
    value = person.get('known_person_locations', {}).get(target_id)
    return value.get('location') if isinstance(value, dict) else value


def _room_corridor(state, room_id):
    return next((edge['from'] for edge in state['connections']
                 if edge['to'] == room_id
                 and state['locations'][edge['from']]['kind'].startswith('corridor')), None)


def _defer_work_task_option(state, task):
    review_at = state['time'] + TASK_REVIEW_DELAY_SECONDS
    return {'id': f"work_task:defer:{task['id']}:{review_at}",
            'label': 'Return this task to the work list for review in four hours',
            'kind': 'work_task_defer', 'task_id': task['id'],
            'reason': 'worker_prioritized_another_need_or_priority',
            'review_at': review_at}


def _confirmed_road_answer(person):
    return any(item.get('topic') == 'road' and _confirmed_road_report(item.get('claim'))
               and item.get('kind') in ('reported', 'observation')
               for item in person.get('knowledge', []))


def _road_inquiry_reason(state, person):
    inquiry = person.get('road_inquiry')
    if (not isinstance(inquiry, dict) or inquiry.get('status') != 'open'
            or not inquiry.get('reason') or not inquiry.get('source_id')
            or not isinstance(inquiry.get('created_at'), int)
            or inquiry['created_at'] > state['time']):
        return None
    if _confirmed_road_answer(person):
        return None
    return inquiry


def _inquiry_retry_suppressed(state, person, approach, target_id, inquiry_id):
    attempts = [item for item in person.get('attempts', [])
                if item.get('approach') == approach and item.get('target') == target_id
                and item.get('inquiry_id') == inquiry_id]
    if not attempts:
        return False
    last_time = attempts[-1].get('time', 0)
    changed = (any(item.get('time', -1) > last_time for item in person.get('knowledge', []))
               or any(item.get('time', -1) > last_time
                      for item in person.get('pending_observations', [])))
    return state['time'] - last_time < state['configuration']['repeat_wait_seconds'] and not changed


def _message_options(state, person, options):
    options = [option for option in options
               if not (option.get('kind') == 'approach' and option.get('approach') == 'tell_person')]
    visible_people = {other['id']: other for other in state['people'].values()
                      if other['id'] != person['id'] and other['location'] == person['location']
                      and not other.get('escaped') and not other.get('hidden')
                      and other.get('health') != 'dead'
                      and other.get('infection', {}).get('status') not in ('turned', 'inactive')}
    sent = {(item.get('request_id'), item.get('claim_id'), item.get('recipient_id'))
            for item in person.get('sent_messages', []) if item.get('outcome') == 'delivered'}
    claims = [claim for claim in person.get('knowledge', [])
              if claim.get('claim') and claim.get('visibility') != 'private']
    for request in person.get('communication_requests', []):
        recipient_id = request.get('recipient_id')
        if (request.get('status') != 'pending' or recipient_id not in visible_people
                or not request.get('id') or not request.get('source_event_id')
                or not isinstance(request.get('created_at'), int)
                or request['created_at'] > state['time']):
            continue
        for claim in claims:
            if request.get('topic') != claim.get('topic'):
                continue
            claim_id = _claim_id(claim)
            if (request['id'], claim_id, recipient_id) in sent:
                continue
            options.append({
                'id': f"approach:tell_person:{recipient_id}:{request['id']}:{claim_id}",
                'label': f"Answer {visible_people[recipient_id]['name']}: {claim['claim']}",
                'kind': 'approach', 'approach': 'tell_person', 'target': recipient_id,
                'message': {'request_id': request['id'], 'request_source_event_id': request['source_event_id'],
                            'topic': request['topic'], 'claim_id': claim_id,
                            'inquiry_id': request.get('inquiry_id'),
                            'claim': claim['claim'], 'claim_source': claim.get('source'),
                            'claim_time': claim.get('time'), 'recipient_id': recipient_id},
            })
    return options


def _selected_approach(option):
    if option.get('kind') == 'family_travel_proposal':
        return option.get('selected_approach')
    return option.get('approach')


def _is_road_only_option(option, person):
    intention = person.get('intention') or {}
    approach = _selected_approach(option)
    if approach in ('start_escape', 'observe_outside'):
        return True
    if approach == 'ask_reception':
        return (option.get('topic') == 'road' or bool(option.get('inquiry_id'))
                or intention.get('kind') == 'road_information')
    if approach == 'ask_person':
        return (option.get('topic') == 'road' or bool(option.get('inquiry_id')
                or intention.get('kind') == 'road_information'))
    return (option.get('kind') == 'intention_change'
            and option.get('intention_kind') in ('leave', 'road_information'))


def _is_unproductive_retry(state, person, option):
    return (option.get('approach') == 'check_first_aid'
            and _retry_suppressed(state, person, 'check_first_aid', option.get('target')))


def _is_ineligible_care_offer(person, option):
    if option.get('kind') != 'care_offer':
        return False
    return (person.get('age', 18) < 18 or person.get('hidden') or person.get('escaped')
            or person.get('health') == 'dead'
            or person.get('infection', {}).get('status') in ('turned', 'inactive'))


_ANY_COMPANION_TARGET = object()


def _step_matches_intention(state, option, intention_kind, target_id=None, person_id=None):
    approach = option.get('approach')
    kind = option.get('kind')
    action = option.get('id', '').split(':', 1)[0] if kind == 'action' else None
    if intention_kind == 'help':
        return (approach in ('check_first_aid', 'treat', 'defend', 'restrain')
                or action in ('treat', 'defend', 'restrain')
                or kind in ('work_task_claim', 'work_task_resume', 'work_task_key_entry',
                            'care_call_help')
                or kind == 'room_access_request' and option.get('purpose') == 'emergency_shelter')
    if intention_kind == 'duty':
        return (approach == 'check_first_aid'
                or kind in ('work_task_claim', 'work_task_resume', 'work_task_key_entry'))
    if intention_kind == 'food_water':
        offering_id = option.get('offering_id')
        offering = next((item for item in state.get('location_offerings', [])
                         if item['id'] == offering_id), None)
        return bool(offering and offering.get('purpose') in ('hunger', 'thirst'))
    if intention_kind == 'rest':
        offering_id = option.get('offering_id')
        offering = next((item for item in state.get('location_offerings', [])
                         if item['id'] == offering_id), None)
        return bool(offering and offering.get('purpose') in ('rest', 'leisure'))
    if intention_kind == 'companionship':
        if approach in ('meet_companion', 'ask_companion'):
            return option.get('target') == target_id
        if (kind == 'family_travel_proposal'
                and option.get('selected_approach') in ('meet_companion', 'ask_companion')):
            return option.get('selected_target') == target_id
        if (kind == 'family_travel_proposal' and option.get('purpose') == 'room_access'
                and option.get('room_access_host_id') == target_id):
            person = state.get('people', {}).get(person_id)
            return bool(person and _known_sighting(person, target_id)
                        == option.get('room_access_room_id'))
        if kind == 'room_access_request' and option.get('purpose') == 'social_visit':
            visitor_ids = option.get('visitor_ids', [])
            visitor = state['people'].get(visitor_ids[0]) if visitor_ids else None
            return bool(visitor and _known_sighting(visitor, target_id) == option.get('room_id'))
        return (kind == 'wait' and option.get('wait_kind') == 'person'
                and option.get('target') == target_id)
    if intention_kind == 'safety':
        return (option.get('id') == 'hide'
                or kind == 'wait' and option.get('wait_kind') == 'safety'
                or kind == 'room_access_request' and option.get('purpose') == 'emergency_shelter'
                or option.get('purpose') == 'emergency_shelter')
    return False


def _has_feasible_intention_step(state, person, intention_kind,
                                 target_id=_ANY_COMPANION_TARGET):
    if intention_kind == 'companionship':
        known_targets = known_companion_targets(state, person)
        targets = (known_targets if target_id is _ANY_COMPANION_TARGET
                   else ([target_id] if target_id in known_targets else []))
        if not targets:
            return False
    else:
        targets = [None]

    for candidate_target in targets:
        candidate = person.copy()
        candidate['intention'] = {
            'id': f"intent-{person['id']}-candidate", 'kind': intention_kind,
            'target': candidate_target, 'status': 'active', 'started_at': state['time'],
            'reason': 'Candidate intention feasibility check',
        }
        candidate_state = state.copy()
        candidate_state['people'] = state['people'].copy()
        candidate_state['people'][person['id']] = candidate
        options = available_decisions_v14(
            candidate_state, person['id'], _include_intention_switches=False)
        if any(_step_matches_intention(candidate_state, option, intention_kind,
                                       candidate_target, person['id']) for option in options):
            return True
    return False


def _legacy_v14_place_choice(option):
    approach = _selected_approach(option)
    return (option.get('kind') in ('recreation', 'recreation_travel')
            or approach in ('seek_food', 'rest_here', 'find_room'))


def _manager_request_options(state, manager_id):
    manager = state['people'][manager_id]
    if manager.get('role') != 'manager':
        return []
    pending_offer = state.get('pending_manager_task_offer_id')
    roster = sorted(({'person_id': item['person_id'], 'name': item['name']}
                     for item in manager.get('known_staff_roster', [])
                     if item.get('role') == 'housekeeping'), key=lambda item: item['person_id'])
    options = []
    for request in sorted(state.get('guest_service_requests', {}).values(),
                          key=lambda item: item['id']):
        if (request.get('manager_id') != manager_id
                or request.get('status') not in ('forwarded', 'deferred')
                or request.get('status') == 'deferred'
                and request.get('review_at', state['time'] + 1) > state['time']):
            continue
        existing = state.get('work_tasks', {}).get(request.get('task_id'))
        if not existing:
            candidates = [task for task in state.get('work_tasks', {}).values()
                          if task.get('type') == 'room_cleaning'
                          and task.get('room_id') == request.get('room_id')
                          and task.get('status') not in ('completed', 'cancelled')]
            existing = min(candidates, key=lambda task: task['id']) if candidates else None
        if not pending_offer:
            if existing and (existing.get('owner_id') or existing.get('assignee_id')
                             or existing.get('status') in ('offered', 'claimed', 'in_progress', 'paused')):
                options.append({
                    'id': f"manager_request:link:{request['id']}:{existing['id']}",
                    'label': f"Link the request to the existing cleaning task for {request['room_id'].replace('_', ' ')}",
                    'kind': 'manager_guest_request_link_existing',
                    'request_id': request['id'], 'task_id': existing['id'],
                })
            else:
                task_id = existing['id'] if existing else None
                create_or_link = 'link' if existing else 'create'
                for worker in roster:
                    options.append({
                        'id': f"manager_request:offer:{request['id']}:{task_id or 'new'}:{worker['person_id']}",
                        'label': (f"{create_or_link.title()} the cleaning task for "
                                  f"{request['room_id'].replace('_', ' ')} and offer it to {worker['name']}"),
                        'kind': 'manager_guest_request_offer',
                        'request_id': request['id'], 'task_id': task_id,
                        'worker_id': worker['person_id'],
                    })
        options.extend([
            {'id': f"manager_request:decline:{request['id']}",
             'label': 'Decline this room-cleaning request',
             'kind': 'manager_guest_request_decline', 'request_id': request['id']},
            {'id': f"manager_request:defer:{request['id']}",
             'label': 'Return to this room-cleaning request in four hours',
             'kind': 'manager_guest_request_defer', 'request_id': request['id']},
        ])
    return options


def available_decisions_v14(state, person_id, *, _include_intention_switches=True):
    person = state['people'][person_id]
    if (person.get('escaped') or person.get('health') == 'dead'
            or person.get('infection', {}).get('status') in ('turned', 'inactive')):
        return []
    if person.get('age', 18) < 13 and any(
            request.get('status') == 'pending' and person_id in request.get('visitor_ids', [])
            and request.get('requester_id') != person_id
            for request in state.get('room_access_requests', {}).values()):
        return []
    options = available_decisions_v9(state, person_id)
    if _request_for(state, person_id):
        return options
    intention = person.get('intention') or {}
    inquiry = _road_inquiry_reason(state, person)
    options = [option for option in options
               if not _is_road_only_option(option, person)]
    # The inherited generic reception action still resolves as a road report.
    # v14 adds sourced road inquiries explicitly below; other reception interactions
    # remain unavailable until their typed tasks and outcomes exist.
    options = [option for option in options if _selected_approach(option) != 'ask_reception']
    options = [option for option in options
               if not _is_ineligible_care_offer(person, option)]
    options = [option for option in options if not _is_unproductive_retry(state, person, option)]
    if _include_intention_switches:
        options = [option for option in options
                   if (option.get('kind') != 'intention_change'
                       or _has_feasible_intention_step(
                           state, person, option.get('intention_kind')))]
    options = _message_options(state, person, options)
    reception_post = state.get('work_tasks', {}).get('reception-post')
    if (person.get('role') == 'receptionist' and person.get('location') == 'reception'
            and reception_post and reception_post.get('status') == 'available'):
        options.append({'id': 'reception_post:claim',
                        'label': 'Take responsibility for the reception desk',
                        'kind': 'reception_post_claim', 'task_id': reception_post['id']})
    if (person.get('role') == 'guest' and person.get('age', 18) >= 13
            and person.get('location') == 'reception' and person.get('bedroom')
            and not person.get('hidden') and person.get('health') != 'dead'
            and person.get('infection', {}).get('status') not in ('turned', 'inactive')
            and person.get('known_room_locations', {}).get(person.get('bedroom'), {}).get(
                'source_kind') == 'assigned_room'):
        pending_request = any(
            request.get('requester_id') == person_id
            and request.get('room_id') == person['bedroom']
            and request.get('service_type') == 'room_cleaning'
            and request.get('status') in ('at_reception', 'forwarded', 'offered', 'assigned')
            for request in state.get('guest_service_requests', {}).values())
        if not pending_request:
            for receptionist in state['people'].values():
                if (receptionist.get('role') != 'receptionist'
                        or receptionist.get('location') != 'reception'
                        or receptionist.get('hidden')
                        or receptionist.get('health') == 'dead'
                        or receptionist.get('infection', {}).get('status') in ('turned', 'inactive')
                        or reception_post is None
                        or reception_post.get('owner_id') != receptionist['id']
                        or reception_post.get('status') != 'claimed'):
                    continue
                options.append({
                    'id': f"guest_service_request:room_cleaning:{receptionist['id']}",
                    'label': f"Ask {receptionist['name']} at reception to clean your room",
                    'kind': 'guest_service_request', 'service_type': 'room_cleaning',
                    'room_id': person['bedroom'], 'recipient_id': receptionist['id'],
                })
    if (person.get('role') == 'receptionist' and person.get('location') == 'reception'
            and not person.get('hidden') and person.get('health') != 'dead'
            and person.get('infection', {}).get('status') not in ('turned', 'inactive')):
        managers = [other for other in state['people'].values()
                    if other.get('role') == 'manager' and other.get('location') == 'reception'
                    and not other.get('hidden')
                    and other.get('health') != 'dead'
                    and other.get('infection', {}).get('status') not in ('turned', 'inactive')]
        for request in sorted(state.get('guest_service_requests', {}).values(),
                              key=lambda item: item['id']):
            if (request.get('status') != 'at_reception'
                    or request.get('receptionist_id') != person_id):
                continue
            for manager in managers:
                options.append({
                    'id': f"guest_service_request:forward:{request['id']}:{manager['id']}",
                    'label': f"Forward the room-cleaning request to {manager['name']}",
                    'kind': 'receptionist_forward_request', 'request_id': request['id'],
                    'manager_id': manager['id'],
                })
    if person.get('role') == 'manager':
        options.extend(_manager_request_options(state, person_id))
    if (inquiry and person.get('role') not in ('manager', 'receptionist')
            and person.get('age', 18) >= 13
            and not _inquiry_retry_suppressed(
                state, person, 'ask_reception', 'reception', inquiry.get('id'))
            and 'reception' in person.get('known_locations', [])
            and _known_route(state, person, 'reception') is not None):
        base = {'id': f"approach:ask_reception:reception:{inquiry['id']}",
                'label': f"Ask reception about {inquiry['reason']}",
                'kind': 'approach', 'approach': 'ask_reception',
                'target': 'reception', 'topic': 'road', 'inquiry_id': inquiry.get('id'),
                'inquiry_reason': inquiry['reason'], 'inquiry_source_id': inquiry['source_id'],
                'inquiry_created_at': inquiry['created_at']}
        dependents = present_dependents(state, person_id)
        proposal = _proposal(state, person, base, 'reception', allow_retry=True) if dependents else None
        if proposal:
            proposal['selected_option'] = {key: base[key] for key in
                                           ('topic', 'inquiry_id', 'inquiry_reason',
                                            'inquiry_source_id', 'inquiry_created_at')}
            proposal.update(proposal['selected_option'])
            options.append(proposal)
        elif not dependents:
            options.append(base)
    if inquiry and person.get('age', 18) >= 13:
        companion_ids = {relation.get('person_id') for relation in person.get('relationships', [])
                         if relation.get('kind') == 'companion'}
        for other_id in sorted(companion_ids):
            other = state['people'].get(other_id)
            if (not other or other.get('location') != person.get('location')
                    or other.get('hidden') or other.get('escaped') or other.get('health') == 'dead'
                    or other.get('infection', {}).get('status') in ('turned', 'inactive')
                    or _inquiry_retry_suppressed(state, person, 'ask_person', other_id,
                                                 inquiry.get('id'))):
                continue
            ask = {'id': f'approach:ask_person:{other_id}:road:{inquiry["id"]}',
                   'label': f"Ask {other['name']} about {inquiry['reason']}",
                   'kind': 'approach', 'approach': 'ask_person', 'target': other_id,
                   'topic': 'road', 'inquiry_id': inquiry.get('id'),
                   'inquiry_reason': inquiry['reason'],
                   'inquiry_source_id': inquiry['source_id'],
                   'inquiry_created_at': inquiry['created_at']}
            options.append(ask)
    for option in options:
        if (option.get('kind') == 'family_travel_proposal'
                and option.get('selected_approach') == 'meet_companion'
                and state['locations'].get(option.get('destination'), {}).get('kind') == 'bedroom'):
            room_id = option['destination']
            corridor = _room_corridor(state, room_id)
            if corridor and _known_route(state, person, corridor) is not None:
                option.update({'id': f"family_travel:propose:room_access:{room_id}",
                               'label': f"Ask your family to come with you to {room_id.replace('_', ' ')}",
                               'destination': corridor, 'selected_approach': 'travel_to',
                               'selected_target': corridor, 'purpose': 'room_access',
                               'room_access_room_id': room_id,
                               'room_access_host_id': option.get('selected_target'),
                               'stated_reason': (person.get('intention') or {}).get('reason',
                                                 'Would like to visit')})
    def points_to_private_room(option):
        if option.get('kind') == 'approach' and option.get('approach') == 'meet_companion':
            target_id = option.get('target')
            location = _known_sighting(person, target_id)
            return bool(location and state['locations'].get(location, {}).get('kind') == 'bedroom')
        if option.get('kind') == 'family_travel_proposal' and option.get('selected_approach') == 'meet_companion':
            return state['locations'].get(option.get('destination'), {}).get('kind') == 'bedroom'
        return False

    options = [option for option in options if not points_to_private_room(option)]
    activity = person.get('activity') or {}
    if activity.get('status') == 'travelling':
        return options

    for request in state.get('room_access_requests', {}).values():
        visitor = state['people'].get(request.get('requester_id'))
        visitor_present = bool(visitor and visitor.get('location') == _room_corridor(state, request.get('room_id'))
                               and not visitor.get('hidden') and visitor.get('health') != 'dead'
                               and visitor.get('infection', {}).get('status') not in ('turned', 'inactive'))
        if (request.get('status') == 'pending' and request.get('expires_at', 0) > state['time']
                and visitor_present
                and person_id in request.get('host_ids', [])
                and person.get('age', 18) >= 13
                and person.get('location') == request.get('room_id')
                and request['id'] in person.get('pending_room_access_request_ids', [])):
            visitor_names = [state['people'][visitor_id]['name']
                             for visitor_id in request.get('visitor_ids', [])
                             if visitor_id in state['people']]
            visitors = ', '.join(visitor_names) or 'A visitor'
            options.extend([
                {'id': f"room_access:admit:{request['id']}",
                 'label': f"Let {visitors} visit",
                 'kind': 'room_access_response', 'request_id': request['id'], 'response': 'admit'},
                {'id': f"room_access:refuse:{request['id']}",
                 'label': f"Do not let {visitors} into the room",
                 'kind': 'room_access_response', 'request_id': request['id'], 'response': 'refuse'},
                {'id': f"room_access:later:{request['id']}",
                 'label': f"Ask {visitors} to come back later",
                 'kind': 'room_access_response', 'request_id': request['id'], 'response': 'later'},
            ])

    target_id = intention.get('target')
    known_room = _known_sighting(person, target_id) if target_id else None
    if (person.get('age', 18) >= 13 and intention.get('kind') == 'companionship'
            and target_id in state['people']
            and known_room and known_room in person.get('known_room_locations', {})
            and known_room != person.get('bedroom')):
        corridor = _room_corridor(state, known_room)
        dependents = present_dependents(state, person_id)
        if (corridor and not dependents
                and (person['location'] == corridor or _known_route(state, person, corridor) is not None)):
            options.append({'id': f'room_access:request:{known_room}',
                            'label': f"Ask to visit {state['people'][target_id]['name']} in their room",
                            'kind': 'room_access_request', 'room_id': known_room,
                            'corridor_id': corridor, 'visitor_ids': [person_id],
                            'purpose': 'social_visit',
                            'stated_reason': intention.get('reason', 'Would like to visit')})
    if 13 <= person.get('age', 18) < 18:
        for request in state.get('room_access_requests', {}).values():
            if (person_id in request.get('family_member_ids', [])
                    and person_id not in request.get('visitor_ids', [])
                    and request.get('status') in ('pending', 'admitted')
                    and person['location'] == _room_corridor(state, request.get('room_id'))):
                options.append({'id': f"room_access:teen_request:{request['id']}:{person_id}",
                                'label': 'Decide whether to join the family visit',
                                'kind': 'room_access_request', 'room_id': request['room_id'],
                                'corridor_id': _room_corridor(state, request['room_id']),
                                'visitor_ids': [person_id], 'purpose': 'social_visit',
                                'stated_reason': 'I decided that I want to join this visit'})
    if (person.get('age', 18) >= 13 and intention.get('kind') == 'companionship'
            and target_id in state['people'] and known_room and known_room in person.get('known_room_locations', {})):
        corridor = _room_corridor(state, known_room)
        dependents = present_dependents(state, person_id)
        if corridor and dependents and person['location'] == corridor:
            visitors = [person_id, *(child_id for child_id in dependents
                                     if state['people'][child_id].get('age', 18) < 13)]
            options.append({'id': f'room_access:request:{known_room}',
                            'label': f"Ask to visit {state['people'][target_id]['name']} with your young children",
                            'kind': 'room_access_request', 'room_id': known_room,
                            'corridor_id': corridor, 'visitor_ids': visitors,
                            'purpose': 'social_visit',
                            'stated_reason': intention.get('reason', 'Would like to visit')})

    if (person.get('role') == 'housekeeping' and intention.get('kind') == 'duty'
            and not person.get('active_work_task_id')
            and not person.get('paused_work_task_id')):
        candidates = []
        for task in available_tasks(state, 'housekeeping'):
            room_id = task.get('room_id')
            corridor = _room_corridor(state, room_id) if room_id else None
            if (not room_id or room_id not in person.get('known_room_locations', {})
                    or room_id == person.get('location') or not corridor):
                continue
            route = _known_route(state, person, corridor)
            if route is not None:
                candidates.append((len(route), task['id'], task, corridor))
        for _, _, task, corridor in sorted(candidates)[:6]:
            options.append({'id': f"work_task:claim:{task['id']}",
                            'label': f"Take the scheduled task to clean {task['room_id'].replace('_', ' ')}",
                            'kind': 'work_task_claim', 'task_id': task['id'],
                            'room_id': task['room_id'], 'corridor_id': corridor,
                            'purpose': 'work_access', 'task_source': deepcopy(task['source']),
                            'due_at': task['due_at'], 'duration_seconds': task['duration_seconds']})
    if person.get('role') == 'housekeeping':
        for offer in state.get('manager_task_offers', {}).values():
            if offer.get('status') != 'pending' or offer.get('worker_id') != person_id:
                continue
            task = state.get('work_tasks', {}).get(offer.get('task_id'))
            corridor = _room_corridor(state, (task or {}).get('room_id'))
            if not task or not corridor:
                continue
            if not person.get('active_work_task_id') and not person.get('paused_work_task_id'):
                route = _known_route(state, person, corridor)
                if route is not None:
                    options.append({
                        'id': f"work_task_offer:accept:{offer['id']}",
                        'label': f"Accept the manager's task to clean {task['room_id'].replace('_', ' ')}",
                        'kind': 'work_task_offer_response', 'response': 'accept',
                        'offer_id': offer['id'], 'task_id': task['id'],
                        'corridor_id': corridor,
                    })
            options.extend([
                {'id': f"work_task_offer:decline:{offer['id']}",
                 'label': 'Decline the manager task offer', 'kind': 'work_task_offer_response',
                 'response': 'decline', 'offer_id': offer['id'], 'task_id': task['id']},
                {'id': f"work_task_offer:defer:{offer['id']}",
                 'label': 'Defer the manager task offer for four hours', 'kind': 'work_task_offer_response',
                 'response': 'defer', 'offer_id': offer['id'], 'task_id': task['id']},
            ])
    active_task_id = person.get('active_work_task_id')
    active_task = state.get('work_tasks', {}).get(active_task_id)
    if (active_task and active_task.get('owner_id') == person_id
            and active_task.get('status') in ('claimed', 'in_progress')
            and (person.get('activity') or {}).get('status') == 'interrupted'):
        if (active_task.get('status') == 'in_progress'
                and (person.get('activity') or {}).get('kind') == 'work_task'
                and person.get('location') == (active_task.get('room_id')
                                               or active_task.get('location_id'))):
            options.append({'id': f'work_task:resume:{active_task_id}',
                            'label': f"Resume interrupted work: {active_task.get('purpose', 'task')}",
                            'kind': 'work_task_resume', 'task_id': active_task_id})
        options.append({'id': f'work_task:release:{active_task_id}',
                        'label': 'Stop this task and release it for another worker',
                        'kind': 'work_task_release', 'task_id': active_task_id})
    if (active_task and active_task.get('owner_id') == person_id
            and active_task.get('status') in ('claimed', 'in_progress')):
        options.append(_defer_work_task_option(state, active_task))
    paused_task_id = person.get('paused_work_task_id')
    paused_task = state.get('work_tasks', {}).get(paused_task_id)
    if (paused_task and paused_task.get('owner_id') == person_id
            and paused_task.get('status') == 'paused'
            and (person.get('activity') or {}).get('status') != 'travelling'):
        options.append({'id': f'work_task:resume:{paused_task_id}',
                        'label': f"Resume paused work: {paused_task.get('purpose', 'task')}",
                        'kind': 'work_task_resume', 'task_id': paused_task_id})
        options.append({'id': f'work_task:release:{paused_task_id}',
                        'label': 'Release the paused task for another worker',
                        'kind': 'work_task_release', 'task_id': paused_task_id})
        options.append(_defer_work_task_option(state, paused_task))
    if (person.get('role') == 'housekeeping' and intention.get('kind') == 'duty'
            and active_task and active_task.get('owner_id') == person_id
            and active_task.get('status') == 'claimed'):
        silent_requests = [request for request in state.get('room_access_requests', {}).values()
                           if request.get('work_task_id') == active_task_id
                           and request.get('requester_id') == person_id
                           and request.get('status') == 'expired'
                           and request.get('expiry_event_id')]
        known_refusal = any(request.get('room_id') == active_task.get('room_id')
                            and request.get('status') == 'refused'
                            and person_id in request.get('visitor_ids', [])
                            for request in state.get('room_access_requests', {}).values())
        if silent_requests and not known_refusal:
            request = max(silent_requests, key=lambda item: item.get('expired_at', 0))
            room_id = active_task['room_id']
            route = _known_route(state, person, room_id)
            if (person.get('location') != room_id and route is not None
                    and room_id in person.get('known_room_locations', {})):
                options.append({'id': f"work_task:key_entry:{active_task_id}:{request['id']}",
                                'label': 'Use the work key to enter after nobody answered the knock',
                                'kind': 'work_task_key_entry', 'task_id': active_task_id,
                                'request_id': request['id'], 'room_id': room_id,
                                'purpose': 'work_access'})

    if person.get('role') == 'security':
        threats = {}
        for observation in person.get('pending_observations', []):
            room_id = observation.get('location')
            observed_at = observation.get('time', state['time'])
            if (observation.get('kind') in {'turned', 'bitten', 'zombie_attack', 'defence_failed'}
                    and state['locations'].get(room_id, {}).get('kind') == 'bedroom'
                    and room_id != person.get('location')
                    and 0 <= state['time'] - observed_at <= 300
                    and room_id in person.get('known_room_locations', {})
                    and _known_route(state, person, room_id) is not None):
                threats.setdefault(room_id, observation)
        for room_id, observation in sorted(threats.items()):
            options.append({'id': f"room_access:security:{room_id}:{observation['event_id']}",
                            'label': 'Enter the room to respond to the threat you observed',
                            'kind': 'security_room_entry', 'room_id': room_id,
                            'purpose': 'observed_immediate_threat',
                            'source_event_id': observation['event_id']})

    current_threat = next((observation for observation in reversed(person.get('pending_observations', []))
                           if observation.get('kind') in {'turned', 'bitten', 'zombie_attack', 'defence_failed'}
                           and 0 <= state['time'] - observation.get('time', state['time']) <= 300), None)
    already_waiting_for_room = any(request.get('status') == 'pending'
                                   and request.get('requester_id') == person_id
                                   for request in state.get('room_access_requests', {}).values())
    if (current_threat and person.get('role') == 'guest' and person.get('age', 18) >= 13
            and not already_waiting_for_room):
        shelter_rooms = []
        for room_id in person.get('known_room_locations', {}):
            if room_id == person.get('bedroom') or state['locations'].get(room_id, {}).get('kind') != 'bedroom':
                continue
            route = _known_route(state, person, room_id)
            corridor = _room_corridor(state, room_id)
            if route is not None and corridor:
                shelter_rooms.append((len(route), room_id, corridor))
        dependents = present_dependents(state, person_id)
        for _, room_id, corridor in sorted(shelter_rooms)[:3]:
            stated_reason = f"I saw this immediate threat: {current_threat.get('description', current_threat['kind'])}"
            if dependents:
                base = {'id': f'emergency_room_access:{room_id}',
                        'label': 'Take the family to shelter from the threat observed',
                        'kind': 'approach', 'approach': 'travel_to', 'target': corridor}
                proposal = _proposal(state, person, base, corridor)
                if proposal:
                    proposal.update({'purpose': 'room_access', 'room_access_room_id': room_id,
                                     'room_access_host_id': None,
                                     'stated_reason': stated_reason,
                                     'room_access_purpose': 'emergency_shelter'})
                    options.append(proposal)
            else:
                options.append({'id': f'room_access:shelter:{room_id}:{current_threat.get("event_id")}',
                                'label': 'Ask for emergency shelter from the threat you observed',
                                'kind': 'room_access_request', 'room_id': room_id,
                                'corridor_id': corridor, 'visitor_ids': [person_id],
                                'purpose': 'emergency_shelter', 'source_id': current_threat.get('event_id'),
                                'stated_reason': stated_reason})

    options = [option for option in options if not _legacy_v14_place_choice(option)]
    options.extend(offering_choices(state, person))
    return options
