from simulation.domain.versions import scenario_for_version
from simulation.domain.v17_bootstrap import _advance_needs
from simulation.domain.v17_bootstrap import (_wetness_for_arrival,
                                             generate_bootstrap_scenario)


def test_v17_bootstrap_has_causal_history_and_shelters_everyone_at_1800():
    state = scenario_for_version(17, 104)

    assert state['version'] == 17
    assert state['time'] == 0
    assert state['configuration']['start_time_seconds'] == 18 * 60 * 60
    assert state['bootstrap']['start_time'] == 0
    assert state['bootstrap']['handoff_time'] == 18 * 60 * 60
    assert len(state['bootstrap']['events']) > 100
    assert all(event['provenance'] == 'bootstrap' for event in state['bootstrap']['events'])
    assert all(person['location'] in state['locations'] for person in state['people'].values())
    assert all(person.get('intention') is None for person in state['people'].values())
    assert all(person.get('history') for person in state['people'].values())
    assert len(state['bootstrap']['baseline']) == 100
    assert state['configuration']['children_enabled'] is False
    assert all(person.get('age', 18) >= 18 for person in state['people'].values())
    for person in state['people'].values():
        assert person.get('family_role') not in ('child', 'guardian')
        assert not person.get('guardians')
        assert not person.get('dependents')
        assert all(relationship.get('care_role') is None
                   for relationship in person['relationships'])
        baseline = state['bootstrap']['baseline'][person['id']]
        assert baseline['activity'] == {'kind': 'sleep', 'started_before_midnight': True}
        assert any(item.get('provenance') == 'generated_baseline'
                   and item.get('kind') == 'sleep_in_progress_at_midnight'
                   for item in person['history'])


def test_v17_bootstrap_is_seeded_without_shifted_infection_deadline():
    first = scenario_for_version(17, 104)
    replay = scenario_for_version(17, 104)

    assert first == replay
    infected = [person for person in first['people'].values()
                if person['infection']['status'] == 'bitten']
    assert len(infected) == 1
    assert 4 * 3600 <= infected[0]['infection']['turn_at'] <= 30 * 3600


def test_need_progress_is_invariant_to_boundary_partition():
    baseline = {'needs': {'hunger': 0, 'thirst': 0, 'fatigue': 0, 'recreation': 0},
                'bootstrap_need_remainders': {}}
    split = {'needs': dict(baseline['needs']), 'bootstrap_need_remainders': {}}

    _advance_needs(baseline, 1800)
    _advance_needs(split, 900)
    _advance_needs(split, 900)

    assert baseline['needs'] == split['needs'] == {
        'hunger': 30, 'thirst': 17, 'fatigue': 2, 'recreation': 1}
    assert baseline['bootstrap_need_remainders'] == split['bootstrap_need_remainders']


def test_configured_lunch_time_changes_the_same_persons_hunger_progression():
    baseline = generate_bootstrap_scenario(104)
    later = generate_bootstrap_scenario(104, lunch_hours=(14,))
    events = {event['id']: event for event in baseline['bootstrap']['events']}
    person_id = next(person_id for person_id, person in baseline['people'].items()
                     if person['role'] == 'guest'
                     and any(item['kind'] == 'meal_eaten'
                             and events[item['event_id']]['data'].get('meal') == 'lunch'
                             and item['time'] < 14 * 3600 for item in person['history']))
    baseline_lunch = next(item for item in baseline['people'][person_id]['history']
                          if item['kind'] == 'meal_eaten'
                          and events[item['event_id']]['data'].get('meal') == 'lunch')
    later_lunch = next(item for item in later['people'][person_id]['history']
                       if item['kind'] == 'meal_eaten'
                       and 'lunch' in item['description'])

    assert later_lunch['time'] == 14 * 3600
    assert baseline_lunch['time'] < later_lunch['time']
    assert (later_lunch['needs_at_start']['hunger']
            > baseline_lunch['needs_at_start']['hunger'])


def test_storm_arrival_boundaries_use_the_day_clock_then_the_live_clock():
    assert _wetness_for_arrival(16 * 3600 - 1) is None
    assert _wetness_for_arrival(16 * 3600) == {
        'started_at': 16 * 3600, 'dried_at': 16 * 3600 + 1800, 'clear_at': None}
    assert _wetness_for_arrival(17 * 3600 + 30 * 60) == {
        'started_at': 17 * 3600 + 30 * 60, 'dried_at': 18 * 3600, 'clear_at': None}
    assert _wetness_for_arrival(18 * 3600 - 1) == {
        'started_at': 18 * 3600 - 1, 'dried_at': None, 'clear_at': 1799}
    assert _wetness_for_arrival(18 * 3600) == {
        'started_at': 18 * 3600, 'dried_at': None, 'clear_at': 1800}


