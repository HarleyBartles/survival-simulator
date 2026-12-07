"""Stable, provenance-aware personal history records."""

from copy import deepcopy


def record_person_history(person, event, kind=None, outcome=None):
    event_id = event.get('id')
    history = person.setdefault('history', [])
    data = event.get('data', {})
    record = {'id': f"history-{event_id or len(person['history']) + 1}",
              'event_id': event_id, 'time': event.get('moment'),
              'kind': kind or event.get('kind', 'activity'),
              'participants': deepcopy(event.get('actors', [])),
              'location': event.get('location'),
              'outcome': outcome or data.get('outcome'),
              'provenance': 'simulation',
              'evidence': [event_id] if event_id else []}
    existing = next((item for item in history if event_id and item.get('event_id') == event_id), None)
    if existing:
        existing.update(record)
    else:
        history.append(record)
