"""Deterministic, offline analysis of constructed decision-loop traces."""

import hashlib
import json


SUPPORTED_PACKET_CONTRACTS = {("hotel-decision-packet", 1)}
DEFAULT_REPEAT_THRESHOLDS = (2, 3, 5)
DEFAULT_SITUATION_CYCLE_WINDOWS = (4, 10)
PROGRESS_MARKERS = {
    "activity_started",
    "evidence_written",
    "offer_response",
    "resource_claimed",
    "state_change_observed",
    "task_claimed",
}
DECISION_STATES = {"applied", "pending", "answered", "claimed", "failed"}
DECISION_EXPECTATION_FIELDS = {
    "presentation_relation",
    "same_time_exact_repeat_count",
    "same_time_typed_failure_count",
    "repeat_thresholds",
    "typed_failure_repeat_thresholds",
    "progress_classification",
}
TOTAL_EXPECTATION_FIELDS = {"claim_reclaim_count", "decision_count", "provider_attempt_count"}
SYNTHETIC_PROJECTION_CONTRACTS = {
    ("constructed.closed-world-transition", 1): {
        "fields": ("task_status", "activity_id"),
        "failure_kinds": {"constructed-failure"},
    },
}


def _canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def canonical_packet_fingerprint(packet):
    """Match runtime packet semantics: ignore only the top-level request_id."""
    if not isinstance(packet, dict):
        raise ValueError("packet must be an object")
    normalized = {key: value for key, value in packet.items() if key != "request_id"}
    return hashlib.sha256(_canonical_json(normalized).encode("utf-8")).hexdigest()


def validate_case(case):
    if not isinstance(case, dict) or not isinstance(case.get("id"), str):
        raise ValueError("case requires a string id")
    if not isinstance(case.get("provenance"), str):
        raise ValueError(f"{case['id']}: provenance must be a string")
    decisions = case.get("decisions")
    if not isinstance(decisions, list):
        raise ValueError(f"{case['id']}: decisions must be a list")
    seen_ids = set()
    seen_sequences = set()
    for item in decisions:
        if not isinstance(item, dict):
            raise ValueError(f"{case['id']}: decision rows must be objects")
        decision_id = item.get("decision_id")
        if not isinstance(decision_id, str) or decision_id in seen_ids:
            raise ValueError(f"{case['id']}: decision ids must be unique strings")
        seen_ids.add(decision_id)
        sequence = item.get("sequence")
        if type(sequence) is not int or sequence < 0 or sequence in seen_sequences:
            raise ValueError(f"{case['id']}: decision sequences must be unique nonnegative integers")
        seen_sequences.add(sequence)
        if not isinstance(item.get("owner"), str):
            raise ValueError(f"{case['id']}: each decision requires an owner label")
        if type(item.get("logical_time")) is not int:
            raise ValueError(f"{case['id']}: logical_time must be an integer")
        if not isinstance(item.get("packet"), dict):
            raise ValueError(f"{case['id']}: each decision requires a packet object")
        contract = item.get("packet_contract")
        if not isinstance(contract, dict) or not isinstance(contract.get("id"), str):
            raise ValueError(f"{case['id']}: each decision requires a packet contract")
        if type(contract.get("version")) is not int:
            raise ValueError(f"{case['id']}: packet contract version must be an integer")
        if not isinstance(item.get("selected_option_id"), str):
            raise ValueError(f"{case['id']}: each decision requires a selected option id")
        decision_state = item.get("decision_state")
        if not isinstance(decision_state, str) or decision_state not in DECISION_STATES:
            raise ValueError(f"{case['id']}: decision_state must be a recognized state")
        outcome = item.get("outcome")
        if outcome is not None and (
                not isinstance(outcome, dict)
                or not isinstance(outcome.get("kind"), str)
                or not outcome["kind"]
                or not isinstance(outcome.get("status"), str)
                or not outcome["status"]):
            raise ValueError(f"{case['id']}: outcome requires nonempty typed kind and status strings")
        projection = item.get("progress_projection")
        if projection is not None and not isinstance(projection, dict):
            raise ValueError(f"{case['id']}: progress_projection must be an object when supplied")
        markers = item.get("progress_markers", [])
        if (not isinstance(markers, list)
                or any(not isinstance(marker, str) or marker not in PROGRESS_MARKERS for marker in markers)):
            raise ValueError(f"{case['id']}: progress markers must be allow-listed")
        attempts = item.get("provider_attempts", [])
        if not isinstance(attempts, list):
            raise ValueError(f"{case['id']}: provider_attempts must be a list")
        reclaims = item.get("claim_reclaim_count", 0)
        if type(reclaims) is not int or reclaims < 0:
            raise ValueError(f"{case['id']}: claim_reclaim_count must be nonnegative")
    expected = case.get("expected")
    if not isinstance(expected, dict) or not expected:
        raise ValueError(f"{case['id']}: a nonempty expected rubric is required")
    for decision_id, fields in expected.items():
        if decision_id == "_situation_cycle_pairs":
            if not isinstance(fields, list):
                raise ValueError(f"{case['id']}: _situation_cycle_pairs expectation must be a list")
        elif decision_id == "_totals":
            if not isinstance(fields, dict) or not fields:
                raise ValueError(f"{case['id']}: _totals expectation must be a nonempty object")
            if any(field not in TOTAL_EXPECTATION_FIELDS for field in fields):
                raise ValueError(f"{case['id']}: _totals expectation contains an unknown output field")
        elif decision_id not in seen_ids or not isinstance(fields, dict) or not fields:
            raise ValueError(f"{case['id']}: decision expectations require a known id and nonempty object")
        elif any(field not in DECISION_EXPECTATION_FIELDS for field in fields):
            raise ValueError(f"{case['id']}: decision expectation contains an unknown output field")
    return case


