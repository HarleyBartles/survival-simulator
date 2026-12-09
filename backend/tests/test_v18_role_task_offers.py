from copy import deepcopy
from types import SimpleNamespace

from simulation.domain.versions import CURRENT_SIMULATION_VERSION, functions_for_version, scenario_for_version


def _decision(person_id, options, option_id, time):
    request_id = f"{time}:{person_id}"
    request = {'person_id': person_id, 'options': options}
    return SimpleNamespace(request_id=request_id, request=request,
                           answer={'request_id': request_id, 'option_id': option_id})


def _move_test_clock_to(state, time):
    state['time'] = time
    state['schedule'] = [event for event in state.get('schedule', [])
                         if event['time'] >= time]


def test_manager_can_offer_kitchen_work_only_to_direct_report_head_chef():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8501)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    head_chef = next(person for person in state['people'].values()
                     if person.get('job', {}).get('title') == 'head_chef')
    cook = next(person for person in state['people'].values()
                if person.get('job', {}).get('title') == 'cook')
    _move_test_clock_to(state, task['due_at'])
    task['status'] = 'available'

    options = handler['available_actions'](state, manager['id'])

    offer = next(option for option in options if option.get('kind') == 'role_task_offer'
                 and option.get('task_id') == task['id']
                 and option.get('worker_id') == head_chef['id'])
    assert not any(option.get('kind') == 'role_task_offer'
                   and option.get('worker_id') == cook['id'] for option in options)


def test_offer_recipient_can_accept_or_refuse_without_silent_ownership():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8502)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    head_chef = next(person for person in state['people'].values()
                     if person.get('job', {}).get('title') == 'head_chef')
    _move_test_clock_to(state, task['due_at'])
    head_chef['location'] = task['location_id']
    task['status'] = 'available'
    manager_options = handler['available_actions'](state, manager['id'])
    offer_choice = next(option for option in manager_options
                        if option.get('kind') == 'role_task_offer'
                        and option.get('task_id') == task['id'])

    offered, events = handler['evolve_moment'](
        deepcopy(state), [_decision(manager['id'], manager_options,
                                    offer_choice['id'], state['time'])])

    offer = next(item for item in offered['role_task_offers'].values()
                 if item['worker_id'] == head_chef['id'])
    response_options = handler['available_actions'](offered, head_chef['id'])
    decline = next(option for option in response_options
                   if option.get('kind') == 'role_task_offer_response'
                   and option.get('response') == 'decline')
    declined, response_events = handler['evolve_moment'](
        offered, [_decision(head_chef['id'], response_options,
                            decline['id'], offered['time'])])

    assert offer['status'] == 'pending'
    assert any(option.get('kind') == 'role_task_offer_response'
               and option.get('response') == 'accept' for option in response_options)
    assert declined['role_task_offers'][offer['id']]['status'] == 'declined'
    assert declined['work_tasks'][task['id']]['owner_id'] is None
    assert any(event['kind'] == 'role_task_offer_declined'
               and event['data']['task_id'] == task['id'] for event in response_events)
    assert any(event['kind'] == 'role_task_offered'
               and event['data']['offer_id'] == offer['id'] for event in events)
    recipient_context = handler['perceive'](offered, head_chef['id'])
    unrelated_guest = next(person for person in offered['people'].values()
                           if person['role'] == 'guest')
    unrelated_context = handler['perceive'](offered, unrelated_guest['id'])
    packet_offer = recipient_context['role_task_offers'][0]
    assert packet_offer['task']['purpose'] == task['purpose']
    assert packet_offer['task']['priority'] == task['priority']
    assert packet_offer['source_event_id'] == offer['event_id']
    assert unrelated_context['role_task_offers'] == []


def test_head_chef_can_offer_only_to_direct_report_cooks():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8503)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    head_chef = next(person for person in state['people'].values()
                     if person.get('job', {}).get('title') == 'head_chef')
    cooks = [person for person in state['people'].values()
             if person.get('job', {}).get('title') == 'cook']
    _move_test_clock_to(state, task['due_at'])
    task['status'] = 'available'

    options = handler['available_actions'](state, head_chef['id'])

    offered_workers = {option['worker_id'] for option in options
                       if option.get('kind') == 'role_task_offer'
                       and option.get('task_id') == task['id']}
    assert offered_workers == {person['id'] for person in cooks}


