"""Explicit local-only runner for frozen d1 Score batches.

Nothing runs at import time. Callers must pass frozen batch objects and an
explicit output directory. No retries are made after an attempted request.
"""

from __future__ import annotations

import hashlib
import asyncio
import json
import subprocess
import time
from urllib.parse import urlsplit
from pathlib import Path
from typing import Any

import httpx

from .contracts import CaseError
from .context_admission import validate_score_context_admission
from .scoring import (assert_score_order_pair, interleave_score_order_batches,
                      parse_score_response, validate_score_batch_rubric)
from .run_manifest import (REQUEST_TIMEOUT_SECONDS, finish_attempt,
                           load_manifest, open_ledger, reserve_attempt, sha256)


async def _with_total_timeout(operation, timeout_seconds: float):
    """Apply one end-to-end deadline across all awaits in a provider operation."""
    async with asyncio.timeout(timeout_seconds):
        return await operation


async def _post_score_with_deadline(client, url: str, batch: dict[str, Any],
                                    timeout_seconds: float):
    """Bound the complete Score POST and response-body read by one deadline."""
    return await _with_total_timeout(
        client.post(url, content=batch["request_json"].encode("utf-8"),
                    headers={"content-type": "application/json"}), timeout_seconds)


def validate_score_stage_receipt(batches: list[dict[str, Any]], manifest: dict[str, Any]) -> None:
    """Enforce the correction-aware paired-order experiment before ledger or network use."""
    if not any(batch.get("rubric_id") == "correction-aware-v2" for batch in batches):
        return
    receipt = manifest.get("stage_receipt")
    if not isinstance(receipt, dict):
        raise CaseError("correction-aware Score stage requires a frozen interleaving receipt")
    required = {"seed", "expected_batches_per_order", "method", "pair_bindings",
                "call_ids", "request_sha256", "interleaving_sha256"}
    if set(receipt) != required or receipt["seed"] != 20261212 or receipt["expected_batches_per_order"] != 24:
        raise CaseError("correction-aware Score stage receipt has an invalid seed or scope")
    unhashed = {key: value for key, value in receipt.items() if key != "interleaving_sha256"}
    import hashlib as _hashlib
    from .scoring import canonical_json
    digest = _hashlib.sha256(canonical_json(unhashed).encode("utf-8")).hexdigest()
    if receipt["interleaving_sha256"] != digest:
        raise CaseError("correction-aware Score interleaving receipt digest is invalid")
    call_ids = [batch.get("call_id") for batch in batches]
    request_hashes = [batch.get("request_sha256") for batch in batches]
    if (len(batches) != 48 or len(set(call_ids)) != 48
            or call_ids != manifest.get("score_call_ids")
            or call_ids != receipt["call_ids"]
            or request_hashes != receipt["request_sha256"]
            or len(receipt["request_sha256"]) != 48):
        raise CaseError("correction-aware Score batches differ from the frozen 48-call receipt")
    bindings = receipt["pair_bindings"]
    if not isinstance(bindings, list) or len(bindings) != 24:
        raise CaseError("correction-aware Score receipt must bind exactly 24 paired batches")
    by_id = {batch["call_id"]: batch for batch in batches}
    if [call_id for pair in bindings for call_id in pair.get("interleaved_call_ids", [])] != call_ids:
        raise CaseError("correction-aware Score receipt does not describe the actual interleaved call order")
    if sorted(pair.get("pair_index") for pair in bindings) != list(range(24)):
        raise CaseError("correction-aware Score receipt pair indices are incomplete or duplicated")
    chronological, reverse = [], []
    for pair in sorted(bindings, key=lambda item: item["pair_index"]):
        first_id = pair.get("chronological_call_id")
        second_id = pair.get("reverse_chronological_call_id")
        if (first_id not in by_id or second_id not in by_id or first_id == second_id
                or pair.get("interleaved_call_ids") not in ([first_id, second_id], [second_id, first_id])):
            raise CaseError("correction-aware Score receipt contains an invalid logical pair")
        chronological.append(by_id[first_id])
        reverse.append(by_id[second_id])
    assert_score_order_pair(chronological, reverse)
    rebuilt = interleave_score_order_batches(chronological, reverse)
    if rebuilt["receipt"] != receipt:
        raise CaseError("correction-aware Score stage does not match the seeded deterministic interleave")


