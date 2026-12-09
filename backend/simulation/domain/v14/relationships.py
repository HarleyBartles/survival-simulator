"""Build and replay Jev's owner-specific relationship-importance updates."""

from copy import deepcopy
import math

from .person_state import CONTEXT_SEMANTICS_VERSION

IMPORTANCE_SCORE_CRITERIA = [
    '0: this person has no meaningful influence on my choices',
    '1: this person very rarely affects my choices',
    '2: this person has little influence on my choices',
    '3: this person sometimes affects my choices slightly',
    '4: this person has a modest influence on my choices',
    '5: this person has a noticeable but limited influence on my choices',
    '6: this person often matters when I choose what to do',
    '7: this person strongly shapes many of my choices',
    '8: this person is central to most of my choices',
    '9: this person is essential to nearly every important choice',
]


def _event_participants(event):
    data = event.get('data') or {}
    participants = set(event.get('actors') or [])
    for key in ('target', 'recipient', 'person_id'):
        value = data.get(key)
        if isinstance(value, str):
            participants.add(value)
    recipients = data.get('recipients', [])
    if isinstance(recipients, list):
        participants.update(value for value in recipients if isinstance(value, str))
    return participants


def build_relationship_update_requests(snapshot, resolved_state, decisions, events):
    """Create one private update packet per decision owner with observed relational outcomes."""
    if resolved_state.get('version') != 14:
        return []
    requests = []
    decisions_by_person = {decision.request['person_id']: decision for decision in decisions}
    for person_id in sorted(decisions_by_person):
        answer_evidence = (decisions_by_person[person_id].answer or {}).get('evidence') or {}
        if 'relationship_importance_update' in answer_evidence:
            continue
        before = snapshot['people'][person_id]
        after = resolved_state['people'][person_id]
        observed_ids = {item.get('event_id') for item in after.get('history', []) if item.get('event_id')}
        observed = [event for event in events if event.get('id') in observed_ids]
        relationships = {item['person_id']: item for item in before.get('relationships', [])
                         if isinstance(item.get('person_id'), str)}
        affected = {}
        for event in observed:
            participants = _event_participants(event)
            for target_id in sorted(participants.intersection(relationships)):
                if target_id == person_id:
                    continue
                affected.setdefault(target_id, []).append(event)
        if not affected:
            continue

        edge_questions = []
        observed_events = []
        applied_decisions = []
        for target_id in sorted(affected):
            relation = relationships[target_id]
            edge_questions.append({'owner_person_id': person_id, 'target_person_id': target_id,
                                  'kind': relation.get('kind', 'acquaintance'),
                                  'trust': relation.get('trust'),
                                  'importance': relation.get('importance', 0.5)})
            for event in affected[target_id]:
                if event not in observed_events:
                    observed_events.append(event)
                for actor_id in sorted(_event_participants(event)):
                    decision = decisions_by_person.get(actor_id)
                    if decision is not None:
                        row = {'person_id': actor_id, 'option_id': decision.answer['option_id'],
                               'outcome_event_id': event['id']}
                        if row not in applied_decisions:
                            applied_decisions.append(row)
        context = {
            'semantics': {'id': CONTEXT_SEMANTICS_VERSION,
                          'relationship_importance': 'owner-specific 0..1 influence of the target on the owner’s choices; not trust, probability, consent or mechanical authority',
                          'relationship_trust': 'directional opinion, independent of importance'},
            'owner': {'person_id': person_id,
                      'profile': deepcopy(decisions_by_person[person_id].request['context'].get('person', {}))},
            'relationships': edge_questions,
            'applied_decisions': applied_decisions,
            'observed_state_delta': deepcopy(observed_events),
        }
        questions = {}
        for edge in edge_questions:
            target_id = edge['target_person_id']
            gate_id, score_id = f'change_{target_id}', f'importance_{target_id}'
            questions[gate_id] = {'type': 'noul',
                'instructions': f"Did the observed outcomes materially change how much {target_id} influences {person_id}'s choices?",
                'criteria': {'true': 'The observed outcomes provide evidence for a meaningful change.',
                             'false': 'The outcomes do not provide evidence for a meaningful change.'}}
            questions[score_id] = {'type': 'score',
                'instructions': f"After these observed outcomes, how important is {target_id} to {person_id}'s future choices? Rate the updated absolute value, not a change amount.",
                'criteria': IMPORTANCE_SCORE_CRITERIA}
        requests.append({'id': f'weight-update:{person_id}:{resolved_state["time"]}',
                         'owner_person_id': person_id, 'context': context,
                         'questions': questions, 'edges': edge_questions,
                         'decision_request_id': decisions_by_person[person_id].request_id,
                         'source_event_ids': [event['id'] for event in observed_events]})
    return requests


