import hashlib
import json
from copy import deepcopy

import pytest

from simulation.batching_eval.dataset import export_dataset, group_boundary
from simulation.models import Decision, Moment, SimulationRun
from simulation.domain.v5.scenario import generate_scenario_v5
from simulation.domain.v4.scenario import generate_scenario_v4
from simulation.domain.v4.scheduler import prepare_decisions_v4
from simulation.domain.v4.intentions import available_decisions_v4
from simulation.domain.v4.perception import perceive_v4
from simulation.domain.v5.perception import perceive_v5
from simulation import services


def request(record_id, event_ids=(), location='lobby'):
    return {
        'request_id': record_id,
        'run_id': 'run-a',
        'moment_sequence': 4,
        'time': 600,
        'person_id': record_id,
        'observed_event_ids': list(event_ids),
        'request': {'id': record_id, 'person_id': record_id,
                    'context': {'location': {'id': location},
                                'observations': [{'event_id': event_id} for event_id in event_ids]},
                    'options': [{'id': 'stay', 'label': 'Stay'}]},
    }


def test_group_boundary_uses_personal_event_evidence_and_is_stable():
    records = [request('p1', ['event-2', 'event-1']), request('p2', ['event-1']),
               request('p3', [], 'lobby'), request('p4', ['event-1']),
               request('p5', ['event-1']), request('p6', ['event-1']),
               request('p7', ['event-1'])]

    groups, unmatched = group_boundary(records, max_size=5)
    shuffled_groups, shuffled_unmatched = group_boundary(list(reversed(records)), max_size=5)

    assert groups == shuffled_groups
    assert unmatched == shuffled_unmatched == [
        {'request_id': 'p3', 'reason': 'no_shared_event'},
        {'request_id': 'p7', 'reason': 'group_limit_remainder'},
    ]
    assert [(group['event_id'], [r['request_id'] for r in group['requests']]) for group in groups] == [
        ('event-1', ['p1', 'p2', 'p4', 'p5', 'p6']),
    ]


def test_group_boundary_refuses_to_merge_across_run_or_moment():
    first = request('p1', ['event-1'])
    second = request('p2', ['event-1'])
    second['run_id'] = 'run-b'

    groups, unmatched = group_boundary([first, second])

    assert groups == []
    assert [item['reason'] for item in unmatched] == ['mixed_boundary', 'mixed_boundary']


@pytest.mark.django_db
def test_export_uses_only_committed_frozen_decision_requests():
    initial = generate_scenario_v5(17)
    run = SimulationRun.objects.create(initial_state=initial, checkpoint=initial)
    snapshot = initial
    person_id = next(iter(snapshot['people']))
    snapshot['time'] = 600
    snapshot['people'][person_id]['history'].append(
        {'id': 'h1', 'event_id': 'event-1', 'time': 599, 'provenance': 'simulation'})
    snapshot['people'][person_id]['pending_observations'] = [
        {'event_id': 'event-1', 'kind': 'announcement', 'time': 599, 'source': 'hotel notice'}]
    prepared = deepcopy(snapshot)
    prepare_decisions_v4(prepared)
    request_context = perceive_v5(prepared, person_id)
    request_options = available_decisions_v4(prepared, person_id)
    moment = Moment.objects.create(run=run, sequence=0, time=600, status='committed', snapshot=snapshot,
                                  expected_requests=[f'0:{person_id}'])
    Decision.objects.create(moment=moment, request_id=f'0:{person_id}', request={
        'id': f'0:{person_id}', 'person_id': person_id, 'simulation_version': 5,
        'context_semantics_version': 'hotel-person-state-v2', 'decision_context_mode': 'jev_score_v1',
        'context': request_context, 'options': request_options},
                         answer={'option_id': 'stay'})
    malformed = {'version': 4, 'time': 700, 'people': {person_id: {'id': person_id}}}
    invalid = Moment.objects.create(run=run, sequence=1, time=700, status='committed', snapshot=malformed,
                                   expected_requests=[f'1:{person_id}'])
    Decision.objects.create(moment=invalid, request_id=f'1:{person_id}', request={
        'id': f'1:{person_id}', 'person_id': person_id,
        'context': {'observations': []}, 'options': [{'id': 'stay', 'label': 'Stay'}]},
                         answer={'option_id': 'stay'})
    Moment.objects.create(run=run, sequence=2, time=800, status='open', snapshot=snapshot,
                          expected_requests=[f'2:{person_id}'])

    dataset = export_dataset([str(run.pk)])
    assert len(dataset['boundaries']) == 1, dataset['exclusions']
    assert dataset['boundaries'][0]['moment_sequence'] == 0
    assert dataset['boundaries'][0]['requests'][0]['observed_event_ids'] == ['event-1']
    ranked = dataset['boundaries'][0]['requests'][0]['ranked_request']
    assert ranked['decision_context_mode'] == 'jev_score_v1'
    assert len(ranked['context']['history']) == 1
    assert ranked['context']['decision_contract']['simulation_version'] == 5
    assert ranked['context']['person']['traits']['patience'] <= 1
    assert dataset['exclusions'] == {'uncommitted_moments': 1, 'incomplete_moments': 0,
                                     'invalid_requests': 1, 'non_equivalent_options': 0}
    canonical = json.dumps({key: value for key, value in dataset.items() if key != 'content_sha256'},
                           sort_keys=True, separators=(',', ':')).encode()
    assert dataset['content_sha256'] == hashlib.sha256(canonical).hexdigest()


