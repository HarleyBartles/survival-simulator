from copy import deepcopy
from random import Random

from simulation.domain.actions import available_actions, resolve_actions
from simulation.domain.perception import perceive
from simulation.domain.rules import advance_world
from simulation.domain.scenario import generate_scenario
from simulation.domain.senses import perceived_signals
from simulation.domain.randomness import restore


def test_person_cannot_see_another_rooms_private_infection_or_turn_time():
    state = generate_scenario(17)
    state['people']['person_3']['location'] = 'bedroom_2'
    context = perceive(state, 'person_3')
    assert all(p['id'] != 'person_1' for p in context['people_here'])
    assert 'turn_at' not in str(context)
    assert 'bitten' not in str(context)


def test_nearby_attacker_is_described_by_observable_behaviour_not_infection_state():
    state = generate_scenario(17)
    turn_time = state['people']['person_1']['infection']['turn_at']
    turned, _ = advance_world(state, turn_time, Random(1))
    seen = next(person for person in perceive(turned, 'person_2')['people_here'] if person['id'] == 'person_1')
    assert seen['behaviour'] == 'violent and unresponsive'
    assert 'turned' not in seen and 'infection' not in seen


def test_person_perceives_local_power_loss_without_private_generator_details():
    state = generate_scenario(17)
    assert perceive(state, 'person_2')['location']['light'] > 0
    state['resources']['power'] = False
    context = perceive(state, 'person_2')
    assert context['location']['light'] == 0
    assert 'fuel_seconds' not in str(context)


def test_power_loss_is_observed_in_guest_rooms_not_only_the_generator_room():
    state = generate_scenario(17)
    state['scheduled_events'] = [event for event in state['scheduled_events'] if event['kind'] == 'power_lost']
    after, events = advance_world(state, 72 * 3600, Random(1))
    power_event = next(event for event in events if event['kind'] == 'power_lost')
    assert any(item['event_id'] == power_event['id'] for item in after['people']['person_2']['history'])


def test_companion_can_open_locked_bedroom_door_from_inside_and_leave():
    state = generate_scenario(17)
    before = deepcopy(state)
    options = available_actions(state, 'person_2')
    move = next(option for option in options if option['id'] == 'move:corridor_1')
    result, events = resolve_actions(state, [{'person_id': 'person_2', 'option_id': move['id']}], Random(1))
    assert result['people']['person_2']['location'] == 'corridor_1'
    assert result['doors']['door_1']['open'] is True
    assert [(event['kind'], event['actors']) for event in events] == [('door_opened', ['person_2']), ('moved', ['person_2'])]
    assert state == before


def test_locked_door_prevents_entry_without_a_key():
    state = generate_scenario(17)
    state['people']['person_3']['location'] = 'corridor_1'
    result, events = resolve_actions(state, [{'person_id': 'person_3', 'option_id': 'move:bedroom_1'}], Random(1))
    assert result['people']['person_3']['location'] == 'corridor_1'
    assert events[-1]['kind'] == 'movement_blocked'


def test_guest_can_reenter_own_locked_room_using_their_key():
    state = generate_scenario(17)
    person = state['people']['person_2']
    person['location'] = 'corridor_1'
    after, events = resolve_actions(state, [{'person_id': 'person_2', 'option_id': 'move:bedroom_1'}], Random(1))
    assert after['people']['person_2']['location'] == 'bedroom_1'
    assert any(event['kind'] == 'door_opened' for event in events)


def test_housekeeping_can_unlock_guest_rooms_using_master_access():
    state = generate_scenario(17)
    staff = next(person for person in state['people'].values() if person['role'] == 'housekeeping')
    staff['location'] = 'corridor_1'
    after, events = resolve_actions(state, [{'person_id': staff['id'], 'option_id': 'move:bedroom_1'}], Random(1))
    assert after['people'][staff['id']]['location'] == 'bedroom_1'
    assert events[-1]['kind'] == 'moved'


def test_turning_creates_a_reaction_boundary_before_attack():
    state = generate_scenario(17)
    turn_time = state['people']['person_1']['infection']['turn_at']
    result, events = advance_world(state, turn_time, Random(1))
    assert result['people']['person_1']['infection']['status'] == 'turned'
    assert result['people']['person_2']['infection']['status'] == 'uninfected'
    assert events[-1]['kind'] == 'turned'
    assert result['time'] == turn_time
    assert any(item['kind'] == 'zombie_attack' and item['time'] > turn_time
               for item in result['scheduled_events'])
    assert any(item['kind'] == 'observed_turning' for item in result['people']['person_2']['knowledge'])


