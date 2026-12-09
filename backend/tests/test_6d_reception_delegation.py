import pytest
from types import SimpleNamespace

from simulation.domain.versions import (
    CURRENT_SIMULATION_VERSION,
    functions_for_version,
    scenario_for_version,
)
from simulation.domain.v13.scenario import generate_scenario_v13
from simulation.domain.v14.intentions import available_decisions_v14
from simulation.domain.v14.perception import perceive_v14
from simulation.domain.v14.simulation import evolve_moment_v14
from simulation.domain.v14.tasks import (claim_reception_post, deliver_guest_service_request,
                                         expire_guest_service_requests,
                                         forward_guest_service_request, release_reception_post,
                                         complete_task, respond_to_manager_task_offer, review_deferred_tasks,
                                         review_deferred_guest_service_requests)
from simulation.domain.v4.schedule import next_boundary


def _pending_manager_offer(seed, *, create_new_task=False):
    state = scenario_for_version(14, seed)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('age', 18) >= 13)
    receptionist = next(person for person in state['people'].values()
                        if person['role'] == 'receptionist')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    if create_new_task:
        for task_id, task in list(state['work_tasks'].items()):
            if task.get('type') == 'room_cleaning' and task.get('room_id') == guest['bedroom']:
                del state['work_tasks'][task_id]
    for person in (guest, receptionist, manager):
        person.update({'location': 'reception', 'activity': None,
                       'next_decision_at': state['time']})
    state, _ = claim_reception_post(state, receptionist['id'])
    request_option = next(item for item in available_decisions_v14(state, guest['id'])
                          if item.get('kind') == 'guest_service_request')
    state, events = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': guest['id']}, answer={'option_id': request_option['id']},
        request_id='request-guest')])
    request_id = next(event['data']['request_id'] for event in events
                      if event['kind'] == 'guest_service_request_delivered')
    forward = next(item for item in available_decisions_v14(state, receptionist['id'])
                   if item.get('kind') == 'receptionist_forward_request')
    state, _ = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': receptionist['id']}, answer={'option_id': forward['id']},
        request_id='request-forward')])
    offer = next(item for item in available_decisions_v14(state, manager['id'])
                 if item.get('kind') == 'manager_guest_request_offer')
    state, _ = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': manager['id']}, answer={'option_id': offer['id']},
        request_id='request-manager')])
    return state, request_id, manager['id'], offer['worker_id'], offer['task_id'], \
        state['pending_manager_task_offer_id']


def _forwarded_request(seed):
    state = scenario_for_version(14, seed)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('age', 18) >= 13)
    receptionist = next(person for person in state['people'].values()
                        if person['role'] == 'receptionist')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    for person in (guest, receptionist, manager):
        person.update({'location': 'reception', 'activity': None,
                       'next_decision_at': state['time']})
    state, _ = claim_reception_post(state, receptionist['id'])
    request_option = next(item for item in available_decisions_v14(state, guest['id'])
                          if item.get('kind') == 'guest_service_request')
    state, events = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': guest['id']}, answer={'option_id': request_option['id']},
        request_id='request-guest')])
    request_id = next(event['data']['request_id'] for event in events
                      if event['kind'] == 'guest_service_request_delivered')
    forward = next(item for item in available_decisions_v14(state, receptionist['id'])
                   if item.get('kind') == 'receptionist_forward_request')
    state, _ = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': receptionist['id']}, answer={'option_id': forward['id']},
        request_id='request-forward')])
    return state, guest['id'], receptionist['id'], manager['id'], request_id


def test_reception_delegation_is_the_current_snapshot_ruleset():
    current = scenario_for_version(CURRENT_SIMULATION_VERSION, 17)
    assert current['version'] == CURRENT_SIMULATION_VERSION
    assert functions_for_version(CURRENT_SIMULATION_VERSION)['simulation_version'] == current['version']

    with pytest.raises(ValueError, match='Unsupported snapshot version: 13'):
        functions_for_version(13)


