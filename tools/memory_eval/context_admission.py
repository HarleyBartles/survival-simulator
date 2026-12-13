"""Fail-closed pre-send context admission for native d1 Score requests."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
from typing import Any

from .contracts import CaseError
from .run_manifest import canonical_json, sha256


_USER_TURN = "<|startoftext|><|im_start|>user\n"
_ASSISTANT_TURN = "<|im_end|>\n<|im_start|>assistant\n<think></think>"
_QUESTION_HEADER = "QUESTION:\n"
_SUPPORTED_SET_SIZES = range(2, 17)
_TOKENIZERS_PACKAGE_VERSION = "0.23.3"
_EXACT_RECEIPT_VERSION = "ollama-d1-native-score-exact-token-v2"
_OLLAMA_D1_SOURCE = {
    "tag": "v0.40.21",
    "commit": "e0e730131950d51c7a75b4381237212d9d1652e1",
    "files": {
        "decision/d1.go": "6d6e25c2d38bdc7616f7ba46d39262ed4f102d6dbbda2982410fe03ef42927be",
        "mlxrunner/model/d1/model.go": "4dadfcba5a3f34d495d8653b72fad4d93001dd68532d0cc838e2216f0a54d5f7",
        "mlxrunner/model/d1/score.go": "7259d5d7e1b3ea6287c0dc88fde631ebbe98c002b2399d1a72a826080c94b0d7",
        "mlxrunner/model/d1/prompt.go": "6df93096ed50a66c8bc13c652f42f952485b98eac38ed2d7960eae869dfd09d8",
        "mlxrunner/model/d1/question.go": "80995f4aef27ff16c353bc1288ce777747e839bc219a1f7d49bfa5c860677d82",
        "mlxrunner/tokenizer/tokenizer_load.go": "ceaa537486a76acbbb81f0c5d71482ffc17cd340d7657c17b1085f563630d3e8",
        "mlxrunner/tokenizer/tokenizer_encode.go": "e6705da8a686638f6fd7fd538b732b3756e9dd5f2abfd955158d60449419ace4",
        "mlxrunner/tokenizer/tokenizer_pretokenizer.go": "439c2134ac4c76d1b75c017380d8e2913080517b56cd4252e57d178802acdbb7",
    },
}


def _profile_source_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _pinned_tokenizer_path() -> Path:
    configured = os.environ.get("SYSTEM_ONE_TOKENIZER_PATH")
    if configured:
        return Path(configured)
    local_app_data = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    return local_app_data / "survival-simulator" / "systemone" / "d1-tokenizer.json"


def _load_tokenizer_config(expected_sha256: str) -> tuple[dict[str, Any], list[str]]:
    path = _pinned_tokenizer_path()
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise CaseError("pinned d1 tokenizer is unavailable for context admission") from error
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise CaseError("pinned d1 tokenizer checksum differs from the verified profile")
    try:
        config = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CaseError("pinned d1 tokenizer config is invalid") from error

    pre = config.get("pre_tokenizer")
    stages = pre.get("pretokenizers") if isinstance(pre, dict) else None
    valid_split = (
        isinstance(stages, list)
        and len(stages) == 2
        and isinstance(stages[0], dict)
        and stages[0].get("type") == "Split"
        and stages[0].get("behavior") == "Isolated"
        and stages[0].get("invert") is False
    )
    valid_bytes = (
        isinstance(stages, list)
        and len(stages) == 2
        and stages[1] == {
            "type": "ByteLevel",
            "add_prefix_space": False,
            "trim_offsets": True,
            "use_regex": False,
        }
    )
    if (config.get("model", {}).get("type") != "BPE"
            or config.get("normalizer") is not None
            or pre.get("type") != "Sequence"
            or not valid_split or not valid_bytes):
        raise CaseError("d1 tokenizer no longer satisfies the reviewed byte-upper-bound proof")
    specials = [
        item["content"] for item in config.get("added_tokens", [])
        if isinstance(item, dict) and item.get("special") is True
        and isinstance(item.get("content"), str) and len(item["content"]) > 1
    ]
    specials.sort(key=len, reverse=True)
    return config, specials


def _plain(text: str, specials: list[str]) -> str:
    """Match Ollama d1 renderer.plain for caller-supplied text."""
    runes = list(text)
    changed = True
    while changed:
        changed = False
        text = "".join(runes)
        for special in specials:
            if special not in text:
                continue
            encoded = text.encode("utf-8")
            special_bytes = special.encode("utf-8")
            out: list[str] = []
            byte_index = 0
            for rune in runes:
                out.append(rune)
                if encoded.startswith(special_bytes, byte_index):
                    out.append("\u200b")
                    changed = True
                byte_index += len(rune.encode("utf-8"))
            runes = out
            text = "".join(runes)
    return "".join(runes)


def _rendered_segments(request_json: str, specials: list[str]) -> tuple[list[str], list[str]]:
    try:
        request = json.loads(request_json)
    except json.JSONDecodeError as error:
        raise CaseError("Score request JSON is invalid for context admission") from error
    if (not isinstance(request, dict) or set(request) != {"model", "state", "questions"}
            or request.get("model") != "d1:3b" or not isinstance(request.get("state"), str)
            or not request["state"].strip() or not isinstance(request.get("questions"), dict)
            or not request["questions"]):
        raise CaseError("Score request shape is outside the reviewed no-media d1 profile")

    body = _plain(request["state"], specials) + "\n\n\n" + _QUESTION_HEADER
    suffixes: list[str] = []
    for name, question in request["questions"].items():
        if (not isinstance(name, str) or not name
                or not isinstance(question, dict)
                or set(question) != {"type", "instructions", "criteria"}
                or question.get("type") != "score"
                or not isinstance(question.get("instructions"), str)
                or not question["instructions"].strip()
                or not isinstance(question.get("criteria"), list)
                or not 2 <= len(question["criteria"]) <= 10
                or any(not isinstance(level, str) for level in question["criteria"])):
            raise CaseError("Score question shape is outside the reviewed d1 profile")
        levels = question["criteria"]
        lines = [f"{index} {level}" for index, level in enumerate(levels)]
        question_text = (
            question["instructions"] + "\n\n" + "\n".join(lines)
            + "\n\nReply with a single digit 0-" + str(len(levels) - 1) + " only."
        )
        suffixes.append(_plain(question_text, specials) + _ASSISTANT_TURN)
    return [body], suffixes


def d1_score_byte_bounds(request_json: str, specials: list[str]) -> list[dict[str, Any]]:
    """Bound exact native d1 Score rows by UTF-8 bytes for every supported packing size."""
    bodies, suffixes = _rendered_segments(request_json, specials)
    body = bodies[0]
    count = len(suffixes)
    packing_results = []
    for set_size in _SUPPORTED_SET_SIZES:
        row_bounds = []
        for start in range(0, count, set_size):
            end = min(start + set_size, count)
            first_row_segments = [_USER_TURN, body + suffixes[start]]
            tail_segments = [_QUESTION_HEADER + suffixes[index]
                             for index in range(start + 1, end)]
            row_bounds.append(sum(len(segment.encode("utf-8"))
                                  for segment in first_row_segments + tail_segments))
        packing_results.append({
            "set_size": set_size,
            "row_utf8_byte_upper_bounds": row_bounds,
            "request_utf8_byte_upper_bound": sum(row_bounds),
        })
    return packing_results


def _load_exact_tokenizer(profile: dict[str, Any]):
    try:
        package_version = importlib.metadata.version("tokenizers")
    except importlib.metadata.PackageNotFoundError as error:
        raise CaseError("tokenizers package is unavailable for exact context admission") from error
    if package_version != _TOKENIZERS_PACKAGE_VERSION:
        raise CaseError("tokenizers package version differs from the reviewed exact-token profile")
    path = _pinned_tokenizer_path()
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise CaseError("pinned d1 tokenizer is unavailable for exact context admission") from error
    if hashlib.sha256(raw).hexdigest() != profile.get("tokenizer_sha256"):
        raise CaseError("pinned d1 tokenizer checksum differs from the verified profile")
    try:
        from tokenizers import Tokenizer
        tokenizer = Tokenizer.from_file(str(path))
    except Exception as error:
        raise CaseError("pinned d1 tokenizer cannot be loaded for exact context admission") from error
    return tokenizer


def score_request_set_sha256(batches: list[dict[str, Any]]) -> str:
    ordered = []
    for batch in batches:
        request_json = batch.get("request_json")
        if not isinstance(request_json, str):
            raise CaseError("Score request body is unavailable for ordered admission binding")
        ordered.append({"call_id": batch.get("call_id"),
                        "request_sha256": hashlib.sha256(request_json.encode("utf-8")).hexdigest()})
    return sha256(ordered)


def _exact_score_packing_results(request_json: str, specials: list[str], tokenizer) -> list[dict[str, Any]]:
    bodies, suffixes = _rendered_segments(request_json, specials)
    body = bodies[0]
    byte_bounds = {item["set_size"]: item for item in d1_score_byte_bounds(request_json, specials)}

    def encode(text: str) -> list[int]:
        return tokenizer.encode(text, add_special_tokens=False).ids

    results = []
    for set_size in _SUPPORTED_SET_SIZES:
        row_counts = []
        for start in range(0, len(suffixes), set_size):
            end = min(start + set_size, len(suffixes))
            first = encode(body + suffixes[start])
            first_suffix = encode(suffixes[start])
            if len(first) < len(first_suffix) or first[-len(first_suffix):] != first_suffix:
                raise CaseError("d1 state and first question do not tokenize apart under the pinned tokenizer")
            segments = [_USER_TURN, body + suffixes[start]]
            segments.extend(_QUESTION_HEADER + suffixes[index] for index in range(start + 1, end))
            row_counts.append(sum(len(encode(segment)) for segment in segments))
        byte_row = byte_bounds[set_size]
        results.append({
            "set_size": set_size,
            "row_input_tokens": row_counts,
            "request_input_tokens": sum(row_counts),
            "largest_row_input_tokens": max(row_counts),
            "byte_request_upper_bound": byte_row["request_utf8_byte_upper_bound"],
            "byte_largest_row_upper_bound": max(byte_row["row_utf8_byte_upper_bounds"]),
        })
    return results


def _assert_exact_packing_limits(call_id: str, packing_results: list[dict[str, Any]],
                                 ceiling: int) -> int:
    worst_request = 0
    for item in packing_results:
        row_tokens = item.get("largest_row_input_tokens")
        request_tokens = item.get("request_input_tokens")
        if (isinstance(row_tokens, bool) or not isinstance(row_tokens, int)
                or isinstance(request_tokens, bool) or not isinstance(request_tokens, int)):
            raise CaseError(f"{call_id} exact d1 packing counts are malformed")
        if row_tokens > ceiling:
            raise CaseError(f"{call_id} exact d1 row exceeds the pre-send token ceiling")
        if request_tokens > ceiling:
            raise CaseError(f"{call_id} exact d1 request sum exceeds the pre-send token ceiling")
        worst_request = max(worst_request, request_tokens)
    return worst_request


def _validate_exact_receipt_version(receipt: dict[str, Any]) -> None:
    if receipt.get("receipt_version") == "ollama-d1-native-score-context-byte-upper-bound-v1":
        raise CaseError("legacy byte-bound receipt cannot authorize exact-token Score admission")
    if (receipt.get("receipt_version") != _EXACT_RECEIPT_VERSION
            or receipt.get("admission_basis") != "exact_native_d1_tokenizer_counts"
            or receipt.get("all_admitted") is not True):
        raise CaseError("context-admission receipt is not a passing exact-token receipt")


def _profile_receipt(profile: dict[str, Any], repo_root: Path) -> dict[str, Any]:
    return {
        **profile,
        "profile_source_file": "world/provider_catalog.py",
        "profile_source_file_sha256": hashlib.sha256(
            (repo_root / "world" / "provider_catalog.py").read_bytes()
        ).hexdigest(),
        "per_request_input_ceiling": profile["context_tokens"] - profile["output_reserve_tokens"],
        "live_profile_verification_required_before_post": (
            "runner.run_score_batches verifies served model digest, server version, template and context against this profile before any Score POST"
        ),
    }


def build_score_context_admission(request_artifact_path: str | Path, *, approved_jit_sha256: str) -> dict[str, Any]:
    """Build an offline exact-token receipt and binding for a frozen Score artifact."""
    from .run_manifest import MAX_REQUEST_TOKENS, MAX_SCORE_CALLS, _outside_repo
    from world.provider_catalog import SYSTEM_ONE_VERIFIED_PROFILE

    artifact_path = _outside_repo(Path(request_artifact_path))
    try:
        artifact_raw = artifact_path.read_bytes()
        artifact = json.loads(artifact_raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CaseError("frozen Score request artifact cannot be read as JSON") from error
    batches = artifact.get("requests") if isinstance(artifact, dict) else None
    if not isinstance(batches, list) or not batches or len(batches) > MAX_SCORE_CALLS:
        raise CaseError("frozen Score request artifact must contain a non-empty requests list")
    call_ids = [batch.get("call_id") if isinstance(batch, dict) else None for batch in batches]
    if (any(not isinstance(call_id, str) or not call_id for call_id in call_ids)
            or len(set(call_ids)) != len(call_ids)):
        raise CaseError("frozen Score request artifact call IDs must be non-empty and unique")
    if (not isinstance(approved_jit_sha256, str) or len(approved_jit_sha256) != 64
            or any(char not in "0123456789abcdef" for char in approved_jit_sha256)):
        raise CaseError("approved JIT SHA-256 must be a lowercase hexadecimal digest")

    profile = SYSTEM_ONE_VERIFIED_PROFILE.model_dump(mode="json")
    tokenizer_config, specials = _load_tokenizer_config(profile["tokenizer_sha256"])
    tokenizer = _load_exact_tokenizer(profile)
    results = []
    all_admitted = True
    for batch in batches:
        if (not isinstance(batch, dict) or not isinstance(batch.get("call_id"), str)
                or not isinstance(batch.get("request_json"), str)
                or not isinstance(batch.get("request_sha256"), str)):
            raise CaseError("frozen Score request artifact contains a malformed batch")
        actual_hash = hashlib.sha256(batch["request_json"].encode("utf-8")).hexdigest()
        if batch["request_sha256"] != actual_hash:
            raise CaseError("frozen Score request artifact contains a mismatched body hash")
        packing = _exact_score_packing_results(batch["request_json"], specials, tokenizer)
        admitted = all(item["request_input_tokens"] <= MAX_REQUEST_TOKENS
                       and item["largest_row_input_tokens"] <= MAX_REQUEST_TOKENS
                       for item in packing)
        all_admitted = all_admitted and admitted
        results.append({"call_id": batch["call_id"], "request_sha256": actual_hash,
                        "packing_results": packing, "admitted": admitted})

    request_set_digest = score_request_set_sha256(batches)
    ceiling = profile["context_tokens"] - profile["output_reserve_tokens"]
    unsigned = {
        "receipt_version": _EXACT_RECEIPT_VERSION,
        "admission_basis": "exact_native_d1_tokenizer_counts",
        "request_artifact_path": str(artifact_path),
        "request_file_sha256": hashlib.sha256(artifact_raw).hexdigest(),
        "request_set_sha256": request_set_digest,
        "approved_jit_sha256": approved_jit_sha256,
        "model_profile": _profile_receipt(profile, _profile_source_root().resolve()),
        "tokenizer": {"file_sha256": profile["tokenizer_sha256"],
                      "tokenizers_package_version": _TOKENIZERS_PACKAGE_VERSION,
                      "config_checks": {
                          "model_type": tokenizer_config["model"]["type"],
                          "normalizer": tokenizer_config.get("normalizer"),
                          "pretokenizer": tokenizer_config["pre_tokenizer"],
                          "added_tokens_count": len(tokenizer_config.get("added_tokens", [])),
                      }},
        "ollama_d1_source": _OLLAMA_D1_SOURCE,
        "supported_set_sizes": list(_SUPPORTED_SET_SIZES),
        "per_request_token_ceiling": min(MAX_REQUEST_TOKENS, ceiling),
        "results": results,
        "all_admitted": all_admitted,
        "limitations": [
            "Exact local tokenizer counts and pinned source reproduction do not establish live server acceptance or usage.",
            "This receipt does not authorize provider inference.",
        ],
    }
    unsigned["receipt_sha256"] = sha256(unsigned)
    raw_receipt = json.dumps(unsigned, indent=2, ensure_ascii=False).encode("utf-8") + b"\n"
    binding = {
        "receipt_path": "",
        "receipt_file_sha256": hashlib.sha256(raw_receipt).hexdigest(),
        "receipt_sha256": unsigned["receipt_sha256"],
        "request_artifact_path": str(artifact_path),
        "request_file_sha256": unsigned["request_file_sha256"],
        "request_set_sha256": request_set_digest,
        "approved_jit_sha256": approved_jit_sha256,
    }
    return {"receipt": unsigned, "receipt_bytes": raw_receipt,
            "manifest_binding": binding}


def write_score_context_admission(request_artifact_path: str | Path, receipt_path: str | Path,
                                  *, approved_jit_sha256: str) -> dict[str, Any]:
    """Write a new exact-token receipt outside the repository without overwriting."""
    from .run_manifest import _outside_repo, _write_json_atomic

    target = _outside_repo(Path(receipt_path))
    built = build_score_context_admission(request_artifact_path,
                                          approved_jit_sha256=approved_jit_sha256)
    receipt = built["receipt"]
    raw = built["receipt_bytes"]
    binding = built["manifest_binding"]
    binding["receipt_path"] = str(target)
    binding["receipt_file_sha256"] = hashlib.sha256(raw).hexdigest()
    _write_json_atomic(target, receipt, exclusive=True)
    if target.read_bytes() != raw:
        raise CaseError("saved context-admission receipt differs from its bound bytes")
    return {
        "manifest_binding": binding,
        "all_admitted": receipt["all_admitted"],
        "request_count": len(receipt["results"]),
        "maximum_request_tokens": max(
            max(row["request_input_tokens"] for row in result["packing_results"])
            for result in receipt["results"]
        ),
        "maximum_row_tokens": max(
            max(row["largest_row_input_tokens"] for row in result["packing_results"])
            for result in receipt["results"]
        ),
    }


def validate_score_context_admission(batches: list[dict[str, Any]],
                                     manifest: dict[str, Any]) -> None:
    """Validate exact token receipt and frozen artifact before ledger/network use."""
    from .run_manifest import MAX_REQUEST_TOKENS, MAX_TOTAL_TOKENS, _outside_repo

    binding = manifest.get("score_context_admission")
    required = {"receipt_path", "receipt_file_sha256", "receipt_sha256",
                "request_artifact_path", "request_file_sha256", "request_set_sha256",
                "approved_jit_sha256"}
    if not isinstance(binding, dict) or set(binding) != required:
        raise CaseError("Score stage requires a complete frozen context-admission receipt binding")
    if binding["approved_jit_sha256"] != manifest.get("approved_jit_sha256"):
        raise CaseError("context-admission receipt is bound to another approved JIT")

    repo_root = _profile_source_root().resolve()
    receipt_path = _outside_repo(Path(binding["receipt_path"]))
    request_path = _outside_repo(Path(binding["request_artifact_path"]))
    if str(receipt_path) != binding["receipt_path"] or str(request_path) != binding["request_artifact_path"]:
        raise CaseError("context-admission artifact paths must be absolute and canonical")
    try:
        receipt_raw = receipt_path.read_bytes()
    except OSError as error:
        raise CaseError("bound context-admission receipt is unavailable") from error
    outer_hash = hashlib.sha256(receipt_raw).hexdigest()
    if outer_hash != binding["receipt_file_sha256"]:
        raise CaseError("context-admission receipt file hash mismatch")
    try:
        receipt = json.loads(receipt_raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CaseError("bound context-admission receipt is invalid JSON") from error
    if not isinstance(receipt, dict):
        raise CaseError("bound context-admission receipt must be a JSON object")
    receipt_digest = receipt.get("receipt_sha256")
    unhashed_receipt = {key: value for key, value in receipt.items() if key != "receipt_sha256"}
    if receipt_digest != sha256(unhashed_receipt) or receipt_digest != binding["receipt_sha256"]:
        raise CaseError("context-admission receipt canonical digest mismatch")
    _validate_exact_receipt_version(receipt)

    try:
        request_raw = request_path.read_bytes()
        request_artifact = json.loads(request_raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CaseError("bound Score request artifact is unavailable or invalid") from error
    request_file_hash = hashlib.sha256(request_raw).hexdigest()
    if (request_file_hash != binding["request_file_sha256"]
            or request_file_hash != receipt.get("request_file_sha256")):
        raise CaseError("bound Score request artifact file hash mismatch")
    frozen_artifact_batches = request_artifact.get("requests") if isinstance(request_artifact, dict) else None
    if not isinstance(frozen_artifact_batches, list) or len(frozen_artifact_batches) != len(batches):
        raise CaseError("bound Score request artifact does not cover every submitted batch")
    for frozen, submitted in zip(frozen_artifact_batches, batches, strict=True):
        if (not isinstance(frozen, dict)
                or frozen.get("call_id") != submitted.get("call_id")
                or frozen.get("request_json") != submitted.get("request_json")
                or frozen.get("request_sha256") != submitted.get("request_sha256")):
            raise CaseError("submitted Score batches differ from the bound raw request artifact")

    if receipt.get("request_file_sha256") != binding["request_file_sha256"]:
        raise CaseError("context-admission receipt is bound to another request artifact")
    if (receipt.get("request_artifact_path") != str(request_path)
            or receipt.get("request_set_sha256") != binding["request_set_sha256"]
            or receipt.get("approved_jit_sha256") != binding["approved_jit_sha256"]):
        raise CaseError("context-admission receipt request or JIT binding mismatch")
    if receipt.get("ollama_d1_source") != _OLLAMA_D1_SOURCE:
        raise CaseError("context-admission receipt is bound to another Ollama source version")

    from world.provider_catalog import SYSTEM_ONE_VERIFIED_PROFILE

    profile = SYSTEM_ONE_VERIFIED_PROFILE.model_dump(mode="json")
    receipt_profile = receipt.get("model_profile")
    if receipt_profile != _profile_receipt(profile, repo_root):
        raise CaseError("context-admission receipt differs from the current pinned model profile")
    manifest_profile = manifest.get("profile")
    if (not isinstance(manifest_profile, dict)
            or any(manifest_profile.get(key) != profile[key] for key in profile)):
        raise CaseError("Score manifest differs from the pinned context-admission profile")

    tokenizer_config, specials = _load_tokenizer_config(profile["tokenizer_sha256"])
    tokenizer = _load_exact_tokenizer(profile)
    expected_tokenizer = {
        "file_sha256": profile["tokenizer_sha256"],
        "tokenizers_package_version": _TOKENIZERS_PACKAGE_VERSION,
        "config_checks": {
            "model_type": tokenizer_config["model"]["type"],
            "normalizer": tokenizer_config.get("normalizer"),
            "pretokenizer": tokenizer_config["pre_tokenizer"],
            "added_tokens_count": len(tokenizer_config.get("added_tokens", [])),
        },
    }
    if receipt.get("tokenizer") != expected_tokenizer:
        raise CaseError("context-admission receipt tokenizer metadata differs from the pinned file/runtime")

    call_ids = [batch.get("call_id") for batch in batches]
    request_hashes = [batch.get("request_sha256") for batch in batches]
    if (call_ids != manifest.get("score_call_ids")
            or request_hashes != [manifest.get("score_request_sha256", {}).get(call_id)
                                  for call_id in call_ids]):
        raise CaseError("Score batches differ from the ordered run-manifest request hashes")
    if score_request_set_sha256(batches) != binding["request_set_sha256"]:
        raise CaseError("ordered Score request-set digest differs from the frozen manifest binding")
    receipt_results = receipt.get("results")
    if not isinstance(receipt_results, list) or len(receipt_results) != len(batches):
        raise CaseError("context-admission receipt does not cover every Score request")

    ceiling = manifest.get("limits", {}).get("per_request_tokens")
    expected_ceiling = profile["context_tokens"] - profile["output_reserve_tokens"]
    if (ceiling != expected_ceiling or ceiling != MAX_REQUEST_TOKENS
            or receipt_profile.get("per_request_input_ceiling") != expected_ceiling
            or receipt.get("per_request_token_ceiling") != ceiling
            or receipt.get("supported_set_sizes") != list(_SUPPORTED_SET_SIZES)):
        raise CaseError("context-admission token ceiling differs from the pinned context profile")

    aggregate_worst_case = 0
    for batch, admitted in zip(batches, receipt_results, strict=True):
        if not isinstance(admitted, dict) or not isinstance(batch.get("request_json"), str):
            raise CaseError("context-admission receipt contains a malformed batch result")
        call_id = batch.get("call_id")
        if (admitted.get("call_id") != call_id
                or admitted.get("request_sha256") != batch.get("request_sha256")):
            raise CaseError("context-admission receipt order or request hash differs from Score batches")
        recomputed = _exact_score_packing_results(batch["request_json"], specials, tokenizer)
        if recomputed != admitted.get("packing_results"):
            raise CaseError(f"{call_id} exact d1 context counts differ from the reviewed receipt")
        worst_request = _assert_exact_packing_limits(call_id, recomputed, ceiling)
        if admitted.get("admitted") is not True:
            raise CaseError(f"{call_id} is not admitted by the exact d1 token receipt")
        aggregate_worst_case += worst_request

    if len(batches) > manifest.get("limits", {}).get("score_calls", 0):
        raise CaseError("Score stage exceeds its frozen call-count ceiling")
    if aggregate_worst_case > min(MAX_TOTAL_TOKENS, manifest.get("limits", {}).get("total_tokens", 0)):
        raise CaseError("Score stage aggregate exact-token count exceeds its frozen token budget")
