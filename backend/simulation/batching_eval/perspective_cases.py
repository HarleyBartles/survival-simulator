"""Small controlled cases for inspecting cross-person context boundaries."""


def controlled_perspective_cases():
    announcement = {'id': 'announcement', 'kind': 'announcement', 'source': 'event:event-1',
                    'source_kind': 'recorded', 'time': 60,
                    'value': {'event_id': 'event-1', 'text': 'Shelter in place until the storm passes.'}}
    road_closed = {'id': 'road-closed', 'kind': 'road_report', 'source': 'truck-driver',
                   'source_kind': 'recorded', 'time': 75,
                   'value': {'claim': 'The north bridge is closed', 'event_id': 'road-report-1'}}
    road_open = {'id': 'road-open', 'kind': 'road_report', 'source': 'other-guest',
                 'source_kind': 'recorded', 'time': 80,
                 'value': {'claim': 'The north bridge is open', 'event_id': 'road-report-2'}}

    def person(person_id, candidates):
        request_id = f'9:{person_id}'
        return {'request_id': request_id, 'run_id': 'perspective-fixture', 'moment_sequence': 9,
                'time': 90, 'person_id': person_id, 'observed_event_ids': ['event-1'],
                'request': {'id': request_id, 'person_id': person_id,
                    'context': {'person': {'id': person_id, 'name': person_id, 'role': 'guest'},
                                'location': {'id': 'lobby'}, 'clock': {'elapsed_seconds': 90},
                                'decision_reasons': ['announcement'], 'concerns': [],
                                'context_candidates': [announcement, *candidates]},
                    'options': [{'id': 'stay', 'label': 'Stay'},
                                {'id': 'leave:north', 'label': 'Try the north route'}]}}

    return [
        {'case_id': 'owner-knows-closure', 'expected_owner': 'p1',
         'group': {'event_id': 'event-1', 'requests': [person('p1', [road_closed]), person('p2', [])]}},
        {'case_id': 'knowledge-swapped', 'expected_owner': 'p2',
         'group': {'event_id': 'event-1', 'requests': [person('p1', []), person('p2', [road_closed])]}},
        {'case_id': 'third-person-conflict', 'expected_owner': 'p1',
         'group': {'event_id': 'event-1', 'requests': [person('p1', [road_closed]), person('p2', []),
                                                        person('p3', [road_open])]}},
    ]
