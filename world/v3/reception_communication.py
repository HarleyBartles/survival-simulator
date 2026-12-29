"""Owner-scoped, direct reception communication for saved meal hours."""

from django.db import transaction
from uuid import uuid4

from world.codex import (
    CONTRACT_ID, CONTRACT_VERSION, PRESSURE_DEFERRAL_POLICY,
    DecisionEnvelope, DecisionPacket,
    DecisionPhaseName, GuestMealScheduleResponseOption, PersonState, StaffJobName,
    IntentionName, INTENTION_DEFINITIONS,
)
from world.knowledge import (
    EvidenceKind, EvidencePredicate, EvidenceSubjectKind, KnownEvidence,
)
from world.models import (
    Activity, Evidence, Person, Run, V3ChoiceRequest, V3GuestCheckIn,
    V3GuestMealScheduleQuestion, V3GuestRoomAssignment,
    V3ScheduledGuestArrival,
)
from world.run_runtime_commands import complete_run_command_locked
from world.v3.choices import TERMS, freeze_choice
from world.v3.events import append_event
from world.v3.pressure_definitions import pressure_definitions_for_person


def current_meal_schedule_fact(run, owner):
    return Evidence.objects.filter(
        run=run, owner=owner, subject_kind=EvidenceSubjectKind.WORLD.value,
        subject_code="restaurant", predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
        learned_at__lte=run.simulation_time,
    ).order_by("-learned_at", "-pk").first()


def _matches_saved_meal_schedule(run, fact):
    saved = run.v3_configuration.get("effective_settings", {}).get("meal_service_windows")
    return fact is not None and isinstance(saved, dict) and fact.value == saved


def _receptionist_is_able(run, receptionist):
    from world.v3.checkin import receptionist_is_at_lobby_and_able

    return (
        receptionist.run_id == run.pk
        and receptionist_is_at_lobby_and_able(receptionist)
        and not Activity.objects.filter(
            run=run, person=receptionist,
            status__in=(Activity.Status.RUNNING, Activity.Status.WAITING_RESOURCE,
                        Activity.Status.WAITING_ACCESS),
        ).exists()
        and not V3GuestCheckIn.objects.filter(
            run=run, receptionist=receptionist,
            status=V3GuestCheckIn.Status.SERVICING,
        ).exists()
    )


def eligible_meal_schedule_receptionists(run):
    from world.scenarios.manifest import run_supports_first_hotel_direct_reception_communication

    if not run_supports_first_hotel_direct_reception_communication(run):
        return []
    return [person for person in Person.objects.filter(
        run=run, role=Person.Role.STAFF, job_code=StaffJobName.RECEPTIONIST.value,
        location__code="lobby",
    ).order_by("code") if _matches_saved_meal_schedule(
        run, current_meal_schedule_fact(run, person),
    )
        and _receptionist_is_able(run, person)]


@transaction.atomic
def create_meal_schedule_question(run, guest, receptionist_code, ask_choice):
    """Commit a co-present ask with the receptionist's exact current source fact."""
    from world.scenarios.manifest import run_supports_first_hotel_direct_reception_communication

    run = Run.objects.select_for_update().get(pk=run.pk)
    guest = Person.objects.select_for_update().select_related("location").get(pk=guest.pk, run=run)
    receptionist = Person.objects.select_for_update().select_related("location").filter(
        run=run, code=receptionist_code, role=Person.Role.STAFF,
        job_code=StaffJobName.RECEPTIONIST.value,
    ).first()
    source = current_meal_schedule_fact(run, receptionist) if receptionist else None
    frozen_option_id = (ask_choice.answer or {}).get("answer", {}).get("option_id")
    frozen_option = next((item for item in ask_choice.packet.get("options", ())
                          if item.get("id") == frozen_option_id), None)
    has_knowledge = current_meal_schedule_fact(run, guest) is not None
    if (not run_supports_first_hotel_direct_reception_communication(run)
            or ask_choice.run_id != run.pk or ask_choice.person_id != guest.pk
            or ask_choice.status != V3ChoiceRequest.Status.ANSWERED
            or frozen_option is None or frozen_option.get("action") != "ask_meal_hours"
            or frozen_option.get("recipient_person_id") != receptionist_code
            or guest.role != Person.Role.GUEST or guest.location.code != "lobby"
            or not V3ScheduledGuestArrival.objects.filter(
                run=run, person=guest, status=V3ScheduledGuestArrival.Status.ARRIVED,
            ).exists()
            or V3GuestRoomAssignment.objects.filter(person=guest).exists()
            or has_knowledge or receptionist is None or not _matches_saved_meal_schedule(run, source)
            or not _receptionist_is_able(run, receptionist)
            or V3GuestMealScheduleQuestion.objects.filter(
                run=run, guest=guest, status=V3GuestMealScheduleQuestion.Status.PENDING,
            ).exists()):
        raise ValueError("meal-hours question is no longer eligible")
    request_event = append_event(
        run, "v3.guest.meal_schedule_question_asked", at=run.simulation_time,
        person_id=guest.pk, actors=(guest.code, receptionist.code),
        location_id=guest.location_id,
        payload={"topic": "restaurant_meal_hours", "choice_request_id": ask_choice.pk},
    )
    question = V3GuestMealScheduleQuestion.objects.create(
        run=run, guest=guest, receptionist=receptionist, source_evidence=source,
        ask_choice=ask_choice, request_event=request_event, requested_at=run.simulation_time,
    )
    return question


