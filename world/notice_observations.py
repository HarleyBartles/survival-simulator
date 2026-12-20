"""Owner-scoped observations of typed notices and their physical triggers."""

from django.db.models import Max

from world.codex import (
    NOTICE_BOARD_DEFINITIONS,
    ActivityEventName,
    NoticeAudience,
    NoticeBoardId,
    NoticeEventName,
    NOTICE_BOARD_ID,
    PersonHistoryEventName,
)
from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceSubjectKind
from world.models import (
    Evidence,
    Location,
    NoticeBoardPost,
    Person,
    PhysicalExposureCandidate,
    WorldEvent,
)


def notice_audience_allows_owner(owner, audience):
    if audience == NoticeAudience.PUBLIC.value:
        return True
    if audience == NoticeAudience.STAFF.value:
        return owner.role == Person.Role.STAFF
    return False


def record_notice_observation(
        run, owner, post, trigger_event, trigger_kind, trigger_key, *,
        world_event_model=WorldEvent, evidence_model=Evidence):
    try:
        board = NoticeBoardId(post.board_id)
    except ValueError:
        return None
    expected_audience = NOTICE_BOARD_DEFINITIONS[board]["audience"].value
    if (post.run_id != run.pk or post.audience != expected_audience
            or post.posted_event.run_id != run.pk
            or post.posted_event.kind != NoticeEventName.BOARD_POSTED.value
            or (post.posted_event.sequence > trigger_event.sequence
                or (post.posted_event.sequence == trigger_event.sequence
                    and trigger_kind not in ("reception_presence", "staff-room_presence")))
            or not notice_audience_allows_owner(owner, expected_audience)
            or owner.run_id != run.pk):
        return None
    semantic_key = (f"notice-observation:{owner.pk}:{post.pk}:{trigger_kind}:{trigger_key}")
    if world_event_model.objects.filter(
            run=run, kind=NoticeEventName.OBSERVED.value,
            payload__semantic_operation_key=semantic_key).exists():
        return None
    sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
    event = world_event_model.objects.create(
        run=run, sequence=sequence, simulation_time=trigger_event.simulation_time,
        kind=NoticeEventName.OBSERVED.value, actors=[owner.code],
        location=trigger_event.location, causal_event_sequence=trigger_event.sequence,
        causal_decision=trigger_event.causal_decision,
        payload={
            "semantic_operation_key": semantic_key,
            "trigger_key": trigger_key,
            "post_id": post.pk,
            "board_id": board.value,
            "posted_event_sequence": post.posted_event.sequence,
            "trigger_event_sequence": trigger_event.sequence,
            "trigger_kind": trigger_kind,
        },
    )
    evidence_model.objects.create(
        run=run, owner=owner, event=event,
        subject_kind=EvidenceSubjectKind.EVENT.value, subject_code=str(post.pk),
        predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
        value={"board_id": board.value, "audience": expected_audience,
               "observation_kind": trigger_kind,
               "posted_event_sequence": post.posted_event.sequence,
               "trigger_event_sequence": trigger_event.sequence},
        kind=EvidenceKind.OBSERVED.value, source="noticeboard_physical_observation",
        learned_at=trigger_event.simulation_time, effective_at=trigger_event.simulation_time,
    )
    return event


