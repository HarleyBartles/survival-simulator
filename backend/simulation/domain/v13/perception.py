"""Version-thirteen family, offering, task, communication and room-access context."""

from copy import deepcopy

from ..v4.perception import perceive_v4
from ..v8.perception import _family_travel_context
from ..v9.context_history import compact_history_for_context
from .intentions import available_decisions_v13
from .person_state import normalize_person_context


def _request_context(state, person_id):
    person = state['people'][person_id]
    visible = []
    relevant_requests = {
        request_id for request_id in person.get('pending_room_access_request_ids', [])
    }
    relevant_requests.update(
        request['id'] for request in state.get('room_access_requests', {}).values()
        if (request.get('requester_id') == person_id
            or person_id in request.get('family_member_ids', [])))
    for request_id in sorted(relevant_requests):
        request = state.get('room_access_requests', {}).get(request_id)
        if not request or request.get('status') not in ('pending', 'admitted', 'refused', 'expired'):
            continue
        visitors = [{'person_id': visitor_id, 'name': state['people'][visitor_id]['name']}
                    for visitor_id in request.get('visitor_ids', [])
                    if visitor_id in state['people']]
        visible.append({'request_id': request['id'], 'room_id': request['room_id'],
                        'purpose': request['purpose'], 'visitors': visitors,
                        'stated_reason': request.get('stated_reason'),
                        'requested_at': request['requested_at'], 'status': request['status']})
    own_grants = [grant for grant in state.get('room_access_grants', {}).values()
                  if person_id in grant.get('visitor_ids', []) and grant.get('status') == 'active']
    return {'requests': visible,
            'active_visits': [{'room_id': grant['room_id'], 'purpose': grant['purpose'],
                               'started_at': grant['started_at']}
                              for grant in own_grants]}


def _work_task_context(state, person_id, options=None):
    person = state['people'][person_id]
    if person.get('role') != 'housekeeping':
        return []
    task_ids = {task_id for task_id in (person.get('active_work_task_id'),
                                        person.get('paused_work_task_id')) if task_id}
    offered = available_decisions_v13(state, person_id) if options is None else options
    task_ids.update(option['task_id'] for option in offered
                    if option.get('kind', '').startswith('work_task_') and option.get('task_id'))
    fields = ('id', 'type', 'department', 'source', 'purpose', 'priority', 'room_id',
              'due_at', 'review_at', 'status', 'owner_id', 'progress_seconds',
              'duration_seconds')
    return [{key: deepcopy(task[key]) for key in fields}
            for task_id in sorted(task_ids)
            if (task := state.get('work_tasks', {}).get(task_id))]


def perceive_v13(state, person_id, options=None):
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
    context['known_room_locations'] = deepcopy(person.get('known_room_locations', {}))
    context['temporary_care'] = deepcopy(person.get('temporary_care'))
    context['family_separations'] = deepcopy(person.get('family_separations', {}))
    context['care_offers'] = [deepcopy(offer) for offer in person.get('care_offers', [])
                              if offer.get('status') == 'pending']
    context['communication_requests'] = [deepcopy(request)
                                         for request in person.get('communication_requests', [])
                                         if request.get('status') == 'pending']
    context['communication_requests'] = [deepcopy(request)
                                         for request in person.get('communication_requests', [])
                                         if request.get('status') == 'pending']
    context['room_access'] = _request_context(state, person_id)
    context['road_inquiry'] = deepcopy(person.get('road_inquiry'))
    offering_definitions = {item['id']: item for item in state.get('location_offerings', [])}
    context['known_offerings'] = [
        {**deepcopy(offering_definitions[item['offering_id']]),
         'known_from': item['source'], 'known_at': item['observed_at']}
        for item in person.get('known_offerings', [])
        if item.get('offering_id') in offering_definitions
    ]
    context['offering_observations'] = deepcopy(person.get('offering_observations', {}))
    context['work_tasks'] = _work_task_context(state, person_id, options)
    context = normalize_person_context(context, state)
    context['decision_contract']['fields']['known_person_locations'] = {
        'source': 'this person\'s observations or named reports only',
        'shape': '{person_id, location, observed_at, source_id, source_kind}',
        'effect': 'The location is a last sighting, not a claim about current world location.'}
    context['decision_contract']['fields']['temporary_care'] = {
        'source': 'recorded accepted temporary-care transfer',
        'effect': 'Does not replace the original guardian relationship.'}
    context['decision_contract']['fields']['known_room_locations'] = {
        'source': 'assigned room, role knowledge, personal observation or named report',
        'effect': 'Room location supports navigation only; it does not authorize entry.'}
    context['decision_contract']['fields']['communication_requests'] = {
        'source': 'a question directly asked of this person and recorded from the exchange',
        'effect': 'A pending request can be answered only from this person\'s shareable knowledge.'}
    context['decision_contract']['fields']['known_offerings'] = {
        'source': 'scenario orientation or this person\'s own discovery',
        'effect': 'Describes activities and their requirements, not current stock, power, room occupancy or permission.'}
    context['decision_contract']['fields']['offering_observations'] = {
        'source': 'availability directly observed by this person while trying an offering',
        'effect': 'A local dated observation, not global inventory or another person\'s knowledge.'}
    context['decision_contract']['fields']['road_inquiry'] = {
        'source': 'a recorded unresolved question with its source event and time',
        'effect': 'Only an open inquiry without a confirmed personal road report enables a follow-up question.'}
    context['decision_contract']['fields']['work_tasks'] = {
        'source': 'housekeeping department work-list options and this worker\'s active or paused task',
        'fields': 'purpose, room, priority, due and review times, owner, status, source and progress',
        'priority_scale': 'normalized [0, 1]; 0 is lowest urgency and 1 is highest urgency',
        'effect': 'Supports weighing work against other priorities; it is not a command and does not reveal room occupancy or danger.'}
    context['decision_contract']['fields']['communication_requests'] = {
        'source': 'a question directly asked of this person and recorded from the exchange',
        'effect': 'A pending request can be answered only from this person\'s shareable knowledge.'}
    return context
