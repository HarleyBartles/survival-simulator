"""Deterministic summaries for older history in Jev decision packets."""

from copy import deepcopy
import hashlib
import json


PARTICIPANT_SAMPLE_LIMIT = 5
LOCATION_SAMPLE_LIMIT = 5


def _time_values(item):
    values = [item.get(key) for key in ('time', 'first_time', 'last_time')]
    return [value for value in values
            if isinstance(value, (int, float)) and not isinstance(value, bool)]


def _list_values(item, primary, legacy):
    values = item.get(primary)
    if not isinstance(values, list):
        values = item.get(legacy)
    if not isinstance(values, list):
        values = [values]
    return [value for value in values if isinstance(value, str) and value]


def compact_history_for_context(history, recent_limit=30):
    """Keep recent entries exact and summarize older observed events by kind/outcome."""
    if len(history) <= recent_limit:
        return deepcopy(history)

    older, recent = history[:-recent_limit], history[-recent_limit:]
    preserved, groups, order = [], {}, []
    for item in older:
        provenance = item.get('provenance')
        is_event = provenance == 'simulation' or bool(item.get('event_id'))
        if provenance == 'generated_background' or not is_event:
            preserved.append(deepcopy(item))
            continue

        kind = (item.get('summary_kind') if item.get('kind') == 'history_summary'
                else item.get('kind')) or item.get('description') or 'recorded activity'
        key = (kind, item.get('outcome'))
        if key not in groups:
            groups[key] = {'record_count': 0, 'times': [], 'participants': set(), 'locations': set()}
            order.append(key)
        group = groups[key]
        count = item.get('record_count', 1)
        group['record_count'] += count if isinstance(count, int) and not isinstance(count, bool) else 1
        group['times'].extend(_time_values(item))
        group['participants'].update(_list_values(item, 'participants', 'actors'))
        group['participants'].update(_list_values(item, 'participant_examples', 'participant_examples'))
        group['locations'].update(_list_values(item, 'locations', 'location'))

    summaries = []
    for kind, outcome in order:
        group = groups[(kind, outcome)]
        participants = sorted(group['participants'])
        locations = sorted(group['locations'])
        identity = json.dumps([kind, outcome], ensure_ascii=False, separators=(',', ':'))
        summary = {
            'id': 'history-summary-' + hashlib.sha256(identity.encode('utf-8')).hexdigest()[:16],
            'kind': 'history_summary', 'summary_kind': kind, 'provenance': 'simulation',
            'record_count': group['record_count'],
            'participants': participants[:PARTICIPANT_SAMPLE_LIMIT],
            'participant_count': len(participants),
            'participants_truncated': len(participants) > PARTICIPANT_SAMPLE_LIMIT,
            'locations': locations[:LOCATION_SAMPLE_LIMIT],
            'location_count': len(locations),
            'locations_truncated': len(locations) > LOCATION_SAMPLE_LIMIT,
        }
        if outcome is not None:
            summary['outcome'] = deepcopy(outcome)
        if group['times']:
            summary['first_time'] = min(group['times'])
            summary['last_time'] = max(group['times'])
        summaries.append(summary)

    return preserved + summaries + deepcopy(recent)
