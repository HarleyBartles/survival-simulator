"""Owner-scoped evidence and notice interpretation read projections."""

from django.db.models import Exists, F, OuterRef, Q, Window
from django.db.models.functions import DenseRank, RowNumber

from world.codex import NOTICE_BOARD_ID, NoticeAudience, NoticeBoardId, NoticeEventName
from world.knowledge import (
    ClaimPredicate,
    EvidenceKind,
    EvidencePredicate,
    EvidenceRecord,
    EvidenceSubjectKind,
    NoticeInterpretationBelief,
    NoticeInterpretationProjection,
)
from world.models import Evidence, NoticeBoardPost, Person, WorldEvent


def _knowledge(person, as_of):
    records = (Evidence.objects.filter(run_id=person.run_id, owner=person, learned_at__lte=as_of)
               .select_related("event", "corrects", "corrects__event")
               .order_by("-learned_at", "-id")[:30])
    return [_evidence_record(person.code, item) for item in reversed(list(records))]


def _knowledge_for_people(run, people, as_of):
    """Read each decision owner's latest evidence in one bounded window query."""
    person_codes = {person.pk: person.code for person in people}
    known = {code: [] for code in person_codes.values()}
    if not person_codes:
        return known
    records = (Evidence.objects.filter(run=run, owner_id__in=person_codes, learned_at__lte=as_of)
               .annotate(owner_rank=Window(
                   expression=RowNumber(), partition_by=[F("owner_id")],
                   order_by=[F("learned_at").desc(), F("id").desc()],
               ))
               .filter(owner_rank__lte=30)
               .select_related("event", "corrects", "corrects__event")
               .order_by("owner_id", "learned_at", "id"))
    for item in records:
        known[person_codes[item.owner_id]].append(_evidence_record(person_codes[item.owner_id], item))
    return known


def _current_evidence_for_people(run, people, as_of):
    """Fetch every source tied at the latest effective time for each declared fact."""
    person_codes = {person.pk: person.code for person in people}
    known = {code: [] for code in person_codes.values()}
    if not person_codes:
        return known
    visible_correction = Evidence.objects.filter(
        run_id=OuterRef("run_id"), owner_id=OuterRef("owner_id"), corrects_id=OuterRef("pk"),
        learned_at__lte=as_of,
    )
    records = (Evidence.objects.filter(
        run=run, owner_id__in=person_codes, learned_at__lte=as_of,
        subject_kind=EvidenceSubjectKind.WORLD.value, predicate=ClaimPredicate.STATUS.value,
    ).annotate(is_superseded=Exists(visible_correction))
        .filter(is_superseded=False)
        .annotate(effective_rank=Window(
        expression=DenseRank(),
        partition_by=[F("owner_id"), F("subject_kind"), F("subject_code"), F("predicate")],
        order_by=F("effective_at").desc(),
    )).filter(effective_rank=1)
        .select_related("event", "corrects", "corrects__event")
        .order_by("owner_id", "subject_code", "predicate", "effective_at", "learned_at", "id"))
    for item in records:
        owner_code = person_codes[item.owner_id]
        known[owner_code].append(_evidence_record(owner_code, item))
    return known


def _notice_interpretations_for_people(run, people, as_of):
    """Project each guest's newest valid, source-linked notice interpretations."""
    person_by_id = {person.pk: person for person in people}
    projected = {person.code: [] for person in people}
    older = {person.code: False for person in people}
    if not person_by_id:
        return {}

    guest_ids = {person.pk for person in people if person.role == Person.Role.GUEST}
    active_ids = set(guest_ids)
    cursors = {}
    while active_ids:
        candidate_filter = Q()
        for owner_id in sorted(active_ids):
            cursor = cursors.get(owner_id)
            owner_filter = Q(owner_id=owner_id)
            if cursor is not None:
                event_sequence, evidence_id = cursor
                if event_sequence is None:
                    owner_filter &= Q(event__sequence__isnull=True, id__lt=evidence_id)
                else:
                    owner_filter &= (Q(event__sequence__lt=event_sequence)
                                     | Q(event__sequence=event_sequence, id__lt=evidence_id)
                                     | Q(event__sequence__isnull=True))
            candidate_filter |= owner_filter

        page = list(Evidence.objects.filter(
            candidate_filter, run=run, owner_id__in=active_ids,
            predicate=EvidencePredicate.NOTICE_INTERPRETATION.value,
            learned_at__lte=as_of,
        ).annotate(owner_rank=Window(
            expression=RowNumber(), partition_by=[F("owner_id")],
            order_by=[F("event__sequence").desc(nulls_last=True), F("id").desc()],
        )).filter(owner_rank__lte=30).select_related("owner", "event", "event__location")
            .order_by("owner_id", F("event__sequence").desc(nulls_last=True), "-id"))
        if not page:
            break

        candidate_post_sequences = set()
        for evidence in page:
            read_event = evidence.event
            if read_event is None:
                continue
            sequence = read_event.payload.get("notice_event_sequence")
            if type(sequence) is int and sequence > 0:
                candidate_post_sequences.add(sequence)
        posted_by_sequence = {
            event.sequence: event
            for event in WorldEvent.objects.filter(run=run, sequence__in=candidate_post_sequences)
        }
        typed_posts_by_sequence = {
            post.posted_event.sequence: post
            for post in NoticeBoardPost.objects.filter(
                run=run, posted_event__sequence__in=candidate_post_sequences,
                board_id=NoticeBoardId.RECEPTION.value,
                audience=NoticeAudience.PUBLIC.value,
            ).select_related("posted_event")
        }

        rows_by_owner = {}
        for evidence in page:
            rows_by_owner.setdefault(evidence.owner_id, []).append(evidence)
            cursors[evidence.owner_id] = (
                evidence.event.sequence if evidence.event_id else None, evidence.pk,
            )
            person = person_by_id[evidence.owner_id]
            belief = _validated_notice_interpretation(
                run=run, person=person, evidence=evidence,
                posted_by_sequence=posted_by_sequence,
                typed_posts_by_sequence=typed_posts_by_sequence, as_of=as_of,
            )
            if belief is None:
                continue
            owner_rows = projected[person.code]
            if len(owner_rows) < 30:
                owner_rows.append((evidence.pk, belief))
            else:
                older[person.code] = True
                active_ids.discard(person.pk)

        for owner_id in tuple(active_ids):
            if len(rows_by_owner.get(owner_id, ())) < 30:
                active_ids.discard(owner_id)

    result = {}
    for person in people:
        beliefs = sorted(projected[person.code],
                         key=lambda item: (item[1].read_event_sequence, item[0]), reverse=True)
        result[person.code] = NoticeInterpretationProjection(
            beliefs=[item[1] for item in beliefs],
            has_older_interpretations=older[person.code],
        )
    return result


