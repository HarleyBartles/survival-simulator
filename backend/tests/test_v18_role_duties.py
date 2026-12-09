from copy import deepcopy
from types import SimpleNamespace

from simulation.domain.v14.tasks import activate_due_tasks, pause_task, release_task
from simulation.domain.v14.simulation import _start_offering
from simulation.domain.v4.travel import _resolve_arrival, start_leg
from simulation.domain.v18_tasks import process_stale_offers, resolve_option
from simulation.domain.versions import CURRENT_SIMULATION_VERSION, functions_for_version, scenario_for_version


def _move_test_clock_to(state, time):
    state['time'] = time
    state['schedule'] = [event for event in state.get('schedule', [])
                         if event['time'] >= time]


def _give_duty_intention(person, time):
    person['intention'] = {'id': f"test-duty-{person['id']}", 'kind': 'duty',
                           'target': None, 'status': 'active', 'started_at': time,
                           'reason': 'test a feasible duty choice'}


def test_housekeeping_claim_uses_existing_room_access_path():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8501)
    _move_test_clock_to(state, 15 * 60 * 60)
    worker = next(person for person in state['people'].values()
                  if person.get('role') == 'housekeeping')
    _give_duty_intention(worker, state['time'])
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    options = handler['available_actions'](state, worker['id'])
    choice = next(option for option in options if option.get('kind') == 'work_task_claim'
                  and option.get('room_id'))
    request = {'id': 'housekeeping-claim', 'person_id': worker['id'], 'options': options}
    decision = SimpleNamespace(request_id=request['id'], request=request,
                               answer={'request_id': request['id'], 'option_id': choice['id']})

    resolved, events = handler['evolve_moment'](deepcopy(state), [decision])

    assert resolved['work_tasks'][choice['task_id']]['owner_id'] == worker['id']
    assert any(event['kind'] == 'work_task_claimed'
               and event['data']['task_id'] == choice['task_id'] for event in events)
    assert ((resolved['people'][worker['id']].get('room_access_trip') or {}).get('work_task_id')
            == choice['task_id'] or any(request.get('work_task_id') == choice['task_id']
                                        for request in resolved['room_access_requests'].values()))


def test_reclaimed_role_duty_keeps_work_already_done():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8501)
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    task = next(task for task in state['work_tasks'].values()
                if task['type'] == 'meal_preparation')
    state['time'] = task['due_at']
    worker['location'] = task['location_id']
    task.update({'status': 'in_progress', 'owner_id': worker['id'],
                 'assignee_id': worker['id'], 'progress_seconds': 600})
    worker['active_work_task_id'] = task['id']
    state, _ = release_task(state, task['id'], worker['id'], 'handover')

    state, _ = resolve_option(state, worker['id'],
                              {'kind': 'work_task_claim', 'task_id': task['id']}, None)

    activity = state['people'][worker['id']]['activity']
    assert activity['started_progress_seconds'] == 600
    assert activity['ends_at'] - activity['started_at'] == task['duration_seconds'] - 600


def test_accepting_offer_does_not_repeat_its_notification_during_work():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8501)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    task = next(task for task in state['work_tasks'].values() if task['type'] == 'meal_preparation')
    state['time'] = task['due_at']
    task['status'] = 'available'
    worker['location'] = task['location_id']
    _give_duty_intention(worker, state['time'])
    offer = next(option for option in handler['available_actions'](state, manager['id'])
                 if option.get('kind') == 'role_task_offer')
    state, _ = resolve_option(state, manager['id'], offer, None)
    accept = next(option for option in handler['available_actions'](state, worker['id'])
                  if option.get('kind') == 'role_task_offer_response'
                  and option['response'] == 'accept')

    state, _ = resolve_option(state, worker['id'], accept, None)

    assert worker['activity']['ends_at'] > state['time']
    assert not any(item['kind'] == 'role_task_offered' for item in worker['pending_observations'])
    assert handler['prepare_decisions'](state, person_ids=[worker['id']]) == []


def test_worker_can_interrupt_travel_to_take_a_due_duty():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8501)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    task = next(task for task in state['work_tasks'].values() if task['type'] == 'meal_preparation')
    _move_test_clock_to(state, task['due_at'])
    worker['location'] = 'lobby'
    worker['intention'] = {'id': 'rest', 'kind': 'rest', 'status': 'active',
                           'started_at': 0, 'target': None}
    state, _ = start_leg(state, worker['id'], 'restaurant')
    state, _ = activate_due_tasks(state)
    options = handler['available_actions'](state, worker['id'])
    choice = next(option for option in options if option.get('kind') == 'work_task_travel')
    request = {'id': 'switch-duty', 'person_id': worker['id'], 'options': options}
    decision = SimpleNamespace(request_id=request['id'], request=request,
                               answer={'request_id': request['id'], 'option_id': choice['id']})

    resolved, events = handler['evolve_moment'](state, [decision])

    assert any(event['kind'] == 'travel_interrupted' for event in events)
    assert (resolved['people'][worker['id']].get('approach') or {}).get('task_id') == task['id']


