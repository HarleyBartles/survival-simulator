"""Privacy-bounded, run-independent provider fallback diagnostics."""

from datetime import datetime, timezone
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import queue
import re
import threading

from world.codex import (
    DecisionOption,
    MealSeatWaitOption,
    NoticeReadOption,
    PartyMealCancellationOption,
    PartyMealProposalOption,
    PartyMealResponseOption,
    PressureDeferralOption,
    ReceptionInquiryOption,
    ReceptionServiceWaitOption,
    RoomVisitAccessOption,
    RoomVisitResponseOption,
    StaffTaskOfferOption,
    V3StaffWorkOfferOption,
    StaffWorkOption,
)
from world.provider_catalog import (
    DecisionProviderCode,
    DecisionProviderEvidence,
    ProviderAttemptOutcome,
    ProviderWinner,
    ProviderUsage,
)


DIAGNOSTIC_SCHEMA_VERSION = 1
DIAGNOSTIC_MAX_BYTES = 1024 * 1024
DIAGNOSTIC_BACKUP_COUNT = 3
DIAGNOSTIC_MAX_ENTRY_BYTES = 8 * 1024
DIAGNOSTIC_MAX_READ_LIMIT = 100
DIAGNOSTIC_MAX_ELAPSED_MS = 600_000
DIAGNOSTIC_MAX_TOKENS = 1_000_000
DIAGNOSTIC_MAX_SIMULATION_TIME = 10_000_000_000
DIAGNOSTIC_QUEUE_CAPACITY = 64

KNOWN_MODEL_IDENTIFIERS = frozenset({
    "d1:3b",
    "d1:3b-v2-32768",
    "jev-latest",
    "typesafe/jev-1.13",
})
_PROVIDERS = frozenset(item.value for item in DecisionProviderCode)
_OUTCOMES = frozenset(item.value for item in ProviderAttemptOutcome)
_EVENT_TYPES = frozenset({"jev_fallback_answered", "jev_fallback_failed"})
_CHOICE_LABELS = frozenset({
    "activity",
    "meal-seat wait",
    "notice read",
    "party meal",
    "pressure deferral",
    "reception inquiry",
    "reception service wait",
    "room visit access",
    "room visit response",
    "staff task offer",
    "v3 manager work offer",
    "staff work",
})
_OPTION_LABELS = {
    DecisionOption: "activity",
    MealSeatWaitOption: "meal-seat wait",
    NoticeReadOption: "notice read",
    PartyMealCancellationOption: "party meal",
    PartyMealProposalOption: "party meal",
    PartyMealResponseOption: "party meal",
    PressureDeferralOption: "pressure deferral",
    ReceptionInquiryOption: "reception inquiry",
    ReceptionServiceWaitOption: "reception service wait",
    RoomVisitAccessOption: "room visit access",
    RoomVisitResponseOption: "room visit response",
    StaffTaskOfferOption: "staff task offer",
    V3StaffWorkOfferOption: "v3 manager work offer",
    StaffWorkOption: "staff work",
}
_diagnostic_warning_logger = logging.getLogger("world.provider_fallback_diagnostics.warning")


def _bounded_int(value, maximum):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return min(value, maximum)


def _safe_provider(value):
    value = getattr(value, "value", value)
    return value if isinstance(value, str) and value in _PROVIDERS else "unknown"


def _safe_outcome(value):
    value = getattr(value, "value", value)
    return value if isinstance(value, str) and value in _OUTCOMES else "unavailable"


def _safe_model(value):
    return value if isinstance(value, str) and value in KNOWN_MODEL_IDENTIFIERS else "unknown"


def _safe_usage(usage):
    if usage is None:
        return None
    if not isinstance(usage, (ProviderUsage, dict)):
        return None
    if isinstance(usage, ProviderUsage):
        usage = usage.model_dump(mode="json")
    return {
        "input_tokens": _bounded_int(usage.get("input_tokens"), DIAGNOSTIC_MAX_TOKENS),
        "output_tokens": _bounded_int(usage.get("output_tokens"), DIAGNOSTIC_MAX_TOKENS),
    }


