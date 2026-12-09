import pytest
from types import SimpleNamespace
from random import Random

from simulation.domain.versions import (CURRENT_SIMULATION_VERSION,
                                        SUPPORTED_SIMULATION_VERSIONS,
                                        functions_for_version, scenario_for_version)
from simulation.domain.v14.intentions import available_decisions_v14
from simulation.domain.v14.simulation import (_create_room_request,
                                              _start_cleaning_on_entry,
                                              advance_v14,
                                              complete_approach_v14,
                                              evolve_moment_v14)
from simulation.domain.v14.work_delta import BoundaryWorkDelta
from simulation.domain.v14.perception import perceive_v14
from simulation.domain.v4.schedule import next_boundary
from simulation.domain.v14.tasks import (TASK_REVIEW_DELAY_SECONDS, claim_task,
                                         defer_task, review_deferred_tasks)
from simulation.domain.v4.travel import _accrue_activity_progress, _known_route, start_leg


def test_v14_is_the_only_registered_snapshot_and_rejects_v12():
    assert CURRENT_SIMULATION_VERSION == 14
    assert SUPPORTED_SIMULATION_VERSIONS == (14,)

    state = scenario_for_version(14, 6103)
    handler = functions_for_version(14)
    assert state['version'] == 14
    assert handler['simulation_version'] == 14
    assert handler['scenario'](6103)['work_tasks'] == state['work_tasks']
    with pytest.raises(ValueError, match='Unsupported snapshot version: 12'):
        functions_for_version(12)


def test_housekeepers_choose_due_shared_tasks_instead_of_an_arbitrary_nearby_room():
    state = scenario_for_version(14, 6105)
    state['time'] = 15 * 60 * 60
    housekeeper = next(person for person in state['people'].values()
                       if person.get('role') == 'housekeeping')
    housekeeper['intention']['kind'] = 'duty'
    tasks = state['work_tasks']
    expected_task_ids = {task['id'] for task in tasks.values()}

    options = available_decisions_v14(state, housekeeper['id'])
    task_options = [item for item in options if item.get('kind') == 'work_task_claim']
    assert task_options
    assert {item['task_id'] for item in task_options}.issubset(expected_task_ids)
    assert not any(item.get('kind') == 'room_access_work' for item in options)


def test_generated_housekeepers_start_with_a_duty_they_can_reconsider():
    state = scenario_for_version(14, 6106)
    housekeepers = [person for person in state['people'].values()
                    if person.get('role') == 'housekeeping']
    assert housekeepers
    assert all(person['intention']['kind'] == 'duty' for person in housekeepers)


def test_simultaneous_task_claim_loser_is_recorded_without_stealing_owner():
    state = scenario_for_version(14, 6107)
    task = next(iter(state['work_tasks'].values()))
    task['status'] = 'available'
    winner_id, loser_id = 'person_1', 'person_2'

    state, won = claim_task(state, task['id'], winner_id)
    state, lost = claim_task(state, task['id'], loser_id)

    assert state['work_tasks'][task['id']]['owner_id'] == winner_id
    assert won[0]['kind'] == 'work_task_claimed'
    assert lost[0]['kind'] == 'work_task_claim_lost'
    assert lost[0]['data']['owner_id'] == winner_id


def test_claiming_a_task_records_owner_and_starts_travel_to_its_corridor():
    state = scenario_for_version(14, 6108)
    state['time'] = 15 * 60 * 60
    housekeeper = next(person for person in state['people'].values()
                       if person.get('role') == 'housekeeping')
    options = available_decisions_v14(state, housekeeper['id'])
    option = next(item for item in options if item.get('kind') == 'work_task_claim')
    decision = SimpleNamespace(request={'person_id': housekeeper['id']},
                               request_id='decision-housekeeper',
                               answer={'option_id': option['id']})

    resolved, events = evolve_moment_v14(state, [decision])

    task = resolved['work_tasks'][option['task_id']]
    person = resolved['people'][housekeeper['id']]
    assert task['owner_id'] == housekeeper['id']
    assert person['active_work_task_id'] == task['id']
    trip = person.get('room_access_trip') or {}
    requests = [request for request in resolved['room_access_requests'].values()
                if request.get('requester_id') == housekeeper['id']]
    assert (trip.get('work_task_id') == task['id']
            or any(request.get('work_task_id') == task['id'] for request in requests))
    assert (trip.get('corridor_id') == option['corridor_id']
            or any(request.get('room_id') == task['room_id'] for request in requests))
    assert any(event['kind'] == 'work_task_claimed' for event in events)