def test_accepting_remote_offer_interrupts_existing_travel():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8501)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    task = next(task for task in state['work_tasks'].values() if task['type'] == 'meal_preparation')
    state['time'] = task['due_at']
    task['status'] = 'available'
    worker['location'] = 'lobby'
    _give_duty_intention(worker, state['time'])
    state, _ = start_leg(state, worker['id'], 'restaurant')
    offer = next(option for option in handler['available_actions'](state, manager['id'])
                 if option.get('kind') == 'role_task_offer')
    state, _ = resolve_option(state, manager['id'], offer, None)
    accept = next(option for option in handler['available_actions'](state, worker['id'])
                  if option.get('kind') == 'role_task_offer_response'
                  and option['response'] == 'accept')

    state, events = resolve_option(state, worker['id'], accept, None)

    assert any(event['kind'] == 'travel_interrupted' for event in events)
    assert state['people'][worker['id']]['approach']['task_id'] == task['id']
    assert process_stale_offers(state) == []
    assert state['role_task_offers'][accept['offer_id']]['status'] == 'accepted'
    assert state['work_tasks'][task['id']]['status'] == 'offered'


def test_due_duty_allows_worker_to_continue_meal_or_interrupt_it():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8501)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    worker = next(person for person in state['people'].values() if person['role'] == 'restaurant')
    worker['location'] = 'restaurant'
    worker['intention'] = {'id': 'meal', 'kind': 'food_water', 'status': 'active',
                           'started_at': 0, 'target': None}
    worker['needs']['hunger'] = 400
    state, _ = _start_offering(state, worker['id'], 'restaurant_meal')
    _move_test_clock_to(state, 1200)
    state, _ = activate_due_tasks(state)
    options = handler['available_actions'](state, worker['id'])
    continue_option = next(option for option in options if option['id'] == 'continue_current_activity')
    claim = next(option for option in options if option.get('kind') == 'work_task_claim')
    continued, _ = resolve_option(deepcopy(state), worker['id'], continue_option, None)
    assert continued['people'][worker['id']]['activity']['kind'] == 'offering'
    assert continued['people'][worker['id']]['activity']['ends_at'] == worker['activity']['ends_at']
    assert handler['prepare_decisions'](continued, person_ids=[worker['id']]) == []

    claimed, events = resolve_option(deepcopy(state), worker['id'], claim, None)
    assert any(event['kind'] == 'activity_interrupted' for event in events)
    assert claimed['people'][worker['id']]['activity']['kind'] == 'work_task'


def test_worker_can_continue_travel_for_an_accepted_duty():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8501)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    task = next(task for task in state['work_tasks'].values() if task['type'] == 'meal_preparation')
    _move_test_clock_to(state, task['due_at'])
    task['status'] = 'available'
    worker['location'] = 'lobby'
    _give_duty_intention(worker, state['time'])
    offer = next(option for option in handler['available_actions'](state, manager['id'])
                 if option.get('kind') == 'role_task_offer')
    state, _ = resolve_option(state, manager['id'], offer, None)
    accept = next(option for option in handler['available_actions'](state, worker['id'])
                  if option.get('kind') == 'role_task_offer_response' and option['response'] == 'accept')
    state, _ = resolve_option(state, worker['id'], accept, None)
    worker = state['people'][worker['id']]
    worker['pending_observations'].append({'kind': 'urgent_need', 'time': state['time'],
                                           'description': 'An urgent personal need'})
    worker['next_decision_at'] = state['time']
    options = handler['available_actions'](state, worker['id'])
    choice = next(option for option in options if option['id'] == 'continue')
    request = {'id': 'continue-duty', 'person_id': worker['id'], 'options': options}
    decision = SimpleNamespace(request_id=request['id'], request=request,
                               answer={'request_id': request['id'], 'option_id': choice['id']})

    resolved, _ = handler['evolve_moment'](state, [decision])

    assert resolved['role_task_offers'][accept['offer_id']]['status'] == 'accepted'
    assert resolved['people'][worker['id']]['approach']['task_id'] == task['id']


def test_worker_can_continue_interrupted_role_work_without_pausing_task():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8501)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    task = next(task for task in state['work_tasks'].values() if task['type'] == 'meal_preparation')
    _move_test_clock_to(state, task['due_at'])
    task['status'] = 'available'
    worker['location'] = task['location_id']
    _give_duty_intention(worker, state['time'])
    choice = next(option for option in handler['available_actions'](state, worker['id'])
                  if option.get('kind') == 'work_task_claim')
    state, _ = resolve_option(state, worker['id'], choice, None)
    worker = state['people'][worker['id']]
    worker['activity']['status'] = 'interrupted'
    worker['pending_observations'].append({'kind': 'urgent_need', 'time': state['time'],
                                           'description': 'An urgent personal need'})
    worker['next_decision_at'] = state['time']
    options = handler['available_actions'](state, worker['id'])
    choice = next(option for option in options if option['id'] == 'continue')
    request = {'id': 'continue-work', 'person_id': worker['id'], 'options': options}
    decision = SimpleNamespace(request_id=request['id'], request=request,
                               answer={'request_id': request['id'], 'option_id': choice['id']})

    resolved, events = handler['evolve_moment'](state, [decision])

    assert resolved['work_tasks'][task['id']]['status'] == 'in_progress'
    assert not any(event['kind'] == 'work_task_paused' for event in events)