def record_guest_notice_read_history(
        run, item, read, boundary_first_event_sequence, people_by_code, locations_by_code, *,
        world_event_model=WorldEvent, notice_post_model=NoticeBoardPost,
        evidence_model=Evidence, record_observation=record_notice_observation):
    completion = run.events.filter(
        sequence__gte=boundary_first_event_sequence,
        kind=ActivityEventName.COMPLETED.value,
        payload__activity_id=item["activity_id"],
    ).order_by("sequence").first()
    if completion is None:
        raise ValueError("A notice read requires its persisted activity completion event")
    reader = people_by_code[read["reader_code"]]
    notice_event = (run.events.filter(sequence=read["notice_event_sequence"]).first()
                    if read["notice_event_sequence"] is not None else None)
    read_event = world_event_model.objects.create(
        run=run,
        sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
        simulation_time=item["time"], kind=NoticeEventName.READ.value,
        actors=[reader.code], location=locations_by_code["reception"],
        causal_event_sequence=completion.sequence,
        causal_decision=completion.causal_decision,
        payload={"board_id": NOTICE_BOARD_ID, "reader_code": reader.code,
                 "notice_event_sequence": read["notice_event_sequence"],
                 "activity_id": str(item["activity_id"])},
    )
    read_post = notice_post_model.objects.select_related("posted_event").filter(
        run=run, posted_event__sequence=read["notice_event_sequence"],
        board_id=NoticeBoardId.RECEPTION.value, audience=NoticeAudience.PUBLIC.value,
    ).first()
    if read_post is not None:
        record_observation(
            run, reader, read_post, read_event, "explicit_guest_read",
            f"activity:{item['activity_id']}",
        )
    interpretation = read["interpretation"]
    if interpretation is not None:
        evidence_model.objects.create(
            run=run, owner=reader, subject_kind=EvidenceSubjectKind.EVENT.value,
            subject_code=(f"notice:{notice_event.sequence}" if notice_event else "empty-board"),
            predicate=EvidencePredicate.NOTICE_INTERPRETATION.value,
            value={"text": read["text"], **interpretation},
            kind=EvidenceKind.OBSERVED.value, source="notice_read_interpretation",
            learned_at=item["time"], effective_at=item["time"], event=read_event,
        )
    return read_event


def physical_exposure_candidate_inputs_for_run(
        run, engine_event_rows, *, world_event_model=WorldEvent,
        exposure_candidate_model=PhysicalExposureCandidate):
    """Return persisted Stage 4 candidates sourced by this advance's events."""
    source_event_ids = {event.pk for event in engine_event_rows if event.pk is not None}
    source_sequences = {event.sequence for event in engine_event_rows if event.sequence is not None}
    if source_sequences:
        # Some supported databases do not populate bulk-created model PKs.
        # Resolve the same persisted event rows by their unique Run sequence.
        source_event_ids.update(world_event_model.objects.filter(
            run=run, sequence__in=source_sequences,
        ).values_list("pk", flat=True))
    if not source_event_ids:
        return exposure_candidate_model.objects.none()
    return exposure_candidate_model.objects.filter(
        run=run, source_event_id__in=source_event_ids,
    ).select_related("source_event__location", "source_event__person", "recipient", "location")


def record_candidate_notice_observations(
        run, candidates, *, notice_post_model=NoticeBoardPost,
        record_observation=record_notice_observation):
    """Adapt validated Stage 4 physical triggers into existing notice observations."""
    candidates = list(candidates or ())
    if not candidates:
        return

    supported_boards_by_location = {
        definition["location_code"]: board_id.value
        for board_id, definition in NOTICE_BOARD_DEFINITIONS.items()
        if board_id in (NoticeBoardId.RECEPTION, NoticeBoardId.STAFFROOM)
    }

    validated = []
    for candidate in candidates:
        trigger = candidate.source_event
        owner = candidate.recipient
        location = candidate.location
        arrival_person = trigger.person
        if (candidate.run_id != run.pk or trigger.run_id != run.pk
                or owner.run_id != run.pk or location.run_id != run.pk
                or trigger.kind != PersonHistoryEventName.ARRIVED.value
                or arrival_person is None or arrival_person.run_id != run.pk
                or arrival_person.code not in set(trigger.actors or ())
                or owner.code in set(trigger.actors or ())):
            continue
        trigger_location = trigger.location
        location_code = getattr(trigger_location, "code", None)
        if (trigger_location is None or trigger_location.run_id != run.pk
                or trigger.location_id != candidate.location_id
                or trigger_location.pk != location.pk
                or trigger.simulation_time != candidate.candidate_at
                or location_code not in supported_boards_by_location):
            continue
        board_id = supported_boards_by_location[location_code]
        audience = NOTICE_BOARD_DEFINITIONS[NoticeBoardId(board_id)]["audience"].value
        if not notice_audience_allows_owner(owner, audience):
            continue
        trigger_key = f"source-event:{trigger.pk}"
        validated.append((owner, trigger, board_id, trigger_key))

    if not validated:
        return
    board_ids = {row[2] for row in validated}
    max_sequence = max(row[1].sequence for row in validated)
    posts_by_board = {}
    for post in notice_post_model.objects.filter(
        run=run, board_id__in=board_ids, posted_event__sequence__lte=max_sequence,
    ).select_related("posted_event").order_by("board_id", "posted_event__sequence", "id"):
        posts_by_board.setdefault(post.board_id, []).append(post)

    for owner, trigger, board_id, trigger_key in validated:
        audience = NOTICE_BOARD_DEFINITIONS[NoticeBoardId(board_id)]["audience"].value
        board_posts = posts_by_board.get(board_id, ())
        post = next((item for item in reversed(board_posts)
                     if item.audience == audience
                     and item.posted_event.sequence < trigger.sequence), None)
        if post is None:
            continue
        record_observation(
            run, owner, post, trigger, f"{trigger.location.code}_presence", trigger_key,
        )


