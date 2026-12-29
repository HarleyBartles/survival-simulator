"""Typed evidence records shared by persistence and decision boundaries."""

from enum import StrEnum
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr


class EvidenceKind(StrEnum):
    OBSERVED = "observed"
    REPORTED = "reported"
    EXPERIENCED = "experienced"
    GENERATED = "generated"


class EvidenceSubjectKind(StrEnum):
    EVENT = "event"
    WORLD = "world"


class EvidencePredicate(StrEnum):
    ACTIVITY_OUTCOME = "activity_outcome"
    ROOM_VISIT_REQUEST = "room_visit_request"
    ROOM_VISIT_RESPONSE = "room_visit_response"
    ROOM_VISIT_RESULT = "room_visit_result"
    PARTY_ROSTER = "party_roster"
    MEAL_SERVICE_SCHEDULE = "meal_service_schedule"
    PARTY_MEAL_INVITATION = "party_meal_invitation"
    PARTY_MEAL_RESPONSE = "party_meal_response"
    PARTY_MEAL_PLAN_OPENING = "party_meal_plan_opening"
    PARTY_MEAL_PLAN_CANCELLATION = "party_meal_plan_cancellation"
    STAFF_ACCOMMODATION_POLICY = "staff_accommodation_policy"
    STAFF_ACCOMMODATION_OUTCOME = "staff_accommodation_outcome"
    NOTICE_INTERPRETATION = "notice_interpretation"
    NOTICE_OBSERVATION = "notice_observation"
    RESTAURANT_ENTRANCE_SIGN_READ = "restaurant_entrance_sign_read"
    WATER_SOURCE_OFFERED = "water_source_offered"
    READING_PLACE_OFFERED = "reading_place_offered"
    PERSONAL_ROOM_ASSIGNMENT = "personal_room_assignment"
    CHECKIN_SERVICE_OBSERVED = "checkin_service_observed"
    GUEST_ARRIVAL_OBSERVED = "guest_arrival_observed"
    ACTIVITY_OBSERVED = "activity_observed"


class ActivityExperienceOutcome(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"
    INTERRUPTED = "interrupted"


class RoomVisitExperienceOutcome(StrEnum):
    PERMISSION_NOT_GRANTED = "permission_not_granted"
    ALL_OCCUPANTS_ALLOWED = "all_occupants_allowed"


class ClaimPredicate(StrEnum):
    STATUS = "status"


class UnderstandingStatus(StrEnum):
    CONSISTENT = "consistent"
    DISPUTED = "disputed"
    CORRECTED = "corrected"


class ClaimResolution(StrEnum):
    LATEST_EFFECTIVE_TIME = "latest_effective_time"


@dataclass(frozen=True)
class ClaimPolicy:
    subject_kind: EvidenceSubjectKind
    predicate: ClaimPredicate
    resolution: ClaimResolution


CLAIM_POLICIES = {
    (EvidenceSubjectKind.WORLD, ClaimPredicate.STATUS): ClaimPolicy(
        subject_kind=EvidenceSubjectKind.WORLD,
        predicate=ClaimPredicate.STATUS,
        resolution=ClaimResolution.LATEST_EFFECTIVE_TIME,
    ),
}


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
    corrects_event_sequence: StrictInt | None = Field(default=None, ge=1)


class EvidenceCitation(KnowledgeModel):
    value: StrictStr
    kind: EvidenceKind
    source: StrictStr
    learned_at: StrictInt
    effective_at: StrictInt
    source_event_sequence: StrictInt | None = Field(default=None, ge=1)
    corrects_event_sequence: StrictInt | None = Field(default=None, ge=1)


class KnownUnderstanding(KnowledgeModel):
    subject_kind: EvidenceSubjectKind
    subject_id: StrictStr
    predicate: ClaimPredicate
    effective_at: StrictInt
    status: UnderstandingStatus
    value: StrictStr | None = None
    evidence: list[EvidenceCitation] = Field(min_length=1, max_length=30)


class NoticeInterpretationBelief(KnowledgeModel):
    notice_event_sequence: StrictInt = Field(ge=1)
    read_event_sequence: StrictInt = Field(ge=1)
    best_understanding: StrictStr = Field(min_length=1)
    uncertainty: StrictInt | StrictFloat = Field(ge=0, le=1)
    learned_at: StrictInt = Field(ge=0)
    effective_at: StrictInt = Field(ge=0)


class NoticeInterpretationProjection(KnowledgeModel):
    beliefs: list[NoticeInterpretationBelief] = Field(default_factory=list, max_length=30)
    has_older_interpretations: StrictBool = False


class NoticeObservation(KnowledgeModel):
    board_id: StrictStr
    audience: StrictStr
    text: StrictStr
    observation_kind: StrictStr
    posted_event_sequence: StrictInt = Field(ge=1)
    observed_event_sequence: StrictInt = Field(ge=1)
    trigger_event_sequence: StrictInt = Field(ge=1)
    observed_at: StrictInt = Field(ge=0)


class NoticeObservationProjection(KnowledgeModel):
    items: list[NoticeObservation] = Field(default_factory=list, max_length=30)
    has_older_observations: StrictBool = False


class EvidenceRecord(KnownEvidence):
    owner_id: StrictStr
    evidence_id: StrictInt | None = None
    correction_of_id: StrictInt | None = None
