"""Versioned, application-owned writing guidance for simulation notices."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass


@dataclass(frozen=True)
class NoticeSkillSnapshot:
    skill_id: str
    version: str
    instruction_text: str
    examples: tuple[str, ...]
    sha256: str


def _snapshot(skill_id, version, instruction_text, examples=()):
    examples = tuple(examples)
    content = json.dumps(
        {
            "skill_id": skill_id,
            "version": version,
            "instruction_text": instruction_text,
            "examples": examples,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return NoticeSkillSnapshot(
        skill_id=skill_id,
        version=version,
        instruction_text=instruction_text,
        examples=examples,
        sha256=hashlib.sha256(content).hexdigest(),
    )


BASELINE_NOTICE_SKILL = _snapshot(
    "hotel-notice-writing",
    "baseline-v1",
    "Do not add advice, causes, promises, times, or facts that are not in the claims.",
)

CONCISE_NOTICE_SKILL = _snapshot(
    "hotel-notice-writing",
    "concise-v1",
    "Express the selected claims plainly and briefly. Add no facts or instructions the author does not know.",
)

CONCISE_NOTICE_SKILL_WITH_EXAMPLES = _snapshot(
    "hotel-notice-writing",
    "concise-examples-v1",
    CONCISE_NOTICE_SKILL.instruction_text,
    (
        "Claims: The restaurant cannot serve breakfast. | Notice: Breakfast is unavailable.",
        "Claims: The lift is working again. | Notice: The lift is working again.",
    ),
)


@dataclass(frozen=True)
class NoticeProviderProfile:
    profile_id: str
    provider_order: tuple[str, ...]
    local_model: str
    local_url: str
    local_temperature: float
    local_num_predict: int
    local_think: bool
    hosted_model: str
    hosted_url: str
    hosted_temperature: float
    hosted_max_tokens: int
    hosted_reasoning_effort: str | None
    word_limit: int


BASELINE_NOTICE_PROFILE = NoticeProviderProfile(
    profile_id="notice-local-first-qwen35-4b-hosted-qwen35-9b-v1",
    provider_order=("ollama", "openrouter"),
    local_model="qwen3.5:4b",
    local_url="http://127.0.0.1:11434",
    local_temperature=0.7,
    local_num_predict=80,
    local_think=False,
    hosted_model="qwen/qwen3.5-9b",
    hosted_url="https://openrouter.ai/api/v1/chat/completions",
    hosted_temperature=0.7,
    hosted_max_tokens=80,
    hosted_reasoning_effort="none",
    word_limit=24,
)


def build_notice_prompt(claims, skill_snapshot, *, audience="guests", word_limit=24):
    """Build a deterministic notice request from explicit claims and one skill."""
    if not claims or any(not isinstance(claim, str) or not claim.strip() for claim in claims):
        raise ValueError("Notice wording requires at least one explicit source-grounded claim")
    if not isinstance(audience, str) or not audience.strip():
        raise ValueError("Notice wording requires a named audience")
    if isinstance(word_limit, bool) or not isinstance(word_limit, int) or word_limit < 1:
        raise ValueError("Notice wording requires a positive integer word limit")
    if not isinstance(skill_snapshot, NoticeSkillSnapshot):
        raise TypeError("Notice wording requires an application-owned skill snapshot")

    audience_label = {"guests": "hotel guests", "staff": "hotel staff"}.get(audience, audience)
    prompt = (
        f"Write one short notice for {audience_label} using only the claims below. "
        f"Use no more than {word_limit} whitespace-delimited words. "
        f"{skill_snapshot.instruction_text} "
        "Return the notice wording only."
    )
    if skill_snapshot.examples:
        prompt += "\n\nExamples:\n" + "\n".join(skill_snapshot.examples)
    claim_lines = "\n".join(f"- {claim}" for claim in claims)
    return prompt + "\n\nClaims:\n" + claim_lines