def test_scenario_initializes_reception_post_and_scoped_staff_service_knowledge():
    state = scenario_for_version(14, 17)

    assert state['guest_service_requests'] == {}
    assert state['guest_service_request_sequence'] == 0
    post = state['work_tasks']['reception-post']
    assert (post['type'], post['department'], post['location_id'], post['status'], post['owner_id']) == (
        'reception_post', 'reception', 'reception', 'available', None)

    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    roster = manager['known_staff_roster']
    assert roster
    assert all(set(item) == {'person_id', 'name', 'role'} for item in roster)
    assert all('location' not in item and 'intention' not in item and 'needs' not in item
               for item in roster)

    guest = next(person for person in state['people'].values() if person['role'] == 'guest')
    assert any(item.get('topic') == 'room_cleaning_at_reception'
               and item.get('source') == 'hotel_orientation'
               for item in guest['knowledge'])


def test_v14_setup_does_not_perturb_seeded_people_or_needs():
    baseline = generate_scenario_v13(81)
    current = scenario_for_version(14, 81)

    for person_id, original in baseline['people'].items():
        actual = current['people'][person_id]
        for field in ('name', 'given_name', 'surname', 'age', 'gender', 'role', 'needs',
                      'traits', 'family_id', 'guardians', 'dependents', 'relationships'):
            if field in original:
                assert actual[field] == original[field]


def test_receptionist_claims_post_and_simultaneous_claims_resolve_in_person_id_order():
    state = scenario_for_version(14, 17)
    receptionists = sorted((person for person in state['people'].values()
                            if person['role'] == 'receptionist'), key=lambda item: item['id'])
    decisions = []
    for receptionist in receptionists:
        receptionist.update({'location': 'reception', 'next_decision_at': state['time'],
                             'activity': None})
        option = next((item for item in available_decisions_v14(state, receptionist['id'])
                       if item.get('kind') == 'reception_post_claim'), None)
        assert option is not None
        decisions.append(SimpleNamespace(request={'person_id': receptionist['id']},
                                         answer={'option_id': option['id']},
                                         request_id='request-' + receptionist['id']))

    state, events = evolve_moment_v14(state, decisions)
    post = state['work_tasks']['reception-post']

    assert post['owner_id'] == receptionists[0]['id']
    assert post['status'] == 'claimed'
    assert [event['kind'] for event in events].count('reception_post_claimed') == 1
    assert [event['kind'] for event in events].count('reception_post_claim_lost') == len(receptionists) - 1


def test_guest_can_request_only_their_known_assigned_room_from_on_duty_receptionist():
    state = scenario_for_version(14, 28)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('age', 18) >= 13)
    receptionist = next(person for person in state['people'].values()
                        if person['role'] == 'receptionist')
    guest.update({'location': 'reception', 'next_decision_at': state['time']})
    receptionist.update({'location': 'reception', 'next_decision_at': state['time']})
    state, _ = claim_reception_post(state, receptionist['id'])

    requests = [item for item in available_decisions_v14(state, guest['id'])
                if item.get('kind') == 'guest_service_request']

    assert len(requests) == 1
    assert requests[0]['service_type'] == 'room_cleaning'
    assert requests[0]['room_id'] == guest['bedroom']
    assert requests[0]['recipient_id'] == receptionist['id']


def test_request_options_require_an_eligible_guest_known_room_and_on_duty_receptionist():
    state = scenario_for_version(14, 34)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('age', 18) >= 13)
    receptionist = next(person for person in state['people'].values()
                        if person['role'] == 'receptionist')
    guest['location'] = receptionist['location'] = 'reception'
    state, _ = claim_reception_post(state, receptionist['id'])

    guest['age'] = 12
    assert not any(item.get('kind') == 'guest_service_request'
                   for item in available_decisions_v14(state, guest['id']))
    guest['age'] = 18
    guest['known_room_locations'].pop(guest['bedroom'])
    assert not any(item.get('kind') == 'guest_service_request'
                   for item in available_decisions_v14(state, guest['id']))
    guest['known_room_locations'][guest['bedroom']] = {
        'room_id': guest['bedroom'], 'source_kind': 'assigned_room', 'observed_at': 0,
    }
    state['people'][receptionist['id']]['infection']['status'] = 'turned'
    assert not any(item.get('kind') == 'guest_service_request'
                   for item in available_decisions_v14(state, guest['id']))
    state['people'][receptionist['id']]['infection']['status'] = 'healthy'
    release_reception_post(state, receptionist['id'])
    assert not any(item.get('kind') == 'guest_service_request'
                   for item in available_decisions_v14(state, guest['id']))