def _response_packet(run, question, receptionist):
    option_values = [
        GuestMealScheduleResponseOption(
            id=f"answer-meal-hours:{question.pk}", kind="guest_meal_schedule_response",
            question_id=question.pk, guest_person_id=question.guest.code,
            guest_person_name=question.guest.name, action="answer",
            reason="You can tell the guest the restaurant meal hours you know.",
            label=f"Tell {question.guest.name} the restaurant meal hours",
        ),
        GuestMealScheduleResponseOption(
            id=f"decline-meal-hours:{question.pk}", kind="guest_meal_schedule_response",
            question_id=question.pk, guest_person_id=question.guest.code,
            guest_person_name=question.guest.name, action="decline",
            reason="You can leave the guest's question unanswered.",
            label="Do not answer the meal-hours question",
        ),
    ]
    source = question.source_evidence
    known_schedule = KnownEvidence(
        subject_kind=source.subject_kind, subject_id=source.subject_code,
        predicate=source.predicate, value=source.value, kind=source.kind,
        source=source.source, learned_at=source.learned_at,
        effective_at=source.effective_at,
        source_event_sequence=source.event.sequence if source.event_id else None,
    )
    from world.codex import (
        StaffProfile, STAFF_JOB_DEFINITIONS, StaffScheduleName, TRAIT_DEFINITIONS,
        TraitName, staff_duty_context,
    )
    schedule, duty, remaining = staff_duty_context(receptionist.staff_schedule_code, run.simulation_time)
    job = STAFF_JOB_DEFINITIONS[StaffJobName.RECEPTIONIST]
    profile = StaffProfile(
        job_code=StaffJobName.RECEPTIONIST, title=job.title, department=job.department,
        schedule_code=StaffScheduleName(receptionist.staff_schedule_code),
        shift_code=schedule.shift, duty_state=duty, remaining_shift_seconds=remaining,
        break_start_seconds=schedule.break_start_seconds,
        break_end_seconds=schedule.break_end_seconds,
    )
    state = PersonState(
        id=receptionist.code, name=receptionist.name, role="staff", staff_profile=profile,
        age=receptionist.age, gender=receptionist.gender, conditions=receptionist.conditions,
        location_id=receptionist.location.code,
        known_location_codes=sorted(set(receptionist.known_location_codes + [receptionist.location.code])),
        needs={"hunger": float(receptionist.hunger), "thirst": float(receptionist.thirst),
               "fatigue": float(receptionist.fatigue),
               "recreation": float(receptionist.recreation),
               "danger": float(receptionist.perceived_danger)},
        traits={trait.value: float(receptionist.traits.get(trait.value, 0.5))
                for trait in TRAIT_DEFINITIONS if trait != TraitName.COOKING_SKILL},
    )
    intention = IntentionName.HANDLE_RECEPTION_COMMUNICATION
    return DecisionPacket(
        request_id=str(uuid4()), contract_id=CONTRACT_ID, contract_version=CONTRACT_VERSION,
        decision_envelope=DecisionEnvelope(
            phase=DecisionPhaseName.ACTION, active_intention=intention.value,
            candidate_ids=[option.id for option in option_values],
            candidate_intentions={option.id: intention.value for option in option_values},
        ),
        simulation_time=run.simulation_time,
        terms={**TERMS, "meal_service_schedule": "The exact restaurant meal hours this receptionist knows."},
        person=state,
        meal_slot_capacity=run.meal_slot_capacity,
        meal_preparation_seconds=run.meal_preparation_seconds,
        pressure_definitions=pressure_definitions_for_person(receptionist),
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        intention_definitions={intention: INTENTION_DEFINITIONS[intention]},
        activity_definitions={}, setting_definitions={},
        known_evidence=[known_schedule], options=option_values,
    )