def test_witness_can_share_the_observed_turning_with_a_new_person():
    state = generate_scenario(17)
    turn_time = state['people']['person_1']['infection']['turn_at']
    turned, _ = advance_world(state, turn_time, Random(1))
    turned['people']['person_3']['location'] = 'bedroom_1'
    actions = available_actions(turned, 'person_2')
    assert any(item['id'] == 'share:person_3:0' for item in actions)
    shared, _ = resolve_actions(turned, [{'person_id': 'person_2', 'option_id': 'share:person_3:0'}], Random(1))
    assert shared['people']['person_3']['knowledge'][-1]['source'] == 'person_2'
    assert 'person_1' in shared['people']['person_3']['knowledge'][-1]['claim']


def test_companion_who_flees_before_attack_is_not_bitten_through_closed_door():
    state = generate_scenario(17)
    turn_time = state['people']['person_1']['infection']['turn_at']
    turned, _ = advance_world(state, turn_time, Random(1))
    fled, _ = resolve_actions(turned, [{'person_id': 'person_2', 'option_id': 'move:corridor_1'}], Random(1))
    fled['doors']['door_1']['open'] = False
    after, events = advance_world(fled, turn_time + 30, Random(1))
    assert after['people']['person_2']['infection']['status'] == 'uninfected'
    assert not any(event['kind'] == 'bitten' for event in events)


def test_hiding_prevents_detection_until_the_person_moves():
    state = generate_scenario(17)
    turn_time = state['people']['person_1']['infection']['turn_at']
    turned, _ = advance_world(state, turn_time, Random(1))
    hidden, _ = resolve_actions(turned, [{'person_id': 'person_2', 'option_id': 'hide'}], Random(1))
    assert hidden['people']['person_2']['hidden'] is True
    after, events = advance_world(hidden, turn_time + 30, Random(1))
    assert after['people']['person_2']['infection']['status'] == 'uninfected'
    assert not any(event['kind'] == 'bitten' for event in events)
    moved, _ = resolve_actions(after, [{'person_id': 'person_2', 'option_id': 'move:corridor_1'}], Random(1))
    assert moved['people']['person_2']['hidden'] is False


def test_hidden_person_is_not_visible_to_someone_else_in_the_room():
    state = generate_scenario(17)
    state['people']['person_2']['hidden'] = True
    assert all(person['id'] != 'person_2' for person in perceive(state, 'person_1')['people_here'])


def test_zombie_bites_companion_in_same_room_and_schedules_turning():
    state = generate_scenario(17)
    turn_time = state['people']['person_1']['infection']['turn_at']
    turned, _ = advance_world(state, turn_time, Random(1))
    after, events = advance_world(turned, turn_time + 30, Random(1))
    assert after['people']['person_2']['infection']['status'] == 'bitten'
    assert after['people']['person_2']['health'] == 'injured'
    assert any(event['kind'] == 'bitten' and event['actors'] == ['person_1', 'person_2'] for event in events)
    assert any(item['kind'] == 'turn' and item['person_id'] == 'person_2'
               and turn_time + 30 + 14400 <= item['time'] <= turn_time + 30 + 108000
               for item in after['scheduled_events'])


def test_zombie_does_not_bite_a_dead_person():
    state = generate_scenario(17)
    state['people']['person_2']['health'] = 'dead'
    turn_time = state['people']['person_1']['infection']['turn_at']
    turned, _ = advance_world(state, turn_time, Random(1))
    after, events = advance_world(turned, turn_time + 30, Random(1))
    assert after['people']['person_2']['infection']['status'] == 'uninfected'
    assert not any(event['kind'] == 'bitten' for event in events)


def test_closed_door_attenuates_noise_but_an_open_door_does_not():
    state = generate_scenario(17)
    state['locations']['bedroom_1']['noise'] = 10
    closed = perceived_signals(state, 'corridor_1')['bedroom_1']['sound']
    state['doors']['door_1']['open'] = True
    opened = perceived_signals(state, 'corridor_1')['bedroom_1']['sound']
    assert closed < opened
    assert opened > 0


