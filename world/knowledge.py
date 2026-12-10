"""Typed evidence records shared by persistence and decision boundaries."""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr


class EvidenceKind(StrEnum):
    OBSERVED = "observed"
    REPORTED = "reported"
    EXPERIENCED = "experienced"
    GENERATED = "generated"


class EvidenceSubjectKind(StrEnum):
    EVENT = "event"
    WORLD = "world"


EVIDENCE_KIND_LABELS = {
    EvidenceKind.OBSERVED: "Observed",
    EvidenceKind.REPORTED: "Reported",
    EvidenceKind.EXPERIENCED: "Experienced",
    EvidenceKind.GENERATED: "Generated background",
}
EVIDENCE_KIND_CHOICES = tuple((kind.value, EVIDENCE_KIND_LABELS[kind]) for kind in EvidenceKind)
EVIDENCE_SUBJECT_KIND_CHOICES = tuple((kind.value, kind.value.title()) for kind in EvidenceSubjectKind)


class KnowledgeModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KnownEvidence(KnowledgeModel):
    subject_kind: EvidenceSubjectKind
    subject_id: StrictStr
    predicate: StrictStr
    value: Any
    kind: EvidenceKind
    source: StrictStr
    learned_at: StrictInt
    effective_at: StrictInt
    source_event_sequence: StrictInt | None = Field(default=None, ge=1)


class EvidenceRecord(KnownEvidence):
    owner_id: StrictStr
