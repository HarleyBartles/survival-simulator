"""Frozen experiment manifest and shared append-only inference ledger."""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .contracts import CaseError


MAX_SCORE_CALLS = 80
MAX_CHOICE_CALLS = 144
MAX_TOTAL_CALLS = 224
MAX_REQUEST_TOKENS = 16_383
MAX_TOTAL_TOKENS = 3_669_792
MAX_CALL_SECONDS = 7_200
MAX_WALL_SECONDS = 10_800
REQUEST_TIMEOUT_SECONDS = 480


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def sha256(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _outside_repo(path: Path) -> Path:
    resolved = path.resolve()
    repo = Path(__file__).resolve().parents[2]
    if resolved == repo or repo in resolved.parents:
        raise CaseError("run manifests and inference ledgers must be outside the repository")
    return resolved


def freeze_run_manifest(*, manifest_path: str | Path, ledger_path: str | Path,
                        experiment_id: str, approved_jit_sha256: str,
                        code_commit: str, case_manifest_sha256: str,
                        score_call_ids: list[str], choice_call_ids: list[str],
                        score_request_sha256: dict[str, str],
                        choice_request_sha256: dict[str, str],
                        choice_cost_manifest_sha256: dict[str, str],
                        profile: dict[str, Any], amendment_id: str | None = None,
                        parent_manifest_sha256: str | None = None,
                        stage_receipt: dict[str, Any] | None = None,
                        score_context_admission: dict[str, Any] | None = None) -> dict[str, Any]:
    """Create a new immutable-by-convention manifest; never overwrite one."""
    path = _outside_repo(Path(manifest_path))
    ledger = _outside_repo(Path(ledger_path))
    if path.exists():
        raise CaseError("run manifest already exists and cannot be overwritten")
    if ledger.parent != path.parent:
        raise CaseError("manifest and shared ledger must be in the same fixed scratch directory")
    if not experiment_id or not approved_jit_sha256 or not code_commit or not case_manifest_sha256:
        raise CaseError("experiment, JIT, code and case hashes are required")
    if amendment_id is not None and (not isinstance(amendment_id, str) or not amendment_id.strip()):
        raise CaseError("amended inference stage needs a non-empty immutable stage ID")
    stage_id = amendment_id or "initial"
    if stage_receipt is not None and not isinstance(stage_receipt, dict):
        raise CaseError("stage receipt must be a JSON object")
    if score_context_admission is not None:
        required_admission = {"receipt_path", "receipt_file_sha256", "receipt_sha256",
                              "request_artifact_path", "request_file_sha256",
                              "request_set_sha256", "approved_jit_sha256"}
        if (not isinstance(score_context_admission, dict)
                or set(score_context_admission) != required_admission
                or score_context_admission.get("approved_jit_sha256") != approved_jit_sha256
                or any(not isinstance(score_context_admission.get(key), str)
                       or not score_context_admission[key]
                       for key in ("receipt_path", "request_artifact_path"))
                or any(not isinstance(score_context_admission.get(key), str)
                       or len(score_context_admission[key]) != 64
                       or any(char not in "0123456789abcdef" for char in score_context_admission[key])
                       for key in ("receipt_file_sha256", "receipt_sha256", "request_file_sha256",
                                   "request_set_sha256", "approved_jit_sha256"))):
            raise CaseError("Score context-admission binding is incomplete or malformed")
    if len(set(score_call_ids)) != len(score_call_ids) or len(score_call_ids) > MAX_SCORE_CALLS:
        raise CaseError("Score call plan exceeds or duplicates the fixed hard ceiling")
    if len(set(choice_call_ids)) != len(choice_call_ids) or len(choice_call_ids) > MAX_CHOICE_CALLS:
        raise CaseError("Choice call plan exceeds or duplicates the fixed hard ceiling")
    if set(score_call_ids) & set(choice_call_ids):
        raise CaseError("Score and Choice call IDs must be globally unique")
    if set(score_request_sha256) != set(score_call_ids) or set(choice_request_sha256) != set(choice_call_ids):
        raise CaseError("every frozen call ID must have exactly one request hash")
    if set(choice_cost_manifest_sha256) != set(choice_call_ids):
        raise CaseError("every frozen Choice call must bind one token-cost manifest hash")
    if any(not isinstance(value, str) or len(value) != 64
           for value in (*score_request_sha256.values(), *choice_request_sha256.values(),
                         *choice_cost_manifest_sha256.values())):
        raise CaseError("frozen request hashes must be SHA-256 hex strings")
    if len(score_call_ids) + len(choice_call_ids) > MAX_TOTAL_CALLS:
        raise CaseError("call plan exceeds the fixed total cap")
    data = {
        "artifact_version": 1,
        "experiment_id": experiment_id,
        "approved_jit_sha256": approved_jit_sha256,
        "code_commit": code_commit,
        "case_manifest_sha256": case_manifest_sha256,
        "score_call_ids": score_call_ids,
        "choice_call_ids": choice_call_ids,
        "score_request_sha256": score_request_sha256,
        "choice_request_sha256": choice_request_sha256,
        "choice_cost_manifest_sha256": choice_cost_manifest_sha256,
        "profile": profile,
        "stage_id": stage_id,
        "stage_receipt": stage_receipt,
        "stage_receipt_sha256": sha256(stage_receipt) if stage_receipt is not None else None,
        "ledger_path": str(ledger),
        "manifest_path": str(path),
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "limits": {"score_calls": MAX_SCORE_CALLS, "choice_calls": MAX_CHOICE_CALLS,
                   "total_calls": MAX_TOTAL_CALLS, "per_request_tokens": MAX_REQUEST_TOKENS,
                   "total_tokens": MAX_TOTAL_TOKENS, "call_seconds": MAX_CALL_SECONDS,
                   "wall_seconds": MAX_WALL_SECONDS},
        "amendment_id": amendment_id,
        "parent_manifest_sha256": parent_manifest_sha256,
    }
    if score_context_admission is not None:
        data["score_context_admission"] = score_context_admission
    data["manifest_sha256"] = sha256(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_json_atomic(path, data, exclusive=True)
    return data


def load_manifest(path: str | Path, expected_sha256: str) -> dict[str, Any]:
    resolved = _outside_repo(Path(path))
    data = json.loads(resolved.read_text(encoding="utf-8"))
    digest = data.pop("manifest_sha256", None)
    actual = sha256(data)
    data["manifest_sha256"] = digest
    if digest != actual or digest != expected_sha256:
        raise CaseError("run manifest hash mismatch")
    if data.get("manifest_path") != str(resolved):
        raise CaseError("manifest was moved or copied to a different output root")
    if data.get("ledger_path") != str(_outside_repo(Path(data["ledger_path"]))):
        raise CaseError("ledger path is not canonical")
    if Path(data["ledger_path"]).parent != resolved.parent:
        raise CaseError("manifest and ledger no longer share the frozen scratch directory")
    if "stage_id" in data:
        expected_stage_id = data.get("amendment_id") or "initial"
        if (not isinstance(data["stage_id"], str) or not data["stage_id"]
                or data["stage_id"] != expected_stage_id):
            raise CaseError("manifest stage ID is invalid or differs from its amendment identity")
    if data.get("stage_receipt") is not None:
        if (not isinstance(data["stage_receipt"], dict)
                or data.get("stage_receipt_sha256") != sha256(data["stage_receipt"])):
            raise CaseError("manifest stage receipt hash mismatch")
    elif data.get("stage_receipt_sha256") is not None:
        raise CaseError("manifest has a stage receipt hash without a receipt")
    ceilings = {"score_calls": MAX_SCORE_CALLS, "choice_calls": MAX_CHOICE_CALLS,
                "total_calls": MAX_TOTAL_CALLS, "per_request_tokens": MAX_REQUEST_TOKENS,
                "total_tokens": MAX_TOTAL_TOKENS, "call_seconds": MAX_CALL_SECONDS,
                "wall_seconds": MAX_WALL_SECONDS}
    limits = data.get("limits")
    if (not isinstance(limits, dict) or set(limits) != set(ceilings)
            or any(isinstance(value, bool) or not isinstance(value, int) or value < 1
                   or value > ceilings[key] for key, value in limits.items())):
        raise CaseError("manifest attempts to override hard resource ceilings")
    return data


def _write_json_atomic(path: Path, data: dict[str, Any], *, exclusive: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if exclusive and path.exists():
        raise CaseError(f"refusing to overwrite {path.name}")
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        if exclusive:
            # A same-directory hard-link install is atomic and cannot replace
            # an existing target, including when independent builders race.
            try:
                os.link(tmp_name, path)
            except FileExistsError as error:
                raise CaseError(f"refusing to overwrite {path.name}") from error
            os.unlink(tmp_name)
        else:
            os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def open_ledger(manifest: dict[str, Any]) -> dict[str, Any]:
    path = Path(manifest["ledger_path"])
    manifest_sha = manifest["manifest_sha256"]
    if path.exists():
        ledger = json.loads(path.read_text(encoding="utf-8"))
        active = ledger.get("active_manifest_sha256")
        if active != manifest_sha:
            if (manifest.get("parent_manifest_sha256") != active or not manifest.get("amendment_id")):
                raise CaseError("a changed manifest needs an explicit amendment linked to the active manifest")
            prior_stage_ids = {item.get("stage_id") for item in ledger.get("attempts", [])
                               if item.get("stage_id") is not None}
            if manifest.get("stage_id") in prior_stage_ids:
                raise CaseError("amended manifest must use a new unique inference stage ID")
            ledger.setdefault("manifest_history", []).append(manifest_sha)
            ledger["active_manifest_sha256"] = manifest_sha
            ledger["halted"] = False
            ledger["halt_reason"] = None
            _write_json_atomic(path, ledger)
        elif any(item.get("status") == "started" for item in ledger.get("attempts", [])):
            ledger["halted"] = True
            ledger["halt_reason"] = "uncertain interrupted attempt requires a JIT amendment"
            _write_json_atomic(path, ledger)
            raise CaseError(ledger["halt_reason"])
        if ledger.get("halted") and not manifest.get("amendment_id"):
            raise CaseError("prior failure halted the run; a JIT amendment is required")
        return ledger
    if manifest.get("parent_manifest_sha256") or manifest.get("amendment_id"):
        raise CaseError("amended run cannot start without its parent ledger")
    ledger = {"artifact_version": 1, "experiment_id": manifest["experiment_id"],
              "active_manifest_sha256": manifest_sha, "manifest_history": [manifest_sha],
              "created_at_utc": manifest["created_at_utc"], "attempts": [], "results": [],
              "halted": False, "halt_reason": None}
    _write_json_atomic(path, ledger, exclusive=True)
    return ledger


def atomic_save_ledger(manifest: dict[str, Any], ledger: dict[str, Any]) -> None:
    _write_json_atomic(Path(manifest["ledger_path"]), ledger)


def phase_call_ids(manifest: dict[str, Any], phase: str) -> set[str]:
    field = "score_call_ids" if phase == "score" else "choice_call_ids" if phase == "choice" else None
    if field is None:
        raise CaseError("unknown inference phase")
    return set(manifest[field])


def bounded_attempt_timeout(*, cumulative_call_seconds: float, phase_wall_seconds: float,
                            requested_seconds: float = REQUEST_TIMEOUT_SECONDS,
                            call_ceiling: float = MAX_CALL_SECONDS,
                            wall_ceiling: float = MAX_WALL_SECONDS) -> float:
    """Bound one provider request by both remaining runtime budgets."""
    call_remaining = call_ceiling - cumulative_call_seconds
    wall_remaining = wall_ceiling - phase_wall_seconds
    timeout = min(float(requested_seconds), call_remaining, wall_remaining)
    if not math.isfinite(timeout) or timeout <= 0:
        raise CaseError("no inference time remains in the cumulative or phase wall budget")
    return timeout


def reserve_attempt(manifest: dict[str, Any], ledger: dict[str, Any], *, phase: str,
                    call_id: str, request_sha256: str, request_body: str) -> float:
    if ledger.get("halted"):
        raise CaseError("run is halted; amend JIT and freeze a linked manifest before continuing")
    if call_id not in phase_call_ids(manifest, phase):
        raise CaseError("call ID is outside the frozen run manifest")
    attempted = {item["call_id"] for item in ledger["attempts"]}
    if call_id in attempted:
        raise CaseError(f"call ID {call_id} has already been attempted and cannot be retried")
    phase_count = sum(item["phase"] == phase for item in ledger["attempts"])
    phase_limit = manifest["limits"]["score_calls"] if phase == "score" else manifest["limits"]["choice_calls"]
    if phase_count >= phase_limit:
        raise CaseError(f"hard {phase} call cap reached")
    if len(ledger["attempts"]) >= manifest["limits"]["total_calls"]:
        raise CaseError("hard total inference call cap reached")
    elapsed = sum(item.get("elapsed_seconds", 0) for item in ledger["results"])
    now = datetime.now(timezone.utc)
    phase_starts = ledger.setdefault("phase_started_at_utc", {})
    stage_id = manifest.get("stage_id")
    stage_phase_key = f"{stage_id}:{phase}" if stage_id is not None else phase
    phase_start = phase_starts.get(stage_phase_key)
    if phase_start is None:
        prior_phase_starts = [item.get("started_at_utc") for item in ledger["attempts"]
                              if item.get("phase") == phase and item.get("stage_id") == stage_id
                              and item.get("started_at_utc")]
        if stage_id is None:
            prior_phase_starts = [item.get("started_at_utc") for item in ledger["attempts"]
                                  if item.get("phase") == phase and item.get("stage_id") is None
                                  and item.get("started_at_utc")]
        phase_start = min(prior_phase_starts) if prior_phase_starts else now.isoformat()
        phase_starts[stage_phase_key] = phase_start
    phase_elapsed = (now - datetime.fromisoformat(phase_start.replace("Z", "+00:00"))).total_seconds()
    timeout_seconds = bounded_attempt_timeout(cumulative_call_seconds=elapsed,
                                               phase_wall_seconds=phase_elapsed,
                                               requested_seconds=REQUEST_TIMEOUT_SECONDS,
                                               call_ceiling=manifest["limits"]["call_seconds"],
                                               wall_ceiling=manifest["limits"]["wall_seconds"])
    input_tokens = sum(item.get("input_tokens", 0) for item in ledger["results"])
    if input_tokens + manifest["limits"]["per_request_tokens"] > manifest["limits"]["total_tokens"]:
        raise CaseError("insufficient total-token budget for another bounded request")
    ledger["attempts"].append({"phase": phase, "call_id": call_id,
                               "stage_id": stage_id,
                               "request_sha256": request_sha256,
                               "request_body": request_body,
                               "started_at_utc": now.isoformat(),
                               "timeout_seconds": timeout_seconds,
                               "status": "started"})
    atomic_save_ledger(manifest, ledger)
    return timeout_seconds


def finish_attempt(manifest: dict[str, Any], ledger: dict[str, Any], *, call_id: str,
                   status: str, elapsed_seconds: float, input_tokens: int = 0,
                   evidence: dict[str, Any] | None = None, error: str | None = None) -> None:
    attempt = next((item for item in ledger["attempts"] if item["call_id"] == call_id), None)
    if attempt is None or attempt["status"] != "started":
        raise CaseError("attempt ledger has no unique started entry for this call")
    attempt["status"] = status
    ledger["results"].append({"phase": attempt["phase"], "call_id": call_id,
                              "status": status, "elapsed_seconds": elapsed_seconds,
                              "input_tokens": input_tokens, "evidence": evidence, "error": error})
    if status != "completed":
        ledger["halted"] = True
        ledger["halt_reason"] = error or "inference attempt failed"
    if input_tokens > manifest["limits"]["per_request_tokens"]:
        ledger["halted"] = True
        ledger["halt_reason"] = "per-request token ceiling exceeded"
    total_tokens = sum(item.get("input_tokens", 0) for item in ledger["results"])
    if total_tokens > manifest["limits"]["total_tokens"]:
        ledger["halted"] = True
        ledger["halt_reason"] = "cumulative token ceiling exceeded"
    atomic_save_ledger(manifest, ledger)
