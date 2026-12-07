import hashlib
import json

import pytest

from simulation.batching_eval.dataset import export_dataset, group_boundary
from simulation.models import Decision, Moment, SimulationRun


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
    initial = {'version': 4, 'time': 0, 'people': {'person_1': {'id': 'person_1', 'history': []}}}
    run = SimulationRun.objects.create(initial_state=initial, checkpoint=initial)
    snapshot = {'version': 4, 'time': 600,
                'people': {'person_1': {'id': 'person_1', 'history': [
                    {'id': 'h1', 'event_id': 'event-1', 'time': 599, 'provenance': 'simulation'}]}}}
    moment = Moment.objects.create(run=run, sequence=0, time=600, status='committed', snapshot=snapshot,
                                  expected_requests=['0:person_1'])
    Decision.objects.create(moment=moment, request_id='0:person_1', request={
        'id': '0:person_1', 'person_id': 'person_1',
        'context': {'observations': [{'event_id': 'event-1', 'time': 599}]},
        'options': [{'id': 'stay', 'label': 'Stay'}]},
                         answer={'option_id': 'stay'})
    Moment.objects.create(run=run, sequence=1, time=700, status='open', snapshot=snapshot,
                          expected_requests=['1:person_1'])

    dataset = export_dataset([str(run.pk)])

    assert len(dataset['boundaries']) == 1
    assert dataset['boundaries'][0]['moment_sequence'] == 0
    assert dataset['boundaries'][0]['requests'][0]['observed_event_ids'] == ['event-1']
    assert dataset['exclusions'] == {'uncommitted_moments': 1, 'incomplete_moments': 0,
                                     'invalid_requests': 0}
    canonical = json.dumps({key: value for key, value in dataset.items() if key != 'content_sha256'},
                           sort_keys=True, separators=(',', ':')).encode()
    assert dataset['content_sha256'] == hashlib.sha256(canonical).hexdigest()

