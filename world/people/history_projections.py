"""Compose the history fields included in a person-detail projection."""

from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceSubjectKind
from world.models import Evidence, Person, Run, V3GuestMealScheduleQuestion
from world.history.person_history import (
    _person_detail_history_projection,
    person_meal_history_projection,
)
from world.housekeeping.visit_projections import room_visit_history_for_person
from world.reception.projections import reception_service_history_for_person
from world.restaurant.projections import meal_seat_wait_for_person


def meal_schedule_communications_for_person(run, person):
    """Project answered v3 meal-hours messages only to their guest recipient."""
    from world.scenarios.manifest import (
        run_supports_first_hotel_direct_reception_communication,
    )

    if (run.execution_version != Run.ExecutionVersion.V3
            or person.role != Person.Role.GUEST
            or not run_supports_first_hotel_direct_reception_communication(run)):
        return []

    questions = list(V3GuestMealScheduleQuestion.objects.filter(
        run=run,
        guest=person,
        status=V3GuestMealScheduleQuestion.Status.ANSWERED,
        response_event__isnull=False,
        resolved_at__lte=run.simulation_time,
    ).select_related(
        "receptionist", "source_evidence", "response_event", "request_event",
    ).order_by("-resolved_at", "-pk")[:12])
    questions.reverse()
    if not questions:
        return []

    facts_by_event_id = {
        fact.event_id: fact
        for fact in Evidence.objects.filter(
            run=run,
            owner=person,
            subject_kind=EvidenceSubjectKind.WORLD.value,
            subject_code="restaurant",
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
            kind=EvidenceKind.REPORTED.value,
            source="v3.guest.meal_schedule_communicated",
            event_id__in=[question.response_event_id for question in questions],
            learned_at__lte=run.simulation_time,
        ).select_related("event")
    }

    communications = []
    for question in questions:
        event = question.response_event
        fact = facts_by_event_id.get(question.response_event_id)
        if (fact is None
                or event.run_id != run.pk
                or event.kind != "v3.guest.meal_schedule_communicated"
                or event.person_id != person.pk
                or event.actors != [question.receptionist.code, person.code]
                or event.simulation_time != question.resolved_at
                or event.causal_event_sequence != question.request_event.sequence
                or fact.learned_at != event.simulation_time
                or fact.effective_at != event.simulation_time
                or question.source_evidence.run_id != run.pk
                or question.source_evidence.owner_id != question.receptionist_id
                or question.source_evidence.subject_kind
                != EvidenceSubjectKind.WORLD.value
                or question.source_evidence.subject_code != "restaurant"
                or question.source_evidence.predicate
                != EvidencePredicate.MEAL_SERVICE_SCHEDULE.value
                or fact.value != question.source_evidence.value
                or not isinstance(event.payload, dict)
                or event.payload.get("question_id") != question.pk
                or event.payload.get("topic") != "restaurant_meal_hours"
                or event.payload.get("predicate")
                != EvidencePredicate.MEAL_SERVICE_SCHEDULE.value
                or event.payload.get("meal_service_windows") != fact.value):
            continue
        communications.append({
            "sender_code": question.receptionist.code,
            "sender_name": question.receptionist.name,
            "recipient_code": person.code,
            "communicated_at": event.simulation_time,
            "source_event_sequence": event.sequence,
            "meal_service_windows": fact.value,
        })
    return communications


def person_detail_history_fields(run, person, *, bounded_history=False):
    """Return the inserted history fields and trailing timeline projection separately."""
    history_projection = _person_detail_history_projection(
        run=run,
        person=person,
        bounded_history=bounded_history,
    )
    fields = {
        "meal_history": person_meal_history_projection(person),
        "meal_seat_wait": meal_seat_wait_for_person(run, person),
        "reception_service_history": reception_service_history_for_person(run, person),
        "room_visits": room_visit_history_for_person(person),
    }
    from world.scenarios.manifest import (
        run_supports_first_hotel_direct_reception_communication,
    )
    if (run.execution_version == Run.ExecutionVersion.V3
            and run_supports_first_hotel_direct_reception_communication(run)):
        fields["meal_schedule_communications"] = meal_schedule_communications_for_person(
            run, person,
        )
    return fields, history_projection
