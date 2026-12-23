"""Versioned case validation and correction-component construction."""

from __future__ import annotations

from collections import defaultdict
from typing import Any


class CaseError(ValueError):
    """Raised when an evaluation case is incomplete or unsafe to run."""


def source_key(record: dict[str, Any]) -> str:
    evidence_id = record.get("evidence_id")
    synthetic_id = record.get("synthetic_source_id")
    if evidence_id is not None and synthetic_id is None:
        if isinstance(evidence_id, bool) or not isinstance(evidence_id, int) or evidence_id < 1:
            raise CaseError("observed evidence_id must be a positive integer")
        return f"obs:{evidence_id:012d}"
    if synthetic_id is not None and evidence_id is None:
        if not isinstance(synthetic_id, str) or not synthetic_id:
            raise CaseError("synthetic_source_id must be a non-empty string")
        return f"syn:{synthetic_id}"
    raise CaseError("record must have exactly one observed or synthetic source identity")


def candidate_ids(case: dict[str, Any]) -> dict[str, str]:
    records = case.get("candidates")
    if not isinstance(records, list):
        raise CaseError("candidates must be a list")
    keyed = [(source_key(record), record) for record in records]
    keys = [key for key, _ in keyed]
    if len(set(keys)) != len(keys):
        raise CaseError("candidate source identities must be unique")
    return {f"m{index:03d}": key for index, (key, _) in enumerate(sorted(keyed))}