def test_zombie_follows_detectable_sound_through_open_door():
    state = generate_scenario(17)
    state['people']['person_2']['location'] = 'bedroom_2'
    state['doors']['door_1']['open'] = True
    state['locations']['corridor_1']['noise'] = 20
    turn_time = state['people']['person_1']['infection']['turn_at']
    turned, _ = advance_world(state, turn_time, Random(1))
    moved, events = advance_world(turned, turn_time + 30, Random(1))
    assert moved['people']['person_1']['location'] == 'corridor_1'
    assert any(event['kind'] == 'zombie_moved' for event in events)
    assert any(item['kind'] == 'zombie_attack' and item['time'] > moved['time'] for item in moved['scheduled_events'])


def test_zombie_cannot_open_a_closed_door_towards_sound():
    state = generate_scenario(17)
    state['people']['person_2']['location'] = 'bedroom_2'
    state['locations']['corridor_1']['noise'] = 20
    turn_time = state['people']['person_1']['infection']['turn_at']
    turned, _ = advance_world(state, turn_time, Random(1))
    after, events = advance_world(turned, turn_time + 30, Random(1))
    assert after['people']['person_1']['location'] == 'bedroom_1'
    assert not any(event['kind'] == 'zombie_moved' for event in events)


def test_zombie_stops_acting_after_configured_lifetime():
    state = generate_scenario(17)
    state['configuration']['zombie_active_seconds'] = 60
    state['people']['person_2']['location'] = 'bedroom_2'
    turn_time = state['people']['person_1']['infection']['turn_at']
    turned, _ = advance_world(state, turn_time, Random(1))
    after, events = advance_world(turned, turn_time + 60, Random(1))
    # The first scheduled encounter occurs at 30 seconds, before inactivity.
    assert after['time'] == turn_time + 30
    stopped, events = advance_world(after, turn_time + 60, Random(1))
    assert stopped['people']['person_1']['infection']['status'] == 'inactive'
    assert any(event['kind'] == 'zombie_inactive' for event in events)
    assert not any(item.get('person_id') == 'person_1' and item['kind'] == 'zombie_attack'
                   for item in stopped['scheduled_events'])


def test_inactivity_prevents_an_attack_scheduled_for_the_same_instant():
    state = generate_scenario(17)
    state['configuration']['zombie_active_seconds'] = 30
    turn_time = state['people']['person_1']['infection']['turn_at']
    turned, _ = advance_world(state, turn_time, Random(1))
    after, events = advance_world(turned, turn_time + 30, Random(1))
    assert after['people']['person_1']['infection']['status'] == 'inactive'
    assert after['people']['person_2']['infection']['status'] == 'uninfected'
    assert not any(event['kind'] == 'bitten' for event in events)


def test_people_create_audible_noise_and_power_loss_removes_electric_light():
    state = generate_scenario(17)
    # The bedroom's two occupants create noise even without an explicit alarm.
    with_people = perceived_signals(state, 'bedroom_1')['bedroom_1']['sound']
    for person in state['people'].values():
        if person['location'] == 'bedroom_1':
            person['location'] = 'bedroom_2'
    empty = perceived_signals(state, 'bedroom_1')['bedroom_1']['sound']
    assert with_people > empty
    assert perceived_signals(state, 'bedroom_1')['bedroom_1']['light'] > 0
    state['resources']['power'] = False
    assert perceived_signals(state, 'bedroom_1')['bedroom_1']['light'] == 0


def test_zombie_stays_if_local_signal_is_stronger_than_another_room():
    state = generate_scenario(17)
    state['people']['person_2']['location'] = 'bedroom_2'
    state['doors']['door_1']['open'] = True
    state['locations']['bedroom_1']['noise'] = 20
    state['locations']['corridor_1']['noise'] = 4
    turn_time = state['people']['person_1']['infection']['turn_at']
    turned, _ = advance_world(state, turn_time, Random(1))
    after, events = advance_world(turned, turn_time + 30, Random(1))
    assert after['people']['person_1']['location'] == 'bedroom_1'
    assert not any(event['kind'] == 'zombie_moved' for event in events)


