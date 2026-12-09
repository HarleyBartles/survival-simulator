from copy import deepcopy
from types import SimpleNamespace

from simulation.domain.versions import CURRENT_SIMULATION_VERSION, functions_for_version, scenario_for_version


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


def test_staff_only_receive_feasible_department_duties_and_acceptance_starts_timed_work():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8402)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    kitchen = next(person for person in state['people'].values()
                   if person.get('job', {}).get('title') == 'head_chef')
    other_staff = next(person for person in state['people'].values()
                       if person.get('role') == 'security')
    state['time'] = task['due_at']
    task['status'] = 'available'
    kitchen['location'] = task['location_id']
    other_staff['location'] = task['location_id']
    kitchen['intention']['kind'] = 'duty'
    other_staff['intention']['kind'] = 'duty'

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
    state['time'] = task['due_at']
    task['status'] = 'available'
    for person in cooks:
        person['location'] = task['location_id']
        person['intention']['kind'] = 'duty'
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
    state['time'] = task['due_at']
    task['status'] = 'available'
    worker['location'] = 'lobby'
    worker['intention']['kind'] = 'duty'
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
    from simulation.domain.v16_tasks import complete_role_duty

    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8409)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'facilities_inspection')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'maintenance_technician')
    worker['location'] = task['location_id']
    task['status'] = 'available'
    worker['approach'] = {'id': 'approach-arrival', 'kind': 'role_task_travel',
                          'task_id': task['id'], 'target': task['location_id']}
    state['time'] = task['due_at']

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
    state['time'] = task['due_at']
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
    from simulation.domain.v16_tasks import complete_role_duty

    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8404)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    worker = next(person for person in state['people'].values()
                  if person.get('job', {}).get('title') == 'head_chef')
    state['time'] = task['due_at'] + task['duration_seconds']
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
    from simulation.domain.v16_tasks import complete_role_duty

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
    from simulation.domain.v16_tasks import complete_role_duty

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