def test_room_access_request_delta_wakes_the_present_resident():
    state = scenario_for_version(14, 6111)
    host = next(person for person in state['people'].values()
                if person.get('bedroom') and person.get('age', 18) >= 18
                and person.get('role') == 'guest')
    requester = next(person for person in state['people'].values()
                     if person.get('role') == 'housekeeping')
    room_id = host['bedroom']
    corridor_id = next(edge['from'] for edge in state['connections']
                       if edge['to'] == room_id and
                       state['locations'][edge['from']]['kind'].startswith('corridor'))
    host['location'] = room_id
    requester['location'] = corridor_id
    delta = BoundaryWorkDelta()

    event = _create_room_request(
        state, requester['id'], {'room_id': room_id, 'corridor_id': corridor_id,
                                 'visitor_ids': [requester['id']], 'purpose': 'work_access'},
        work_delta=delta)

    assert delta.decision_wakeups == {
        host['id']: [{'reason': 'room_access_request', 'source_event_id': event['id']}],
    }


def test_housekeeper_with_a_paused_task_must_resume_or_release_it_before_claiming_another():
    state = scenario_for_version(14, 6130)
    state['time'] = 15 * 60 * 60
    worker = next(person for person in state['people'].values()
                  if person.get('role') == 'housekeeping')
    paused_task = state['work_tasks']['clean-bedroom_1-1']
    paused_task.update({'status': 'paused', 'owner_id': worker['id'],
                        'assignee_id': worker['id'], 'progress_seconds': 900})
    worker['paused_work_task_id'] = paused_task['id']
    for task in state['work_tasks'].values():
        if task['id'] != paused_task['id']:
            task['status'] = 'available'
    another_task = next(task for task in state['work_tasks'].values()
                        if task['id'] != paused_task['id'])

    with pytest.raises(ValueError, match='Resume, defer or release the paused task'):
        claim_task(state, another_task['id'], worker['id'])

    options = available_decisions_v14(state, worker['id'])

    assert not any(option.get('kind') == 'work_task_claim' for option in options)
    assert any(option.get('kind') == 'work_task_resume'
               and option.get('task_id') == paused_task['id'] for option in options)
    assert any(option.get('kind') == 'work_task_release'
               and option.get('task_id') == paused_task['id'] for option in options)


def test_housekeeper_can_defer_owned_task_with_reason_and_review_time():
    state = scenario_for_version(14, 6131)
    state['time'] = 15 * 60 * 60
    state['schedule'] = []
    for person in state['people'].values():
        person['next_decision_at'] = state['time']
    worker = next(person for person in state['people'].values()
                  if person.get('role') == 'housekeeping')
    task = state['work_tasks']['clean-bedroom_1-1']
    task.update({'status': 'claimed', 'owner_id': worker['id'],
                 'assignee_id': worker['id']})
    worker['active_work_task_id'] = task['id']

    option = next(item for item in available_decisions_v14(state, worker['id'])
                  if item.get('kind') == 'work_task_defer'
                  and item.get('task_id') == task['id'])
    decision = SimpleNamespace(request={'person_id': worker['id']}, request_id='defer-cleaning',
                               answer={'option_id': option['id']})

    resolved, events = evolve_moment_v14(state, [decision])

    deferred = resolved['work_tasks'][task['id']]
    assert deferred['status'] == 'deferred'
    assert deferred['owner_id'] is None
    assert deferred['review_at'] == state['time'] + TASK_REVIEW_DELAY_SECONDS
    assert deferred['updates'][-1]['reason'] == option['reason']
    assert resolved['people'][worker['id']].get('active_work_task_id') is None
    assert any(event['kind'] == 'work_task_deferred'
               and event['data']['task_id'] == task['id']
               and event['data']['review_at'] == deferred['review_at'] for event in events)