def test_accepting_supervisor_offer_owns_and_starts_the_task():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8504)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    head_chef = next(person for person in state['people'].values()
                     if person.get('job', {}).get('title') == 'head_chef')
    _move_test_clock_to(state, task['due_at'])
    head_chef['location'] = task['location_id']
    task['status'] = 'available'
    manager_options = handler['available_actions'](state, manager['id'])
    offer_choice = next(option for option in manager_options
                        if option.get('kind') == 'role_task_offer'
                        and option.get('task_id') == task['id']
                        and option.get('worker_id') == head_chef['id'])
    offered, _ = handler['evolve_moment'](
        deepcopy(state), [_decision(manager['id'], manager_options,
                                    offer_choice['id'], state['time'])])
    offer = next(item for item in offered['role_task_offers'].values())
    response_options = handler['available_actions'](offered, head_chef['id'])
    accept = next(option for option in response_options
                  if option.get('kind') == 'role_task_offer_response'
                  and option.get('response') == 'accept')

    resolved, events = handler['evolve_moment'](
        offered, [_decision(head_chef['id'], response_options,
                            accept['id'], offered['time'])])

    assert resolved['role_task_offers'][offer['id']]['status'] == 'started'
    assert resolved['work_tasks'][task['id']]['owner_id'] == head_chef['id']
    assert resolved['people'][head_chef['id']]['activity']['kind'] == 'work_task'
    assert any(event['kind'] == 'role_task_offer_accepted'
               and event['data']['source_event_id'] == offer['event_id'] for event in events)
    assert resolved['work_tasks'][task['id']]['supervisor_id'] == manager['id']


def test_defer_keeps_work_unowned_and_suppresses_reoffer_during_review_delay():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8505)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    head_chef = next(person for person in state['people'].values()
                     if person.get('job', {}).get('title') == 'head_chef')
    _move_test_clock_to(state, task['due_at'])
    task['status'] = 'available'
    manager_options = handler['available_actions'](state, manager['id'])
    offer_choice = next(option for option in manager_options
                        if option.get('kind') == 'role_task_offer'
                        and option.get('task_id') == task['id'])
    offered, _ = handler['evolve_moment'](
        deepcopy(state), [_decision(manager['id'], manager_options,
                                    offer_choice['id'], state['time'])])
    offer = next(item for item in offered['role_task_offers'].values())
    response_options = handler['available_actions'](offered, head_chef['id'])
    defer = next(option for option in response_options
                 if option.get('kind') == 'role_task_offer_response'
                 and option.get('response') == 'defer')

    deferred, _ = handler['evolve_moment'](
        offered, [_decision(head_chef['id'], response_options,
                            defer['id'], offered['time'])])

    assert deferred['role_task_offers'][offer['id']]['status'] == 'deferred'
    assert deferred['work_tasks'][task['id']]['owner_id'] is None
    assert deferred['work_tasks'][task['id']]['status'] == 'available'
    manager_options = handler['available_actions'](deferred, manager['id'])
    assert not any(option.get('kind') == 'role_task_offer'
                   and option.get('task_id') == task['id']
                   and option.get('worker_id') == head_chef['id'] for option in manager_options)


def test_offer_expires_if_reporting_eligibility_changes_before_acceptance():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8506)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    head_chef = next(person for person in state['people'].values()
                     if person.get('job', {}).get('title') == 'head_chef')
    _move_test_clock_to(state, task['due_at'])
    task['status'] = 'available'
    options = handler['available_actions'](state, manager['id'])
    choice = next(option for option in options if option.get('kind') == 'role_task_offer'
                  and option.get('task_id') == task['id']
                  and option.get('worker_id') == head_chef['id'])
    offered, _ = handler['evolve_moment'](
        deepcopy(state), [_decision(manager['id'], options, choice['id'], state['time'])])
    offer = next(item for item in offered['role_task_offers'].values())
    offered['people'][head_chef['id']]['job']['supervisor_id'] = 'person_999'
    expired, events = handler['evolve_moment'](offered, [])

    assert expired['role_task_offers'][offer['id']]['status'] == 'expired'
    assert expired['work_tasks'][task['id']]['owner_id'] is None
    assert any(event['kind'] == 'role_task_offer_expired'
               and event['data']['reason'] == 'worker_or_reporting_eligibility_changed'
               for event in events)