def _validated_notice_interpretation(*, run, person, evidence, posted_by_sequence,
                                     typed_posts_by_sequence, as_of):
    """Return a belief only when the complete same-owner notice/read chain validates."""
    read_event = evidence.event
    value = evidence.value
    if (person.role != Person.Role.GUEST or evidence.run_id != run.pk or evidence.owner_id != person.pk
            or evidence.subject_kind != EvidenceSubjectKind.EVENT.value
            or evidence.kind != EvidenceKind.OBSERVED.value
            or evidence.source != "notice_read_interpretation"
            or evidence.learned_at > as_of or evidence.effective_at > as_of
            or not isinstance(value, dict) or read_event is None
            or read_event.run_id != run.pk or read_event.kind != NoticeEventName.READ.value
            or read_event.simulation_time > as_of
            or evidence.learned_at != read_event.simulation_time
            or evidence.effective_at != read_event.simulation_time):
        return None

    payload = read_event.payload
    sequence = payload.get("notice_event_sequence")
    interpretation = {"best_understanding": value.get("best_understanding"),
                      "uncertainty": value.get("uncertainty")}
    posted = posted_by_sequence.get(sequence)
    typed_post = typed_posts_by_sequence.get(sequence)
    text = value.get("text")
    if (payload.get("board_id") != NOTICE_BOARD_ID or payload.get("reader_code") != person.code
            or person.code not in read_event.actors or read_event.location is None
            or read_event.location.code != "reception"
            or any(key in payload for key in ("text", "interpretation", "failure"))
            or type(sequence) is not int or sequence < 1
            or evidence.subject_code != f"notice:{sequence}"
            or not isinstance(text, str) or not text.strip()
            or not isinstance(interpretation, dict) or not isinstance(value.get("best_understanding"), str)
            or not value["best_understanding"].strip() or type(value.get("uncertainty")) not in (int, float)
            or not 0 <= value["uncertainty"] <= 1
            or not isinstance(interpretation.get("best_understanding"), str)
            or not interpretation["best_understanding"].strip()
            or type(interpretation.get("uncertainty")) not in (int, float)
            or not 0 <= interpretation["uncertainty"] <= 1):
        return None

    legacy_post_is_valid = (posted is not None and posted.run_id == run.pk
                            and posted.kind == NoticeEventName.POSTED.value
                            and posted.payload.get("board_id") == NOTICE_BOARD_ID
                            and posted.payload.get("audience") == "guests"
                            and posted.payload.get("text") == text)
    typed_post_is_valid = (typed_post is not None and posted is not None
                           and posted.run_id == run.pk
                           and posted.kind == NoticeEventName.BOARD_POSTED.value
                           and typed_post.posted_event_id == posted.pk
                           and typed_post.text == text)
    if (posted is None or posted.sequence >= read_event.sequence
            or not (legacy_post_is_valid or typed_post_is_valid)):
        return None
    return NoticeInterpretationBelief(
        notice_event_sequence=posted.sequence,
        read_event_sequence=read_event.sequence,
        best_understanding=value["best_understanding"],
        uncertainty=value["uncertainty"],
        learned_at=evidence.learned_at,
        effective_at=evidence.effective_at,
    )


def _evidence_record(owner_code, item):
    correction_event_sequence = None
    if item.corrects_id:
        corrected = item.corrects
        if (corrected.run_id != item.run_id or corrected.owner_id != item.owner_id
                or (corrected.subject_kind, corrected.subject_code, corrected.predicate)
                != (item.subject_kind, item.subject_code, item.predicate)):
            raise ValueError("Evidence correction must target the same owner's matching fact in the same run")
        correction_event_sequence = corrected.event.sequence if corrected.event_id else None
    return EvidenceRecord(
        owner_id=owner_code, subject_id=item.subject_code, subject_kind=item.subject_kind,
        predicate=item.predicate, value=item.value, kind=item.kind, source=item.source,
        learned_at=item.learned_at, effective_at=item.effective_at,
        source_event_sequence=item.event.sequence if item.event_id else None,
        evidence_id=item.pk, correction_of_id=item.corrects_id,
        corrects_event_sequence=correction_event_sequence,
    )