def test_request_is_delivered_only_to_present_receptionist_and_remains_person_scoped():
    state = scenario_for_version(14, 29)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('age', 18) >= 13)
    receptionist = next(person for person in state['people'].values()
                        if person['role'] == 'receptionist')
    unrelated_guest = next(person for person in state['people'].values()
                           if person['role'] == 'guest' and person['id'] != guest['id'])
    for person in (guest, receptionist, unrelated_guest):
        person.update({'location': 'reception', 'activity': None,
                       'next_decision_at': state['time']})
    state, _ = claim_reception_post(state, receptionist['id'])
    option = next(item for item in available_decisions_v14(state, guest['id'])
                  if item.get('kind') == 'guest_service_request')
    decision = SimpleNamespace(request={'person_id': guest['id']},
                               answer={'option_id': option['id']}, request_id='request-guest')

    state, events = evolve_moment_v14(state, [decision])

    delivered = [event for event in events if event['kind'] == 'guest_service_request_delivered']
    assert len(delivered) == 1
    request = state['guest_service_requests'][delivered[0]['data']['request_id']]
    assert request['status'] == 'at_reception'
    assert request['delivery_event_id'] == delivered[0]['id']
    assert delivered[0]['id'] in {item.get('event_id')
                                  for item in state['people'][guest['id']]['history']}
    assert delivered[0]['id'] in {item.get('event_id') for item in state['people'][receptionist['id']]['history']}
    assert delivered[0]['id'] not in {item.get('event_id') for item in state['people'][unrelated_guest['id']]['history']}
    assert state['people'][receptionist['id']]['next_decision_at'] == state['time']
    assert not any(item.get('kind') == 'guest_service_request'
                   for item in available_decisions_v14(state, guest['id']))
    assert not perceive_v14(state, unrelated_guest['id'])['guest_service_requests']
    state, duplicate_events = deliver_guest_service_request(
        state, guest['id'], receptionist['id'], guest['bedroom'], option['id'])
    assert duplicate_events[0]['kind'] == 'guest_service_request_duplicate_suppressed'
    assert len(state['guest_service_requests']) == 1


def test_manager_learns_request_only_after_receptionist_forwards_it_face_to_face():
    state = scenario_for_version(14, 30)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('age', 18) >= 13)
    receptionist = next(person for person in state['people'].values()
                        if person['role'] == 'receptionist')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    for person in (guest, receptionist, manager):
        person.update({'location': 'reception', 'activity': None,
                       'next_decision_at': state['time']})
    state, _ = claim_reception_post(state, receptionist['id'])
    option = next(item for item in available_decisions_v14(state, guest['id'])
                  if item.get('kind') == 'guest_service_request')
    request_decision = SimpleNamespace(
        request={'person_id': guest['id']}, answer={'option_id': option['id']},
        request_id='request-guest')
    state, events = evolve_moment_v14(state, [request_decision])
    request_id = next(event['data']['request_id'] for event in events
                      if event['kind'] == 'guest_service_request_delivered')

    assert perceive_v14(state, manager['id'])['guest_service_requests'] == []
    assert not any(item.get('kind', '').startswith('manager_guest_request_')
                   for item in available_decisions_v14(state, manager['id']))
    forward = next(item for item in available_decisions_v14(state, receptionist['id'])
                   if item.get('kind') == 'receptionist_forward_request')
    forward_decision = SimpleNamespace(
        request={'person_id': receptionist['id']}, answer={'option_id': forward['id']},
        request_id='request-forward')
    state, forward_events = evolve_moment_v14(state, [forward_decision])

    assert state['guest_service_requests'][request_id]['status'] == 'forwarded'
    assert any(event['kind'] == 'guest_service_request_forwarded' for event in forward_events)
    assert len(perceive_v14(state, manager['id'])['guest_service_requests']) == 1
    manager_options = [item for item in available_decisions_v14(state, manager['id'])
                       if item.get('kind') in ('manager_guest_request_offer',
                                               'manager_guest_request_decline',
                                               'manager_guest_request_defer')]
    offer = next(item for item in manager_options
                 if item.get('kind') == 'manager_guest_request_offer')
    roster_ids = {item['person_id'] for item in manager['known_staff_roster']
                  if item['role'] == 'housekeeping'}
    assert offer['worker_id'] in roster_ids
    manager_decision = SimpleNamespace(
        request={'person_id': manager['id']}, answer={'option_id': offer['id']},
        request_id='request-manager')
    state, offer_events = evolve_moment_v14(state, [manager_decision])
    request = state['guest_service_requests'][request_id]
    task = state['work_tasks'][request['task_id']]
    assert request['status'] == 'offered'
    assert task['source_request_id'] == request_id
    assert task['assignee_id'] == offer['worker_id']
    assert task['owner_id'] is None
    assert task['due_at'] == state['time']
    assert state['manager_task_offers'][state['pending_manager_task_offer_id']]['status'] == 'pending'
    assert any(event['kind'] in ('manager_task_created_and_offered',
                                 'manager_task_linked_and_offered') for event in offer_events)
    offer_event = next(event for event in offer_events
                       if event['kind'] in ('manager_task_created_and_offered',
                                            'manager_task_linked_and_offered'))
    assert offer_event['data']['old_due_at'] == 15 * 60 * 60
    assert offer_event['data']['new_due_at'] == state['time']
    assert not any(item.get('kind') == 'manager_guest_request_offer'
                   for item in available_decisions_v14(state, manager['id']))
    requester_context = perceive_v14(state, guest['id'])['guest_service_requests']
    assert requester_context[0]['status'] == 'submitted'
    assert 'manager_id' not in requester_context[0]


