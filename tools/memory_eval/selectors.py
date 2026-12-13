"""Pure memory selector policies. No provider or repository side effects."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from itertools import combinations
from typing import Any

from .contracts import CaseError, candidate_ids, correction_components, source_key, validate_score_map


POLICY_IDS = ("D-v1", "S-v1", "G-v1", "H-v1", "HR-v1")
REFERENCE_POLICY_IDS = ("R-v1", "N-v1", "F-v1")


def _sequence(record: dict[str, Any]) -> tuple[int, int]:
    value = record.get("source_event_sequence")
    return (0, 0) if value is None else (1, int(value))


def _newest_key(group: list[dict[str, Any]]) -> tuple[int, int, int]:
    return max((int(item.get("learned_at", 0)), *_sequence(item)) for item in group)


def _component_id(group: list[dict[str, Any]]) -> str:
    return min(source_key(item) for item in group)


def _d_score(group: list[dict[str, Any]], options: list[dict[str, Any]]) -> int:
    activities = {item.get("activity_code") for item in options}
    intentions = {item.get("intention_code") for item in options}
    targets = {item.get("target_location_id") for item in options if item.get("target_location_id")}
    best = 0
    for item in group:
        value = item.get("value") if isinstance(item.get("value"), dict) else {}
        score = 4 * (value.get("activity_code") in activities and value.get("activity_code") is not None)
        score += 3 * (value.get("intention_code") in intentions and value.get("intention_code") is not None)
        target = value.get("target_location_code", value.get("target_location_id"))
        score += 2 * (target in targets and target is not None)
        best = max(best, score)
    return best


def _tokens(values: list[Any]) -> set[str]:
    text = " ".join(value for value in values if isinstance(value, str))
    return set(re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", text).casefold()))


def _lexical_score(group: list[dict[str, Any]], options: list[dict[str, Any]]) -> int:
    fields = ("activity_code", "intention_code", "target_location_code", "target_location_id",
              "status", "outcome", "value")
    memory_values: list[Any] = []
    for record in group:
        memory_values.extend((record.get("predicate"), record.get("subject_kind")))
        value = record.get("value") if isinstance(record.get("value"), dict) else {}
        memory_values.extend(value.get(field) for field in fields)
    option_values: list[Any] = []
    for option in options:
        option_values.extend(option.get(field) for field in (
            "id", "label", "reason", "activity_code", "intention_code", "target_location_id"))
    return len(_tokens(memory_values) & _tokens(option_values))


def _record_rank(record: dict[str, Any], candidate_id: str, scores: dict[str, float]) -> tuple[Any, ...]:
    seq = _sequence(record)
    return (-float(scores[candidate_id]), -int(record.get("learned_at", 0)), -seq[0], -seq[1], source_key(record))


def _group_rank(group: list[dict[str, Any]], id_by_source: dict[str, str], scores: dict[str, float]) -> tuple[Any, ...]:
    maximum = max(float(scores[id_by_source[source_key(item)]]) for item in group)
    newest = _newest_key(group)
    return (-maximum, -newest[0], -newest[1], -newest[2], _component_id(group))


def _admit(groups, ordered, cost_oracle, token_budget, record_budget, reserved=None):
    selected: list[str] = []
    skipped: list[dict[str, Any]] = []
    used_tokens = 0
    used_groups: set[str] = set()

    def consider(group, is_reserved=False):
        nonlocal used_tokens, selected
        gid = _component_id(group)
        if gid in used_groups:
            return
        ids = [cost_oracle._candidate_id_by_source[source_key(item)] for item in group]
        proposed = selected + ids
        cost = cost_oracle.cost(proposed)
        reason = None
        if len(selected) + len(ids) > record_budget:
            reason = "over_record_budget"
        elif cost > token_budget:
            reason = "over_token_budget"
        if reason:
            skipped.append({"group_id": gid, "candidate_ids": ids, "reason": reason,
                            "reserved": bool(is_reserved)})
        else:
            selected = proposed
            used_tokens = cost
        used_groups.add(gid)

    if reserved is not None:
        consider(reserved, is_reserved=True)
    for group in ordered:
        consider(group)
    return {"selected_ids": selected, "skipped_groups": skipped,
            "used_tokens": used_tokens, "record_budget": record_budget,
            "token_budget": token_budget}


def select(case: dict[str, Any], policy_id: str, scores: dict[str, float], *,
           cost_oracle, token_budget: int = 1500, record_budget: int = 4,
           allow_test_costs: bool = False) -> dict[str, Any]:
    if policy_id not in POLICY_IDS:
        raise CaseError(f"unsupported selector {policy_id}")
    if token_budget != 1500 or record_budget != 4:
        raise CaseError("v1 bounded selectors use the fixed four-record/1,500-token budget")
    if getattr(cost_oracle, "test_only", False) and not allow_test_costs:
        raise CaseError("test-only token costs cannot be used for a frozen evaluation")
    cost_oracle.verify_binding(case, policy_id)
    score_errors = validate_score_map(case, scores)
    if score_errors:
        raise CaseError("; ".join(score_errors))
    ids = list(candidate_ids(case))
    id_by_source = {source_key(record): candidate_id
                    for candidate_id, record in zip(ids, sorted(case["candidates"], key=source_key))}
    groups = correction_components(case)

    if policy_id == "D-v1":
        ordered = sorted(groups, key=lambda group: (-_d_score(group, case["options"]),
                                                    -_newest_key(group)[0], -_newest_key(group)[1],
                                                    -_newest_key(group)[2], _component_id(group)))
    elif policy_id == "S-v1":
        ranked_records = sorted(case["candidates"], key=lambda item: _record_rank(
            item, id_by_source[source_key(item)], scores))
        first_seen = []
        group_by_source = {source_key(item): group for group in groups for item in group}
        seen = set()
        for item in ranked_records:
            group = group_by_source[source_key(item)]
            gid = _component_id(group)
            if gid not in seen:
                first_seen.append(group)
                seen.add(gid)
        ordered = first_seen
    elif policy_id == "G-v1":
        ordered = sorted(groups, key=lambda group: _group_rank(group, id_by_source, scores))
    else:
        # H and HR share a component-aware lexical shortlist capped at 16 records.
        lexical_order = sorted(groups, key=lambda group: (-_lexical_score(group, case["options"]),
                                                          -_newest_key(group)[0], -_newest_key(group)[1],
                                                          -_newest_key(group)[2], _component_id(group)))
        shortlisted = []
        count = 0
        for group in lexical_order:
            if count + len(group) <= 16:
                shortlisted.append(group)
                count += len(group)
        ordered = sorted(shortlisted, key=lambda group: _group_rank(group, id_by_source, scores))
    reserve = None
    reserve_ineligible = None
    if policy_id == "HR-v1":
        pairs = [group for group in groups if len(group) == 2 and
                 sum(item.get("correction_of_id") is not None or
                     item.get("correction_of_synthetic_source_id") is not None for item in group) == 1 and
                 max(scores[id_by_source[source_key(item)]] for item in group) >= 2.0]
        if pairs:
            reserve = min(pairs, key=lambda group: (-max(scores[id_by_source[source_key(item)]] for item in group),
                                                    -_newest_key(group)[0], _component_id(group)))
            reserve_ids = [id_by_source[source_key(item)] for item in reserve]
            pair_cost = cost_oracle.cost(reserve_ids)
            if len(reserve) > record_budget or pair_cost > token_budget:
                reserve_ineligible = "reserve_ineligible_over_budget"
                reserve = None
    result = _admit(groups, ordered, cost_oracle, token_budget, record_budget, reserved=reserve)
    result.update({"policy_id": policy_id, "reserve_ineligible": reserve_ineligible,
                   "shortlist_ids": [id_by_source[source_key(item)] for group in ordered for item in group]
                   if policy_id in {"H-v1", "HR-v1"} else None})
    result["token_cost_manifest"] = cost_oracle.manifest()
    return result


def select_reference(case: dict[str, Any], policy_id: str, *, cost_oracle,
                     direct_relevant_source_keys: list[str] | None = None,
                     scores: dict[str, float] | None = None,
                     token_budget: int = 1500, record_budget: int = 4,
                     allow_test_costs: bool = False) -> dict[str, Any]:
    """Build explicit direct, low-score, or full-history reference subsets.

    R/N use the same bounded atomic admission as experimental selectors. R
    requires a reviewed explicit relevance annotation; N excludes those keys
    and is only a low-shared-Score reference, not independent ground truth.
    F selects the complete candidate ledger without truncation or the bounded
    record/token budget. The caller must enforce the Choice context ceiling.
    """
    if policy_id not in REFERENCE_POLICY_IDS:
        raise CaseError(f"unsupported reference selector {policy_id}")
    errors = validate_score_map(case, scores) if scores is not None else []
    if errors:
        raise CaseError("; ".join(errors))
    if policy_id == "N-v1" and scores is None:
        raise CaseError("N-v1 requires the shared Score vector")
    if policy_id in {"R-v1", "N-v1"} and direct_relevant_source_keys is None:
        raise CaseError(f"{policy_id} requires explicit direct-relevance source annotations")
    if policy_id in {"R-v1", "N-v1"} and (token_budget != 1500 or record_budget != 4):
        raise CaseError("R-v1 and N-v1 use the fixed four-record/1,500-token budget")
    if getattr(cost_oracle, "test_only", False) and not allow_test_costs:
        raise CaseError("test-only token costs cannot be used for a frozen evaluation")
    cost_oracle.verify_binding(case, policy_id)

    ids = candidate_ids(case)
    id_by_source = {source: candidate_id for candidate_id, source in ids.items()}
    groups = correction_components(case)
    annotations = set(direct_relevant_source_keys or [])
    unknown = annotations - set(id_by_source)
    if unknown:
        raise CaseError(f"reference relevance annotation has unknown source keys: {sorted(unknown)}")

    if policy_id == "F-v1":
        selected = list(ids)
        tokens = cost_oracle.cost(selected)
        result = {"selected_ids": selected, "used_tokens": tokens,
                  "record_budget": None, "token_budget": None,
                  "reference_basis": "complete_owner_visible_candidate_ledger_no_truncation"}
    else:
        eligible = []
        for group in groups:
            keys = {source_key(record) for record in group}
            if policy_id == "R-v1" and keys & annotations:
                eligible.append(group)
            elif policy_id == "N-v1" and not keys & annotations:
                eligible.append(group)
        if policy_id == "R-v1":
            ordered = sorted(eligible, key=_component_id)
            basis = "explicit_direct_relevance_annotations_with_atomic_components"
        else:
            ordered = sorted(eligible, key=lambda group: (
                sum(float(scores[id_by_source[source_key(item)]]) for item in group) / len(group),
                _component_id(group)))
            basis = "lowest_shared_score_non_annotated_components_not_ground_truth"
        result = _admit(eligible, ordered, cost_oracle, token_budget, record_budget)
        result["reference_basis"] = basis
    result.update({"policy_id": policy_id, "token_cost_manifest": cost_oracle.manifest()})
    return result


def find_token_matched_control_pair(case: dict[str, Any], target_source_keys: list[str], *,
                                    approved_control_source_keys: list[str],
                                    independently_relevant_source_keys: list[str],
                                    cost_oracle, allow_test_costs: bool = False) -> dict[str, Any]:
    """Choose an approved, unrelated observed pair within 5% incremental tokens.

    Semantic neutrality is a required independent annotation, supplied as the
    approved source-key set. This function only enforces mechanical exclusions
    and deterministic token matching.
    """
    from .contracts import validate_case

    if getattr(cost_oracle, "test_only", False) and not allow_test_costs:
        raise CaseError("test-only token costs cannot be used for a frozen evaluation")
    cost_oracle.verify_binding(case, "R-v1")
    errors = validate_case(case)
    if errors:
        raise CaseError("; ".join(errors))
    ids = candidate_ids(case)
    id_by_source = {source: candidate_id for candidate_id, source in ids.items()}
    universe = set(id_by_source)
    target = set(target_source_keys)
    approved = set(approved_control_source_keys)
    relevant = set(independently_relevant_source_keys)
    if len(target_source_keys) != 2 or len(target) != 2 or target - universe:
        raise CaseError("matched control target must be an existing two-record correction pair")
    if len(approved_control_source_keys) != len(approved) or approved - universe:
        raise CaseError("approved control annotations are duplicated or unknown")
    if not relevant <= universe:
        raise CaseError("independent relevance annotation contains unknown source keys")
    by_key = {source_key(row): row for row in case["candidates"]}
    groups = correction_components(case)
    target_groups = [group for group in groups if {source_key(row) for row in group} == target]
    if len(target_groups) != 1 or not any(
            row.get("correction_of_id") is not None or
            row.get("correction_of_synthetic_source_id") is not None
            for row in target_groups[0]):
        raise CaseError("matched control target is not one complete linked correction pair")
    target_fact = {(row.get("subject_kind"), row.get("subject_id"), row.get("predicate"))
                   for row in target_groups[0]}
    if len(target_fact) != 1:
        raise CaseError("matched control target crosses facts")
    target_keys = sorted(target)

    def survives_production_projection(keys: list[str]) -> bool:
        from collections import Counter
        from .packets import project_packet

        projected = project_packet(case["frozen_packet"], owner_id=str(case["owner_id"]),
                                   as_of=case["as_of"], full_ledger=case["owner_ledger"],
                                   selected_source_keys=keys)
        fields = ("subject_kind", "subject_id", "predicate", "value", "kind", "source",
                  "learned_at", "effective_at", "source_event_sequence", "corrects_event_sequence")
        expected = Counter(json.dumps({field: by_key[key].get(field) for field in fields},
                                      sort_keys=True, ensure_ascii=False, separators=(",", ":"))
                           for key in keys)
        actual = Counter(json.dumps({field: row.get(field) for field in fields},
                                    sort_keys=True, ensure_ascii=False, separators=(",", ":"))
                         for row in projected["known_evidence"])
        return actual == expected

    if not survives_production_projection(target_keys):
        raise CaseError("matched control target changes or collapses under production projection")
    excluded = target | relevant
    eligible = []
    for key in sorted(approved):
        row = by_key[key]
        if row.get("evidence_id") is None or (row.get("subject_kind"), row.get("subject_id"), row.get("predicate")) in target_fact:
            continue
        group = next(group for group in groups if any(source_key(item) == key for item in group))
        if len(group) != 1 or {source_key(item) for item in group} & excluded:
            continue
        eligible.append(key)
    target_ids = [id_by_source[key] for key in target_keys]
    target_delta = cost_oracle.cost(target_ids)
    candidates = []
    projection_rejections = 0
    for pair in combinations(eligible, 2):
        keys = sorted(pair)
        if not survives_production_projection(keys):
            projection_rejections += 1
            continue
        candidate_ids_pair = [id_by_source[key] for key in keys]
        control_delta = cost_oracle.cost(candidate_ids_pair)
        relative = (0.0 if target_delta == control_delta == 0 else
                    abs(target_delta - control_delta) / max(target_delta, control_delta))
        if relative <= 0.05:
            candidates.append((abs(target_delta - control_delta), keys, control_delta, relative))
    if not candidates:
        raise CaseError("no independently approved observed control pair matches within 5% incremental tokens")
    _, selected_keys, control_delta, relative = min(candidates, key=lambda row: (row[0], row[1]))
    receipt = {"target_source_keys": target_keys, "target_incremental_tokens": target_delta,
               "control_source_keys": selected_keys, "control_incremental_tokens": control_delta,
               "relative_incremental_token_difference": relative,
               "formula": "abs(target-control)/max(target,control)<=0.05; zero/zero exact",
               "approved_control_source_keys": sorted(approved),
               "independently_relevant_source_keys": sorted(relevant),
               "tie_break": "absolute token difference then sorted source keys",
               "eligible_pairs_tested": len(list(combinations(eligible, 2))),
               "projection_rejections": projection_rejections}
    receipt["receipt_sha256"] = hashlib.sha256(
        json.dumps(receipt, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")).hexdigest()
    return {"selected_source_keys": selected_keys,
            "selected_ids": [id_by_source[key] for key in selected_keys],
            "selected_token_delta": control_delta, "target_token_delta": target_delta,
            "relative_difference": relative, "receipt": receipt,
            "token_cost_manifest": cost_oracle.manifest()}