def test_shared_meal_is_one_event_linked_from_each_participant_history():
    state = scenario_for_version(17, 104)
    meal = next(event for event in state['bootstrap']['events']
                if event['kind'] == 'meal_eaten' and event['data']['meal'] == 'breakfast')

    assert len(meal['participants']) > 1
    for person_id in meal['participants']:
        assert any(item['event_id'] == meal['id'] for item in state['people'][person_id]['history'])


def test_shared_meal_history_records_each_persons_actual_need_effect():
    state = scenario_for_version(17, 104)
    events = {event['id']: event for event in state['bootstrap']['events']}
    meals = [event for event in events.values() if event['kind'] == 'meal_completed']

    for event in meals:
        for person_id in event['participants']:
            history = next(item for item in state['people'][person_id]['history']
                           if item['event_id'] == event['id'])
            assert history['effects_applied']['hunger'] <= 0
            assert history['effects_applied']['thirst'] <= 0


def test_routine_timeline_never_eats_before_waking_or_leaves_before_lunch():
    state = scenario_for_version(17, 104)
    events = {event['id']: event for event in state['bootstrap']['events']}

    for person in state['people'].values():
        history = person['history']
        sleep = next(item for item in history if item['kind'] == 'sleep_completed')
        breakfast = next((item for item in history
                          if item['kind'] == 'meal_eaten'
                          and events[item['event_id']]['data']['meal'] == 'breakfast'), None)
        lunch = next(item for item in history
                     if item['kind'] == 'meal_eaten'
                     and events[item['event_id']]['data']['meal'] == 'lunch')
        departure = next((item for item in history if item['kind'] == 'left_hotel_for_day_out'), None)

        assert sleep['time'] < lunch['time']
        assert breakfast is None or sleep['time'] <= breakfast['time'] < lunch['time']
        assert departure is None or departure['time'] > lunch['time']
        assert all(value >= 0 for value in person['needs'].values())


def test_meal_routines_record_timed_routes_to_the_restaurant():
    state = scenario_for_version(17, 104)
    travel_events = [event for event in state['bootstrap']['events']
                     if event['kind'] == 'bootstrap_travel'
                     and event['data']['destination'] == 'restaurant']

    assert travel_events
    for event in travel_events:
        details = event['data']
        assert details['arrived_at'] == event['time']
        assert details['arrived_at'] - details['departed_at'] == details['duration_seconds']
        assert details['route'][-1] == 'restaurant'


def test_wet_condition_clears_at_its_scheduled_live_time_without_a_decision():
    from copy import deepcopy
    from simulation.domain.v14.simulation import advance_v14
    from simulation.domain.randomness import restore

    state = scenario_for_version(17, 104)
    person = next(person for person in state['people'].values()
                  if any(condition.get('kind') == 'wet'
                         for condition in person.get('conditions', [])))
    condition = next(item for item in person['conditions'] if item['kind'] == 'wet')
    clear_at = condition['clear_at']
    assert any(event['kind'] == 'condition_clear'
               and event['subject'] == person['id']
               and event['time'] == clear_at for event in state['schedule'])
    state = deepcopy(state)
    for item in state['people'].values():
        item['next_decision_at'] = clear_at + 1
        item['decision_reasons'] = []
        item['pending_observations'] = []

    advanced, events = advance_v14(state, clear_at, restore(state['random_state']))

    assert not any(item['kind'] == 'wet'
                   for item in advanced['people'][person['id']]['conditions'])
    assert any(event['kind'] == 'condition_cleared'
               and event['actors'] == [person['id']] for event in events)


def test_people_spend_lead_up_time_on_a_need_effective_rest_or_recreation_activity():
    state = scenario_for_version(17, 104)
    activities = [event for event in state['bootstrap']['events']
                  if event['kind'] in ('bootstrap_rest_completed',
                                       'bootstrap_recreation_completed')]

    assert activities
    for event in activities:
        assert event['data']['need_after'] < event['data']['need_before']
        person = state['people'][event['participants'][0]]
        assert any(item['event_id'] == event['id'] for item in person['history'])