def test_manager_can_continue_leisure_when_a_duty_becomes_available():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8501)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    task = next(item for item in state['work_tasks'].values()
                if item['type'] == 'meal_preparation')
    _move_test_clock_to(state, task['due_at'])
    manager['location'] = 'lounge'
    state, _ = _start_offering(state, manager['id'], 'lounge_television')
    state, _ = activate_due_tasks(state)

    options = handler['available_actions'](state, manager['id'])
    continue_choice = next(option for option in options
                           if option.get('kind') == 'continue_current_activity')
    continued, _ = resolve_option(deepcopy(state), manager['id'], continue_choice, None)

    assert continued['people'][manager['id']]['activity']['kind'] == 'offering'
    assert continued['people'][manager['id']]['activity']['ends_at'] == manager['activity']['ends_at']
    assert not continued['people'][manager['id']]['pending_observations']
    assert handler['prepare_decisions'](continued, person_ids=[manager['id']]) == []


def test_direct_claim_does_not_wake_worker_with_expired_offer_for_same_duty():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8501)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    task = next(item for item in state['work_tasks'].values()
                if item['type'] == 'meal_preparation')
    _move_test_clock_to(state, task['due_at'])
    task['status'] = 'available'
    worker['location'] = task['location_id']
    _give_duty_intention(worker, state['time'])
    manager_options = handler['available_actions'](state, manager['id'])
    manager_choice = next(option for option in manager_options
                          if option.get('kind') == 'role_task_offer'
                          and option.get('worker_id') == worker['id'])
    worker_options = handler['available_actions'](state, worker['id'])
    worker_choice = next(option for option in worker_options
                         if option.get('kind') == 'work_task_claim'
                         and option.get('task_id') == task['id'])
    decisions = []
    for person, options, choice in ((manager, manager_options, manager_choice),
                                    (worker, worker_options, worker_choice)):
        request_id = f"{state['time']}:{person['id']}"
        decisions.append(SimpleNamespace(
            request_id=request_id,
            request={'person_id': person['id'], 'options': options},
            answer={'request_id': request_id, 'option_id': choice['id']}))

    resolved, _ = handler['evolve_moment'](deepcopy(state), decisions)
    resolved_worker = resolved['people'][worker['id']]

    assert resolved['work_tasks'][task['id']]['owner_id'] == worker['id']
    assert resolved_worker['activity']['kind'] == 'work_task'
    assert not any(item.get('kind') == 'role_task_offered'
                   for item in resolved_worker['pending_observations'])
    assert not any(item.get('kind') == 'role_task_offer_expired'
                   for item in resolved_worker['pending_observations'])
    assert handler['prepare_decisions'](resolved, person_ids=[worker['id']]) == []


def test_incapacitated_remote_assignee_releases_accepted_role_duty():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8507)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    other_cook = next(person for person in state['people'].values()
                      if person.get('job', {}).get('title') == 'cook')
    task = next(item for item in state['work_tasks'].values()
                if item['type'] == 'meal_preparation')
    _move_test_clock_to(state, task['due_at'])
    task['status'] = 'available'
    worker['location'] = 'lobby'
    offer_choice = next(option for option in handler['available_actions'](state, manager['id'])
                        if option.get('kind') == 'role_task_offer'
                        and option.get('worker_id') == worker['id'])
    state, _ = resolve_option(state, manager['id'], offer_choice, None)
    accept_choice = next(option for option in handler['available_actions'](state, worker['id'])
                         if option.get('kind') == 'role_task_offer_response'
                         and option.get('response') == 'accept')
    state, _ = resolve_option(state, worker['id'], accept_choice, None)
    worker = state['people'][worker['id']]
    worker['health'] = 'dead'
    state['time'] = worker['activity']['ends_at']
    arrival_events = _resolve_arrival(state, worker['id'], None)
    stale_offer_events = process_stale_offers(state)
    task = state['work_tasks'][task['id']]
    other_cook = state['people'][other_cook['id']]
    other_cook['location'] = task['location_id']

    other_options = handler['available_actions'](state, other_cook['id'])

    assert arrival_events[0]['data']['reason'] == 'person_unable_to_travel'
    assert state['role_task_offers'][accept_choice['offer_id']]['status'] == 'expired'
    assert task['status'] == 'available'
    assert task.get('assignee_id') is None
    assert any(event['kind'] == 'role_task_offer_expired' for event in stale_offer_events)
    assert any(option.get('kind') == 'work_task_claim' and option.get('task_id') == task['id']
               for option in other_options)
    supervisor_notice = next(item for item in state['people'][manager['id']]['pending_observations']
                            if item.get('kind') == 'role_task_offer_expired')
    assert 'no longer available' in supervisor_notice['description']
    assert 'dead' not in supervisor_notice['description']