def test_receptionist_cannot_forward_to_absent_manager():
    state = scenario_for_version(14, 31)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('age', 18) >= 13)
    receptionist = next(person for person in state['people'].values()
                        if person['role'] == 'receptionist')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    for person in (guest, receptionist, manager):
        person.update({'location': 'reception', 'activity': None,
                       'next_decision_at': state['time']})
    state, _ = claim_reception_post(state, receptionist['id'])
    option = next(item for item in available_decisions_v14(state, guest['id'])
                  if item.get('kind') == 'guest_service_request')
    state, events = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': guest['id']}, answer={'option_id': option['id']},
        request_id='request-guest')])
    request_id = next(event['data']['request_id'] for event in events
                      if event['kind'] == 'guest_service_request_delivered')
    state['people'][manager['id']]['location'] = 'lounge'

    assert not any(item.get('kind') == 'receptionist_forward_request'
                   for item in available_decisions_v14(state, receptionist['id']))
    state, events = forward_guest_service_request(state, request_id, receptionist['id'], manager['id'])
    assert state['guest_service_requests'][request_id]['status'] == 'at_reception'
    assert events[0]['kind'] == 'guest_service_request_forward_failed'


def test_worker_acceptance_sets_owner_and_starts_existing_housekeeping_route():
    state = scenario_for_version(14, 35)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('age', 18) >= 13)
    receptionist = next(person for person in state['people'].values()
                        if person['role'] == 'receptionist')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    for person in (guest, receptionist, manager):
        person.update({'location': 'reception', 'activity': None,
                       'next_decision_at': state['time']})
    state, _ = claim_reception_post(state, receptionist['id'])
    request_option = next(item for item in available_decisions_v14(state, guest['id'])
                          if item.get('kind') == 'guest_service_request')
    state, events = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': guest['id']}, answer={'option_id': request_option['id']},
        request_id='request-guest')])
    request_id = next(event['data']['request_id'] for event in events
                      if event['kind'] == 'guest_service_request_delivered')
    forward = next(item for item in available_decisions_v14(state, receptionist['id'])
                   if item.get('kind') == 'receptionist_forward_request')
    state, _ = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': receptionist['id']}, answer={'option_id': forward['id']},
        request_id='request-forward')])
    offer = next(item for item in available_decisions_v14(state, manager['id'])
                 if item.get('kind') == 'manager_guest_request_offer')
    state, _ = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': manager['id']}, answer={'option_id': offer['id']},
        request_id='request-manager')])
    task_id = state['guest_service_requests'][request_id]['task_id']
    worker_id = offer['worker_id']
    assert state['work_tasks'][task_id]['owner_id'] is None
    worker = state['people'][worker_id]
    accept = next(item for item in available_decisions_v14(state, worker_id)
                  if item.get('kind') == 'work_task_offer_response'
                  and item.get('response') == 'accept')
    state, events = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': worker_id}, answer={'option_id': accept['id']},
        request_id='request-worker')])

    task = state['work_tasks'][task_id]
    assert task['owner_id'] == worker_id
    assert task['status'] == 'claimed'
    assert state['people'][worker_id]['active_work_task_id'] == task_id
    assert state['guest_service_requests'][request_id]['status'] == 'assigned'
    assert any(event['kind'] == 'staff_task_offer_accepted' for event in events)
    assert any(event['kind'] in ('travel_started', 'room_access_requested')
               for event in events)