@transaction.atomic
def freeze_meal_schedule_response(run_id, question_id, *, owner_id=None, fencing_generation=None):
    run = Run.objects.select_for_update().get(pk=run_id)
    question = V3GuestMealScheduleQuestion.objects.select_for_update().select_related(
        "guest", "receptionist",
    ).get(pk=question_id, run=run)
    if question.status != V3GuestMealScheduleQuestion.Status.PENDING:
        return question.response_choice
    if (question.guest.location.code != "lobby"
            or not _receptionist_is_able(run, question.receptionist)
            or not _matches_saved_meal_schedule(
                run, current_meal_schedule_fact(run, question.receptionist),
            )):
        question.status = V3GuestMealScheduleQuestion.Status.UNAVAILABLE
        question.resolved_at = run.simulation_time
        question.save(update_fields=["status", "resolved_at"])
        return None
    if question.response_choice_id:
        return question.response_choice
    packet = _response_packet(run, question, question.receptionist)
    choice = freeze_choice(
        run.pk, question.receptionist_id, packet.model_dump(mode="json"),
        owner_id=owner_id, fencing_generation=fencing_generation,
    )
    question.response_choice = choice
    question.save(update_fields=["response_choice"])
    return choice


@transaction.atomic
def apply_meal_schedule_response(choice_id, *, owner_id=None, fencing_generation=None,
                                 command_id=None):
    run_id = V3ChoiceRequest.objects.only("run_id").get(pk=choice_id).run_id
    run = Run.objects.select_for_update().get(pk=run_id)
    if owner_id is not None:
        from world.run_runtime_commands import assert_run_lease_locked
        assert_run_lease_locked(run.pk, owner_id, fencing_generation)
    choice = V3ChoiceRequest.objects.select_for_update().select_related("person").get(pk=choice_id)
    question = V3GuestMealScheduleQuestion.objects.select_for_update().select_related(
        "guest", "receptionist", "source_evidence", "request_event",
    ).get(response_choice=choice, run=run)
    if choice.status != V3ChoiceRequest.Status.ANSWERED or question.status != V3GuestMealScheduleQuestion.Status.PENDING:
        raise ValueError("meal-hours response is no longer pending")
    answer = (choice.answer or {}).get("answer", {})
    selected_id = answer.get("option_id")
    option = next((item for item in choice.packet.get("options", ()) if item.get("id") == selected_id), None)
    if (option is None or option.get("kind") != "guest_meal_schedule_response"
            or option.get("question_id") != question.pk
            or option.get("guest_person_id") != question.guest.code):
        raise ValueError("response does not identify this meal-hours question")
    if (choice.person_id != question.receptionist_id
            or question.guest.location.code != "lobby"
            or not _receptionist_is_able(run, question.receptionist)
            or not _matches_saved_meal_schedule(
                run, current_meal_schedule_fact(run, question.receptionist),
            )):
        question.status = V3GuestMealScheduleQuestion.Status.UNAVAILABLE
        question.resolved_at = run.simulation_time
        question.save(update_fields=["status", "resolved_at"])
        choice.status = V3ChoiceRequest.Status.STALE
        choice.save(update_fields=["status"])
        result = {"id": run.pk, "revision": run.revision,
                  "decision_state_version": run.decision_state_version,
                  "simulation_time": run.simulation_time,
                  "applied_choice_id": choice.pk, "meal_schedule_communicated": False}
        if command_id is not None:
            complete_run_command_locked(run, command_id, owner_id, fencing_generation, result)
        return choice, None, result
    if option.get("action") == "answer":
        response_event = append_event(
            run, "v3.guest.meal_schedule_communicated", at=run.simulation_time,
            person_id=question.guest_id,
            actors=(question.receptionist.code, question.guest.code),
            location_id=question.receptionist.location_id,
            causal_event_sequence=question.request_event.sequence,
            payload={"question_id": question.pk, "topic": "restaurant_meal_hours",
                     "predicate": EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
                     "meal_service_windows": question.source_evidence.value},
        )
        evidence = Evidence.objects.create(
            run=run, owner=question.guest, subject_kind=EvidenceSubjectKind.WORLD.value,
            subject_code="restaurant", predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
            value=question.source_evidence.value, kind=EvidenceKind.REPORTED.value,
            source="v3.guest.meal_schedule_communicated", learned_at=run.simulation_time,
            effective_at=run.simulation_time, event=response_event,
        )
        question.status = V3GuestMealScheduleQuestion.Status.ANSWERED
        question.response_event = response_event
        question.resolved_at = run.simulation_time
        question.save(update_fields=["status", "response_event", "resolved_at"])
    elif option.get("action") == "decline":
        evidence = None
        question.status = V3GuestMealScheduleQuestion.Status.DECLINED
        question.resolved_at = run.simulation_time
        question.save(update_fields=["status", "resolved_at"])
    else:
        raise ValueError("unknown meal-hours response")
    choice.status = V3ChoiceRequest.Status.APPLIED
    choice.save(update_fields=["status"])
    run.revision += 1
    run.decision_state_version += 1
    run.save(update_fields=["revision", "decision_state_version"])
    result = {"id": run.pk, "revision": run.revision,
              "decision_state_version": run.decision_state_version,
              "simulation_time": run.simulation_time,
              "applied_choice_id": choice.pk,
              "meal_schedule_communicated": evidence is not None}
    if command_id is not None:
        complete_run_command_locked(run, command_id, owner_id, fencing_generation, result)
    return choice, evidence, result