def test_locking_door_finishes_before_other_person_can_enter():
    state = generate_scenario(17)
    state['doors']['door_1']['locked'] = False
    state['people']['person_3']['location'] = 'corridor_1'
    answers = [{'person_id': 'person_3', 'option_id': 'move:bedroom_1'},
               {'person_id': 'person_2', 'option_id': 'lock:door_1'}]
    after, events = resolve_actions(state, answers, Random(2))
    assert after['doors']['door_1']['locked']
    assert after['people']['person_3']['location'] == 'corridor_1'
    assert [(event['kind'], event['actors']) for event in events] == [
        ('door_locked', ['person_2']), ('movement_blocked', ['person_3'])]


def test_random_state_is_saved_after_a_bite_for_replay():
    state = generate_scenario(17)
    turn_time = state['people']['person_1']['infection']['turn_at']
    rng = restore(state['random_state'])
    turned, _ = advance_world(state, turn_time, rng)
    after, _ = advance_world(turned, turn_time + 30, rng)
    assert restore(after['random_state']).random() == rng.random()


def test_events_at_same_moment_have_distinct_stable_ids_across_transitions():
    state = generate_scenario(17)
    turn_time = state['people']['person_1']['infection']['turn_at']
    turned, turn_events = advance_world(state, turn_time, Random(1))
    fled, movement_events = resolve_actions(turned, [{'person_id': 'person_2', 'option_id': 'move:corridor_1'}], Random(1))
    ids = [event['id'] for event in turn_events + movement_events]
    assert len(ids) == len(set(ids))
    repeated, repeated_events = resolve_actions(turned, [{'person_id': 'person_2', 'option_id': 'move:corridor_1'}], Random(1))
    assert [event['id'] for event in movement_events] == [event['id'] for event in repeated_events]
    assert fled['event_sequence'] == repeated['event_sequence']


def test_personal_history_records_only_events_the_person_could_observe():
    state = generate_scenario(17)
    state['people']['person_3']['location'] = 'bedroom_2'
    turn_time = state['people']['person_1']['infection']['turn_at']
    result, events = advance_world(state, turn_time, Random(1))
    witnessed = result['people']['person_2']['history']
    assert any(item['event_id'] == events[-1]['id'] for item in witnessed)
    assert not any(item['event_id'] == events[-1]['id'] for item in result['people']['person_3']['history'])


def test_person_can_infer_and_share_a_sound_belief_from_observed_evidence():
    state = generate_scenario(17)
    observer = state['people']['person_2']
    observer['location'] = 'corridor_1'
    state['locations']['corridor_1']['noise'] = 10
    state['doors']['door_1']['open'] = True
    observer['history'].append({'event_id': 'earlier', 'time': 0,
                                'description': 'A violent person moved into the area', 'actors': ['person_1']})
    heard, _ = resolve_actions(state, [{'person_id': 'person_2', 'option_id': 'observe'}], Random(1))
    assert any(item['kind'] == 'heard_noise' for item in heard['people']['person_2']['knowledge'])
    assert any(option['id'] == 'infer:sound' for option in available_actions(heard, 'person_2'))
    inferred, _ = resolve_actions(heard, [{'person_id': 'person_2', 'option_id': 'infer:sound'}], Random(1))
    belief = inferred['people']['person_2']['knowledge'][-1]
    assert belief['source'] == 'inference'
    assert 'sound' in belief['claim'].lower()


def test_person_cannot_infer_sound_rule_without_observed_evidence():
    state = generate_scenario(17)
    assert 'infer:sound' not in [item['id'] for item in available_actions(state, 'person_2')]


def test_person_can_form_light_belief_after_observing_light_and_attacker_movement():
    state = generate_scenario(17)
    observer = state['people']['person_2']
    observer['history'].append({'event_id': 'earlier', 'time': 0,
                                'description': 'A violent person moved into the area', 'actors': ['person_1']})
    observed, _ = resolve_actions(state, [{'person_id': 'person_2', 'option_id': 'observe'}], Random(1))
    assert any(item['kind'] == 'saw_light' for item in observed['people']['person_2']['knowledge'])
    assert any(item['id'] == 'infer:light' for item in available_actions(observed, 'person_2'))
    inferred, _ = resolve_actions(observed, [{'person_id': 'person_2', 'option_id': 'infer:light'}], Random(1))
    assert inferred['people']['person_2']['knowledge'][-1]['source'] == 'inference'
    assert 'light' in inferred['people']['person_2']['knowledge'][-1]['claim'].lower()