def record_typed_notice_observations(
        run, result, engine_event_rows, old_posts, new_posts, *,
        person_model=Person, location_model=Location, notice_post_model=NoticeBoardPost,
        candidate_inputs=physical_exposure_candidate_inputs_for_run,
        record_candidates=record_candidate_notice_observations,
        record_observation=record_notice_observation):
    candidates = candidate_inputs(run, engine_event_rows)
    record_candidates(run, candidates)
    for item in result.get("events", []):
        if item.get("kind") == NoticeEventName.PASSAGE_ATTEMPTED.value:
            attempt = next((row for row in engine_event_rows
                            if row.kind == NoticeEventName.PASSAGE_ATTEMPTED.value
                            and row.payload.get("attempt_key") == item.get("attempt_key")), None)
            post = old_posts.get(NoticeBoardId.RESTAURANT_ENTRANCE.value)
            owner = person_model.objects.filter(run=run, code=item.get("person_id")).select_related(
                "location").first()
            if attempt is not None and owner is not None and post is not None:
                record_observation(run, owner, post, attempt,
                                   "restaurant_passage_attempt", item["attempt_key"])
        elif item.get("kind") == "person_arrived":
            board_id = (NoticeBoardId.RECEPTION.value if item.get("location_id") == "reception" else
                        NoticeBoardId.STAFFROOM.value if item.get("location_id") == "staff-room" else None)
            if board_id is None:
                continue
            trigger = next((row for row in engine_event_rows
                            if row.kind == "person_arrived"
                            and row.actors == [item.get("person_id")]
                            and str(row.payload.get("activity_id")) == str(item.get("activity_id"))
                            and row.location_id == (location_model.objects.filter(run=run,
                                                        code=item["location_id"]).values_list(
                                                            "id", flat=True).first())
                            and row.simulation_time == item.get("time")), None)
            if trigger is None:
                continue
            post = notice_post_model.objects.filter(
                run=run, board_id=board_id, posted_event__sequence__lt=trigger.sequence,
            ).select_related("posted_event").order_by("-posted_event__sequence").first()
            owner = person_model.objects.filter(run=run, code=item.get("person_id")).select_related(
                "location").first()
            if post is not None and owner is not None:
                activity_id = item.get("activity_id")
                if activity_id is None:
                    continue
                record_observation(run, owner, post, trigger,
                                   f"{item['location_id']}_presence",
                                   f"activity:{activity_id}")
    for post in new_posts:
        board = NoticeBoardId(post.board_id)
        definition = NOTICE_BOARD_DEFINITIONS[board]
        location_code = definition.get("location_code")
        if location_code is None:
            continue
        location = location_model.objects.filter(run=run, code=location_code).first()
        if location is None:
            continue
        occupants = person_model.objects.filter(run=run, location=location).select_related(
            "location").order_by("code")
        for owner in occupants:
            if not notice_audience_allows_owner(owner, post.audience):
                continue
            record_observation(run, owner, post, post.posted_event,
                               f"{location_code}_presence", f"post:{post.pk}")
