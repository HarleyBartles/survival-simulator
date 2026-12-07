"""Call the Jev typed-decision API without exposing world state or credentials."""

import json
import math
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .batching_eval.packets import PacketTooLarge, build_score_packets
from .context_candidates import (build_compact_rankable_context,
    build_lossless_compact_context, build_rankable_context)
from .domain.versions import CURRENT_SIMULATION_VERSION, functions_for_version

ROUTES = {
    'typesafe': ('https://api.typesafe.ai/v1/systemone', 'jev-latest'),
    'openrouter': ('https://openrouter.ai/api/alpha/decisions', 'typesafe/jev-1.13'),
}
RETRYABLE = {429, 500, 502, 503, 504, 524, 529}
SCORE_ROUNDING_TOLERANCE = 0.035
MAX_CONTEXT_RATING_PACKETS = 8


class JevError(Exception):
    def __init__(self, code, message, attempts=0, status=None):
        super().__init__(message)
        self.code = code
        self.attempts = attempts
        self.status = status


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_transport(endpoint, body, headers, timeout):
    request = Request(endpoint, data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
                      headers=headers, method='POST')
    try:
        with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode('utf-8'))
    except HTTPError as error:
        return error.code, None
    except (URLError, TimeoutError, OSError) as error:
        raise TimeoutError('Provider transport failed') from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise JevError('invalid_answer', 'Provider returned unreadable JSON') from error