def test_due_cleaning_tasks_activate_at_the_scheduled_simulation_boundary():
    state = scenario_for_version(14, 6109)
    due_at = 15 * 60 * 60
    state['configuration']['need_rates_per_hour'] = {}
    for person in state['people'].values():
        person['next_decision_at'] = due_at + 10_000

    state['schedule'] = []
    state['configuration']['duration_seconds'] = due_at + 10_000
    assert next_boundary(state) == due_at


def test_deferred_cleaning_task_releases_owner_and_returns_same_task_at_review():
    state = scenario_for_version(14, 6110)
    owner = state['people']['person_92']
    task = next(iter(state['work_tasks'].values()))
    task.update({'status': 'paused', 'owner_id': 'person_92', 'assignee_id': 'person_92'})
    owner['paused_work_task_id'] = task['id']

    state, events = defer_task(state, task['id'], 'occupant_requested_later', 4 * 60 * 60,
                               actor_id='person_92')

    assert state['work_tasks'][task['id']]['owner_id'] is None
    assert state['work_tasks'][task['id']]['status'] == 'deferred'
    assert owner.get('paused_work_task_id') is None
    assert events[0]['data']['task_id'] == task['id']
    assert sum(task['type'] == 'room_cleaning' for task in state['work_tasks'].values()) == 40

    state['time'] = 4 * 60 * 60
    state, reopened = review_deferred_tasks(state)
    assert state['work_tasks'][task['id']]['status'] == 'available'
    assert state['work_tasks'][task['id']]['id'] == task['id']
    assert sum(task['type'] == 'room_cleaning' for task in state['work_tasks'].values()) == 40
    assert reopened[0]['kind'] == 'work_task_available'


def test_household_can_ask_housekeeping_to_return_later():
    state = scenario_for_version(14, 6111)
    housekeeper = next(person for person in state['people'].values()
                       if person.get('role') == 'housekeeping')
    resident = next(person for person in state['people'].values()
                    if person.get('bedroom') == 'bedroom_1' and person.get('age', 18) >= 18)
    corridor = next(edge['from'] for edge in state['connections']
                    if edge['to'] == 'bedroom_1')
    housekeeper['location'] = corridor
    request = {'id': 'room-access-task-1', 'room_id': 'bedroom_1',
               'requester_id': housekeeper['id'], 'visitor_ids': [housekeeper['id']],
               'purpose': 'work_access', 'host_ids': [resident['id']], 'responses': {},
               'status': 'pending', 'expires_at': 900, 'work_task_id': 'clean-bedroom_1-1'}
    state['room_access_requests'][request['id']] = request
    resident.setdefault('pending_room_access_request_ids', []).append(request['id'])

    options = available_decisions_v14(state, resident['id'])

    assert any(option.get('kind') == 'room_access_response'
               and option.get('request_id') == request['id']
               and option.get('response') == 'later' for option in options)