def test_private_inference_is_not_written_to_nearby_persons_history():
    state = generate_scenario(17)
    person = state['people']['person_2']
    person['knowledge'].append({'kind': 'heard_noise', 'claim': 'Noise nearby', 'source': 'witnessed', 'time': 0})
    person['history'].append({'event_id': 'earlier', 'time': 0,
                              'description': 'A violent person moved into the area', 'actors': ['person_1']})
    before = deepcopy(state['people']['person_1']['history'])
    after, events = resolve_actions(state, [{'person_id': 'person_2', 'option_id': 'infer:sound'}], Random(1))
    assert events[-1]['kind'] == 'belief_formed'
    assert after['people']['person_1']['history'] == before


def test_share_a_belief_only_with_a_recipient_in_the_same_place():
    state = generate_scenario(17)
    sender = state['people']['person_1']
    sender['knowledge'].append({'kind': 'belief', 'claim': 'They follow noise', 'source': 'inference', 'time': 0})
    options = available_actions(state, sender['id'])
    assert any(option['id'] == 'share:person_2:1' for option in options)
    after, events = resolve_actions(state, [{'person_id': 'person_1', 'option_id': 'share:person_2:1'}], Random(1))
    assert after['people']['person_2']['knowledge'][-1]['claim'] == 'They follow noise'
    assert after['people']['person_2']['knowledge'][-1]['source'] == 'person_1'
    assert after['people']['person_3']['knowledge'] == []
    assert events[-1]['kind'] == 'message_shared'


def test_message_fails_if_recipient_leaves_before_delivery():
    state = generate_scenario(17)
    state['people']['person_1']['knowledge'].append({'kind': 'belief', 'claim': 'Danger', 'source': 'inference', 'time': 0})
    state['people']['person_2']['location'] = 'corridor_1'
    after, events = resolve_actions(state, [{'person_id': 'person_1', 'option_id': 'share:person_2:0'}], Random(1))
    assert after['people']['person_2']['knowledge'] == []
    assert events[-1]['kind'] == 'message_not_delivered'


def test_request_to_follow_informs_recipient_without_forcing_movement():
    state = generate_scenario(17)
    sender, recipient = state['people']['person_1'], state['people']['person_2']
    assert 'request:person_2:follow' in [item['id'] for item in available_actions(state, sender['id'])]
    after, events = resolve_actions(state, [{'person_id': sender['id'], 'option_id': 'request:person_2:follow'}], Random(1))
    assert after['people']['person_2']['location'] == recipient['location']
    assert after['people']['person_2']['knowledge'][-1]['kind'] == 'request'
    assert after['people']['person_2']['knowledge'][-1]['source'] == sender['id']
    assert events[-1]['kind'] == 'message_shared'


def test_person_can_choose_to_follow_companion_through_an_open_exit():
    state = generate_scenario(17)
    options = available_actions(state, 'person_2')
    assert 'follow:person_1' in [item['id'] for item in options]
    answers = [{'person_id': 'person_1', 'option_id': 'move:corridor_1'},
               {'person_id': 'person_2', 'option_id': 'follow:person_1'}]
    after, events = resolve_actions(state, answers, Random(1))
    assert after['people']['person_1']['location'] == 'corridor_1'
    assert after['people']['person_2']['location'] == 'corridor_1'
    assert any(event['kind'] == 'followed' and event['actors'] == ['person_2'] for event in events)


def test_following_companion_into_the_storm_applies_the_same_travel_hazard():
    state = generate_scenario(17)
    state['people']['person_1']['location'] = 'car_park'
    state['people']['person_2']['location'] = 'car_park'
    state['configuration']['storm_travel_injury_percent'] = 100
    answers = [{'person_id': 'person_1', 'option_id': 'move:road'},
               {'person_id': 'person_2', 'option_id': 'follow:person_1'}]
    after, events = resolve_actions(state, answers, Random(1))
    assert after['people']['person_1']['location'] == 'road'
    assert after['people']['person_2']['location'] == 'road'
    assert after['people']['person_1']['health'] == 'injured'
    assert after['people']['person_2']['health'] == 'injured'
    assert sum(event['kind'] == 'storm_injury' for event in events) == 2


