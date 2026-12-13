"""Canonical provider identifiers and persisted attempt evidence."""

from enum import StrEnum

from pydantic import Field, StrictInt

from world.codex import TypedModel


class DecisionProviderCode(StrEnum):
    SCRIPTED = "scripted"
    SYSTEM_ONE = "system_one"
    JEV = "jev"


class ProviderAttemptOutcome(StrEnum):
    ANSWERED = "answered"
    UNAVAILABLE = "unavailable"
    UNSUPPORTED_VERSION = "unsupported_version"
    MODEL_MISSING = "model_missing"
    UNSUPPORTED_PROFILE = "unsupported_profile"
    CONTEXT_LIMIT = "context_limit"
    CONTEXT_UNVERIFIED = "context_unverified"
    CHOICE_LIMIT = "choice_limit"
    INVALID_ANSWER = "invalid_answer"
    DEADLINE_EXCEEDED = "deadline_exceeded"


class ProviderReadinessStatus(StrEnum):
    READY = "ready"
    UNSUPPORTED_VERSION = "unsupported_version"
    MODEL_MISSING = "model_missing"
    UNAVAILABLE = "unavailable"
    NOT_LOADED = "not_loaded"


class DecisionResolutionSource(StrEnum):
    PROVIDER = "provider"
    ENGINE_SOLE_OPTION = "engine_sole_option"


class SystemOneVerificationProfile(TypedModel):
    model: str
    model_digest: str
    server_version: str
    template_sha256: str
    tokenizer_revision: str
    tokenizer_sha256: str
    context_tokens: StrictInt
    output_reserve_tokens: StrictInt


SYSTEM_ONE_VERIFIED_PROFILE = SystemOneVerificationProfile(
    model="d1:3b-v2-32768",
    model_digest="b914d2c69dc5c8ab442dc7ebbdd53c3d0abaa2fdc8a1b8a4c4248be33c250ffa",
    server_version="0.40.21",
    template_sha256="b47201d762e02dcc447fe22f76d7375deb341d3f52714f2689b4c70e1de67a7e",
    tokenizer_revision="da1fe36a861f24690f27f622dca1d8688503d113",
    tokenizer_sha256="8096ecb9f54599d756c8de728a598a340bc1e43c0deb77ddd62456c38349fcee",
    context_tokens=32_768,
    output_reserve_tokens=1,
)


class DecisionProviderDefinition(TypedModel):
    code: DecisionProviderCode
    label: str
    default_for_new_runs: bool = False
    fallback_provider: DecisionProviderCode | None = None
    model: str | None = None
    minimum_choices: StrictInt | None = None
    maximum_choices: StrictInt | None = None
    verified_server_version: str | None = None
    per_attempt_timeout_seconds: StrictInt | None = None
    maximum_attempts: StrictInt | None = None
    verification_profile: SystemOneVerificationProfile | None = None


class ProviderUsage(TypedModel):
    input_tokens: StrictInt = Field(ge=0)
    output_tokens: StrictInt = Field(ge=0)


class ProviderWinner(TypedModel):
    provider: DecisionProviderCode
    model: str | None = None
    usage: ProviderUsage | None = None
    probabilities: dict[str, float] = Field(default_factory=dict)


class ProviderAttempt(TypedModel):
    provider: DecisionProviderCode
    model: str | None = None
    outcome: ProviderAttemptOutcome
    elapsed_ms: StrictInt = Field(ge=0)
    error_code: str | None = None
    usage: ProviderUsage | None = None
    probabilities: dict[str, float] = Field(default_factory=dict)


class DecisionProviderEvidence(TypedModel):
    requested_provider: DecisionProviderCode
    attempts: list[ProviderAttempt]
    winner: ProviderWinner | None = None
    resolution: DecisionResolutionSource = DecisionResolutionSource.PROVIDER


DECISION_PROVIDER_CATALOG = {
    item.code: item for item in (
        DecisionProviderDefinition(code=DecisionProviderCode.SCRIPTED, label="Scripted"),
        DecisionProviderDefinition(
            code=DecisionProviderCode.SYSTEM_ONE,
            label="Local System One (hosted Jev fallback)",
            default_for_new_runs=True,
            fallback_provider=DecisionProviderCode.JEV,
            model=SYSTEM_ONE_VERIFIED_PROFILE.model,
            minimum_choices=2,
            maximum_choices=26,
            verified_server_version=SYSTEM_ONE_VERIFIED_PROFILE.server_version,
            per_attempt_timeout_seconds=10,
            maximum_attempts=2,
            verification_profile=SYSTEM_ONE_VERIFIED_PROFILE,
        ),
        DecisionProviderDefinition(code=DecisionProviderCode.JEV, label="Hosted Jev"),
    )
}

DEFAULT_DECISION_PROVIDER = next(
    item.code for item in DECISION_PROVIDER_CATALOG.values() if item.default_for_new_runs
)

DECISION_PROVIDER_CHAIN_DEADLINE_SECONDS = 110
DECISION_CLAIM_LEASE_SECONDS = 180
