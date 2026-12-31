"""Experimental typed boundary for a person-centered decision narrator."""
from typing import Any, Literal
import math
import re

from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator, model_validator

from world.codex import (
    ActivityInterruptionContext, DecisionPacket, GuestCheckInSituation,
    NormalizedScalar, StaffSupervisor,
)
from world.knowledge.contracts import KnownEvidence, KnownUnderstanding, NoticeInterpretationBelief


class ContractModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class NarratorStaffProfile(ContractModel):
    title: StrictStr
    job_code: StrictStr
    department: StrictStr
    duty_state: StrictStr
    reports_to: StaffSupervisor | None = None


class NarratorPerson(ContractModel):
    name: StrictStr
    role: Literal['guest', 'staff']
    age: int = Field(ge=0, le=120)
    gender: Literal['female', 'male', 'nonbinary'] | None = None
    staff_profile: NarratorStaffProfile | None = None
    location: StrictStr
    needs: dict[str, Literal['low', 'noticeable', 'high']]
    traits: dict[str, NormalizedScalar]
    conditions: dict[str, bool]


class NarratorHistoryEntry(ContractModel):
    id: StrictStr = Field(min_length=1, max_length=160)
    simulation_time: int = Field(ge=0)
    selected_option_label: StrictStr = Field(min_length=1, max_length=400)
    outcome: StrictStr | None = Field(default=None, max_length=400)
    beliefs: list["NarratorBeliefMemory"] = Field(default_factory=list, max_length=2)