async def _choose_with_deadline(provider, packet, timeout_seconds: float):
    """Bound profile verification plus the complete System One choice by one deadline."""
    return await _with_total_timeout(provider.choose(packet), timeout_seconds)


def _validate_local_endpoint(base_url: str) -> str:
    try:
        parsed = urlsplit(base_url)
        port = parsed.port
    except (TypeError, ValueError) as exc:
        raise CaseError("invalid local provider URL") from exc
    if (base_url != "http://127.0.0.1:11434"
            or parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or port != 11434
            or parsed.username is not None or parsed.password is not None
            or parsed.path != "" or parsed.query or parsed.fragment
            or parsed.netloc != "127.0.0.1:11434"):
        raise CaseError("provider URL must be exactly http://127.0.0.1:11434")
    return "http://127.0.0.1:11434"


def _new_http_client(*, timeout, transport=None) -> httpx.AsyncClient:
    """Create a direct harness client that never reads ambient proxy settings."""
    return httpx.AsyncClient(follow_redirects=False, timeout=timeout,
                             trust_env=False, transport=transport)


def _verify_execution_identity(manifest: dict[str, Any]) -> dict[str, Any]:
    repo = Path(__file__).resolve().parents[2]
    result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True,
                            capture_output=True, text=True)
    if result.stdout.strip() != manifest["code_commit"]:
        raise CaseError("run manifest code commit differs from the executing checkout")
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, check=True,
                            capture_output=True, text=True)
    if status.stdout.strip():
        raise CaseError("inference requires the exact clean checkout recorded by the run manifest")
    from world.provider_catalog import SYSTEM_ONE_VERIFIED_PROFILE
    profile = SYSTEM_ONE_VERIFIED_PROFILE.model_dump(mode="json")
    if profile != manifest["profile"]:
        raise CaseError("run manifest profile differs from the pinned runtime profile")
    return profile


def _validate_cost_projection(packet: Any, cost_manifest: dict[str, Any],
                              source_keys: list[str]) -> None:
    source_digest = sha256(source_keys)
    projected_subset = next((row for row in cost_manifest.get("tested_subsets", [])
                             if row.get("source_keys") == source_keys
                             and row.get("subset_sha256") == source_digest), None)
    if projected_subset is None:
        raise CaseError("Choice source subset has no token-cost projection receipt")
    known_evidence_sha = sha256([entry.model_dump(mode="json") for entry in packet.known_evidence])
    known_understanding_sha = sha256(
        [entry.model_dump(mode="json") for entry in packet.known_understanding])
    if (known_evidence_sha != projected_subset.get("known_evidence_sha256")
            or known_understanding_sha != projected_subset.get("known_understanding_sha256")):
        raise CaseError("Choice packet evidence differs from the measured token-cost subset projection")


class _CaptureTransport(httpx.AsyncBaseTransport):
    def __init__(self):
        self.inner = httpx.AsyncHTTPTransport()
        self.records: list[dict[str, Any]] = []

    async def handle_async_request(self, request):
        request_bytes = await request.aread()
        response = await self.inner.handle_async_request(request)
        response_bytes = await response.aread()
        self.records.append({
            "method": request.method, "url": str(request.url),
            "request_bytes": request_bytes.decode("utf-8", errors="replace"),
            "status_code": response.status_code,
            "response_bytes": response_bytes.decode("utf-8", errors="replace"),
        })
        await response.aclose()
        return httpx.Response(status_code=response.status_code, headers=response.headers,
                              content=response_bytes, request=request)

    async def aclose(self):
        await self.inner.aclose()