def test_hide_is_not_offered_without_personally_perceived_danger():
    from simulation.domain.versions import functions_for_version

    state = scenario_for_version(17, 12)
    person = next(person for person in state['people'].values()
                  if person['infection']['status'] != 'bitten')
    domain = functions_for_version(17)

    assert 'hide' not in {option['id'] for option in domain['available_actions'](state, person['id'])}


def test_storm_wetness_has_a_causal_source_and_drifts_off_after_indoor_drying():
    state = scenario_for_version(17, 104)
    events = {event['id']: event for event in state['bootstrap']['events']}

    for person in state['people'].values():
        wet = [condition for condition in person.get('conditions', [])
               if condition.get('kind') == 'wet']
        arrival = next((item for item in person['history']
                        if item.get('kind') == 'person_arrived_wet'), None)
        if wet:
            assert arrival is not None
            assert wet[0]['started_at'] == arrival['time'] > 17 * 3600 + 30 * 60
            assert wet[0]['source_event_id'] in events
        elif arrival and arrival['time'] <= 17 * 3600 + 30 * 60:
            assert any(item.get('kind') == 'dried_off_indoors'
                       and item['time'] - arrival['time'] == 30 * 60
                       for item in person['history'])


def test_road_closure_briefing_stays_with_staff_who_were_given_the_source():
    from simulation.domain.versions import functions_for_version

    state = scenario_for_version(17, 104)
    briefed = [person for person in state['people'].values()
               if any(item.get('topic') == 'road' for item in person.get('knowledge', []))]
    guest = next(person for person in state['people'].values()
                 if person['role'] == 'guest' and person['infection']['status'] != 'bitten')
    domain = functions_for_version(17)
    context = domain['perceive'](state, guest['id'])

    assert briefed
    assert all(person['role'] in ('manager', 'receptionist') for person in briefed)
    assert all(item['source'] == 'storm_closure_briefing'
               for person in briefed for item in person['knowledge']
               if item.get('topic') == 'road')
    assert not any(item.get('topic') == 'road' for item in guest.get('knowledge', []))
    assert 'The road is closed because of the storm.' not in str(context)


def test_staff_handoff_respects_future_shifts_and_places_workers_by_role():
    state = scenario_for_version(17, 104)
    duty_locations = {
        'manager': 'reception', 'receptionist': 'reception', 'kitchen': 'kitchen',
        'restaurant': 'restaurant', 'housekeeping': 'corridor_1',
        'maintenance': 'service', 'security': 'lobby', 'first_aid': 'lobby',
    }

    for person in state['people'].values():
        if person['role'] == 'guest':
            continue
        if person['shift']['status'] == 'on_shift':
            assert person['location'] == duty_locations[person['role']]
            assert person['shift']['started_at'] < 0
        elif person['shift']['status'] == 'scheduled':
            assert person['location'] == 'staff'
            assert person['next_shift_at'] > 0
            assert person['shift']['started_at'] == person['next_shift_at']
        else:
            assert person['shift']['started_at'] < 0
    assert all(event['time'] <= state['bootstrap']['handoff_time']
               for event in state['bootstrap']['events'])


def test_late_guests_arrive_and_check_in_before_the_storm_handoff():
    state = scenario_for_version(17, 104)
    arrivals = [event for event in state['bootstrap']['events']
                if event['kind'] == 'guest_checked_in']

    assert arrivals
    for event in arrivals:
        person = state['people'][event['participants'][0]]
        assert event['time'] < 16 * 60 * 60
        assert event['data']['room_id'] == person['bedroom']
        assert person['check_in_status'] == 'checked_in'
        assert person['checked_in_at'] == event['time']


def test_late_arrival_baseline_does_not_claim_guest_was_already_at_the_hotel():
    state = scenario_for_version(17, 104)
    arrival = next(event for event in state['bootstrap']['events']
                   if event['kind'] == 'guest_arrived_at_hotel')
    person = state['people'][arrival['participants'][0]]
    baseline = next(item for item in person['history']
                    if item['kind'] == 'sleep_in_progress_at_midnight')

    assert baseline['location'] == 'off_grid'
    assert 'away from the hotel' in baseline['description']
    assert 'at the hotel' not in baseline['description']


