"""Call the Jev typed-decision API without exposing world state or credentials."""

import json
import math
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROUTES = {
    'typesafe': ('https://api.typesafe.ai/v1/systemone', 'jev-latest'),
    'openrouter': ('https://openrouter.ai/api/alpha/decisions', 'typesafe/jev-1.13'),
}
RETRYABLE = {429, 500, 502, 503, 504, 524, 529}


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
                 timeout=30, max_attempts=3, transport=http_transport, sleep=time.sleep):
        if route not in ROUTES:
            raise ValueError('Unsupported Jev route')
        default_endpoint, default_model = ROUTES[route]
        endpoint = endpoint or default_endpoint
        target, expected = urlsplit(endpoint), urlsplit(default_endpoint)
        if (target.scheme != 'https' or target.hostname != expected.hostname or target.port not in (None, 443)
                or target.username or target.password or target.fragment):
            raise ValueError('Endpoint must use the selected provider HTTPS origin')
        if not 1 <= max_attempts <= 3 or timeout <= 0:
            raise ValueError('Invalid attempt limit or timeout')
        self.route, self.endpoint, self.model = route, endpoint, model or default_model
        self.api_key = api_key if api_key is not None else os.environ.get(
            'TYPESAFE_API_KEY' if route == 'typesafe' else 'OPENROUTER_API_KEY', '')
        self.timeout, self.max_attempts = timeout, max_attempts
        self.transport, self.sleep = transport, sleep

    def decide(self, request):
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
        if len(json.dumps(body, ensure_ascii=False).encode('utf-8')) > 3 * 25600:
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
            result = self._validate(request, criteria, payload, attempt)
            result['evidence']['question'] = body['questions']
            return result
        raise AssertionError('Unreachable retry state')

    def _validate(self, request, criteria, payload, attempts):
        try:
            model, usage = payload['model'], payload['usage']
            answer = payload['answers'][request['id']]
            choice, probabilities = answer['choice'], answer['probabilities']
            valid = (isinstance(model, str) and bool(model) and isinstance(usage, dict)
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