class JevClient:
    def __init__(self, route='openrouter', api_key=None, endpoint=None, model=None,
                 timeout=30, max_attempts=3, request_byte_limit=3 * 25600,
                 transport=http_transport, sleep=time.sleep):
        if route not in ROUTES:
            raise ValueError('Unsupported Jev route')
        default_endpoint, default_model = ROUTES[route]
        endpoint = endpoint or default_endpoint
        target, expected = urlsplit(endpoint), urlsplit(default_endpoint)
        if (target.scheme != 'https' or target.hostname != expected.hostname or target.port not in (None, 443)
                or target.username or target.password or target.fragment):
            raise ValueError('Endpoint must use the selected provider HTTPS origin')
        if not 1 <= max_attempts <= 3 or timeout <= 0 or request_byte_limit <= 0:
            raise ValueError('Invalid attempt limit or timeout')
        self.route, self.endpoint, self.model = route, endpoint, model or default_model
        self.api_key = api_key if api_key is not None else os.environ.get(
            'TYPESAFE_API_KEY' if route == 'typesafe' else 'OPENROUTER_API_KEY', '')
        self.timeout, self.max_attempts = timeout, max_attempts
        self.request_byte_limit = request_byte_limit
        self.transport, self.sleep = transport, sleep

    def decide(self, request):
        context = request.get('context') or {}
        versioned_context = ('simulation_version' in request or 'context_semantics_version' in request
                             or 'decision_contract' in context)
        if versioned_context and request.get('decision_context_mode') != 'jev_score_v1':
            self._validate_context_contract(request)
        if request.get('decision_context_mode') == 'jev_score_v1':
            return self._decide_with_ranked_context(request)
        return self._decide_choice(request)

    def update_relationship_importance(self, request):
        """Ask Jev whether observed outcomes change the owner's directed relationship weights."""
        questions = request['questions']
        if not questions:
            raise JevError('invalid_request', 'A relationship update requires at least one affected edge')
        body = {'model': self.model, 'state': json.dumps(request['context'], ensure_ascii=False),
                'questions': questions}
        payload, attempts = self._post(body)
        try:
            model, usage = payload['model'], payload['usage']
            if not isinstance(model, str) or not model or not isinstance(usage, dict):
                raise ValueError
            version = request.get('simulation_version', CURRENT_SIMULATION_VERSION)
            validator = functions_for_version(version)['validate_weight_update']
            evidence = validator(request, payload, model=model, usage=usage, attempts=attempts)
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise JevError('invalid_answer', 'Jev returned an invalid relationship weight update', attempts) from error
        evidence.update({'provider': 'jev', 'route': self.route, 'request_id': request['id']})
        return evidence

    def decide_ranked_context(self, request):
        """Explicitly evaluate a full-context ranking request offline."""
        return self._decide_with_ranked_context(request)

    def _decide_with_ranked_context(self, request):
        ranked_request, rating = self.rate_ranked_context(request)
        answer = self._decide_choice(ranked_request)
        if rating['model'] and answer['evidence']['model'] != rating['model']:
            raise JevError('invalid_answer', 'Jev changed model between context rating and action choice',
                           answer['evidence']['attempts'])
        answer['evidence']['attempts'] += rating['attempts']
        answer['evidence']['choice_context'] = ranked_request['context']
        answer['evidence']['selected_candidate_ids'] = rating['selected_candidate_ids']
        answer['evidence']['context_rating'] = rating
        return answer

    @staticmethod
    def _validate_context_contract(request):
        version = request.get('simulation_version')
        if type(version) is int and version == 5:
            # Frozen v5 requests are retained for offline evaluation only. The live
            # simulation registry intentionally accepts only its current snapshot.
            from .domain.v5.person_state import CONTEXT_SEMANTICS_VERSION as expected_semantics
            expected_mode = 'jev_score_v1'
        else:
            try:
                domain = functions_for_version(version)
            except ValueError as error:
                raise JevError('context_version_mismatch', str(error)) from error
            expected_semantics = domain['context_semantics_version']
            expected_mode = domain['decision_context_mode']
        contract = (request.get('context') or {}).get('decision_contract')
        if (request.get('decision_context_mode') != expected_mode
                or request.get('context_semantics_version') != expected_semantics
                or not isinstance(contract, dict)
                or contract.get('id') != expected_semantics
                or contract.get('simulation_version') != version):
            raise JevError('context_version_mismatch',
                           'Decision request version, mode and person-state semantics do not match')

    def rate_ranked_context(self, request):
        """Score every context candidate and return the mapped top-20 Choice context."""
        return self._rate_ranked_context(request, build_rankable_context)

    def rate_ranked_context_variant(self, request, variant, recent_history=5):
        """Evaluation-only candidate representation hook; production callers use the raw method."""
        builders = {
            'raw_current': build_rankable_context,
            'compact_lossless': build_lossless_compact_context,
            'compact_history': lambda context, options: build_compact_rankable_context(
                context, options, recent_history=recent_history),
        }
        if variant not in builders:
            raise ValueError(f'Unsupported context candidate variant: {variant}')
        return self._rate_ranked_context(request, builders[variant])

    def decide_ranked_context_variant(self, request, variant, recent_history=5):
        """Run an evaluation-only candidate arm through Jev Score and Choice."""
        ranked_request, rating = self.rate_ranked_context_variant(request, variant, recent_history)
        answer = self._decide_choice(ranked_request)
        if rating['model'] and answer['evidence']['model'] != rating['model']:
            raise JevError('invalid_answer', 'Jev changed model between context rating and action choice',
                           answer['evidence']['attempts'])
        answer['evidence']['attempts'] += rating['attempts']
        answer['evidence']['choice_context'] = ranked_request['context']
        answer['evidence']['selected_candidate_ids'] = rating['selected_candidate_ids']
        answer['evidence']['context_rating'] = rating
        return answer

    def _rate_ranked_context(self, request, candidate_builder):
        self._validate_context_contract(request)
        envelope, candidates = candidate_builder(request['context'], request['options'])
        packets = build_score_packets(envelope, candidates, self.request_byte_limit, self.model)
        if len(packets) > MAX_CONTEXT_RATING_PACKETS:
            raise JevError(
                'context_limit',
                f'Context rating needs {len(packets)} Score packets, exceeding '
                f'the maximum of {MAX_CONTEXT_RATING_PACKETS}',
            )
        all_scores, chunks, attempts = [], [], 0
        returned_model = None
        for packet in packets:
            payload, count = self._post(packet['body'])
            attempts += count
            model, scores = self._validate_scores(packet, payload, count)
            if returned_model is not None and returned_model != model:
                raise JevError('invalid_answer', 'Jev changed model between context-rating chunks', count)
            returned_model = model
            all_scores.extend(scores)
            chunks.append({'model': model, 'usage': payload['usage'], 'attempts': count,
                           'candidate_ids': list(packet['candidate_to_question'].values()),
                           'question_to_candidate': packet['candidate_to_question'],
                           'response': payload})

        candidate_by_id = {item['id']: item for item in candidates}
        ranked = sorted(all_scores, key=lambda item: (
            -item['score'],
            -(candidate_by_id[item['candidate_id']].get('time')
              if isinstance(candidate_by_id[item['candidate_id']].get('time'), (int, float)) else -1),
            item['candidate_id']))
        selected = [candidate_by_id[item['candidate_id']] for item in ranked[:20]]
        choice_context = {'decision_envelope': envelope, 'selected_context': selected}
        rating = {
            'provider': 'jev', 'model': returned_model or self.model,
            'candidate_count': len(candidates), 'scores': ranked, 'chunks': chunks,
            'attempts': attempts, 'selected_candidate_ids': [item['id'] for item in selected],
        }
        return {**request, 'context': choice_context}, rating

    def _validate_scores(self, packet, payload, attempts):
        question_ids = set(packet['candidate_to_question'])
        try:
            model, usage, answers = payload['model'], payload['usage'], payload['answers']
            valid = (isinstance(model, str) and bool(model) and isinstance(usage, dict)
                     and isinstance(answers, dict) and set(answers) == question_ids)
            scores = []
            if valid:
                for question_id, candidate_id in packet['candidate_to_question'].items():
                    target = candidate_id
                    if isinstance(target, dict):
                        candidate_id = target['candidate_id']
                    answer = answers[question_id]
                    probabilities = answer['probabilities']
                    expected_levels = {str(index) for index in range(len(packet['questions'][question_id]['criteria']))}
                    score, confidence = answer['score'], answer['confidence']
                    valid_answer = (answer['type'] == 'score' and set(probabilities) == expected_levels
                                    and isinstance(score, (int, float)) and not isinstance(score, bool)
                                    and math.isfinite(score) and 0 <= score <= len(expected_levels) - 1
                                    and isinstance(confidence, (int, float)) and not isinstance(confidence, bool)
                                    and math.isfinite(confidence) and 0 <= confidence <= 1
                                    and all(isinstance(value, (int, float)) and not isinstance(value, bool)
                                            and math.isfinite(value) and 0 <= value <= 1
                                            for value in probabilities.values())
                                    and abs(sum(probabilities.values()) - 1) <= 0.01)
                    weighted_score = sum(int(level) * probability
                                         for level, probability in probabilities.items())
                    valid_answer = valid_answer and abs(score - weighted_score) <= SCORE_ROUNDING_TOLERANCE
                    if not valid_answer:
                        valid = False
                        break
                    scores.append({'candidate_id': candidate_id, 'score': float(score),
                                   'confidence': float(confidence),
                                   'probabilities': {key: float(value) for key, value in probabilities.items()},
                                   **({'request_id': target['request_id'], 'person_id': target['person_id']}
                                      if isinstance(target, dict) else {})})
        except (KeyError, TypeError, AttributeError, ValueError):
            valid, scores = False, []
        if not valid:
            raise JevError('invalid_answer', 'Jev returned incomplete or invalid context ratings', attempts)
        return model, scores

    def rate_packet(self, packet):
        """Execute one Score packet for the offline evaluator, without applying its result."""
        payload, attempts = self._post(packet['body'])
        model, scores = self._validate_scores(packet, payload, attempts)
        return {'model': model, 'scores': scores, 'usage': payload['usage'],
                'attempts': attempts, 'response': payload}

    def decide_many(self, packet):
        """Execute a grouped Choice packet for offline evaluation only."""
        expected = set(packet['question_to_request'])
        try:
            payload, attempts = self._post(packet['body'])
            model, usage, answers = payload['model'], payload['usage'], payload['answers']
            valid = (isinstance(model, str) and bool(model) and isinstance(usage, dict)
                     and isinstance(answers, dict) and set(answers) == expected)
            results = {}
            if valid:
                for question_id, request_id in packet['question_to_request'].items():
                    answer = answers[question_id]
                    criteria = packet['questions'][question_id]['criteria']
                    choice, probabilities = answer['choice'], answer['probabilities']
                    confidence = answer.get('confidence')
                    valid_answer = (answer['type'] == 'choice' and choice in criteria
                        and isinstance(probabilities, dict) and set(probabilities) == set(criteria)
                        and all(isinstance(value, (int, float)) and not isinstance(value, bool)
                                and math.isfinite(value) and 0 <= value <= 1
                                for value in probabilities.values())
                        and abs(sum(probabilities.values()) - 1) <= 0.01)
                    if confidence is not None:
                        valid_answer = valid_answer and isinstance(confidence, (int, float)) and not isinstance(confidence, bool) and math.isfinite(confidence) and 0 <= confidence <= 1
                    if not valid_answer:
                        valid = False
                        break
                    results[request_id] = {'option_id': choice,
                                           'probabilities': probabilities,
                                           'confidence': confidence}
        except (JevError, KeyError, TypeError, AttributeError):
            raise
        if not valid:
            raise JevError('invalid_answer', 'Jev returned incomplete or invalid grouped choices', attempts)
        return {'answers': results, 'evidence': {'provider': 'jev', 'route': self.route,
                'model': model, 'usage': usage, 'attempts': attempts, 'response': payload,
                'question_to_request': packet['question_to_request']}}

    def _decide_choice(self, request):
        options = request['options']
        if not options or len({item['id'] for item in options}) != len(options):
            raise JevError('invalid_request', 'Choice options must be nonempty and distinct')
        if len(options) <= 255:
            return self._decide_single(request)

        # Jev supports at most 255 choices. Group by action and, for a
        # communication, recipient; every offered action remains reachable.
        groups = {}
        for option in options:
            parts = option['id'].split(':')
            key = ':'.join(parts[:2]) if parts[0] == 'share' and len(parts) > 1 else parts[0]
            groups.setdefault(key, []).append(option)
        nodes = []
        for key, members in groups.items():
            for offset in range(0, len(members), 200):
                chunk = members[offset:offset + 200]
                examples = '; '.join(item['label'][:120] for item in chunk[:2])
                nodes.append({'label': f'{key}: {len(chunk)} choices, including {examples}', 'options': chunk})
        while len(nodes) > 255:
            nodes = [{'label': f"Choices including {chunk[0]['label']} and {len(chunk) - 1} other groups",
                      'children': chunk} for offset in range(0, len(nodes), 200)
                     if (chunk := nodes[offset:offset + 200])]
        stages = []
        while True:
            group_request = {**request, 'id': f"{request['id']}:stage{len(stages)}",
                             'options': [{'id': f'group_{index}', 'label': node['label']}
                                         for index, node in enumerate(nodes)]}
            selected = self._decide_single(group_request)
            stages.append(selected['evidence'])
            chosen = nodes[int(selected['option_id'].removeprefix('group_'))]
            if 'children' in chosen:
                nodes = chosen['children']
                continue
            final = self._decide_single({**request, 'options': chosen['options']})
            stages.append(final['evidence'])
            final['evidence'] = {**final['evidence'], 'attempts': sum(stage['attempts'] for stage in stages),
                                 'stages': stages}
            return final

    @staticmethod
    def choice_request_count(options):
        """Worst-case Choice calls, including the existing staged path above 255 options."""
        if len(options) <= 255:
            return 1
        groups = {}
        for option in options:
            parts = option['id'].split(':')
            key = ':'.join(parts[:2]) if parts[0] == 'share' and len(parts) > 1 else parts[0]
            groups.setdefault(key, []).append(option)
        nodes = sum((len(members) + 199) // 200 for members in groups.values())
        extra_levels = 0
        while nodes > 255:
            nodes = (nodes + 199) // 200
            extra_levels += 1
        return 2 + extra_levels

    def _decide_single(self, request):
        options = request['options']
        criteria = {item['id']: item['label'] for item in options}
        if not self.api_key:
            raise JevError('authentication', 'Jev API key is not configured')
        if len(criteria) != len(options) or not 1 <= len(criteria) <= 255:
            raise JevError('invalid_request', 'A choice requires 1 to 255 distinct options')
        body = {'model': self.model, 'state': json.dumps(request['context'], ensure_ascii=False),
                'questions': {request['id']: {'type': 'choice',
                    'instructions': 'Given this person, their knowledge and circumstances, which action do they choose now?',
                    'criteria': criteria}}}
        # Sheg reserves 20% of the documented context and estimates one token per 3 UTF-8 bytes.
        payload, attempt = self._post(body)
        result = self._validate(request, criteria, payload, attempt)
        result['evidence']['question'] = body['questions']
        return result

    def _post(self, body):
        if not self.api_key:
            raise JevError('authentication', 'Jev API key is not configured')
        if len(json.dumps(body, ensure_ascii=False).encode('utf-8')) > self.request_byte_limit:
            raise JevError('invalid_request', 'Estimated decision context exceeds the supported limit')
        headers = {'Authorization': f'Bearer {self.api_key}', 'Content-Type': 'application/json'}
        for attempt in range(1, self.max_attempts + 1):
            try:
                status, payload = self.transport(self.endpoint, body, headers, self.timeout)
            except JevError as error:
                if not error.attempts:
                    error.attempts = attempt
                raise
            except (TimeoutError, OSError):
                if attempt < self.max_attempts:
                    self.sleep(min(0.05 * 2 ** (attempt - 1), 1.0))
                    continue
                raise JevError('provider_unavailable', 'Jev transport failed', attempt) from None
            if status in RETRYABLE and attempt < self.max_attempts:
                self.sleep(min(0.05 * 2 ** (attempt - 1), 1.0))
                continue
            if status in (401, 403):
                raise JevError('authentication', f'Jev authentication failed (HTTP {status})', attempt, status)
            if status != 200:
                raise JevError('provider_unavailable', f'Jev request failed (HTTP {status})', attempt, status)
            return payload, attempt
        raise AssertionError('Unreachable retry state')

    def _validate(self, request, criteria, payload, attempts):
        try:
            model, usage = payload['model'], payload['usage']
            answer = payload['answers'][request['id']]
            choice, probabilities = answer['choice'], answer['probabilities']
            valid = (isinstance(model, str) and bool(model) and isinstance(usage, dict)
                     and set(payload['answers']) == {request['id']}
                     and answer['type'] == 'choice' and choice in criteria
                     and isinstance(probabilities, dict) and set(probabilities) == set(criteria)
                     and all(isinstance(value, (int, float)) and not isinstance(value, bool)
                             and math.isfinite(value) and 0 <= value <= 1 for value in probabilities.values())
                     and abs(sum(probabilities.values()) - 1) <= 0.01)
            confidence = answer.get('confidence')
            if confidence is not None:
                valid = valid and isinstance(confidence, (int, float)) and not isinstance(confidence, bool) and math.isfinite(confidence) and 0 <= confidence <= 1
        except (KeyError, TypeError, AttributeError):
            valid = False
        if not valid:
            raise JevError('invalid_answer', 'Jev returned an invalid choice or probability distribution', attempts)
        return {'request_id': request['id'], 'option_id': choice,
                'evidence': {'provider': 'jev', 'route': self.route, 'model': model,
                             'attempts': attempts, 'usage': usage, 'response': payload}}