def test_manager_creates_one_sourced_task_when_no_room_task_exists():
    state, request_id, _, worker_id, _, offer_id = _pending_manager_offer(39, create_new_task=True)
    request = state['guest_service_requests'][request_id]
    task = state['work_tasks'][request['task_id']]

    assert task['id'].startswith('request-cleaning-')
    assert task['source']['request_id'] == request_id
    assert task['source_event_id'] == request['manager_forward_event_id']
    assert task['source_request_id'] == request_id
    assert task['assignee_id'] == worker_id
    assert task['owner_id'] is None
    assert state['manager_task_offers'][offer_id]['status'] == 'pending'
    assert sum(item.get('room_id') == request['room_id']
               for item in state['work_tasks'].values()) == 1


@pytest.mark.parametrize(('action', 'expected_status'), [
    ('decline', 'declined'), ('defer', 'deferred'),
])
def test_manager_can_decline_or_defer_only_a_delivered_request(action, expected_status):
    state = scenario_for_version(14, 40 if action == 'decline' else 41)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('age', 18) >= 13)
    receptionist = next(person for person in state['people'].values()
                        if person['role'] == 'receptionist')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    for person in (guest, receptionist, manager):
        person.update({'location': 'reception', 'activity': None,
                       'next_decision_at': state['time']})
    state, _ = claim_reception_post(state, receptionist['id'])
    option = next(item for item in available_decisions_v14(state, guest['id'])
                  if item.get('kind') == 'guest_service_request')
    state, events = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': guest['id']}, answer={'option_id': option['id']},
        request_id='request-guest')])
    request_id = next(event['data']['request_id'] for event in events
                      if event['kind'] == 'guest_service_request_delivered')
    forward = next(item for item in available_decisions_v14(state, receptionist['id'])
                   if item.get('kind') == 'receptionist_forward_request')
    state, _ = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': receptionist['id']}, answer={'option_id': forward['id']},
        request_id='request-forward')])
    manager_option_kind = (f'manager_guest_request_{action}')
    manager_option = next(item for item in available_decisions_v14(state, manager['id'])
                          if item.get('kind') == manager_option_kind)
    state, manager_events = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': manager['id']}, answer={'option_id': manager_option['id']},
        request_id='request-manager')])

    request = state['guest_service_requests'][request_id]
    assert request['status'] == expected_status
    assert request['decision_event_id'] == manager_events[0]['id']
    assert not any(task.get('source_request_id') == request_id
                   for task in state['work_tasks'].values())
    assert manager_events[0]['kind'] == {
        'decline': 'manager_guest_request_declined',
        'defer': 'manager_guest_request_deferred',
    }[action]
    if action == 'defer':
        review_at = request['review_at']
        assert request['expires_at'] > review_at
        state['time'] = review_at
        reviews = review_deferred_guest_service_requests(state)
        assert state['guest_service_requests'][request_id]['status'] == 'forwarded'
        assert reviews[0]['kind'] == 'manager_guest_request_review_due'