def test_released_remote_offer_is_not_attached_to_the_next_worker_claim():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8507)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    replacement = next(person for person in state['people'].values()
                       if person.get('job', {}).get('title') == 'cook')
    task = next(item for item in state['work_tasks'].values()
                if item['type'] == 'meal_preparation')
    _move_test_clock_to(state, task['due_at'])
    task['status'] = 'available'
    worker['location'] = 'lobby'
    offer_choice = next(option for option in handler['available_actions'](state, manager['id'])
                        if option.get('kind') == 'role_task_offer'
                        and option.get('worker_id') == worker['id'])
    state, _ = resolve_option(state, manager['id'], offer_choice, None)
    accept_choice = next(option for option in handler['available_actions'](state, worker['id'])
                         if option.get('kind') == 'role_task_offer_response'
                         and option.get('response') == 'accept')
    state, _ = resolve_option(state, worker['id'], accept_choice, None)
    worker = state['people'][worker['id']]
    task = state['work_tasks'][task['id']]
    resolve_option(state, worker['id'], {'id': 'choose-rest', 'kind': 'intention_change',
                                         'intention_kind': 'rest'}, None)
    task = state['work_tasks'][task['id']]
    replacement = state['people'][replacement['id']]
    replacement['location'] = task['location_id']
    choice = next(option for option in handler['available_actions'](state, replacement['id'])
                  if option.get('kind') == 'work_task_claim'
                  and option.get('task_id') == task['id'])

    _, events = resolve_option(state, replacement['id'], choice, None)

    claim = next(event for event in events if event['kind'] == 'work_task_claimed')
    assert state['role_task_offers'][accept_choice['offer_id']]['status'] == 'released'
    assert 'offer_id' not in task
    assert 'offered_by' not in task
    assert 'offer_id' not in claim['data']
    assert 'offer_event_id' not in claim['data']


def test_releasing_started_role_work_closes_offer_provenance_before_reassignment():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8507)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    replacement = next(person for person in state['people'].values()
                       if person.get('job', {}).get('title') == 'cook')
    task = next(item for item in state['work_tasks'].values()
                if item['type'] == 'meal_preparation')
    _move_test_clock_to(state, task['due_at'])
    for person in state['people'].values():
        person.update({'next_decision_at': state['time'] + 10_000,
                       'activity': None, 'pending_observations': [],
                       'decision_reasons': []})
    task['status'] = 'available'
    worker['location'] = task['location_id']
    offer_choice = next(option for option in handler['available_actions'](state, manager['id'])
                        if option.get('kind') == 'role_task_offer'
                        and option.get('worker_id') == worker['id'])
    state, _ = resolve_option(state, manager['id'], offer_choice, None)
    accept_choice = next(option for option in handler['available_actions'](state, worker['id'])
                         if option.get('kind') == 'role_task_offer_response'
                         and option.get('response') == 'accept')
    state, _ = resolve_option(state, worker['id'], accept_choice, None)
    worker = state['people'][worker['id']]
    task = state['work_tasks'][task['id']]
    worker['activity']['status'] = 'interrupted'
    worker['pending_observations'].append({'kind': 'urgent_need', 'time': state['time'],
                                           'description': 'An urgent personal need'})
    worker['next_decision_at'] = state['time']
    release_choice = next(option for option in handler['available_actions'](state, worker['id'])
                          if option.get('kind') == 'work_task_release')
    request_id = f"{state['time']}:{worker['id']}"
    release_decision = SimpleNamespace(
        request_id=request_id,
        request={'person_id': worker['id'], 'options': [release_choice]},
        answer={'request_id': request_id, 'option_id': release_choice['id']})

    released, release_events = handler['evolve_moment'](state, [release_decision])
    task = released['work_tasks'][task['id']]
    replacement = released['people'][replacement['id']]
    replacement['location'] = task['location_id']
    assert task['status'] == 'available'
    assert 'offer_id' not in task
    assert 'offered_by' not in task
    assert released['role_task_offers'][accept_choice['offer_id']]['status'] == 'released'
    claim_choice = next(option for option in handler['available_actions'](
        released, replacement['id']) if option.get('kind') == 'work_task_claim'
        and option.get('task_id') == task['id'])
    claimed, claim_events = resolve_option(deepcopy(released), replacement['id'], claim_choice, None)

    assert claimed['work_tasks'][task['id']]['status'] == 'in_progress'
    assert 'offer_id' not in claimed['work_tasks'][task['id']]
    assert 'offered_by' not in claimed['work_tasks'][task['id']]
    offer_released = next(event for event in release_events
                          if event['kind'] == 'role_task_offer_released')
    assert offer_released['data']['source_event_id'] is not None
    claim = next(event for event in claim_events if event['kind'] == 'work_task_claimed')
    assert 'offer_id' not in claim['data']
    assert 'offer_event_id' not in claim['data']