def _safe_attempt(attempt):
    return {
        "provider": _safe_provider(attempt.provider),
        "model": _safe_model(attempt.model),
        "outcome": _safe_outcome(attempt.outcome),
        "category": _safe_outcome(attempt.outcome),
        "elapsed_ms": _bounded_int(attempt.elapsed_ms, DIAGNOSTIC_MAX_ELAPSED_MS),
        "usage": _safe_usage(attempt.usage),
    }


def _safe_winner(winner):
    if winner is None:
        return None
    if isinstance(winner, dict):
        provider = winner.get("provider")
        model = winner.get("model")
        usage = winner.get("usage")
    else:
        provider = winner.provider
        model = winner.model
        usage = winner.usage
    return {
        "provider": _safe_provider(provider),
        "model": _safe_model(model),
        "usage": _safe_usage(usage),
    }


def _selected_option(packet, answer):
    if answer is None:
        return {"status": "unanswered", "label": None}
    matched = next((option for option in packet.options if option.id == answer.option_id), None)
    if matched is None:
        return {"status": "unmatched", "label": None}
    return {"status": "selected", "label": _OPTION_LABELS.get(type(matched), "activity")}


def _request_hash(request_id):
    raw = str(request_id).encode("utf-8", errors="replace")[:512]
    return hashlib.sha256(raw).hexdigest()[:16]