def test_remote_acceptance_reserves_work_until_arrival_then_starts_it():
    from simulation.domain.v14.simulation import complete_approach_v14
    from simulation.domain.v18_tasks import complete_role_duty

    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8507)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    head_chef = next(person for person in state['people'].values()
                     if person.get('job', {}).get('title') == 'head_chef')
    _move_test_clock_to(state, task['due_at'])
    task['status'] = 'available'
    manager_options = handler['available_actions'](state, manager['id'])
    create_offer = next(option for option in manager_options
                        if option.get('kind') == 'role_task_offer'
                        and option.get('task_id') == task['id']
                        and option.get('worker_id') == head_chef['id'])
    offered, _ = handler['evolve_moment'](
        deepcopy(state), [_decision(manager['id'], manager_options,
                                    create_offer['id'], state['time'])])
    offer = next(item for item in offered['role_task_offers'].values())
    head_chef = offered['people'][head_chef['id']]
    head_chef['location'] = 'lobby'
    response_options = handler['available_actions'](offered, head_chef['id'])
    accept = next(option for option in response_options
                  if option.get('kind') == 'role_task_offer_response'
                  and option.get('response') == 'accept')

    travelling, travel_events = handler['evolve_moment'](
        offered, [_decision(head_chef['id'], response_options,
                            accept['id'], offered['time'])])

    worker = travelling['people'][head_chef['id']]
    assert worker['activity']['kind'] == 'travel'
    assert worker['approach']['kind'] == 'role_task_travel'
    assert travelling['work_tasks'][task['id']]['status'] == 'offered'
    assert travelling['work_tasks'][task['id']]['assignee_id'] == worker['id']
    assert travelling['work_tasks'][task['id']]['owner_id'] is None
    assert any(event['kind'] == 'travel_started' for event in travel_events)

    worker['location'] = task['location_id']
    worker['activity'] = None
    travelling['time'] += 60
    travelling, arrived_events = complete_approach_v14(
        travelling, worker['id'], complete_role_duty_fn=complete_role_duty)

    assert travelling['work_tasks'][task['id']]['owner_id'] == worker['id']
    assert travelling['role_task_offers'][offer['id']]['status'] == 'started'
    assert any(event['kind'] == 'work_task_started'
               and event['data']['task_id'] == task['id'] for event in arrived_events)


def test_saved_offer_and_acceptance_choices_replay_identically():
    def replay():
        state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8508)
        handler = functions_for_version(CURRENT_SIMULATION_VERSION)
        task = next(item for item in state['work_tasks'].values()
                    if item.get('type') == 'meal_preparation')
        manager = next(person for person in state['people'].values()
                       if person['role'] == 'manager')
        head_chef = next(person for person in state['people'].values()
                         if person.get('job', {}).get('title') == 'head_chef')
        _move_test_clock_to(state, task['due_at'])
        task['status'] = 'available'
        options = handler['available_actions'](state, manager['id'])
        choice = next(option for option in options if option.get('kind') == 'role_task_offer'
                      and option.get('task_id') == task['id']
                      and option.get('worker_id') == head_chef['id'])
        state, first_events = handler['evolve_moment'](
            state, [_decision(manager['id'], options, choice['id'], state['time'])])
        options = handler['available_actions'](state, head_chef['id'])
        choice = next(option for option in options
                      if option.get('kind') == 'role_task_offer_response'
                      and option.get('response') == 'accept')
        state, response_events = handler['evolve_moment'](
            state, [_decision(head_chef['id'], options, choice['id'], state['time'])])
        return state, first_events + response_events

    first_state, first_events = replay()
    second_state, second_events = replay()

    assert first_state == second_state
    assert first_events == second_events


def test_accepted_remote_offer_expires_if_reporting_eligibility_changes_before_arrival():
    from simulation.domain.v14.simulation import complete_approach_v14
    from simulation.domain.v18_tasks import complete_role_duty

    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8509)
    task = next(item for item in state['work_tasks'].values()
                if item.get('type') == 'meal_preparation')
    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    head_chef = next(person for person in state['people'].values()
                     if person.get('job', {}).get('title') == 'head_chef')
    task.update({'status': 'offered', 'assignee_id': head_chef['id'],
                 'offer_id': 'offer-accepted', 'due_at': 0})
    state['role_task_offers']['offer-accepted'] = {
        'id': 'offer-accepted', 'task_id': task['id'],
        'supervisor_id': manager['id'], 'worker_id': head_chef['id'],
        'status': 'accepted', 'event_id': 'offer-event'}
    head_chef['location'] = task['location_id']
    head_chef['job']['supervisor_id'] = 'person_999'
    head_chef['approach'] = {'id': 'travel-to-duty', 'kind': 'role_task_travel',
                             'task_id': task['id'], 'offer_id': 'offer-accepted',
                             'target': task['location_id']}

    state, events = complete_approach_v14(
        state, head_chef['id'], complete_role_duty_fn=complete_role_duty)

    assert state['role_task_offers']['offer-accepted']['status'] == 'expired'
    assert state['work_tasks'][task['id']]['status'] == 'available'
    assert state['work_tasks'][task['id']]['owner_id'] is None
    assert events[0]['data']['reason'] == 'worker_or_reporting_eligibility_changed'
    assert state['people'][head_chef['id']].get('approach') is None