def test_road_traveller_can_return_or_cross_the_boundary_and_escape():
    state = generate_scenario(17)
    state['people']['person_3']['location'] = 'road'
    back, _ = resolve_actions(state, [{'person_id': 'person_3', 'option_id': 'move:car_park'}], Random(1))
    assert back['people']['person_3']['location'] == 'car_park'
    assert not back['people']['person_3'].get('escaped', False)
    state['outside']['road_blocked'] = False
    out, events = resolve_actions(state, [{'person_id': 'person_3', 'option_id': 'move:boundary'}], Random(1))
    assert out['people']['person_3']['escaped'] is True
    assert events[-1]['kind'] == 'escaped'
    assert available_actions(out, 'person_3') == []


def test_blocked_road_prevents_escape_until_outside_conditions_change():
    state = generate_scenario(17)
    state['people']['person_3']['location'] = 'road'
    blocked, events = resolve_actions(state, [{'person_id': 'person_3', 'option_id': 'move:boundary'}], Random(1))
    assert blocked['people']['person_3']['location'] == 'road'
    assert blocked['people']['person_3'].get('escaped') is not True
    assert events[-1]['kind'] == 'movement_blocked'
    assert events[-1]['data']['reason'] == 'road_blocked'
    state['outside']['road_blocked'] = False
    escaped, events = resolve_actions(state, [{'person_id': 'person_3', 'option_id': 'move:boundary'}], Random(1))
    assert escaped['people']['person_3']['escaped'] is True
    assert events[-1]['kind'] == 'escaped'


def test_severe_storm_can_injure_a_person_travelling_outside():
    state = generate_scenario(17)
    state['people']['person_3']['location'] = 'lobby'
    state['configuration']['storm_travel_injury_percent'] = 100
    after, events = resolve_actions(state, [{'person_id': 'person_3', 'option_id': 'move:car_park'}], Random(1))
    assert after['people']['person_3']['location'] == 'car_park'
    assert after['people']['person_3']['health'] == 'injured'
    assert any(event['kind'] == 'storm_injury' and event['location'] == 'car_park' for event in events)


def test_escaped_infected_person_is_no_longer_simulated():
    state = generate_scenario(17)
    state['outside']['road_blocked'] = False
    state['people']['person_1']['location'] = 'road'
    turn_time = state['people']['person_1']['infection']['turn_at']
    out, _ = resolve_actions(state, [{'person_id': 'person_1', 'option_id': 'move:boundary'}], Random(1))
    after, events = advance_world(out, turn_time, Random(1))
    assert after['people']['person_1']['infection']['status'] == 'bitten'
    assert not any(event['kind'] == 'turned' for event in events)


def test_competing_for_last_ration_consumes_it_only_once():
    state = generate_scenario(17)
    state['people']['person_3']['location'] = 'restaurant'
    state['people']['person_4']['location'] = 'restaurant'
    for pid in ('person_3', 'person_4'):
        state['people'][pid]['needs']['hunger'] = 100
    state['resources']['food'] = 1
    after, events = resolve_actions(state, [{'person_id': 'person_3', 'option_id': 'eat'},
                                           {'person_id': 'person_4', 'option_id': 'eat'}], Random(3))
    assert after['resources']['food'] == 0
    assert sorted(after['people'][pid]['needs']['hunger'] for pid in ('person_3', 'person_4')) == [0, 100]
    assert sorted(event['kind'] for event in events) == ['ate', 'resource_unavailable']


def test_food_is_only_available_where_it_is_kept():
    state = generate_scenario(17)
    assert 'eat' not in [option['id'] for option in available_actions(state, 'person_2')]
    state['people']['person_2']['location'] = 'restaurant'
    assert 'eat' in [option['id'] for option in available_actions(state, 'person_2')]


def test_first_aid_kit_can_be_found_and_used_for_injury_without_curing_infection():
    state = generate_scenario(17)
    state['people']['person_2']['location'] = 'staff'
    state['people']['person_1']['location'] = 'staff'
    state['people']['person_1']['health'] = 'injured'
    assert any(option['id'] == 'search:first_aid' for option in available_actions(state, 'person_2'))
    stocked, events = resolve_actions(state, [{'person_id': 'person_2', 'option_id': 'search:first_aid'}], Random(1))
    assert 'first_aid_kit' in stocked['people']['person_2']['possessions']
    assert stocked['resources']['first_aid_kits'] == state['resources']['first_aid_kits'] - 1
    assert events[-1]['kind'] == 'item_found'
    assert any(option['id'] == 'treat:person_1' for option in available_actions(stocked, 'person_2'))
    treated, events = resolve_actions(stocked, [{'person_id': 'person_2', 'option_id': 'treat:person_1'}], Random(1))
    assert treated['people']['person_1']['health'] == 'healthy'
    assert treated['people']['person_1']['infection']['status'] == 'bitten'
    assert 'first_aid_kit' not in treated['people']['person_2']['possessions']
    assert events[-1]['kind'] == 'injury_treated'


