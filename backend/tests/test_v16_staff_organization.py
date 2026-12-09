from simulation.domain.versions import (CURRENT_SIMULATION_VERSION, functions_for_version,
                                        scenario_for_version)


def test_current_scenario_adds_deterministic_staff_jobs_without_changing_people_or_families():
    previous = scenario_for_version(15, 8301)
    current = scenario_for_version(CURRENT_SIMULATION_VERSION, 8301)

    assert current['version'] == CURRENT_SIMULATION_VERSION
    assert current['people'].keys() == previous['people'].keys()
    repeat = scenario_for_version(CURRENT_SIMULATION_VERSION, 8301)
    for person_id, old in previous['people'].items():
        person = current['people'][person_id]
        assert {key: value for key, value in person.items() if key != 'job'} == old
        assert person.get('job') == repeat['people'][person_id].get('job')

    staff = [person for person in current['people'].values() if person['role'] != 'guest']
    kitchen = sorted(person['id'] for person in staff if person['role'] == 'kitchen')
    manager = next(person['id'] for person in staff if person['role'] == 'manager')
    assert len(current['people']) == 100
    assert [person['job']['title'] for person in (current['people'][person_id] for person_id in kitchen)] == [
        'head_chef', 'cook', 'cook', 'cook']
    assert current['people'][kitchen[0]]['job']['supervisor_id'] == manager
    assert all(current['people'][person_id]['job']['supervisor_id'] == kitchen[0]
               for person_id in kitchen[1:])
    assert all(isinstance(person.get('job'), dict) for person in staff)


def test_jev_context_shows_person_job_and_only_direct_report_identity():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8302)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    kitchen = sorted(person['id'] for person in state['people'].values()
                     if person['role'] == 'kitchen')
    head_chef = state['people'][kitchen[0]]

    context = handler['perceive'](state, head_chef['id'])

    assert context['person']['job'] == head_chef['job']
    assert context['supervisor'] == {
        'person_id': head_chef['job']['supervisor_id'],
        'name': state['people'][head_chef['job']['supervisor_id']]['name'],
        'job_title': 'hotel_manager'}
    assert context['direct_reports'] == [
        {'person_id': person_id,
         'name': state['people'][person_id]['name'],
         'role': state['people'][person_id]['role'],
         'job_title': 'cook'}
        for person_id in kitchen[1:]
    ]
    assert all(not {'location', 'needs', 'health', 'activity', 'knowledge'} & set(report)
               for report in context['direct_reports'])
    assert context['decision_contract']['fields']['direct_reports']['effect'] == (
        'Identifies direct reports only; does not reveal current state or availability.')

    manager = next(person for person in state['people'].values() if person['role'] == 'manager')
    manager_context = handler['perceive'](state, manager['id'])
    assert manager_context['direct_reports'] == [{
        'person_id': head_chef['id'], 'name': head_chef['name'], 'role': 'kitchen',
        'job_title': 'head_chef'}]


def test_current_request_and_contract_share_current_rules_version_and_job_context():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 8303)
    handler = functions_for_version(CURRENT_SIMULATION_VERSION)
    person_id = next(person['id'] for person in state['people'].values()
                     if person['role'] == 'kitchen')
    requests = handler['prepare_decisions'](state, person_ids=[person_id])

    assert len(requests) == 1
    request = requests[0]
    assert request['simulation_version'] == CURRENT_SIMULATION_VERSION
    assert request['context']['decision_contract']['simulation_version'] == CURRENT_SIMULATION_VERSION
    assert request['context']['person']['job'] == state['people'][person_id]['job']