def test_deferring_started_role_work_closes_offer_before_task_reopens():
    from simulation.domain.v14.tasks import review_deferred_tasks

    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8509)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    replacement = next(person for person in state['people'].values()
                       if person.get('job', {}).get('title') == 'cook')
    task = next(item for item in state['work_tasks'].values()
                if item['type'] == 'meal_preparation')
    _move_test_clock_to(state, task['due_at'])
    for person in state['people'].values():
        person.update({'next_decision_at': state['time'] + 10_000,
                       'activity': None, 'pending_observations': [],
                       'decision_reasons': []})
    task['status'] = 'available'
    worker['location'] = task['location_id']
    offer_choice = next(option for option in handler['available_actions'](state, manager['id'])
                        if option.get('kind') == 'role_task_offer'
                        and option.get('worker_id') == worker['id'])
    state, _ = resolve_option(state, manager['id'], offer_choice, None)
    accept_choice = next(option for option in handler['available_actions'](state, worker['id'])
                         if option.get('kind') == 'role_task_offer_response'
                         and option.get('response') == 'accept')
    state, _ = resolve_option(state, worker['id'], accept_choice, None)
    worker = state['people'][worker['id']]
    task = state['work_tasks'][task['id']]
    worker['activity']['status'] = 'interrupted'
    worker['next_decision_at'] = state['time']
    defer_choice = next(option for option in handler['available_actions'](state, worker['id'])
                        if option.get('kind') == 'work_task_defer')
    request_id = f"{state['time']}:{worker['id']}"
    defer_decision = SimpleNamespace(
        request_id=request_id,
        request={'person_id': worker['id'], 'options': [defer_choice]},
        answer={'request_id': request_id, 'option_id': defer_choice['id']})

    deferred, defer_events = handler['evolve_moment'](state, [defer_decision])
    task = deferred['work_tasks'][task['id']]
    assert task['status'] == 'deferred'
    assert 'offer_id' not in task
    assert 'offered_by' not in task
    assert deferred['role_task_offers'][accept_choice['offer_id']]['status'] == 'released'
    offer_released = next(event for event in defer_events
                          if event['kind'] == 'role_task_offer_released')
    assert offer_released['data']['reason'] == 'task_deferred_after_offer_started'

    deferred['time'] = defer_choice['review_at']
    _, reopened_events = review_deferred_tasks(deferred)
    assert task['status'] == 'available'
    replacement = deferred['people'][replacement['id']]
    replacement['location'] = task['location_id']
    claim_choice = next(option for option in handler['available_actions'](
        deferred, replacement['id']) if option.get('kind') == 'work_task_claim'
        and option.get('task_id') == task['id'])
    claimed, claim_events = resolve_option(deepcopy(deferred), replacement['id'], claim_choice, None)

    assert any(event['kind'] == 'work_task_available' for event in reopened_events)
    assert claimed['work_tasks'][task['id']]['status'] == 'in_progress'
    claim = next(event for event in claim_events if event['kind'] == 'work_task_claimed')
    assert 'offer_id' not in claim['data']
    assert 'offer_event_id' not in claim['data']


def test_escaped_staff_cannot_claim_or_be_offered_role_duties():
    from simulation.domain.v18_tasks import _is_eligible_report

    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8508)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    manager = next(person for person in state['people'].values()
                   if person['role'] == 'manager')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    task = next(item for item in state['work_tasks'].values()
                if item['type'] == 'meal_preparation')
    _move_test_clock_to(state, task['due_at'])
    task['status'] = 'available'
    worker['escaped'] = True

    assert handler['available_actions'](state, worker['id']) == []
    assert not any(option.get('kind') == 'role_task_offer'
                   and option.get('worker_id') == worker['id']
                   for option in handler['available_actions'](state, manager['id']))
    assert not _is_eligible_report(state, manager['id'], worker['id'], task)


def test_filtered_observation_does_not_make_engine_repeat_an_empty_same_time_boundary():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 88201)
    person = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'restaurant_server')
    for other in state['people'].values():
        other.update({'next_decision_at': 100, 'activity': None,
                      'pending_observations': [], 'decision_reasons': []})
    state.update({'time': 0, 'schedule': []})
    person.update({
        'next_decision_at': 1,
        'activity': {'id': 'test-rest', 'kind': 'offering', 'status': 'active',
                     'started_at': 0, 'ends_at': 10, 'purpose': 'rest',
                     'offering_id': 'staff_rest', 'effects': {'fatigue': -25},
                     'benefit_applied': {}, 'progress_seconds': 0},
        'intention': {'id': 'rest-1', 'kind': 'rest', 'status': 'active',
                      'target': None, 'started_at': 0},
        'pending_observations': [{'kind': 'work_task_became_available', 'time': 0,
                                  'event_id': 'test-event',
                                  'task_id': 'duty-restaurant-service-1',
                                  'description': 'A restaurant duty became available'}],
    })
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    assert handler['prepare_decisions'](deepcopy(state)) == []

    resolved, _ = handler['evolve_moment'](deepcopy(state), [])

    assert resolved['time'] == 10
    assert resolved.get('same_time_boundary_count', 0) == 0


def test_accepting_role_duty_consumes_trigger_and_defers_next_choice_until_work_can_change():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 88202)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'security_patrol')
    person = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'security_officer')
    _move_test_clock_to(state, task['due_at'])
    for other in state['people'].values():
        other['next_decision_at'] = task['due_at'] + task['duration_seconds'] + 1
        other['pending_observations'] = []
        other['decision_reasons'] = []
    task['status'] = 'available'
    person['location'] = task['location_id']
    person['next_decision_at'] = state['time']
    person['decision_reasons'] = ['role_duty_available']
    person['pending_observations'] = [{
        'kind': 'work_task_became_available', 'time': state['time'],
        'event_id': 'test-duty-available', 'task_id': task['id'],
        'description': 'A security duty became available'}]
    choice = next(option for option in handler['available_actions'](state, person['id'])
                  if option.get('task_id') == task['id'])
    request = {'id': f"{state['time']}:{person['id']}",
               'person_id': person['id'], 'options': [choice]}
    decision = SimpleNamespace(request_id=request['id'], request=request,
                               answer={'request_id': request['id'], 'option_id': choice['id']})

    resolved, _ = handler['evolve_moment'](deepcopy(state), [decision])
    worker = resolved['people'][person['id']]

    assert worker['active_work_task_id'] == task['id']
    assert worker['activity']['ends_at'] == task['due_at'] + task['duration_seconds']
    assert worker['next_decision_at'] == worker['activity']['ends_at']
    assert not worker['pending_observations']
    assert all(request['person_id'] != person['id']
               for request in handler['prepare_decisions'](deepcopy(resolved)))
    pause_event = pause_task(resolved, task['id'], person['id'], 'test interruption')
    assert pause_event['location'] == task['location_id']