def test_receiving_help_increases_trust_in_the_person_who_helped():
    state = generate_scenario(17)
    helper, patient = state['people']['person_2'], state['people']['person_1']
    helper['possessions'].append('first_aid_kit')
    patient['health'] = 'injured'
    relation = next(item for item in patient['relationships'] if item['person_id'] == helper['id'])
    initial_trust = relation['trust']
    after, _ = resolve_actions(state, [{'person_id': helper['id'], 'option_id': 'treat:person_1'}], Random(1))
    updated = next(item for item in after['people']['person_1']['relationships'] if item['person_id'] == helper['id'])
    assert updated['trust'] > initial_trust


def test_rest_reduces_fatigue_without_changing_food_or_water():
    state = generate_scenario(17)
    state['people']['person_2']['needs']['fatigue'] = 100
    after, events = resolve_actions(state, [{'person_id': 'person_2', 'option_id': 'rest'}], Random(1))
    assert after['people']['person_2']['needs']['fatigue'] < 100
    assert after['resources']['food'] == state['resources']['food']
    assert after['resources']['water_litres'] == state['resources']['water_litres']
    assert events[-1]['kind'] == 'rested'


def test_needs_advance_equally_across_split_time_steps():
    state = generate_scenario(17)
    continuous, _ = advance_world(state, 3600, Random(1))
    halfway, _ = advance_world(state, 1800, Random(1))
    split, _ = advance_world(halfway, 3600, Random(1))
    assert continuous['people']['person_2']['needs'] == split['people']['person_2']['needs']
    assert continuous['people']['person_2']['needs']['hunger'] > 0
    assert continuous['people']['person_2']['needs']['thirst'] > 0


def test_generator_fuel_runs_out_at_its_scheduled_time():
    state = generate_scenario(17)
    # Remove the turning event so the test can advance directly to the power boundary.
    state['scheduled_events'] = [event for event in state['scheduled_events'] if event['kind'] != 'turn']
    before, _ = advance_world(state, 72 * 3600 - 1, Random(1))
    assert before['resources']['power'] is True
    after, events = advance_world(before, 72 * 3600, Random(1))
    assert after['resources']['power'] is False
    assert after['resources']['fuel_hours'] == 0
    assert any(event['kind'] == 'power_lost' for event in events)


def test_thirst_can_kill_at_its_boundary_and_cancel_later_turning():
    state = generate_scenario(17)
    person = state['people']['person_1']
    person['needs']['thirst'] = state['configuration']['fatal_thirst'] - 15
    person['infection']['turn_at'] = 7200
    state['scheduled_events'] = [{'time': 7200, 'kind': 'turn', 'person_id': person['id']}]
    before, _ = advance_world(state, 3599, Random(1))
    assert before['people']['person_1']['health'] != 'dead'
    after, events = advance_world(before, 7200, Random(1))
    assert after['time'] == 3600
    assert after['people']['person_1']['health'] == 'dead'
    assert any(event['kind'] == 'died' and event['data']['cause'] == 'thirst' for event in events)
    assert not any(item.get('person_id') == 'person_1' for item in after['scheduled_events'])


def test_barricade_stops_zombie_passing_even_if_the_door_was_open():
    state = generate_scenario(17)
    state['doors']['door_1']['open'] = True
    after, events = resolve_actions(state, [{'person_id': 'person_2', 'option_id': 'barricade:door_1'}], Random(1))
    assert after['doors']['door_1']['barricaded']
    assert not after['doors']['door_1']['open']
    assert events[-1]['kind'] == 'door_barricaded'
    assert any(option['id'] == 'barricade:door_1' for option in available_actions(state, 'person_2'))