def test_manager_links_existing_in_progress_cleaning_without_creating_a_second_task():
    state, _, _, manager_id, request_id = _forwarded_request(42)
    request = state['guest_service_requests'][request_id]
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'room_cleaning'
                and item.get('room_id') == request['room_id'])
    owner = next(person for person in state['people'].values()
                 if person['role'] == 'housekeeping')
    task.update({'status': 'in_progress', 'owner_id': owner['id'],
                 'assignee_id': owner['id']})
    offer_choices = [item for item in available_decisions_v14(state, manager_id)
                     if item.get('kind') == 'manager_guest_request_offer']
    link = next(item for item in available_decisions_v14(state, manager_id)
                if item.get('kind') == 'manager_guest_request_link_existing')
    before = len(state['work_tasks'])

    state, events = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': manager_id}, answer={'option_id': link['id']},
        request_id='request-manager-link')])

    assert not offer_choices
    assert len(state['work_tasks']) == before
    assert state['guest_service_requests'][request_id]['status'] == 'assigned'
    assert state['guest_service_requests'][request_id]['task_id'] == task['id']
    assert state['work_tasks'][task['id']]['owner_id'] == owner['id']
    assert request_id in state['work_tasks'][task['id']]['source_request_ids']
    assert events[0]['kind'] == 'manager_task_linked_to_active_task'


def test_simultaneous_manager_offer_and_housekeeper_claim_have_one_deterministic_winner():
    state, _, _, manager_id, request_id = _forwarded_request(43)
    request = state['guest_service_requests'][request_id]
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'room_cleaning'
                and item.get('room_id') == request['room_id'])
    task.update({'status': 'available', 'due_at': state['time']})
    worker = next(person for person in state['people'].values()
                  if person['role'] == 'housekeeping' and person['location'] != task['room_id'])
    worker.update({'intention': {'id': 'intent-housekeeper', 'kind': 'duty', 'status': 'active'},
                   'active_work_task_id': None, 'paused_work_task_id': None,
                   'next_decision_at': state['time']})
    manager_offer = next(item for item in available_decisions_v14(state, manager_id)
                         if item.get('kind') == 'manager_guest_request_offer'
                         and item.get('task_id') == task['id'])
    worker_claim = next(item for item in available_decisions_v14(state, worker['id'])
                        if item.get('kind') == 'work_task_claim'
                        and item.get('task_id') == task['id'])
    decisions = [
        SimpleNamespace(request={'person_id': worker['id']},
                         answer={'option_id': worker_claim['id']}, request_id='claim-worker'),
        SimpleNamespace(request={'person_id': manager_id},
                         answer={'option_id': manager_offer['id']}, request_id='offer-manager'),
    ]

    state, events = evolve_moment_v14(state, decisions)

    task = state['work_tasks'][task['id']]
    assert task['status'] == 'offered'
    assert task['owner_id'] is None
    assert task['assignee_id'] == manager_offer['worker_id']
    assert [event['kind'] for event in events].count('manager_task_linked_and_offered') == 1
    assert [event['kind'] for event in events].count('work_task_claim_lost') == 1


def test_offer_response_requires_selected_worker_and_busy_worker_cannot_accept():
    state = scenario_for_version(14, 36)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('age', 18) >= 13)
    receptionist = next(person for person in state['people'].values()
                        if person['role'] == 'receptionist')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    for person in (guest, receptionist, manager):
        person.update({'location': 'reception', 'activity': None,
                       'next_decision_at': state['time']})
    state, _ = claim_reception_post(state, receptionist['id'])
    request_option = next(item for item in available_decisions_v14(state, guest['id'])
                          if item.get('kind') == 'guest_service_request')
    state, events = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': guest['id']}, answer={'option_id': request_option['id']},
        request_id='request-guest')])
    forward = next(item for item in available_decisions_v14(state, receptionist['id'])
                   if item.get('kind') == 'receptionist_forward_request')
    state, _ = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': receptionist['id']}, answer={'option_id': forward['id']},
        request_id='request-forward')])
    offer = next(item for item in available_decisions_v14(state, manager['id'])
                 if item.get('kind') == 'manager_guest_request_offer')
    state, _ = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': manager['id']}, answer={'option_id': offer['id']},
        request_id='request-manager')])
    offer_id = state['pending_manager_task_offer_id']
    alternate = next(person for person in state['people'].values()
                     if person['role'] == 'housekeeping' and person['id'] != offer['worker_id'])
    state, rejected = respond_to_manager_task_offer(state, offer_id, alternate['id'], 'accept')
    assert rejected[0]['kind'] == 'staff_task_offer_response_rejected'
    worker = state['people'][offer['worker_id']]
    worker['active_work_task_id'] = 'already-working'
    assert not any(item.get('response') == 'accept'
                   for item in available_decisions_v14(state, worker['id']))