def test_role_duty_resume_uses_its_location_instead_of_room_cleaning_fields():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 88203)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    _move_test_clock_to(state, task['due_at'])
    for other in state['people'].values():
        other['next_decision_at'] = state['time'] + 600
        other['pending_observations'] = []
        other['decision_reasons'] = []
    task.update({'status': 'paused', 'owner_id': worker['id'], 'assignee_id': worker['id'],
                 'progress_seconds': 240})
    worker.update({'location': task['location_id'], 'paused_work_task_id': task['id'],
                   'activity': None, 'next_decision_at': state['time'],
                   'decision_reasons': ['activity_interrupted']})
    _give_duty_intention(worker, state['time'])

    options = handler['available_actions'](state, worker['id'])
    choice = next(option for option in options
                  if option.get('kind') == 'work_task_resume'
                  and option.get('task_id') == task['id'])
    request = {'id': f"{state['time']}:{worker['id']}",
               'person_id': worker['id'], 'options': options}
    decision = SimpleNamespace(
        request_id=request['id'], request=request,
        answer={'request_id': request['id'], 'option_id': choice['id']})

    resumed, events = handler['evolve_moment'](deepcopy(state), [decision])

    resumed_worker = resumed['people'][worker['id']]
    resumed_task = resumed['work_tasks'][task['id']]
    assert resumed_task['status'] == 'in_progress'
    assert resumed_task['owner_id'] == worker['id']
    assert resumed_task['progress_seconds'] == 240 + resumed['time'] - state['time']
    assert resumed_worker['active_work_task_id'] == task['id']
    assert resumed_worker['activity']['kind'] == 'work_task'
    assert resumed_worker['activity']['location_id'] == task['location_id']
    assert resumed_worker['activity']['ends_at'] == state['time'] + task['duration_seconds'] - 240
    assert any(event['kind'] == 'work_task_resumed'
               and event['data']['task_id'] == task['id'] for event in events)


def test_current_scenario_seeds_typed_evening_duties_for_each_working_department():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8401)

    duties = [task for task in state['work_tasks'].values()
              if task.get('source', {}).get('kind') == 'role_duty_schedule']

    assert {task['type'] for task in duties} == {
        'meal_preparation', 'restaurant_service', 'facilities_inspection', 'security_patrol'}
    assert all(task['status'] == 'scheduled' and task['due_at'] > state['time']
               for task in duties)
    assert all(task['duration_seconds'] > 0 and task['progress_seconds'] == 0
               for task in duties)
    assert state['resources']['prepared_meals'] == 80
    meal = next(item for item in state['location_offerings']
                if item['id'] == 'restaurant_meal')
    assert meal['resource_costs'] == {'prepared_meals': 1}
    assert all(task['equipment_requirements'] for task in duties)


def test_jev_contract_expresses_bootstrap_need_rates_on_normalized_scales():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8403)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    person_id = next(iter(sorted(state['people'])))

    context = handler['prepare_decisions'](state, person_ids=[person_id])[0]['context']
    contract = context['decision_contract']

    assert contract['need_rates_per_hour'] == {
        'hunger': 0.03, 'thirst': 0.023, 'fatigue': 0.05, 'recreation': 0.03}
    assert contract['thresholds'] == {
        'urgent_need': {'hunger': 0.25, 'thirst': 0.267,
                        'fatigue': 1.0, 'recreation': 0.3},
        'fatal_need': {'hunger': 1.0, 'thirst': 1.0},
        'travel_fatigue': 1.0,
    }
    rate_contract = contract['fields']['need_rates_per_hour']
    assert rate_contract['range'] == [0, 1]
    assert rate_contract['unit'] == 'normalized need change per game hour'
    assert 'engine' in rate_contract['application']
    assert 'does not trigger a Jev decision' in rate_contract['application']
    assert contract['fields']['thresholds']['range'] == [0, 1]
    assert context['intention'] is None
    assert contract['fields']['intention']['null_means'] == (
        'No active goal has been chosen at the 18:00 bootstrap handoff.')
    assert 'intention_activity' in contract['fields']['intention']['choice_semantics']