def test_later_response_defers_the_owned_task_and_releases_the_housekeeper():
    state = scenario_for_version(14, 6112)
    housekeeper = next(person for person in state['people'].values()
                       if person.get('role') == 'housekeeping')
    resident = next(person for person in state['people'].values()
                    if person.get('bedroom') == 'bedroom_1' and person.get('age', 18) >= 18)
    task = state['work_tasks']['clean-bedroom_1-1']
    task.update({'status': 'claimed', 'owner_id': housekeeper['id'],
                 'assignee_id': housekeeper['id']})
    housekeeper.update({'active_work_task_id': task['id'], 'location': 'corridor_1'})
    request = {'id': 'room-access-task-2', 'room_id': 'bedroom_1',
               'requester_id': housekeeper['id'], 'visitor_ids': [housekeeper['id']],
               'purpose': 'work_access', 'host_ids': [resident['id']], 'responses': {},
               'status': 'pending', 'expires_at': 900, 'work_task_id': task['id']}
    state['room_access_requests'][request['id']] = request
    resident.setdefault('pending_room_access_request_ids', []).append(request['id'])
    option = next(item for item in available_decisions_v14(state, resident['id'])
                  if item.get('request_id') == request['id'] and item.get('response') == 'later')
    decision = SimpleNamespace(request={'person_id': resident['id']}, request_id='resident-response',
                               answer={'option_id': option['id']})

    resolved, events = evolve_moment_v14(state, [decision])

    assert resolved['room_access_requests'][request['id']]['status'] == 'deferred'
    assert resolved['work_tasks'][task['id']]['status'] == 'deferred'
    assert resolved['work_tasks'][task['id']]['owner_id'] is None
    assert resolved['people'][housekeeper['id']].get('active_work_task_id') is None
    assert any(event['kind'] == 'work_task_deferred'
               and event['data']['request_id'] == request['id'] for event in events)


def test_shared_room_housekeeping_knock_selects_one_adult_responder():
    state = scenario_for_version(14, 6111)
    room_id = 'bedroom_1'
    residents = sorted((person for person in state['people'].values()
                        if person.get('role') == 'guest' and person.get('bedroom') == room_id
                        and person.get('age', 18) >= 18), key=lambda person: person['id'])
    assert len(residents) >= 2
    for resident in residents:
        resident.update({'location': room_id, 'hidden': False, 'activity': None})
    housekeeper = next(person for person in state['people'].values()
                       if person.get('role') == 'housekeeping')
    corridor = next(edge['from'] for edge in state['connections'] if edge['to'] == room_id)
    housekeeper['location'] = corridor

    _create_room_request(state, housekeeper['id'], {
        'room_id': room_id, 'corridor_id': corridor,
        'visitor_ids': [housekeeper['id']], 'purpose': 'work_access',
        'stated_reason': 'Clean the scheduled room',
    })
    request = next(iter(state['room_access_requests'].values()))
    responders = [resident['id'] for resident in residents
                  if any(option.get('kind') == 'room_access_response'
                         and option.get('request_id') == request['id']
                         for option in available_decisions_v14(state, resident['id']))]

    assert request['host_ids'] == [residents[0]['id']]
    assert responders == request['host_ids']


def test_housekeeping_decision_context_includes_current_task_priority_and_ownership():
    state = scenario_for_version(14, 6132)
    worker = next(person for person in state['people'].values()
                  if person.get('role') == 'housekeeping')
    task = state['work_tasks']['clean-bedroom_1-1']
    task.update({'status': 'claimed', 'owner_id': worker['id'], 'assignee_id': worker['id'],
                 'progress_seconds': 900})
    worker['active_work_task_id'] = task['id']

    context = perceive_v14(state, worker['id'])

    task_context = next(item for item in context['work_tasks'] if item['id'] == task['id'])
    assert task_context == {
        'id': task['id'], 'type': task['type'], 'department': task['department'],
        'source': task['source'], 'purpose': task['purpose'], 'priority': task['priority'],
        'room_id': task['room_id'], 'due_at': task['due_at'], 'review_at': task['review_at'],
        'status': 'claimed', 'owner_id': worker['id'],
        'progress_seconds': 900, 'duration_seconds': task['duration_seconds'],
        'source_request_id': None, 'source_request_ids': None,
        'source_event_id': None, 'source_decision_option_id': None,
        'assignee_id': worker['id'],
    }
    guest = next(person for person in state['people'].values()
                 if person.get('role') == 'guest')
    assert perceive_v14(state, guest['id'])['work_tasks'] == []