class NarratorBeliefMemory(ContractModel):
    """One subjective claim already recorded for this person."""

    id: StrictStr = Field(min_length=1, max_length=160)
    claim: StrictStr = Field(min_length=1, max_length=600)
    uncertainty: float = Field(ge=0, le=1, allow_inf_nan=False)
    status: Literal["active", "superseded", "retracted"]

    @field_validator("claim")
    @classmethod
    def trim_claim(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("belief claim cannot be blank")
        return value

    @field_validator("uncertainty", mode="before")
    @classmethod
    def numeric_uncertainty(cls, value):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("belief uncertainty must be a finite number from 0 to 1")
        return value


class ProposedBelief(ContractModel):
    """Optional new or revised belief grounded in exact owner-input references."""

    claim: StrictStr = Field(
        min_length=1, max_length=600,
        description="A personal expectation, suspicion, or conclusion, never a world fact.",
    )
    uncertainty: float = Field(
        ge=0, le=1, allow_inf_nan=False,
        description="The person's uncertainty, where 0 is very sure and 1 is highly unsure.",
    )
    source_ids: list[StrictStr] = Field(
        min_length=1, max_length=4,
        description="Exact source IDs in this person's situation and recorded history.",
    )
    revision_of: StrictStr | None = None

    @field_validator("claim")
    @classmethod
    def trim_claim(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("belief claim cannot be blank")
        return value

    @field_validator("uncertainty", mode="before")
    @classmethod
    def numeric_uncertainty(cls, value):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("belief uncertainty must be a finite number from 0 to 1")
        return value

    @field_validator("source_ids")
    @classmethod
    def unique_sources(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("belief source IDs must be unique")
        return value


class NarratorOption(ContractModel):
    id: StrictStr
    kind: StrictStr
    label: StrictStr
    reason: StrictStr
    details: dict[str, Any]


class NarratorClock(ContractModel):
    day: int = Field(ge=1)
    time_of_day: StrictStr = Field(pattern=r'^\d{2}:\d{2}:\d{2}$')


class KnowledgeReference(ContractModel):
    id: StrictStr
    kind: StrictStr


class NarratorInput(ContractModel):
    contract_version: Literal['person-decision-scene.v1'] = 'person-decision-scene.v1'
    clock: NarratorClock
    knowledge_scope: Literal['partial'] = 'partial'
    person: NarratorPerson
    active_intention: StrictStr | None = None
    active_activity: ActivityInterruptionContext | None = None
    guest_checkin_situation: GuestCheckInSituation | None = None
    evidence: list[KnownEvidence] = Field(max_length=30)
    understanding: list[KnownUnderstanding] = Field(max_length=30)
    notice_beliefs: list[NoticeInterpretationBelief] = Field(max_length=30)
    options: list[NarratorOption] = Field(min_length=1, max_length=255)
    personal_beliefs: list[NarratorBeliefMemory] = Field(default_factory=list, max_length=5)
    knowledge_references: list[KnowledgeReference] = Field(default_factory=list, max_length=90)
    source_references: list[KnowledgeReference] = Field(default_factory=list, max_length=100)
    recent_history: list[NarratorHistoryEntry] = Field(default_factory=list, max_length=5)

    @model_validator(mode='after')
    def derive_knowledge_references(self):
        self.knowledge_references = [
            *[KnowledgeReference(id=f'evidence:{i}', kind=e.predicate)
              for i, e in enumerate(self.evidence)],
            *[KnowledgeReference(id=f'belief:{i}', kind='notice_interpretation')
              for i, _ in enumerate(self.notice_beliefs)],
        ]
        self.source_references = [
            KnowledgeReference(id="situation", kind="current_situation"),
            *self.knowledge_references,
            *[KnowledgeReference(id=f'history:{item.id}', kind='prior_choice')
              for item in self.recent_history],
            *[KnowledgeReference(id=f'belief:{item.id}', kind='personal_belief')
              for item in self.personal_beliefs],
            *[KnowledgeReference(id=f'belief:{belief.id}', kind='prior_personal_belief')
              for item in self.recent_history for belief in item.beliefs],
        ]
        unique = {}
        for reference in self.knowledge_references:
            unique.setdefault(reference.id, reference)
        self.knowledge_references = list(unique.values())
        unique_sources = {}
        for reference in self.source_references:
            unique_sources.setdefault(reference.id, reference)
        self.source_references = list(unique_sources.values())
        return self


class NarratedOption(ContractModel):
    id: StrictStr = Field(min_length=1, max_length=160)
    description: StrictStr = Field(min_length=1, max_length=400)


class NarratorOutput(ContractModel):
    scene: StrictStr = Field(min_length=10, max_length=1400)
    knowledge: list[KnowledgeReference] = Field(max_length=90)
    beliefs: list[ProposedBelief] = Field(
        default_factory=list, max_length=2,
        description=(
            "Optional beliefs supported by this person's situation or experience. When the scene states "
            "a personal expectation or suspicion, include it here with exact source IDs. Empty is valid "
            "when there is no plausible personal interpretation."
        ),
    )
    retractions: list[StrictStr] = Field(default_factory=list, max_length=2)
    options: list[NarratedOption] = Field(min_length=1, max_length=255)
    question: StrictStr = Field(min_length=5, max_length=250)

    @field_validator('scene')
    @classmethod
    def second_person(cls, value):
        value = value.strip()
        if not value.lower().startswith('you are'):
            raise ValueError('scene must begin with You are')
        return value

    @field_validator('question')
    @classmethod
    def question_ends_with_mark(cls, value):
        value = value.strip()
        if not value.endswith('?'):
            raise ValueError('question must end with a question mark')
        return value

    @staticmethod
    def _is_current_option_fact(claim: str, options: list[NarratorOption]) -> bool:
        def normalized(value):
            return re.sub(r'\W+', ' ', value.casefold()).strip()

        claim_text = normalized(claim)
        stopwords = {
            'a', 'an', 'and', 'as', 'at', 'be', 'for', 'from', 'has', 'have',
            'in', 'is', 'it', 'of', 'on', 'or', 'the', 'this', 'to', 'with',
        }
        claim_words = set(claim_text.split()) - stopwords
        if not claim_words:
            return False
        subjective = re.search(
            r'\b(?:believe|could|expect|fear|hope|may|might|possibly|probably|'
            r'suspect|think|wonder)\b', claim_text,
        )
        current_fact = re.search(
            r'\b(?:available|currently|offered|open|ready)\b', claim_text,
        )
        for option in options:
            if claim_text in {normalized(option.label), normalized(option.reason)}:
                return True
            option_words = set(normalized(f'{option.label} {option.reason}').split()) - stopwords
            overlap = claim_words & option_words
            if len(overlap) >= 3 and len(overlap) / len(claim_words) >= 0.6:
                if current_fact or not subjective:
                    return True
        return False

    def render_for(self, source: NarratorInput) -> str:
        def normalized_claim(value):
            return re.sub(r'\W+', ' ', value.casefold()).strip()

        expected = [option.id for option in source.options]
        actual = [option.id for option in self.options]
        if len(actual) != len(set(actual)) or set(actual) != set(expected):
            raise ValueError('narrated option IDs must exactly match the frozen options')
        expected_knowledge = {ref.id: ref.kind for ref in source.knowledge_references}
        actual_knowledge = [ref.id for ref in self.knowledge]
        if (len(actual_knowledge) != len(set(actual_knowledge))
                or {ref.id: ref.kind for ref in self.knowledge} != expected_knowledge):
            raise ValueError('narrator must acknowledge each supplied knowledge reference exactly once')
        if any(self._is_current_option_fact(belief.claim, source.options)
               for belief in self.beliefs):
            raise ValueError('belief cannot restate a current situational fact')
        if any(re.search(
            r'^\s*(?:the\s+)?(?:prepared\s+)?meal\s+is\s+available\s+to\s+eat[.!?]?\s*$',
            belief.claim, flags=re.IGNORECASE,
        ) for belief in self.beliefs):
            raise ValueError('belief cannot restate a current situational fact')
        allowed_sources = {reference.id for reference in source.source_references}
        active_beliefs = {belief.id for belief in source.personal_beliefs
                          if belief.status == "active"}
        for belief in self.beliefs:
            if not set(belief.source_ids) <= allowed_sources:
                raise ValueError('belief source must belong to this person context')
            if belief.revision_of is not None:
                if belief.revision_of not in active_beliefs:
                    raise ValueError('belief revision must name an active personal belief')
                if f'belief:{belief.revision_of}' not in belief.source_ids:
                    raise ValueError('belief revision must cite the belief it corrects')
        revision_targets = [belief.revision_of for belief in self.beliefs
                            if belief.revision_of is not None]
        if len(revision_targets) != len(set(revision_targets)):
            raise ValueError('a personal belief can be revised only once per scene')
        if (len(self.retractions) != len(set(self.retractions))
                or not set(self.retractions) <= active_beliefs):
            raise ValueError('belief retraction must name a unique active personal belief')
        if set(self.retractions) & {belief.revision_of for belief in self.beliefs}:
            raise ValueError('a belief cannot be revised and retracted in one scene')
        text = ' '.join([self.scene, self.question, *[option.description for option in self.options]])
        if re.search(r'\b(?:knowledge references?|decision envelopes?|frozen packets?)\b|'
                     r'\b(?:the\s+)?(?:simulation(?:\s+engine)?|engine|model|system|record)\s+'
                     r'(?:records?|says?|shows?|decides?|indicates?|allows?|provides?|requires?)\b',
                     text, flags=re.IGNORECASE):
            raise ValueError('internal contract terms must not appear in the narrated scene')
        has_report_evidence = any(
            re.search(r'\b(?:report|briefing)\b', item.predicate, flags=re.IGNORECASE)
            for item in source.evidence
        )
        if not has_report_evidence and re.search(
            r'\b(?:a|the|this|that)\s+(?:situation\s+)?(?:report|briefing)\b',
            text, flags=re.IGNORECASE,
        ):
            raise ValueError('narrated report is not present in the owner evidence')
        supervisor = (source.person.staff_profile.reports_to
                      if source.person.staff_profile is not None else None)
        if supervisor is not None and re.search(
            rf'\b{re.escape(supervisor.name)}\s+(?:reports?|is\s+reporting)\s+to\s+you\b',
            self.scene, flags=re.IGNORECASE,
        ):
            raise ValueError('staff supervisor direction is reversed')
        scene_claim = normalized_claim(self.scene)
        active_claims = {
            normalized_claim(belief.claim) for belief in source.personal_beliefs
            if belief.status == 'active'
        }
        repeats_active_belief = any(claim and claim in scene_claim for claim in active_claims)
        belief_prose = re.search(
            r'\byou\s+(?:(?:might|may|could)\s+)?(?:believe|think|suspect|expect|assume)\b|'
            r'\byou\s+(?:(?:currently\s+)?hold|have)\s+(?:the\s+)?'
            r'(?:belief|view|idea)\b|'
            r'\b(?:may|might|could)\s+lead\s+you\s+to\s+'
            r'(?:believe|think|suspect|expect|assume)\b|'
            r'\b(?:these|this|your)\s+(?:repeated\s+)?(?:experiences|history|choices?)\s+'
            r'(?:may\s+)?(?:suggest|indicate|imply)\b',
            self.scene, flags=re.IGNORECASE,
        )
        if belief_prose and not repeats_active_belief:
            if self.beliefs:
                raise ValueError('personal beliefs must be kept out of scene prose')
            raise ValueError('personal belief in the scene must be structured')
        if not source.recent_history and re.search(
            r'\b(?:your|these|those)\s+(?:repeated\s+)?(?:earlier\s+|prior\s+|past\s+|previous\s+)?'
            r'(?:experiences|choices|decisions|meals|attempts)\s+'
            r'(?:of\s+[^.!?]{1,100}\s+)?(?:suggest|show|taught|mean|indicate)\b|'
            r'\b(?:you|your)\s+(?:have\s+)?(?:often|repeatedly|before|previously)\s+'
            r'(?:left|waited|missed|chosen|experienced|tried)\b',
            self.scene, flags=re.IGNORECASE,
        ):
            raise ValueError('history-dependent scene claim has no supplied history')
        if source.knowledge_scope == 'partial' and re.search(
            r'\bno\s+(?:specific|verified)\s+(?:knowledge|records?)\b|'
            r'\bno\s+records?\s+of\s+past\s+(?:meals|activities|events)\b|'
            r'\b(?:earlier|prior|past|previous)\s+(?:choices?|decisions?|history|experiences?)\s+'
            r'(?:are|were|have been)\s+(?:not recorded|unavailable|missing|unknown)\b|'
            r'\bno\s+(?:earlier|prior|past|previous)\s+(?:choices?|decisions?|history|experiences?)\b|'
            r'\bno\s+(?:(?:other|additional|known|active|specific)\s+){1,3}'
            r'(?:locations?|places|evidence|memories|experiences|beliefs|conditions?)\b'
            r'(?!\s+(?:of|about|that|on|for)\b)',
            text, flags=re.IGNORECASE,
        ):
            raise ValueError('partial knowledge cannot establish exhaustive absence')
        # Preserve the engine's option order and never substitute option identities.
        by_id = {option.id: option.description for option in self.options}
        knowledge_lines = []
        for item in source.evidence:
            value = item.value
            if item.predicate == 'notice_interpretation':
                understood = value.get('best_understanding')
                uncertainty = value.get('uncertainty')
                if not isinstance(understood, str) or not understood.strip():
                    raise ValueError('notice interpretation requires an owner understanding')
                suffix = (f' Your recorded uncertainty is {uncertainty} on a 0-1 scale.'
                          if uncertainty is not None else '')
                punctuation = '' if understood.rstrip().endswith(('.', '!', '?')) else '.'
                knowledge_lines.append(f'You understood a notice to mean: {understood.rstrip()}{punctuation}{suffix}')
            elif item.predicate == 'activity_outcome':
                activity = str(value.get('activity_code', 'activity')).replace('_', ' ')
                outcome = str(value.get('outcome', 'unknown')).replace('_', ' ')
                reason = value.get('reason_code')
                suffix = f' Reason recorded: {str(reason).replace("_", " ")}.' if reason else ''
                knowledge_lines.append(f'You experienced an {activity} attempt: {outcome}.{suffix}')
        for belief in source.notice_beliefs:
            punctuation = '' if belief.best_understanding.rstrip().endswith(('.', '!', '?')) else '.'
            knowledge_lines.append(
                f'You understood a notice to mean: {belief.best_understanding.rstrip()}{punctuation} '
                f'Your recorded uncertainty is {belief.uncertainty} on a 0-1 scale.')
        history_lines = []
        def complete_sentence(value):
            value = value.rstrip()
            return value if value.endswith((".", "!", "?")) else f"{value}."

        for item in source.recent_history:
            history_lines.append(
                f"Earlier, you chose: {complete_sentence(item.selected_option_label)}")
            if item.outcome:
                history_lines.append(
                    f"You later experienced: {complete_sentence(item.outcome)}")
            for belief in item.beliefs:
                if normalized_claim(belief.claim) in active_claims and repeats_active_belief:
                    continue
                state = {
                    "active": "you previously believed",
                    "superseded": "you previously believed, then revised your view that",
                    "retracted": "you no longer believe",
                }[belief.status]
                history_lines.append(
                    f"Earlier, {state}: {belief.claim} "
                    f"(uncertainty {belief.uncertainty} on a 0-1 scale)."
                )
        personal_belief_lines = [
            f"You currently believe: {belief.claim} "
            f"(uncertainty {belief.uncertainty} on a 0-1 scale)."
            for belief in source.personal_beliefs
            if belief.status == "active" and not (
                repeats_active_belief and normalized_claim(belief.claim) in scene_claim
            )
        ]
        proposed_belief_lines = [
            f"You believe: {belief.claim} "
            f"(uncertainty {belief.uncertainty} on a 0-1 scale)."
            for belief in self.beliefs
            if not any(normalized_claim(belief.claim) == claim for claim in active_claims)
            and normalized_claim(belief.claim) not in scene_claim
        ]
        retraction_lines = [
            f"You no longer believe: {belief.claim}."
            for belief in source.personal_beliefs if belief.id in self.retractions
        ]
        return '\n'.join([self.scene, *knowledge_lines, *history_lines,
                          *personal_belief_lines, *proposed_belief_lines,
                          *retraction_lines, *[f'- {by_id[key]}' for key in expected], self.question])


_EVIDENCE_FIELDS = {
    'notice_interpretation': {'text', 'best_understanding', 'uncertainty'},
    'activity_outcome': {'outcome', 'reason_code', 'activity_code', 'target_location_code'},
    'personal_room_assignment': {'room_code'},
    'meal_service_schedule': {'breakfast', 'lunch', 'dinner'},
    'reading_place_offered': {'activity_code', 'place_code'},
}
_PROVIDER_METADATA = {'prompt', 'raw_response', 'attempts', 'usage', 'model', 'provider'}
_OPTION_FIELDS = {
    'intention': {'intention_code', 'feasible_action_ids'},
    'restaurant_meal_choice': {'target_location_id', 'service_window', 'activity_code', 'intention_code', 'setting'},
    'meal_opportunity_decline': {'service_window'},
    'restaurant_meal_wait_choice': {'target_location_id', 'activity_code', 'intention_code', 'setting'},
    'restaurant_seated_wait_choice': {'action', 'target_location_id', 'activity_code',
                                      'intention_code', 'setting',
                                      'estimated_duration_seconds'},
    'pre_service_meal_wait': {'target_location_id', 'service_location_code', 'service_window',
                              'opening_at', 'route_duration_estimate_seconds',
                              'activity_code', 'intention_code', 'setting'},
    'restaurant_consume_choice': {'target_location_id', 'activity_code', 'intention_code', 'setting'},
    'pressure_deferral': {'pressure', 'review_interval_seconds'},
    'sleep_choice': {'activity_code', 'intention_code', 'setting',
                     'expected_wake_at', 'expected_wake_label', 'travel_seconds'},
    'recreation_reading': {'target_location_id', 'activity_code', 'intention_code',
                           'setting', 'travel_seconds'},
    'task': {'action', 'task_code', 'task_status', 'commitment'},
    'guest_checkin': {'action', 'review_at'},
}


def narrator_input(
    packet: DecisionPacket,
    *,
    recent_history: list[NarratorHistoryEntry] | None = None,
    personal_beliefs: list[NarratorBeliefMemory] | None = None,
) -> NarratorInput:
    person = packet.person
    if packet.known_understanding:
        raise ValueError('unsupported narrator understanding')
    evidence = []
    for item in packet.known_evidence:
        raw = item.model_dump(mode='json')
        allowed = _EVIDENCE_FIELDS.get(item.predicate)
        if allowed is None or not isinstance(raw['value'], dict):
            raise ValueError('unsupported narrator evidence')
        unknown = set(raw['value']) - allowed - _PROVIDER_METADATA
        if unknown:
            raise ValueError('unsupported narrator evidence fields')
        raw['value'] = {key: value for key, value in raw['value'].items() if key in allowed}
        evidence.append(KnownEvidence.model_validate(raw))
    options = []
    for option in packet.options:
        allowed = _OPTION_FIELDS.get(option.kind)
        if allowed is None:
            raise ValueError('unsupported narrator option')
        raw = option.model_dump(mode='json', exclude_none=True)
        details = {key: value for key, value in raw.items() if key in allowed}
        if option.kind == 'pressure_deferral':
            details.pop('review_interval_seconds', None)
        reason = {
            'intention': option.reason,
            'restaurant_meal_choice': (option.reason if packet.contract_version >= 52
                                       else 'Food is available as a response to hunger.'),
            'meal_opportunity_decline': option.reason,
            'restaurant_meal_wait_choice': 'You know meal service will open soon and can travel there to wait.',
            'restaurant_seated_wait_choice': option.reason,
            'pre_service_meal_wait': option.reason,
            'restaurant_consume_choice': 'The prepared meal is available to eat.',
            'pressure_deferral': 'You can wait and reconsider later.',
            'sleep_choice': 'Rest is available in your assigned room.',
            'task': 'This work is available to consider.',
        }.get(option.kind, option.reason if option.kind == 'guest_checkin'
              else 'This is one of the choices available to you.')
        options.append(NarratorOption(id=option.id, kind=option.kind, label=option.label,
                                      reason=reason, details=details))

    def pressure_level(name, value):
        tolerance = packet.person.pressure_tolerances.get(name)
        if tolerance is not None:
            if value >= tolerance:
                return 'high'
            if value >= tolerance * 0.6:
                return 'noticeable'
            return 'low'
        if value >= 0.67:
            return 'high'
        if value >= 0.34:
            return 'noticeable'
        return 'low'

    seconds_in_day = packet.simulation_time % 86400
    hours, remainder = divmod(seconds_in_day, 3600)
    minutes, seconds = divmod(remainder, 60)
    return NarratorInput(
        clock=NarratorClock(day=packet.simulation_time // 86400 + 1,
                            time_of_day=f'{hours:02}:{minutes:02}:{seconds:02}'),
        person=NarratorPerson(name=person.name, role=person.role, age=person.age,
                              gender=None if person.gender == 'unspecified' else person.gender,
                              staff_profile=(NarratorStaffProfile(
                                  title=person.staff_profile.title,
                                  job_code=person.staff_profile.job_code,
                                  department=person.staff_profile.department,
                                  duty_state=person.staff_profile.duty_state,
                                  reports_to=person.staff_profile.reports_to,
                              ) if person.staff_profile else None),
                              location=person.location_id,
                              needs={name: pressure_level(name, value)
                                     for name, value in person.needs.items()},
                              traits=person.traits, conditions=person.conditions),
        active_intention=packet.decision_envelope.active_intention if packet.decision_envelope else None,
        active_activity=packet.active_activity, evidence=evidence,
        guest_checkin_situation=packet.guest_checkin_situation,
        understanding=packet.known_understanding,
        notice_beliefs=packet.notice_interpretations.beliefs, options=options,
        personal_beliefs=(
            [NarratorBeliefMemory(
                id=belief.id, claim=belief.claim, uncertainty=belief.uncertainty,
                status='active',
            ) for belief in packet.personal_beliefs]
            if personal_beliefs is None else personal_beliefs
        ),
        recent_history=recent_history or [],
    )


def narrator_payload(source: NarratorInput) -> dict:
    """Avoid inviting absence claims from empty, partial knowledge lists."""
    result = source.model_dump(mode='json', exclude_none=True)
    result.pop('knowledge_scope')
    if not result['person']['conditions']:
        result['person'].pop('conditions')
    for key in ('evidence', 'understanding', 'notice_beliefs', 'knowledge_references',
                'personal_beliefs', 'recent_history'):
        if not result[key]:
            result.pop(key)
    return result


def output_schema_for(source: NarratorInput) -> dict:
    """Constrain the writer schema to this decision's actual identities."""
    schema = NarratorOutput.model_json_schema()
    if 'beliefs' not in schema['required']:
        schema['required'].append('beliefs')
    options = [option.id for option in source.options]
    references = source.knowledge_references
    schema['properties']['options']['minItems'] = len(options)
    schema['properties']['options']['maxItems'] = len(options)
    schema['$defs']['NarratedOption']['properties']['id']['enum'] = options
    schema['properties']['knowledge']['minItems'] = len(references)
    schema['properties']['knowledge']['maxItems'] = len(references)
    if references:
        schema['$defs']['KnowledgeReference']['properties']['id']['enum'] = [ref.id for ref in references]
        schema['$defs']['KnowledgeReference']['properties']['kind']['enum'] = sorted({ref.kind for ref in references})
    schema['$defs']['ProposedBelief']['properties']['source_ids']['items']['enum'] = [
        ref.id for ref in source.source_references
    ]
    active_belief_ids = [belief.id for belief in source.personal_beliefs
                         if belief.status == "active"]
    schema['properties']['retractions']['maxItems'] = min(2, len(active_belief_ids))
    if active_belief_ids:
        schema['properties']['retractions']['items']['enum'] = active_belief_ids
        schema['$defs']['ProposedBelief']['properties']['revision_of'] = {
            'anyOf': [{'type': 'string', 'enum': active_belief_ids}, {'type': 'null'}],
            'default': None,
        }
    else:
        schema['$defs']['ProposedBelief']['properties']['revision_of'] = {
            'type': 'null', 'default': None,
        }
    return schema
