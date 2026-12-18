"""Pure, person-specific projections over the run evidence ledger."""

import json

from world.knowledge import (CLAIM_POLICIES, ClaimPredicate, ClaimResolution, EvidencePredicate,
                             EvidenceCitation, EvidenceRecord,
                             KnownEvidence, KnownUnderstanding, UnderstandingStatus)


def project_knowledge(owner_id, evidence, as_of):
    """Return this person's evidence available by a simulation-time boundary."""
    records = [EvidenceRecord.model_validate(item.model_dump() if hasattr(item, "model_dump") else item)
               for item in evidence]
    records = [item for item in records if item.owner_id == owner_id and item.learned_at <= as_of
               and item.predicate != EvidencePredicate.NOTICE_OBSERVATION.value]
    records.sort(key=lambda item: (item.learned_at, item.source, item.subject_id, item.predicate))
    return [KnownEvidence.model_validate(item.model_dump(exclude={
        "owner_id", "evidence_id", "correction_of_id"
    }))
            for item in records[-30:]]


def project_understanding(owner_id, evidence, as_of):
    """Summarize declared current claims without hiding conflicting sources."""
    records = [EvidenceRecord.model_validate(item.model_dump() if hasattr(item, "model_dump") else item)
               for item in evidence]
    records = [item for item in records if item.owner_id == owner_id and item.learned_at <= as_of]
    records.sort(key=lambda item: (item.learned_at, item.source, item.subject_id,
                                   item.predicate, item.evidence_id or 0))
    superseded = {item.correction_of_id for item in records
                  if item.correction_of_id is not None}
    active = [item for item in records if item.evidence_id not in superseded]

    latest_effective = {}
    for item in active:
        try:
            predicate = ClaimPredicate(item.predicate)
        except ValueError:
            continue
        policy = CLAIM_POLICIES.get((item.subject_kind, predicate))
        if policy is None or policy.resolution != ClaimResolution.LATEST_EFFECTIVE_TIME:
            continue
        key = (item.subject_kind, item.subject_id, predicate)
        latest_effective[key] = max(latest_effective.get(key, item.effective_at), item.effective_at)

    groups = {}
    for item in active:
        try:
            predicate = ClaimPredicate(item.predicate)
        except ValueError:
            continue
        policy = CLAIM_POLICIES.get((item.subject_kind, predicate))
        if policy is None or policy.resolution != ClaimResolution.LATEST_EFFECTIVE_TIME:
            continue
        fact_key = (item.subject_kind, item.subject_id, predicate)
        if item.effective_at == latest_effective.get(fact_key):
            key = (*fact_key, item.effective_at)
            groups.setdefault(key, []).append(item)

    claims = []
    for (subject_kind, subject_id, predicate, effective_at), sources in sorted(
            groups.items(), key=lambda group: (group[0][3], group[0][0].value,
                                                group[0][1], group[0][2].value)):
        distinct_values = {json_value(item.value) for item in sources}
        status = (UnderstandingStatus.DISPUTED if len(distinct_values) > 1 else
                  UnderstandingStatus.CORRECTED if any(item.correction_of_id for item in sources) else
                  UnderstandingStatus.CONSISTENT)
        value = sources[0].value if len(distinct_values) == 1 else None
        claims.append(KnownUnderstanding(
            subject_kind=subject_kind, subject_id=subject_id, predicate=predicate,
            effective_at=effective_at, status=status, value=value,
            evidence=[EvidenceCitation(
                value=item.value, kind=item.kind, source=item.source, learned_at=item.learned_at,
                effective_at=item.effective_at, source_event_sequence=item.source_event_sequence,
                corrects_event_sequence=item.corrects_event_sequence,
            ) for item in sources],
        ))
    return claims


def json_value(value):
    """Return a stable representation for JSON scalar or structured claim values."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