def test_silence_offers_the_housekeeper_a_key_choice_without_claiming_the_room_is_empty():
    state = scenario_for_version(14, 6113)
    state['time'] = 120
    housekeeper = next(person for person in state['people'].values()
                       if person.get('role') == 'housekeeping')
    task = state['work_tasks']['clean-bedroom_1-1']
    task.update({'status': 'claimed', 'owner_id': housekeeper['id'],
                 'assignee_id': housekeeper['id']})
    housekeeper.update({'active_work_task_id': task['id'], 'location': 'corridor_1'})
    request = {'id': 'room-access-silent-1', 'room_id': task['room_id'],
               'requester_id': housekeeper['id'], 'visitor_ids': [housekeeper['id']],
               'purpose': 'work_access', 'host_ids': [], 'responses': {},
               'status': 'expired', 'expired_at': 120, 'expiry_event_id': 'event-silence-1',
               'work_task_id': task['id']}
    state['room_access_requests'][request['id']] = request

    options = available_decisions_v14(state, housekeeper['id'])
    entry = next(option for option in options if option.get('kind') == 'work_task_key_entry')

    assert entry['task_id'] == task['id']
    assert entry['room_id'] == task['room_id']
    assert 'empty' not in entry['label'].lower()


def test_key_entry_requires_the_recorded_silence_and_sets_work_authority():
    state = scenario_for_version(14, 6114)
    state['time'] = 120
    housekeeper = next(person for person in state['people'].values()
                       if person.get('role') == 'housekeeping')
    task = state['work_tasks']['clean-bedroom_1-1']
    task.update({'status': 'claimed', 'owner_id': housekeeper['id'],
                 'assignee_id': housekeeper['id']})
    housekeeper.update({'active_work_task_id': task['id'], 'location': 'corridor_1'})
    request = {'id': 'room-access-silent-2', 'room_id': task['room_id'],
               'requester_id': housekeeper['id'], 'visitor_ids': [housekeeper['id']],
               'purpose': 'work_access', 'host_ids': [], 'responses': {},
               'status': 'expired', 'expired_at': 120, 'expiry_event_id': 'event-silence-2',
               'work_task_id': task['id']}
    state['room_access_requests'][request['id']] = request
    option = next(option for option in available_decisions_v14(state, housekeeper['id'])
                  if option.get('kind') == 'work_task_key_entry')
    decision = SimpleNamespace(request={'person_id': housekeeper['id']}, request_id='worker-entry',
                               answer={'option_id': option['id']})

    resolved, events = evolve_moment_v14(state, [decision])

    person = resolved['people'][housekeeper['id']]
    assert person['room_access_authority']['kind'] == 'work_access'
    assert person['room_access_authority']['room_id'] == task['room_id']
    assert person.get('activity', {}).get('target') == task['room_id']
    assert not any(item.get('kind') == 'room_access_entered'
                   and item.get('data', {}).get('room_id') == task['room_id'] for item in events)


def test_admitted_housekeeping_task_starts_timed_cleaning_only_after_entry():
    state = scenario_for_version(14, 6115)
    state['work_tasks']['clean-bedroom_1-1']['status'] = 'available'
    housekeeper = next(person for person in state['people'].values()
                       if person.get('role') == 'housekeeping')
    options = available_decisions_v14(state, housekeeper['id'])
    option = next(item for item in options if item.get('task_id') == 'clean-bedroom_1-1')
    worker_decision = SimpleNamespace(
        request={'person_id': housekeeper['id']}, request_id='cleaning-claim',
        answer={'option_id': option['id']})
    state, _ = evolve_moment_v14(state, [worker_decision])
    request = next(item for item in state['room_access_requests'].values()
                   if item.get('work_task_id') == option['task_id'])
    resident = state['people'][request['host_ids'][0]]
    response = next(item for item in available_decisions_v14(state, resident['id'])
                    if item.get('request_id') == request['id'] and item.get('response') == 'admit')
    resident_decision = SimpleNamespace(
        request={'person_id': resident['id']}, request_id='cleaning-admit',
        answer={'option_id': response['id']})

    resolved, events = evolve_moment_v14(state, [resident_decision])

    worker = resolved['people'][housekeeper['id']]
    assert worker['activity']['kind'] == 'travel'
    assert worker['activity']['target'] == 'bedroom_1'
    assert resolved['room_access_requests'][request['id']]['status'] == 'admitted'
    assert not any(item.get('kind') == 'room_access_entered'
                   for item in worker.get('history', []))

    worker['location'] = 'bedroom_1'
    worker['activity'] = None
    entry_event = {'id': 'event-room-entered-test', 'kind': 'room_access_entered',
                   'actors': [housekeeper['id']],
                   'data': {'request_id': request['id'], 'room_id': 'bedroom_1'}}
    cleaning_events = _start_cleaning_on_entry(resolved, [entry_event])
    worker = resolved['people'][housekeeper['id']]

    assert worker['activity']['kind'] == 'work_task'
    assert worker['activity']['task_id'] == option['task_id']
    assert resolved['work_tasks'][option['task_id']]['status'] == 'in_progress'
    assert any(event['kind'] == 'work_task_started' for event in cleaning_events)


