"""Authoritative parsing, default resolution, and creation-key matching for v3 Runs."""

import hashlib
import json
import secrets
from dataclasses import asdict, dataclass
from typing import Any

from world.decision import DecisionError
from world.provider_catalog import DECISION_PROVIDER_CATALOG, DEFAULT_DECISION_PROVIDER
from world.scenarios.catalog import resolve_scenario
from world.scenarios.contracts import ScenarioName
from world.v3.hotel import (
    FIRST_HOTEL_GUEST_COUNT_OPTIONS,
    HotelSettings,
    HotelStart,
    ROOM_CLEANING_SECONDS_OPTIONS,
    default_restaurant_tables_for_guest_count,
)


START_FIELDS = frozenset({
    "code", "start_time", "guest_count", "cook_count", "housekeeper_count",
})
SETTING_FIELDS = frozenset({
    "meal_preparation_seconds", "meal_eating_seconds", "meal_slot_capacity", "room_cleaning_seconds",
    "restaurant_tables", "seed",
})
LEGACY_SETTING_FIELDS = frozenset({
    "meal_preparation_seconds", "meal_eating_seconds", "room_cleaning_seconds",
    "restaurant_tables", "seed",
})
INTEGER_START_FIELDS = START_FIELDS - {"code"}
INTENT_HASH_VERSION = 1


@dataclass(frozen=True)
class V3RunCreationIntent:
    """Only values explicitly supplied by the caller, before API defaults are applied."""

    start: dict[str, Any]
    settings: dict[str, Any]
    provider: str | None
    payload: dict[str, Any]
    payload_hash: str


@dataclass(frozen=True)
class V3RunCreation:
    """Validated effective creation values plus the caller's durable retry identity."""

    start: HotelStart
    settings: HotelSettings
    provider: str
    intent_payload: dict[str, Any]
    intent_hash: str


def _payload_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _intent_hash(payload: dict[str, Any]) -> str:
    """Domain-separate explicit-intent hashes from legacy effective-config hashes."""
    return _payload_hash({
        "fingerprint_kind": "v3_run_creation_intent",
        "fingerprint_version": INTENT_HASH_VERSION,
        "intent": payload,
    })


def api_creation_defaults() -> tuple[dict[str, Any], dict[str, Any], str]:
    """Return current API defaults; kept behind one seam for default-change replay tests."""
    start = asdict(HotelStart())
    settings = asdict(HotelSettings())
    settings["restaurant_tables"] = default_restaurant_tables_for_guest_count(start["guest_count"])
    return start, settings, DEFAULT_DECISION_PROVIDER.value


def parse_v3_creation_intent(body: dict[str, Any]) -> V3RunCreationIntent:
    if not isinstance(body, dict):
        raise ValueError("Run creation body must be an object")
    if set(body) - {"start", "settings", "provider"}:
        raise ValueError("Run creation contains unsupported fields")

    start = body.get("start", {})
    settings = body.get("settings", {})
    if not isinstance(start, dict) or not isinstance(settings, dict):
        raise ValueError("start and settings must be objects when supplied")
    if set(start) - START_FIELDS:
        raise ValueError("start contains unsupported fields")
    if set(settings) - SETTING_FIELDS:
        raise ValueError("settings contain unsupported v3 fields")
    if "code" in start and not isinstance(start["code"], str):
        raise ValueError("start.code must be a string")
    for name in INTEGER_START_FIELDS & set(start):
        if type(start[name]) is not int:
            raise ValueError(f"start.{name} must be an integer")
    for name, value in settings.items():
        if type(value) is not int:
            raise ValueError(f"settings.{name} must be an integer")

    provider = body.get("provider")
    if "provider" in body and not isinstance(provider, str):
        raise ValueError("provider must be a string when supplied")

    payload: dict[str, Any] = {}
    if start:
        payload["start"] = start
    if settings:
        payload["settings"] = settings
    if "provider" in body:
        payload["provider"] = provider
    return V3RunCreationIntent(
        start=dict(start), settings=dict(settings), provider=provider,
        payload=payload, payload_hash=_intent_hash(payload),
    )


def resolve_v3_creation_intent(intent: V3RunCreationIntent) -> V3RunCreation:
    default_start, default_settings, default_provider = api_creation_defaults()
    start_values = {**default_start, **intent.start}
    preset = resolve_scenario(start_values["code"])
    if (preset is None or preset.code != ScenarioName.FIRST_HOTEL
            or preset.purpose != "product" or "setup" not in preset.audiences):
        raise ValueError("start.code must be a supported v3 product start")
    start = HotelStart(**start_values)
    if start.guest_count not in FIRST_HOTEL_GUEST_COUNT_OPTIONS:
        raise ValueError("start.guest_count must be a supported first-hotel population")

    settings_values = default_settings
    settings_values["restaurant_tables"] = default_restaurant_tables_for_guest_count(
        start.guest_count,
    )
    if "seed" not in intent.settings:
        settings_values["seed"] = secrets.randbelow(2**31)
    settings_values.update(intent.settings)
    settings = HotelSettings(**settings_values)
    if settings.room_cleaning_seconds not in ROOM_CLEANING_SECONDS_OPTIONS:
        raise ValueError("settings.room_cleaning_seconds must be a supported setup option")

    provider = (intent.provider if intent.provider is not None
                else default_provider)
    if provider not in {item.value for item in DECISION_PROVIDER_CATALOG}:
        raise DecisionError(
            "invalid_provider", "Provider must be selected from the decision provider catalog",
        )
    return V3RunCreation(
        start=start, settings=settings, provider=provider,
        intent_payload=intent.payload, intent_hash=intent.payload_hash,
    )


def legacy_creation_hash_matches(run, intent: V3RunCreationIntent) -> bool:
    """Match pre-intent-hash keys from the original effective configuration stored on Run."""
    configuration = run.v3_configuration or {}
    saved_start = configuration.get("start")
    saved_settings = configuration.get("effective_settings")
    if not isinstance(saved_start, dict) or not isinstance(saved_settings, dict):
        return False
    effective_start = {"code": run.scenario, **saved_start}
    if any(effective_start.get(name) != value for name, value in intent.start.items()):
        return False
    if any(saved_settings.get(name) != value for name, value in intent.settings.items()):
        return False
    if intent.provider is not None and intent.provider != run.provider:
        return False

    effective_settings = {
        name: saved_settings[name]
        for name in LEGACY_SETTING_FIELDS
        if name in saved_settings
    }
    if set(effective_start) != START_FIELDS or set(effective_settings) != LEGACY_SETTING_FIELDS:
        return False
    legacy_payload = {
        "provider": run.provider,
        "start": asdict(HotelStart(**effective_start)),
        "settings": effective_settings,
    }
    return _payload_hash(legacy_payload) == run.creation_payload_hash


def creation_intent_matches_run(run, intent: V3RunCreationIntent) -> bool:
    return (run.creation_payload_hash == intent.payload_hash
            or legacy_creation_hash_matches(run, intent))
