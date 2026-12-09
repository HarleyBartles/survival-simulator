"""Apply in-world announcements and reconstruct a recorded run branch."""

from copy import deepcopy

from django.db import transaction

from . import services
from .domain.versions import functions_for_version
from .models import Checkpoint, Decision, Intervention, Moment, SimulationRun, WorldEvent


class ReplayError(ValueError):
    pass


def apply_announcement(state, message):
    try:
        domain = functions_for_version(state.get('version'))
    except ValueError as error:
        raise services.RunStateError(str(error)) from error
    if state.get('version') == 1:
        return apply_announcement_v1(state, message)
    return domain['apply_announcement'](state, message)


def apply_announcement_v1(state, message):
    if not isinstance(message, dict) or message.get('kind') not in ('warning', 'observation', 'request', 'intention'):
        raise ValueError('Announcement requires a supported message kind')
    text = message.get('text')
    if not isinstance(text, str) or not text.strip() or len(text) > 1000:
        raise ValueError('Announcement text must contain 1 to 1000 characters')
    if not state['resources']['power'] or not state['announcement']['working']:
        raise services.RunStateError('The announcement system is unavailable')
    result = deepcopy(state)
    locations = set(result['announcement']['speaker_locations'])
    recipients = []
    result['event_sequence'] += 1
    event_id = f"event-{result['event_sequence']}"
    for person in result['people'].values():
        if (person['location'] not in locations or person.get('escaped') or person['health'] == 'dead'
                or person['infection']['status'] in ('turned', 'inactive')):
            continue
        recipients.append(person['id'])
        person['knowledge'].append({'kind': message['kind'], 'claim': text,
                                    'source': 'public_announcement', 'time': result['time']})
        person['history'].append({'event_id': event_id, 'time': result['time'],
                                  'description': 'Heard a public announcement', 'actors': []})
        person['next_decision_at'] = result['time']
    event = {'id': event_id, 'moment': result['time'], 'kind': 'announcement',
             'actors': [], 'location': 'reception',
             'data': {'message': deepcopy(message), 'recipients': recipients}}
    return result, event


@transaction.atomic
def announce(run_id, message):
    run = SimulationRun.objects.select_for_update().get(pk=run_id)
    if run.status != 'paused' or run.moments.filter(status='open').exists():
        raise services.RunStateError('Pause at a committed boundary before sending an announcement')
    before = deepcopy(run.checkpoint)
    after, event = apply_announcement(before, message)
    Intervention.objects.create(run=run, time=after['time'], boundary_sequence=run.next_moment,
                                before_state=before, after_state=after, payload=event)
    WorldEvent.objects.create(run=run, sequence=after['event_sequence'], payload=event)
    run.checkpoint = after
    run.save(update_fields=['checkpoint'])
    return {'event': event, 'recipients': event['data']['recipients']}


@transaction.atomic
def fork_run(run_id, sequence):
    source = SimulationRun.objects.select_for_update().get(pk=run_id)
    try:
        functions_for_version(source.initial_state.get('version'))
    except ValueError as error:
        raise ReplayError(str(error)) from error
    if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 0:
        raise ReplayError('A committed moment sequence is required')
    moment_ids = list(source.moments.filter(status='committed', sequence__lte=sequence)
                      .order_by('sequence').values_list('id', 'sequence'))
    if [moment_sequence for _, moment_sequence in moment_ids] != list(range(sequence + 1)):
        raise ReplayError('The requested committed history is incomplete')
    moments_by_id = Moment.objects.in_bulk(moment_id for moment_id, _ in moment_ids)
    moments = [moments_by_id[moment_id] for moment_id, _ in moment_ids]
    state = deepcopy(source.initial_state)
    child = SimulationRun.objects.create(status='paused', parent=source, initial_state=deepcopy(state), checkpoint=state)
    for moment in moments:
        for intervention in source.interventions.filter(boundary_sequence=moment.sequence).order_by('id'):
            if intervention.before_state != state:
                raise ReplayError('Intervention input does not match the recorded history')
            message = intervention.payload['data']['message']
            try:
                state, event = apply_announcement(state, message)
            except (ValueError, KeyError, services.RunStateError) as error:
                raise ReplayError('Cannot reconstruct recorded intervention') from error
            if state != intervention.after_state or event != intervention.payload:
                raise ReplayError('Intervention differs from the recorded outcome')
            source_event = source.events.filter(sequence=state['event_sequence'], moment__isnull=True).first()
            if source_event is None or source_event.payload != event:
                raise ReplayError('Recorded intervention event is missing')
            Intervention.objects.create(run=child, time=intervention.time, boundary_sequence=moment.sequence,
                                        before_state=intervention.before_state, after_state=state, payload=event)
            WorldEvent.objects.create(run=child, sequence=state['event_sequence'], payload=event)
        if moment.snapshot.get('version') != state.get('version'):
            raise ReplayError(f"Unsupported or inconsistent snapshot version: {moment.snapshot.get('version')}")
        try:
            functions_for_version(state.get('version'))['prepare_decisions'](state)
        except (ValueError, KeyError, TypeError) as error:
            raise ReplayError('Cannot reconstruct decision boundary') from error
        if moment.snapshot != state:
            raise ReplayError('Moment snapshot does not match the preceding history')
        decisions = list(moment.decisions.order_by('request_id'))
        if sorted(moment.expected_requests) != sorted(decision.request_id for decision in decisions):
            raise ReplayError('Recorded decision request is missing')
        for decision in decisions:
            if (not decision.answer or decision.answer.get('request_id') != decision.request_id
                    or decision.answer.get('option_id') not in {item['id'] for item in decision.request['options']}):
                raise ReplayError('Recorded decision answer is missing or invalid')
        try:
            reconstructed, events = services.evolve_moment(state, decisions)
            checkpoint = moment.checkpoint.snapshot
        except (ValueError, KeyError, AttributeError) as error:
            raise ReplayError('Cannot reconstruct recorded moment') from error
        if reconstructed != checkpoint:
            raise ReplayError('Reconstructed state differs from the recorded checkpoint')
        recorded = list(moment.worldevent_set.order_by('sequence').values_list('payload', flat=True))
        if events != recorded:
            raise ReplayError('Reconstructed events differ from recorded events')
        copy = Moment.objects.create(run=child, sequence=moment.sequence, time=moment.time, status='committed',
                                     snapshot=state, expected_requests=moment.expected_requests)
        Decision.objects.bulk_create([Decision(moment=copy, request_id=d.request_id, request=d.request, answer=d.answer)
                                      for d in decisions])
        for event in events:
            WorldEvent.objects.create(run=child, moment=copy, sequence=int(event['id'].removeprefix('event-')), payload=event)
        Checkpoint.objects.create(run=child, moment=copy, snapshot=reconstructed)
        state = reconstructed
    child.checkpoint = state
    child.next_moment = sequence + 1
    child.save(update_fields=['checkpoint', 'next_moment'])
    return child.pk