def prepare_choice_calls(calls: list[dict[str, Any]], manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Validate and freeze all Choice bodies before ledger access or provider I/O."""
    from world.codex import DecisionPacket
    from world.systemone_context import PINNED_MODEL, count_prompt_tokens
    from .choice_requests import freeze_choice_request

    frozen = []
    for item in calls:
        cost_manifest = item.get("cost_manifest")
        source_keys = item.get("selected_source_keys")
        if not isinstance(cost_manifest, dict) or not isinstance(source_keys, list):
            raise CaseError("Choice call must include its frozen token-cost manifest and ordered source keys")
        cost_digest = cost_manifest.get("manifest_sha256")
        unhashed_cost = {key: value for key, value in cost_manifest.items() if key != "manifest_sha256"}
        if (cost_digest != sha256(unhashed_cost)
                or cost_digest != manifest["choice_cost_manifest_sha256"].get(item.get("call_id"))):
            raise CaseError("Choice token-cost manifest differs from its frozen run manifest")
        source_digest = sha256(source_keys)
        if not any(row.get("source_keys") == source_keys and row.get("subset_sha256") == source_digest
                   for row in cost_manifest.get("tested_subsets", [])):
            raise CaseError("Choice selected evidence order is absent from its token-cost manifest")
        packet = DecisionPacket.model_validate(item["packet"])
        _validate_cost_projection(packet, cost_manifest, source_keys)
        frozen_request = freeze_choice_request(packet, PINNED_MODEL)
        body = frozen_request["body"]
        body_json = frozen_request["request_json"]
        body_hash = frozen_request["request_sha256"]
        if body_hash != manifest["choice_request_sha256"].get(item["call_id"]):
            raise CaseError(f"{item['call_id']} differs from its frozen Choice request hash")
        expected_prompt_tokens = count_prompt_tokens(body)
        if expected_prompt_tokens > manifest["limits"]["per_request_tokens"]:
            raise CaseError(f"{item['call_id']} prompt exceeds the frozen per-request token ceiling")
        frozen.append({"call_id": item["call_id"], "packet": packet,
                       "body_json": body_json,
                       "body_sha256": body_hash,
                       "expected_prompt_tokens": expected_prompt_tokens})
    return frozen


async def run_score_batches(batches: list[dict[str, Any]], *, base_url: str,
                            manifest_path: str | Path, manifest_sha256: str) -> dict[str, Any]:
    base_url = _validate_local_endpoint(base_url)
    manifest = load_manifest(manifest_path, manifest_sha256)
    validate_score_stage_receipt(batches, manifest)
    expected_profile = _verify_execution_identity(manifest)
    score_call_ids = [batch.get("call_id") for batch in batches]
    if score_call_ids != manifest["score_call_ids"]:
        raise CaseError("Score batches differ from the frozen shared run manifest")
    receipt = manifest.get("stage_receipt")
    if receipt is not None and (receipt.get("call_ids") != score_call_ids
                                or receipt.get("request_sha256") != [
                                    batch.get("request_sha256") for batch in batches]):
        raise CaseError("Score batches differ from the frozen stage ordering receipt")
    for batch in batches:
        validate_score_batch_rubric(batch)
        if (batch.get("request_sha256") != manifest["score_request_sha256"].get(batch["call_id"])
                or batch.get("request_sha256") != hashlib.sha256(
                    batch["request_json"].encode("utf-8")).hexdigest()):
            raise CaseError(f"{batch.get('call_id')} differs from its frozen Score request hash")
    # Context admission is offline and fail-closed. It must complete before an
    # attempt is reserved in the ledger or any provider request is sent.
    validate_score_context_admission(batches, manifest)
    ledger = open_ledger(manifest)

    # The Score route has a separate answer contract. Verify the same pinned
    # Ollama profile directly, without app startup or Choice persistence.
    from world.systemone_context import (PINNED_MODEL_DIGEST, PINNED_SERVER_VERSION,
                                         PINNED_TEMPLATE_SHA256, VERIFIED_CONTEXT_TOKENS,
                                         verify_context_profile)
    async with _new_http_client(timeout=REQUEST_TIMEOUT_SECONDS) as client:
        version_response = await client.get(f"{base_url.rstrip('/')}/api/version")
        tags_response = await client.get(f"{base_url.rstrip('/')}/api/tags")
        show_response = await client.post(f"{base_url.rstrip('/')}/api/show", json={"model": "d1:3b"})
        for response in (version_response, tags_response, show_response):
            response.raise_for_status()
        version_data, tags_data, show_data = (response.json() for response in
                                               (version_response, tags_response, show_response))
        tags = tags_data.get("models")
        model = next((item for item in tags or [] if item.get("name") == "d1:3b"), None)
        model_info = show_data.get("model_info")
        verify_context_profile(
            model=model.get("name") if model else None,
            model_digest=model.get("digest") if model else None,
            template=model_info.get("tokenizer.chat_template.systemone") if isinstance(model_info, dict) else None,
            context_tokens=show_data.get("serving_context_length"),
            version=version_data.get("version"),
        )
        profile_receipt = {
            "model": model.get("name") if model else None,
            "model_digest": model.get("digest") if model else None,
            "server_version": version_data.get("version"),
            "template_sha256": hashlib.sha256(
                model_info.get("tokenizer.chat_template.systemone", "").encode("utf-8")
            ).hexdigest() if isinstance(model_info, dict) else None,
            "context_tokens": show_data.get("serving_context_length"),
            "verified_against": {"model_digest": PINNED_MODEL_DIGEST,
                                 "server_version": PINNED_SERVER_VERSION,
                                 "template_sha256": PINNED_TEMPLATE_SHA256,
                                 "context_tokens": VERIFIED_CONTEXT_TOKENS},
        }

    if manifest["profile"] != expected_profile:
        raise CaseError("verified live Score profile does not match the frozen run manifest")

    if ledger.get("profile") not in (None, profile_receipt):
        ledger["halted"] = True
        ledger["halt_reason"] = "verified Score profile changed during the frozen run"
        from .run_manifest import atomic_save_ledger
        atomic_save_ledger(manifest, ledger)
        raise CaseError(ledger["halt_reason"])
    ledger["profile"] = profile_receipt
    ledger["profile_verified"] = True
    from .run_manifest import atomic_save_ledger
    atomic_save_ledger(manifest, ledger)
    attempts_by_id = {item["call_id"]: item for item in ledger["attempts"]}
    for batch in batches:
        prior = attempts_by_id.get(batch["call_id"])
        if prior is not None:
            if prior["status"] == "completed":
                continue
            raise CaseError(f"{batch['call_id']} was previously attempted and cannot be retried")
        timeout_seconds = reserve_attempt(
            manifest, ledger, phase="score", call_id=batch["call_id"],
            request_sha256=batch["request_sha256"], request_body=batch["request_json"])
        started = time.monotonic()
        response_raw = None
        try:
            async with _new_http_client(timeout=timeout_seconds) as client:
                response = await _post_score_with_deadline(
                    client, f"{base_url}/v1/systemone", batch, timeout_seconds)
            elapsed = time.monotonic() - started
            response_raw = response.content.decode("utf-8", errors="replace")
            if response.status_code >= 400:
                raise CaseError(f"local Score request failed with HTTP {response.status_code}")
            payload = response.json()
            if payload.get("model") != "d1:3b":
                raise CaseError("Score response model differs from pinned model")
            answers = parse_score_response(batch, payload)
            usage = payload.get("usage", {})
            input_tokens = usage.get("input_tokens") if isinstance(usage, dict) else None
            if (isinstance(input_tokens, bool) or not isinstance(input_tokens, int)
                    or input_tokens > manifest["limits"]["per_request_tokens"]):
                raise CaseError("Score response token usage is absent or above the hard ceiling")
            evidence = {"request_json": batch["request_json"], "response": payload,
                        "response_raw": response_raw, "scores": answers,
                        "profile": profile_receipt}
            finish_attempt(manifest, ledger, call_id=batch["call_id"], status="completed",
                           elapsed_seconds=elapsed, input_tokens=input_tokens, evidence=evidence)
        except Exception as exc:
            elapsed = time.monotonic() - started
            finish_attempt(manifest, ledger, call_id=batch["call_id"], status="failed",
                           elapsed_seconds=elapsed,
                           evidence={"request_json": batch["request_json"], "response_raw": response_raw},
                           error=f"{type(exc).__name__}: {exc}")
            break
    return ledger


async def run_choice_packets(calls: list[dict[str, Any]], *, base_url: str,
                             manifest_path: str | Path, manifest_sha256: str) -> dict[str, Any]:
    """Run exact frozen production Choice packets through local System One.

    Each call is attempted at most once. An uncertain interrupted request is
    retained and never retried automatically.
    """
    base_url = _validate_local_endpoint(base_url)
    manifest = load_manifest(manifest_path, manifest_sha256)
    _verify_execution_identity(manifest)
    call_ids = [item.get("call_id") for item in calls]
    if call_ids != manifest["choice_call_ids"]:
        raise CaseError("Choice packets differ from the frozen shared run manifest")
    import os
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    os.environ.setdefault("DB_USER", "memory-eval-no-database")
    os.environ.setdefault("DB_PASSWORD", "memory-eval-no-database")
    os.environ.setdefault("DB_PORT", "33336")
    import django
    django.setup()
    from world.decision import SystemOneProvider
    from world.systemone_context import PINNED_MODEL
    frozen = prepare_choice_calls(calls, manifest)
    ledger = open_ledger(manifest)
    attempts_by_id = {row["call_id"]: row for row in ledger["attempts"]}
    for item in frozen:
        prior = attempts_by_id.get(item["call_id"])
        if prior is not None and prior["status"] == "completed":
            continue
        if prior is not None:
            raise CaseError(f"{item['call_id']} was previously attempted and cannot be retried")
        timeout_seconds = reserve_attempt(
            manifest, ledger, phase="choice", call_id=item["call_id"],
            request_sha256=item["body_sha256"], request_body=item["body_json"])
        started = time.monotonic()
        capture = _CaptureTransport()
        provider = SystemOneProvider(base_url=base_url, model=PINNED_MODEL,
                                     timeout=timeout_seconds, transport=capture)
        try:
            packet = item["packet"]
            answer, evidence = await _choose_with_deadline(provider, packet, timeout_seconds)
            elapsed = time.monotonic() - started
            choice_requests = [row for row in capture.records if row["url"].endswith("/v1/systemone")]
            if len(choice_requests) != 1 or hashlib.sha256(
                    choice_requests[0]["request_bytes"].encode()).hexdigest() != item["body_sha256"]:
                raise CaseError("captured Choice request differs from frozen packet hash")
            row = {"call_id": item["call_id"], "body_sha256": item["body_sha256"],
                   "expected_prompt_tokens": item["expected_prompt_tokens"],
                   "answer": answer.model_dump(mode="json"), "provider_evidence": evidence,
                   "transcript": capture.records, "elapsed_seconds": elapsed}
            input_tokens = evidence.get("usage", {}).get("input_tokens", 0)
            finish_attempt(manifest, ledger, call_id=item["call_id"], status="completed",
                           elapsed_seconds=elapsed, input_tokens=input_tokens, evidence=row)
        except Exception as exc:
            elapsed = time.monotonic() - started
            finish_attempt(manifest, ledger, call_id=item["call_id"], status="failed",
                           elapsed_seconds=elapsed, evidence={"transcript": capture.records},
                           error=f"{type(exc).__name__}: {exc}")
            break
    return ledger