def test_worker_decline_releases_offer_and_returns_same_task_to_manager_workflow():
    state, request_id, manager_id, worker_id, task_id, offer_id = _pending_manager_offer(37)
    decline = next(item for item in available_decisions_v14(state, worker_id)
                   if item.get('offer_id') == offer_id and item.get('response') == 'decline')

    state, events = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': worker_id}, answer={'option_id': decline['id']},
        request_id='request-worker-decline')])

    task = state['work_tasks'][task_id]
    assert task['status'] == 'available'
    assert task['owner_id'] is None and task['assignee_id'] is None
    assert state['guest_service_requests'][request_id]['status'] == 'forwarded'
    assert state['manager_task_offers'][offer_id]['status'] == 'decline'
    assert state['pending_manager_task_offer_id'] is None
    assert events[0]['kind'] == 'staff_task_offer_declined'
    assert any(item.get('kind') == 'manager_guest_request_offer'
               for item in available_decisions_v14(state, manager_id))


def test_worker_with_urgent_personal_pressure_can_decline_or_defer_a_manager_offer():
    state, _, _, worker_id, _, offer_id = _pending_manager_offer(371)
    worker = state['people'][worker_id]
    worker['needs'].update({'hunger': 0.99, 'thirst': 0.98, 'fatigue': 0.95})
    worker['panic'] = 0.95

    options = [item for item in available_decisions_v14(state, worker_id)
               if item.get('offer_id') == offer_id]

    assert {item.get('response') for item in options} == {'accept', 'decline', 'defer'}


def test_completed_linked_task_records_cause_without_silently_notifying_requester():
    state, request_id, manager_id, worker_id, task_id, offer_id = _pending_manager_offer(372)
    state, accepted = respond_to_manager_task_offer(state, offer_id, worker_id, 'accept')
    assert accepted[0]['kind'] == 'staff_task_offer_accepted'
    task = state['work_tasks'][task_id]
    task.update({'status': 'in_progress', 'progress_seconds': task['duration_seconds']})
    state['time'] += task['duration_seconds']

    state, events = complete_task(state, task_id, worker_id)
    request = state['guest_service_requests'][request_id]
    completion = events[0]

    assert request['status'] == 'completed'
    assert request['outcome_event_id'] == completion['id']
    assert completion['data']['source_request_id'] == request_id
    assert completion['data']['assignment_event_id'] == state['work_tasks'][task_id]['assignment_event_id']
    assert not any(item.get('event_id') == completion['id']
                   for item in state['people'][request['requester_id']]['pending_observations'])
    requester_context = perceive_v14(state, request['requester_id'])
    assert requester_context['guest_service_requests'][0]['status'] == 'submitted'
    manager_context = perceive_v14(state, manager_id)
    assert next(item for item in manager_context['guest_service_requests']
                if item['id'] == request_id)['status'] == 'completed'


def test_guest_cannot_duplicate_request_while_its_assigned_task_is_deferred():
    state, request_id, _, worker_id, task_id, offer_id = _pending_manager_offer(373)
    state, _ = respond_to_manager_task_offer(state, offer_id, worker_id, 'accept')
    state['work_tasks'][task_id]['status'] = 'deferred'
    request = state['guest_service_requests'][request_id]

    state, events = deliver_guest_service_request(
        state, request['requester_id'], request['receptionist_id'], request['room_id'],
        'repeat-request-while-assigned')

    assert events[0]['kind'] == 'guest_service_request_duplicate_suppressed'
    assert events[0]['data']['request_id'] == request_id
    assert len(state['guest_service_requests']) == 1


def test_guest_is_not_offered_duplicate_request_while_assigned_task_is_deferred():
    state, request_id, _, worker_id, task_id, offer_id = _pending_manager_offer(374)
    state, _ = respond_to_manager_task_offer(state, offer_id, worker_id, 'accept')
    state['work_tasks'][task_id]['status'] = 'deferred'
    request = state['guest_service_requests'][request_id]
    state['people'][request['requester_id']]['location'] = 'reception'
    state['people'][request['receptionist_id']]['location'] = 'reception'

    options = available_decisions_v14(state, request['requester_id'])

    assert not any(item.get('kind') == 'guest_service_request' for item in options)