def test_food_intention_eligibility_tracks_hunger_and_wetness_reaches_jev():
    from simulation.domain.versions import functions_for_version

    state = scenario_for_version(17, 104)
    domain = functions_for_version(17)
    person = next(person for person in state['people'].values()
                  if person['role'] == 'guest' and person['infection']['status'] != 'bitten')
    person['needs']['hunger'] = 149
    low = {option['id'] for option in domain['available_actions'](state, person['id'])}
    person['needs']['hunger'] = 150
    high = {option['id'] for option in domain['available_actions'](state, person['id'])}
    meal_choice = 'intention_activity:food_water:restaurant_meal'
    assert meal_choice not in low
    assert meal_choice in high

    person['conditions'] = [{'kind': 'wet', 'started_at': 17 * 3600,
                             'source_event_id': 'bootstrap-wet', 'provenance': 'bootstrap',
                             'clock_domain': 'day_one_seconds_before_live_start'}]
    context = domain['perceive'](state, person['id'])
    assert context['person']['conditions'] == [{
        'kind': 'wet', 'started_at': 17 * 3600,
        'clock_domain': 'day_one_seconds_before_live_start'}]
    contract = context['decision_contract']
    assert contract['id'] == 'hotel-person-state-v17'
    assert contract['fields']['person.conditions.wet']['effect'] == (
        'increases physical discomfort without creating a separate need or forcing an action')
    assert context['clock']['elapsed_seconds'] == 0
    assert context['clock']['bootstrap_time_seconds'] == 18 * 60 * 60
    bootstrap_history = [item for item in context['history']
                         if item.get('provenance') == 'bootstrap']
    assert bootstrap_history
    assert all(item['clock_domain'] == 'day_one_seconds_before_live_start'
               for item in bootstrap_history)


def test_rest_intention_and_activity_choice_tracks_fatigue_threshold():
    from simulation.domain.versions import functions_for_version

    state = scenario_for_version(17, 104)
    person = next(person for person in state['people'].values()
                  if person['role'] == 'guest' and person['infection']['status'] != 'bitten')
    person['location'] = person['bedroom']
    person['needs']['fatigue'] = 19
    domain = functions_for_version(17)
    low = domain['available_actions'](state, person['id'])

    person['needs']['fatigue'] = 20
    high = domain['available_actions'](state, person['id'])

    assert not any(option.get('intention_kind') == 'rest' for option in low)
    assert any(option['id'] == f"intention_activity:rest:{person['bedroom']}_rest"
               for option in high)


def test_jev_receives_combined_intention_and_activity_choices():
    from simulation.domain.versions import functions_for_version

    state = scenario_for_version(17, 22)
    person = next(person for person in state['people'].values()
                  if person['role'] == 'guest' and person['infection']['status'] != 'bitten')
    person['location'] = 'restaurant'
    person['needs']['hunger'] = 300
    domain = functions_for_version(17)

    options = domain['available_actions'](state, person['id'])
    combined = next(option for option in options
                    if option.get('kind') == 'intention_activity'
                    and option.get('intention_kind') == 'food_water'
                    and option.get('offering_id') == 'restaurant_meal')
    assert combined['activity_option_id'] == 'offering:use:restaurant_meal'


def test_combined_food_choice_starts_intention_and_activity_from_one_answer():
    from types import SimpleNamespace
    from simulation.domain.versions import functions_for_version

    state = scenario_for_version(17, 22)
    person = next(person for person in state['people'].values()
                  if person['role'] == 'guest' and person['infection']['status'] != 'bitten')
    person['location'] = 'restaurant'
    person['needs']['hunger'] = 300
    person_id = person['id']
    domain = functions_for_version(17)
    request = next(item for item in domain['prepare_decisions'](state)
                   if item['person_id'] == person_id)
    choice = next(option for option in request['options']
                  if option.get('kind') == 'intention_activity'
                  and option.get('intention_kind') == 'food_water'
                  and option.get('offering_id') == 'restaurant_meal')
    decision = SimpleNamespace(
        request_id=f"0:{person_id}", request={**request, 'request_id': f"0:{person_id}"},
        answer={'request_id': f"0:{person_id}", 'option_id': choice['id']})

    resolved, events = domain['evolve_moment'](state, [decision])

    assert resolved['people'][person_id]['intention']['kind'] == 'food_water'
    assert resolved['people'][person_id]['activity']['kind'] == 'offering'
    assert resolved['people'][person_id]['activity']['offering_id'] == 'restaurant_meal'
    assert any(event.get('data', {}).get('decision_option_id') == choice['id'] for event in events)
