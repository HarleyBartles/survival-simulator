"""Restaurant entrance sign facts and an owner's explicit reading of them."""

from world.codex import NoticeAudience, NoticeBoardId, NoticeEventName, ScenarioEventName
from world.decision import DecisionError
from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceSubjectKind
from world.models import Evidence, Person, WorldEvent


_ENTRANCE_DOOR_EVENTS = frozenset({
    ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
    ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value,
})


def latest_restaurant_entrance_sign_event(run):
    """Return the latest public entrance sign event for this Run."""
    return run.events.filter(
        kind__in=(
            NoticeEventName.RESTAURANT_ENTRANCE_SIGN_POSTED.value,
            NoticeEventName.RESTAURANT_ENTRANCE_SIGN_UPDATED.value,
        ),
        payload__board_id=NoticeBoardId.RESTAURANT_ENTRANCE.value,
        payload__audience=NoticeAudience.PUBLIC.value,
    ).order_by("-sequence").first()


def restaurant_entrance_sign_transition(*, source_kind, source_event_key,
                                        sign_version, has_prior_sign):
    """Build the sign fact caused by one restaurant entrance state transition."""
    if source_kind not in _ENTRANCE_DOOR_EVENTS:
        return None
    closed = source_kind == ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value
    return (
        NoticeEventName.RESTAURANT_ENTRANCE_SIGN_UPDATED.value
        if has_prior_sign else NoticeEventName.RESTAURANT_ENTRANCE_SIGN_POSTED.value,
        {
            "semantic_operation_key": f"restaurant-entrance-sign:{source_event_key}",
            "board_id": NoticeBoardId.RESTAURANT_ENTRANCE.value,
            "audience": NoticeAudience.PUBLIC.value,
            "sign_id": "restaurant-entrance-sign",
            "sign_version": sign_version,
            "door_state": "closed" if closed else "open",
            "text": ("Restaurant entrance closed" if closed
                     else "Restaurant entrance open"),
        },
    )


def apply_restaurant_entrance_sign_read(*, run, person, selected, request,
                                        sequence, sign):
    """Revalidate and persist one explicit owner-scoped sign reading."""
    if (person.role not in {Person.Role.GUEST, Person.Role.STAFF}
            or person.location.code != "corridor-f0"
            or sign is None or sign.sequence != selected.sign_event_sequence
            or sign.run_id != run.pk
            or sign.payload.get("board_id") != NoticeBoardId.RESTAURANT_ENTRANCE.value
            or sign.payload.get("audience") != NoticeAudience.PUBLIC.value
            or sign.payload.get("door_state") not in ("closed", "open")):
        raise DecisionError("stale_restaurant_sign_read",
                            "The public restaurant entrance sign changed before the read")
    sign_read = WorldEvent.objects.create(
        run=run, person=person, sequence=sequence,
        simulation_time=run.simulation_time,
        kind=NoticeEventName.RESTAURANT_ENTRANCE_SIGN_READ.value,
        actors=[person.code], location=person.location,
        causal_event_sequence=sign.sequence, causal_decision=request,
        payload={"board_id": NoticeBoardId.RESTAURANT_ENTRANCE.value,
                 "audience": NoticeAudience.PUBLIC.value,
                 "reader_code": person.code,
                 "sign_event_sequence": sign.sequence,
                 "door_state": sign.payload["door_state"],
                 "text": sign.payload["text"]},
    )
    Evidence.objects.create(
        run=run, owner=person, event=sign_read,
        subject_kind=EvidenceSubjectKind.EVENT.value,
        subject_code=str(sign.sequence),
        predicate=EvidencePredicate.RESTAURANT_ENTRANCE_SIGN_READ.value,
        value={"sign_event_sequence": sign.sequence,
               "door_state": sign.payload["door_state"],
               "text": sign.payload["text"]},
        kind=EvidenceKind.OBSERVED.value,
        source="explicit_restaurant_entrance_sign_read",
        learned_at=run.simulation_time, effective_at=run.simulation_time,
    )
    return {"sign_event_sequence": sign.sequence,
            "door_state": sign.payload["door_state"]}