def test_cleaning_progress_is_derived_from_elapsed_game_time():
    state = scenario_for_version(14, 6116)
    worker = next(person for person in state['people'].values()
                  if person.get('role') == 'housekeeping')
    task = state['work_tasks']['clean-bedroom_1-1']
    task.update({'status': 'in_progress', 'owner_id': worker['id'], 'progress_seconds': 0})
    worker['activity'] = {'id': 'activity-cleaning-test', 'kind': 'work_task',
                          'task_id': task['id'], 'status': 'active', 'started_at': 0,
                          'ends_at': task['duration_seconds'], 'started_progress_seconds': 0,
                          'progress_seconds': 0}

    _accrue_activity_progress(state, 900)

    assert state['people'][worker['id']]['activity']['progress_seconds'] == 900
    assert state['work_tasks'][task['id']]['progress_seconds'] == 900


def test_interrupted_cleaning_offers_resume_or_release_without_losing_progress():
    state = scenario_for_version(14, 6117)
    worker = next(person for person in state['people'].values()
                  if person.get('role') == 'housekeeping')
    task = state['work_tasks']['clean-bedroom_1-1']
    task.update({'status': 'in_progress', 'owner_id': worker['id'],
                 'assignee_id': worker['id'], 'progress_seconds': 900})
    worker.update({'active_work_task_id': task['id'], 'location': task['room_id'],
                   'activity': {'id': 'activity-paused-cleaning', 'kind': 'work_task',
                                'task_id': task['id'], 'status': 'interrupted',
                                'progress_seconds': 900, 'started_progress_seconds': 0,
                                'started_at': 0, 'ends_at': 2700}})
    worker['pending_observations'].append({'event_id': 'event-threat', 'kind': 'turned',
                                            'time': state['time'], 'location': task['room_id'],
                                            'description': 'A person turned nearby'})

    options = available_decisions_v14(state, worker['id'])

    assert any(option.get('kind') == 'work_task_resume' and option.get('task_id') == task['id']
               for option in options)
    assert any(option.get('kind') == 'work_task_release' and option.get('task_id') == task['id']
               for option in options)


def test_choosing_a_personal_need_pauses_owned_work_and_preserves_its_progress():
    state = scenario_for_version(14, 6119)
    worker = next(person for person in state['people'].values()
                  if person.get('role') == 'housekeeping')
    task = state['work_tasks']['clean-bedroom_1-1']
    task.update({'status': 'in_progress', 'owner_id': worker['id'],
                 'assignee_id': worker['id'], 'progress_seconds': 900})
    worker.update({'active_work_task_id': task['id'], 'location': 'staff',
                   'needs': {**worker['needs'], 'fatigue': 50},
                   'activity': {'id': 'activity-cleaning-interrupted', 'kind': 'work_task',
                                'task_id': task['id'], 'status': 'interrupted',
                                'progress_seconds': 900, 'started_progress_seconds': 0,
                                'started_at': 0, 'ends_at': 2700}})
    worker['pending_observations'].append({'event_id': 'event-interruption', 'kind': 'turned',
                                            'time': state['time'], 'location': 'staff',
                                            'description': 'A threat was heard nearby'})
    option = next(item for item in available_decisions_v14(state, worker['id'])
                  if item.get('kind') == 'offering_use' and item.get('offering_id') == 'staff_rest')
    decision = SimpleNamespace(request={'person_id': worker['id']}, request_id='choose-rest',
                               answer={'option_id': option['id']})

    resolved, events = evolve_moment_v14(state, [decision])

    assert resolved['work_tasks'][task['id']]['status'] == 'paused'
    assert resolved['work_tasks'][task['id']]['owner_id'] == worker['id']
    assert resolved['work_tasks'][task['id']]['progress_seconds'] == 900
    assert resolved['people'][worker['id']].get('active_work_task_id') is None
    assert resolved['people'][worker['id']]['paused_work_task_id'] == task['id']
    assert resolved['people'][worker['id']]['activity']['kind'] == 'offering'
    assert any(event['kind'] == 'work_task_paused' for event in events)