def test_worker_defer_preserves_request_and_reopens_it_at_the_four_hour_review():
    state, request_id, manager_id, worker_id, task_id, offer_id = _pending_manager_offer(38)
    defer = next(item for item in available_decisions_v14(state, worker_id)
                 if item.get('offer_id') == offer_id and item.get('response') == 'defer')
    state, events = evolve_moment_v14(state, [SimpleNamespace(
        request={'person_id': worker_id}, answer={'option_id': defer['id']},
        request_id='request-worker-defer')])
    review_at = state['work_tasks'][task_id]['review_at']

    assert state['work_tasks'][task_id]['status'] == 'deferred'
    assert state['guest_service_requests'][request_id]['status'] == 'forwarded'
    assert state['guest_service_requests'][request_id]['expires_at'] > review_at
    assert state['guest_service_requests'][request_id]['task_id'] == task_id
    assert events[0]['kind'] == 'staff_task_offer_deferred'
    state['schedule'] = []
    state['configuration']['need_rates_per_hour'] = {}
    for person in state['people'].values():
        person['pending_observations'] = []
        person['next_decision_at'] = review_at + 1
    assert next_boundary(state) == review_at

    state['time'] = review_at
    state, work_events = review_deferred_tasks(state)
    review_deferred_guest_service_requests(state)

    assert state['work_tasks'][task_id]['status'] == 'available'
    assert state['guest_service_requests'][request_id]['status'] == 'forwarded'
    assert state['people'][manager_id]['next_decision_at'] == review_at
    assert work_events[0]['kind'] == 'work_task_available'
    assert any(item.get('kind') == 'work_task_available'
               for item in state['people'][manager_id]['pending_observations'])


def test_stale_request_recipient_fails_delivery_without_creating_a_request():
    state = scenario_for_version(14, 32)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('age', 18) >= 13)
    receptionist = next(person for person in state['people'].values()
                        if person['role'] == 'receptionist')
    guest['location'] = receptionist['location'] = 'reception'
    state, _ = claim_reception_post(state, receptionist['id'])
    option = next(item for item in available_decisions_v14(state, guest['id'])
                  if item.get('kind') == 'guest_service_request')
    state['people'][receptionist['id']]['location'] = 'lounge'

    state, events = deliver_guest_service_request(
        state, guest['id'], receptionist['id'], option['room_id'], option['id'])

    assert events[0]['kind'] == 'guest_service_request_not_delivered'
    assert state['guest_service_requests'] == {}
    assert state['people'][guest['id']]['attempts'][-1]['outcome'] == 'not_delivered'


def test_request_expiry_is_a_scheduled_boundary_and_wakes_only_informed_staff():
    state = scenario_for_version(14, 33)
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person.get('age', 18) >= 13)
    receptionist = next(person for person in state['people'].values()
                        if person['role'] == 'receptionist')
    guest['location'] = receptionist['location'] = 'reception'
    state, _ = claim_reception_post(state, receptionist['id'])
    option = next(item for item in available_decisions_v14(state, guest['id'])
                  if item.get('kind') == 'guest_service_request')
    state, events = deliver_guest_service_request(
        state, guest['id'], receptionist['id'], option['room_id'], option['id'])
    request_id = events[0]['data']['request_id']
    request = state['guest_service_requests'][request_id]
    expiry = request['expires_at']
    state['configuration']['need_rates_per_hour'] = {}
    state['schedule'] = []
    for person in state['people'].values():
        person['next_decision_at'] = expiry + 100

    assert next_boundary(state) == expiry
    state['time'] = expiry
    expired_events = expire_guest_service_requests(state)

    assert state['guest_service_requests'][request_id]['status'] == 'expired'
    assert expired_events[0]['kind'] == 'guest_service_request_expired'
    assert state['people'][receptionist['id']]['next_decision_at'] == expiry
    assert state['people'][guest['id']]['next_decision_at'] > expiry
    assert not any(item.get('event_id') == expired_events[0]['id']
                   for item in state['people'][guest['id']]['history'])