def test_safety_intention_requires_personally_perceived_danger():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8406)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    person = next(item for item in state['people'].values()
                  if item['role'] == 'guest' and item['infection']['status'] != 'bitten')

    calm_options = handler['available_actions'](state, person['id'])

    assert not any(option.get('intention_kind') == 'safety'
                   for option in calm_options)

    person['intention'] = {'id': 'existing-safety', 'kind': 'safety', 'status': 'active',
                           'started_at': state['time'], 'target': None,
                           'reason': 'test an unsupported safety wait'}
    unsupported_wait_options = handler['available_actions'](state, person['id'])
    assert not any(option.get('id') == 'wait:safety:place' for option in unsupported_wait_options)

    person['pending_observations'].append({
        'kind': 'zombie_moved', 'time': state['time'],
        'event_id': 'personally-observed-threat',
        'description': 'An infected person moved nearby',
    })
    dangerous_options = handler['available_actions'](state, person['id'])

    assert any(option.get('id') == 'wait:safety:place' for option in dangerous_options)


def test_staff_only_receive_feasible_department_duties_and_acceptance_starts_timed_work():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8402)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    kitchen = next(person for person in state['people'].values()
                   if person.get('job', {}).get('title') == 'head_chef')
    other_staff = next(person for person in state['people'].values()
                       if person.get('role') == 'security')
    _move_test_clock_to(state, task['due_at'])
    task['status'] = 'available'
    kitchen['location'] = task['location_id']
    other_staff['location'] = task['location_id']
    _give_duty_intention(kitchen, state['time'])
    _give_duty_intention(other_staff, state['time'])

    kitchen_options = handler['available_actions'](state, kitchen['id'])
    other_options = handler['available_actions'](state, other_staff['id'])
    choice = next(option for option in kitchen_options
                  if option.get('task_id') == task['id'])

    assert choice['kind'] == 'work_task_claim'
    assert not any(option.get('task_id') == task['id'] for option in other_options)

    request = handler['prepare_decisions'](state, person_ids=[kitchen['id']])[0]
    assert any(option['id'] == choice['id'] for option in request['options'])
    assert any(item['id'] == task['id'] for item in request['context']['role_duties'])
    decision = SimpleNamespace(
        request_id=f"{state['time']}:{kitchen['id']}", request=request,
        answer={'request_id': f"{state['time']}:{kitchen['id']}", 'option_id': choice['id']})
    resolved, events = handler['evolve_moment'](deepcopy(state), [decision])

    assert resolved['work_tasks'][task['id']]['owner_id'] == kitchen['id']
    assert resolved['people'][kitchen['id']]['activity']['kind'] == 'work_task'
    assert resolved['people'][kitchen['id']]['activity']['ends_at'] == (
        state['time'] + task['duration_seconds'])
    assert any(event['kind'] == 'work_task_started'
               and event['data']['task_id'] == task['id'] for event in events)
    assert request['context']['decision_contract']['fields']['role_duties']['effect'] == (
        'Shows role-eligible work facts; a supervisor may offer a task, and the worker chooses.')


def test_simultaneous_claims_resolve_to_one_owner_and_report_the_loser():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8406)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    cooks = sorted((person for person in state['people'].values()
                    if person.get('job', {}).get('department') == 'kitchen'),
                   key=lambda person: person['id'])[:2]
    _move_test_clock_to(state, task['due_at'])
    task['status'] = 'available'
    for person in cooks:
        person['location'] = task['location_id']
        _give_duty_intention(person, state['time'])
    decisions = []
    for person in cooks:
        options = handler['available_actions'](state, person['id'])
        choice = next(option for option in options if option.get('task_id') == task['id'])
        request_id = f"{state['time']}:{person['id']}"
        decisions.append(SimpleNamespace(
            request_id=request_id, request={'person_id': person['id'], 'options': options},
            answer={'request_id': request_id, 'option_id': choice['id']}))

    resolved, events = handler['evolve_moment'](deepcopy(state), decisions)

    assert resolved['work_tasks'][task['id']]['owner_id'] in {person['id'] for person in cooks}
    lost = [event for event in events if event['kind'] == 'work_task_claim_lost']
    assert len(lost) == 1
    assert lost[0]['actors'][0] in {person['id'] for person in cooks}
    assert lost[0]['data']['reason'] == 'claimed_at_same_boundary'


def test_staff_can_choose_a_known_route_to_a_department_duty_before_claiming_it():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8408)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    _move_test_clock_to(state, task['due_at'])
    task['status'] = 'available'
    worker['location'] = 'lobby'
    _give_duty_intention(worker, state['time'])
    options = handler['available_actions'](state, worker['id'])
    choice = next(option for option in options if option.get('task_id') == task['id'])

    assert choice['kind'] == 'work_task_travel'
    request_id = f"{state['time']}:{worker['id']}"
    request = {'person_id': worker['id'], 'options': options}
    decision = SimpleNamespace(
        request_id=request_id, request=request,
        answer={'request_id': request_id, 'option_id': choice['id']})
    resolved, events = handler['evolve_moment'](deepcopy(state), [decision])

    travel = resolved['people'][worker['id']]['activity']
    assert travel['kind'] == 'travel'
    assert travel['target'] == task['location_id']
    assert resolved['work_tasks'][task['id']]['status'] == 'available'
    assert any(event['kind'] == 'work_task_travel_started'
               and event['data']['task_id'] == task['id'] for event in events)