def test_barricade_blocks_person_movement_even_if_open_flag_is_stale():
    state = generate_scenario(17)
    state['doors']['door_1']['open'] = True
    state['doors']['door_1']['barricaded'] = True
    after, events = resolve_actions(state, [{'person_id': 'person_2', 'option_id': 'move:corridor_1'}], Random(1))
    assert after['people']['person_2']['location'] == 'bedroom_1'
    assert events[-1]['kind'] == 'movement_blocked'


def test_person_can_defend_against_visible_attacker_and_stop_future_attacks():
    state = generate_scenario(17)
    turn_time = state['people']['person_1']['infection']['turn_at']
    turned, _ = advance_world(state, turn_time, Random(1))
    turned['configuration']['defence_success_percent'] = 100
    assert any(option['id'] == 'defend:person_1' for option in available_actions(turned, 'person_2'))
    after, events = resolve_actions(turned, [{'person_id': 'person_2', 'option_id': 'defend:person_1'}], Random(1))
    assert after['people']['person_1']['infection']['status'] == 'inactive'
    assert any(event['kind'] == 'attacker_stopped' for event in events)
    assert not any(item.get('person_id') == 'person_1' and item['kind'] == 'zombie_attack'
                   for item in after['scheduled_events'])


def test_defence_cannot_reach_a_zombie_in_another_room():
    state = generate_scenario(17)
    turn_time = state['people']['person_1']['infection']['turn_at']
    turned, _ = advance_world(state, turn_time, Random(1))
    turned['people']['person_2']['location'] = 'corridor_1'
    after, events = resolve_actions(turned, [{'person_id': 'person_2', 'option_id': 'defend:person_1'}], Random(1))
    assert after['people']['person_1']['infection']['status'] == 'turned'
    assert events[-1]['kind'] == 'defence_failed'


def test_restrained_attacker_cannot_bite_until_released():
    state = generate_scenario(17)
    state['configuration']['restraint_success_percent'] = 100
    state['configuration']['restraint_seconds'] = 600
    turn_time = state['people']['person_1']['infection']['turn_at']
    turned, _ = advance_world(state, turn_time, Random(1))
    assert 'restrain:person_1' in [option['id'] for option in available_actions(turned, 'person_2')]
    restrained, events = resolve_actions(turned, [{'person_id': 'person_2', 'option_id': 'restrain:person_1'}], Random(1))
    assert restrained['people']['person_1']['restrained'] is True
    assert events[-1]['kind'] == 'attacker_restrained'
    before, events = advance_world(restrained, turn_time + 599, Random(1))
    assert before['people']['person_2']['infection']['status'] == 'uninfected'
    assert not any(event['kind'] == 'bitten' for event in events)
    released, events = advance_world(before, turn_time + 600, Random(1))
    assert released['people']['person_1']['restrained'] is False
    assert events[-1]['kind'] == 'restraint_released'
    after, events = advance_world(released, turn_time + 630, Random(1))
    assert after['people']['person_2']['infection']['status'] == 'bitten'


def test_external_conditions_change_without_instantly_informing_everyone():
    state = generate_scenario(17)
    state['scheduled_events'] = [event for event in state['scheduled_events'] if event['kind'] != 'turn']
    at_day_two, events = advance_world(state, 2 * 86400, Random(1))
    assert at_day_two['outside']['communications'] == 'overwhelmed'
    assert any(event['kind'] == 'outside_conditions_changed' for event in events)
    assert state['people']['person_2']['knowledge'] == at_day_two['people']['person_2']['knowledge']
    at_day_three, _ = advance_world(at_day_two, 3 * 86400, Random(1))
    assert at_day_three['outside']['storm'] is False
    assert at_day_three['outside']['road_blocked'] is False


def test_calling_for_help_records_the_actual_reply_only_for_caller():
    state = generate_scenario(17)
    state['people']['person_2']['location'] = 'reception'
    state['outside']['communications'] = 'overwhelmed'
    assert any(option['id'] == 'contact_help' for option in available_actions(state, 'person_2'))
    after, events = resolve_actions(state, [{'person_id': 'person_2', 'option_id': 'contact_help'}], Random(1))
    assert any(item.get('source') == 'emergency_services' for item in after['people']['person_2']['knowledge'])
    assert not any(item.get('source') == 'emergency_services' for item in after['people']['person_3']['knowledge'])
    assert events[-1]['kind'] == 'help_contacted'