def test_paused_task_can_be_resumed_by_its_owner_from_another_location():
    state = scenario_for_version(14, 6120)
    worker = next(person for person in state['people'].values()
                  if person.get('role') == 'housekeeping')
    task = state['work_tasks']['clean-bedroom_1-1']
    task.update({'status': 'paused', 'owner_id': worker['id'],
                 'assignee_id': worker['id'], 'progress_seconds': 900})
    worker.update({'paused_work_task_id': task['id'], 'location': 'staff', 'activity': None})
    option = next(item for item in available_decisions_v14(state, worker['id'])
                  if item.get('kind') == 'work_task_resume')
    decision = SimpleNamespace(request={'person_id': worker['id']}, request_id='resume-cleaning',
                               answer={'option_id': option['id']})

    resumed, events = evolve_moment_v14(state, [decision])

    assert resumed['work_tasks'][task['id']]['status'] == 'claimed'
    assert resumed['work_tasks'][task['id']]['owner_id'] == worker['id']
    assert resumed['work_tasks'][task['id']]['progress_seconds'] == 900
    assert resumed['people'][worker['id']]['active_work_task_id'] == task['id']
    assert resumed['people'][worker['id']].get('paused_work_task_id') is None
    assert resumed['people'][worker['id']]['room_access_trip']['work_task_id'] == task['id']
    assert any(event['kind'] == 'work_task_resumed' for event in events)


def test_paused_task_can_be_released_by_its_owner():
    state = scenario_for_version(14, 6121)
    worker = next(person for person in state['people'].values()
                  if person.get('role') == 'housekeeping')
    task = state['work_tasks']['clean-bedroom_1-1']
    task.update({'status': 'paused', 'owner_id': worker['id'],
                 'assignee_id': worker['id'], 'progress_seconds': 900})
    worker.update({'paused_work_task_id': task['id'], 'location': 'staff', 'activity': None})
    option = next(item for item in available_decisions_v14(state, worker['id'])
                  if item.get('kind') == 'work_task_release')
    decision = SimpleNamespace(request={'person_id': worker['id']}, request_id='release-cleaning',
                               answer={'option_id': option['id']})

    released, events = evolve_moment_v14(state, [decision])

    assert released['work_tasks'][task['id']]['status'] == 'available'
    assert released['work_tasks'][task['id']]['owner_id'] is None
    assert released['work_tasks'][task['id']]['progress_seconds'] == 900
    assert released['people'][worker['id']].get('paused_work_task_id') is None
    assert any(event['kind'] == 'work_task_released' for event in events)