@pytest.mark.django_db
def test_v4_boundary_is_reprojected_for_evaluation_without_mutating_saved_evidence():
    snapshot = generate_scenario_v4(37)
    person = next(iter(snapshot['people'].values()))
    person['pending_observations'] = [{'event_id': 'observed-1', 'kind': 'announcement',
                                       'time': snapshot['time'], 'source': 'hotel notice'}]
    source_snapshot = deepcopy(snapshot)
    prepared = deepcopy(snapshot)
    source_requests = prepare_decisions_v4(prepared)
    source = next(row for row in source_requests if row['options'])
    person_id = source['person_id']
    request_id = f'0:{person_id}'
    source_request = {'id': request_id, 'person_id': person_id,
                      'context': perceive_v4(prepared, person_id),
                      'options': available_decisions_v4(prepared, person_id)}
    source_request_before = deepcopy(source_request)
    run = SimulationRun.objects.create(initial_state=source_snapshot, checkpoint=source_snapshot)
    moment = Moment.objects.create(run=run, sequence=0, time=source_snapshot['time'],
        status='committed', snapshot=snapshot, expected_requests=[request_id])
    Decision.objects.create(moment=moment, request_id=request_id, request=source_request,
                             answer={'option_id': source['options'][0]['id']})

    dataset = export_dataset([str(run.pk)])

    assert len(dataset['boundaries']) == 1
    row = dataset['boundaries'][0]['requests'][0]
    assert row['source_snapshot_version'] == 4
    assert row['observed_event_ids'] == ['observed-1']
    assert row['request']['simulation_version'] == 5
    assert row['request']['context_semantics_version'] == 'hotel-person-state-v2'
    assert row['request']['context'] == row['ranked_request']['context']
    assert row['request']['context']['decision_contract']['simulation_version'] == 5
    assert row['source_answer_simulation_version'] == 4
    assert [option['id'] for option in row['request']['options']] == [
        option['id'] for option in source_request['options']]
    moment.refresh_from_db()
    assert moment.snapshot == snapshot
    assert moment.decisions.get().request == source_request_before


@pytest.mark.django_db
def test_v4_boundary_with_non_equivalent_saved_options_is_excluded():
    snapshot = generate_scenario_v4(41)
    person_id = prepare_decisions_v4(deepcopy(snapshot))[0]['person_id']
    run = SimulationRun.objects.create(initial_state=snapshot, checkpoint=snapshot)
    request_id = f'0:{person_id}'
    moment = Moment.objects.create(run=run, sequence=0, time=snapshot['time'], status='committed',
        snapshot=snapshot, expected_requests=[request_id])
    Decision.objects.create(moment=moment, request_id=request_id, request={
        'id': request_id, 'person_id': person_id, 'context': {},
        'options': [{'id': 'invented', 'label': 'Invented'}]}, answer={'option_id': 'invented'})

    dataset = export_dataset([str(run.pk)])

    assert dataset['boundaries'] == []
    assert dataset['exclusions']['non_equivalent_options'] == 1


@pytest.mark.django_db
def test_new_v5_decision_requests_explicitly_select_ranked_context_mode():
    run_id = services.create_run(231)
    services.resume_run(run_id)

    moment = services.prepare_moment(run_id)

    assert moment.expected_requests
    requests = [row.request for row in Decision.objects.filter(moment=moment)]
    assert all(request['decision_context_mode'] == 'jev_score_v1' for request in requests)
