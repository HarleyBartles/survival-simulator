"""Offer and resolve actions against the actual physical world."""

from copy import deepcopy

from .randomness import snapshot
from .events import make_event
from .senses import perceived_signals


def _has_sound_evidence(person):
    return (any(item.get('kind') == 'heard_noise' for item in person['knowledge'])
            and any(item.get('description') == 'A violent person moved into the area' for item in person['history']))


def _has_light_evidence(person):
    return (any(item.get('kind') == 'saw_light' for item in person['knowledge'])
            and any(item.get('description') == 'A violent person moved into the area' for item in person['history']))


def available_actions(state, person_id):
    person = state['people'][person_id]
    if person.get('escaped') or person['health'] == 'dead' or person['infection']['status'] in ('turned', 'inactive'):
        return []
    location = person['location']
    options = [{'id': 'stay', 'label': 'Stay here'}, {'id': 'rest', 'label': 'Rest'},
               {'id': 'observe', 'label': 'Look and listen'}, {'id': 'hide', 'label': 'Hide quietly'}]
    if _has_sound_evidence(person):
        options.append({'id': 'infer:sound', 'label': 'Consider whether the attackers follow sound'})
    if _has_light_evidence(person):
        options.append({'id': 'infer:light', 'label': 'Consider whether the attackers follow light'})
    if location == 'staff':
        options.append({'id': 'search:first_aid', 'label': 'Find a first aid kit'})
    if location in ('kitchen', 'restaurant'):
        options.extend([{'id': 'eat', 'label': 'Eat a ration'},
                        {'id': 'drink', 'label': 'Drink water'}])
    if location == 'reception':
        options.append({'id': 'contact_help', 'label': 'Call emergency services'})
    options.extend({'id': f"move:{edge['to']}", 'label': f"Move to {edge['to']}"}
                   for edge in state['connections'] if edge['from'] == location)
    for edge in state['connections']:
        if edge['from'] == location and edge['door']:
            options.append({'id': f"lock:{edge['door']}", 'label': f"Close and lock {edge['door']}"})
            options.append({'id': f"barricade:{edge['door']}", 'label': f"Barricade {edge['door']}"})
    for other in state['people'].values():
        if other['id'] == person_id or other['location'] != location or other.get('escaped') or other.get('hidden'):
            continue
        if other['infection']['status'] == 'turned':
            options.append({'id': f"defend:{other['id']}", 'label': f"Defend against {other['name']}"})
            if not other.get('restrained'):
                options.append({'id': f"restrain:{other['id']}", 'label': f"Restrain {other['name']}"})
            continue
        options.append({'id': f"request:{other['id']}:follow", 'label': f"Ask {other['name']} to follow"})
        options.append({'id': f"follow:{other['id']}", 'label': f"Follow {other['name']}"})
        if other['health'] == 'injured' and 'first_aid_kit' in person['possessions']:
            options.append({'id': f"treat:{other['id']}", 'label': f"Treat {other['name']}"})
        for index, belief in enumerate(person['knowledge']):
            if belief.get('claim'):
                claim = belief['claim']
                preview = claim if len(claim) <= 100 else claim[:97] + '...'
                options.append({'id': f"share:{other['id']}:{index}",
                                'label': f"Tell {other['name']}: {preview}"})
    return options


def _event(state, index, kind, person_id, location, data):
    return make_event(state, kind, [person_id], location, data)


def _storm_injures_traveller(state, person_id, destination, rng):
    injured = (destination in ('car_park', 'road') and state['outside']['storm']
               and rng.randrange(100) < state['configuration']['storm_travel_injury_percent'])
    if injured:
        state['people'][person_id]['health'] = 'injured'
    return injured


