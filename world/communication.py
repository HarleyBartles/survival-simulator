"""Bounded text generation for source-grounded simulation notices."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field

import httpx



MAX_NOTICE_WORDS = 24
MAX_NOTICE_OUTPUT_TOKENS = 80
LOCAL_NOTICE_MODEL = "qwen3.5:4b"
HOSTED_NOTICE_MODEL = "qwen/qwen3.5-9b"
HOSTED_NOTICE_URL = "https://openrouter.ai/api/v1/chat/completions"


@dataclass(frozen=True)
class NoticeGenerationAttempt:
    provider: str
    model: str
    status: str
    raw_response: str = ""
    text: str = ""
    error_code: str = ""
    elapsed_ms: int = 0
    usage: dict = field(default_factory=dict)


@dataclass(frozen=True)
class NoticeGenerationResult:
    text: str
    provider: str
    model: str
    prompt: str
    fallback_reason: str
    attempts: tuple[NoticeGenerationAttempt, ...]

    def as_payload(self):
        return {
            "text": self.text,
            "provider": self.provider,
            "model": self.model,
            "prompt": self.prompt,
            "fallback_reason": self.fallback_reason,
            "attempts": [asdict(attempt) for attempt in self.attempts],
            "word_count": len(self.text.split()),
        }


@dataclass(frozen=True)
class NoticeInterpretationResult:
    best_understanding: str
    uncertainty: float
    provider: str
    model: str
    prompt: str
    fallback_reason: str
    attempts: tuple[NoticeGenerationAttempt, ...]

    def as_payload(self):
        return {
            "best_understanding": self.best_understanding,
            "uncertainty": self.uncertainty,
            "provider": self.provider,
            "model": self.model,
            "prompt": self.prompt,
            "fallback_reason": self.fallback_reason,
            "attempts": [asdict(attempt) for attempt in self.attempts],
        }


@dataclass(frozen=True)
class NoticeCompositionResult:
    text: str
    phrase_ids: tuple[str, ...]
    provider: str
    model: str
    prompt: str
    fallback_reason: str
    attempts: tuple[NoticeGenerationAttempt, ...]


class NoticeGenerationError(Exception):
    def __init__(self, *, prompt, fallback_reason, attempts, ambiguous=False):
        super().__init__("No provider produced a structurally valid notice")
        self.prompt = prompt
        self.fallback_reason = fallback_reason
        self.attempts = tuple(attempts)
        self.ambiguous = ambiguous

    def as_payload(self):
        return {
            "prompt": self.prompt,
            "fallback_reason": self.fallback_reason,
            "attempts": [asdict(attempt) for attempt in self.attempts],
        }


def notice_prompt(claims):
    if not claims or any(not isinstance(claim, str) or not claim.strip() for claim in claims):
        raise ValueError("Notice wording requires at least one explicit source-grounded claim")
    claim_lines = "\n".join(f"- {claim}" for claim in claims)
    return (
        "Write one short notice for hotel guests using only the claims below. "
        f"Use no more than {MAX_NOTICE_WORDS} whitespace-delimited words. "
        "Do not add advice, causes, promises, times, or facts that are not in the claims. "
        "Return the notice wording only.\n\nClaims:\n" + claim_lines
    )


def _read_local_response(response):
    payload = response.json()
    text = payload.get("response") if isinstance(payload, dict) else None
    if not isinstance(text, str):
        raise ValueError("missing_text")
    return text


def _read_hosted_response(response):
    payload = response.json()
    try:
        text = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError("missing_text") from error
    if not isinstance(text, str):
        raise ValueError("missing_text")
    return text


def _usage(provider, response):
    try:
        payload = response.json()
    except (ValueError, json.JSONDecodeError):
        return {}
    if provider == "ollama":
        fields = ("prompt_eval_count", "eval_count", "total_duration", "load_duration",
                  "prompt_eval_duration", "eval_duration")
        return {field: payload[field] for field in fields if field in payload}
    value = payload.get("usage", {}) if isinstance(payload, dict) else {}
    return value if isinstance(value, dict) else {}


def _structural_error(text):
    if not text.strip():
        return "empty_output"
    if len(text.split()) > MAX_NOTICE_WORDS:
        return "word_limit_exceeded"
    return ""


def _interpretation_error(text):
    try:
        value = json.loads(text)
    except (ValueError, json.JSONDecodeError):
        return "invalid_interpretation_json"
    if not isinstance(value, dict) or set(value) != {"best_understanding", "uncertainty"}:
        return "invalid_interpretation_shape"
    understanding = value["best_understanding"]
    uncertainty = value["uncertainty"]
    if not isinstance(understanding, str) or not understanding.strip():
        return "empty_understanding"
    if (isinstance(uncertainty, bool) or not isinstance(uncertainty, (int, float))
            or not 0 <= uncertainty <= 1):
        return "invalid_uncertainty"
    return ""


def interpretation_prompt(raw_text, reader_context):
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise ValueError("Notice interpretation requires the text the reader actually saw")
    if any(not isinstance(item, str) or not item.strip() for item in reader_context):
        raise ValueError("Reader context must contain only non-empty known facts")
    facts = "\n".join(f"- {fact}" for fact in reader_context) or "- No relevant facts are known."
    return (
        "You are a hotel guest reading a notice. Interpret only its wording together with the reader's "
        "own facts below. Do not assume an author's hidden intention or unseen report. Return exactly one "
        "JSON object with keys best_understanding (one concise plain-language interpretation) and "
        "uncertainty (a number from 0 to 1, where 0 is certain and 1 is highly uncertain). "
        "Do not add claims unsupported by the wording or reader facts.\n\n"
        f"Reader's known facts:\n{facts}\n\nNotice wording:\n{raw_text}"
    )


def _generate_with_fallback(prompt, validator, *, max_tokens, local_url=None, local_model=None,
                             hosted_model=None, hosted_api_key=None, timeout=90, transport=None,
                             hosted_reasoning_effort=None):
    local_url = (local_url or os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")).rstrip("/")
    local_model = local_model or os.environ.get("NOTICE_TEXT_MODEL", LOCAL_NOTICE_MODEL)
    hosted_model = hosted_model or os.environ.get("NOTICE_HOSTED_MODEL", HOSTED_NOTICE_MODEL)
    if hosted_api_key is None:
        hosted_api_key = os.environ.get("OPENROUTER_API_KEY", "")
    attempts = []
    fallback_reason = ""

    with httpx.Client(transport=transport, follow_redirects=False, timeout=timeout) as client:
        response = None
        started = time.perf_counter()
        from world.provider_attempt_history import (
            finish_current_submission_sync, start_current_submission_sync,
        )
        local_submission = start_current_submission_sync(provider="ollama", model=local_model)
        try:
            response = client.post(
                f"{local_url}/api/generate",
                json={"model": local_model, "prompt": prompt, "stream": False,
                      "think": False,
                      "options": {"temperature": 0.7, "num_predict": max_tokens}},
            )
            response.raise_for_status()
            text = _read_local_response(response)
            raw_response = response.content.decode("utf-8", errors="replace")
            error_code = validator(text)
            finish_current_submission_sync(
                local_submission, provider="ollama",
                status="invalid_response" if error_code else "answered",
                error_code=error_code or "",
                elapsed_ms=int((time.perf_counter() - started) * 1000),
                input_tokens=_usage("ollama", response).get("input_tokens"),
                output_tokens=_usage("ollama", response).get("output_tokens"),
            )
            attempts.append(NoticeGenerationAttempt(
                provider="ollama", model=local_model,
                status="invalid" if error_code else "success",
                raw_response=raw_response, text=text, error_code=error_code,
                elapsed_ms=max(0, int((time.perf_counter() - started) * 1000)),
                usage=_usage("ollama", response),
            ))
            if not error_code:
                return NoticeGenerationResult(text=text.strip(), provider="ollama", model=local_model,
                                              prompt=prompt, fallback_reason="", attempts=tuple(attempts))
            fallback_reason = f"local_{error_code}"
        except httpx.HTTPStatusError as error:
            code = f"http_{error.response.status_code}"
            finish_current_submission_sync(
                local_submission, provider="ollama", status="provider_error", error_code="provider_error",
                elapsed_ms=int((time.perf_counter() - started) * 1000),
            )
            attempts.append(NoticeGenerationAttempt(
                provider="ollama", model=local_model, status="failed",
                raw_response=error.response.content.decode("utf-8", errors="replace"), error_code=code,
                elapsed_ms=max(0, int((time.perf_counter() - started) * 1000)),
                usage=_usage("ollama", error.response),
            ))
            fallback_reason = f"local_{code}"
        except (httpx.HTTPError, ValueError, json.JSONDecodeError) as error:
            code = str(error) if isinstance(error, ValueError) else "provider_error"
            pre_send = isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout))
            ambiguous = isinstance(error, httpx.HTTPError) and not pre_send
            finish_current_submission_sync(
                local_submission, provider="ollama",
                status=("ambiguous" if ambiguous else
                        "cancelled_before_send" if pre_send else "invalid_response"),
                error_code=("ambiguous_provider_outcome" if ambiguous else
                            "network" if pre_send else "invalid_response"),
                elapsed_ms=int((time.perf_counter() - started) * 1000),
            )
            attempts.append(NoticeGenerationAttempt(
                provider="ollama", model=local_model, status="failed",
                raw_response=(response.content.decode("utf-8", errors="replace") if response else ""),
                error_code=code,
                elapsed_ms=max(0, int((time.perf_counter() - started) * 1000)),
                usage=_usage("ollama", response) if response else {},
            ))
            if ambiguous:
                raise NoticeGenerationError(
                    prompt=prompt, fallback_reason="local_ambiguous_delivery", attempts=attempts,
                    ambiguous=True,
                ) from error
            fallback_reason = "local_connection_failed_before_send" if pre_send else f"local_{code}"

        if not hosted_api_key:
            attempts.append(NoticeGenerationAttempt(
                provider="openrouter", model=hosted_model, status="failed",
                error_code="missing_api_key",
            ))
            raise NoticeGenerationError(prompt=prompt, fallback_reason=fallback_reason,
                                        attempts=attempts)

        body = {
            "model": hosted_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.7,
            "max_tokens": max_tokens,
        }
        if hosted_reasoning_effort is not None and hosted_model == HOSTED_NOTICE_MODEL:
            body["reasoning_effort"] = hosted_reasoning_effort
        response = None
        started = time.perf_counter()
        hosted_submission = start_current_submission_sync(provider="openrouter", model=hosted_model)
        try:
            response = client.post(
                HOSTED_NOTICE_URL, json=body,
                headers={"Authorization": f"Bearer {hosted_api_key}",
                         "Content-Type": "application/json"},
            )
            response.raise_for_status()
            text = _read_hosted_response(response)
            raw_response = response.content.decode("utf-8", errors="replace")
            error_code = validator(text)
            finish_current_submission_sync(
                hosted_submission, provider="openrouter",
                status="invalid_response" if error_code else "answered",
                error_code=error_code or "",
                elapsed_ms=int((time.perf_counter() - started) * 1000),
                input_tokens=_usage("openrouter", response).get("input_tokens"),
                output_tokens=_usage("openrouter", response).get("output_tokens"),
            )
            attempts.append(NoticeGenerationAttempt(
                provider="openrouter", model=hosted_model,
                status="invalid" if error_code else "success",
                raw_response=raw_response, text=text, error_code=error_code,
                elapsed_ms=max(0, int((time.perf_counter() - started) * 1000)),
                usage=_usage("openrouter", response),
            ))
            if not error_code:
                return NoticeGenerationResult(text=text.strip(), provider="openrouter", model=hosted_model,
                                              prompt=prompt, fallback_reason=fallback_reason,
                                              attempts=tuple(attempts))
            fallback_reason = f"{fallback_reason};hosted_{error_code}"
        except httpx.HTTPStatusError as error:
            code = f"http_{error.response.status_code}"
            finish_current_submission_sync(
                hosted_submission, provider="openrouter", status="provider_error", error_code="provider_error",
                elapsed_ms=int((time.perf_counter() - started) * 1000),
            )
            attempts.append(NoticeGenerationAttempt(
                provider="openrouter", model=hosted_model, status="failed",
                raw_response=error.response.content.decode("utf-8", errors="replace"), error_code=code,
                elapsed_ms=max(0, int((time.perf_counter() - started) * 1000)),
                usage=_usage("openrouter", error.response),
            ))
            fallback_reason = f"{fallback_reason};hosted_{code}"
        except (httpx.HTTPError, ValueError, json.JSONDecodeError) as error:
            code = str(error) if isinstance(error, ValueError) else "provider_error"
            ambiguous = isinstance(error, httpx.HTTPError)
            finish_current_submission_sync(
                hosted_submission, provider="openrouter",
                status="ambiguous" if ambiguous else "invalid_response",
                error_code="ambiguous_provider_outcome" if ambiguous else "invalid_response",
                elapsed_ms=int((time.perf_counter() - started) * 1000),
            )
            attempts.append(NoticeGenerationAttempt(
                provider="openrouter", model=hosted_model, status="failed",
                raw_response=(response.content.decode("utf-8", errors="replace") if response else ""),
                error_code=code,
                elapsed_ms=max(0, int((time.perf_counter() - started) * 1000)),
                usage=_usage("openrouter", response) if response else {},
            ))
            if ambiguous:
                raise NoticeGenerationError(
                    prompt=prompt, fallback_reason=f"{fallback_reason};hosted_ambiguous_delivery",
                    attempts=attempts, ambiguous=True,
                ) from error
            fallback_reason = f"{fallback_reason};hosted_{code}"

    raise NoticeGenerationError(prompt=prompt, fallback_reason=fallback_reason, attempts=attempts)


def generate_notice(claims, *, local_url=None, local_model=None, hosted_model=None,
                    hosted_api_key=None, timeout=90, transport=None):
    """Try local Qwen once, then the configured hosted Qwen once on failure."""
    prompt = notice_prompt(claims)
    return _generate_with_fallback(
        prompt, _structural_error, max_tokens=MAX_NOTICE_OUTPUT_TOKENS,
        local_url=local_url, local_model=local_model, hosted_model=hosted_model,
        hosted_api_key=hosted_api_key, timeout=timeout, transport=transport,
        # This short text task otherwise spends the small output budget on
        # reasoning and can return finish_reason=length without notice text.
        hosted_reasoning_effort="none",
    )


NOTICE_CLAIM_PHRASES = {
    "restaurant_meal_service_unavailable": {
        "status.breakfast_unavailable": "Breakfast service is unavailable.",
        "status.restaurant_cannot_serve": "The restaurant cannot serve breakfast.",
    },
    "head_chef_reported_food_shortage": {
        "source.chef_reports_shortage": (
            "The Head Chef reports the kitchen has run out of food."
        ),
        "source.shortage_attributed_to_chef": (
            "The kitchen has run out of food, according to the Head Chef."
        ),
    },
    "reopening_time_unknown": {
        "reopening.time_unknown": "No restock or reopening time is known.",
        "reopening.resume_time_unknown": "We do not know when service will resume.",
    },
}


def notice_composition_prompt(claim_ids, audience):
    if not isinstance(claim_ids, (list, tuple)) or not claim_ids:
        raise ValueError("Notice wording requires at least one supported claim ID")
    if any(not isinstance(claim_id, str) or claim_id not in NOTICE_CLAIM_PHRASES
           for claim_id in claim_ids):
        raise ValueError("Notice wording contains an unsupported claim ID")
    if len(set(claim_ids)) != len(claim_ids):
        raise ValueError("Notice wording cannot repeat a claim ID")
    audience_guidance = {
        "public": "for hotel guests",
        "staff": "for hotel staff",
        "shared": ("for a shared hotel audience spanning guests and staff; "
                   "avoid wording addressed only to either group"),
    }
    if audience not in audience_guidance:
        raise ValueError("Notice wording audience must be public, staff, or shared")

    allowed = {
        phrase_id: phrase
        for claim_id in claim_ids
        for phrase_id, phrase in NOTICE_CLAIM_PHRASES[claim_id].items()
    }
    phrases = "\n".join(f'- {phrase_id}: "{phrase}"' for phrase_id, phrase in allowed.items())
    return (
        f"Compose a concise hotel notice {audience_guidance[audience]} using only the approved phrase IDs. "
        "Return exactly one JSON object with one key, phrase_ids, whose value is a JSON array. "
        "Select exactly one phrase ID for each required claim, do not repeat a claim, and order the "
        "selected phrases into a readable notice. Do not return wording, facts, or other keys. "
        f"Audience: {audience}. Required claim IDs: {json.dumps(list(claim_ids))}. "
        f"Approved phrase IDs and exact wording:\n{phrases}"
    )


def _notice_composition_error(text, claim_ids):
    try:
        payload = json.loads(text)
    except (TypeError, json.JSONDecodeError):
        return "invalid_phrase_composition_json"
    if not isinstance(payload, dict) or set(payload) != {"phrase_ids"}:
        return "invalid_phrase_composition_shape"
    phrase_ids = payload["phrase_ids"]
    if not isinstance(phrase_ids, list) or any(not isinstance(item, str) for item in phrase_ids):
        return "invalid_phrase_ids"
    if len(phrase_ids) != len(claim_ids) or len(set(phrase_ids)) != len(phrase_ids):
        return "phrase_claim_coverage_mismatch"

    phrase_claims = {
        phrase_id: claim_id
        for claim_id in claim_ids
        for phrase_id in NOTICE_CLAIM_PHRASES[claim_id]
    }
    selected_claims = [phrase_claims.get(phrase_id) for phrase_id in phrase_ids]
    unsupported = (any(claim_id is None for claim_id in selected_claims)
                   or set(selected_claims) != set(claim_ids)
                   or len(selected_claims) != len(set(selected_claims)))
    if unsupported:
        return "unsupported_or_duplicate_phrase_id"
    phrase_to_text = {
        phrase_id: phrase
        for claim_id in claim_ids
        for phrase_id, phrase in NOTICE_CLAIM_PHRASES[claim_id].items()
    }
    rendered = " ".join(phrase_to_text[phrase_id] for phrase_id in phrase_ids)
    if len(rendered.split()) > MAX_NOTICE_WORDS:
        return "word_limit_exceeded"
    return ""


def generate_notice_composition(claim_ids, audience, *, local_url=None, local_model=None,
                                hosted_model=None, hosted_api_key=None, timeout=90, transport=None):
    """Ask Qwen to compose only by selecting approved, claim-linked phrase atoms."""
    prompt = notice_composition_prompt(claim_ids, audience)
    generated = _generate_with_fallback(
        prompt, lambda text: _notice_composition_error(text, claim_ids),
        max_tokens=MAX_NOTICE_OUTPUT_TOKENS, local_url=local_url, local_model=local_model,
        hosted_model=hosted_model, hosted_api_key=hosted_api_key, timeout=timeout,
        transport=transport, hosted_reasoning_effort="none",
    )
    phrase_ids = tuple(json.loads(generated.text)["phrase_ids"])
    phrase_to_text = {
        phrase_id: phrase
        for claim_id in claim_ids
        for phrase_id, phrase in NOTICE_CLAIM_PHRASES[claim_id].items()
    }
    return NoticeCompositionResult(
        text=" ".join(phrase_to_text[phrase_id] for phrase_id in phrase_ids),
        phrase_ids=phrase_ids, provider=generated.provider, model=generated.model,
        prompt=generated.prompt, fallback_reason=generated.fallback_reason,
        attempts=generated.attempts,
    )


def generate_notice_distribution(mode, board_assignments, *, board_audiences=None,
                                 local_url=None, local_model=None, hosted_model=None,
                                 hosted_api_key=None, timeout=90, transport=None):
    """Compose a selected board set without choosing its boards or source claims."""
    if mode not in ("none", "mirror", "per_board"):
        raise ValueError("Notice distribution mode must be none, mirror, or per_board")
    if not isinstance(board_assignments, (list, tuple)):
        raise ValueError("Notice board assignments must be an ordered sequence")

    assignments = []
    seen_board_ids = set()
    for assignment in board_assignments:
        if not isinstance(assignment, (list, tuple)) or len(assignment) != 2:
            raise ValueError("Each notice board assignment requires board ID and claim IDs")
        board_id, claim_ids = assignment
        if not isinstance(board_id, str) or not board_id.strip():
            raise ValueError("Notice board assignment requires a non-empty board ID")
        if board_id in seen_board_ids:
            raise ValueError("Notice distribution cannot assign a board more than once")
        seen_board_ids.add(board_id)
        if not isinstance(board_audiences, Mapping) or board_id not in board_audiences:
            raise ValueError("Notice board must exist in the canonical audience registry")
        audience = board_audiences[board_id]
        # Validate the registry-derived audience and supported, non-repeated claim IDs
        # before any provider call. Callers cannot override a board's fixed audience.
        notice_composition_prompt(claim_ids, audience)
        assignments.append((board_id, audience, tuple(claim_ids)))

    assignments.sort(key=lambda item: item[0])
    if mode == "none":
        if assignments:
            raise ValueError("No-post distribution cannot include board assignments")
        return {}
    if not assignments:
        raise ValueError("Notice distribution requires at least one selected board")

    claim_bundles = {claim_ids for _, _, claim_ids in assignments}
    generation_options = {
        "local_url": local_url,
        "local_model": local_model,
        "hosted_model": hosted_model,
        "hosted_api_key": hosted_api_key,
        "timeout": timeout,
        "transport": transport,
    }
    if mode == "mirror":
        if len(claim_bundles) != 1:
            raise ValueError("Mirrored boards must use the same approved claim bundle")
        audiences = {audience for _, audience, _ in assignments}
        audience = next(iter(audiences)) if len(audiences) == 1 else "shared"
        claim_ids = list(assignments[0][2])
        composition = generate_notice_composition(claim_ids, audience, **generation_options)
        return {board_id: composition for board_id, _, _ in assignments}

    if len(assignments) > 1 and len(claim_bundles) == 1:
        raise ValueError("Per-board distribution requires at least two distinct claim bundles")
    return {
        board_id: generate_notice_composition(
            list(claim_ids), audience, **generation_options,
        )
        for board_id, audience, claim_ids in assignments
    }


def interpret_notice(raw_text, reader_context, *, local_url=None, local_model=None, hosted_model=None,
                     hosted_api_key=None, timeout=90, transport=None):
    prompt = interpretation_prompt(raw_text, reader_context)
    generated = _generate_with_fallback(
        prompt, _interpretation_error, max_tokens=180,
        local_url=local_url, local_model=local_model, hosted_model=hosted_model,
        hosted_api_key=hosted_api_key, timeout=timeout, transport=transport,
    )
    interpretation = json.loads(generated.text)
    return NoticeInterpretationResult(
        best_understanding=interpretation["best_understanding"].strip(),
        uncertainty=float(interpretation["uncertainty"]), provider=generated.provider,
        model=generated.model, prompt=generated.prompt,
        fallback_reason=generated.fallback_reason, attempts=generated.attempts,
    )