def test_completed_cleaning_requires_full_time_and_schedules_next_daily_occurrence():
    state = scenario_for_version(14, 6118)
    worker = next(person for person in state['people'].values()
                  if person.get('role') == 'housekeeping')
    task = state['work_tasks']['clean-bedroom_1-1']
    due_at = task['due_at']
    duration = task['duration_seconds']
    end_at = due_at + duration
    state['time'] = due_at
    state['schedule'] = []
    state['configuration']['need_rates_per_hour'] = {}
    task.update({'status': 'in_progress', 'owner_id': worker['id'],
                 'assignee_id': worker['id'], 'progress_seconds': 0})
    worker.update({'location': task['room_id'], 'active_work_task_id': task['id'],
                   'next_decision_at': end_at + 1,
                   'approach': {'kind': 'work_task', 'task_id': task['id']},
                   'activity': {'kind': 'work_task', 'task_id': task['id'],
                                'status': 'active', 'started_at': due_at,
                                'ends_at': end_at, 'progress_seconds': 0,
                                'started_progress_seconds': 0}})
    for person in state['people'].values():
        person['next_decision_at'] = end_at + 1

    resolved, events = advance_v14(state, end_at, Random(11))

    assert resolved['work_tasks'][task['id']]['status'] == 'completed'
    next_id = f"clean-{task['room_id']}-2"
    assert resolved['work_tasks'][next_id]['status'] == 'scheduled'
    assert resolved['work_tasks'][next_id]['due_at'] == due_at + 24 * 60 * 60
    assert resolved['people'][worker['id']].get('active_work_task_id') is None
    completed = next(event for event in events if event['kind'] == 'work_task_completed')
    assert completed['data']['next_task_id'] == next_id


def test_current_family_journey_skips_member_already_travelling_independently():
    from simulation.domain.v8.family_travel import begin_family_travel_request, _start_group_journey

    state = scenario_for_version(14, 6122)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child = state['people'][guardian['dependents'][0]]
    child['age'] = 15
    origin = guardian['bedroom']
    guardian['location'] = child['location'] = origin
    state, request = begin_family_travel_request(
        state, guardian['id'], 'restaurant', 'travel_to')
    request = state['family_travel_requests'][request['id']]
    request['selected_target'] = 'restaurant'

    route = _known_route(state, child, 'lounge')
    state, independent_trip = start_leg(state, child['id'], 'lounge', route=route)
    independent_activity_id = state['people'][child['id']]['activity']['id']

    state, events = _start_group_journey(
        state, request, [guardian['id'], child['id']], Random(6122))

    request = state['family_travel_requests'][request['id']]
    journey = next(iter(state['family_journeys'].values()))
    assert journey['member_ids'] == [guardian['id']]
    assert request['not_joining_ids'] == [child['id']]
    assert state['people'][child['id']]['activity']['id'] == independent_activity_id
    assert state['people'][child['id']]['activity']['target'] == 'lounge'
    skipped = next(event for event in events
                   if event['kind'] == 'family_travel_member_not_joining')
    assert skipped['data']['person_id'] == child['id']
    assert skipped['data']['reason'] == 'already_travelling'
    assert independent_trip[0]['kind'] == 'travel_started'


def test_family_follower_does_not_resume_stale_offering_at_group_destination():
    from simulation.domain.v8.family_travel import begin_family_travel_request, _start_group_journey

    state = scenario_for_version(14, 61309)
    guardian = next(person for person in state['people'].values() if person['dependents'])
    child = state['people'][guardian['dependents'][0]]
    child['age'] = 6
    origin = 'lobby'
    guardian['location'] = child['location'] = origin
    child['approach'] = {
        'id': f"approach-{child['id']}-offering",
        'kind': 'use_offering',
        'target': 'restaurant',
        'offering_id': 'restaurant_drink',
    }
    state, request = begin_family_travel_request(
        state, guardian['id'], 'corridor_1', 'travel_to')
    request = state['family_travel_requests'][request['id']]
    request['selected_target'] = 'corridor_1'

    state, _ = _start_group_journey(
        state, request, [guardian['id'], child['id']], Random(61309))
    child_state = state['people'][child['id']]
    assert child_state['approach']['kind'] == 'travel_to'
    assert child_state['approach']['target'] == 'corridor_1'

    child_state['location'] = 'corridor_1'
    child_state['activity'] = None
    _, events = complete_approach_v14(state, child['id'], Random(61309))

    assert not any(event.get('kind') == 'offering_unavailable'
                   for event in events)