def validate_manifest(manifest):
    if (not isinstance(manifest, dict)
            or type(manifest.get("manifest_version")) is not int
            or manifest["manifest_version"] != 1):
        raise ValueError("unsupported manifest version")
    if manifest.get("provenance") != "constructed":
        raise ValueError("the executable study manifest must be labeled constructed")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("manifest requires at least one case")
    case_ids = set()
    for case in cases:
        validate_case(case)
        if case.get("provenance") != "constructed":
            raise ValueError("all executable fixture cases must be labeled constructed")
        if case["id"] in case_ids:
            raise ValueError("case ids must be unique")
        case_ids.add(case["id"])
    return manifest


def _packet_contract(item):
    contract = item["packet_contract"]
    key = (contract["id"], contract["version"])
    return key if key in SUPPORTED_PACKET_CONTRACTS else None


def _progress_classification(case, item):
    if item.get("decision_state") != "applied":
        return "progress_unknown"
    if item.get("progress_markers"):
        return "mechanical_progress_observed"
    if case.get("provenance") != "constructed":
        return "progress_unknown"
    outcome = item.get("outcome")
    projection = item.get("progress_projection")
    if not isinstance(outcome, dict) or outcome.get("status") != "failed":
        return "progress_unknown"
    if not isinstance(projection, dict):
        return "progress_unknown"
    action = projection.get("action_family")
    version = projection.get("version")
    if type(version) is not int or not isinstance(action, str):
        return "progress_unknown"
    contract = SYNTHETIC_PROJECTION_CONTRACTS.get((action, version))
    if contract is None or outcome.get("kind") not in contract["failure_kinds"]:
        return "progress_unknown"
    before = projection.get("before")
    after = projection.get("after")
    if not isinstance(before, dict) or not isinstance(after, dict):
        return "progress_unknown"
    if any(field not in before or field not in after for field in contract["fields"]):
        return "progress_unknown"
    if any(before[field] != after[field] for field in contract["fields"]):
        return "mechanical_progress_observed"
    return "no_progress_supported"


def _situation_cycle_candidates(decisions, situation_cycle_windows):
    by_owner = {}
    for item in decisions:
        if item.get("decision_state") != "applied":
            continue
        situation = item["packet"].get("situation")
        if situation is None:
            continue
        by_owner.setdefault(item["owner"], []).append((item, _canonical_json(situation)))

    candidates = {}
    maximum_window = max(situation_cycle_windows)
    for owner, rows in by_owner.items():
        for end in range(len(rows)):
            end_item, end_state = rows[end]
            first_candidate = max(0, end - maximum_window + 1)
            for start in range(first_candidate, end):
                start_item, start_state = rows[start]
                distance = end - start + 1
                if start_state != end_state or distance < 3 or not any(
                        distance <= window for window in situation_cycle_windows):
                    continue
                # A situation cycle leaves its starting situation before returning.
                # Identical situations are repetition, not A-B-A movement.
                if len({state for _, state in rows[start:end + 1]}) < 2:
                    continue
                key = (owner, start_item["decision_id"], end_item["decision_id"])
                candidates.setdefault(key, set()).update(
                    window for window in situation_cycle_windows if distance <= window
                )
    return [
        {"owner": owner, "first_decision_id": first_id, "last_decision_id": last_id,
         "windows": sorted(windows)}
        for (owner, first_id, last_id), windows in sorted(candidates.items())
    ]