def validate_weight_update(request, response, *, model, usage, attempts):
    """Validate independently gated edge changes and return replayable evidence."""
    answers = response.get('answers') if isinstance(response, dict) else None
    expected = set(request['questions'])
    if not isinstance(answers, dict) or set(answers).difference(expected):
        raise ValueError('weight-update response has unexpected questions')
    evidence = {'status': 'completed', 'model': model, 'usage': usage,
                'attempts': attempts, 'source_event_ids': list(request['source_event_ids']),
                'requested_edges': deepcopy(request['edges']), 'accepted_updates': [],
                'edge_results': []}
    for edge in request['edges']:
        target_id = edge['target_person_id']
        gate = answers.get(f'change_{target_id}')
        score_answer = answers.get(f'importance_{target_id}')
        old = edge['importance']
        result = {'target_person_id': target_id, 'old_importance': old}
        gate_value = gate.get('noul') if isinstance(gate, dict) and gate.get('type') == 'noul' else None
        if (isinstance(gate_value, bool) or not isinstance(gate_value, (int, float))
                or not math.isfinite(gate_value) or not 0 <= gate_value <= 1):
            result['status'] = 'invalid_gate'
        elif gate_value < 0.7:
            result['status'] = 'unchanged' if gate_value <= 0.3 else 'ambiguous'
            result['gate_probability'] = float(gate_value)
        else:
            score = score_answer.get('score') if isinstance(score_answer, dict) and score_answer.get('type') == 'score' else None
            if (isinstance(score, bool) or not isinstance(score, (int, float))
                    or not math.isfinite(score) or not 0 <= score <= 9):
                result['status'] = 'invalid_score'
                result['gate_probability'] = float(gate_value)
            else:
                new = round(float(score) / 9, 3)
                result.update({'status': 'updated' if new != old else 'unchanged',
                               'gate_probability': float(gate_value), 'new_importance': new})
                if new != old:
                    evidence['accepted_updates'].append({'target_person_id': target_id,
                        'old_importance': old, 'importance': new,
                        'source_event_ids': [event_id for event_id in request['source_event_ids']]})
        evidence['edge_results'].append(result)
    evidence['response'] = deepcopy(response)
    return evidence


def apply_recorded_updates(state, decisions, events):
    """Apply only persisted Jev answers and emit deterministic private history events."""
    for decision in sorted(decisions, key=lambda item: decision_person_id(item)):
        owner_id = decision_person_id(decision)
        evidence = ((decision.answer or {}).get('evidence') or {}).get('relationship_importance_update') or {}
        if evidence.get('status') != 'completed':
            continue
        person = state['people'].get(owner_id)
        if person is None:
            continue
        relations = {item['person_id']: item for item in person.get('relationships', [])
                     if isinstance(item.get('person_id'), str)}
        for update in evidence.get('accepted_updates', []):
            target_id = update.get('target_person_id')
            relation = relations.get(target_id)
            value = update.get('importance')
            old = update.get('old_importance')
            if (relation is None or relation.get('importance', 0.5) != old
                    or isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or not 0 <= value <= 1):
                raise ValueError('Recorded relationship importance update does not match state')
            relation['importance'] = round(float(value), 3)
            relation['importance_source'] = 'jev_observed_outcome'
            state['event_sequence'] = state.get('event_sequence', 0) + 1
            event_id = f"event-{state['event_sequence']}"
            event = {'id': event_id, 'moment': state['time'], 'kind': 'relationship_importance_updated',
                     'actors': [owner_id], 'location': person.get('location'),
                     'data': {'owner_person_id': owner_id, 'target_person_id': target_id,
                              'old_importance': old, 'importance': relation['importance'],
                              'source_event_ids': list(update.get('source_event_ids', [])),
                              'provenance': 'jev_observed_outcome'}}
            person.setdefault('history', []).append({'id': f'history-{event_id}', 'event_id': event_id,
                'time': state['time'], 'kind': 'relationship_importance_updated',
                'participants': [target_id], 'provenance': 'jev_observed_outcome',
                'description': 'Reconsidered how much another person shapes my choices',
                'source_event_ids': list(update.get('source_event_ids', []))})
            events.append(event)


def decision_person_id(decision):
    return decision.request.get('person_id', decision.request_id)