def validate_case(case: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if case.get("artifact_version") != 1:
        errors.append("artifact_version must equal 1")
    if case.get("projection_mode", "production_full_ledger") != "production_full_ledger":
        errors.append("v1 cases must use production_full_ledger projection")
    for field in ("family_id", "run_id", "owner_id"):
        if not isinstance(case.get(field), (str, int)) or case[field] == "":
            errors.append(f"{field} is required")
    as_of = case.get("as_of")
    if isinstance(as_of, bool) or not isinstance(as_of, int) or as_of < 0:
        errors.append("as_of must be a non-negative integer")
    options = case.get("options")
    if not isinstance(options, list) or not options:
        errors.append("options must be a non-empty list")
    elif any(not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item.get("id")
             for item in options):
        errors.append("each option must have an id")
    elif len({item["id"] for item in options}) != len(options):
        errors.append("option IDs must be unique")

    records = case.get("candidates")
    if not isinstance(records, list):
        errors.append("candidates must be a list")
        return errors
    if len(records) > 30:
        errors.append("candidate universe exceeds the production 30-record limit")

    by_identity: dict[str, dict[str, Any]] = {}
    by_db_id: dict[int, dict[str, Any]] = {}
    by_synthetic_id: dict[str, dict[str, Any]] = {}
    for record in records:
        try:
            key = source_key(record)
        except CaseError as exc:
            errors.append(str(exc))
            continue
        if key in by_identity:
            errors.append(f"duplicate source identity: {key}")
        by_identity[key] = record
        db_id = record.get("evidence_id")
        if db_id is not None:
            if db_id in by_db_id:
                errors.append(f"duplicate evidence_id: {db_id}")
            by_db_id[db_id] = record
        synthetic_id = record.get("synthetic_source_id")
        if synthetic_id is not None:
            if synthetic_id in by_synthetic_id:
                errors.append(f"duplicate synthetic_source_id: {synthetic_id}")
            by_synthetic_id[synthetic_id] = record
        if str(record.get("owner_id")) != str(case.get("owner_id")):
            errors.append(f"candidate {key} belongs to another owner")
        if str(record.get("run_id")) != str(case.get("run_id")):
            errors.append(f"candidate {key} belongs to another run")
        if isinstance(record.get("learned_at"), bool) or not isinstance(record.get("learned_at"), int):
            errors.append(f"candidate {key} has invalid learned_at")
        elif isinstance(as_of, int) and record["learned_at"] > as_of:
            errors.append(f"candidate {key} was learned after the decision")
        if record.get("subject_kind") not in {"event", "world"}:
            errors.append(f"candidate {key} has unsupported subject_kind")
        if not record.get("subject_id") or not record.get("predicate"):
            errors.append(f"candidate {key} lacks subject or predicate")
        if record.get("kind") not in {"observed", "reported", "experienced", "generated"}:
            errors.append(f"candidate {key} has unsupported evidence kind")
        if not isinstance(record.get("source"), str) or not record["source"]:
            errors.append(f"candidate {key} lacks source provenance")
        if record.get("correction_of_id") is not None and record.get("correction_of_synthetic_source_id") is not None:
            errors.append(f"candidate {key} has two correction targets")

    # A correction may point outside the candidate pool only when there is no
    # correction edge in the supplied universe; otherwise the complete group is required.
    adjacency: dict[str, set[str]] = defaultdict(set)
    for record in records:
        target_id = record.get("correction_of_id")
        target_synthetic = record.get("correction_of_synthetic_source_id")
        if target_id is None and target_synthetic is None:
            continue
        child_key = source_key(record)
        parent = by_db_id.get(target_id) if target_id is not None else by_synthetic_id.get(target_synthetic)
        if parent is None:
            errors.append(f"correction target {target_id or target_synthetic} is missing from candidate universe")
            continue
        if record.get("subject_kind") != "world" or record.get("predicate") != "status":
            errors.append(f"correction {child_key} uses an unsupported v2 correction contract")
        parent_key = source_key(parent)
        for field in ("owner_id", "run_id", "subject_kind", "subject_id", "predicate"):
            if str(record.get(field)) != str(parent.get(field)):
                errors.append(f"correction {child_key} crosses {field}")
        if record.get("learned_at", 0) < parent.get("learned_at", 0):
            errors.append(f"correction {child_key} predates its target")
        adjacency[parent_key].add(child_key)
        adjacency[child_key].add(parent_key)

    # Directed traversal rejects correction cycles; the undirected components
    # below are the atomic selector units.
    directed = {source_key(record): (record.get("correction_of_id"),
                                      record.get("correction_of_synthetic_source_id"))
                for record in records}
    for key in directed:
        seen: set[str] = set()
        current = key
        while current in directed:
            if current in seen:
                errors.append(f"correction graph contains a cycle at {current}")
                break
            seen.add(current)
            target_id, target_synthetic = directed[current]
            parent = (by_db_id.get(target_id) if target_id is not None else
                      by_synthetic_id.get(target_synthetic) if target_synthetic is not None else None)
            if parent is None:
                break
            current = source_key(parent)
    return errors


def correction_components(case: dict[str, Any]) -> list[list[dict[str, Any]]]:
    errors = validate_case(case)
    if errors:
        raise CaseError("; ".join(errors))
    records = case["candidates"]
    by_db_id = {item["evidence_id"]: item for item in records if item.get("evidence_id") is not None}
    by_synthetic_id = {item["synthetic_source_id"]: item for item in records
                       if item.get("synthetic_source_id") is not None}
    graph: dict[str, set[str]] = {source_key(item): set() for item in records}
    by_key = {source_key(item): item for item in records}
    for item in records:
        target_id = item.get("correction_of_id")
        target_synthetic = item.get("correction_of_synthetic_source_id")
        if target_id is None and target_synthetic is None:
            continue
        parent = by_db_id[target_id] if target_id is not None else by_synthetic_id[target_synthetic]
        a, b = source_key(item), source_key(parent)
        graph[a].add(b)
        graph[b].add(a)
    result: list[list[dict[str, Any]]] = []
    visited: set[str] = set()
    for key in sorted(graph):
        if key in visited:
            continue
        stack = [key]
        members: list[dict[str, Any]] = []
        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            members.append(by_key[current])
            stack.extend(sorted(graph[current] - visited, reverse=True))
        result.append(sorted(members, key=source_key))
    return result


def validate_score_map(case: dict[str, Any], scores: dict[str, float]) -> list[str]:
    ids = set(candidate_ids(case))
    if set(scores) != ids:
        missing = sorted(ids - set(scores))
        extra = sorted(set(scores) - ids)
        return [f"score map mismatch (missing={missing}, extra={extra})"]
    errors = []
    for candidate_id, score in scores.items():
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 3:
            errors.append(f"{candidate_id} score must be a number from 0 to 3")
    return errors


def validate_score_case(case: dict[str, Any]):
    """Validate the complete owner ledger and derive a typed frozen packet.

    Django/v2 imports happen only when scoring is explicitly prepared.
    """
    errors = validate_case(case)
    if errors:
        raise CaseError("; ".join(errors))
    packet_data = case.get("frozen_packet")
    owner_ledger = case.get("owner_ledger")
    if not isinstance(packet_data, dict) or not isinstance(owner_ledger, list):
        raise CaseError("Score cases require frozen_packet and complete owner_ledger")
    from world.codex import DecisionPacket
    from world.knowledge import EvidenceRecord, KnownEvidence
    from world.knowledge.projections import project_knowledge

    packet = DecisionPacket.model_validate(packet_data)
    if str(packet.person.id) != str(case["owner_id"]):
        raise CaseError("frozen packet owner does not match the case owner")
    if packet.simulation_time != case["as_of"]:
        raise CaseError("frozen packet time does not match case as_of")
    if [option.model_dump(mode="json") for option in packet.options] != case["options"]:
        raise CaseError("case options do not preserve the frozen packet option order/content")

    all_records: dict[str, dict[str, Any]] = {}
    for row in owner_ledger:
        key = source_key(row)
        if key in all_records:
            raise CaseError(f"owner ledger has duplicate source identity {key}")
        if str(row.get("owner_id")) != str(case["owner_id"]) or str(row.get("run_id")) != str(case["run_id"]):
            raise CaseError(f"owner ledger row {key} crosses owner or run")
        all_records[key] = row
    source_keys = sorted(all_records)
    real_ids = [row["evidence_id"] for row in owner_ledger if row.get("evidence_id") is not None]
    if len(real_ids) != len(set(real_ids)):
        raise CaseError("owner ledger has duplicate evidence IDs")
    synthetic_base = max(real_ids, default=0) + 1
    internal_ids = {key: all_records[key].get("evidence_id") or synthetic_base + index
                    for index, key in enumerate(source_keys)}
    pydantic_records = []
    for key in source_keys:
        raw = all_records[key]
        target_id = raw.get("correction_of_id")
        target_synthetic = raw.get("correction_of_synthetic_source_id")
        if target_synthetic is not None:
            target_key = f"syn:{target_synthetic}"
            if target_key not in internal_ids:
                raise CaseError(f"owner ledger correction target is absent: {target_synthetic}")
            target_id = internal_ids[target_key]
        typed_data = {field: raw.get(field) for field in (
            "subject_kind", "subject_id", "predicate", "value", "kind", "source",
            "learned_at", "effective_at", "source_event_sequence", "corrects_event_sequence")
            if field in raw}
        typed_data.update(owner_id=str(raw.get("owner_id")), evidence_id=internal_ids[key],
                          correction_of_id=target_id)
        try:
            typed = EvidenceRecord.model_validate(typed_data)
        except Exception as exc:
            raise CaseError(f"owner ledger row {key} is not a valid current v2 EvidenceRecord: {exc}") from exc
        if typed.learned_at > case["as_of"]:
            raise CaseError(f"owner ledger row {key} is from the future")
        pydantic_records.append(typed)

    by_internal_id = {row.evidence_id: row for row in pydantic_records}
    for row in pydantic_records:
        target_id = row.correction_of_id
        if target_id is None:
            continue
        parent = by_internal_id.get(target_id)
        if parent is None:
            raise CaseError(f"owner ledger correction target {target_id} is missing")
        if row.subject_kind.value != "world" or row.predicate != "status":
            raise CaseError("owner ledger contains a correction outside the v2 world/status contract")
        for field in ("owner_id", "subject_kind", "subject_id", "predicate"):
            if getattr(row, field) != getattr(parent, field):
                raise CaseError(f"owner ledger correction crosses {field}")
        if row.learned_at < parent.learned_at:
            raise CaseError("owner ledger correction predates its target")
    for row in pydantic_records:
        visited: set[int] = set()
        current = row
        while current.correction_of_id is not None:
            if current.evidence_id in visited:
                raise CaseError("owner ledger correction graph contains a cycle")
            visited.add(current.evidence_id)
            current = by_internal_id.get(current.correction_of_id)
            if current is None:
                raise CaseError("owner ledger correction graph has a missing target")

    visible = project_knowledge(case["owner_id"], pydantic_records, case["as_of"])
    expected = [item.model_dump(mode="json") for item in visible]
    candidate_rows = {source_key(row): row for row in case["candidates"]}
    candidate_internal = []
    for key in sorted(candidate_rows):
        if key not in internal_ids:
            raise CaseError(f"candidate {key} is missing from owner_ledger")
        if candidate_rows[key] != all_records[key]:
            raise CaseError(f"candidate {key} differs from its immutable owner-ledger record")
        candidate_internal.append(next(item for item in pydantic_records
                                       if item.evidence_id == internal_ids[key]))
    actual = [item.model_dump(mode="json") for item in
              project_knowledge(case["owner_id"], candidate_internal, case["as_of"])]
    if actual != expected:
        raise CaseError("candidate universe is not the complete production owner/as-of projection")
    return packet
