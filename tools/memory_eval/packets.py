"""Lazy adapter from owner ledgers to production knowledge projections."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .contracts import CaseError, source_key


def project_packet(base_packet: dict[str, Any], *, owner_id: str, as_of: int,
                   full_ledger: list[dict[str, Any]], selected_source_keys: list[str]) -> dict[str, Any]:
    """Project selected evidence and full-ledger understanding with v2 rules.

    Imports the Django simulation only on explicit call. `known_evidence` is the
    selected raw ledger subset passed through production `project_knowledge`;
    `known_understanding` always comes from the full eligible owner ledger.
    """
    from world.knowledge.projections import project_knowledge, project_understanding

    by_key = {source_key(record): record for record in full_ledger}
    if len(by_key) != len(full_ledger):
        raise CaseError("full ledger has duplicate source identity")
    if any(str(record.get("owner_id")) != str(owner_id) for record in full_ledger):
        raise CaseError("full ledger contains evidence outside the decision owner")
    if len(set(selected_source_keys)) != len(selected_source_keys):
        raise CaseError("selected source identities contain duplicates")
    unknown = set(selected_source_keys) - set(by_key)
    if unknown:
        raise CaseError(f"selected records are absent from full ledger: {sorted(unknown)}")
    # The production projector models persisted rows. Give constructed rows
    # deterministic ephemeral positive IDs and translate their correction links.
    real_ids = [record["evidence_id"] for record in full_ledger if record.get("evidence_id") is not None]
    synthetic_base = max(real_ids, default=0) + 1
    synthetic_ids = {key: synthetic_base + index for index, key in
                     enumerate(sorted(key for key in by_key if key.startswith("syn:")))}
    projected_ledger = []
    for key, raw in by_key.items():
        record = {field: raw.get(field) for field in (
            "subject_kind", "subject_id", "predicate", "value", "kind", "source",
            "learned_at", "effective_at", "source_event_sequence", "corrects_event_sequence")
            if field in raw}
        record["owner_id"] = str(raw.get("owner_id", owner_id))
        record["evidence_id"] = raw.get("evidence_id") or synthetic_ids.get(key)
        target_id = raw.get("correction_of_id")
        target_synthetic = raw.get("correction_of_synthetic_source_id")
        if target_synthetic is not None:
            target_key = f"syn:{target_synthetic}"
            if target_key not in synthetic_ids:
                raise CaseError(f"synthetic correction target is absent: {target_synthetic}")
            target_id = synthetic_ids[target_key]
        record["correction_of_id"] = target_id
        projected_ledger.append(record)
    projected_by_key = {source_key(raw): normalized for raw, normalized in zip(by_key.values(), projected_ledger)}
    selected = [projected_by_key[key] for key in selected_source_keys]
    packet = deepcopy(base_packet)
    packet["known_evidence"] = [item.model_dump(mode="json") for item in
                                project_knowledge(owner_id, selected, as_of)]
    packet["known_understanding"] = [item.model_dump(mode="json") for item in
                                     project_understanding(owner_id, projected_ledger, as_of)]
    packet["simulation_time"] = as_of
    return packet