def _diagnostic_entry(packet, evidence, answer):
    validated = DecisionProviderEvidence.model_validate(evidence)
    if not any(attempt.provider == DecisionProviderCode.JEV for attempt in validated.attempts):
        return None
    local_failures = [
        attempt.outcome.value for attempt in validated.attempts
        if attempt.provider == DecisionProviderCode.SYSTEM_ONE
        and attempt.outcome != ProviderAttemptOutcome.ANSWERED
    ]
    cause = local_failures[-1] if local_failures else "unknown"
    event_type = "jev_fallback_answered" if validated.winner is not None else "jev_fallback_failed"
    entry = {
        "schema_version": DIAGNOSTIC_SCHEMA_VERSION,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "event_type": event_type,
        "request_id_hash": _request_hash(packet.request_id),
        "simulation_time": _bounded_int(packet.simulation_time, DIAGNOSTIC_MAX_SIMULATION_TIME),
        "fallback_cause": _safe_outcome(cause),
        "provider_attempts": [_safe_attempt(item) for item in validated.attempts[:4]],
        "winner": _safe_winner(validated.winner),
        "option_count": _bounded_int(len(packet.options), 255),
        "choice_result": _selected_option(packet, answer),
        "truncated": len(validated.attempts) > 4,
    }
    encoded = json.dumps(entry, ensure_ascii=True, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > DIAGNOSTIC_MAX_ENTRY_BYTES:
        raise ValueError("Provider fallback diagnostic exceeded its fixed size bound")
    return entry


def _safe_record(raw):
    """Project a parsed line onto the public schema; discard all unknown fields."""
    if (not isinstance(raw, dict)
            or type(raw.get("schema_version")) is not int
            or raw["schema_version"] != DIAGNOSTIC_SCHEMA_VERSION):
        return None
    event_type = raw.get("event_type")
    if not isinstance(event_type, str) or event_type not in _EVENT_TYPES:
        return None
    occurred_at = raw.get("occurred_at")
    if not isinstance(occurred_at, str) or len(occurred_at) > 64:
        return None
    try:
        parsed_at = datetime.fromisoformat(occurred_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed_at.tzinfo is None:
        return None
    request_hash = raw.get("request_id_hash")
    if not isinstance(request_hash, str) or re.fullmatch(r"[0-9a-f]{16}", request_hash) is None:
        request_hash = "unknown"
    raw_attempts = raw.get("provider_attempts")
    if not isinstance(raw_attempts, list):
        raw_attempts = []
    attempts = []
    for item in raw_attempts[:4]:
        if not isinstance(item, dict):
            continue
        attempts.append({
            "provider": (item.get("provider") if isinstance(item.get("provider"), str)
                         and item.get("provider") in _PROVIDERS else "unknown"),
            "model": _safe_model(item.get("model")),
            "outcome": _safe_outcome(item.get("outcome")),
            "category": _safe_outcome(item.get("category")),
            "elapsed_ms": _bounded_int(item.get("elapsed_ms"), DIAGNOSTIC_MAX_ELAPSED_MS),
            "usage": _safe_usage(item.get("usage")),
        })
    raw_winner = raw.get("winner")
    winner = _safe_winner(raw_winner) if isinstance(raw_winner, dict) else None
    result = raw.get("choice_result")
    if not isinstance(result, dict):
        result = {}
    raw_status = result.get("status")
    status = (raw_status if isinstance(raw_status, str)
              and raw_status in {"selected", "unanswered", "unmatched"} else "unanswered")
    raw_label = result.get("label")
    label = raw_label if isinstance(raw_label, str) and raw_label in _CHOICE_LABELS else None
    return {
        "schema_version": DIAGNOSTIC_SCHEMA_VERSION,
        "occurred_at": parsed_at.astimezone(timezone.utc).isoformat(),
        "event_type": event_type,
        "request_id_hash": request_hash,
        "simulation_time": _bounded_int(raw.get("simulation_time"), DIAGNOSTIC_MAX_SIMULATION_TIME),
        "fallback_cause": _safe_outcome(raw.get("fallback_cause")),
        "provider_attempts": attempts,
        "winner": winner,
        "option_count": _bounded_int(raw.get("option_count"), 255),
        "choice_result": {"status": status, "label": label},
        "truncated": raw.get("truncated") is True,
    }


class _JsonLineFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps(record.diagnostic_entry, ensure_ascii=True, separators=(",", ":"))


class _SafeRotatingFileHandler(RotatingFileHandler):
    def handleError(self, record):
        _diagnostic_warning_logger.warning("Provider fallback diagnostic write failed.")


class ProviderFallbackDiagnostics:
    """One-process, thread-safe rotating JSONL log for completed Jev fallback chains."""

    def __init__(self, path, *, max_bytes=DIAGNOSTIC_MAX_BYTES,
                 backup_count=DIAGNOSTIC_BACKUP_COUNT):
        self.path = Path(path)
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        log_key = hashlib.sha256(str(self.path.resolve()).encode("utf-8")).hexdigest()[:12]
        self.logger = logging.getLogger(f"world.provider_fallback_diagnostics.{log_key}")
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False
        self.handler = next((handler for handler in self.logger.handlers
                             if getattr(handler, "baseFilename", None) == str(self.path.resolve())), None)
        if self.handler is None:
            self.handler = _SafeRotatingFileHandler(
                self.path,
                maxBytes=max_bytes,
                backupCount=backup_count,
                encoding="utf-8",
                delay=True,
            )
            self.handler.setFormatter(_JsonLineFormatter())
            self.logger.addHandler(self.handler)

    def record(self, packet, evidence, answer=None):
        entry = _diagnostic_entry(packet, evidence, answer)
        if entry is None:
            return
        self.write_entry(entry)

    def write_entry(self, entry):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.logger.info("", extra={"diagnostic_entry": entry})

    def close(self):
        if self.handler is not None:
            self.logger.removeHandler(self.handler)
            self.handler.close()
            self.handler = None

    def read_recent(self, limit=20):
        limit = _bounded_int(limit, DIAGNOSTIC_MAX_READ_LIMIT)
        if limit == 0:
            return []
        paths = [
            Path(f"{self.path}.{index}")
            for index in range(self.backup_count, 0, -1)
        ] + [self.path]
        entries = []
        for current in paths:
            try:
                content = current.read_text(encoding="utf-8")
            except FileNotFoundError:
                continue
            except OSError:
                continue
            for line in content.splitlines():
                if len(line.encode("utf-8", errors="replace")) > DIAGNOSTIC_MAX_ENTRY_BYTES:
                    continue
                try:
                    raw = json.loads(line)
                except (ValueError, json.JSONDecodeError, RecursionError):
                    continue
                entry = _safe_record(raw)
                if entry is not None:
                    entries.append(entry)
        return entries[-limit:]


_default_diagnostics = None
_default_diagnostics_lock = threading.Lock()
_diagnostic_queue = queue.Queue(maxsize=DIAGNOSTIC_QUEUE_CAPACITY)
_diagnostic_worker_lock = threading.Lock()
_diagnostic_worker_started = False
_diagnostic_warning_pending = threading.Event()


def _write_provider_fallback_entry(entry):
    global _default_diagnostics
    with _default_diagnostics_lock:
        if _default_diagnostics is None:
            from django.conf import settings

            _default_diagnostics = ProviderFallbackDiagnostics(
                Path(settings.BASE_DIR) / ".local" / "diagnostics" / "provider-fallbacks.jsonl",
            )
        diagnostics = _default_diagnostics
    diagnostics.write_entry(entry)


def _emit_pending_diagnostic_warning():
    if not _diagnostic_warning_pending.is_set():
        return
    _diagnostic_warning_pending.clear()
    try:
        _diagnostic_warning_logger.warning(
            "Provider fallback diagnostics were dropped or could not be written."
        )
    except Exception:
        pass


def _provider_fallback_diagnostic_worker():
    while True:
        try:
            entry = _diagnostic_queue.get(timeout=0.5)
        except queue.Empty:
            entry = None
        if entry is None:
            _emit_pending_diagnostic_warning()
            continue
        try:
            _write_provider_fallback_entry(entry)
        except Exception:
            _diagnostic_warning_pending.set()
        finally:
            _diagnostic_queue.task_done()
        _emit_pending_diagnostic_warning()


def _ensure_provider_fallback_diagnostic_worker():
    global _diagnostic_worker_started
    if _diagnostic_worker_started:
        return
    with _diagnostic_worker_lock:
        if _diagnostic_worker_started:
            return
        worker = threading.Thread(
            target=_provider_fallback_diagnostic_worker,
            name="provider-fallback-diagnostics",
            daemon=True,
        )
        worker.start()
        _diagnostic_worker_started = True


def note_provider_fallback_diagnostic_failure():
    """Signal a generic warning for the worker to emit outside the decision path."""
    _diagnostic_warning_pending.set()


def schedule_provider_fallback_diagnostic(packet, evidence, answer=None):
    """Queue a sanitized entry without waiting for file or rotation I/O."""
    if not isinstance(evidence, dict):
        return
    attempts = evidence.get("attempts")
    if not isinstance(attempts, list) or not any(
            isinstance(item, dict) and item.get("provider") == DecisionProviderCode.JEV.value
            for item in attempts):
        return
    try:
        _ensure_provider_fallback_diagnostic_worker()
        entry = _diagnostic_entry(packet, evidence, answer)
        if entry is None:
            return
        _diagnostic_queue.put_nowait(entry)
    except queue.Full:
        _diagnostic_warning_pending.set()
    except Exception:
        _diagnostic_warning_pending.set()


def record_provider_fallback_diagnostic(packet, evidence, answer=None):
    entry = _diagnostic_entry(packet, evidence, answer)
    if entry is not None:
        _write_provider_fallback_entry(entry)


def read_recent_provider_fallback_diagnostics(limit=20, *, path=None):
    if path is None:
        from django.conf import settings

        path = Path(settings.BASE_DIR) / ".local" / "diagnostics" / "provider-fallbacks.jsonl"
    reader = object.__new__(ProviderFallbackDiagnostics)
    reader.path = Path(path)
    reader.backup_count = DIAGNOSTIC_BACKUP_COUNT
    return reader.read_recent(limit=limit)