def analyze_case(case, *, thresholds=DEFAULT_REPEAT_THRESHOLDS,
                 situation_cycle_windows=DEFAULT_SITUATION_CYCLE_WINDOWS):
    validate_case(case)
    if any(type(value) is not int or value < 2 for value in thresholds):
        raise ValueError("repeat thresholds must be integers of at least two")
    if any(type(value) is not int or value < 2 for value in situation_cycle_windows):
        raise ValueError("situation-cycle windows must be integers of at least two decisions")
    if sorted(set(thresholds)) != list(thresholds) or sorted(set(situation_cycle_windows)) != list(situation_cycle_windows):
        raise ValueError("thresholds and windows must be unique and ascending")

    decisions = sorted(case["decisions"], key=lambda item: item["sequence"])
    previous_by_owner = {}
    exact_counts = {}
    failure_counts = {}
    results = []
    for item in decisions:
        owner = item["owner"]
        contract = _packet_contract(item)
        fingerprint = canonical_packet_fingerprint(item["packet"])
        previous = previous_by_owner.get(owner)
        if contract is None:
            presentation = "incomparable"
        elif previous is None:
            presentation = "no_prior"
        elif previous["contract"] != contract:
            presentation = "incomparable"
        elif previous["fingerprint"] == fingerprint:
            presentation = "presentation_identical"
        else:
            presentation = "presentation_changed"
        previous_by_owner[owner] = {"contract": contract, "fingerprint": fingerprint}

        exact_key = (owner, item["logical_time"], contract, fingerprint)
        exact_count = exact_counts.get(exact_key, 0) + 1 if contract is not None else 1
        if contract is not None:
            exact_counts[exact_key] = exact_count

        outcome = item.get("outcome") or {}
        failed = item.get("decision_state") == "applied" and outcome.get("status") == "failed"
        failure_key = (owner, item["logical_time"], item["selected_option_id"],
                       outcome.get("kind"), outcome.get("status"))
        failure_count = failure_counts.get(failure_key, 0) + 1 if failed else 1
        if failed:
            failure_counts[failure_key] = failure_count

        results.append({
            "decision_id": item["decision_id"],
            "owner": owner,
            "logical_time": item["logical_time"],
            "presentation_relation": presentation,
            "same_time_exact_repeat_count": exact_count,
            "same_time_typed_failure_count": failure_count,
            "repeat_thresholds": {
                str(threshold): exact_count >= threshold for threshold in thresholds
            },
            "typed_failure_repeat_thresholds": {
                str(threshold): failure_count >= threshold for threshold in thresholds
            },
            "progress_classification": _progress_classification(case, item),
        })

    return {
        "case_id": case["id"],
        "provenance": case["provenance"],
        "decision_count": len({item["decision_id"] for item in decisions}),
        "provider_attempt_count": sum(len(item.get("provider_attempts", [])) for item in decisions),
        "claim_reclaim_count": sum(item.get("claim_reclaim_count", 0) for item in decisions),
        "decisions": results,
        "situation_cycle_candidates": _situation_cycle_candidates(decisions, situation_cycle_windows),
    }


def analyze_manifest(manifest, *, thresholds=DEFAULT_REPEAT_THRESHOLDS,
                     situation_cycle_windows=DEFAULT_SITUATION_CYCLE_WINDOWS):
    validate_manifest(manifest)
    return {
        "manifest_version": manifest["manifest_version"],
        "provenance": "constructed",
        "thresholds": list(thresholds),
        "situation_cycle_windows": list(situation_cycle_windows),
        "cases": [analyze_case(case, thresholds=thresholds, situation_cycle_windows=situation_cycle_windows)
                  for case in manifest["cases"]],
    }


def compare_case_expectations(case, result):
    """Return bounded scalar mismatches between a frozen case rubric and analysis."""
    expected = case.get("expected")
    if not isinstance(expected, dict) or not expected:
        raise ValueError("case requires a nonempty expected rubric")
    by_id = {item["decision_id"]: item for item in result["decisions"]}
    mismatches = []
    for key, expected_value in expected.items():
        if key == "_situation_cycle_pairs":
            actual = result["situation_cycle_candidates"]
            if actual != expected_value:
                mismatches.append({"field": "situation_cycle_candidates", "expected": expected_value, "actual": actual})
        elif key == "_totals":
            for field, value in expected_value.items():
                if result.get(field) != value:
                    mismatches.append({"field": field, "expected": value,
                                       "actual": result.get(field)})
        else:
            actual_item = by_id.get(key)
            for field, value in expected_value.items():
                actual = actual_item.get(field) if actual_item is not None else None
                if actual != value:
                    mismatches.append({"field": f"{key}.{field}", "expected": value,
                                       "actual": actual})
    return mismatches