def test_arriving_at_a_duty_location_claims_and_starts_the_task():
    from simulation.domain.v14.simulation import complete_approach_v14
    from simulation.domain.v18_tasks import complete_role_duty

    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8409)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'facilities_inspection')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'maintenance_technician')
    worker['location'] = task['location_id']
    task['status'] = 'available'
    worker['approach'] = {'id': 'approach-arrival', 'kind': 'role_task_travel',
                          'task_id': task['id'], 'target': task['location_id']}
    _move_test_clock_to(state, task['due_at'])

    state, events = complete_approach_v14(
        state, worker['id'], complete_role_duty_fn=complete_role_duty)

    assert state['work_tasks'][task['id']]['owner_id'] == worker['id']
    assert state['people'][worker['id']]['activity']['kind'] == 'work_task'
    assert state['people'][worker['id']]['activity']['ends_at'] == (
        task['due_at'] + task['duration_seconds'])
    assert any(event['kind'] == 'work_task_started'
               and event['data']['task_id'] == task['id'] for event in events)


def test_due_duty_wakes_only_eligible_workers_who_observe_the_work_list_event():
    from simulation.domain.v14.tasks import activate_due_tasks

    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8403)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    other = next(person for person in state['people'].values()
                 if person.get('role') == 'security')
    _move_test_clock_to(state, task['due_at'])
    worker['location'] = task['location_id']
    other['location'] = task['location_id']

    state, events = activate_due_tasks(state)

    available = next(event for event in events
                    if event.get('data', {}).get('task_id') == task['id'])
    eligible_kitchen_ids = sorted(person['id'] for person in state['people'].values()
                                  if person.get('job', {}).get('department') == 'kitchen')
    manager_id = next(person['id'] for person in state['people'].values()
                      if person.get('role') == 'manager')
    assert set(available['actors']) == set(eligible_kitchen_ids) | {manager_id}
    assert worker['next_decision_at'] == state['time']
    assert worker['pending_observations'][-1]['event_id'] == available['id']
    assert 'role_duty_available' in worker['decision_reasons']
    assert state['people'][manager_id]['next_decision_at'] == state['time']
    assert other['next_decision_at'] != state['time']


def test_elapsed_meal_preparation_consumes_finite_stock_and_records_its_result():
    from simulation.domain.v14.simulation import complete_approach_v14
    from simulation.domain.v18_tasks import complete_role_duty

    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8404)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    _move_test_clock_to(state, task['due_at'] + task['duration_seconds'])
    worker['location'] = task['location_id']
    worker['active_work_task_id'] = task['id']
    task.update({'status': 'in_progress', 'owner_id': worker['id'],
                 'progress_seconds': task['duration_seconds'],
                 'started_event_id': 'work-start-1'})
    worker['activity'] = {'id': 'work-1', 'kind': 'work_task',
                          'started_at': task['due_at'], 'ends_at': state['time'],
                          'status': 'active', 'task_id': task['id'],
                          'progress_seconds': task['duration_seconds']}
    worker['approach'] = {'id': 'work-1', 'kind': 'work_task', 'task_id': task['id']}
    food_before = state['resources']['food']

    state, events = complete_approach_v14(
        state, worker['id'], complete_role_duty_fn=complete_role_duty)

    assert state['resources']['food'] == food_before - task['food_cost']
    assert state['resources']['prepared_meals'] == 92
    assert state['work_tasks'][task['id']]['result'] == {
        'kind': 'meal_preparation', 'status': 'completed', 'portions_prepared': 12}
    assert events[0]['kind'] == 'work_task_completed'
    assert events[0]['data']['source_event_id'] == 'work-start-1'
    assert state['people'][worker['id']].get('active_work_task_id') is None


def test_meal_preparation_fails_explicitly_when_raw_food_is_unavailable():
    from simulation.domain.v18_tasks import complete_role_duty

    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8405)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    state['resources']['food'] = 0
    task.update({'status': 'in_progress', 'owner_id': worker['id'],
                 'progress_seconds': task['duration_seconds']})
    worker['active_work_task_id'] = task['id']

    state, events = complete_role_duty(state, task['id'], worker['id'])

    assert state['work_tasks'][task['id']]['status'] == 'blocked'
    assert state['work_tasks'][task['id']]['result'] == {
        'kind': 'meal_preparation', 'status': 'blocked', 'reason': 'insufficient_food'}
    assert state['resources']['prepared_meals'] == 80
    assert events[0]['kind'] == 'work_task_blocked'


def test_facilities_inspection_blocks_when_required_tools_are_missing():
    from simulation.domain.v18_tasks import complete_role_duty

    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8407)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'facilities_inspection')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'maintenance_technician')
    task.update({'status': 'in_progress', 'owner_id': worker['id'],
                 'progress_seconds': task['duration_seconds']})
    state['locations'][task['location_id']]['amenities'].remove('inspection_tools')
    worker['active_work_task_id'] = task['id']

    state, events = complete_role_duty(state, task['id'], worker['id'])

    assert state['work_tasks'][task['id']]['status'] == 'blocked'
    assert state['work_tasks'][task['id']]['result']['reason'] == 'missing_equipment'
    assert state['work_tasks'][task['id']]['result']['missing_equipment'] == ['inspection_tools']
    assert not state['people'][worker['id']].get('observed_facility_findings')
    assert events[0]['kind'] == 'work_task_blocked'