def resolve_actions(state, answers, rng):
    result = deepcopy(state)
    events = []
    ordered = list(answers)
    rng.shuffle(ordered)
    ordered.sort(key=lambda answer: 10 if answer['option_id'].startswith('lock:') else
                 (40 if answer['option_id'].startswith('follow:') else 30))
    for answer in ordered:
        person_id = answer['person_id']
        person = result['people'][person_id]
        action = answer['option_id']
        if person.get('escaped') or person['health'] == 'dead' or person['infection']['status'] in ('turned', 'inactive'):
            raise ValueError('Person cannot act')
        if action == 'stay':
            continue
        if action.startswith('follow:'):
            target_id = action.removeprefix('follow:')
            target = result['people'][target_id]
            initial_target = state['people'][target_id]
            destination = target['location']
            origin = person['location']
            edge = next((edge for edge in result['connections']
                         if edge['from'] == origin and edge['to'] == destination), None)
            door = result['doors'].get(edge['door']) if edge else None
            if initial_target['location'] != state['people'][person_id]['location']:
                raise ValueError('Follow target was not present at the decision boundary')
            if destination == origin:
                person['activity'] = {'kind': 'following', 'person_id': target_id}
                events.append(_event(result, len(events), 'waiting_to_follow', person_id, origin, {'target': target_id}))
            elif (edge and not (door and (door['barricaded'] or not door.get('open', False)))
                  and not (origin == 'road' and destination == 'boundary' and result['outside']['road_blocked'])):
                person['location'] = destination
                person['hidden'] = False
                if _storm_injures_traveller(result, person_id, destination, rng):
                    events.append(_event(result, len(events), 'storm_injury', person_id, destination, {}))
                if destination == 'boundary':
                    person['escaped'] = True
                    result['scheduled_events'] = [event for event in result['scheduled_events']
                                                  if event.get('person_id') != person_id]
                events.append(_event(result, len(events), 'followed', person_id, destination,
                                     {'target': target_id, 'from': origin, 'escaped': destination == 'boundary'}))
            else:
                events.append(_event(result, len(events), 'follow_failed', person_id, origin, {'target': target_id}))
            continue
        if action == 'hide':
            person['hidden'] = True
            events.append(_event(result, len(events), 'hid', person_id, person['location'], {}))
            continue
        if action == 'observe':
            signals = perceived_signals(result, person['location'])
            if any(value['sound'] > (1 if place == person['location'] else 0)
                   for place, value in signals.items()):
                person['knowledge'].append({'kind': 'heard_noise', 'claim': 'I heard noise nearby',
                                            'source': 'witnessed', 'time': result['time']})
            if any(value['light'] > 0 for value in signals.values()):
                person['knowledge'].append({'kind': 'saw_light', 'claim': 'I saw light nearby',
                                            'source': 'witnessed', 'time': result['time']})
            events.append(_event(result, len(events), 'observed', person_id, person['location'], {}))
            continue
        if action in ('infer:sound', 'infer:light'):
            subject = action.removeprefix('infer:')
            if not (_has_sound_evidence(person) if subject == 'sound' else _has_light_evidence(person)):
                raise ValueError('Insufficient observed evidence to form this belief')
            person['knowledge'].append({'kind': 'belief', 'claim': f'The attackers may follow {subject}',
                                        'source': 'inference', 'time': result['time']})
            events.append(_event(result, len(events), 'belief_formed', person_id, person['location'], {}))
            continue
        if action == 'rest':
            person['needs']['fatigue'] = max(0, person['needs']['fatigue'] - 30)
            events.append(_event(result, len(events), 'rested', person_id, person['location'], {}))
            continue
        if action == 'search:first_aid':
            if person['location'] != 'staff':
                raise ValueError('The first aid supply is in the staff room')
            if result['resources']['first_aid_kits'] <= 0:
                events.append(_event(result, len(events), 'resource_unavailable', person_id,
                                     person['location'], {'resource': 'first_aid_kits'}))
            else:
                result['resources']['first_aid_kits'] -= 1
                person['possessions'].append('first_aid_kit')
                events.append(_event(result, len(events), 'item_found', person_id,
                                     person['location'], {'item': 'first_aid_kit'}))
            continue
        if action.startswith('treat:'):
            target_id = action.removeprefix('treat:')
            target = result['people'][target_id]
            if target['location'] != person['location'] or target['health'] != 'injured' or 'first_aid_kit' not in person['possessions']:
                events.append(_event(result, len(events), 'treatment_unavailable', person_id,
                                     person['location'], {'target': target_id}))
            else:
                person['possessions'].remove('first_aid_kit')
                target['health'] = 'healthy'
                relation = next((item for item in target['relationships'] if item['person_id'] == person_id), None)
                if relation is None:
                    target['relationships'].append({'person_id': person_id, 'kind': 'acquaintance', 'trust': 2})
                else:
                    relation['trust'] = min(10, relation['trust'] + 1)
                events.append(_event(result, len(events), 'injury_treated', person_id,
                                     person['location'], {'target': target_id}))
            continue
        if action == 'contact_help':
            if person['location'] != 'reception':
                raise ValueError('The hotel phone is at reception')
            if result['outside']['communications'] == 'overwhelmed':
                claim = 'Emergency services are overwhelmed and cannot promise assistance.'
            else:
                claim = 'Emergency services know about the storm, but cannot give a rescue time.'
            person['knowledge'].append({'kind': 'reported', 'claim': claim,
                                        'source': 'emergency_services', 'time': result['time']})
            events.append(_event(result, len(events), 'help_contacted', person_id,
                                 person['location'], {'reply': claim}))
            continue
        if action.startswith('restrain:'):
            target_id = action.removeprefix('restrain:')
            target = result['people'][target_id]
            reachable = (target['location'] == person['location'] and target['infection']['status'] == 'turned'
                         and not target.get('restrained'))
            if reachable and rng.randrange(100) < result['configuration']['restraint_success_percent']:
                target['restrained'] = True
                result['scheduled_events'] = [event for event in result['scheduled_events']
                                              if not (event.get('person_id') == target_id and event['kind'] == 'zombie_attack')]
                result['scheduled_events'].append({'time': result['time'] + result['configuration']['restraint_seconds'],
                                                   'kind': 'restraint_released', 'person_id': target_id})
                events.append(_event(result, len(events), 'attacker_restrained', person_id,
                                     person['location'], {'target': target_id}))
            else:
                events.append(_event(result, len(events), 'restraint_failed', person_id,
                                     person['location'], {'target': target_id}))
            continue
        if action.startswith('defend:'):
            target_id = action.removeprefix('defend:')
            target = result['people'][target_id]
            reachable = target['location'] == person['location'] and target['infection']['status'] == 'turned'
            if reachable and rng.randrange(100) < result['configuration']['defence_success_percent']:
                target['infection']['status'] = 'inactive'
                result['scheduled_events'] = [event for event in result['scheduled_events']
                                              if not (event.get('person_id') == target_id
                                                      and event['kind'] in ('zombie_attack', 'zombie_inactive'))]
                events.append(_event(result, len(events), 'attacker_stopped', person_id,
                                     person['location'], {'target': target_id}))
            else:
                events.append(_event(result, len(events), 'defence_failed', person_id,
                                     person['location'], {'target': target_id}))
            continue
        if action.startswith('barricade:'):
            door_id = action.removeprefix('barricade:')
            if not any(edge['from'] == person['location'] and edge['door'] == door_id
                       for edge in result['connections']):
                raise ValueError(f'Door is not adjacent: {door_id}')
            door = result['doors'][door_id]
            door['barricaded'] = True
            door['open'] = False
            events.append(_event(result, len(events), 'door_barricaded', person_id,
                                 person['location'], {'door': door_id}))
            continue
        if action in ('eat', 'drink'):
            if person['location'] not in ('kitchen', 'restaurant'):
                raise ValueError('Supplies are not accessible from this location')
            resource, need, kind = ('food', 'hunger', 'ate') if action == 'eat' else ('water_litres', 'thirst', 'drank')
            if result['resources'][resource] < 1:
                events.append(_event(result, len(events), 'resource_unavailable', person_id,
                                     person['location'], {'resource': resource}))
            else:
                result['resources'][resource] -= 1
                person['needs'][need] = max(0, person['needs'][need] - 100)
                events.append(_event(result, len(events), kind, person_id, person['location'], {'amount': 1}))
            continue
        if action.startswith('share:'):
            _, recipient_id, index = action.split(':', 2)
            recipient = result['people'][recipient_id]
            belief = person['knowledge'][int(index)]
            if not belief.get('claim'):
                raise ValueError('Only a belief with a claim can be shared')
            if recipient['location'] != person['location'] or recipient.get('escaped'):
                events.append(_event(result, len(events), 'message_not_delivered', person_id,
                                     person['location'], {'recipient': recipient_id}))
                continue
            recipient['knowledge'].append({'kind': 'reported', 'claim': belief['claim'],
                                           'source': person_id, 'time': result['time']})
            events.append(_event(result, len(events), 'message_shared', person_id,
                                 person['location'], {'recipient': recipient_id, 'claim': belief['claim']}))
            continue
        if action.startswith('request:'):
            _, recipient_id, request_kind = action.split(':', 2)
            if request_kind != 'follow':
                raise ValueError('Unsupported request')
            recipient = result['people'][recipient_id]
            if recipient['location'] != person['location'] or recipient.get('escaped') or recipient.get('hidden'):
                events.append(_event(result, len(events), 'message_not_delivered', person_id,
                                     person['location'], {'recipient': recipient_id}))
            else:
                recipient['knowledge'].append({'kind': 'request', 'claim': f'{person_id} asks me to follow',
                                               'source': person_id, 'time': result['time']})
                events.append(_event(result, len(events), 'message_shared', person_id, person['location'],
                                     {'recipient': recipient_id, 'request': request_kind}))
            continue
        if action.startswith('lock:'):
            door_id = action.removeprefix('lock:')
            adjacent = any(edge['from'] == person['location'] and edge['door'] == door_id
                           for edge in result['connections'])
            if not adjacent:
                raise ValueError(f'Door is not adjacent: {door_id}')
            door = result['doors'][door_id]
            inside = result['locations'][person['location']]['kind'] == 'bedroom'
            if not inside and door_id not in person['possessions'] and 'master_key' not in person['possessions']:
                events.append(_event(result, len(events), 'door_lock_blocked', person_id,
                                     person['location'], {'door': door_id}))
                continue
            door['open'] = False
            door['locked'] = True
            events.append(_event(result, len(events), 'door_locked', person_id,
                                 person['location'], {'door': door_id}))
            continue
        if not action.startswith('move:'):
            raise ValueError(f'Unsupported action: {action}')
        destination = action.removeprefix('move:')
        edge = next((edge for edge in result['connections']
                     if edge['from'] == person['location'] and edge['to'] == destination), None)
        if edge is None:
            raise ValueError(f'Not connected: {person["location"]} to {destination}')
        origin = person['location']
        door = result['doors'].get(edge['door'])
        if door and door['barricaded']:
            events.append(_event(result, len(events), 'movement_blocked', person_id, origin,
                                 {'destination': destination, 'door': edge['door']}))
            continue
        if door and not door.get('open', False):
            inside = result['locations'][origin]['kind'] == 'bedroom'
            can_open = not door['barricaded'] and (not door['locked'] or
                       (inside and door['opens_from_inside']) or edge['door'] in person['possessions']
                       or 'master_key' in person['possessions'])
            if not can_open:
                events.append(_event(result, len(events), 'movement_blocked', person_id, origin,
                                     {'destination': destination, 'door': edge['door']}))
                continue
            door['open'] = True
            events.append(_event(result, len(events), 'door_opened', person_id, origin,
                                 {'door': edge['door']}))
        if origin == 'road' and destination == 'boundary' and result['outside']['road_blocked']:
            events.append(_event(result, len(events), 'movement_blocked', person_id, origin,
                                 {'destination': destination, 'reason': 'road_blocked'}))
            continue
        person['location'] = destination
        person['hidden'] = False
        if _storm_injures_traveller(result, person_id, destination, rng):
            events.append(_event(result, len(events), 'storm_injury', person_id, destination, {}))
        if destination == 'boundary':
            person['escaped'] = True
            result['scheduled_events'] = [event for event in result['scheduled_events']
                                          if event.get('person_id') != person_id]
            events.append(_event(result, len(events), 'escaped', person_id, destination, {'from': origin}))
        else:
            events.append(_event(result, len(events), 'moved', person_id, destination, {'from': origin}))
    result['random_state'] = snapshot(rng)
    return result, events
