"""Transactional persistence and immutable decision-boundary services."""

import hashlib
import inspect
import json
import logging
import time
import uuid
from collections import Counter
from datetime import timedelta

from asgiref.sync import async_to_sync
from django.db import transaction
from django.db.models import Count, Exists, F, Max, Min, OuterRef, Prefetch, Q, Window
from django.db.models.functions import DenseRank, RowNumber
from django.utils import timezone
from pydantic import ValidationError

from world.codex import (ACTIVITY_DEFINITIONS, DEFAULT_MEAL_PREPARATION_SECONDS,
                         DEFAULT_MEAL_SLOT_CAPACITY, DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS,
                         INTENTION_DEFINITIONS, ActivityEventName,
                         ActivityFailureReason,
                         ActivityInterruptionReasonName,
                         ActivityInterruptionContext,
                         ActivityKindName, ActivityStageName, ActivityStatusName, ActivityName,
                         PersonHistoryEventName,
                         ActivityWaitReasonName,
                         TraitName,
                         MealPreparationStatusName, MealRequestStatusName,
                         MealServiceEventName, MealWindowName,
                         DecisionEventName,
                         DecisionOption, PreServiceMealWaitOption, DecisionPacket,
                         DecisionPhaseName, IntentionChoiceOption,
                         IntentionName,
                         NEED_MODEL_FIELDS, PersonState,
                         MealSeatWaitContext, MealSeatWaitOption, meal_seat_wait_seconds,
                         activity_is_interruptible,
                         PressureDeferralOption, PressureDeferralEventName,
                         pressure_deferral_review_interval,
                         SettingName, StaffJobName,
                         StaffProfile, StaffSupervisor, STAFF_JOB_DEFINITIONS,
                         RoomVisitAccessActionName, RoomVisitAccessOption, RoomVisitEventName,
                         RoomVisitResponseActionName,
                         RoomVisitResponseOption,
                         StaffTaskOfferActionName, StaffTaskOfferConflictName,
                         StaffTaskOfferExpiryOutcomeName, StaffTaskOfferOption,
                         StaffWorkActionName, StaffWorkEventName, StaffWorkName,
                         StaffWorkCommitmentName,
                         StaffWorkOfferStatusName,
                         StaffScheduleEventName, StaffWorkStatusName, STAFF_WORK_DEFINITIONS,
                         StaffWorkOption, StaffDutyStateName, StaffScheduleName, ScenarioEventName,
                         NOTICE_CLAIM_BUNDLES, NOTICE_CLAIM_TEXT, NoticeEventName,
                         ReceptionInquiryOption, ReceptionServiceEventName,
                         StaffAccommodationRequestOption, StaffRoomOfferOption,
                         StaffRoomReleaseOption,
                         StaffRoomCoallocationOption,
                         StaffRoomTimeSharingOption, StaffRoomTimeSharingRequestOption,
                         StaffRoomOfferActionName, StaffAccommodationEventName,
                         PartyMealActionName, PartyMealInvitationStatusName,
                         PartyMealProposalOption,
                         PartyMealResponseOption, PartyMealCancellationOption,
                         PartyMealEventName,
                         ReceptionQuestionName,
                         ReceptionServiceWaitActionName,
                         ReceptionServiceWaitOption, ReceptionWaitPolicy,
                         reception_wait_seconds,
                         NoticeIntentName, NoticeReadReasonName, NOTICE_BOARD_ID,
                         NOTICE_READING_SECONDS, NoticeReadOption, NoticeDistributionOption,
                         RestaurantEntranceSignReadOption,
                         NoticeDistributionMode, NoticeBoardId, NoticeAudience,
                         StaffNoticeCheckOption,
                         NOTICE_BOARD_DEFINITIONS, PressureName,
                         STAFF_SHIFT_DEFINITIONS,
                         PRESSURE_DEFINITIONS,
                         staff_duty_context, next_staff_shift_start)
from world.codex import meal_window_at, next_meal_opening_after
from world.capacity_study import CAPACITY_STUDY_SCENARIO
from world.decision import DecisionError, provider_for
from world.scenario_manifest import scenario_manifest_payload
from world.staff_work import staff_task_fits_schedule_window
from world.communication import (NoticeGenerationError, generate_notice,
                                 generate_notice_distribution, interpret_notice)
from world.provider_catalog import (DECISION_CLAIM_LEASE_SECONDS, DecisionProviderCode,
                                    DecisionProviderEvidence, ProviderAttempt,
                                    ProviderAttemptOutcome, ProviderUsage, ProviderWinner)
from world.engine import (PHYSICAL_EXPOSURE_CONTRACT_VERSION,
                          PHYSICAL_EXPOSURE_CONTRACT_VERSION_KEY,
                          PHYSICAL_EXPOSURE_RECIPIENTS_KEY,
                          advance_to_next_boundary)
from world.run_runtime import RunRuntime
from world.knowledge import (ActivityExperienceOutcome, ClaimPredicate, EvidenceKind,
                             EvidencePredicate, EvidenceRecord, EvidenceSubjectKind,
                             NoticeInterpretationBelief, NoticeInterpretationProjection,
                             NoticeObservation, NoticeObservationProjection,
                             RoomVisitExperienceOutcome)
from world.map_layout import doorway_between, marker_grid_for
from world.movement import route_between
from world.models import (Activity, AdvanceProviderWork, Boundary, Connection, DecisionRequest, Evidence,
                          MealCookSlot, MealPreparation, MealRequest,
                          NoticeExposureCandidate, NoticeBoardPost, PhysicalExposureCandidate,
                          PartyMealInvitation, PartyMealPlan,
                          ReceptionInquiryNeed, ReceptionServiceRequest,
                          StaffRoomAllocation, StaffRoomCoallocationRecipient,
                          StaffRoomCoallocationRequest, StaffRoomCoallocationUpdate,
                          StaffRoomSleepingPlace, StaffRoomTimeShareConsent,
                          StaffRoomTimeShareRequest, StaffRoomTimeShareReservation,
                          StaffRoomTimeShareTransfer,
                          StaffRoomOffer,
                          Location, Person, RestaurantTable, RestaurantTableClaim,
                          RoomVisitRequest, RoomVisitResponse,
                          ProviderInvocation, ProviderSubmission, Run, StaffTask, StaffTaskResponse, StaffWorkOffer,
                          StaffWorkOfferCooldown, WorldEvent)
from world.provider_attempt_history import (
    ProviderAttemptHistoryError,
    ProviderAttemptRecorder,
    bind_provider_attempt_recorder,
    create_advance_invocation_locked,
    create_decision_invocation_locked,
)
from world.pressures import pressure_decimal
from world.rules import (DOMAIN_CATALOG, _active_role_work_obligation, build_options,
                         build_packet, project_understanding)
from world.restaurant_tables import DEFAULT_RESTAURANT_TABLE_CAPACITIES
from world.room_use import personal_room_use_allowed
from world.decision_composition import CandidateContext
from world.run_schedule import run_schedule_for
from world.scenario import (INJECTED_BREAKFAST_REPORT_SCENARIO,
                            INJECTED_RECEPTION_INQUIRY_SCENARIO,
                            INJECTED_LOCKED_RESTAURANT_ENTRANCE_SCENARIO, MANAGEMENT_COVERAGE_SCENARIOS,
                            INJECTED_LOCKED_RECEPTION_DOOR_SCENARIO,
                            STORM_HOTEL_SCENARIO,
                            create_storm_hotel_run)
from world.scenario_contract import (BOOTSTRAP_RULESET_ID, CAPACITY_STUDY_BOOTSTRAP_RULESET_ID,
                                     LIVE_START,
                                     DEFAULT_RECEPTION_SERVICE_CAPACITY,
                                     INJECTED_BREAKFAST_REPORT_AT, INJECTED_BREAKFAST_STOCKOUT_AT,
                                     INJECTED_RESTAURANT_ENTRANCE_REOPENED_AT,
                                     INJECTED_RESTAURANT_ENTRANCE_SECURED_AT,
                                     INJECTED_RECEPTION_DOOR_REOPENED_AT,
                                     INJECTED_RECEPTION_DOOR_SECURED_AT,
                                     INJECTED_RECEPTION_INQUIRY_AT,
                                     ROOM_VISIT_RESPONSE_WINDOW_SECONDS, SECONDS_PER_DAY)

STAFF_ROOM_TIME_SHARE_RESPONSE_SECONDS = 900


OPEN_ACTIVITY_STATUSES = (Activity.Status.QUEUED, Activity.Status.RUNNING, Activity.Status.WAITING_RESOURCE,
                          Activity.Status.WAITING_ACCESS)
OPEN_DECISION_STATUSES = (DecisionRequest.Status.PENDING, DecisionRequest.Status.CLAIMED,
                           DecisionRequest.Status.FAILED)


def _staff_room_time_sharing_contexts(run, people):
    """Build per-person relay contexts without copying a participant's private response."""
    if not run.staff_room_time_sharing_enabled:
        return {}
    people_by_id = {person.pk: person for person in people}
    asleep = set(Activity.objects.filter(
        run=run, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
        activity_code=ActivityName.SLEEP.value, status=Activity.Status.RUNNING,
    ).values_list("person_id", flat=True))
    contexts = {person_id: [] for person_id in people_by_id}
    requests = StaffRoomTimeShareRequest.objects.filter(
        run=run, status__in=[StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
                             StaffRoomTimeShareRequest.Status.PENDING_REQUESTER,
                             StaffRoomTimeShareRequest.Status.APPROVED],
    ).select_related("requester", "holder", "sleeping_place__room").order_by("requested_at", "id")
    for request in requests:
        allocation = StaffRoomAllocation.objects.filter(
            run=run, sleeping_place=request.sleeping_place, person=request.holder,
        ).select_related("room", "causal_event").first()
        if (allocation is None
                or request.sleeping_place.generation != request.sleeping_place_generation
                or allocation.causal_event.sequence != request.holder_allocation_event_sequence):
            _finish_staff_room_time_share(
                request, StaffRoomTimeShareRequest.Status.STALE, run.simulation_time,
            )
            continue
        base = {
            "request_id": request.code,
            "interval_start_at": request.requested_at,
            "interval_end_at": request.interval_end_at,
            "generation": request.sleeping_place_generation,
            "allocation_event_sequence": request.holder_allocation_event_sequence,
        }
        holder_consent = request.consents.filter(role=StaffRoomTimeShareConsent.Role.HOLDER).first()
        requester_consent = request.consents.filter(role=StaffRoomTimeShareConsent.Role.REQUESTER).first()
        if request.status == StaffRoomTimeShareRequest.Status.PENDING_HOLDER and holder_consent:
            owner = people_by_id.get(request.holder_id)
            if (owner is not None and holder_consent.status in (
                    StaffRoomTimeShareConsent.Status.PENDING, StaffRoomTimeShareConsent.Status.DELIVERED)):
                contexts[owner.pk].append({**base, "owner_id": owner.code,
                    "phase": "holder_consent", "requester_name": request.requester.name,
                    "response_deadline_at": holder_consent.response_deadline_at})
            owner = people_by_id.get(request.requester_id)
            if owner is not None:
                contexts[owner.pk].append({**base, "owner_id": owner.code, "phase": "requester_waiting"})
        elif request.status == StaffRoomTimeShareRequest.Status.PENDING_REQUESTER and requester_consent:
            owner = people_by_id.get(request.requester_id)
            if (owner is not None and requester_consent.status in (
                    StaffRoomTimeShareConsent.Status.PENDING, StaffRoomTimeShareConsent.Status.DELIVERED)):
                contexts[owner.pk].append({**base, "owner_id": owner.code,
                    "phase": "requester_consent", "response_deadline_at": requester_consent.response_deadline_at})
            owner = people_by_id.get(request.holder_id)
            if owner is not None:
                contexts[owner.pk].append({**base, "owner_id": owner.code, "phase": "holder_waiting"})
        elif request.status == StaffRoomTimeShareRequest.Status.APPROVED:
            owner = people_by_id.get(request.requester_id)
            if owner is not None:
                contexts[owner.pk].append({**base, "owner_id": owner.code,
                    "phase": "requester_handover", "room_code": allocation.room.code,
                    "sleeping_place_ordinal": request.sleeping_place.ordinal})
            owner = people_by_id.get(request.holder_id)
            if owner is not None:
                ready = (run.simulation_time < request.interval_end_at
                         and owner.location_id != allocation.room_id and owner.pk not in asleep)
                contexts[owner.pk].append({**base, "owner_id": owner.code,
                    "phase": "holder_handover" if ready else "holder_waiting",
                    "requester_name": request.requester.name})
    for allocation in StaffRoomAllocation.objects.filter(
            run=run, sleeping_place__isnull=False,
    ).select_related("person", "room", "causal_event", "sleeping_place"):
        owner = people_by_id.get(allocation.person_id)
        if owner is None:
            continue
        transfer = StaffRoomTimeShareTransfer.objects.filter(
            run=run, sleeping_place=allocation.sleeping_place,
            successor=allocation.person, transfer_event=allocation.causal_event,
        ).select_related("request").first()
        if transfer is None:
            continue
        contexts[owner.pk].append({
            "request_id": transfer.request.code, "owner_id": owner.code,
            "phase": "successor_release", "interval_start_at": transfer.request.requested_at,
            "interval_end_at": transfer.request.interval_end_at,
            "generation": allocation.sleeping_place.generation,
            "allocation_event_sequence": allocation.causal_event.sequence,
            "room_code": allocation.room.code,
            "sleeping_place_ordinal": allocation.sleeping_place.ordinal,
        })
    return contexts


def _assign_staff_room_sleeping_place(run, room):
    if not run.staff_room_time_sharing_enabled:
        return None
    return StaffRoomSleepingPlace.objects.select_for_update().filter(
        run=run, room=room,
    ).exclude(allocations__run=run).order_by("ordinal").first()


def _time_share_requester_is_eligible(run, requester, requested_at, interval_end_at):
    policy_known = Evidence.objects.filter(
        run=run, owner=requester, subject_kind=EvidenceSubjectKind.WORLD.value,
        subject_code="hotel", predicate=EvidencePredicate.STAFF_ACCOMMODATION_POLICY.value,
        learned_at__lte=run.simulation_time,
    ).exists()
    return (requester.run_id == run.pk and requester.role == Person.Role.STAFF
            and requester.staff_schedule_code is not None
            and staff_duty_context(requester.staff_schedule_code, requested_at)[1]
            == StaffDutyStateName.OFF_SHIFT
            and interval_end_at == next_staff_shift_start(requester.staff_schedule_code, requested_at)
            and run.simulation_time < interval_end_at
            and pressure_decimal(requester.fatigue)
            >= pressure_decimal(PRESSURE_DEFINITIONS[PressureName.FATIGUE].offers_at)
            and not StaffRoomAllocation.objects.filter(run=run, person=requester).exists()
            and policy_known)


def _queue_staff_room_time_share(run, requester, service_request):
    """Create a holder consent only after the persisted reception response is delivered."""
    if (not run.staff_room_time_sharing_enabled
            or service_request.status != ReceptionServiceRequest.Status.DELIVERED
            or service_request.response_event_id is None
            or service_request.response_event.run_id != run.pk
            or service_request.inquiry.question_code != ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value):
        return None
    requested_at = service_request.inquiry.created_at
    interval_end_at = next_staff_shift_start(requester.staff_schedule_code, requested_at)
    if not _time_share_requester_is_eligible(run, requester, requested_at, interval_end_at):
        return None
    candidates = []
    slots = StaffRoomSleepingPlace.objects.select_for_update().filter(
        run=run, room__designated_staff_bedroom=True,
        room__sleeping_capacity__gte=1,
    ).select_related("room").order_by("room__code", "ordinal")
    for slot in slots:
        if StaffRoomTimeShareReservation.objects.filter(sleeping_place=slot).exists():
            continue
        allocation = StaffRoomAllocation.objects.select_for_update().select_related(
            "person", "causal_event",
        ).filter(run=run, sleeping_place=slot).first()
        if (allocation is None or allocation.person_id == requester.pk
                or allocation.person.role != Person.Role.STAFF
                or allocation.causal_event.run_id != run.pk
                or slot.ordinal > (slot.room.sleeping_capacity or 0)):
            continue
        proposals = StaffRoomTimeShareRequest.objects.filter(sleeping_place=slot).count()
        candidates.append((proposals, slot.room.code, slot.ordinal, slot, allocation))
    if not candidates:
        return None
    _, _, _, slot, allocation = min(candidates, key=lambda item: item[:3])
    if (service_request.status != ReceptionServiceRequest.Status.DELIVERED
            or service_request.response_event_id is None
            or service_request.response_event.simulation_time != service_request.response_delivered_at):
        return None
    proposal = StaffRoomTimeShareRequest.objects.create(
        run=run, code=f"staff-time-share:{service_request.code}",
        sleeping_place=slot, reception_request=service_request,
        requester=requester, holder=allocation.person,
        requested_at=requested_at, interval_end_at=interval_end_at,
        sleeping_place_generation=slot.generation,
        holder_allocation_event_sequence=allocation.causal_event.sequence,
        status=StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
        reception_response_event=service_request.response_event,
    )
    StaffRoomTimeShareReservation.objects.create(sleeping_place=slot, request=proposal)
    StaffRoomTimeShareConsent.objects.create(
        request=proposal, person=allocation.person, role=StaffRoomTimeShareConsent.Role.HOLDER,
    )
    return proposal


def _finish_staff_room_time_share(request, status, at):
    request.status = status
    request.resolved_at = at
    request.save(update_fields=["status", "resolved_at"])
    StaffRoomTimeShareReservation.objects.filter(request=request).delete()
    request.consents.exclude(status__in=[StaffRoomTimeShareConsent.Status.EXPIRED,
                                         StaffRoomTimeShareConsent.Status.DECLINED,
                                         StaffRoomTimeShareConsent.Status.ACCEPTED]).update(
        status=StaffRoomTimeShareConsent.Status.CANCELLED,
    )


def _time_share_holder_matches(request):
    allocation = StaffRoomAllocation.objects.filter(
        run=request.run, sleeping_place=request.sleeping_place, person=request.holder,
    ).select_related("causal_event").first()
    return bool(allocation is not None
                and request.sleeping_place.run_id == request.run_id
                and request.sleeping_place.generation == request.sleeping_place_generation
                and allocation.causal_event.run_id == request.run_id
                and allocation.causal_event.sequence == request.holder_allocation_event_sequence)
logger = logging.getLogger(__name__)
_UNSET = object()


def _decision_packet_fingerprint(packet):
    """Fingerprint decision-relevant packet content, ignoring its generated request id."""
    normalized = {key: value for key, value in packet.items() if key != "request_id"}
    canonical = json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
DECISION_CLAIM_LEASE = timedelta(seconds=DECISION_CLAIM_LEASE_SECONDS)


def _require_current_ruleset(run):
    if run.bootstrap_ruleset == BOOTSTRAP_RULESET_ID:
        return
    if (run.scenario == CAPACITY_STUDY_SCENARIO
            and run.bootstrap_ruleset == CAPACITY_STUDY_BOOTSTRAP_RULESET_ID):
        return
    raise DecisionError("incompatible_ruleset",
                        "This run uses an older ruleset and cannot be advanced or changed safely")


def _require_provider_attempt_owner(run, owner_id, fencing_generation, *, operation):
    if (run.provider_attempt_contract_version == 1
            and (owner_id is None or fencing_generation is None)):
        raise ProviderAttemptHistoryError(
            f"Versioned Run {operation} requires a fenced owner context",
        )


def clock_label(simulation_time):
    _, seconds = divmod(simulation_time, SECONDS_PER_DAY)
    hour, seconds = divmod(seconds, 3_600)
    minute, second = divmod(seconds, 60)
    return f"{hour:02}:{minute:02}:{second:02}"


def _person_state(person, activity=None, simulation_time=LIVE_START, run_schedule=None):
    personal_room = (StaffRoomAllocation.objects.filter(
        run_id=person.run_id, person=person,
    ).select_related("room", "causal_event").first() if person.role == Person.Role.STAFF else None)
    current_sleep = bool(
        activity is not None
        and activity.kind == ActivityKindName.PERSONAL_ACTIVITY.value
        and activity.activity_code == ActivityName.SLEEP.value
        and activity.status == Activity.Status.RUNNING
    )
    return PersonState(
        id=person.code, name=person.name, role=person.role,
        staff_profile=_staff_profile(person, simulation_time, run_schedule),
        party_code=person.party_code or None, age=person.age, gender=person.gender,
        conditions=person.conditions,
        location_id=person.location.code,
        personal_room_code=personal_room.room.code if personal_room is not None else None,
        personal_room_allocation_event_sequence=(
            personal_room.causal_event.sequence if personal_room is not None else None),
        is_asleep=current_sleep,
        known_location_codes=person.known_location_codes,
        needs={pressure: float(getattr(person, field)) for field, pressure in NEED_MODEL_FIELDS.items()},
        traits={key: float(value) for key, value in person.traits.items()},
        intention=person.intention or None, activity_id=str(activity.pk) if activity else None,
        pressure_deferrals=person.pressure_deferrals,
    )


def _staff_profile(person, simulation_time=LIVE_START, run_schedule=None):
    if person.role != Person.Role.STAFF:
        return None
    job_code = StaffJobName(person.job_code)
    job = STAFF_JOB_DEFINITIONS[job_code]
    supervisor = None
    if job_code == StaffJobName.HOTEL_MANAGER and person.supervisor_id is not None:
        raise ValueError("hotel manager must not have a direct supervisor")
    if job_code != StaffJobName.HOTEL_MANAGER and person.supervisor_id is None:
        raise ValueError("staff member is missing their direct supervisor")
    if person.supervisor_id is not None:
        if person.supervisor.run_id != person.run_id or person.supervisor.role != Person.Role.STAFF:
            raise ValueError("staff reporting links must stay within the same run and staff roster")
        expected_supervisor = (StaffJobName.HEAD_CHEF if job_code == StaffJobName.COOK
                               else StaffJobName.HOTEL_MANAGER)
        supervisor_job = StaffJobName(person.supervisor.job_code)
        if supervisor_job != expected_supervisor:
            raise ValueError("staff direct supervisor does not match the reporting structure")
        if person.supervisor_id == person.pk:
            raise ValueError("staff member cannot report to themself")
        supervisor = StaffSupervisor(id=person.supervisor.code, name=person.supervisor.name,
                                     job_code=supervisor_job)
    profile = StaffProfile(job_code=job_code, title=job.title, department=job.department,
                           reports_to=supervisor)
    if simulation_time is None:
        return profile
    schedule_code = StaffScheduleName(person.staff_schedule_code)
    break_windows = run_schedule.staff_breaks if run_schedule is not None else None
    schedule, duty_state, remaining_shift_seconds = staff_duty_context(
        schedule_code, simulation_time, break_windows,
    )
    return profile.model_copy(update={"schedule_code": schedule_code, "shift_code": schedule.shift,
                                      "duty_state": duty_state,
                                      "remaining_shift_seconds": remaining_shift_seconds,
                                      "break_start_seconds": schedule.break_start_seconds,
                                      "break_end_seconds": schedule.break_end_seconds})


def _staff_profile_payload(person):
    profile = _staff_profile(person, simulation_time=None)
    if profile is None:
        return None
    return profile.model_dump(mode="json")


def _staff_schedule_projection(person, simulation_time, run=None):
    """Operator-only current rota state and the next scheduled break window."""
    if person.role != Person.Role.STAFF:
        return None
    schedule_code = StaffScheduleName(person.staff_schedule_code)
    run_schedule = run_schedule_for(run) if run is not None else None
    schedule, duty_state, remaining_shift_seconds = staff_duty_context(
        schedule_code, simulation_time,
        run_schedule.staff_breaks if run_schedule is not None else None,
    )
    shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
    day_start = simulation_time - simulation_time % SECONDS_PER_DAY
    clock_time = simulation_time % SECONDS_PER_DAY
    break_is_open = schedule.break_start_seconds <= clock_time < schedule.break_end_seconds
    break_day_start = (day_start if break_is_open or clock_time < schedule.break_start_seconds
                       else day_start + SECONDS_PER_DAY)
    return {
        "shift_code": schedule.shift.value,
        "shift_label": shift.label,
        "duty_state": duty_state.value,
        "remaining_shift_seconds": remaining_shift_seconds,
        "break_available": break_is_open,
        "next_break_start": break_day_start + schedule.break_start_seconds,
        "next_break_end": break_day_start + schedule.break_end_seconds,
    }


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


def _water_source_contexts_for_people(run, people, locations, graph, as_of):
    """Find each owner's completed local drink experiences and reachable offered sources."""
    contexts = {person.code: [] for person in people}
    if not people:
        return contexts
    people_by_id = {person.pk: person for person in people}
    locations_by_code = {location.code: location for location in locations}
    evidence_rows = list(Evidence.objects.filter(
        run=run, owner_id__in=people_by_id, learned_at__lte=as_of,
        subject_kind=EvidenceSubjectKind.EVENT.value,
        predicate=EvidencePredicate.ACTIVITY_OUTCOME.value,
        kind=EvidenceKind.EXPERIENCED.value,
        value__activity_code=ActivityName.DRINK_WATER.value,
        value__outcome=ActivityExperienceOutcome.COMPLETED.value,
        event__kind=ActivityEventName.COMPLETED.value,
    ).select_related("owner", "event").order_by("owner_id", "event__sequence", "id"))
    activity_ids = set()
    for evidence in evidence_rows:
        try:
            activity_ids.add(int(evidence.subject_code))
        except (TypeError, ValueError):
            continue
    activities = {
        activity.pk: activity for activity in Activity.objects.filter(
            run=run, pk__in=activity_ids, person_id__in=people_by_id,
            activity_code=ActivityName.DRINK_WATER.value,
            status=Activity.Status.COMPLETE,
        ).select_related("person", "target")
    }
    latest_by_owner_source = {}
    for evidence in evidence_rows:
        activity = activities.get(int(evidence.subject_code)) if evidence.subject_code.isdigit() else None
        owner = people_by_id.get(evidence.owner_id)
        if (activity is None or owner is None or evidence.event is None
                or evidence.event.run_id != run.pk or owner.run_id != run.pk
                or owner.code not in evidence.event.actors
                or evidence.event.simulation_time != evidence.learned_at
                or evidence.event.payload.get("activity_id") not in (activity.pk, str(activity.pk))
                or evidence.event.payload.get("activity_code") != ActivityName.DRINK_WATER.value
                or activity.person_id != owner.pk
                or activity.completed_at != evidence.learned_at
                or activity.target.run_id != run.pk
                or evidence.value.get("target_location_code") != activity.target.code
                or ActivityName.DRINK_WATER.value not in activity.target.activities):
            continue
        key = (owner.pk, activity.target.code)
        previous = latest_by_owner_source.get(key)
        if previous is None or (evidence.event.sequence, evidence.pk) > (
                previous.event.sequence, previous.pk):
            latest_by_owner_source[key] = evidence
    for (owner_id, source_code), evidence in latest_by_owner_source.items():
        owner = people_by_id[owner_id]
        source = locations_by_code.get(source_code)
        if source is None:
            continue
        route = route_between(graph, owner.location.code, source_code)
        if not route:
            continue
        current_code = owner.location.code
        typed_route = []
        for leg in route:
            typed_route.append({
                "origin_location_id": current_code,
                "destination_location_id": leg["to"],
                "travel_seconds": leg["seconds"],
            })
            current_code = leg["to"]
        contexts[owner.code].append({
            "location_id": source_code,
            "evidence_id": evidence.pk,
            "event_sequence": evidence.event.sequence,
            "route": typed_route,
        })
    for owner_contexts in contexts.values():
        owner_contexts.sort(key=lambda item: item["location_id"])
    return contexts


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


def _notice_observations_for_people(run, people, as_of):
    """Project bounded owner-only notice text after a persisted physical trigger."""
    person_by_id = {person.pk: person for person in people}
    known_board_ids = {item.value for item in NoticeBoardId}
    projected = {person.code: [] for person in people}
    older = {person.code: False for person in people}
    active_ids = set(person_by_id)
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
            predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            learned_at__lte=as_of,
        ).annotate(owner_rank=Window(
            expression=RowNumber(), partition_by=[F("owner_id")],
            order_by=[F("event__sequence").desc(nulls_last=True), F("id").desc()],
        )).filter(owner_rank__lte=30).select_related("owner", "event", "event__location")
            .order_by("owner_id", F("event__sequence").desc(nulls_last=True), "-id"))
        if not page:
            break
        post_ids = set()
        trigger_sequences = set()
        rows_by_owner = {}
        for evidence in page:
            rows_by_owner.setdefault(evidence.owner_id, []).append(evidence)
            cursors[evidence.owner_id] = (
                evidence.event.sequence if evidence.event_id else None, evidence.pk,
            )
            event = evidence.event
            if event is not None:
                if type(event.payload.get("post_id")) is int:
                    post_ids.add(event.payload["post_id"])
                if type(event.payload.get("trigger_event_sequence")) is int:
                    trigger_sequences.add(event.payload["trigger_event_sequence"])
        posts = {post.pk: post for post in NoticeBoardPost.objects.filter(
            run=run, pk__in=post_ids,
        ).select_related("posted_event", "source_report_event")}
        triggers = {event.sequence: event for event in WorldEvent.objects.filter(
            run=run, sequence__in=trigger_sequences,
        ).select_related("location")}
        for evidence in page:
            owner = person_by_id[evidence.owner_id]
            event = evidence.event
            value = evidence.value if isinstance(evidence.value, dict) else {}
            payload = event.payload if event is not None else {}
            post = posts.get(payload.get("post_id"))
            trigger_sequence = payload.get("trigger_event_sequence")
            trigger = triggers.get(trigger_sequence)
            trigger_kind = payload.get("trigger_kind")
            try:
                subject_post_id = int(evidence.subject_code)
            except (TypeError, ValueError):
                continue
            valid_trigger = False
            trigger_key = None
            if trigger is not None and type(trigger_sequence) is int and post is not None:
                if (trigger_kind == "restaurant_passage_attempt"
                        and trigger.kind == NoticeEventName.PASSAGE_ATTEMPTED.value
                        and {trigger.payload.get("from_location_code"),
                             trigger.payload.get("to_location_code")} == {"corridor-f0", "restaurant"}
                        and isinstance(trigger.payload.get("attempt_key"), str)
                        and trigger.payload["attempt_key"]):
                    valid_trigger = True
                    trigger_key = trigger.payload["attempt_key"]
                elif (trigger_kind == "reception_presence"
                      and ((trigger.kind == "person_arrived" and trigger.location is not None
                            and trigger.location.code == "reception")
                           or (trigger.kind == NoticeEventName.BOARD_POSTED.value
                               and trigger.location is not None and trigger.location.code == "reception"))):
                    valid_trigger = True
                    trigger_key = (f"activity:{trigger.payload.get('activity_id')}"
                                   if trigger.kind == "person_arrived" else f"post:{post.pk}")
                elif (trigger_kind == "staff-room_presence"
                      and _notice_audience_allows_owner(owner, NoticeAudience.STAFF.value)
                      and ((trigger.kind == "person_arrived" and trigger.location is not None
                            and trigger.location.code == "staff-room")
                           or (trigger.kind == NoticeEventName.BOARD_POSTED.value
                               and trigger.location is not None and trigger.location.code == "staff-room"))):
                    valid_trigger = True
                    trigger_key = (f"activity:{trigger.payload.get('activity_id')}"
                                   if trigger.kind == "person_arrived" else f"post:{post.pk}")
                elif (trigger_kind == "explicit_guest_read"
                      and owner.role == Person.Role.GUEST
                      and trigger.kind == NoticeEventName.READ.value
                      and trigger.payload.get("reader_code") == owner.code
                      and trigger.payload.get("board_id") == NOTICE_BOARD_ID
                      and post is not None
                      and trigger.payload.get("notice_event_sequence") == post.posted_event.sequence
                      and post.board_id == NoticeBoardId.RECEPTION.value
                      and post.audience == NoticeAudience.PUBLIC.value):
                    valid_trigger = True
                    trigger_key = f"activity:{trigger.payload.get('activity_id')}"
            if (evidence.owner_id != owner.pk or evidence.run_id != run.pk
                    or evidence.kind != EvidenceKind.OBSERVED.value
                    or evidence.source != "noticeboard_physical_observation"
                    or evidence.subject_kind != EvidenceSubjectKind.EVENT.value
                    or event is None or trigger is None or type(trigger_sequence) is not int
                    or event.run_id != run.pk
                    or event.kind != NoticeEventName.OBSERVED.value or owner.code not in event.actors
                    or event.simulation_time > as_of or evidence.effective_at > as_of
                    or post is None or post.run_id != run.pk
                    or post.board_id not in known_board_ids
                    or post.audience != NOTICE_BOARD_DEFINITIONS[NoticeBoardId(post.board_id)]["audience"].value
                    or post.pk != subject_post_id
                    or payload.get("board_id") != post.board_id
                    or payload.get("posted_event_sequence") != post.posted_event.sequence
                    or post.posted_event.sequence > trigger_sequence
                    or payload.get("trigger_event_sequence") != event.causal_event_sequence
                    or payload.get("semantic_operation_key") !=
                    f"notice-observation:{owner.pk}:{post.pk}:{trigger_kind}:{trigger_key}"
                    or payload.get("trigger_key") != trigger_key
                    or trigger_key is None
                    or not valid_trigger
                    or (trigger.kind != NoticeEventName.BOARD_POSTED.value
                        and owner.code not in trigger.actors)
                    or not _notice_audience_allows_owner(owner, post.audience)
                    or value.get("board_id") != post.board_id
                    or value.get("audience") != post.audience
                    or value.get("posted_event_sequence") != post.posted_event.sequence
                    or value.get("trigger_event_sequence") != trigger_sequence):
                continue
            item = NoticeObservation(
                board_id=post.board_id, audience=post.audience, text=post.text,
                observation_kind=trigger_kind,
                posted_event_sequence=post.posted_event.sequence,
                observed_event_sequence=event.sequence,
                trigger_event_sequence=trigger.sequence,
                observed_at=event.simulation_time,
            )
            owner_rows = projected[owner.code]
            if len(owner_rows) < 30:
                owner_rows.append((event.sequence, evidence.pk, item))
            else:
                older[owner.code] = True
                active_ids.discard(owner.pk)
        for owner_id in tuple(active_ids):
            if len(rows_by_owner.get(owner_id, ())) < 30:
                active_ids.discard(owner_id)
    return {
        person.code: NoticeObservationProjection(
            items=[row[2] for row in sorted(projected[person.code], reverse=True)],
            has_older_observations=older[person.code],
        ) for person in people
    }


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


ACTIVITY_EXPERIENCE_OUTCOME_BY_EVENT = {
    ActivityEventName.COMPLETED.value: ActivityExperienceOutcome.COMPLETED,
    ActivityEventName.FAILED.value: ActivityExperienceOutcome.FAILED,
    ActivityEventName.INTERRUPTED.value: ActivityExperienceOutcome.INTERRUPTED,
    MealServiceEventName.SEAT_WAIT_EXPIRED.value: ActivityExperienceOutcome.INTERRUPTED,
    StaffWorkEventName.COMPLETED.value: ActivityExperienceOutcome.COMPLETED,
}


def _record_activity_experiences(*, run, events, activities_by_id, people_by_id):
    """Append one owner-only, source-linked fact for each terminal activity event."""
    pending = {}
    for event in events:
        outcome = ACTIVITY_EXPERIENCE_OUTCOME_BY_EVENT[event.kind]
        activity_id = str(event.payload.get("activity_id", ""))
        activity = activities_by_id.get(activity_id)
        if activity is None:
            raise ValueError("A terminal activity event must reference a persisted activity")
        owner = people_by_id.get(activity.person_id)
        if owner is None or owner.run_id != run.pk or owner.code not in event.actors:
            raise ValueError("A terminal activity event must identify its activity owner")
        activity_code = (event.payload.get("activity_code") or event.payload.get("task_code")
                         or activity.activity_code
                         or (activity.staff_task.template_code if activity.staff_task_id else None)
                         or (activity.kind if activity.kind == ActivityKindName.RECEPTION_INQUIRY.value
                             else None))
        if not activity_code:
            raise ValueError("A terminal activity event must identify the activity its owner experienced")
        value = {
            "activity_code": activity_code,
            "outcome": outcome.value,
            "target_location_code": activity.target.code,
        }
        if event.payload.get("reason_code"):
            value["reason_code"] = event.payload["reason_code"]
        if event.kind == MealServiceEventName.SEAT_WAIT_EXPIRED.value:
            requested_at = event.payload.get("requested_at")
            if requested_at is None or requested_at > event.simulation_time:
                raise ValueError("A seat-wait expiry must record its request time")
            value["wait_duration_seconds"] = event.simulation_time - requested_at
            service_window_code = event.payload.get("service_window_code")
            if service_window_code:
                value["service_window_code"] = service_window_code
        identity = (event.pk, owner.pk, EvidenceSubjectKind.EVENT.value,
                    str(activity.pk), EvidencePredicate.ACTIVITY_OUTCOME.value)
        expected = {
            "run": run,
            "owner": owner,
            "subject_kind": EvidenceSubjectKind.EVENT.value,
            "subject_code": str(activity.pk),
            "predicate": EvidencePredicate.ACTIVITY_OUTCOME.value,
            "value": value,
            "kind": EvidenceKind.EXPERIENCED.value,
            "source": event.kind,
            "learned_at": event.simulation_time,
            "effective_at": event.simulation_time,
            "event": event,
        }
        prior = pending.get(identity)
        if prior is not None:
            if any(prior[field] != expected[field] for field in
                   ("value", "kind", "source", "learned_at", "effective_at")):
                raise ValueError("Conflicting experiences were derived from one source event")
            continue
        pending[identity] = expected

    if not pending:
        return
    existing_by_identity = {
        (item.event_id, item.owner_id, item.subject_kind, item.subject_code, item.predicate): item
        for item in Evidence.objects.filter(event_id__in={key[0] for key in pending})
    }
    to_create = []
    for identity, expected in pending.items():
        existing = existing_by_identity.get(identity)
        if existing is None:
            to_create.append(Evidence(**expected))
            continue
        if any(getattr(existing, field) != expected[field] for field in
               ("value", "kind", "source", "learned_at", "effective_at")):
            raise ValueError("Conflicting personal experience already exists for its source event")
    if to_create:
        Evidence.objects.bulk_create(to_create)


def _interrupt_for_decision(*, run, person, request, context, sequence):
    activity = Activity.objects.select_for_update().select_related("target").filter(
        run=run, person=person, pk=context.activity_id, open_token=person.code,
        status__in=OPEN_ACTIVITY_STATUSES,
    ).first()
    if (activity is None or activity.activity_code != context.activity_code.value
            or activity.status != context.status.value or activity.stage != context.stage.value
            or activity.remaining_seconds != context.remaining_seconds
            or activity.wait_reason != (context.wait_reason.value if context.wait_reason else "")
            or not activity_is_interruptible(activity.activity_code, activity.status,
                                              activity.wait_reason)):
        raise DecisionError("stale_activity", "The activity selected for interruption has changed")
    activity.status = Activity.Status.INTERRUPTED
    activity.interrupted_at = run.simulation_time
    activity.due_at = run.simulation_time
    activity.open_token = None
    activity.resource_requested_at = None
    activity.save(update_fields=["status", "interrupted_at", "due_at", "open_token",
                                 "resource_requested_at"])
    event = WorldEvent.objects.create(
        run=run, person=person, activity_pk=activity.pk,
        sequence=sequence, simulation_time=run.simulation_time,
        kind=ActivityEventName.INTERRUPTED.value, actors=[person.code], location=person.location,
        causal_decision=request,
        payload={"activity_id": str(activity.pk), "activity_code": activity.activity_code,
                 "reason_code": ActivityInterruptionReasonName.DECISION_SELECTED_OTHER_ACTIVITY.value,
                 "remaining_seconds": activity.remaining_seconds},
    )
    _record_activity_experiences(
        run=run, events=[event], activities_by_id={str(activity.pk): activity},
        people_by_id={person.pk: person},
    )
    return event


def _interrupt_sleep_for_direct_offer(*, run, recipient, offer_event, sequence):
    """Wake only the named offer recipient from sleep in their allocated room."""
    if (recipient.run_id != run.pk or recipient.role != Person.Role.STAFF
            or offer_event.run_id != run.pk
            or offer_event.kind != StaffWorkEventName.OFFER_CREATED.value
            or recipient.code not in (offer_event.actors or ())):
        raise DecisionError("invalid_direct_offer_wake_source",
                            "A direct-offer wake must reference its same-run recipient offer")
    if not StaffRoomAllocation.objects.filter(
            run=run, person=recipient, room_id=recipient.location_id).exists():
        return None
    activity = Activity.objects.select_for_update().filter(
        run=run, person=recipient, activity_code=ActivityName.SLEEP.value,
        status=Activity.Status.RUNNING, open_token=recipient.code,
    ).first()
    if activity is None:
        return None
    activity.status = Activity.Status.INTERRUPTED
    activity.interrupted_at = run.simulation_time
    activity.due_at = run.simulation_time
    activity.open_token = None
    activity.resource_requested_at = None
    activity.save(update_fields=["status", "interrupted_at", "due_at", "open_token",
                                 "resource_requested_at"])
    return WorldEvent.objects.create(
        run=run, person=recipient, activity_pk=activity.pk,
        sequence=sequence, simulation_time=run.simulation_time,
        kind=ActivityEventName.INTERRUPTED.value, actors=[recipient.code],
        location=recipient.location, causal_event_sequence=offer_event.sequence,
        payload={"activity_id": str(activity.pk), "activity_code": ActivityName.SLEEP.value,
                 "reason_code": ActivityInterruptionReasonName.DIRECT_SUPERVISOR_OFFER.value,
                 "remaining_seconds": activity.remaining_seconds},
    )


def _record_room_visit_experience(*, event, owner, visit, predicate, value):
    """Append one participant-scoped room-visit fact from its delivered event."""
    if event.run_id != visit.run_id or owner.run_id != visit.run_id:
        raise ValueError("Room-visit evidence must remain within one run")
    if owner.code not in event.actors:
        raise ValueError("A room-visit evidence owner must be an event participant")
    expected = {
        "run_id": visit.run_id,
        "owner_id": owner.pk,
        "subject_kind": EvidenceSubjectKind.EVENT.value,
        "subject_code": visit.code,
        "predicate": predicate.value,
        "value": value,
        "kind": EvidenceKind.EXPERIENCED.value,
        "source": event.kind,
        "learned_at": event.simulation_time,
        "effective_at": event.simulation_time,
        "event": event,
    }
    identity = {
        "event": event,
        "owner": owner,
        "subject_kind": expected["subject_kind"],
        "subject_code": expected["subject_code"],
        "predicate": expected["predicate"],
    }
    existing = Evidence.objects.filter(**identity).first()
    if existing is not None:
        if any(getattr(existing, field) != expected[field] for field in
               ("value", "kind", "source", "learned_at", "effective_at")):
            raise ValueError("Conflicting room-visit experience already exists for its source event")
        return existing
    return Evidence.objects.create(**expected)


@transaction.atomic
def record_corrective_evidence(*, run, owner, event, corrects, value, kind, source,
                               learned_at, effective_at):
    """Append a correction while preserving the prior evidence record."""
    if owner.run_id != run.pk or event.run_id != run.pk or corrects.run_id != run.pk:
        raise ValueError("Evidence corrections must remain inside one run")
    if corrects.owner_id != owner.pk:
        raise ValueError("Evidence corrections must remain inside one person's knowledge")
    if (corrects.subject_kind != EvidenceSubjectKind.WORLD.value
            or corrects.predicate != ClaimPredicate.STATUS.value):
        raise ValueError("This simulation only supports corrections to declared world status claims")
    if event.simulation_time != learned_at:
        raise ValueError("Corrective evidence must be learned when its source event occurs")
    return Evidence.objects.create(
        run=run, owner=owner, event=event, corrects=corrects,
        subject_kind=corrects.subject_kind, subject_code=corrects.subject_code,
        predicate=corrects.predicate, value=value, kind=kind, source=source,
        learned_at=learned_at, effective_at=effective_at,
    )


def _adjacency(run):
    graph = {}
    for origin_code, destination_code, seconds in Connection.objects.filter(run=run).values_list(
            "origin__code", "destination__code", "travel_seconds"):
        graph.setdefault(origin_code, []).append((destination_code, seconds))
    return graph


def _location_state(location):
    return {"id": location.code, "name": location.name, "floor": location.floor,
            "x": float(location.x), "y": float(location.y),
            "activities": location.activities, "capacities": location.capacities,
            "occupant_capacity": location.occupant_capacity,
            "access_roles": location.access_roles or [Person.Role.GUEST, Person.Role.STAFF],
            "known_to_roles": location.known_to_roles,
            "party_code": location.party_code or None, "setting": location.setting,
            "designated_staff_bedroom": location.designated_staff_bedroom,
            "sleeping_capacity": location.sleeping_capacity}


def _scenario_event_schedule(run):
    if run.scenario == INJECTED_RECEPTION_INQUIRY_SCENARIO:
        persisted = run.events.filter(
            kind=ScenarioEventName.RECEPTION_INQUIRY_PROMPT.value,
        ).order_by("sequence").first()
        if persisted is not None:
            return [], None
        if run.simulation_time > INJECTED_RECEPTION_INQUIRY_AT:
            raise DecisionError("missing_scenario_event",
                                "The injected reception scenario passed its inquiry time without recording it")
        return [{
            "time": INJECTED_RECEPTION_INQUIRY_AT,
            "kind": ScenarioEventName.RECEPTION_INQUIRY_PROMPT.value,
            "actor_ids": ["guest-001"], "location_id": None,
            "causal_event_sequence": None,
            "payload": {
                "requester_code": "guest-001", "question_code": "road_status",
                "reason": "You were told the road report may have changed and want the latest update.",
                "source": "scenario_injection",
            },
        }], None
    if run.scenario == INJECTED_LOCKED_RECEPTION_DOOR_SCENARIO:
        door_id = "connection-door:lobby:reception"
        persisted = list(run.events.filter(
            kind__in=(ScenarioEventName.CONNECTION_DOOR_SECURED.value,
                      ScenarioEventName.CONNECTION_DOOR_REOPENED.value),
            payload__door_id=door_id,
        ).order_by("simulation_time", "sequence"))
        secured = any(event.kind == ScenarioEventName.CONNECTION_DOOR_SECURED.value
                      for event in persisted)
        reopened = any(event.kind == ScenarioEventName.CONNECTION_DOOR_REOPENED.value
                       for event in persisted)
        scheduled = []
        for time_at, kind, action in (
            (INJECTED_RECEPTION_DOOR_SECURED_AT,
             ScenarioEventName.CONNECTION_DOOR_SECURED.value, "secured"),
            (INJECTED_RECEPTION_DOOR_REOPENED_AT,
             ScenarioEventName.CONNECTION_DOOR_REOPENED.value, "reopened"),
        ):
            exists = secured if action == "secured" else reopened
            if exists:
                continue
            if run.simulation_time > time_at:
                raise DecisionError("missing_scenario_event",
                                    f"The scenario passed its reception door {action} event")
            scheduled.append({
                "time": time_at, "kind": kind, "actor_ids": [], "location_id": "lobby",
                "causal_event_sequence": None,
                "payload": {
                    "source": "scenario_injection",
                    "event_key": f"scenario:connection-door:lobby:reception:{action}:{time_at}",
                    "door_id": door_id, "origin_code": "lobby", "destination_code": "reception",
                },
            })
        return scheduled, None
    if run.scenario == INJECTED_LOCKED_RESTAURANT_ENTRANCE_SCENARIO:
        persisted = list(run.events.filter(kind__in=(
            ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
            ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value,
        )).order_by("simulation_time", "sequence"))
        secured = any(event.kind == ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value
                      for event in persisted)
        reopened = any(event.kind == ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value
                       for event in persisted)
        scheduled = []
        for time_at, kind, action in (
            (INJECTED_RESTAURANT_ENTRANCE_SECURED_AT,
             ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value, "secured"),
            (INJECTED_RESTAURANT_ENTRANCE_REOPENED_AT,
             ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value, "reopened"),
        ):
            exists = secured if action == "secured" else reopened
            if exists:
                continue
            if run.simulation_time > time_at:
                raise DecisionError("missing_scenario_event",
                                    f"The scenario passed its restaurant entrance {action} event")
            scheduled.append({
                "time": time_at, "kind": kind, "actor_ids": [],
                "location_id": "restaurant", "causal_event_sequence": None,
                "payload": {
                    "source": "scenario_injection",
                    "event_key": f"scenario:restaurant-entrance:{action}:{time_at}",
                    "door_id": "restaurant-entrance:corridor-f0:restaurant",
                    "origin_code": "corridor-f0", "destination_code": "restaurant",
                },
            })
        return scheduled, None
    if run.scenario != INJECTED_BREAKFAST_REPORT_SCENARIO:
        return [], None

    persisted = list(run.events.filter(kind__in=(
        ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
        ScenarioEventName.RESTAURANT_MEAL_SERVICE_REOPENED.value,
        ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
    )).order_by("simulation_time", "sequence"))
    closed_at = None
    closed_event = None
    active_outage_at = None
    report_exists = False
    for event in persisted:
        if event.kind == ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value:
            closed_at = event.simulation_time
            closed_event = event
            active_outage_at = event.simulation_time
        elif event.kind == ScenarioEventName.RESTAURANT_MEAL_SERVICE_REOPENED.value:
            active_outage_at = None
        elif event.kind == ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value:
            report_exists = True

    scheduled = []
    if closed_event is None:
        if run.simulation_time > INJECTED_BREAKFAST_STOCKOUT_AT:
            raise DecisionError("missing_scenario_event",
                                "The injected breakfast scenario passed its outage time without recording it")
        closed_at = INJECTED_BREAKFAST_STOCKOUT_AT
        scheduled.append({
            "time": INJECTED_BREAKFAST_STOCKOUT_AT,
            "kind": ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
            "actor_ids": [], "location_id": "restaurant", "causal_event_sequence": None,
            "payload": {"service_code": "restaurant_guest_meals", "effective_at": closed_at,
                        "source": "scenario_injection"},
        })
    if closed_event is not None and not report_exists:
        if run.simulation_time > INJECTED_BREAKFAST_REPORT_AT:
            raise DecisionError("missing_scenario_event",
                                "The injected breakfast scenario passed its report time without recording it")
        scheduled.append({
            "time": INJECTED_BREAKFAST_REPORT_AT,
            "kind": ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
            "actor_ids": ["staff-head-chef", "staff-manager"],
            "location_id": "manager-office",
            "causal_event_sequence": closed_event.sequence,
            "payload": {
                "reporter_code": "staff-head-chef", "recipient_code": "staff-manager",
                "source": "head_chef_report", "reported_at": INJECTED_BREAKFAST_REPORT_AT,
                "effective_at": closed_at,
                "claims": {
                    "restaurant_meal_service_unavailable": True,
                    "head_chef_reported_food_shortage": True,
                    "reopening_time_unknown": True,
                },
            },
        })
    return scheduled, active_outage_at


def _latest_restaurant_entrance_lock_sequence(run):
    event = run.events.filter(kind__in=(
        ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
        ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value,
    )).order_by("-sequence").first()
    if (event is None or event.kind != ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value
            or event.payload.get("door_id") != "restaurant-entrance:corridor-f0:restaurant"):
        return None
    return event.sequence


def _connection_door_identity(origin_code, destination_code):
    if {origin_code, destination_code} == {"corridor-f0", "restaurant"}:
        return "restaurant-entrance:corridor-f0:restaurant"
    return f"connection-door:{min(origin_code, destination_code)}:{max(origin_code, destination_code)}"


def _connection_lock_source_map(run, door_ids):
    if not door_ids:
        return {}
    latest = {}
    for event in run.events.filter(
            kind__in=(ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                      ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value,
                      ScenarioEventName.CONNECTION_DOOR_SECURED.value,
                      ScenarioEventName.CONNECTION_DOOR_REOPENED.value),
            payload__door_id__in=door_ids).order_by("simulation_time", "sequence"):
        door_id = event.payload.get("door_id")
        if event.kind in (ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                          ScenarioEventName.CONNECTION_DOOR_SECURED.value):
            latest[door_id] = (event.sequence, event.payload.get("event_key"))
        else:
            latest.pop(door_id, None)
    return latest


def _connection_state_snapshot(run):
    edges = list(run.connections.select_related("origin", "destination").order_by("id"))
    door_ids = {
        _connection_door_identity(edge.origin.code, edge.destination.code)
        for edge in edges if edge.is_locked and edge.door
    }
    lock_sources = _connection_lock_source_map(run, door_ids)
    return [{
        "origin": edge.origin.code,
        "destination": edge.destination.code,
        "travel_seconds": edge.travel_seconds,
        "door": edge.door,
        "is_locked": edge.is_locked,
        "lock_source_sequence": lock_sources.get(
            _connection_door_identity(edge.origin.code, edge.destination.code), (None, None))[0],
        "lock_source_event_key": lock_sources.get(
            _connection_door_identity(edge.origin.code, edge.destination.code), (None, None))[1],
    } for edge in edges]


def _latest_restaurant_entrance_sign_event(run):
    return run.events.filter(kind__in=(
        NoticeEventName.RESTAURANT_ENTRANCE_SIGN_POSTED.value,
        NoticeEventName.RESTAURANT_ENTRANCE_SIGN_UPDATED.value,
    ), payload__board_id=NoticeBoardId.RESTAURANT_ENTRANCE.value,
       payload__audience=NoticeAudience.PUBLIC.value).order_by("-sequence").first()


def _latest_reception_notice_event(run):
    return run.events.filter(
        Q(kind=NoticeEventName.POSTED.value,
          payload__board_id=NOTICE_BOARD_ID, payload__audience="guests")
        | Q(kind=NoticeEventName.BOARD_POSTED.value,
            payload__board_id=NoticeBoardId.RECEPTION.value,
            payload__audience=NoticeAudience.PUBLIC.value)
    ).order_by("-sequence").first()


def _reception_notice_event(run, sequence):
    if type(sequence) is not int or sequence <= 0:
        return None
    event = run.events.filter(sequence=sequence).first()
    if event is None:
        return None
    is_legacy_post = (event.kind == NoticeEventName.POSTED.value
                      and event.payload.get("board_id") == NOTICE_BOARD_ID
                      and event.payload.get("audience") == "guests")
    is_typed_post = (event.kind == NoticeEventName.BOARD_POSTED.value
                     and event.payload.get("board_id") == NoticeBoardId.RECEPTION.value
                     and event.payload.get("audience") == NoticeAudience.PUBLIC.value)
    return event if is_legacy_post or is_typed_post else None


def _guest_notice_read_reason(run, person, latest_notice):
    if run.scenario != INJECTED_BREAKFAST_REPORT_SCENARIO or person.role != Person.Role.GUEST:
        return None
    latest_read = next((event for event in run.events.filter(kind=NoticeEventName.READ.value)
                        .order_by("-sequence")
                        if event.payload.get("reader_code") == person.code), None)
    expected_notice_sequence = latest_notice.sequence if latest_notice is not None else None
    if (latest_read is not None
            and latest_read.payload.get("notice_event_sequence") == expected_notice_sequence):
        return None
    has_current_status = Evidence.objects.filter(
        run=run, owner=person, subject_kind="world", subject_code="restaurant",
        predicate="restaurant_meal_service_status",
    ).exists()
    if not has_current_status:
        failed_service = any(
            isinstance(item.value, dict)
            and item.value.get("reason_code") == "meal_service_unavailable"
            for item in Evidence.objects.filter(
                run=run, owner=person, predicate=EvidencePredicate.ACTIVITY_OUTCOME.value,
            ).only("value")
        )
        if failed_service:
            return NoticeReadReasonName.SERVICE_CAUSE_OR_REOPENING_UNCERTAIN
        hunger_threshold = PRESSURE_DEFINITIONS[PressureName.HUNGER].offers_at
        if person.hunger >= hunger_threshold:
            return NoticeReadReasonName.BREAKFAST_STATUS_UNCERTAIN
    return None


def _party_meal_proposal_context(run, person, *, evidence_by_owner=None,
                                member_codes_by_party=None, existing_plan_keys=None):
    """Return only a next-window proposal supported by this owner's check-in evidence."""
    if (person.role != Person.Role.GUEST or not person.party_code
            or person.intention != "obtain_food"):
        return None
    if evidence_by_owner is None:
        records = Evidence.objects.filter(
            run=run, owner=person, subject_kind=EvidenceSubjectKind.WORLD.value,
            predicate__in=(EvidencePredicate.PARTY_ROSTER.value,
                           EvidencePredicate.MEAL_SERVICE_SCHEDULE.value),
            learned_at__lte=run.simulation_time,
        ).order_by("-learned_at", "-id")
        evidence = {}
        for record in records:
            key = (record.predicate, record.subject_code)
            evidence.setdefault(key, record)
    else:
        evidence = evidence_by_owner.get(person.pk, {})
    roster = evidence.get((EvidencePredicate.PARTY_ROSTER.value, person.party_code))
    schedule = evidence.get((EvidencePredicate.MEAL_SERVICE_SCHEDULE.value, "hotel"))
    if (roster is None or schedule is None
            or roster.source != "hotel_checkin_information"
            or schedule.source != "hotel_checkin_information"):
        return None
    member_codes = roster.value.get("member_codes") if isinstance(roster.value, dict) else None
    if (not isinstance(member_codes, list) or len(member_codes) not in (2, 3)
            or len(set(member_codes)) != len(member_codes) or person.code not in member_codes):
        return None
    if member_codes_by_party is None:
        actual_members = list(run.people.filter(
            role=Person.Role.GUEST, party_code=person.party_code, code__in=member_codes,
        ).order_by("code").values_list("code", flat=True))
    else:
        actual_members = [code for code in member_codes_by_party.get(person.party_code, [])
                          if code in member_codes]
    if sorted(member_codes) != actual_members:
        return None
    day_start = run.simulation_time - run.simulation_time % SECONDS_PER_DAY
    windows = []
    schedule_value = schedule.value if isinstance(schedule.value, dict) else {}
    resolved_schedule = run_schedule_for(run)
    for window_name, interval in resolved_schedule.meal_windows.items():
        if window_name == MealWindowName.STAFF_BREAK:
            continue
        published = schedule_value.get(window_name.value)
        if (not isinstance(published, dict)
                or published.get("opens_at_seconds") != interval.start_seconds
                or published.get("closes_at_seconds") != interval.end_seconds):
            continue
        opening_at = day_start + interval.start_seconds
        if opening_at <= run.simulation_time:
            opening_at += SECONDS_PER_DAY
        windows.append((opening_at, window_name))
    if not windows:
        return None
    opening_at, window_name = min(windows)
    plan_key = (person.party_code, window_name.value, opening_at)
    if (plan_key in existing_plan_keys if existing_plan_keys is not None else
            PartyMealPlan.objects.filter(
                run=run, party_code=person.party_code, service_window=window_name.value,
                opening_at=opening_at,
            ).exists()):
        return None
    return {"service_window": window_name, "opening_at": opening_at,
            "invitee_ids": [code for code in sorted(member_codes) if code != person.code],
            "roster_evidence_id": roster.pk, "schedule_evidence_id": schedule.pk}


def _reachable_locations(person, locations, graph):
    return [location for location in locations
            if route_between(graph, person.location.code, location.code) is not None]


@transaction.atomic
@transaction.atomic
def create_run(*, person_count=12, guest_count=None, seed=None, provider=None,
               meal_slot_capacity=DEFAULT_MEAL_SLOT_CAPACITY,
               meal_preparation_seconds=DEFAULT_MEAL_PREPARATION_SECONDS,
               guest_room_cleaning_seconds=600,
               reception_service_capacity=DEFAULT_RECEPTION_SERVICE_CAPACITY,
               restaurant_table_capacities=DEFAULT_RESTAURANT_TABLE_CAPACITIES,
               scenario=STORM_HOTEL_SCENARIO, schedule=None, observation_end_seconds=None,
               staff_room_offer_response_seconds=DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS,
               staff_room_count=None, staff_room_time_sharing_enabled=False, staff_roster=None):
    run = create_storm_hotel_run(person_count=person_count, guest_count=guest_count,
                                 seed=seed, provider=provider,
                                 meal_slot_capacity=meal_slot_capacity,
                                 meal_preparation_seconds=meal_preparation_seconds,
                                 guest_room_cleaning_seconds=guest_room_cleaning_seconds,
                                 reception_service_capacity=reception_service_capacity,
                                 restaurant_table_capacities=restaurant_table_capacities,
                                  scenario=scenario, schedule=schedule,
                                  observation_end_seconds=observation_end_seconds,
                                  staff_room_offer_response_seconds=staff_room_offer_response_seconds,
                                  staff_room_count=staff_room_count,
                                   staff_room_time_sharing_enabled=staff_room_time_sharing_enabled,
                                   staff_roster=staff_roster)
    if observation_end_seconds is not None:
        _record_observation_window_started(run, LIVE_START, observation_end_seconds)
    freeze_decisions(run)
    run.provider_attempt_contract_version = 1
    run.save(update_fields=["provider_attempt_contract_version"])
    return run


def _advance_person_history_watermark(run):
    """Advance the source-event coverage cursor inside the caller's transaction."""
    if run.history_contract_version != 1:
        return
    run.history_coverage_from = run.history_coverage_from or run.simulation_time
    run.history_coverage_through = run.simulation_time
    run.history_coverage_through_sequence = run.events.filter(
        simulation_time=run.simulation_time,
    ).aggregate(value=Max("sequence"))["value"] or 0
    run.save(update_fields=["history_coverage_from", "history_coverage_through",
                            "history_coverage_through_sequence"])


def _next_event_sequence(run):
    return (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1


def _record_observation_window_started(run, start_seconds, end_seconds, deferred_thresholds=None):
    WorldEvent.objects.create(
        run=run, sequence=_next_event_sequence(run), simulation_time=start_seconds,
        kind="observation_window_started", actors=[], location=None,
        payload={"interval_start_seconds": start_seconds, "interval_end_seconds": end_seconds,
                 "deferred_thresholds": deferred_thresholds or []},
    )


@transaction.atomic
def continue_run(run, *, observation_end_seconds=_UNSET, runtime_owner_id=None,
                 fencing_generation=None, command_id=None):
    """Resume a paused run, explicitly opening another observation interval when needed."""
    current_run = Run.objects.select_for_update().get(pk=run.pk)
    _require_provider_attempt_owner(
        current_run, runtime_owner_id, fencing_generation, operation="continuation",
    )
    if runtime_owner_id is not None:
        from world.run_runtime_commands import assert_run_lease_locked
        assert_run_lease_locked(run.pk, runtime_owner_id, fencing_generation)
    if current_run.status != Run.Status.PAUSED:
        raise DecisionError("run_not_paused", "Pause the run before continuing it")
    cap = current_run.observation_end_seconds
    ended = cap is not None and current_run.simulation_time >= cap
    if ended and observation_end_seconds is _UNSET:
        raise DecisionError("observation_window_ended",
                            "Choose a later observation end or explicitly continue without an end")
    if not ended and observation_end_seconds is not _UNSET:
        if cap is not None and observation_end_seconds != cap:
            raise DecisionError("observation_window_active",
                                "An observation end can change only after its boundary is reached")
        if cap is None and observation_end_seconds is not None:
            if type(observation_end_seconds) is not int or observation_end_seconds <= current_run.simulation_time:
                raise ValueError("observation_end_seconds must be null or a later integer simulation time")
            current_run.observation_end_seconds = observation_end_seconds
            current_run.observation_boundary_pending_at = None
            current_run.save(update_fields=["observation_end_seconds", "observation_boundary_pending_at"])
            _record_observation_window_started(
                current_run, current_run.simulation_time, observation_end_seconds,
            )
    if ended:
        if observation_end_seconds is not None and (
                type(observation_end_seconds) is not int
                or observation_end_seconds <= current_run.simulation_time):
            raise ValueError("observation_end_seconds must be null or a later integer simulation time")
        previous_end_event = current_run.events.filter(
            kind="observation_window_ended", simulation_time=current_run.simulation_time,
        ).order_by("-sequence").first()
        deferred_thresholds = (previous_end_event.payload.get("deferred_thresholds", [])
                               if previous_end_event is not None else [])
        current_run.observation_end_seconds = observation_end_seconds
        current_run.observation_boundary_pending_at = current_run.simulation_time
        _record_observation_window_started(
            current_run, current_run.simulation_time, observation_end_seconds,
            deferred_thresholds=deferred_thresholds,
        )
        current_run.save(update_fields=["observation_end_seconds", "observation_boundary_pending_at"])
    current_run.status = Run.Status.RUNNING
    current_run.save(update_fields=["status"])
    if command_id is not None:
        from world.run_runtime_commands import complete_run_command_locked
        complete_run_command_locked(
            current_run, command_id, runtime_owner_id, fencing_generation,
            {"id": current_run.pk, "status": current_run.status,
             "simulation_time": current_run.simulation_time,
             "observation_end_seconds": current_run.observation_end_seconds},
        )
    return current_run


@transaction.atomic
def create_room_visit_request(*, run, requester, task, activity, requested_at, arrival_event):
    """Persist one observed housekeeping knock and interrupt present guests' ordinary service activities."""
    run = Run.objects.select_for_update().get(pk=run.pk)
    requester = Person.objects.select_for_update().select_related("location").get(pk=requester.pk, run=run)
    task = StaffTask.objects.select_for_update().select_related("target", "owner").get(pk=task.pk, run=run)
    activity = Activity.objects.select_for_update().select_related("person", "origin", "target").get(
        pk=activity.pk, run=run,
    )
    if requester.role != Person.Role.STAFF or requester.job_code != StaffJobName.HOUSEKEEPER.value:
        raise ValueError("only a housekeeper can request a guest-room cleaning visit")
    if (task.template_code != StaffWorkName.GUEST_ROOM_CLEANING.value
            or task.status != StaffTask.Status.CLAIMED or task.owner_id != requester.pk):
        raise ValueError("a room visit request requires the requester's claimed cleaning task")
    if (activity.person_id != requester.pk or activity.staff_task_id != task.pk
            or activity.target_id != task.target_id
            or activity.status not in OPEN_ACTIVITY_STATUSES):
        raise ValueError("a room visit request must belong to the active task activity at its target")
    if (requested_at != run.simulation_time
            or activity.stage != ActivityStageName.ACCESS_CHECK.value
            or activity.status != Activity.Status.WAITING_ACCESS):
        raise ValueError("a room visit requires a current-time request after the housekeeper reaches the room")
    if not task.target.party_code:
        raise ValueError("a housekeeping visit target must be a generated guest room")
    if task.room_visit_requests.filter(active_task=task).exists():
        raise ValueError("this housekeeping task already has a pending room visit")

    if not _cleaning_window_open(requested_at):
        _record_cleaning_window_skip(
            run, requester=requester, task=task, activity=activity,
            causal_event=arrival_event,
        )
        return None

    occupants = list(Person.objects.select_for_update().filter(
        run=run, location=task.target, role=Person.Role.GUEST,
    ).order_by("code"))
    if not occupants:
        activity.status = Activity.Status.RUNNING
        activity.stage = ActivityStageName.SERVICE.value
        activity.remaining_seconds = activity.duration_seconds
        activity.due_at = requested_at + activity.duration_seconds
        activity.save(update_fields=["status", "stage", "remaining_seconds", "due_at"])
        WorldEvent.objects.create(
            run=run,
            person=requester, activity_pk=activity.pk,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=requested_at, kind=ActivityEventName.RESUMED.value,
            actors=[requester.code], location=task.target,
            causal_event_sequence=arrival_event.sequence, causal_decision=activity.causal_decision,
            payload={"activity_id": activity.pk, "from_status": Activity.Status.WAITING_ACCESS,
                     "to_status": Activity.Status.RUNNING,
                     "from_stage": ActivityStageName.ACCESS_CHECK.value,
                     "to_stage": ActivityStageName.SERVICE.value,
                     "from_wait_reason": "", "to_wait_reason": "",
                     "activity_code": activity.activity_code, "activity_kind": activity.kind},
        )
        WorldEvent.objects.create(
            run=run,
            person=requester, activity_pk=activity.pk,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=requested_at, kind=RoomVisitEventName.CLEANING_STARTED.value,
            actors=[requester.code], location=task.target,
            causal_event_sequence=arrival_event.sequence, causal_decision=activity.causal_decision,
            payload={"task_id": task.code, "activity_id": str(activity.pk),
                     "outcome": "room_empty_at_arrival"},
        )
        return None
    deadline_at = requested_at + ROOM_VISIT_RESPONSE_WINDOW_SECONDS
    visit_number = task.room_visit_requests.count() + 1
    visit_code = f"room-visit:{task.code}:{visit_number:03}"
    next_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
    event = WorldEvent.objects.create(
        run=run, sequence=next_sequence, simulation_time=requested_at,
        kind=RoomVisitEventName.REQUESTED.value,
        actors=sorted({requester.code, *(person.code for person in occupants)}),
        location=task.target,
        causal_event_sequence=arrival_event.sequence,
        causal_decision=activity.causal_decision,
        payload={"request_id": visit_code, "purpose": task.template_code,
                 "requested_at": requested_at, "deadline_at": deadline_at,
                 "task_id": task.code, "activity_id": str(activity.pk)},
    )
    visit = RoomVisitRequest.objects.create(
        run=run, code=visit_code, task=task, active_task=task, activity=activity, requester=requester,
        target=task.target, purpose=task.template_code, requested_at=requested_at,
        deadline_at=deadline_at, causal_event=event,
    )
    activity.due_at = deadline_at
    activity.save(update_fields=["due_at"])
    RoomVisitResponse.objects.bulk_create([
        RoomVisitResponse(request=visit, person=person)
        for person in occupants
    ])
    request_value = {"request_id": visit.code, "purpose": visit.purpose,
                     "target_location_code": visit.target.code,
                     "deadline_at": visit.deadline_at}
    for response in visit.responses.select_related("person").order_by("person_id"):
        _record_room_visit_experience(
            event=event, owner=response.person, visit=visit,
            predicate=EvidencePredicate.ROOM_VISIT_REQUEST, value=request_value,
        )
    _record_room_visit_experience(
        event=event, owner=requester, visit=visit,
        predicate=EvidencePredicate.ROOM_VISIT_REQUEST, value=request_value,
    )
    active_activities = list(Activity.objects.select_for_update().filter(
        run=run, person__in=occupants, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
        status__in=OPEN_ACTIVITY_STATUSES, stage=ActivityStageName.SERVICE.value,
        origin=task.target, target=task.target,
    ).select_related("causal_decision", "person").order_by("created_sequence", "id"))
    interruption_events = []
    for item in active_activities:
        item.remaining_seconds = max(0, item.due_at - requested_at)
        item.status = Activity.Status.INTERRUPTED
        item.interrupted_at = requested_at
        item.open_token = None
        interruption_events.append(WorldEvent(
            run=run, person=item.person, activity_pk=item.pk,
            sequence=next_sequence + len(interruption_events) + 1,
            simulation_time=requested_at, kind=ActivityEventName.INTERRUPTED.value,
            actors=[item.person.code], location=task.target,
            causal_event_sequence=event.sequence, causal_decision=item.causal_decision,
            payload={"activity_id": str(item.pk), "reason": RoomVisitEventName.REQUESTED.value,
                     "request_id": visit_code, "remaining_seconds": item.remaining_seconds},
        ))
    if active_activities:
        Activity.objects.bulk_update(active_activities,
                                     ["remaining_seconds", "status", "interrupted_at", "open_token"])
        WorldEvent.objects.bulk_create(interruption_events)
    run.revision += 1
    run.save(update_fields=["revision"])
    return visit


@transaction.atomic
def freeze_decisions(run, person_codes=None, break_only_person_codes=(),
                     allow_open_activity_person_codes=(), meal_seat_observations=None,
                     decision_phase_enabled=True, domain_catalog=None,
                     runtime_owner_id=None, fencing_generation=None, command_id=None):
    run = Run.objects.select_for_update().get(pk=run.pk)
    _require_provider_attempt_owner(
        run, runtime_owner_id, fencing_generation, operation="decision freezing",
    )
    if runtime_owner_id is not None:
        from world.run_runtime_commands import assert_run_lease_locked
        assert_run_lease_locked(run.pk, runtime_owner_id, fencing_generation)
    _require_current_ruleset(run)
    coallocation_enabled = (run.scenario in MANAGEMENT_COVERAGE_SCENARIOS
                            and bool(run.staff_room_count))
    run_schedule = run_schedule_for(run)
    catalog = domain_catalog or DOMAIN_CATALOG
    meal_windows = run_schedule.meal_windows
    staff_break_windows = run_schedule.staff_breaks
    current = Boundary.objects.filter(run=run).order_by("-sequence").first()
    if current and current.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
        return current

    latest_guest_notice = _latest_reception_notice_event(run)
    latest_restaurant_sign = _latest_restaurant_entrance_sign_event(run)
    locations = list(run.locations.order_by("id"))
    graph = _adjacency(run)
    open_activities_by_person = {
        activity.person_id: activity
        for activity in Activity.objects.filter(run=run, status__in=OPEN_ACTIVITY_STATUSES)
        .select_related("target").order_by("id")
    }
    allow_open_activity_person_codes = set(allow_open_activity_person_codes)
    meal_seat_observations = meal_seat_observations or {}
    people_query = run.people.select_related("location", "supervisor").order_by("id")
    if person_codes is not None:
        people_query = people_query.filter(code__in=person_codes)
    boundary_people = list(people_query)
    restaurant_sign_read_owner_ids = set()
    if latest_restaurant_sign is not None and boundary_people:
        restaurant_sign_read_owner_ids = set(Evidence.objects.filter(
            run=run, owner__in=boundary_people,
            predicate=EvidencePredicate.RESTAURANT_ENTRANCE_SIGN_READ.value,
            subject_kind=EvidenceSubjectKind.EVENT.value,
            subject_code=str(latest_restaurant_sign.sequence),
            learned_at__lte=run.simulation_time,
        ).values_list("owner_id", flat=True))
    water_source_contexts_by_person = _water_source_contexts_for_people(
        run, boundary_people, locations, graph, run.simulation_time,
    )
    knowledge_by_person = _knowledge_for_people(run, boundary_people, run.simulation_time)
    latest_staff_notice_post = NoticeBoardPost.objects.filter(
        run=run, board_id=NoticeBoardId.STAFFROOM.value,
    ).select_related("posted_event").order_by("-posted_event__sequence").first()
    staff_notice_observed_owner_ids = set()
    if latest_staff_notice_post is not None:
        staff_notice_observed_owner_ids = set(Evidence.objects.filter(
            run=run, owner__in=boundary_people,
            predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_kind=EvidenceSubjectKind.EVENT.value,
            subject_code=str(latest_staff_notice_post.pk),
        ).values_list("owner_id", flat=True))
    party_evidence_by_owner = {}
    for record in Evidence.objects.filter(
            run=run, owner__in=boundary_people,
            subject_kind=EvidenceSubjectKind.WORLD.value,
            predicate__in=(EvidencePredicate.PARTY_ROSTER.value,
                           EvidencePredicate.MEAL_SERVICE_SCHEDULE.value),
            learned_at__lte=run.simulation_time,
    ).order_by("-learned_at", "-id"):
        party_evidence_by_owner.setdefault(record.owner_id, {}).setdefault(
            (record.predicate, record.subject_code), record,
        )
    member_codes_by_party = {}
    for member in run.people.filter(role=Person.Role.GUEST).only("code", "party_code"):
        if member.role == Person.Role.GUEST and member.party_code:
            member_codes_by_party.setdefault(member.party_code, []).append(member.code)
    member_codes_by_party = {code: sorted(members)
                             for code, members in member_codes_by_party.items()}
    existing_plan_keys = set(PartyMealPlan.objects.filter(run=run).values_list(
        "party_code", "service_window", "opening_at",
    ))
    invites_by_recipient = {}
    for invitation in (PartyMealInvitation.objects.filter(
            run=run, recipient__in=boundary_people,
            status__in=(PartyMealInvitation.Status.PENDING, PartyMealInvitation.Status.ACCEPTED),
            plan__status=PartyMealPlan.Status.PENDING, plan__opening_at__gt=run.simulation_time,
    ).select_related("causal_event", "plan__initiator", "plan__causal_event")
            .order_by("plan__opening_at", "code")):
        invites_by_recipient.setdefault(invitation.recipient_id, []).append(invitation)
    plans_by_initiator = {}
    for plan in PartyMealPlan.objects.filter(
            run=run, initiator__in=boundary_people, status=PartyMealPlan.Status.PENDING,
            opening_at__gt=run.simulation_time,
    ).order_by("opening_at", "code"):
        plans_by_initiator.setdefault(plan.initiator_id, []).append(plan)
    reception_needs_by_person = {}
    for need in ReceptionInquiryNeed.objects.filter(
            run=run, status=ReceptionInquiryNeed.Status.OPEN, requester__in=people_query,
    ).exclude(service_requests__status__in=(ReceptionServiceRequest.Status.QUEUED,
                                             ReceptionServiceRequest.Status.IN_SERVICE)
    ).select_related("requester", "trigger_event").order_by("created_at", "pk"):
        reception_needs_by_person.setdefault(need.requester_id, {
            "id": need.code,
            "owner_id": need.requester.code,
            "question_code": need.question_code,
            "status": need.status,
            "trigger_event_sequence": need.trigger_event.sequence,
            "reason": need.trigger_event.payload.get(
                "reason", "You still need the latest road report.",
            ),
        })
    in_service_requester_ids = set(ReceptionServiceRequest.objects.filter(
        run=run, status=ReceptionServiceRequest.Status.IN_SERVICE,
    ).values_list("inquiry__requester_id", flat=True))
    reception_waits_by_person = {}
    for request in ReceptionServiceRequest.objects.filter(
            run=run, status=ReceptionServiceRequest.Status.QUEUED,
            deadline_at__gt=run.simulation_time, inquiry__requester__in=people_query,
    ).select_related("inquiry__requester").order_by("queued_at", "sequence"):
        reception_waits_by_person.setdefault(request.inquiry.requester_id, {
            "request_id": request.code, "owner_id": request.inquiry.requester.code,
            "question_code": request.inquiry.question_code,
            "queued_at": request.queued_at, "observed_busy": request.observed_busy,
            "observed_queue_ahead": request.observed_queue_ahead,
            "deadline_at": request.deadline_at,
        })
    staff_room_offers_by_person = {}
    for offer in StaffRoomOffer.objects.filter(
            run=run, status=StaffRoomOffer.Status.PENDING, owner__in=people_query,
            expires_at__gt=run.simulation_time,
    ).select_related("owner", "room").order_by("offered_at", "code"):
        staff_room_offers_by_person.setdefault(offer.owner_id, {
            "offer_id": offer.code, "owner_id": offer.owner.code,
            "room_code": offer.room.code, "expires_at": offer.expires_at,
        })
    coallocation_by_holder = {}
    for recipient in StaffRoomCoallocationRecipient.objects.filter(
            run=run, status=StaffRoomCoallocationRecipient.Status.PENDING,
            request__status=StaffRoomCoallocationRequest.Status.PENDING,
            holder__in=boundary_people,
    ).select_related("request__run", "request__requester", "request__room").order_by(
            "request__requested_at", "id"):
        if not _coallocation_requester_is_eligible(recipient.request):
            _finish_staff_room_coallocation(
                recipient.request, StaffRoomCoallocationRequest.Status.NOT_COMPLETED,
                run.simulation_time,
            )
            continue
        if not _coallocation_holders_match(recipient.request):
            _finish_staff_room_coallocation(
                recipient.request, StaffRoomCoallocationRequest.Status.CANCELLED,
                run.simulation_time, stale=True,
            )
            continue
        coallocation_by_holder.setdefault(recipient.holder_id, []).append(recipient)
    time_sharing_by_owner = _staff_room_time_sharing_contexts(run, boundary_people)
    outcomes_by_person = {}
    outcome_update_ids = {}
    for update in StaffRoomCoallocationUpdate.objects.filter(
            run=run, owner__in=boundary_people, packet_delivered_at__isnull=True,
    ).select_related("request", "room").order_by("request_id", "owner_id", "changed_at", "id"):
        owner_updates = outcomes_by_person.setdefault(update.owner_id, {})
        previous = owner_updates.get(update.request_id)
        if previous is None or (update.changed_at, update.pk) > (previous.changed_at, previous.pk):
            owner_updates[update.request_id] = update
        outcome_update_ids.setdefault((update.owner_id, update.request_id), []).append(update.pk)
    candidate_contexts = []
    next_event_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
    tasks = list(run.staff_tasks.filter(status__in=(StaffTask.Status.AVAILABLE, StaffTask.Status.PAUSED,
                                                    StaffTask.Status.OFFERED))
                 .select_related("target", "owner", "offered_by", "offered_to", "meal_service_location")
                 .order_by("available_at", "code"))
    offer_cooldowns = {(item.person.code, item.template_code): item.deferred_until
                       for item in run.staff_work_offer_cooldowns.select_related("person").filter(
                           deferred_until__gt=run.simulation_time,
                       )}
    pending_work_offers = list(run.staff_work_offers.filter(
        status=StaffWorkOfferStatusName.PENDING.value,
        expires_at__gt=run.simulation_time,
        offered_to__in=boundary_people,
    ).select_related("offered_by", "offered_to").order_by("expires_at", "code"))
    work_offers_by_recipient = {}
    for offer in pending_work_offers:
        work_offers_by_recipient.setdefault(offer.offered_to_id, []).append({
            "code": offer.code, "template_code": offer.template_code,
            "status": offer.status, "offered_by_person_id": offer.offered_by.code,
            "offered_to_person_id": offer.offered_to.code, "expires_at": offer.expires_at,
        })
    notice_report_sequences_by_owner = {}
    for owner_id, event_sequence in Evidence.objects.filter(
        run=run, subject_kind="world", subject_code="restaurant",
        predicate="restaurant_meal_service_report",
        event__kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
    ).order_by("owner_id", "-event__sequence").values_list("owner_id", "event__sequence"):
        notice_report_sequences_by_owner.setdefault(owner_id, event_sequence)
    meal_demand_by_task = {}
    for task in tasks:
        if (task.template_code != StaffWorkName.KITCHEN_PREPARATION.value
                or task.meal_service_location_id is None
                or task.status not in (StaffTask.Status.AVAILABLE, StaffTask.Status.PAUSED)):
            continue
        queued = MealRequest.objects.filter(
            run=run, service_location_id=task.meal_service_location_id,
            status=MealRequestStatusName.PENDING.value,
            **({"service_window": task.meal_service_window,
                "occurrence_open_at": task.meal_window_open_at,
                "occurrence_close_at": task.meal_window_close_at}
               if task.meal_service_window else {}),
        ).aggregate(count=Count("id"), oldest=Min("requested_at"))
        in_preparation = MealPreparation.objects.filter(
            run=run, task=task,
            status__in=(MealPreparationStatusName.PREPARING.value, MealPreparationStatusName.PAUSED.value),
        ).count()
        free_slots = (MealCookSlot.objects.filter(
            run=run, cook_id=task.owner_id, slot_number__lte=run.meal_slot_capacity,
            current_preparation__isnull=True,
        ).count() if task.owner_id else run.meal_slot_capacity)
        meal_demand_by_task[task.pk] = {
            "pending_orders": queued["count"],
            "orders_in_preparation": in_preparation,
            "oldest_wait_seconds": (max(0, run.simulation_time - queued["oldest"])
                                    if queued["oldest"] is not None else 0),
            "free_slots": free_slots,
            "slot_capacity": run.meal_slot_capacity,
            "preparation_seconds": run.meal_preparation_seconds,
        }
    busy_staff_codes = set(run.staff_tasks.filter(
        status__in=(StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED),
        owner__isnull=False,
    ).values_list("owner__code", flat=True))
    reports_by_supervisor = {}
    for report in run.people.filter(role=Person.Role.STAFF, supervisor__isnull=False).order_by(
            "supervisor_id", "code").values("supervisor_id", "code", "name", "job_code",
            "staff_schedule_code", "location__code",
                                               "known_location_codes"):
        reports_by_supervisor.setdefault(report["supervisor_id"], []).append({
            "id": report["code"], "name": report["name"], "job_code": report["job_code"],
            "schedule_code": report["staff_schedule_code"], "location_id": report["location__code"],
            "known_location_codes": report["known_location_codes"],
            "has_open_task": report["code"] in busy_staff_codes,
        })
    open_responses = set(StaffTaskResponse.objects.filter(
        task__in=[task for task in tasks if task.status == StaffTask.Status.AVAILABLE],
        deferred_until__gt=run.simulation_time,
    ).values_list("task_id", "person_id"))
    room_responses_by_person = {}
    pending_room_responses = (RoomVisitResponse.objects.filter(
        request__run=run, request__status=RoomVisitRequest.Status.PENDING,
        request__deadline_at__gt=run.simulation_time,
        status=RoomVisitResponse.Status.PENDING,
    ).select_related("request").order_by("person_id", "request_id"))
    for response in pending_room_responses:
        room_responses_by_person.setdefault(response.person_id, []).append({
            "request_id": response.request.code,
            "purpose": response.request.purpose,
            "requested_at": response.request.requested_at,
            "deadline_at": response.request.deadline_at,
        })
    room_access_by_person = {}
    for visit in RoomVisitRequest.objects.filter(
            run=run, status=RoomVisitRequest.Status.EXPIRED,
            requester__in=people_query,
    ).select_related("task", "target").order_by("requester_id", "code"):
        room_access_by_person.setdefault(visit.requester_id, []).append({
            "request_id": visit.code,
            "task_id": visit.task.code,
            "target_location_id": visit.target.code,
            "deadline_at": visit.deadline_at,
            "permission_granted": False,
        })
    for person in boundary_people:
        if person.pk in in_service_requester_ids:
            continue
        active_activity = open_activities_by_person.get(person.pk)
        current_activity = None
        meal_seat_wait = None
        reception_inquiry_need = reception_needs_by_person.get(person.pk)
        reception_service_wait = reception_waits_by_person.get(person.pk)
        staff_room_offer = staff_room_offers_by_person.get(person.pk)
        relay_rows = coallocation_by_holder.get(person.pk, []) if coallocation_enabled else []
        relay_context = None
        if relay_rows:
            recipient = relay_rows[0]
            relay_context = {
                "request_id": recipient.request.code,
                "owner_id": person.code,
                "requester_name": recipient.request.requester.name,
                "room_code": recipient.request.room.code,
                "response_deadline_at": run.simulation_time + run.staff_room_offer_response_seconds,
            }
        relay_outcomes = []
        for update in (outcomes_by_person.get(person.pk, {}).values()
                       if coallocation_enabled else ()):
            outcome = {"request_id": update.request.code, "status": update.status}
            if update.room_id is not None:
                outcome.update(room_code=update.room.code,
                               sleeping_entitlements=update.sleeping_entitlements)
            relay_outcomes.append(outcome)
        if active_activity is not None:
            if (person.code not in allow_open_activity_person_codes
                    or active_activity.staff_task_id is not None
                    or active_activity.activity_code not in {item.value for item in ActivityName}
                    or not activity_is_interruptible(active_activity.activity_code,
                                                     active_activity.status,
                                                     active_activity.wait_reason)):
                continue
            current_activity = ActivityInterruptionContext(
                activity_id=str(active_activity.pk),
                activity_code=ActivityName(active_activity.activity_code),
                status=Activity.Status(active_activity.status),
                stage=ActivityStageName(active_activity.stage),
                remaining_seconds=active_activity.remaining_seconds,
                wait_reason=(ActivityWaitReasonName(active_activity.wait_reason)
                             if active_activity.wait_reason else None),
            )
            if (active_activity.activity_code == ActivityName.EAT.value
                    and active_activity.wait_reason == ActivityWaitReasonName.SEATING.value):
                observation = meal_seat_observations.get(str(active_activity.pk))
                if observation is not None and active_activity.resource_requested_at is not None:
                    requested_at = active_activity.resource_requested_at
                    deadline_at = requested_at + meal_seat_wait_seconds(
                        person.traits[TraitName.PATIENCE.value])
                    meal_seat_wait = MealSeatWaitContext(
                        activity_id=str(active_activity.pk),
                        people_ahead=observation["people_ahead"],
                        requested_at=requested_at,
                        deadline_at=deadline_at,
                    )
        visible_locations = _reachable_locations(person, locations, graph)
        reachable_codes = {location.code for location in visible_locations}
        route_duration_estimates = {}
        for location in visible_locations:
            route = route_between(graph, person.location.code, location.code)
            if route is not None:
                route_duration_estimates[location.code] = sum(leg["seconds"] for leg in route)
        state = _person_state(person, activity=active_activity, simulation_time=run.simulation_time,
                              run_schedule=run_schedule)
        state.traits.pop(TraitName.COOKING_SKILL.value, None)
        notice_read_reason = _guest_notice_read_reason(run, person, latest_guest_notice)
        person_room_visits = room_responses_by_person.get(person.pk, [])
        person_room_access = room_access_by_person.get(person.pk, [])
        person_party_invites = [{
            "invitation_id": item.code, "plan_id": item.plan.code,
            "initiator_id": item.plan.initiator.code,
            "initiator_name": item.plan.initiator.name,
            "service_window": item.plan.service_window,
            "opening_at": item.plan.opening_at,
            "source_event_sequence": item.causal_event.sequence,
            "status": item.status,
        } for item in invites_by_recipient.get(person.pk, [])]
        person_cancellable_plans = [{"plan_id": item.code, "service_window": item.service_window}
            for item in plans_by_initiator.get(person.pk, [])]
        party_meal_proposal = _party_meal_proposal_context(
            run, person, evidence_by_owner=party_evidence_by_owner,
            member_codes_by_party=member_codes_by_party, existing_plan_keys=existing_plan_keys,
        )
        access_task_codes = {visit["task_id"] for visit in person_room_access}
        person_tasks = []
        direct_reports = reports_by_supervisor.get(person.pk, [])
        for task in tasks:
            if task.code in access_task_codes:
                continue
            if (task.template_code == StaffWorkName.GUEST_ROOM_CLEANING.value
                    and not 21_600 <= run.simulation_time % 86_400 < 64_800):
                continue
            if (task.template_code == StaffWorkName.GUEST_ROOM_CLEANING.value
                    and Activity.objects.filter(
                        run=run, person=person, activity_code=ActivityName.SLEEP.value,
                        status=Activity.Status.RUNNING,
                    ).exists()):
                continue
            if (task.template_code == StaffWorkName.GUEST_ROOM_CLEANING.value
                    and offer_cooldowns.get((person.code, task.template_code), 0) > run.simulation_time):
                continue
            if (task.template_code == StaffWorkName.GUEST_NOTICE_POSTING.value
                    and person.pk not in notice_report_sequences_by_owner):
                continue
            if task.status == StaffTask.Status.AVAILABLE:
                if (task.pk, person.pk) in open_responses:
                    continue
                owner_id = None
            elif task.status == StaffTask.Status.PAUSED and task.owner_id == person.pk:
                owner_id = person.code
            elif (task.status == StaffTask.Status.OFFERED and task.offered_to_id == person.pk
                  and task.offer_expires_at > run.simulation_time):
                owner_id = None
            else:
                continue
            route = route_between(graph, person.location.code, task.target.code)
            travel_seconds = sum(leg["seconds"] for leg in route) if route is not None else -1
            reception_deadline = (ReceptionServiceRequest.objects.filter(
                run=run, service_task=task,
                status=ReceptionServiceRequest.Status.QUEUED,
            ).values_list("deadline_at", flat=True).first()
                if task.template_code == StaffWorkName.RECEPTION_SERVICE.value else None)
            definition = STAFF_WORK_DEFINITIONS[StaffWorkName(task.template_code)]
            service_seconds = (run.reception_service_seconds
                               if task.template_code == StaffWorkName.RECEPTION_SERVICE.value
                               else _staff_task_service_seconds(run, task.template_code, definition))
            if task.status == StaffTask.Status.PAUSED and task.owner_id == person.pk:
                paused_activity = task.activities.filter(status=Activity.Status.INTERRUPTED).order_by("-id").first()
                if paused_activity is not None and paused_activity.stage == ActivityStageName.SERVICE.value:
                    service_seconds = paused_activity.remaining_seconds
            person_tasks.append({
                "code": task.code, "template_code": task.template_code,
                "status": task.status, "target_location_id": task.target.code,
                "target_location_name": task.target.name,
                "meal_service_location_id": (task.meal_service_location.code
                                              if task.meal_service_location_id else None),
                "meal_service_window": task.meal_service_window,
                "meal_window_open_at": task.meal_window_open_at,
                "meal_window_close_at": task.meal_window_close_at,
                "rostered_meal_window_duty": _rostered_for_meal_task(
                    person, task, staff_break_windows,
                ),
                "owner_person_id": owner_id,
                "offered_by_person_id": task.offered_by.code if task.offered_by_id else None,
                "offered_to_person_id": task.offered_to.code if task.offered_to_id else None,
                "offer_expires_at": task.offer_expires_at,
                "travel_seconds": travel_seconds,
                "service_seconds": service_seconds,
                "reception_deadline_at": reception_deadline,
                "expires_at": task.expires_at,
                "meal_demand": meal_demand_by_task.get(task.pk),
            })
        direct_reports = []
        for report in reports_by_supervisor.get(person.pk, []):
            eligible_task_codes = []
            report_estimates = {}
            for task in person_tasks:
                if task["status"] != StaffTask.Status.AVAILABLE.value:
                    continue
                task_code = StaffWorkName(task["template_code"])
                if (task_code == StaffWorkName.GUEST_ROOM_CLEANING
                        and offer_cooldowns.get((report["id"], task_code.value), 0) > run.simulation_time):
                    continue
                definition = STAFF_WORK_DEFINITIONS[task_code]
                target = next((location for location in locations
                               if location.code == task["target_location_id"]), None)
                if (target is None or StaffJobName(report["job_code"]) not in definition.eligible_jobs
                        or target.code not in report["known_location_codes"]
                        or Person.Role.STAFF not in (target.access_roles or [Person.Role.GUEST, Person.Role.STAFF])):
                    continue
                route = route_between(graph, report["location_id"], target.code)
                if route is None:
                    continue
                travel_seconds = sum(leg["seconds"] for leg in route)
                task_service_seconds = task.get("service_seconds", definition.duration_seconds)
                deadline_at = task.get("reception_deadline_at")
                if (deadline_at is not None
                        and run.simulation_time + travel_seconds >= deadline_at):
                    continue
                if not _staff_work_fits_task_window(
                        report["schedule_code"], run.simulation_time,
                        travel_seconds, task_service_seconds, task_code, staff_break_windows):
                    continue
                eligible_task_codes.append(task["code"])
                report_estimates[task["code"]] = task_service_seconds
            direct_reports.append({**report, "eligible_task_codes": eligible_task_codes,
                                   "report_estimates": report_estimates})
        options = build_options(state, [_location_state(location) for location in visible_locations],
                                reachable_location_codes=reachable_codes,
                                simulation_time=run.simulation_time, staff_tasks=person_tasks,
                                meal_windows=meal_windows, staff_break_windows=staff_break_windows,
                                pre_service_meal_wait_lead_seconds=(
                                    run_schedule.pre_service_meal_wait_lead_seconds),
                                route_duration_estimates=route_duration_estimates,
                                direct_reports=direct_reports,
                                staff_work_offers=work_offers_by_recipient.get(person.pk, []),
                                room_visit_requests=person_room_visits,
                                room_visit_access=person_room_access,
                                current_activity=current_activity,
                                meal_seat_wait=meal_seat_wait,
                                reception_inquiry_need=reception_inquiry_need,
                                reception_service_wait=reception_service_wait,
                                staff_room_offer=staff_room_offer,
                                staff_room_coallocation=relay_context,
                                staff_room_coallocation_outcomes=relay_outcomes,
                                staff_room_coallocation_enabled=coallocation_enabled,
                                staff_room_time_sharing_enabled=run.staff_room_time_sharing_enabled,
                                staff_room_time_sharing=time_sharing_by_owner.get(person.pk, []),
                                staff_accommodation_policy_known=(
                                    person.role == Person.Role.STAFF and Evidence.objects.filter(
                                        run=run, owner=person, subject_kind=EvidenceSubjectKind.WORLD.value,
                                        subject_code="hotel",
                                        predicate=EvidencePredicate.STAFF_ACCOMMODATION_POLICY.value,
                                        learned_at__lte=run.simulation_time,
                                    ).exists()),
                                notice_read_reason=notice_read_reason,
                                notice_distribution_report_sequence=(
                                    notice_report_sequences_by_owner.get(person.pk)),
                                notice_read_posted_event_sequence=(
                                    latest_guest_notice.sequence if latest_guest_notice is not None else None),
                                restaurant_sign_event_sequence=(
                                    latest_restaurant_sign.sequence if latest_restaurant_sign is not None else None),
                                restaurant_sign_already_read=person.pk in restaurant_sign_read_owner_ids,
                                staff_notice_check_available=(
                                    latest_staff_notice_post is not None
                                    and person.role == Person.Role.STAFF
                                    and person.pk not in staff_notice_observed_owner_ids),
                                run_seed=run.seed,
                                party_meal_proposal=party_meal_proposal,
                                party_meal_invitations=person_party_invites,
                                cancellable_party_meal_plans=person_cancellable_plans)
        owner_locations = [_location_state(location) for location in visible_locations]
        candidate_context = CandidateContext(
            run_id=str(run.pk), owner_id=person.code, simulation_time=run.simulation_time,
            base_revision=run.revision, owner_state=state,
            visible_locations=tuple(owner_locations),
            reachable_location_codes=frozenset(reachable_codes), route_graph=graph,
            owner_evidence=tuple(knowledge_by_person[person.code]),
            water_source_contexts=tuple(water_source_contexts_by_person[person.code]),
            values={
                "current_activity": current_activity,
                "current_activity_interruptible": bool(
                    current_activity is not None and activity_is_interruptible(
                        current_activity.activity_code, current_activity.status,
                        current_activity.wait_reason,
                    )
                ),
                "active_role_work_obligation": _active_role_work_obligation(
                    state, person_tasks, run.simulation_time, staff_break_windows,
                ),
            },
        )
        composition = catalog.derive(
            candidate_context, compatibility_options=options,
            active_intention=(state.intention.value if state.intention in catalog.intentions else None),
        ) if decision_phase_enabled else None
        if decision_phase_enabled:
            active_intention = (state.intention.value
                                if state.intention in catalog.intentions else None)
            if (active_intention is not None and composition.phase == "action"
                    and not composition.actions and not composition.intentions):
                # A selected goal can become impossible after a meaningful
                # state change. Clear it under the Run lock and immediately
                # derive from the remaining feasible action candidates.
                person.intention = ""
                person.save(update_fields=["intention"])
                state.intention = None
                WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence,
                    simulation_time=run.simulation_time,
                    kind=DecisionEventName.INTENTION_ABANDONED.value,
                    actors=[person.code], location=person.location,
                    payload={"intention_code": active_intention,
                             "reason": "no_feasible_action"},
                )
                next_event_sequence += 1
                run.revision += 1
                run.save(update_fields=["revision"])
                composition = catalog.derive(
                    candidate_context, compatibility_options=options,
                )
            if (composition.phase == "action" and not composition.actions
                    or composition.phase == "intention" and not composition.intentions):
                continue
        elif not options:
            continue
        if len(options) == 1 and isinstance(options[0], MealSeatWaitOption):
            continue
        if person.code in break_only_person_codes and not any(
                isinstance(option, DecisionOption)
                and option.setting == SettingName.STAFF_ONLY.value
                and ACTIVITY_DEFINITIONS[ActivityName(option.activity_code)].requires_staff_break_in_staff_space
                for option in options):
            continue
        request_id = str(uuid.uuid4())
        candidate_contexts.append((person, state, visible_locations, reachable_codes,
                                   route_duration_estimates, person_tasks,
                                   direct_reports, person_room_visits, person_room_access,
                                   party_meal_proposal, person_party_invites,
                                   person_cancellable_plans,
                                   current_activity, meal_seat_wait, reception_inquiry_need,
                                   reception_service_wait, staff_room_offer, relay_context,
                                   relay_outcomes, notice_read_reason, request_id,
                                   candidate_context, composition))
    if not candidate_contexts:
        return None

    understanding_evidence_by_person = _current_evidence_for_people(
        run, [item[0] for item in candidate_contexts], run.simulation_time,
    )
    notice_interpretations_by_person = _notice_interpretations_for_people(
        run, [item[0] for item in candidate_contexts], run.simulation_time,
    )
    notice_observations_by_person = _notice_observations_for_people(
        run, [item[0] for item in candidate_contexts], run.simulation_time,
    )
    previous_owner_decisions = DecisionRequest.objects.filter(
        person_id__in=[item[0].pk for item in candidate_contexts],
        boundary__run=run,
        status=DecisionRequest.Status.APPLIED,
    ).select_related("boundary").order_by(
        "person_id", "-boundary__sequence", "-id",
    )
    previous_boundary_by_person = {}
    for previous in previous_owner_decisions:
        previous_boundary_by_person.setdefault(previous.person_id, previous.boundary.sequence)
    candidates = [(person, build_packet(
        request_id, run.simulation_time, state,
        [_location_state(location) for location in visible_locations], knowledge_by_person[person.code],
        reachable_location_codes=reachable_codes,
        pre_service_meal_wait_lead_seconds=run_schedule_for(run).pre_service_meal_wait_lead_seconds,
        route_duration_estimates=route_duration_estimates,
        current_evidence=understanding_evidence_by_person[person.code],
        staff_tasks=person_tasks,
        direct_reports=direct_reports,
        staff_work_offers=work_offers_by_recipient.get(person.pk, []),
        room_visit_requests=person_room_visits,
        room_visit_access=person_room_access,
        party_meal_proposal=party_meal_proposal,
        party_meal_invitations=person_party_invites,
        cancellable_party_meal_plans=person_cancellable_plans,
        current_activity=current_activity,
        meal_seat_wait=meal_seat_wait,
        reception_inquiry_need=reception_inquiry_need,
        reception_service_wait=reception_service_wait,
        staff_room_offer=staff_room_offer,
        staff_room_coallocation=relay_context,
        staff_room_coallocation_outcomes=relay_outcomes,
        staff_room_coallocation_enabled=coallocation_enabled,
        staff_room_time_sharing_enabled=run.staff_room_time_sharing_enabled,
        staff_room_time_sharing=time_sharing_by_owner.get(person.pk, []),
        decision_phase_enabled=decision_phase_enabled,
        predecessor_boundary_sequence=previous_boundary_by_person.get(person.pk),
        notice_interpretations=notice_interpretations_by_person[person.code].model_dump(mode="json"),
        notice_observations=notice_observations_by_person[person.code].model_dump(mode="json"),
        notice_read_reason=notice_read_reason,
        notice_distribution_report_sequence=notice_report_sequences_by_owner.get(person.pk),
        notice_read_posted_event_sequence=(
            latest_guest_notice.sequence if latest_guest_notice is not None else None),
        water_source_contexts=water_source_contexts_by_person[person.code],
        candidate_context=candidate_context, domain_catalog=catalog, composition=composition,
        restaurant_sign_event_sequence=(
            latest_restaurant_sign.sequence if latest_restaurant_sign is not None else None),
        restaurant_sign_already_read=person.pk in restaurant_sign_read_owner_ids,
        staff_notice_check_available=(
            latest_staff_notice_post is not None
            and person.role == Person.Role.STAFF
            and person.pk not in staff_notice_observed_owner_ids),
        run_seed=run.seed,
        meal_slot_capacity=run.meal_slot_capacity,
        meal_preparation_seconds=run.meal_preparation_seconds,
        meal_windows=meal_windows,
        staff_break_windows=staff_break_windows,
    )) for person, state, visible_locations, reachable_codes, route_duration_estimates,
           person_tasks, direct_reports,
           person_room_visits, person_room_access, party_meal_proposal,
           person_party_invites, person_cancellable_plans, current_activity, meal_seat_wait,
           reception_inquiry_need, reception_service_wait, staff_room_offer, relay_context,
           relay_outcomes, notice_read_reason, request_id, candidate_context, composition
           in candidate_contexts]

    candidate_person_ids = [person.pk for person, _ in candidates]
    previous_decisions = DecisionRequest.objects.filter(
        person_id__in=candidate_person_ids, boundary__run=run,
        boundary__simulation_time=run.simulation_time,
        status=DecisionRequest.Status.APPLIED,
    ).select_related("boundary").order_by(
        "person_id", "-boundary__sequence", "-id",
    )
    previous_by_person = {}
    for previous in previous_decisions:
        previous_by_person.setdefault(previous.person_id, previous)

    for person, packet in candidates:
        previous = previous_by_person.get(person.pk)
        fingerprint = _decision_packet_fingerprint(packet.model_dump(mode="json"))
        if (previous is not None
                and _decision_packet_fingerprint(previous.packet) == fingerprint):
            logger.warning(
                "repeated same-time decision packet after an applied choice; "
                "provider-visible packet content is unchanged "
                "run_id=%s person_id=%s simulation_time=%s previous_decision_id=%s packet_fingerprint=%s",
                run.pk, person.code, run.simulation_time, previous.pk,
                fingerprint,
            )

    sequence = (current.sequence + 1) if current else 1
    boundary = Boundary.objects.create(run=run, sequence=sequence,
                                       simulation_time=run.simulation_time,
                                       base_revision=run.revision)
    causal = list(run.events.filter(simulation_time=run.simulation_time)
                  .order_by("sequence").values_list("sequence", "actors"))
    for person, packet in candidates:
        causal_sequences = [sequence for sequence, actors in causal if person.code in actors]
        DecisionRequest.objects.create(
            boundary=boundary, person=person, packet=packet.model_dump(mode="json"),
            reasons=[option.reason for option in packet.options],
            causal_event_sequences=causal_sequences,
        )
        for relay in packet.staff_room_time_sharing:
            if relay.phase not in ("holder_consent", "requester_consent"):
                continue
            role = (StaffRoomTimeShareConsent.Role.HOLDER if relay.phase == "holder_consent"
                    else StaffRoomTimeShareConsent.Role.REQUESTER)
            consent = StaffRoomTimeShareConsent.objects.select_for_update().filter(
                request__run=run, request__code=relay.request_id,
                person=person, role=role, status=StaffRoomTimeShareConsent.Status.PENDING,
            ).first()
            if consent is None:
                continue
            consent.status = StaffRoomTimeShareConsent.Status.DELIVERED
            consent.delivered_at = run.simulation_time
            consent.response_deadline_at = (run.simulation_time
                                            + STAFF_ROOM_TIME_SHARE_RESPONSE_SECONDS)
            consent.save(update_fields=["status", "delivered_at", "response_deadline_at"])
        if packet.staff_room_coallocation is not None:
            recipient = StaffRoomCoallocationRecipient.objects.select_for_update().select_related(
                "request",
            ).get(run=run, request__code=packet.staff_room_coallocation.request_id,
                  holder=person, status=StaffRoomCoallocationRecipient.Status.PENDING,
                  request__status=StaffRoomCoallocationRequest.Status.PENDING)
            if not _coallocation_holders_match(recipient.request):
                raise DecisionError("stale_staff_room_coallocation_delivery",
                                    "The captured holder allocation changed before proposal delivery")
            recipient.status = StaffRoomCoallocationRecipient.Status.DELIVERED
            recipient.delivered_at = run.simulation_time
            recipient.response_deadline_at = (run.simulation_time
                                              + run.staff_room_offer_response_seconds)
            recipient.save(update_fields=["status", "delivered_at", "response_deadline_at"])
        for outcome in packet.staff_room_coallocation_outcomes:
            StaffRoomCoallocationUpdate.objects.filter(
                owner=person, request__code=outcome.request_id,
                packet_delivered_at__isnull=True,
            ).update(packet_delivered_at=run.simulation_time)
    if command_id is not None:
        from world.run_runtime_commands import complete_run_command_locked
        complete_run_command_locked(
            run, command_id, runtime_owner_id, fencing_generation,
            {"simulation_time": run.simulation_time, "event_count": 0,
             "new_decisions": boundary.decisions.count(), "no_future_work": False,
             "decision_phase": "action"},
        )
    return boundary


def _coallocation_holders_match(request):
    if (request.room.run_id != request.run_id
            or request.requester.run_id != request.run_id):
        return False
    captured_rows = list(request.recipients.values_list(
        "holder__code", "allocation_event_sequence", "run_id", "holder__run_id",
    ))
    if any(recipient_run_id != request.run_id or holder_run_id != request.run_id
           for _code, _sequence, recipient_run_id, holder_run_id in captured_rows):
        return False
    captured = sorted((code, sequence) for code, sequence, _run_id, _holder_run_id in captured_rows)
    current_rows = list(StaffRoomAllocation.objects.filter(
        run=request.run, room=request.room,
    ).values_list("person__code", "causal_event__sequence", "causal_event__run_id", "person__run_id"))
    if any(event_run_id != request.run_id or person_run_id != request.run_id
           for _code, _sequence, event_run_id, person_run_id in current_rows):
        return False
    current = sorted((code, sequence) for code, sequence, _event_run_id, _person_run_id in current_rows)
    return bool(captured) and captured == current


def _coallocation_requester_is_eligible(request):
    return (
        request.requester.role == Person.Role.STAFF
        and request.requester.run_id == request.run_id
        and request.run.staff_room_count == 6
        and not StaffRoomAllocation.objects.filter(
            run=request.run, person=request.requester,
        ).exists()
    )


def _record_staff_room_coallocation_update(request, owner, audience, status, changed_at,
                                           room=None):
    defaults = {
        "changed_at": changed_at,
        "room": room if audience == StaffRoomCoallocationUpdate.Audience.REQUESTER
        and status == StaffRoomCoallocationUpdate.Status.APPROVED else None,
        "sleeping_entitlements": 1 if audience == StaffRoomCoallocationUpdate.Audience.REQUESTER
        and status == StaffRoomCoallocationUpdate.Status.APPROVED else None,
    }
    return StaffRoomCoallocationUpdate.objects.get_or_create(
        run=request.run, request=request, owner=owner, audience=audience, status=status,
        defaults=defaults,
    )[0]


def _finish_staff_room_coallocation(request, status, changed_at, room=None, stale=False):
    request = StaffRoomCoallocationRequest.objects.select_for_update().select_related(
        "requester", "room",
    ).get(pk=request.pk)
    if request.status != StaffRoomCoallocationRequest.Status.PENDING:
        return False
    recipients = list(request.recipients.select_for_update().select_related("holder").order_by("id"))
    delivered_holders = [item.holder for item in recipients if item.delivered_at is not None]
    for recipient in recipients:
        if recipient.status not in (StaffRoomCoallocationRecipient.Status.PENDING,
                                    StaffRoomCoallocationRecipient.Status.DELIVERED):
            continue
        recipient.status = (StaffRoomCoallocationRecipient.Status.STALE if stale
                            else StaffRoomCoallocationRecipient.Status.CANCELLED)
        recipient.save(update_fields=["status"])
    request.status = status
    request.resolved_at = changed_at
    request.save(update_fields=["status", "resolved_at"])
    _record_staff_room_coallocation_update(
        request, request.requester, StaffRoomCoallocationUpdate.Audience.REQUESTER,
        status, changed_at, room=room,
    )
    for holder in delivered_holders:
        _record_staff_room_coallocation_update(
            request, holder, StaffRoomCoallocationUpdate.Audience.HOLDER,
            status, changed_at,
        )
    return True


def _queue_staff_room_coallocation(run, requester, service_request, completion_event):
    if (not run.staff_room_count or requester.role != Person.Role.STAFF
            or run.staff_room_allocations.filter(person=requester).exists()
            or run.staff_room_coallocation_requests.filter(
                requester=requester, status=StaffRoomCoallocationRequest.Status.PENDING,
            ).exists()):
        return

    rooms = run.locations.select_for_update().filter(
        designated_staff_bedroom=True, sleeping_capacity__gte=2,
    ).order_by("code")
    candidates = []
    for room in rooms:
        holders = list(run.staff_room_allocations.filter(room=room)
                       .select_related("causal_event", "person").order_by("person__code"))
        if len(holders) != 1 or holders[0].person.role != Person.Role.STAFF:
            continue
        pending_proposals = StaffRoomCoallocationRequest.objects.filter(
            run=run, room=room, status=StaffRoomCoallocationRequest.Status.PENDING,
        ).count()
        candidates.append((pending_proposals, room.code, room, holders[0]))
    if not candidates:
        return
    _pending_count, _room_code, room, holder = min(candidates, key=lambda item: (item[0], item[1]))
    proposal = StaffRoomCoallocationRequest.objects.create(
        run=run, code=f"room-share:{service_request.code}", requester=requester, room=room,
        requested_at=completion_event.simulation_time,
        source_event_sequence=completion_event.sequence,
    )
    StaffRoomCoallocationRecipient.objects.create(
        run=run, request=proposal, holder=holder.person,
        allocation_event_sequence=holder.causal_event.sequence,
    )
    _record_staff_room_coallocation_update(
        proposal, requester, StaffRoomCoallocationUpdate.Audience.REQUESTER,
        StaffRoomCoallocationUpdate.Status.PENDING, completion_event.simulation_time,
    )


def _snapshot(run):
    run_schedule = run_schedule_for(run)
    run_schedule_data = run_schedule.model_dump(mode="json")
    observation_start = run.events.filter(kind="observation_window_started").order_by("-sequence").first()
    people = list(run.people.select_related("location", "supervisor").order_by("id"))
    current_bedroom_people = {
        person.code: person.location.code for person in people
        if person.location.sleeping_capacity is not None
    }
    latest_bedroom_arrivals = {}
    if current_bedroom_people:
        actor_filter = Q()
        for person_code in current_bedroom_people:
            actor_filter |= Q(actors__contains=[person_code])
        for actors, location_code, payload in run.events.filter(
                kind="person_arrived", location__code__in=set(current_bedroom_people.values()),
        ).filter(actor_filter).order_by("sequence").values_list(
                "actors", "location__code", "payload"):
            activity_id = payload.get("activity_id")
            if activity_id is None:
                continue
            for person_code in actors:
                if current_bedroom_people.get(person_code) == location_code:
                    latest_bedroom_arrivals[person_code] = activity_id
    arrival_activity_ids = set(latest_bedroom_arrivals.values())
    arrival_activity_kinds = {
        str(activity_id): kind for activity_id, kind in Activity.objects.filter(
            run=run, pk__in=arrival_activity_ids,
        ).values_list("id", "kind")
    }
    bedroom_entry_kinds = {
        person_code: arrival_activity_kinds.get(str(activity_id))
        for person_code, activity_id in latest_bedroom_arrivals.items()
    }
    personal_rooms = dict(StaffRoomAllocation.objects.filter(run=run).values_list(
        "person__code", "room__code",
    ))
    active = list(run.activities.filter(status__in=OPEN_ACTIVITY_STATUSES)
                  .select_related("person", "target", "reception_inquiry")
                  .order_by("created_sequence", "id"))
    task_responses = {}
    for response in StaffTaskResponse.objects.filter(
            task__run=run, deferred_until__gt=run.simulation_time).select_related("person").order_by(
                "task_id", "person_id"):
        task_responses.setdefault(response.task_id, []).append({
            "person_id": response.person.code,
            "deferred_until": response.deferred_until,
            "causal_decision_id": response.causal_decision_id,
        })
    preparations = list(run.meal_preparations.filter(
        status__in=(MealPreparation.Status.PREPARING, MealPreparation.Status.PAUSED),
    ).select_related("task", "slot__cook", "occupied_slot__cook", "request__person", "request__activity",
                    "request__service_location", "causal_event").order_by("sequence", "id"))
    reception_requests_by_task = {
        task_id: {"id": request_code, "deadline_at": deadline_at, "status": status}
        for task_id, request_code, deadline_at, status in run.reception_service_requests.filter(
        service_task__isnull=False,
        ).values_list("service_task_id", "code", "deadline_at", "status")
    }
    scenario_events, restaurant_meal_service_unavailable_at = _scenario_event_schedule(run)
    scenario_events.extend({
        "time": item.opening_at, "kind": PartyMealEventName.PLAN_OPENING.value,
        "actor_ids": [], "location_id": None,
        "payload": {"plan_code": item.code, "service_window": item.service_window},
    } for item in PartyMealPlan.objects.filter(
        run=run, status=PartyMealPlan.Status.PENDING, opening_at__gte=run.simulation_time,
    ).order_by("opening_at", "code"))
    frozen_plans = list(PartyMealPlan.objects.filter(
        run=run, status__in=(PartyMealPlan.Status.PENDING, PartyMealPlan.Status.FROZEN),
    ).select_related("initiator").prefetch_related("invitations__recipient").order_by("code"))
    party_meal_cohorts = []
    for item in frozen_plans:
        member_ids = sorted({item.initiator.code, *(
            invitation.recipient.code for invitation in item.invitations.all()
            if invitation.status == PartyMealInvitation.Status.ACCEPTED
        )})
        if (item.status == PartyMealPlan.Status.PENDING and len(member_ids) == 1):
            continue
        party_meal_cohorts.append({
            "plan_code": item.code,
            "service_window": item.service_window,
            "opening_at": item.opening_at,
            "cutoff_at": item.cohort_cutoff_at,
            "member_ids": member_ids,
        })
    party_cohort_codes = {f"party-plan-{item['plan_code']}" for item in party_meal_cohorts}
    active_claim_cohorts = set(run.restaurant_table_claims.filter(
        released_at__isnull=True,
    ).values_list("cohort_code", flat=True))
    cohort_request_activity_ids = list(MealRequest.objects.filter(
        run=run, table_claim__cohort_code__in=party_cohort_codes | active_claim_cohorts,
    ).values_list("activity_id", flat=True))
    snapshot_meal_activity_ids = sorted({item.id for item in active} | set(cohort_request_activity_ids))
    return {
        "simulation_time": run.simulation_time,
        "meal_windows": run_schedule_data["meal_windows"],
        "staff_breaks": run_schedule_data["staff_breaks"],
        "pre_service_meal_wait_lead_seconds": (
            run_schedule_data["pre_service_meal_wait_lead_seconds"]),
        "observation_end_seconds": run.observation_end_seconds,
        "observation_interval_start_seconds": (observation_start.simulation_time
                                                if observation_start is not None else run.simulation_time),
        "observation_deferred_thresholds": (observation_start.payload.get("deferred_thresholds", [])
                                             if observation_start is not None else []),
        "observation_boundary_pending_at": run.observation_boundary_pending_at,
        "meal_slot_capacity": run.meal_slot_capacity,
        "meal_preparation_seconds": run.meal_preparation_seconds,
        "guest_room_cleaning_seconds": run.guest_room_cleaning_seconds,
        "scenario_events": scenario_events,
        "party_meal_cohorts": party_meal_cohorts,
        "restaurant_meal_service_unavailable_at": restaurant_meal_service_unavailable_at,
        "people": [{"id": person.code, "role": person.role, "job_code": person.job_code,
                    "party_code": person.party_code or None,
                    "personal_room_code": personal_rooms.get(person.code),
                    "room_entry_activity_kind": bedroom_entry_kinds.get(person.code),
                    "staff_schedule_code": person.staff_schedule_code,
                    "supervisor_id": person.supervisor.code if person.supervisor_id else None,
                    "location_id": person.location.code,
                    "intention": person.intention or None,
                    "traits": person.traits,
                    "needs": {pressure: float(getattr(person, field))
                              for field, pressure in NEED_MODEL_FIELDS.items()},
                    "pressure_deferrals": person.pressure_deferrals} for person in people],
        "locations": [_location_state(location) | {"map_geometry": location.map_geometry}
                      for location in run.locations.order_by("id")],
        "restaurant_tables": [{"code": item.code, "seat_capacity": item.seat_capacity}
                              for item in run.restaurant_tables.order_by("seat_capacity", "code")],
        "restaurant_table_claims": [{"table_code": item.table.code,
                                      "cohort_code": item.cohort_code}
                                     for item in run.restaurant_table_claims.filter(
                                         released_at__isnull=True,
                                     ).select_related("table").order_by("table__code")],
        "connections": _connection_state_snapshot(run),
        "activities": [{"id": item.id, "person_id": item.person.code,
                        "kind": item.kind,
                        "reception_inquiry_id": (item.reception_inquiry.code
                                                  if item.reception_inquiry_id else None),
                        "activity_code": item.activity_code,
                        "service_window_code": item.service_window_code,
                        "wait_reason": item.wait_reason,
                        "target_location_id": item.target.code,
                        "staff_task_id": item.staff_task.code if item.staff_task_id else None,
                        "route": item.route, "route_index": item.route_index,
                        "departure_recorded_route_index": item.departure_recorded_route_index,
                        "stage": item.stage, "status": item.status,
                        "resource_requested_at": item.resource_requested_at,
                        "remaining_seconds": item.remaining_seconds,
                        "duration_seconds": item.duration_seconds,
                        "created_sequence": item.created_sequence,
                        "started_at": item.started_at, "due_at": item.due_at}
                       for item in active],
        "meal_requests": [{"activity_id": item.activity_id,
                           "person_id": item.person.code,
                           "status": item.status,
                           "activity_status": item.activity.status,
                           "service_window": item.service_window,
                           "occurrence_open_at": item.occurrence_open_at,
                           "occurrence_close_at": item.occurrence_close_at,
                           "service_location_code": item.service_location.code,
                           "table_code": item.table_claim.table.code if item.table_claim_id else None,
                           "table_claim_code": (item.table_claim.cohort_code
                                                if item.table_claim_id else None),
                           "preparation_id": (item.preparations.filter(
                               status__in=(MealPreparationStatusName.PREPARING.value,
                                           MealPreparationStatusName.PAUSED.value),
                           ).order_by("sequence").values_list("code", flat=True).first()
                               or item.preparations.order_by("-sequence").values_list(
                                   "code", flat=True).first())}
                          for item in run.meal_requests.filter(
                              activity_id__in=snapshot_meal_activity_ids,
                          ).select_related("service_location", "table_claim__table").order_by("sequence")],
        "meal_preparations": [{
            "id": item.code, "sequence": item.sequence, "task_id": item.task.code,
            "request_id": item.request_id,
            "activity_id": str(item.request.activity_id),
            "person_id": item.request.person.code,
            "cook_person_id": item.occupied_slot.cook.code if hasattr(item, "occupied_slot") else None,
            "location_id": item.request.service_location.code,
            "status": item.status,
            "slot_number": item.occupied_slot.slot_number if hasattr(item, "occupied_slot") else None,
            "due_at": item.due_at, "remaining_seconds": item.remaining_seconds,
            "duration_seconds": item.duration_seconds,
            "causal_event_sequence": item.causal_event.sequence,
        } for item in preparations],
        "staff_tasks": [{"id": item.code, "template_code": item.template_code,
                         "reception_request_id": reception_requests_by_task.get(item.pk, {}).get("id"),
                         "reception_request_deadline_at": reception_requests_by_task.get(
                             item.pk, {}).get("deadline_at"),
                         "reception_request_status": reception_requests_by_task.get(
                             item.pk, {}).get("status"),
                         "status": item.status, "target_location_id": item.target.code,
                         "meal_service_location_id": (item.meal_service_location.code
                                                      if item.meal_service_location_id else None),
                         "meal_service_window": item.meal_service_window,
                         "meal_window_open_at": item.meal_window_open_at,
                         "meal_window_close_at": item.meal_window_close_at,
                         "available_at": item.available_at, "expires_at": item.expires_at,
                         "owner_person_id": item.owner.code if item.owner_id else None,
                         "offered_by_person_id": item.offered_by.code if item.offered_by_id else None,
                         "offered_to_person_id": item.offered_to.code if item.offered_to_id else None,
                         "offer_expires_at": item.offer_expires_at,
                         "offer_decision_id": (item.causal_event.causal_decision_id
                                               if item.status == StaffTask.Status.OFFERED
                                               and item.causal_event_id else None),
                         "causal_event_sequence": item.causal_event.sequence if item.causal_event_id else None,
                         "causal_decision_id": item.causal_decision_id,
                         "completed_at": item.completed_at, "review_at": item.review_at,
                         "review_decision_id": item.review_decision_id,
                         "communication_intent": (item.causal_event.payload.get("communication_intent")
                                                   if item.causal_event_id else None),
                         "responses": task_responses.get(item.pk, [])}
                        for item in run.staff_tasks.filter(status__in=(StaffTask.Status.SCHEDULED,
                                                                      StaffTask.Status.AVAILABLE,
                                                                      StaffTask.Status.OFFERED,
                                                                      StaffTask.Status.CLAIMED,
                                                                      StaffTask.Status.PAUSED))
                        .select_related("target", "meal_service_location", "owner", "offered_by", "offered_to",
                                        "causal_event")
                        .order_by("available_at", "code")],
        "staff_work_offers": [{
            "id": item.code, "template_code": item.template_code, "status": item.status,
            "offered_by_person_id": item.offered_by.code, "offered_to_person_id": item.offered_to.code,
            "candidate_task_ids": item.candidate_task_codes, "created_at": item.created_at,
            "expires_at": item.expires_at,
            "causal_event_sequence": item.causal_event.sequence if item.causal_event_id else None,
            "causal_decision_id": item.causal_decision_id,
        } for item in run.staff_work_offers.filter(status=StaffWorkOfferStatusName.PENDING.value)
            .select_related("offered_by", "offered_to", "causal_event").order_by("expires_at", "code")],
        "staff_room_offers": [{
            "id": code, "status": status, "expires_at": expires_at,
            "causal_event_sequence": causal_event_sequence,
        } for code, status, expires_at, causal_event_sequence in run.staff_room_offers.filter(
            status=StaffRoomOffer.Status.PENDING, expires_at__gte=run.simulation_time,
        ).order_by("expires_at", "code").values_list(
            "code", "status", "expires_at", "causal_event__sequence",
        )],
        "staff_room_coallocation_recipients": [{
            "id": item.pk, "request_id": item.request.code, "status": item.status,
            "holder_id": item.holder.code, "room_code": item.request.room.code,
            "allocation_event_sequence": item.allocation_event_sequence,
            "delivered_at": item.delivered_at, "response_deadline_at": item.response_deadline_at,
            "requester_id": item.request.requester.code,
        } for item in StaffRoomCoallocationRecipient.objects.filter(
            run=run, request__status=StaffRoomCoallocationRequest.Status.PENDING,
            status__in=[StaffRoomCoallocationRecipient.Status.PENDING,
                        StaffRoomCoallocationRecipient.Status.DELIVERED],
        ).select_related("request__room", "request__requester", "holder").order_by("id")],
        "staff_room_time_share_consents": [{
            "id": item.pk, "request_id": item.request.code, "status": item.status,
            "role": item.role, "person_id": item.person.code,
            "response_deadline_at": item.response_deadline_at,
        } for item in StaffRoomTimeShareConsent.objects.filter(
            request__run=run,
            request__status__in=[StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
                                 StaffRoomTimeShareRequest.Status.PENDING_REQUESTER],
            status=StaffRoomTimeShareConsent.Status.DELIVERED,
        ).select_related("request", "person").order_by("request_id", "role")],
        "staff_room_time_share_requests": [{
            "id": item.pk, "request_id": item.code, "status": item.status,
            "interval_end_at": item.interval_end_at,
        } for item in StaffRoomTimeShareRequest.objects.filter(
            run=run, status__in=[StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
                                 StaffRoomTimeShareRequest.Status.PENDING_REQUESTER,
                                 StaffRoomTimeShareRequest.Status.APPROVED],
        ).order_by("requested_at", "id")],
        "room_visit_requests": [{
            "id": item.code,
            "status": item.status,
            "deadline_at": item.deadline_at,
            "requester_id": item.requester.code,
            "activity_id": item.activity_id,
            "task_id": item.task.code,
            "target_location_id": item.target.code,
            "causal_event_sequence": item.causal_event.sequence,
        } for item in run.room_visit_requests.filter(status=RoomVisitRequest.Status.PENDING)
            .select_related("requester", "activity", "task", "target").order_by("deadline_at", "code")],
        "reception_service_requests": [{
            "id": item.code, "status": item.status, "deadline_at": item.deadline_at,
            "requester_id": item.inquiry.requester.code,
            "task_id": item.service_task.code if item.service_task_id else None,
        } for item in run.reception_service_requests.filter(status__in=(
            ReceptionServiceRequest.Status.QUEUED,
            ReceptionServiceRequest.Status.IN_SERVICE,
        )).select_related("inquiry__requester", "service_task").order_by("queued_at", "sequence")],
    }


def _validate_staff_task_scope(run, person, task):
    if person.run_id != run.pk or task.run_id != run.pk or task.target.run_id != run.pk:
        raise DecisionError("cross_run_task", "Staff work must remain within one run and hotel")


def _staff_work_fits_task_window(schedule_code, simulation_time, travel_seconds,
                                 service_seconds, task_code=None, break_windows=None):
    return staff_task_fits_schedule_window(schedule_code, simulation_time, travel_seconds,
                                           service_seconds, task_code, break_windows)


def _staff_task_service_seconds(run, task_code, definition):
    return (run.guest_room_cleaning_seconds
            if task_code == StaffWorkName.GUEST_ROOM_CLEANING.value else
            run.reception_service_seconds if task_code == StaffWorkName.RECEPTION_SERVICE.value else
            definition.duration_seconds)


def _select_room_cleaning_task(run, person, candidate_codes, graph, commitment):
    """Claim candidate selection stays deterministic and independent of provider target choice."""
    definition = STAFF_WORK_DEFINITIONS[StaffWorkName.GUEST_ROOM_CLEANING]
    if StaffTask.objects.filter(owner=person).exists():
        return None, None
    if not 21_600 <= run.simulation_time % 86_400 < 64_800:
        return None, None
    candidates = list(StaffTask.objects.select_for_update().filter(
        run=run, code__in=candidate_codes,
        template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        status=StaffTask.Status.AVAILABLE, owner__isnull=True,
        available_at__lte=run.simulation_time, expires_at__gt=run.simulation_time,
    ).select_related("target").order_by("target__code", "code"))
    def priority(task):
        completed = StaffTask.objects.filter(
            run=run, target=task.target, template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.COMPLETE,
        ).order_by("-completed_at").first()
        overdue = completed is None or completed.completed_at < task.available_at - 86_400
        return (0 if overdue else 1, task.target.code, task.code)
    candidates.sort(key=priority)
    for task in candidates:
        if (person.job_code not in {job.value for job in definition.eligible_jobs}
                or task.target.code not in person.known_location_codes
                or Person.Role.STAFF not in (task.target.access_roles or
                                             [Person.Role.GUEST, Person.Role.STAFF])
                or StaffTaskResponse.objects.filter(
                    task=task, person=person, deferred_until__gt=run.simulation_time,
                ).exists()):
            continue
        route = route_between(graph, person.location.code, task.target.code)
        if route is None:
            continue
        if commitment == StaffWorkCommitmentName.VOLUNTARY:
            if not definition.allow_off_shift_volunteer:
                continue
        if not _staff_work_fits_task_window(
                person.staff_schedule_code, run.simulation_time,
                sum(leg["seconds"] for leg in route), run.guest_room_cleaning_seconds,
                StaffWorkName.GUEST_ROOM_CLEANING, run_schedule_for(run).staff_breaks):
            continue
        return task, route
    return None, None


def _resolve_staff_work_category_offer(offer, status, request, event=None):
    offer.status = status
    offer.active_key = None
    offer.resolved_by_decision = request
    if event is not None:
        offer.causal_event = event
    offer.save(update_fields=["status", "active_key", "resolved_by_decision", "causal_event"])
    if status == StaffWorkOfferStatusName.ACCEPTED.value:
        return
    definition = STAFF_WORK_DEFINITIONS[StaffWorkName(offer.template_code)]
    task_horizon = StaffTask.objects.filter(
        run=offer.run, code__in=offer.candidate_task_codes,
    ).aggregate(value=Max("expires_at"))["value"] or offer.created_at
    deferred_until = min(event.simulation_time + definition.review_interval_seconds
                         if event is not None else offer.run.simulation_time + definition.review_interval_seconds,
                         task_horizon)
    if deferred_until <= (event.simulation_time if event is not None else offer.run.simulation_time):
        return
    for participant in (offer.offered_by, offer.offered_to):
        current = StaffWorkOfferCooldown.objects.filter(
            run=offer.run, person=participant, template_code=offer.template_code,
        ).first()
        if current is not None:
            deferred_until = max(deferred_until, current.deferred_until)
        StaffWorkOfferCooldown.objects.update_or_create(
            run=offer.run, person=participant, template_code=offer.template_code,
            defaults={"deferred_until": deferred_until,
                      "causal_decision": request or offer.causal_decision,
                      "source_offer": offer},
        )


def _route_arrives_before_deadline(route, simulation_time, deadline_at):
    return (deadline_at is None
            or route is not None
            and simulation_time + sum(leg["seconds"] for leg in route) < deadline_at)


def _staff_task_shift_conflict(person, simulation_time, route, service_seconds, task_code=None,
                               break_windows=None):
    if person.role != Person.Role.STAFF or not person.staff_schedule_code:
        raise DecisionError("missing_staff_schedule", "Staff work requires a persisted shift assignment")
    schedule_code = StaffScheduleName(person.staff_schedule_code)
    if (task_code == StaffWorkName.GUEST_ROOM_CLEANING
            and not 21_600 <= simulation_time % 86_400 < 64_800):
        return StaffTaskOfferConflictName.STAFF_OFF_SHIFT
    _, duty_state, _ = staff_duty_context(schedule_code, simulation_time, break_windows)
    if duty_state == StaffDutyStateName.OFF_SHIFT:
        return StaffTaskOfferConflictName.STAFF_OFF_SHIFT
    travel_seconds = sum(leg["seconds"] for leg in route)
    if not _staff_work_fits_task_window(
            schedule_code, simulation_time, travel_seconds, service_seconds, task_code,
            break_windows):
        return StaffTaskOfferConflictName.INSUFFICIENT_SHIFT_TIME
    return None


def _paused_task_service_seconds(task, definition):
    activity = task.activities.filter(status=Activity.Status.INTERRUPTED).order_by("-id").first()
    if activity is None:
        return definition.duration_seconds
    return (activity.remaining_seconds if activity.stage == ActivityStageName.SERVICE.value
            else definition.duration_seconds)


def _frozen_offer_commitment(request, selected, definition):
    if selected.commitment is not None or selected.action != StaffTaskOfferActionName.ACCEPT:
        return selected.commitment
    frozen_duty_state = request.packet.get("person", {}).get("staff_profile", {}).get("duty_state")
    if frozen_duty_state == StaffDutyStateName.ON_SHIFT.value:
        return StaffWorkCommitmentName.SHIFT_DUTY
    if (frozen_duty_state == StaffDutyStateName.OFF_SHIFT.value
            and definition.allow_off_shift_volunteer):
        return StaffWorkCommitmentName.VOLUNTARY
    return None


def _record_staff_task_offer_conflict(run, task, person, request, sequence, selected, reason, actors):
    definition = STAFF_WORK_DEFINITIONS[StaffWorkName(task.template_code)]
    commitment = _frozen_offer_commitment(request, selected, definition)
    return WorldEvent.objects.create(
        run=run, sequence=sequence, simulation_time=run.simulation_time,
        kind=StaffWorkEventName.CLAIM_CONFLICT.value, actors=sorted(set(actors)), location=task.target,
        causal_event_sequence=task.causal_event.sequence if task.causal_event_id else None,
        causal_decision=request,
        payload={"task_id": task.code, "task_code": task.template_code,
                 "task_action": selected.action.value,
                 "commitment": commitment.value if commitment else None,
                 "conflict_reason": reason.value},
    )


def _eligible_staff_codes(run, definition):
    break_windows = run_schedule_for(run).staff_breaks
    candidates = run.people.filter(
        role=Person.Role.STAFF, job_code__in=[job.value for job in definition.eligible_jobs],
    ).order_by("code").values_list("code", "staff_schedule_code")
    return [code for code, schedule_code in candidates
            if schedule_code and staff_duty_context(schedule_code, run.simulation_time, break_windows)[1]
            == StaffDutyStateName.ON_SHIFT]


def _reception_desk_appears_unavailable(run, simulation_time):
    definition = STAFF_WORK_DEFINITIONS[StaffWorkName.RECEPTION_SERVICE]
    break_windows = run_schedule_for(run).staff_breaks
    staff = run.people.filter(
        role=Person.Role.STAFF, job_code__in=[job.value for job in definition.eligible_jobs],
    ).select_related("location").order_by("code")
    for person in staff:
        if (not person.staff_schedule_code
                or staff_duty_context(person.staff_schedule_code, simulation_time, break_windows)[1]
                != StaffDutyStateName.ON_SHIFT
                or person.location.code != definition.location_code):
            continue
        if Activity.objects.filter(run=run, person=person, status__in=OPEN_ACTIVITY_STATUSES).exists():
            continue
        return False
    return True


def _meal_occurrence_bounds(run, simulation_time, service_window, person):
    schedule = run_schedule_for(run)
    if MealWindowName(service_window) == MealWindowName.STAFF_BREAK:
        if not person.staff_schedule_code:
            raise DecisionError("invalid_meal_occurrence", "A staff meal must retain its scheduled break identity")
        interval = schedule.staff_breaks[StaffScheduleName(person.staff_schedule_code)]
    else:
        interval = schedule.meal_windows[MealWindowName(service_window).value]
    day_start = simulation_time - simulation_time % SECONDS_PER_DAY
    opening = day_start + interval.start_seconds
    closing = day_start + interval.end_seconds
    if not opening <= simulation_time < closing:
        raise DecisionError("invalid_meal_occurrence", "Meal request time is outside its persisted service window")
    return opening, closing


def _rostered_for_meal_task(person, task, break_windows):
    return bool(
        task.template_code == StaffWorkName.KITCHEN_PREPARATION.value
        and task.meal_window_open_at is not None
        and person.staff_schedule_code
        and staff_duty_context(person.staff_schedule_code, task.meal_window_open_at,
                               break_windows)[1] == StaffDutyStateName.ON_SHIFT
    )


def _ensure_meal_work(run):
    """Create bounded cook task opportunities for pending, unassigned meal demand."""
    break_windows = run_schedule_for(run).staff_breaks
    definition = STAFF_WORK_DEFINITIONS[StaffWorkName.KITCHEN_PREPARATION]
    all_qualified = list(run.people.select_related("supervisor", "location").filter(
        role=Person.Role.STAFF, job_code__in=[job.value for job in definition.eligible_jobs],
    ).order_by("code"))
    occupied = set(StaffTask.objects.filter(
        run=run, owner__isnull=False,
        status__in=(StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED),
    ).values_list("owner_id", flat=True))
    active_personal_activities = Activity.objects.filter(
        run=run, person__role=Person.Role.STAFF, status__in=OPEN_ACTIVITY_STATUSES,
    ).exclude(staff_task__isnull=False).only("person_id", "activity_code", "status", "wait_reason")
    for activity in active_personal_activities:
        try:
            can_interrupt = activity_is_interruptible(activity.activity_code, activity.status,
                                                       activity.wait_reason)
        except (KeyError, ValueError):
            can_interrupt = False
        if not can_interrupt:
            occupied.add(activity.person_id)
    next_task_sequence = (run.staff_tasks.count() + 1)
    next_event_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
    graph = _adjacency(run)
    newly_affected = set()
    demand_by_location = list(MealRequest.objects.filter(
        run=run, status=MealRequestStatusName.PENDING.value,
    ).values("service_location_id", "service_window", "occurrence_open_at", "occurrence_close_at").annotate(
        outstanding=Count("id"), oldest=Min("requested_at"),
    ).order_by("service_location_id", "occurrence_open_at", "service_window"))
    if not demand_by_location:
        return set()
    task_target = Location.objects.get(run=run, code=definition.location_code)
    for demand in demand_by_location:
        occurrence_open_at = demand["occurrence_open_at"]
        free_cooks = [person for person in all_qualified if person.pk not in occupied
                      and person.staff_schedule_code and (
                          staff_duty_context(person.staff_schedule_code, run.simulation_time,
                                             break_windows)[1] == StaffDutyStateName.ON_SHIFT
                          or (occurrence_open_at is not None
                              and staff_duty_context(person.staff_schedule_code,
                                                     occurrence_open_at,
                                                     break_windows)[1]
                              == StaffDutyStateName.ON_SHIFT)
                      )]
        if not free_cooks:
            continue
        service_location = Location.objects.get(pk=demand["service_location_id"])
        occurrence_filter = {
            "service_window": demand["service_window"],
            "occurrence_open_at": demand["occurrence_open_at"],
            "occurrence_close_at": demand["occurrence_close_at"],
        }
        available_tasks = list(StaffTask.objects.filter(
            run=run, template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            meal_service_location=service_location,
            meal_service_window=demand["service_window"],
            meal_window_open_at=demand["occurrence_open_at"],
            meal_window_close_at=demand["occurrence_close_at"],
            status__in=(StaffTask.Status.SCHEDULED, StaffTask.Status.AVAILABLE,
                        StaffTask.Status.OFFERED),
        ).order_by("code"))
        slots = max(0, len(free_cooks) - len(available_tasks))
        if slots == 0:
            continue
        claimed_tasks = list(StaffTask.objects.filter(
            run=run, template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            meal_service_location=service_location, owner__isnull=False,
            meal_service_window=demand["service_window"],
            meal_window_open_at=demand["occurrence_open_at"],
            meal_window_close_at=demand["occurrence_close_at"],
            status__in=(StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED),
        ).select_related("owner").order_by("code"))
        pending_requests = list(MealRequest.objects.filter(
            run=run, service_location=service_location,
            **occurrence_filter,
            status=MealRequestStatusName.PENDING.value,
        ).select_related("causal_event").order_by("sequence", "id"))
        covered_request_ids = {
            request.pk for request in pending_requests[:len(available_tasks) * run.meal_slot_capacity]
        }
        for claimed_task in claimed_tasks:
            free_slots = MealCookSlot.objects.filter(
                run=run, cook_id=claimed_task.owner_id,
                slot_number__lte=run.meal_slot_capacity,
                current_preparation__isnull=True,
            ).count()
            start_event = _meal_task_start_event(run, claimed_task)
            eligible_pending = [request for request in pending_requests
                                if request.pk not in covered_request_ids
                                and (start_event is None
                                     or request.causal_event.sequence < start_event.sequence)]
            covered_request_ids.update(request.pk for request in eligible_pending[:free_slots])
        uncovered_orders = max(0, len(pending_requests) - len(covered_request_ids))
        needed_tasks = ((uncovered_orders + run.meal_slot_capacity - 1)
                        // run.meal_slot_capacity)
        for _ in range(min(slots, needed_tasks)):
            task_code = f"{StaffWorkName.KITCHEN_PREPARATION.value}:{next_task_sequence:06}"
            now = run.simulation_time
            actors = set()
            for cook in free_cooks:
                actors.add(cook.code)
                if (cook.supervisor_id and cook.supervisor.staff_schedule_code
                        and staff_duty_context(cook.supervisor.staff_schedule_code, now, break_windows)[1]
                        != StaffDutyStateName.OFF_SHIFT):
                    actors.add(cook.supervisor.code)
            for cook in all_qualified:
                if (cook.staff_schedule_code
                        and staff_duty_context(cook.staff_schedule_code, now, break_windows)[1]
                        == StaffDutyStateName.OFF_SHIFT
                        and task_target.code in cook.known_location_codes
                        and Person.Role.STAFF in (task_target.access_roles or
                                                  [Person.Role.GUEST, Person.Role.STAFF])
                        and route_between(graph, cook.location.code, task_target.code) is not None):
                    actors.add(cook.code)
            available_event = WorldEvent.objects.create(
                run=run, sequence=next_event_sequence, simulation_time=now,
                kind=StaffWorkEventName.AVAILABLE.value, actors=sorted(actors),
                location=task_target,
                causal_event_sequence=MealRequest.objects.filter(
                    run=run, service_location=service_location,
                    status=MealRequestStatusName.PENDING.value,
                ).order_by("sequence", "id").values_list("causal_event__sequence", flat=True).first(),
                payload={"task_id": task_code,
                         "task_code": StaffWorkName.KITCHEN_PREPARATION.value,
                         "meal_service_location_id": service_location.code,
                         "meal_service_window": demand["service_window"],
                         "meal_window_open_at": demand["occurrence_open_at"],
                         "meal_window_close_at": demand["occurrence_close_at"],
                         "pending_orders": demand["outstanding"],
                         "oldest_wait_seconds": max(0, now - demand["oldest"]),
                         "available_at": now},
            )
            StaffTask.objects.create(
                run=run, code=task_code, template_code=StaffWorkName.KITCHEN_PREPARATION.value,
                status=StaffTask.Status.AVAILABLE,
                target=task_target, meal_service_location=service_location,
                meal_service_window=demand["service_window"],
                meal_window_open_at=demand["occurrence_open_at"],
                meal_window_close_at=demand["occurrence_close_at"],
                available_at=now, expires_at=max(now + definition.demand_expiry_seconds,
                                                  demand["occurrence_close_at"] or now),
                causal_event=available_event,
            )
            next_event_sequence += 1
            newly_affected.update(actors)
            next_task_sequence += 1
            slots -= 1
    return newly_affected


def _ensure_housekeeping_work(run):
    """Generate daily room obligations once from persisted occupancy and covered use."""
    from world.codex import HousekeepingDemandEventName
    now = run.simulation_time
    if (now % 86_400 != 21_600 or not run.events.filter(
            simulation_time=now, kind=HousekeepingDemandEventName.GENERATION_DUE.value).exists()):
        return [], set()
    same_tick_use_sequence = run.events.filter(
        simulation_time=now,
        kind__in=(PersonHistoryEventName.INITIALIZED.value, PersonHistoryEventName.ARRIVED.value),
        person__role=Person.Role.GUEST, location__party_code__gt="",
    ).aggregate(value=Max("sequence"))["value"] or 0
    history_complete = (run.history_contract_version == 1
                        and run.history_coverage_from is not None
                        and run.history_coverage_from <= LIVE_START
                        and run.history_coverage_through is not None
                        and run.history_coverage_through >= now
                        and run.history_coverage_through_sequence is not None
                        and run.history_coverage_through_sequence >= same_tick_use_sequence)
    created, actors = [], set()
    for room in Location.objects.filter(run=run).exclude(party_code="").order_by("code"):
        occupied = Person.objects.filter(run=run, role=Person.Role.GUEST, location=room).exists()
        last_clean = run.events.filter(kind=StaffWorkEventName.COMPLETED.value,
                                       location=room).order_by("-simulation_time", "-sequence").first()
        used = False
        if not occupied and history_complete:
            uses = run.events.filter(kind__in=(PersonHistoryEventName.INITIALIZED.value,
                                               PersonHistoryEventName.ARRIVED.value),
                                     person__role=Person.Role.GUEST, location=room)
            if last_clean:
                uses = uses.filter(Q(simulation_time__gt=last_clean.simulation_time)
                                   | Q(simulation_time=last_clean.simulation_time,
                                       sequence__gt=last_clean.sequence))
            used = uses.exists()
        if not occupied and not used:
            continue
        code = f"guest_room_cleaning:{room.code}:{now:010d}"
        if StaffTask.objects.filter(run=run, code=code).exists():
            continue
        old_tasks = list(StaffTask.objects.select_for_update().filter(
            run=run, target=room, template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        ).filter(Q(status__in=(StaffTask.Status.SCHEDULED, StaffTask.Status.AVAILABLE,
                               StaffTask.Status.OFFERED, StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED))
                 | Q(status=StaffTask.Status.EXPIRED, expires_at=now)).select_related("owner"))
        causal = None
        for old in old_tasks:
            causal = WorldEvent.objects.create(
                run=run, sequence=_next_event_sequence(run), simulation_time=now,
                kind=HousekeepingDemandEventName.MISSED.value,
                actors=[old.owner.code] if old.owner_id else [], location=room,
                payload={"task_id": old.code, "replacement_task_id": code,
                         "reason": "daily_demand_replaced"},
            )
            StaffWorkOffer.objects.filter(run=run, status=StaffWorkOfferStatusName.PENDING.value,
                                          candidate_task_codes__contains=[old.code]).update(
                status=StaffWorkOfferStatusName.EXPIRED.value, active_key=None)
            for visit in RoomVisitRequest.objects.select_for_update().filter(
                    task=old, status=RoomVisitRequest.Status.PENDING):
                visit.status = RoomVisitRequest.Status.CANCELLED
                visit.active_task = None
                visit.save(update_fields=["status", "active_task"])
                visit.responses.filter(status=RoomVisitResponse.Status.PENDING).update(
                    status=RoomVisitResponse.Status.IGNORED, responded_at=now)
            for activity in Activity.objects.select_for_update().filter(
                    staff_task=old, status__in=OPEN_ACTIVITY_STATUSES):
                activity.status = Activity.Status.CANCELLED
                activity.open_token = None
                activity.save(update_fields=["status", "open_token"])
                WorldEvent.objects.create(
                    run=run, person=activity.person, activity_pk=activity.pk,
                    sequence=_next_event_sequence(run), simulation_time=now,
                    kind=ActivityEventName.CANCELLED.value, actors=[activity.person.code], location=room,
                    causal_event_sequence=causal.sequence,
                    payload={"activity_id": str(activity.pk), "reason": "housekeeping_task_replaced"},
                )
            old.status = StaffTask.Status.EXPIRED
            old.owner = old.offered_by = old.offered_to = None
            old.offer_expires_at = old.review_at = None
            old.review_decision = None
            old.save(update_fields=["status", "owner", "offered_by", "offered_to",
                                    "offer_expires_at", "review_at", "review_decision"])
        break_windows = run_schedule_for(run).staff_breaks
        eligible_staff = []
        for candidate in Person.objects.filter(
                run=run, role=Person.Role.STAFF, job_code=StaffJobName.HOUSEKEEPER.value,
        ).select_related("supervisor").order_by("code"):
            if (not candidate.staff_schedule_code
                    or staff_duty_context(candidate.staff_schedule_code, now, break_windows)[1]
                    != StaffDutyStateName.ON_SHIFT):
                continue
            activities = Activity.objects.filter(
                run=run, person=candidate, status__in=OPEN_ACTIVITY_STATUSES,
            ).only("activity_code", "status", "wait_reason")
            if any(activity.activity_code == ActivityName.SLEEP.value
                   or not activity_is_interruptible(activity.activity_code, activity.status,
                                                    activity.wait_reason)
                   for activity in activities):
                continue
            eligible_staff.append(candidate)
        task_actors = {person.code for person in eligible_staff}
        task_actors.update(person.supervisor.code for person in eligible_staff if person.supervisor_id)
        event = WorldEvent.objects.create(
            run=run, sequence=_next_event_sequence(run), simulation_time=now,
            kind=StaffWorkEventName.AVAILABLE.value,
            actors=sorted(task_actors),
            location=room, causal_event_sequence=causal.sequence if causal else None,
            payload={"task_id": code, "task_code": StaffWorkName.GUEST_ROOM_CLEANING.value,
                     "available_at": now},
        )
        task = StaffTask.objects.create(
            run=run, code=code, template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.AVAILABLE, target=room, available_at=now,
            expires_at=now + 86_400, causal_event=event,
        )
        actors.update(event.actors)
        created.append(task)
    return created, actors


def _meal_task_start_event(run, task):
    return WorldEvent.objects.filter(
        run=run, kind=MealServiceEventName.PREPARATION_STARTED.value,
        payload__task_id=task.code,
    ).order_by("sequence").first()


def _assign_meal_preparations(run, task, source_event, decision=None, task_start_event=None):
    """Fill this accepted cook task's free slots with the oldest unassigned orders."""
    if (task.template_code != StaffWorkName.KITCHEN_PREPARATION.value
            or task.meal_service_location_id is None or task.owner_id is None):
        raise DecisionError("invalid_meal_task", "Meal preparation requires an owned kitchen task and service location")
    if source_event.run_id != run.pk:
        raise DecisionError("invalid_meal_start", "Meal preparation cause must belong to the active run")
    slots = list(MealCookSlot.objects.select_for_update().filter(
        run=run, cook_id=task.owner_id, slot_number__lte=run.meal_slot_capacity,
        current_preparation__isnull=True,
    ).order_by("slot_number")[:run.meal_slot_capacity])
    task_start_event = task_start_event or _meal_task_start_event(run, task)
    occurrence_filter = ({
        "service_window": task.meal_service_window,
        "occurrence_open_at": task.meal_window_open_at,
        "occurrence_close_at": task.meal_window_close_at,
    } if task.meal_service_window else {})
    pending_requests = MealRequest.objects.select_for_update().filter(
        run=run, service_location_id=task.meal_service_location_id,
        status=MealRequestStatusName.PENDING.value, **occurrence_filter,
    )
    if task_start_event is not None:
        pending_requests = pending_requests.filter(
            causal_event__sequence__lt=task_start_event.sequence,
        )
    available_preparations = list(MealPreparation.objects.select_for_update().filter(
        run=run, status=MealPreparationStatusName.PREPARING.value,
        active_request__isnull=False, occupied_slot__isnull=True,
        request__service_location_id=task.meal_service_location_id,
        **({f"request__{key}": value for key, value in occurrence_filter.items()}),
    ).select_related("request").order_by("sequence", "id")[:len(slots)])
    requests = list(pending_requests.order_by("sequence", "id")[:max(0, len(slots) - len(available_preparations))])
    if not requests and not available_preparations:
        return 0
    next_preparation_sequence = (run.meal_preparations.aggregate(value=Max("sequence"))["value"] or 0) + 1
    next_event_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
    assigned = 0
    for slot, preparation in zip(slots, available_preparations, strict=False):
        assignment_event = WorldEvent.objects.create(
            run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
            kind=MealServiceEventName.ORDER_ASSIGNED.value,
            actors=sorted({task.owner.code, preparation.request.person.code}),
            location=task.target, causal_event_sequence=preparation.causal_event.sequence,
            causal_decision=decision or task.causal_decision,
            payload={"request_id": preparation.request_id, "preparation_id": preparation.code,
                     "task_id": task.code, "cook_person_id": task.owner.code,
                     "slot_number": slot.slot_number, "takeover": True,
                     "due_at": preparation.due_at},
        )
        preparation.task = task
        preparation.slot = slot
        preparation.causal_event = assignment_event
        preparation.save(update_fields=["task", "slot", "causal_event"])
        slot.current_preparation = preparation
        slot.save(update_fields=["current_preparation"])
        assigned += 1
        next_event_sequence += 1
    for slot, request in zip(slots[assigned:], requests, strict=False):
        assignment_event = WorldEvent.objects.create(
            run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
            kind=MealServiceEventName.ORDER_ASSIGNED.value,
            actors=sorted({task.owner.code, request.person.code}),
            location=task.target, causal_event_sequence=request.causal_event.sequence,
            causal_decision=decision or task.causal_decision,
            payload={"request_id": request.pk, "task_id": task.code,
                     "cook_person_id": task.owner.code, "slot_number": slot.slot_number,
                     "preparation_seconds": run.meal_preparation_seconds,
                     "service_location_id": request.service_location.code},
        )
        preparation = MealPreparation.objects.create(
            run=run, code=f"meal-preparation:{next_preparation_sequence:06}",
            sequence=next_preparation_sequence, request=request, task=task, slot=slot,
            active_request=request,
            status=MealPreparationStatusName.PREPARING.value,
            started_at=run.simulation_time,
            due_at=run.simulation_time + run.meal_preparation_seconds,
            duration_seconds=run.meal_preparation_seconds,
            remaining_seconds=run.meal_preparation_seconds,
            causal_event=assignment_event,
        )
        slot.current_preparation = preparation
        slot.save(update_fields=["current_preparation"])
        request.status = MealRequestStatusName.PREPARING.value
        request.save(update_fields=["status"])
        next_preparation_sequence += 1
        next_event_sequence += 1
        assigned += 1
    return assigned


def _apply_meal_preparation_started(run, task, source_event):
    if task.template_code != StaffWorkName.KITCHEN_PREPARATION.value:
        return 0
    if (source_event.run_id != run.pk
            or source_event.kind != MealServiceEventName.PREPARATION_STARTED.value
            or source_event.payload.get("task_id") != task.code):
        raise DecisionError("invalid_meal_start", "Cook work must start its linked meal preparation")
    task_start_event = _meal_task_start_event(run, task)
    return _assign_meal_preparations(
        run, task, source_event, task.causal_decision, task_start_event,
    )


def _apply_meal_preparation_boundary(run, result, tasks, activities, persisted_events):
    """Persist independent order completions, pause unfinished work, then refill FIFO slots."""
    preparations = {item.code: item for item in MealPreparation.objects.select_for_update().filter(
        run=run,
    ).select_related("request__person", "request__service_location", "slot__cook", "task")}
    pause_task_codes = {item["task_id"] for item in result["events"]
                        if item["kind"] == StaffWorkEventName.PAUSED.value}
    ready_by_task = {}
    completed_cook_codes = set()
    for item in result.get("meal_preparations", []):
        preparation = preparations.get(item["id"])
        if preparation is None:
            raise DecisionError("unknown_meal_preparation", "A completed order has no persisted preparation")
        if item["status"] in (MealPreparationStatusName.COMPLETE.value,
                               MealPreparationStatusName.FAILED.value):
            if preparation.status != MealPreparationStatusName.PREPARING.value:
                raise DecisionError("stale_meal_preparation", "A meal preparation completed from a non-active state")
            source_kind = (MealServiceEventName.ORDER_READY.value
                           if item["status"] == MealPreparationStatusName.COMPLETE.value
                           else MealServiceEventName.PREPARATION_BURNT.value)
            source_event = next((event for event in persisted_events.values()
                                 if event.kind == source_kind
                                 and event.payload.get("preparation_id") == preparation.code), None)
            if source_event is None or source_event.simulation_time != result["simulation_time"]:
                raise ValueError("An order completion needs its same-boundary persisted event")
            completed = item["status"] == MealPreparationStatusName.COMPLETE.value
            preparation.status = item["status"]
            preparation.completed_at = item.get("completed_at")
            preparation.due_at = item.get("completed_at", result["simulation_time"])
            preparation.remaining_seconds = 0
            preparation.active_request = None
            preparation.save(update_fields=["status", "completed_at", "due_at", "remaining_seconds",
                                            "active_request"])
            slot = MealCookSlot.objects.select_for_update().filter(
                current_preparation=preparation,
            ).first()
            if slot is not None:
                slot.current_preparation = None
                slot.save(update_fields=["current_preparation"])
            request = preparation.request
            if completed:
                request.status = MealRequestStatusName.READY.value
                request.ready_at = item["completed_at"]
                request.save(update_fields=["status", "ready_at"])
                ready_by_task.setdefault(preparation.task.code, source_event)
            else:
                request.status = MealRequestStatusName.PENDING.value
                request.ready_at = None
                request.save(update_fields=["status", "ready_at"])
        elif preparation.status == MealPreparationStatusName.PREPARING.value:
            preparation.remaining_seconds = item["remaining_seconds"]
            preparation.save(update_fields=["remaining_seconds"])

    for task_code, source_event in sorted(ready_by_task.items()):
        task = tasks[task_code]
        if task.status == StaffTask.Status.CLAIMED and task_code not in pause_task_codes:
            _assign_meal_preparations(
                run, task, source_event, task.causal_decision,
                _meal_task_start_event(run, task),
            )

    for task_code, source_event in sorted(ready_by_task.items()):
        task = tasks[task_code]
        if task.status != StaffTask.Status.CLAIMED or task_code in pause_task_codes:
            continue
        active_preparations = MealPreparation.objects.filter(
            run=run, task=task,
            status__in=(MealPreparationStatusName.PREPARING.value, MealPreparationStatusName.PAUSED.value),
        ).exists()
        pending_orders = MealRequest.objects.filter(
            run=run, service_location=task.meal_service_location,
            status=MealRequestStatusName.PENDING.value,
        )
        task_start_event = _meal_task_start_event(run, task)
        if task_start_event is not None:
            pending_orders = pending_orders.filter(
                causal_event__sequence__lt=task_start_event.sequence,
            )
        pending_orders = pending_orders.exists()
        if active_preparations or pending_orders:
            continue
        activity = next((candidate for candidate in activities.values()
                         if candidate.staff_task_id == task.pk
                         and candidate.status == Activity.Status.RUNNING), None)
        if activity is None:
            raise DecisionError("missing_cook_activity", "An empty cook commitment must have its active work activity")
        cook_person = task.owner
        cook_code = cook_person.code
        completed_cook_codes.add(cook_code)
        activity.status = Activity.Status.COMPLETE
        activity.completed_at = result["simulation_time"]
        activity.due_at = result["simulation_time"]
        activity.remaining_seconds = 0
        activity.open_token = None
        activity.save(update_fields=["status", "completed_at", "due_at", "remaining_seconds", "open_token"])
        task.status = StaffTask.Status.COMPLETE
        task.owner = None
        task.completed_at = result["simulation_time"]
        task.save(update_fields=["status", "owner", "completed_at"])
        event_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
        completion = WorldEvent.objects.create(
            run=run, person=cook_person, activity_pk=activity.pk,
            sequence=event_sequence, simulation_time=result["simulation_time"],
            kind=StaffWorkEventName.COMPLETED.value, actors=[cook_code],
            location=task.target, causal_event_sequence=source_event.sequence,
            causal_decision=task.causal_decision,
            payload={"activity_id": activity.pk, "task_id": task.code, "task_code": task.template_code,
                     "outcome": STAFF_WORK_DEFINITIONS[StaffWorkName(task.template_code)].completion_outcome},
        )
        activity_event = WorldEvent.objects.create(
            run=run, person=cook_person, activity_pk=activity.pk,
            sequence=event_sequence + 1, simulation_time=result["simulation_time"],
            kind=ActivityEventName.COMPLETED.value, actors=[cook_code],
            location=task.target, causal_event_sequence=completion.sequence,
            causal_decision=task.causal_decision,
            payload={"activity_id": activity.pk, "activity_code": task.template_code,
                     "location_id": task.target.code},
        )
        persisted_events[completion.sequence] = completion
        persisted_events[activity_event.sequence] = activity_event
    return completed_cook_codes


def _lock_run_and_decision(decision_id, *, runtime_owner_id=None, fencing_generation=None):
    run_id = DecisionRequest.objects.filter(pk=decision_id).values_list(
        "boundary__run_id", flat=True,
    ).get()
    run = Run.objects.select_for_update().get(pk=run_id)
    if runtime_owner_id is not None:
        from world.run_runtime_commands import assert_run_lease_locked

        assert_run_lease_locked(run_id, runtime_owner_id, fencing_generation)
    decision = DecisionRequest.objects.select_for_update().select_related(
        "boundary__run",
    ).get(pk=decision_id)
    return run, decision


def _claim_decision(decision_id, *, runtime_owner_id=None, fencing_generation=None):
    token = str(uuid.uuid4())
    now = timezone.now()
    with transaction.atomic():
        run, decision = _lock_run_and_decision(
            decision_id, runtime_owner_id=runtime_owner_id,
            fencing_generation=fencing_generation,
        )
        if run.provider_attempt_contract_version == 1 and (
                runtime_owner_id is None or fencing_generation is None):
            raise ProviderAttemptHistoryError("Versioned decision claims require a fenced Run owner")
        if decision.status in (DecisionRequest.Status.ANSWERED, DecisionRequest.Status.APPLIED):
            return None
        if run.provider_attempt_contract_version == 1 and decision.provider_invocations.filter(
                submissions__status__in=(ProviderSubmission.Status.STARTED,
                                         ProviderSubmission.Status.AMBIGUOUS),
        ).exists():
            raise DecisionError(
                "ambiguous_provider_outcome",
                "A prior provider submission may have been delivered; decision recovery requires a separate protocol",
            )
        stale_claim = (decision.status == DecisionRequest.Status.CLAIMED
                       and (decision.claimed_at is None
                            or decision.claimed_at < now - DECISION_CLAIM_LEASE))
        if decision.status == DecisionRequest.Status.CLAIMED and not stale_claim:
            return None
        if stale_claim and run.provider_attempt_contract_version == 1:
            stale_invocation = decision.provider_invocations.filter(
                claim_token=decision.claim_token,
            ).first()
            if stale_invocation is not None and not stale_invocation.submissions.exists():
                stale_invocation.status = ProviderInvocation.Status.FAILED
                stale_invocation.resolution_code = "stale_claim_before_submission"
                stale_invocation.error_category = "provider_error"
                stale_invocation.completed_at = now
                stale_invocation.save(update_fields=(
                    "status", "resolution_code", "error_category", "completed_at",
                ))
        decision.status = DecisionRequest.Status.CLAIMED
        decision.claim_token = token
        decision.claimed_at = now
        decision.attempt_count += 1
        decision.error_code = ""
        decision.save(update_fields=["status", "claim_token", "claimed_at", "attempt_count", "error_code"])
        if run.provider_attempt_contract_version == 1:
            create_decision_invocation_locked(
                run, decision, owner_generation=fencing_generation, claim_token=token,
            )
    return token


def _decision_claim_state(decision, now=None):
    now = now or timezone.now()
    age = (max(0, int((now - decision.claimed_at).total_seconds()))
           if decision.claimed_at is not None else None)
    stale = (decision.status == DecisionRequest.Status.CLAIMED
             and (decision.claimed_at is None or now - decision.claimed_at > DECISION_CLAIM_LEASE))
    return age, stale


def _release_room_visit_task(run, visit, causal_decision):
    _release_cleaning_task(run, visit.task, visit.requester, causal_decision)


def _cleaning_window_open(simulation_time):
    return 21_600 <= simulation_time % 86_400 < 64_800


def _release_cleaning_task(run, task, requester, causal_decision):
    definition = STAFF_WORK_DEFINITIONS[StaffWorkName(task.template_code)]
    task.status = StaffTask.Status.EXPIRED if task.expires_at <= run.simulation_time else StaffTask.Status.AVAILABLE
    task.owner = None
    task.review_at = None
    task.review_decision = None
    task.save(update_fields=["status", "owner", "review_at", "review_decision"])
    if task.status == StaffTask.Status.AVAILABLE:
        review_at = min(run.simulation_time + definition.review_interval_seconds, task.expires_at)
        StaffTaskResponse.objects.update_or_create(
            task=task, person=requester,
            defaults={"deferred_until": review_at, "causal_decision": causal_decision},
        )


def _record_cleaning_window_skip(run, *, requester, task, activity, causal_event, visit=None,
                                 causal_decision=None, record_activity_transition=True):
    """Close a housekeeping approach that can no longer start during the work window."""
    if visit is not None:
        visit.status = RoomVisitRequest.Status.RESOLVED
        visit.active_task = None
        visit.save(update_fields=["status", "active_task"])
    activity.status = Activity.Status.CANCELLED
    activity.remaining_seconds = 0
    activity.resource_requested_at = None
    activity.open_token = None
    activity.save(update_fields=["status", "remaining_seconds", "resource_requested_at", "open_token"])
    _release_cleaning_task(run, task, requester, causal_decision)
    sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
    skipped = WorldEvent.objects.create(
        run=run, sequence=sequence, simulation_time=run.simulation_time,
        kind=RoomVisitEventName.SKIPPED.value, actors=[requester.code], location=task.target,
        causal_event_sequence=causal_event.sequence, causal_decision=causal_decision,
        payload={"request_id": visit.code if visit is not None else None,
                 "task_id": task.code, "activity_id": str(activity.pk),
                 "reason": "cleaning_window_closed", "outcome": "cleaning_window_closed"},
    )
    if record_activity_transition:
        WorldEvent.objects.create(
            run=run, person=requester, activity_pk=activity.pk, sequence=sequence + 1,
            simulation_time=run.simulation_time, kind=ActivityEventName.CANCELLED.value,
            actors=[requester.code], location=requester.location,
            causal_event_sequence=skipped.sequence, causal_decision=causal_decision,
            payload={"activity_id": activity.pk, "from_status": Activity.Status.WAITING_ACCESS,
                     "to_status": Activity.Status.CANCELLED,
                     "reason_code": "cleaning_window_closed"},
        )
    return skipped


def _choose_provider(provider, packet):
    if inspect.iscoroutinefunction(provider.choose):
        return async_to_sync(provider.choose)(packet)
    return provider.choose(packet)


def _decision_provider_code(provider, run):
    try:
        return DecisionProviderCode(provider.name)
    except ValueError:
        return DecisionProviderCode(run.provider)


def _provider_usage(usage):
    if not isinstance(usage, dict):
        return None
    input_tokens = usage.get("input_tokens")
    output_tokens = usage.get("output_tokens", 0)
    if (not isinstance(input_tokens, int) or isinstance(input_tokens, bool) or input_tokens < 0
            or not isinstance(output_tokens, int) or isinstance(output_tokens, bool) or output_tokens < 0):
        return None
    return ProviderUsage(input_tokens=input_tokens, output_tokens=output_tokens)


def _provider_attempt_outcome(error_code):
    if error_code in {"context_limit", "local_context_limit"}:
        return ProviderAttemptOutcome.CONTEXT_LIMIT
    if error_code == "local_context_unverified":
        return ProviderAttemptOutcome.CONTEXT_UNVERIFIED
    if error_code == "local_model_missing":
        return ProviderAttemptOutcome.MODEL_MISSING
    if error_code == "local_version_unsupported":
        return ProviderAttemptOutcome.UNSUPPORTED_VERSION
    if error_code in {"local_model_unsupported", "local_template_unsupported"}:
        return ProviderAttemptOutcome.UNSUPPORTED_PROFILE
    if error_code == "local_choice_limit":
        return ProviderAttemptOutcome.CHOICE_LIMIT
    if error_code in {"invalid_answer", "invalid_packet", "local_invalid_response"}:
        return ProviderAttemptOutcome.INVALID_ANSWER
    if error_code == "provider_deadline_exceeded":
        return ProviderAttemptOutcome.DEADLINE_EXCEEDED
    return ProviderAttemptOutcome.UNAVAILABLE


def _provider_success_evidence(provider, answer, evidence, elapsed_ms, run):
    try:
        return DecisionProviderEvidence.model_validate(evidence).model_dump(mode="json")
    except (ValidationError, TypeError):
        code = _decision_provider_code(provider, run)
        usage = _provider_usage(answer.usage)
        attempt = ProviderAttempt(
            provider=code, model=answer.model, outcome=ProviderAttemptOutcome.ANSWERED,
            elapsed_ms=elapsed_ms, usage=usage, probabilities=answer.probabilities,
        )
        winner = ProviderWinner(provider=code, model=answer.model, usage=usage,
                                probabilities=answer.probabilities)
        return DecisionProviderEvidence(requested_provider=code, attempts=[attempt], winner=winner).model_dump(mode="json")


def _provider_failure_evidence(provider, error, elapsed_ms, run):
    if error.provider_evidence is not None:
        try:
            return DecisionProviderEvidence.model_validate(error.provider_evidence).model_dump(mode="json")
        except (ValidationError, TypeError):
            pass
    code = _decision_provider_code(provider, run)
    attempt = ProviderAttempt(
        provider=code, model=getattr(provider, "model", None),
        outcome=_provider_attempt_outcome(error.code), elapsed_ms=elapsed_ms,
        error_code=error.code,
    )
    return DecisionProviderEvidence(requested_provider=code, attempts=[attempt],
                                    winner=None).model_dump(mode="json")


def _resolve_one(decision_id, provider, *, runtime_owner_id=None, fencing_generation=None):
    decision = DecisionRequest.objects.select_related("person", "boundary__run").get(pk=decision_id)
    token = _claim_decision(
        decision.id, runtime_owner_id=runtime_owner_id,
        fencing_generation=fencing_generation,
    )
    if token is None:
        return False
    recorder = None
    if decision.boundary.run.provider_attempt_contract_version == 1:
        invocation = ProviderInvocation.objects.get(
            decision_request=decision, claim_token=token,
        )
        recorder = ProviderAttemptRecorder(invocation, runtime_owner_id, fencing_generation)
    provider_started = time.perf_counter()
    try:
        packet = DecisionPacket.model_validate(decision.packet)
        with bind_provider_attempt_recorder(recorder, task=ProviderSubmission.Task.PERSON_DECISION):
            answer, evidence = _choose_provider(provider, packet)
        evidence = _provider_success_evidence(
            provider, answer, evidence, int((time.perf_counter() - provider_started) * 1_000),
            decision.boundary.run,
        )
    except (DecisionError, ValidationError) as error:
        if isinstance(error, ValidationError):
            error_code = "invalid_packet"
            provider_error = DecisionError(error_code, "Frozen decision packet is invalid")
            provider_error.provider_evidence = None
        else:
            provider_error = error
        failure_evidence = _provider_failure_evidence(
            provider, provider_error, int((time.perf_counter() - provider_started) * 1_000),
            decision.boundary.run,
        )
        with transaction.atomic():
            _, current = _lock_run_and_decision(
                decision.id, runtime_owner_id=runtime_owner_id,
                fencing_generation=fencing_generation,
            )
            if current.claim_token != token or current.status != DecisionRequest.Status.CLAIMED:
                raise DecisionError("stale_claim", "Decision request ownership changed while Jev was responding")
            current.status = DecisionRequest.Status.FAILED
            current.error_code = provider_error.code
            current.provider_evidence = failure_evidence
            current.save(update_fields=["status", "error_code", "provider_evidence"])
            if recorder is not None:
                recorder.finish_invocation_locked(
                    status=(ProviderInvocation.Status.AMBIGUOUS
                            if recorder.has_ambiguous_submission()
                            else ProviderInvocation.Status.FAILED),
                    error_code=provider_error.code,
                    resolution_code=("ambiguous_submission" if recorder.has_ambiguous_submission()
                                     else "provider_failure"),
                )
        raise
    with transaction.atomic():
        _, decision = _lock_run_and_decision(
            decision.id, runtime_owner_id=runtime_owner_id,
            fencing_generation=fencing_generation,
        )
        if decision.claim_token != token or decision.status != DecisionRequest.Status.CLAIMED:
            raise DecisionError("stale_claim", "Decision request ownership changed while Jev was responding")
        decision.answer = answer.model_dump(mode="json")
        decision.provider_evidence = evidence
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "provider_evidence", "status"])
        if recorder is not None:
            recorder.finish_invocation_locked(
                status=ProviderInvocation.Status.COMPLETED,
                resolution_code=("provider_answered" if recorder.has_submissions()
                                 else "no_provider_call"),
                answer_persisted=True,
            )
    return True


def _water_travel_target_and_route(run, person, option, graph):
    target = Location.objects.filter(run=run, code=option.target_location_id).first()
    evidence = Evidence.objects.select_related("event").filter(
        pk=option.water_source_evidence_id, run=run, owner=person,
        subject_kind=EvidenceSubjectKind.EVENT.value,
        predicate=EvidencePredicate.ACTIVITY_OUTCOME.value,
        kind=EvidenceKind.EXPERIENCED.value,
        value__activity_code=ActivityName.DRINK_WATER.value,
        value__outcome=ActivityExperienceOutcome.COMPLETED.value,
        event__sequence=option.water_source_event_sequence,
        event__kind=ActivityEventName.COMPLETED.value,
    ).first()
    source_activity = (Activity.objects.select_related("target").filter(
        run=run, pk=int(evidence.subject_code), person=person,
        activity_code=ActivityName.DRINK_WATER.value, status=Activity.Status.COMPLETE,
    ).first() if evidence is not None and evidence.subject_code.isdigit() else None)
    drink_definition = ACTIVITY_DEFINITIONS[ActivityName.DRINK_WATER]
    valid = (target is not None and evidence is not None and evidence.event is not None
             and source_activity is not None and source_activity.target_id == target.pk
             and source_activity.completed_at == evidence.learned_at
             and person.code in evidence.event.actors
             and evidence.event.simulation_time == evidence.learned_at
             and evidence.event.payload.get("activity_id") in (source_activity.pk, str(source_activity.pk))
             and evidence.event.payload.get("activity_code") == ActivityName.DRINK_WATER.value
             and evidence.value.get("target_location_code") == target.code
             and target.run_id == run.pk
             and ActivityName.DRINK_WATER.value in target.activities
             and option.target_location_id in person.known_location_codes
             and pressure_decimal(person.thirst)
             >= pressure_decimal(PRESSURE_DEFINITIONS[PressureName.THIRST].offers_at)
             and any(context.role == person.role and context.settings
                     for context in drink_definition.eligible_contexts
                     if SettingName(target.setting) in context.settings)
             and person.role in (target.access_roles or [Person.Role.GUEST, Person.Role.STAFF])
             and not (person.role == Person.Role.GUEST and target.party_code
                      and target.party_code != person.party_code))
    if not valid:
        raise DecisionError("stale_water_source", "The frozen water source or its owner evidence is no longer valid")
    personal_room_code = (StaffRoomAllocation.objects.filter(run=run, person=person)
                          .values_list("room__code", flat=True).first()
                          if person.role == Person.Role.STAFF else None)
    if (not personal_room_use_allowed(
            role=person.role, party_code=person.party_code or None,
            location=_location_state(target), personal_room_code=personal_room_code)
            or (person.role == Person.Role.STAFF and target.sleeping_capacity is not None)):
        raise DecisionError("stale_water_source_access", "The frozen water source is no longer accessible")
    route = route_between(graph, person.location.code, target.code)
    frozen_route = [leg.model_dump() for leg in option.water_route]
    current_route = []
    current_code = person.location.code
    for leg in route or []:
        current_route.append({"origin_location_id": current_code,
                              "destination_location_id": leg["to"],
                              "travel_seconds": leg["seconds"]})
        current_code = leg["to"]
    if route is None or not route or current_route != frozen_route:
        raise DecisionError("stale_water_route", "The frozen water-source route is no longer current")
    return target, route


def _apply_registered_activity_action(selected, context):
    """Execute an ordinary activity through its catalog-registered domain handler."""
    if not isinstance(selected, DecisionOption):
        raise DecisionError("invalid_action_payload", "Activity handler requires a DecisionOption")

    run = context["run"]
    request = context["request"]
    packet = context["packet"]
    person = context["person"]
    graph = context["graph"]
    water_travel_route = context["water_travel_route"]
    option_payload = context["option_payload"]
    retry_person_codes = context["retry_person_codes"]
    next_event_sequence = context["next_event_sequence"]
    next_activity_sequence = context["next_activity_sequence"]
    created = context["created"]

    if isinstance(selected, PreServiceMealWaitOption):
        schedule = run_schedule_for(run)
        opening = next_meal_opening_after(run.simulation_time, schedule.meal_windows)
        restaurant = Location.objects.filter(run=run, code="restaurant").first()
        deferral = person.pressure_deferrals.get(PressureName.HUNGER.value)
        deferral_review_at = (deferral.get("review_at") if isinstance(deferral, dict)
                              else getattr(deferral, "review_at", None))
        if (person.role != Person.Role.GUEST
                or pressure_decimal(person.hunger)
                < pressure_decimal(PRESSURE_DEFINITIONS[PressureName.HUNGER].offers_at)
                or (deferral_review_at is not None and deferral_review_at > run.simulation_time)
                or schedule.pre_service_meal_wait_lead_seconds == 0
                or opening is None
                or (selected.opening_at, selected.service_window) != opening
                or selected.opening_at - run.simulation_time
                > schedule.pre_service_meal_wait_lead_seconds
                or meal_window_at(run.simulation_time, schedule.meal_windows) is not None
                or restaurant is None or selected.target_location_id != restaurant.code
                or selected.service_location_code != restaurant.code
                or ActivityName.EAT.value not in restaurant.activities
                or person.location_id is None
                or restaurant.code not in person.known_location_codes
                or Person.Role.GUEST not in (restaurant.access_roles or [Person.Role.GUEST, Person.Role.STAFF])
                or route_between(graph, person.location.code, restaurant.code) is None):
            raise DecisionError("stale_pre_service_meal_wait",
                                "The scheduled opening or restaurant route is no longer eligible")

    person.intention = selected.intention_code.value
    pressure = ACTIVITY_DEFINITIONS[ActivityName(selected.activity_code)].pressure.value
    if pressure in person.pressure_deferrals:
        person.pressure_deferrals = {
            key: value for key, value in person.pressure_deferrals.items() if key != pressure
        }
    person.save(update_fields=["intention", "pressure_deferrals"])
    deferred_task_ids = set()
    for task_option in (option for option in packet.options
                        if isinstance(option, StaffWorkOption)
                        and option.action == StaffWorkActionName.ACCEPT):
        option_task_ids = (task_option.candidate_task_ids if task_option.candidate_task_ids
                           else [task_option.task_id])
        for option_task_id in option_task_ids:
            if option_task_id in deferred_task_ids:
                continue
            deferred_task_ids.add(option_task_id)
            if option_task_id != getattr(selected, "task_id", None):
                if task_option.commitment != StaffWorkCommitmentName.SHIFT_DUTY:
                    continue
                activity_definition = ACTIVITY_DEFINITIONS[ActivityName(selected.activity_code)]
                if not activity_definition.may_precede_due_work:
                    raise DecisionError(
                        "duty_option_conflict",
                        "A personal activity cannot postpone suitable work during this shift",
                    )
                task = StaffTask.objects.select_related("target").get(
                    run=run, code=option_task_id)
                _validate_staff_task_scope(run, person, task)
                target_code = selected.target_location_id or person.location.code
                route = route_between(graph, person.location.code, target_code)
                if route is None:
                    raise DecisionError("infeasible_choice", "The selected activity is unreachable")
                elapsed_before_reconsideration = (
                    sum(leg["seconds"] for leg in route) + selected.estimated_duration_seconds
                )
                review_at = min(run.simulation_time + max(1, elapsed_before_reconsideration),
                                task.expires_at)
                StaffTaskResponse.objects.update_or_create(
                    task=task, person=person,
                    defaults={"deferred_until": review_at, "causal_decision": request},
                )
                WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                    kind=StaffWorkEventName.DEFERRED.value, actors=[person.code],
                    location=task.target,
                    causal_event_sequence=(task.causal_event.sequence
                                           if task.causal_event_id else None),
                    causal_decision=request,
                    payload={"task_id": task.code, "task_code": task.template_code,
                             "task_action": StaffWorkActionName.DEFER.value,
                             "deferred_until": review_at,
                             "activity_code": selected.activity_code,
                             "activity_and_travel_seconds": elapsed_before_reconsideration},
                )
                next_event_sequence += 1

    if selected.kind != "continue":
        target_code = selected.target_location_id or person.location.code
        target = Location.objects.get(run=run, code=target_code)
        route = (water_travel_route if selected.kind == "travel_to_water" else
                 route_between(graph, person.location.code, target.code))
        if route is None:
            raise DecisionError("infeasible_choice", "The frozen target is no longer reachable")
        if selected.interrupts_activity is not None:
            _interrupt_for_decision(
                run=run, person=person, request=request,
                context=selected.interrupts_activity, sequence=next_event_sequence,
            )
            next_event_sequence += 1
        stage = ActivityStageName.TRAVEL.value if route else ActivityStageName.SERVICE.value
        remaining = route[0]["seconds"] if route else selected.estimated_duration_seconds
        Activity.objects.create(
            run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=selected.activity_code,
            status=Activity.Status.RUNNING, origin=person.location, target=target,
            route=route, route_index=0, stage=stage, created_sequence=next_activity_sequence,
            started_at=run.simulation_time, due_at=run.simulation_time + remaining,
            duration_seconds=selected.estimated_duration_seconds, remaining_seconds=remaining,
            service_window_code=(selected.service_window.value if selected.service_window else ""),
            open_token=person.code, causal_decision=request,
        )
        next_activity_sequence += 1
        created += 1
    option_payload.update({"intention": person.intention,
                           "activity_code": selected.activity_code})
    return {"next_event_sequence": next_event_sequence,
            "next_activity_sequence": next_activity_sequence,
            "created": created,
            "retry_person_codes": retry_person_codes}


DOMAIN_CATALOG.register_handler("activity_action_handler", _apply_registered_activity_action)
DOMAIN_CATALOG.validate(require_handlers=True)


def _apply_boundary(boundary_id, domain_catalog=None, *, runtime_owner_id=None,
                    fencing_generation=None, command_id=None):
    catalog = domain_catalog or DOMAIN_CATALOG
    with transaction.atomic():
        # Match command admission's lock order so both paths serialize on the Run first.
        boundary_run_id = Boundary.objects.filter(pk=boundary_id).values_list("run_id", flat=True).get()
        run = Run.objects.select_for_update().get(pk=boundary_run_id)
        boundary = Boundary.objects.select_for_update().select_related("run").get(pk=boundary_id)
        if runtime_owner_id is not None:
            from world.run_runtime_commands import assert_run_lease_locked
            assert_run_lease_locked(run.pk, runtime_owner_id, fencing_generation)
        _require_provider_attempt_owner(
            run, runtime_owner_id, fencing_generation, operation="boundary application",
        )
        _require_current_ruleset(run)
        staff_break_windows = run_schedule_for(run).staff_breaks
        if boundary.status == Boundary.Status.APPLIED:
            raise DecisionError("already_applied", "This decision boundary was already applied")
        decisions = list(boundary.decisions.select_related(
            "person", "person__location", "person__supervisor").order_by("person_id"))
        if not decisions or any(item.status != DecisionRequest.Status.ANSWERED for item in decisions):
            return 0
        room_conflicts = []
        for request in decisions:
            packet = DecisionPacket.model_validate(request.packet)
            selected = next((option for option in packet.options
                             if option.id == request.answer.get("option_id")), None)
            if not isinstance(selected, DecisionOption):
                continue
            target_code = selected.target_location_id or request.person.location.code
            target = Location.objects.filter(run=run, code=target_code).first()
            personal_room_code = (StaffRoomAllocation.objects.filter(
                run=run, person=request.person,
            ).values_list("room__code", flat=True).first()
                if request.person.role == Person.Role.STAFF else None)
            if target and not personal_room_use_allowed(
                    role=request.person.role, party_code=request.person.party_code or None,
                    location=_location_state(target), personal_room_code=personal_room_code):
                room_conflicts.append(request.person.code)
            elif (target is not None and request.person.role == Person.Role.STAFF
                  and target.sleeping_capacity is not None
                  and selected.activity_code != ActivityName.SLEEP.value):
                room_conflicts.append(request.person.code)
        if room_conflicts:
            boundary.status = Boundary.Status.STALE
            boundary.save(update_fields=["status"])
            freeze_decisions(
                run, person_codes=room_conflicts, domain_catalog=catalog,
                runtime_owner_id=runtime_owner_id, fencing_generation=fencing_generation,
            )
            return -1
        if boundary.base_revision != run.revision:
            boundary.status = Boundary.Status.STALE
            boundary.save(update_fields=["status"])
            freeze_decisions(run, person_codes=[item.person.code for item in decisions],
                             domain_catalog=catalog, runtime_owner_id=runtime_owner_id,
                             fencing_generation=fencing_generation)
            return -2
        graph = _adjacency(run)
        next_activity_sequence = (run.activities.aggregate(value=Max("created_sequence"))["value"] or 0) + 1
        first_new_activity_sequence = next_activity_sequence
        next_event_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
        activity_state_before = {
            item.pk: {"status": item.status, "stage": item.stage, "wait_reason": item.wait_reason}
            for item in run.activities.only("id", "status", "stage", "wait_reason")
        }
        activity_history_causes = {}
        created = 0
        retry_person_codes = set()
        touched_room_visits = set()
        reception_queue_changed = False
        for request in decisions:
            packet = DecisionPacket.model_validate(request.packet)
            selected = next((option for option in packet.options if option.id == request.answer["option_id"]), None)
            if selected is None:
                raise DecisionError("invalid_answer", "Stored answer no longer matches frozen options")
            person = request.person
            if (packet.decision_envelope is not None
                    and packet.decision_envelope.phase == DecisionPhaseName.ACTION
                    and packet.decision_envelope.active_intention):
                person.intention = packet.decision_envelope.active_intention
                person.save(update_fields=["intention"])
            water_travel_route = None
            if isinstance(selected, DecisionOption) and selected.kind == "travel_to_water":
                _, water_travel_route = _water_travel_target_and_route(run, person, selected, graph)
            previous_intention = person.intention or None
            option_payload = {"option_id": selected.id, "label": selected.label,
                              "prior_intention": previous_intention,
                              "decision_phase": (packet.decision_envelope.phase.value
                                                 if packet.decision_envelope else "joint")}
            pending_coallocation_approval = None
            pending_time_share_action = None
            pending_time_share_transfer = None
            if not isinstance(selected, MealSeatWaitOption):
                option_payload["reason"] = selected.reason
            if isinstance(selected, StaffTaskOfferOption):
                option_payload["commitment"] = selected.commitment.value if selected.commitment else None
            if isinstance(selected, DecisionOption) and selected.kind == "travel_to_water":
                option_payload.update({
                    "water_source_location_id": selected.target_location_id,
                    "water_source_evidence_id": selected.water_source_evidence_id,
                    "water_source_event_sequence": selected.water_source_event_sequence,
                })
            event_kind = DecisionEventName.APPLIED.value
            event_actors = [person.code]
            if isinstance(selected, IntentionChoiceOption):
                person.intention = selected.intention_code.value
                person.save(update_fields=["intention"])
                option_payload.update({
                    "selected_intention": selected.intention_code.value,
                    "feasible_action_ids": selected.feasible_action_ids,
                })
            elif isinstance(selected, StaffTaskOfferOption) and selected.task_id is None:
                if selected.action == StaffTaskOfferActionName.OFFER:
                    recipient = Person.objects.select_for_update().select_related(
                        "supervisor", "location",
                    ).filter(run=run, code=selected.target_person_id).first()
                    conflict = None
                    if (recipient is None or recipient.role != Person.Role.STAFF
                            or recipient.supervisor_id != person.pk):
                        conflict = StaffTaskOfferConflictName.RECIPIENT_NOT_DIRECT_REPORT
                    elif recipient.job_code not in {job.value for job in
                                                    STAFF_WORK_DEFINITIONS[selected.task_code].eligible_jobs}:
                        conflict = StaffTaskOfferConflictName.RECIPIENT_JOB_INELIGIBLE
                    elif not person.staff_schedule_code or staff_duty_context(
                            person.staff_schedule_code, run.simulation_time,
                            staff_break_windows)[1] == StaffDutyStateName.OFF_SHIFT:
                        conflict = StaffTaskOfferConflictName.OFFERER_OFF_SHIFT
                    elif StaffTask.objects.filter(owner=recipient).exists():
                        conflict = StaffTaskOfferConflictName.RECIPIENT_ALREADY_OWNS_WORK
                    elif StaffWorkOffer.objects.filter(
                            run=run, offered_to=recipient, template_code=selected.task_code.value,
                            status=StaffWorkOfferStatusName.PENDING.value,
                            expires_at__gt=run.simulation_time,
                    ).exists():
                        conflict = StaffTaskOfferConflictName.OFFER_NOT_PENDING
                    else:
                        definition = STAFF_WORK_DEFINITIONS[selected.task_code]
                        recipient_duty = (staff_duty_context(recipient.staff_schedule_code,
                                                            run.simulation_time, staff_break_windows)[1]
                                          if recipient.staff_schedule_code else None)
                        commitment = (StaffWorkCommitmentName.SHIFT_DUTY
                                      if recipient_duty != StaffDutyStateName.OFF_SHIFT else
                                      StaffWorkCommitmentName.VOLUNTARY
                                      if recipient_duty == StaffDutyStateName.OFF_SHIFT
                                      and definition.allow_off_shift_volunteer else None)
                        candidate, _ = _select_room_cleaning_task(
                            run, recipient, selected.candidate_task_ids, graph, commitment,
                        ) if commitment is not None else (None, None)
                        if candidate is None:
                            conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
                    if conflict is not None:
                        option_payload.update({"task_code": selected.task_code.value,
                                               "task_action": selected.action.value,
                                               "target_person_id": selected.target_person_id,
                                               "conflict_reason": conflict.value,
                                               "candidate_count": len(selected.candidate_task_ids)})
                        event_kind = StaffWorkEventName.CLAIM_CONFLICT.value
                        event_actors = sorted({person.code, selected.target_person_id})
                    else:
                        code = f"room-work:{request.pk}:{recipient.code}"
                        expires_at = min(
                            run.simulation_time + definition.review_interval_seconds,
                            max(task.expires_at for task in StaffTask.objects.filter(
                                run=run, code__in=selected.candidate_task_ids,
                            )),
                        )
                        if expires_at <= run.simulation_time:
                            raise DecisionError("invalid_category_offer_expiry",
                                                "Room-cleaning offer must have a future expiry")
                        offer = StaffWorkOffer.objects.create(
                            run=run, code=code, template_code=selected.task_code.value,
                            offered_by=person, offered_to=recipient,
                            candidate_task_codes=selected.candidate_task_ids,
                            created_at=run.simulation_time, expires_at=expires_at,
                            status=StaffWorkOfferStatusName.PENDING.value,
                            active_key=f"{recipient.code}:{selected.task_code.value}",
                            causal_decision=request,
                        )
                        offer_event = WorldEvent.objects.create(
                            run=run, sequence=next_event_sequence,
                            simulation_time=run.simulation_time,
                            kind=StaffWorkEventName.OFFER_CREATED.value,
                            actors=sorted({person.code, recipient.code}),
                            causal_decision=request,
                            payload={"category_offer_id": offer.code,
                                     "task_code": offer.template_code,
                                     "target_person_id": recipient.code,
                                     "offer_expires_at": offer.expires_at,
                                     "candidate_count": len(offer.candidate_task_codes)},
                        )
                        next_event_sequence += 1
                        offer.causal_event = offer_event
                        offer.save(update_fields=["causal_event"])
                        wake_event = _interrupt_sleep_for_direct_offer(
                            run=run, recipient=recipient, offer_event=offer_event,
                            sequence=next_event_sequence,
                        )
                        if wake_event is not None:
                            next_event_sequence += 1
                        option_payload.update({"category_offer_id": offer.code,
                                               "task_code": offer.template_code,
                                               "task_action": selected.action.value,
                                               "target_person_id": recipient.code,
                                               "offer_expires_at": offer.expires_at,
                                               "candidate_count": len(offer.candidate_task_codes)})
                        event_kind = StaffWorkEventName.OFFER_CREATED.value
                        event_actors = sorted({person.code, recipient.code})
                        retry_person_codes.add(recipient.code)
                else:
                    offer = StaffWorkOffer.objects.select_for_update().select_related(
                        "offered_by", "offered_to", "causal_event",
                    ).filter(run=run, code=selected.offer_id, offered_to=person).first()
                    offer_is_current = (
                        offer is not None
                        and offer.status == StaffWorkOfferStatusName.PENDING.value
                        and offer.template_code == selected.task_code.value
                        and offer.offered_by_id == person.supervisor_id
                        and selected.offered_by_person_id == offer.offered_by.code
                        and selected.offer_expires_at == offer.expires_at
                        and offer.expires_at > run.simulation_time
                    )
                    if not offer_is_current:
                        option_payload.update({"category_offer_id": selected.offer_id,
                                               "task_code": selected.task_code.value,
                                               "task_action": selected.action.value,
                                               "outcome": "offer_unavailable"})
                        event_kind = StaffWorkEventName.CLAIM_CONFLICT.value
                    elif selected.action == StaffTaskOfferActionName.DECLINE:
                        decline_event = WorldEvent.objects.create(
                            run=run, sequence=next_event_sequence,
                            simulation_time=run.simulation_time,
                            kind=StaffWorkEventName.OFFER_DECLINED.value,
                            actors=sorted({person.code, offer.offered_by.code}),
                            causal_event_sequence=(offer.causal_event.sequence
                                                   if offer.causal_event_id else None),
                            causal_decision=request,
                            payload={"category_offer_id": offer.code,
                                     "task_code": offer.template_code,
                                     "outcome": StaffWorkOfferStatusName.DECLINED.value},
                        )
                        next_event_sequence += 1
                        _resolve_staff_work_category_offer(
                            offer, StaffWorkOfferStatusName.DECLINED.value, request, decline_event,
                        )
                        option_payload.update({"category_offer_id": offer.code,
                                               "task_code": offer.template_code,
                                               "task_action": selected.action.value})
                        event_kind = StaffWorkEventName.OFFER_DECLINED.value
                        event_actors = sorted({person.code, offer.offered_by.code})
                    else:
                        _, duty_state, _ = staff_duty_context(
                            person.staff_schedule_code, run.simulation_time,
                            staff_break_windows,
                        ) if person.staff_schedule_code else (None, None, 0)
                        current_commitment = (StaffWorkCommitmentName.SHIFT_DUTY
                                              if duty_state == StaffDutyStateName.ON_SHIFT else
                                              StaffWorkCommitmentName.VOLUNTARY
                                              if duty_state == StaffDutyStateName.OFF_SHIFT
                                              and STAFF_WORK_DEFINITIONS[selected.task_code].allow_off_shift_volunteer
                                              else None)
                        commitment = selected.commitment or current_commitment
                        has_activity = Activity.objects.filter(
                            run=run, person=person, status__in=OPEN_ACTIVITY_STATUSES,
                        ).exists()
                        task, route = (None, None) if has_activity or commitment != current_commitment else (
                            _select_room_cleaning_task(
                                run, person, offer.candidate_task_codes, graph, commitment,
                            )
                        )
                        if task is None:
                            unavailable_event = WorldEvent.objects.create(
                                run=run, sequence=next_event_sequence,
                                simulation_time=run.simulation_time,
                                kind=StaffWorkEventName.CLAIM_CONFLICT.value,
                                actors=sorted({person.code, offer.offered_by.code}),
                                causal_event_sequence=(offer.causal_event.sequence
                                                       if offer.causal_event_id else None),
                                causal_decision=request,
                                payload={"category_offer_id": offer.code,
                                         "task_code": offer.template_code,
                                         "conflict_reason": StaffTaskOfferConflictName.TASK_UNAVAILABLE.value,
                                         "outcome": StaffWorkOfferStatusName.UNAVAILABLE.value},
                            )
                            next_event_sequence += 1
                            _resolve_staff_work_category_offer(
                                offer, StaffWorkOfferStatusName.UNAVAILABLE.value,
                                request, unavailable_event,
                            )
                            option_payload.update({"category_offer_id": offer.code,
                                                   "task_code": offer.template_code,
                                                   "task_action": selected.action.value,
                                                   "outcome": StaffWorkOfferStatusName.UNAVAILABLE.value})
                            event_kind = StaffWorkEventName.CLAIM_CONFLICT.value
                            event_actors = sorted({person.code, offer.offered_by.code})
                        else:
                            offer_event = WorldEvent.objects.create(
                                run=run, sequence=next_event_sequence,
                                simulation_time=run.simulation_time,
                                kind=StaffWorkEventName.OFFER_ACCEPTED.value,
                                actors=sorted({person.code, offer.offered_by.code}),
                                location=task.target,
                                causal_event_sequence=(offer.causal_event.sequence
                                                       if offer.causal_event_id else None),
                                causal_decision=request,
                                payload={"category_offer_id": offer.code,
                                         "task_id": task.code, "task_code": task.template_code,
                                         "outcome": StaffWorkOfferStatusName.ACCEPTED.value},
                            )
                            next_event_sequence += 1
                            _resolve_staff_work_category_offer(
                                offer, StaffWorkOfferStatusName.ACCEPTED.value, request, offer_event,
                            )
                            task.status = StaffTask.Status.CLAIMED
                            task.owner = person
                            task.causal_decision = request
                            task.causal_event = offer_event
                            task.save(update_fields=["status", "owner", "causal_decision", "causal_event"])
                            definition = STAFF_WORK_DEFINITIONS[selected.task_code]
                            service_seconds = _staff_task_service_seconds(run, task.template_code, definition)
                            stage = (ActivityStageName.TRAVEL.value if route else
                                     ActivityStageName.ACCESS_CHECK.value)
                            remaining = route[0]["seconds"] if route else service_seconds
                            Activity.objects.create(
                                run=run, person=person, kind=ActivityKindName.STAFF_WORK.value,
                                activity_code=task.template_code, staff_task=task, status=Activity.Status.RUNNING,
                                origin=person.location, target=task.target, route=route,
                                route_index=0, stage=stage, created_sequence=next_activity_sequence,
                                started_at=run.simulation_time, due_at=run.simulation_time + remaining,
                                duration_seconds=service_seconds, remaining_seconds=remaining,
                                open_token=person.code, causal_decision=request,
                            )
                            next_activity_sequence += 1
                            created += 1
                            option_payload.update({"category_offer_id": offer.code,
                                                   "task_id": task.code, "task_code": task.template_code,
                                                   "task_action": selected.action.value,
                                                   "target_location_id": task.target.code})
                            event_kind = StaffWorkEventName.OFFER_ACCEPTED.value
                            event_actors = sorted({person.code, offer.offered_by.code})
            elif isinstance(selected, MealSeatWaitOption):
                activity = Activity.objects.select_for_update().filter(
                    run=run, person=person, pk=selected.activity_id,
                    status=Activity.Status.WAITING_RESOURCE,
                    wait_reason=ActivityWaitReasonName.SEATING.value,
                    open_token=person.code,
                ).first()
                context = packet.meal_seat_wait
                if (activity is None or context is None
                        or context.activity_id != str(activity.pk)
                        or selected.deadline_at != context.deadline_at
                        or selected.people_ahead != context.people_ahead
                        or activity.resource_requested_at != context.requested_at
                        or context.deadline_at != context.requested_at + meal_seat_wait_seconds(
                            person.traits[TraitName.PATIENCE.value], context.policy)):
                    raise DecisionError("stale_meal_seat_wait", "The frozen seat wait is no longer active")
                option_payload.update({"meal_seat_wait_action": selected.action,
                                       "activity_id": str(activity.pk)})
            elif isinstance(selected, PartyMealProposalOption):
                same_boundary_plan = PartyMealPlan.objects.select_for_update().select_related(
                    "initiator", "causal_event",
                ).filter(
                    run=run, party_code=person.party_code,
                    service_window=selected.service_window.value,
                    opening_at=selected.opening_at,
                    causal_event__causal_decision__boundary=boundary,
                ).first()
                if same_boundary_plan is not None:
                    superseded_event = WorldEvent.objects.create(
                        run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                        kind=PartyMealEventName.PLAN_PROPOSAL_SUPERSEDED.value,
                        actors=[person.code], location=person.location,
                        causal_event_sequence=same_boundary_plan.causal_event.sequence,
                        causal_decision=request,
                        payload={"plan_id": same_boundary_plan.code,
                                 "winning_initiator_id": same_boundary_plan.initiator.code,
                                 "service_window": same_boundary_plan.service_window,
                                 "opening_at": same_boundary_plan.opening_at,
                                 "outcome": "same_boundary_proposal_already_created"},
                    )
                    next_event_sequence += 1
                    event_kind = superseded_event.kind
                    option_payload.update({"plan_id": same_boundary_plan.code,
                                           "service_window": same_boundary_plan.service_window,
                                           "opening_at": same_boundary_plan.opening_at,
                                           "outcome": "superseded_by_earlier_same_boundary_proposal"})
                else:
                    current_proposal = _party_meal_proposal_context(run, person)
                    if (current_proposal is None
                            or current_proposal["opening_at"] != selected.opening_at
                        or current_proposal["service_window"] != selected.service_window
                        or current_proposal["roster_evidence_id"] != selected.roster_evidence_id
                        or current_proposal["schedule_evidence_id"] != selected.schedule_evidence_id
                            or current_proposal["invitee_ids"] != selected.invitee_ids):
                        raise DecisionError("stale_party_meal_plan",
                                            "The sourced party roster or meal window changed")
                    roster = Evidence.objects.select_for_update().get(
                        pk=selected.roster_evidence_id, run=run, owner=person,
                    )
                    schedule = Evidence.objects.select_for_update().get(
                        pk=selected.schedule_evidence_id, run=run, owner=person,
                    )
                    plan_code = f"meal-plan-{uuid.uuid4().hex}"
                    plan_event = WorldEvent.objects.create(
                        run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                        kind=PartyMealEventName.PLAN_PROPOSED.value,
                        actors=[person.code], location=person.location,
                        causal_decision=request,
                        payload={"plan_id": plan_code, "service_window": selected.service_window.value,
                                 "opening_at": selected.opening_at,
                                 "roster_evidence_id": roster.pk,
                                 "schedule_evidence_id": schedule.pk},
                    )
                    next_event_sequence += 1
                    plan = PartyMealPlan.objects.create(
                        run=run, code=plan_code, party_code=person.party_code, initiator=person,
                        service_window=selected.service_window.value, opening_at=selected.opening_at,
                        roster_evidence=roster, schedule_evidence=schedule, causal_event=plan_event,
                    )
                    for invitee_code in selected.invitee_ids:
                        invitee = Person.objects.select_for_update().get(
                            run=run, code=invitee_code, role=Person.Role.GUEST,
                            party_code=person.party_code,
                        )
                        invitation_code = f"meal-invite-{uuid.uuid4().hex}"
                        invitation_event = WorldEvent.objects.create(
                            run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                            kind=PartyMealEventName.INVITATION_SENT.value,
                            actors=[person.code, invitee.code],
                            location=person.location, causal_event_sequence=plan_event.sequence,
                            causal_decision=request,
                            payload={"invitation_id": invitation_code, "plan_id": plan.code,
                                     "service_window": plan.service_window,
                                     "opening_at": plan.opening_at,
                                     "initiator_id": person.code, "initiator_name": person.name},
                        )
                        next_event_sequence += 1
                        invitation = PartyMealInvitation.objects.create(
                            run=run, plan=plan, recipient=invitee, code=invitation_code,
                            causal_event=invitation_event,
                        )
                        Evidence.objects.create(
                            run=run, owner=invitee, subject_kind=EvidenceSubjectKind.EVENT.value,
                            subject_code=invitation.code,
                            predicate=EvidencePredicate.PARTY_MEAL_INVITATION.value,
                            value={"plan_id": plan.code, "service_window": plan.service_window,
                                   "opening_at": plan.opening_at, "initiator_id": person.code,
                                   "initiator_name": person.name},
                            kind=EvidenceKind.REPORTED.value, source="direct_party_meal_invitation",
                            learned_at=run.simulation_time, effective_at=run.simulation_time,
                            event=invitation_event,
                        )
                    event_kind = PartyMealEventName.PLAN_PROPOSED.value
                    option_payload.update({"plan_id": plan.code,
                                           "service_window": plan.service_window,
                                           "opening_at": plan.opening_at})
            elif isinstance(selected, PartyMealResponseOption):
                invitation = PartyMealInvitation.objects.select_for_update().select_related(
                    "plan", "causal_event", "plan__causal_event", "plan__cancelled_event",
                ).filter(run=run, code=selected.invitation_id, recipient=person,
                ).first()
                packet_invitations = {item.invitation_id: item for item in packet.party_meal_invitations}
                context = packet_invitations.get(selected.invitation_id)
                if (invitation is None or context is None
                        or context.plan_id != invitation.plan.code
                        or context.source_event_sequence != invitation.causal_event.sequence):
                    raise DecisionError("stale_party_meal_invitation",
                                        "This invitation is no longer active for this person")
                superseded_by_cancellation = (
                    invitation.plan.status == PartyMealPlan.Status.CANCELLED
                    and invitation.plan.cancelled_event_id is not None
                    and ((selected.action in (PartyMealActionName.ACCEPT, PartyMealActionName.DECLINE)
                          and context.status == PartyMealInvitationStatusName.PENDING
                          and invitation.status == PartyMealInvitation.Status.CANCELLED)
                         or (selected.action == PartyMealActionName.WITHDRAW
                             and context.status == PartyMealInvitationStatusName.ACCEPTED
                             and invitation.status == PartyMealInvitation.Status.ACCEPTED))
                )
                if superseded_by_cancellation:
                    response_event = WorldEvent.objects.create(
                        run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                        kind=PartyMealEventName.INVITATION_RESPONSE_SUPERSEDED.value,
                        actors=[person.code], location=person.location,
                        causal_event_sequence=invitation.causal_event.sequence,
                        causal_decision=request,
                        payload={"invitation_id": invitation.code,
                                 "plan_id": invitation.plan.code,
                                 "requested_action": selected.action.value,
                                 "superseded_by_event_sequence": invitation.plan.cancelled_event.sequence,
                                 "outcome": "plan_cancelled_earlier_in_same_boundary"},
                    )
                    next_event_sequence += 1
                    event_kind = response_event.kind
                    option_payload.update({"invitation_id": invitation.code,
                                           "plan_id": invitation.plan.code,
                                           "requested_action": selected.action.value,
                                           "outcome": "superseded_by_same_boundary_cancellation"})
                elif (invitation.plan.status != PartyMealPlan.Status.PENDING
                      or invitation.plan.opening_at <= run.simulation_time
                      or invitation.status not in (PartyMealInvitation.Status.PENDING,
                                                   PartyMealInvitation.Status.ACCEPTED)
                      or context.status.value != invitation.status):
                    raise DecisionError("stale_party_meal_invitation",
                                        "This invitation is no longer active for this person")
                else:
                    valid_statuses = {
                        PartyMealActionName.ACCEPT: (PartyMealInvitation.Status.PENDING,
                                                     PartyMealInvitation.Status.ACCEPTED),
                        PartyMealActionName.DECLINE: (PartyMealInvitation.Status.PENDING,
                                                      PartyMealInvitation.Status.DECLINED),
                        PartyMealActionName.WITHDRAW: (PartyMealInvitation.Status.ACCEPTED,
                                                       PartyMealInvitation.Status.WITHDRAWN),
                    }
                    expected_status, status = valid_statuses[selected.action]
                    if invitation.status != expected_status:
                        raise DecisionError("stale_party_meal_invitation",
                                            "The frozen invitation response no longer matches its status")
                    response_event = WorldEvent.objects.create(
                        run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                        kind={PartyMealInvitation.Status.ACCEPTED: PartyMealEventName.INVITATION_ACCEPTED.value,
                              PartyMealInvitation.Status.DECLINED: PartyMealEventName.INVITATION_DECLINED.value,
                              PartyMealInvitation.Status.WITHDRAWN: PartyMealEventName.INVITATION_WITHDRAWN.value}[status],
                        actors=[person.code], location=person.location,
                        causal_event_sequence=invitation.causal_event.sequence,
                        causal_decision=request,
                        payload={"invitation_id": invitation.code, "plan_id": invitation.plan.code,
                                 "response": status},
                    )
                    next_event_sequence += 1
                    invitation.status = status
                    invitation.responded_at = run.simulation_time
                    invitation.response_event = response_event
                    invitation.save(update_fields=["status", "responded_at", "response_event"])
                    Evidence.objects.create(
                        run=run, owner=person, subject_kind=EvidenceSubjectKind.EVENT.value,
                        subject_code=invitation.code, predicate=EvidencePredicate.PARTY_MEAL_RESPONSE.value,
                        value={"response": status, "plan_id": invitation.plan.code},
                        kind=EvidenceKind.EXPERIENCED.value, source="own_party_meal_decision",
                        learned_at=run.simulation_time, effective_at=run.simulation_time,
                        event=response_event,
                    )
                    event_kind = response_event.kind
                    option_payload.update({"invitation_id": invitation.code,
                                           "plan_id": invitation.plan.code, "response": status})
            elif isinstance(selected, PartyMealCancellationOption):
                plan = PartyMealPlan.objects.select_for_update().filter(
                    run=run, code=selected.plan_id, initiator=person,
                    status=PartyMealPlan.Status.PENDING, opening_at__gt=run.simulation_time,
                ).first()
                if plan is None:
                    raise DecisionError("stale_party_meal_plan", "This plan can no longer be cancelled")
                cancellation_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                    kind=PartyMealEventName.PLAN_CANCELLED.value,
                    actors=[person.code], location=person.location,
                    causal_event_sequence=plan.causal_event.sequence, causal_decision=request,
                    payload={"plan_id": plan.code, "service_window": plan.service_window,
                             "opening_at": plan.opening_at},
                )
                next_event_sequence += 1
                plan.status = PartyMealPlan.Status.CANCELLED
                plan.cancelled_event = cancellation_event
                plan.save(update_fields=["status", "cancelled_event"])
                participants = list(plan.invitations.select_for_update().select_related(
                    "recipient", "causal_event",
                ).filter(status__in=(PartyMealInvitation.Status.PENDING,
                                     PartyMealInvitation.Status.ACCEPTED)).order_by("recipient__code"))
                for invitation in participants:
                    if invitation.status == PartyMealInvitation.Status.PENDING:
                        invitation.status = PartyMealInvitation.Status.CANCELLED
                        invitation.save(update_fields=["status"])
                    notice = WorldEvent.objects.create(
                        run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                        kind=PartyMealEventName.CANCELLATION_DELIVERED.value,
                        actors=[person.code, invitation.recipient.code], location=person.location,
                        causal_event_sequence=cancellation_event.sequence, causal_decision=request,
                        payload={"plan_id": plan.code, "recipient_id": invitation.recipient.code,
                                 "initiator_id": person.code},
                    )
                    next_event_sequence += 1
                    Evidence.objects.create(
                        run=run, owner=invitation.recipient,
                        subject_kind=EvidenceSubjectKind.EVENT.value, subject_code=plan.code,
                        predicate=EvidencePredicate.PARTY_MEAL_PLAN_CANCELLATION.value,
                        value={"plan_id": plan.code, "initiator_id": person.code},
                        kind=EvidenceKind.REPORTED.value, source="direct_party_meal_cancellation",
                        learned_at=run.simulation_time, effective_at=run.simulation_time, event=notice,
                    )
                event_kind = cancellation_event.kind
                option_payload.update({"plan_id": plan.code, "service_window": plan.service_window})
            elif isinstance(selected, StaffAccommodationRequestOption):
                reception = Location.objects.filter(run=run, code="reception").first()
                route = route_between(graph, person.location.code, "reception")
                allocation_exists = StaffRoomAllocation.objects.filter(run=run, person=person).exists()
                policy_known = Evidence.objects.filter(
                    run=run, owner=person, subject_kind=EvidenceSubjectKind.WORLD.value,
                    subject_code="hotel", predicate=EvidencePredicate.STAFF_ACCOMMODATION_POLICY.value,
                    learned_at__lte=run.simulation_time,
                ).exists()
                pending_room_offer = StaffRoomOffer.objects.filter(
                    run=run, owner=person, status=StaffRoomOffer.Status.PENDING,
                ).exists()
                if (person.role != Person.Role.STAFF or person.staff_schedule_code is None
                        or staff_duty_context(person.staff_schedule_code, run.simulation_time,
                                              staff_break_windows)[1]
                        != StaffDutyStateName.OFF_SHIFT
                        or float(person.fatigue) < PRESSURE_DEFINITIONS[PressureName.FATIGUE].offers_at
                        or allocation_exists or pending_room_offer or not policy_known
                        or reception is None or route is None
                        or "reception" not in person.known_location_codes
                        or Person.Role.STAFF not in reception.access_roles):
                    raise DecisionError("stale_staff_accommodation_request",
                                        "The staff accommodation request is no longer eligible")
                if selected.interrupts_activity is not None:
                    _interrupt_for_decision(run=run, person=person, request=request,
                                            context=selected.interrupts_activity,
                                            sequence=next_event_sequence)
                    next_event_sequence += 1
                trigger_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                    kind=ReceptionServiceEventName.INQUIRY_CREATED.value,
                    actors=[person.code], location=person.location, causal_decision=request,
                    payload={"question_code": ReceptionQuestionName.STAFF_ACCOMMODATION.value,
                             "source": "staff_choice", "target_location_id": reception.code},
                )
                next_event_sequence += 1
                inquiry = ReceptionInquiryNeed.objects.create(
                    run=run, requester=person,
                    code=f"staff-accommodation:{person.code}:{trigger_event.sequence}",
                    question_code=ReceptionQuestionName.STAFF_ACCOMMODATION.value,
                    trigger_event=trigger_event, created_at=run.simulation_time,
                )
                remaining = route[0]["seconds"] if route else 0
                activity = Activity.objects.create(
                    run=run, person=person, kind=ActivityKindName.RECEPTION_INQUIRY.value,
                    activity_code="", reception_inquiry=inquiry, status=Activity.Status.RUNNING,
                    origin=person.location, target=reception, route=route, route_index=0,
                    stage=ActivityStageName.TRAVEL.value if route else ActivityStageName.SERVICE.value,
                    created_sequence=next_activity_sequence, started_at=run.simulation_time,
                    due_at=run.simulation_time + remaining, duration_seconds=0,
                    remaining_seconds=remaining, open_token=person.code, causal_decision=request,
                )
                next_activity_sequence += 1
                created += 1
                option_payload.update({"inquiry_id": inquiry.code,
                                       "question_code": inquiry.question_code,
                                       "activity_id": str(activity.pk)})
            elif isinstance(selected, StaffRoomTimeSharingRequestOption):
                reception = Location.objects.filter(run=run, code="reception").first()
                route = route_between(graph, person.location.code, "reception")
                policy_known = Evidence.objects.filter(
                    run=run, owner=person, subject_kind=EvidenceSubjectKind.WORLD.value,
                    subject_code="hotel", predicate=EvidencePredicate.STAFF_ACCOMMODATION_POLICY.value,
                    learned_at__lte=run.simulation_time,
                ).exists()
                expected_end = (next_staff_shift_start(person.staff_schedule_code, run.simulation_time)
                                if person.staff_schedule_code else None)
                if (not run.staff_room_time_sharing_enabled
                        or person.role != Person.Role.STAFF or person.staff_schedule_code is None
                        or staff_duty_context(person.staff_schedule_code, run.simulation_time,
                                              staff_break_windows)[1] != StaffDutyStateName.OFF_SHIFT
                        or pressure_decimal(person.fatigue)
                        < pressure_decimal(PRESSURE_DEFINITIONS[PressureName.FATIGUE].offers_at)
                        or StaffRoomAllocation.objects.filter(run=run, person=person).exists()
                        or not policy_known or reception is None or route is None
                        or "reception" not in person.known_location_codes
                        or Person.Role.STAFF not in reception.access_roles
                        or selected.interval_start_at != run.simulation_time
                        or selected.interval_end_at != expected_end):
                    raise DecisionError("stale_staff_room_time_share_request",
                                        "The time-sharing request is no longer eligible")
                if selected.interrupts_activity is not None:
                    _interrupt_for_decision(run=run, person=person, request=request,
                                            context=selected.interrupts_activity,
                                            sequence=next_event_sequence)
                    next_event_sequence += 1
                trigger_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                    kind=ReceptionServiceEventName.INQUIRY_CREATED.value,
                    actors=[person.code], location=person.location, causal_decision=request,
                    payload={"question_code": ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value,
                             "source": "staff_choice", "target_location_id": reception.code},
                )
                next_event_sequence += 1
                inquiry = ReceptionInquiryNeed.objects.create(
                    run=run, requester=person,
                    code=f"staff-time-share-inquiry:{person.code}:{trigger_event.sequence}",
                    question_code=ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value,
                    trigger_event=trigger_event, created_at=run.simulation_time,
                )
                remaining = route[0]["seconds"] if route else 0
                activity = Activity.objects.create(
                    run=run, person=person, kind=ActivityKindName.RECEPTION_INQUIRY.value,
                    activity_code="", reception_inquiry=inquiry, status=Activity.Status.RUNNING,
                    origin=person.location, target=reception, route=route, route_index=0,
                    stage=ActivityStageName.TRAVEL.value if route else ActivityStageName.SERVICE.value,
                    created_sequence=next_activity_sequence, started_at=run.simulation_time,
                    due_at=run.simulation_time + remaining, duration_seconds=0,
                    remaining_seconds=remaining, open_token=person.code, causal_decision=request,
                )
                next_activity_sequence += 1
                created += 1
                option_payload.update({"inquiry_id": inquiry.code,
                                       "question_code": inquiry.question_code,
                                       "activity_id": str(activity.pk)})
            elif isinstance(selected, StaffRoomOfferOption):
                offer = StaffRoomOffer.objects.select_for_update().select_related(
                    "owner", "room", "causal_event", "request__inquiry",
                ).filter(run=run, code=selected.offer_id).first()
                if (offer is None or offer.owner_id != person.pk
                        or offer.request.inquiry.question_code
                        != ReceptionQuestionName.STAFF_ACCOMMODATION.value
                        or offer.status != StaffRoomOffer.Status.PENDING
                        or offer.expires_at <= run.simulation_time
                        or offer.room.code != selected.room_code):
                    raise DecisionError("stale_staff_room_offer",
                                        "The staff room offer is no longer available to this person")
                if selected.action == StaffRoomOfferActionName.ACCEPT:
                    current_room_code = StaffRoomAllocation.objects.filter(
                        run=run, person=person,
                    ).values_list("room__code", flat=True).first()
                    room = Location.objects.select_for_update().filter(
                        pk=offer.room_id, run=run, party_code="", sleeping_capacity__isnull=False,
                        designated_staff_bedroom=bool(run.staff_room_count),
                    ).exclude(occupants__run=run).first()
                    already_allocated = StaffRoomAllocation.objects.filter(
                        run=run, room_id=offer.room_id,
                    ).exists()
                    if current_room_code is not None:
                        raise DecisionError("staff_room_already_allocated",
                                            "This staff member already has a personal room")
                    if room is None or already_allocated:
                        offer.status = StaffRoomOffer.Status.UNAVAILABLE
                        event_kind = StaffAccommodationEventName.ROOM_UNAVAILABLE.value
                        outcome = "room_no_longer_available"
                    else:
                        offer.status = StaffRoomOffer.Status.ACCEPTED
                        event_kind = StaffAccommodationEventName.ROOM_ACCEPTED.value
                        outcome = "allocated"
                else:
                    room = offer.room
                    offer.status = StaffRoomOffer.Status.DECLINED
                    event_kind = StaffAccommodationEventName.ROOM_DECLINED.value
                    outcome = "declined"
                offer.responded_at = run.simulation_time
                offer.save(update_fields=["status", "responded_at"])
                outcome_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                    kind=event_kind, actors=[person.code], location=person.location,
                    causal_event_sequence=offer.causal_event.sequence,
                    causal_decision=request,
                    payload={"offer_id": offer.code, "room_code": offer.room.code,
                             "outcome": outcome},
                )
                next_event_sequence += 1
                if offer.status == StaffRoomOffer.Status.ACCEPTED:
                    StaffRoomAllocation.objects.create(
                        run=run, person=person, room=room, allocated_at=run.simulation_time,
                        causal_event=outcome_event,
                        sleeping_place=_assign_staff_room_sleeping_place(run, room),
                    )
                    retry_person_codes.add(person.code)
                Evidence.objects.create(
                    run=run, owner=person, event=outcome_event,
                    subject_kind=EvidenceSubjectKind.EVENT.value, subject_code=offer.code,
                    predicate=EvidencePredicate.STAFF_ACCOMMODATION_OUTCOME.value,
                    value={"offer_id": offer.code, "outcome": outcome,
                           "room_code": (offer.room.code if offer.status == StaffRoomOffer.Status.ACCEPTED
                                         else None)},
                    kind=EvidenceKind.EXPERIENCED.value, source=event_kind,
                    learned_at=run.simulation_time, effective_at=run.simulation_time,
                )
                option_payload.update({"offer_id": offer.code,
                                       "staff_room_action": selected.action.value,
                                       "outcome": outcome})
            elif isinstance(selected, StaffRoomCoallocationOption):
                recipient = StaffRoomCoallocationRecipient.objects.select_for_update().select_related(
                    "request__requester", "request__room", "holder",
                ).filter(run=run, request__code=selected.request_id, holder=person).first()
                if (recipient is None
                        or recipient.status != StaffRoomCoallocationRecipient.Status.DELIVERED
                        or recipient.request.status != StaffRoomCoallocationRequest.Status.PENDING
                        or recipient.delivered_at is None
                        or recipient.response_deadline_at is None
                        or recipient.response_deadline_at <= run.simulation_time):
                    raise DecisionError("stale_staff_room_coallocation_response",
                                        "This private room proposal is no longer awaiting your response")
                proposal = StaffRoomCoallocationRequest.objects.select_for_update().select_related(
                    "requester", "room",
                ).get(pk=recipient.request_id)
                # Keep the standard applied-decision event for causality, but do not write
                # the private response, request ID, or selected action into its payload.
                option_payload = {
                    "option_id": "private-staff-room-response",
                    "label": "Private accommodation response",
                    "reason": "Your response was recorded privately.",
                }
                if not _coallocation_holders_match(proposal):
                    _finish_staff_room_coallocation(
                        proposal, StaffRoomCoallocationRequest.Status.CANCELLED,
                        run.simulation_time, stale=True,
                    )
                elif not _coallocation_requester_is_eligible(proposal):
                    _finish_staff_room_coallocation(
                        proposal, StaffRoomCoallocationRequest.Status.NOT_COMPLETED,
                        run.simulation_time,
                    )
                elif selected.action == "decline":
                    recipient.status = StaffRoomCoallocationRecipient.Status.DECLINED
                    recipient.responded_at = run.simulation_time
                    recipient.save(update_fields=["status", "responded_at"])
                    _finish_staff_room_coallocation(
                        proposal, StaffRoomCoallocationRequest.Status.NOT_APPROVED,
                        run.simulation_time,
                    )
                else:
                    recipient.status = StaffRoomCoallocationRecipient.Status.ACCEPTED
                    recipient.responded_at = run.simulation_time
                    recipient.save(update_fields=["status", "responded_at"])
                    all_recipients = list(proposal.recipients.select_for_update().order_by("id"))
                    if all(item.status == StaffRoomCoallocationRecipient.Status.ACCEPTED
                           for item in all_recipients):
                        requester_eligible = _coallocation_requester_is_eligible(proposal)
                        room = Location.objects.select_for_update().filter(
                            pk=proposal.room_id, run=run, designated_staff_bedroom=True,
                            sleeping_capacity__gte=1,
                        ).first()
                        active_grants = (StaffRoomAllocation.objects.select_for_update().filter(
                            run=run, room=proposal.room,
                        ).count() if room is not None else 0)
                        room_limit = min(2, room.sleeping_capacity) if room is not None else 0
                        if not requester_eligible or room is None or active_grants >= room_limit:
                            _finish_staff_room_coallocation(
                                proposal, StaffRoomCoallocationRequest.Status.NOT_COMPLETED,
                                run.simulation_time,
                            )
                        elif not _coallocation_holders_match(proposal):
                            _finish_staff_room_coallocation(
                                proposal, StaffRoomCoallocationRequest.Status.CANCELLED,
                                run.simulation_time, stale=True,
                            )
                        else:
                            pending_coallocation_approval = (proposal, room)
            elif isinstance(selected, StaffRoomTimeSharingOption):
                proposal = StaffRoomTimeShareRequest.objects.select_for_update().select_related(
                    "requester", "holder", "sleeping_place__room", "reception_request",
                    "reception_response_event",
                ).filter(run=run, code=selected.request_id).first()
                release_transfer = (StaffRoomTimeShareTransfer.objects.select_for_update().filter(
                    request=proposal, run=run, successor=person,
                    sleeping_place__generation=selected.sleeping_place_generation,
                    transfer_event__sequence=selected.allocation_event_sequence,
                ).select_related("sleeping_place__room", "transfer_event").first()
                    if proposal is not None and selected.action == "release" else None)
                if (proposal is None or not run.staff_room_time_sharing_enabled
                        or (selected.action != "release" and (
                            proposal.sleeping_place_generation != selected.sleeping_place_generation
                            or proposal.holder_allocation_event_sequence != selected.allocation_event_sequence))
                        or (selected.action == "release" and release_transfer is None)
                        or (selected.action != "release" and (
                            proposal.interval_end_at <= run.simulation_time
                            or not _time_share_holder_matches(proposal)))):
                    raise DecisionError("stale_staff_room_time_share", "This private time-sharing choice is stale")
                private_payload = {"option_id": "private-staff-room-time-share",
                                   "label": "Private accommodation choice",
                                   "reason": "Your private accommodation choice was recorded."}
                if selected.action == "release":
                    grant = StaffRoomAllocation.objects.select_for_update().select_related(
                        "room", "causal_event",
                    ).filter(run=run, sleeping_place=release_transfer.sleeping_place,
                             person=person, causal_event=release_transfer.transfer_event).first()
                    active_sleep = Activity.objects.select_for_update().filter(
                        run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                        activity_code=ActivityName.SLEEP.value, status=Activity.Status.RUNNING,
                    ).exists()
                    if (grant is None or active_sleep or person.location_id == grant.room_id):
                        raise DecisionError("stale_staff_room_time_share_release",
                                            "The temporary grant can be released only while awake and outside")
                    option_payload.update({"room_code": grant.room.code, "outcome": "room_released"})
                    release_event = WorldEvent.objects.create(
                        run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                        kind=StaffAccommodationEventName.ROOM_RELEASED.value,
                        actors=[person.code], location=person.location,
                        causal_event_sequence=grant.causal_event.sequence,
                        causal_decision=request, payload=option_payload.copy(),
                    )
                    next_event_sequence += 1
                    Evidence.objects.create(
                        run=run, owner=person, event=release_event,
                        subject_kind=EvidenceSubjectKind.EVENT.value,
                        subject_code=grant.room.code,
                        predicate=EvidencePredicate.STAFF_ACCOMMODATION_OUTCOME.value,
                        value={"outcome": "room_released", "room_code": grant.room.code},
                        kind=EvidenceKind.EXPERIENCED.value,
                        source=StaffAccommodationEventName.ROOM_RELEASED.value,
                        learned_at=run.simulation_time, effective_at=run.simulation_time,
                    )
                    slot = StaffRoomSleepingPlace.objects.select_for_update().get(
                        pk=grant.sleeping_place_id, run=run,
                    )
                    for pending in StaffRoomTimeShareRequest.objects.select_for_update().filter(
                            sleeping_place=slot, holder=person,
                            status__in=[StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
                                        StaffRoomTimeShareRequest.Status.PENDING_REQUESTER,
                                        StaffRoomTimeShareRequest.Status.APPROVED]):
                        _finish_staff_room_time_share(
                            pending, StaffRoomTimeShareRequest.Status.CANCELLED, run.simulation_time,
                        )
                    slot.generation += 1
                    slot.save(update_fields=["generation"])
                    grant.delete()
                    event_kind = StaffAccommodationEventName.ROOM_RELEASED.value
                elif selected.action in ("holder_accept", "holder_decline", "requester_accept", "requester_decline"):
                    role = (StaffRoomTimeShareConsent.Role.HOLDER
                            if selected.action.startswith("holder_")
                            else StaffRoomTimeShareConsent.Role.REQUESTER)
                    expected_status = (StaffRoomTimeShareRequest.Status.PENDING_HOLDER
                                       if role == StaffRoomTimeShareConsent.Role.HOLDER
                                       else StaffRoomTimeShareRequest.Status.PENDING_REQUESTER)
                    consent = StaffRoomTimeShareConsent.objects.select_for_update().filter(
                        request=proposal, person=person, role=role,
                        status=StaffRoomTimeShareConsent.Status.DELIVERED,
                        response_deadline_at__gt=run.simulation_time,
                    ).first()
                    if (proposal.status != expected_status or consent is None
                            or consent.delivered_at is None
                            or run.simulation_time < consent.delivered_at):
                        raise DecisionError("stale_staff_room_time_share_consent",
                                            "This private consent request is no longer current")
                    accepted = selected.action.endswith("accept")
                    consent.status = (StaffRoomTimeShareConsent.Status.ACCEPTED if accepted
                                      else StaffRoomTimeShareConsent.Status.DECLINED)
                    consent.responded_at = run.simulation_time
                    pending_time_share_action = (proposal, consent, selected.action)
                    option_payload = private_payload
                elif selected.action == "cancel":
                    if (person.pk not in (proposal.requester_id, proposal.holder_id)
                            or proposal.status not in (StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
                                                       StaffRoomTimeShareRequest.Status.PENDING_REQUESTER,
                                                       StaffRoomTimeShareRequest.Status.APPROVED)):
                        raise DecisionError("stale_staff_room_time_share_cancel",
                                            "This agreement can no longer be cancelled")
                    _finish_staff_room_time_share(
                        proposal, StaffRoomTimeShareRequest.Status.CANCELLED, run.simulation_time,
                    )
                    option_payload = private_payload
                elif selected.action == "handover":
                    allocation = StaffRoomAllocation.objects.select_for_update().select_related(
                        "room", "causal_event",
                    ).filter(run=run, sleeping_place=proposal.sleeping_place,
                             person=proposal.holder).first()
                    active_sleep = Activity.objects.select_for_update().filter(
                        run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                        activity_code=ActivityName.SLEEP.value, status=Activity.Status.RUNNING,
                    ).exists()
                    consents = {item.role: item.status for item in proposal.consents.select_for_update()}
                    if (proposal.status != StaffRoomTimeShareRequest.Status.APPROVED
                            or person.pk != proposal.holder_id or allocation is None or active_sleep
                            or person.location_id == proposal.sleeping_place.room_id
                            or run.simulation_time >= proposal.interval_end_at
                            or consents.get(StaffRoomTimeShareConsent.Role.HOLDER)
                            != StaffRoomTimeShareConsent.Status.ACCEPTED
                            or consents.get(StaffRoomTimeShareConsent.Role.REQUESTER)
                            != StaffRoomTimeShareConsent.Status.ACCEPTED
                            or StaffRoomAllocation.objects.filter(run=run, person=proposal.requester).exists()
                            or proposal.sleeping_place.ordinal > (proposal.sleeping_place.room.sleeping_capacity or 0)):
                        raise DecisionError("stale_staff_room_time_share_handover",
                                            "The awake, outside handover conditions no longer hold")
                    pending_time_share_transfer = (proposal, allocation)
                    option_payload = private_payload
            elif isinstance(selected, StaffRoomReleaseOption):
                owner = Person.objects.select_for_update().select_related("location").get(
                    pk=person.pk, run=run,
                )
                grant = StaffRoomAllocation.objects.select_for_update().select_related(
                    "room", "causal_event",
                ).filter(run=run, person=owner).first()
                active_sleep = Activity.objects.select_for_update().filter(
                    run=run, person=owner, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                    activity_code=ActivityName.SLEEP.value, status=Activity.Status.RUNNING,
                ).exists()
                if (owner.role != Person.Role.STAFF or grant is None
                        or grant.causal_event.run_id != run.pk
                        or grant.room.code != selected.room_code
                        or grant.causal_event.sequence != selected.allocation_event_sequence
                        or owner.location.code == grant.room.code or active_sleep
                        or pressure_decimal(owner.fatigue)
                        >= pressure_decimal(PRESSURE_DEFINITIONS[PressureName.FATIGUE].offers_at)):
                    raise DecisionError("stale_staff_room_release",
                                        "The owner's rested, awake room grant is no longer releasable")
                option_payload.update({"room_code": grant.room.code, "outcome": "room_released"})
                release_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                    kind=StaffAccommodationEventName.ROOM_RELEASED.value,
                    actors=[owner.code], location=owner.location,
                    causal_event_sequence=grant.causal_event.sequence,
                    causal_decision=request, payload=option_payload.copy(),
                )
                next_event_sequence += 1
                Evidence.objects.create(
                    run=run, owner=owner, event=release_event,
                    subject_kind=EvidenceSubjectKind.EVENT.value,
                    subject_code=grant.room.code,
                    predicate=EvidencePredicate.STAFF_ACCOMMODATION_OUTCOME.value,
                    value={"outcome": "room_released", "room_code": grant.room.code},
                    kind=EvidenceKind.EXPERIENCED.value,
                    source=StaffAccommodationEventName.ROOM_RELEASED.value,
                    learned_at=run.simulation_time, effective_at=run.simulation_time,
                )
                if grant.sleeping_place_id is not None:
                    slot = StaffRoomSleepingPlace.objects.select_for_update().get(
                        pk=grant.sleeping_place_id, run=run,
                    )
                    for proposal in StaffRoomTimeShareRequest.objects.select_for_update().filter(
                            sleeping_place=slot, holder=owner,
                            status__in=[StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
                                        StaffRoomTimeShareRequest.Status.PENDING_REQUESTER,
                                        StaffRoomTimeShareRequest.Status.APPROVED]):
                        _finish_staff_room_time_share(
                            proposal, StaffRoomTimeShareRequest.Status.CANCELLED, run.simulation_time,
                        )
                    slot.generation += 1
                    slot.save(update_fields=["generation"])
                grant.delete()
            elif isinstance(selected, ReceptionInquiryOption):
                inquiry = ReceptionInquiryNeed.objects.select_for_update().select_related(
                    "requester", "trigger_event",
                ).filter(run=run, code=selected.inquiry_id).first()
                board = Location.objects.filter(run=run, code="reception").first()
                route = route_between(graph, person.location.code, "reception")
                active_attempt = (inquiry.service_requests.filter(status__in=(
                    ReceptionServiceRequest.Status.QUEUED,
                    ReceptionServiceRequest.Status.IN_SERVICE,
                )).exists() if inquiry else False)
                if (inquiry is None or inquiry.requester_id != person.pk
                        or inquiry.status != ReceptionInquiryNeed.Status.OPEN or active_attempt
                        or selected.question_code.value != inquiry.question_code
                        or person.role != Person.Role.GUEST or board is None or route is None
                        or "reception" not in person.known_location_codes
                        or Person.Role.GUEST not in board.access_roles):
                    raise DecisionError("stale_reception_inquiry",
                                        "The frozen reception inquiry is no longer available")
                if selected.interrupts_activity is not None:
                    _interrupt_for_decision(run=run, person=person, request=request,
                                            context=selected.interrupts_activity,
                                            sequence=next_event_sequence)
                    next_event_sequence += 1
                remaining = route[0]["seconds"] if route else 0
                activity = Activity.objects.create(
                    run=run, person=person, kind=ActivityKindName.RECEPTION_INQUIRY.value,
                    activity_code="", reception_inquiry=inquiry, status=Activity.Status.RUNNING,
                    origin=person.location, target=board, route=route, route_index=0,
                    stage=ActivityStageName.TRAVEL.value if route else ActivityStageName.SERVICE.value,
                    created_sequence=next_activity_sequence, started_at=run.simulation_time,
                    due_at=run.simulation_time + remaining, duration_seconds=0,
                    remaining_seconds=remaining, open_token=person.code, causal_decision=request,
                )
                next_activity_sequence += 1
                created += 1
                option_payload.update({"inquiry_id": inquiry.code,
                                       "question_code": inquiry.question_code,
                                       "activity_id": str(activity.pk)})
            elif isinstance(selected, ReceptionServiceWaitOption):
                request_record = ReceptionServiceRequest.objects.select_for_update().select_related(
                    "inquiry__requester", "causal_event", "service_task",
                ).filter(run=run, code=selected.request_id).first()
                wait_context = packet.reception_service_wait
                if (request_record is None or wait_context is None
                        or request_record.inquiry.requester_id != person.pk
                        or request_record.inquiry.question_code != wait_context.question_code.value
                        or not ((person.role == Person.Role.GUEST
                                 and wait_context.question_code == ReceptionQuestionName.ROAD_STATUS)
                                or (person.role == Person.Role.STAFF
                                    and wait_context.question_code in (
                                        ReceptionQuestionName.STAFF_ACCOMMODATION,
                                        ReceptionQuestionName.STAFF_ROOM_TIME_SHARING)))
                        or request_record.status != ReceptionServiceRequest.Status.QUEUED
                        or person.location.code != "reception"
                        or request_record.deadline_at <= run.simulation_time
                        or wait_context.owner_id != person.code
                        or wait_context.deadline_at != request_record.deadline_at
                        or wait_context.observed_busy != request_record.observed_busy
                        or wait_context.observed_queue_ahead != request_record.observed_queue_ahead):
                    raise DecisionError("stale_reception_wait", "The reception queue choice is no longer current")
                event_kind = (ReceptionServiceEventName.WAIT_SELECTED.value
                              if selected.action == ReceptionServiceWaitActionName.WAIT
                              else ReceptionServiceEventName.REQUEST_ABANDONED.value)
                cancelled_activity_for_choice = None
                if selected.action == ReceptionServiceWaitActionName.LEAVE:
                    if request_record.service_task_id:
                        service_task = StaffTask.objects.select_for_update().get(
                            pk=request_record.service_task_id,
                        )
                        if service_task.status in (StaffTask.Status.AVAILABLE, StaffTask.Status.OFFERED,
                                                   StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED):
                            if service_task.status in (StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED):
                                active_staff_activity = Activity.objects.select_for_update().filter(
                                    staff_task=service_task, status__in=OPEN_ACTIVITY_STATUSES,
                                ).order_by("-created_sequence").first()
                                if active_staff_activity is not None:
                                    active_staff_activity.status = Activity.Status.CANCELLED
                                    active_staff_activity.remaining_seconds = 0
                                    active_staff_activity.open_token = None
                                    active_staff_activity.save(update_fields=["status", "remaining_seconds",
                                                                              "open_token"])
                                    cancelled_activity_for_choice = active_staff_activity
                            service_task.status = StaffTask.Status.EXPIRED
                            service_task.owner = None
                            service_task.offered_by = None
                            service_task.offered_to = None
                            service_task.offer_expires_at = None
                            service_task.review_at = None
                            service_task.review_decision = None
                            service_task.save(update_fields=["status", "owner", "offered_by", "offered_to",
                                                             "offer_expires_at", "review_at",
                                                             "review_decision"])
                    request_record.status = ReceptionServiceRequest.Status.ABANDONED
                    request_record.closed_at = run.simulation_time
                    request_record.save(update_fields=["status", "closed_at"])
                    reception_queue_changed = True
                service_choice_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                    kind=event_kind, actors=[person.code], location=person.location,
                    causal_event_sequence=request_record.causal_event.sequence,
                    causal_decision=request,
                    payload={"request_id": request_record.code, "action": selected.action.value,
                             "deadline_at": request_record.deadline_at},
                )
                if selected.action == ReceptionServiceWaitActionName.LEAVE:
                    Evidence.objects.create(
                        run=run, owner=person, event=service_choice_event,
                        subject_kind=EvidenceSubjectKind.EVENT.value,
                        subject_code=request_record.code, predicate="reception_service_outcome",
                        value={"request_id": request_record.code, "outcome": "abandoned"},
                        kind=EvidenceKind.EXPERIENCED.value,
                        source=service_choice_event.kind,
                        learned_at=run.simulation_time, effective_at=run.simulation_time,
                    )
                next_event_sequence += 1
                if cancelled_activity_for_choice is not None:
                    activity_history_causes[cancelled_activity_for_choice.pk] = (
                        request, service_choice_event.sequence, "reception_service_abandoned",
                    )
                option_payload.update({"request_id": request_record.code,
                                       "reception_service_action": selected.action.value})
            elif isinstance(selected, NoticeDistributionOption):
                source_report = WorldEvent.objects.select_for_update().filter(
                    run=run, sequence=selected.source_report_event_sequence,
                    kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
                ).first()
                source_evidence = Evidence.objects.filter(
                    run=run, owner=person, event=source_report,
                    subject_kind=EvidenceSubjectKind.WORLD.value,
                    subject_code="restaurant", predicate="restaurant_meal_service_report",
                ).first() if source_report is not None else None
                if (person.role != Person.Role.STAFF
                        or person.job_code != StaffJobName.HOTEL_MANAGER.value
                        or source_report is None or person.code not in source_report.actors
                        or source_report.payload.get("recipient_code") != person.code
                        or source_evidence is None
                        or source_evidence.value != source_report.payload.get("claims")):
                    raise DecisionError("stale_notice_distribution",
                                        "The manager's source report is no longer valid")
                for assignment in selected.board_assignments:
                    if assignment.board_id not in NOTICE_BOARD_DEFINITIONS:
                        raise DecisionError("invalid_notice_board", "The selected notice board is not configured")
                    claim_names = NOTICE_CLAIM_BUNDLES[assignment.claim_bundle_id]
                    if not all(source_evidence.value.get(claim.value) is True for claim in claim_names):
                        raise DecisionError("unsupported_notice_claim",
                                            "The selected notice claims exceed the manager's report")
                option_payload["notice_distribution"] = {
                    "source_report_event_sequence": source_report.sequence,
                    "mode": selected.mode.value,
                    "board_assignments": [
                        {"board_id": item.board_id.value,
                         "claim_bundle_id": item.claim_bundle_id.value,
                         "claim_ids": [claim.value for claim in NOTICE_CLAIM_BUNDLES[item.claim_bundle_id]]}
                        for item in selected.board_assignments
                    ],
                }
            elif isinstance(selected, NoticeReadOption):
                board = Location.objects.filter(run=run, code="reception").first()
                selected_notice = _reception_notice_event(run, selected.posted_event_sequence)
                route = route_between(graph, person.location.code, "reception")
                current_reason = _guest_notice_read_reason(
                    run, person, _latest_reception_notice_event(run),
                )
                if (person.role != Person.Role.GUEST or board is None or route is None
                        or "reception" not in person.known_location_codes
                        or selected.reason_code.value != current_reason
                        or selected_notice is None
                        or selected.target_location_id != board.code):
                    raise DecisionError("stale_notice_read", "The board-reading opportunity has changed")
                if selected.interrupts_activity is not None:
                    _interrupt_for_decision(run=run, person=person, request=request,
                                            context=selected.interrupts_activity,
                                            sequence=next_event_sequence)
                    next_event_sequence += 1
                remaining = route[0]["seconds"] if route else NOTICE_READING_SECONDS
                activity = Activity.objects.create(
                    run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                    activity_code=ActivityName.READ.value, status=Activity.Status.RUNNING,
                    origin=person.location, target=board, route=route, route_index=0,
                    stage=ActivityStageName.TRAVEL.value if route else ActivityStageName.SERVICE.value,
                    created_sequence=next_activity_sequence, started_at=run.simulation_time,
                    due_at=run.simulation_time + remaining, duration_seconds=NOTICE_READING_SECONDS,
                    remaining_seconds=remaining, open_token=person.code, causal_decision=request,
                )
                next_activity_sequence += 1
                created += 1
                option_payload.update({"board_id": selected.board_id,
                                       "activity_id": str(activity.pk),
                                       "posted_event_sequence": selected.posted_event_sequence,
                                       "reason_code": selected.reason_code.value})
            elif isinstance(selected, RestaurantEntranceSignReadOption):
                sign = _latest_restaurant_entrance_sign_event(run)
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
                    run=run, person=person, sequence=next_event_sequence,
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
                next_event_sequence += 1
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
                option_payload.update({"sign_event_sequence": sign.sequence,
                                       "door_state": sign.payload["door_state"]})
                if person.intention == IntentionName.HANDLE_NOTICE.value:
                    person.intention = ""
                    person.save(update_fields=["intention"])
                retry_person_codes.add(person.code)
            elif isinstance(selected, StaffNoticeCheckOption):
                target = Location.objects.filter(run=run, code="staff-room").first()
                latest_staff_post = NoticeBoardPost.objects.filter(
                    run=run, board_id=NoticeBoardId.STAFFROOM.value,
                ).select_related("posted_event").order_by("-posted_event__sequence").first()
                already_observed = (latest_staff_post is not None and Evidence.objects.filter(
                    run=run, owner=person, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
                    subject_kind=EvidenceSubjectKind.EVENT.value,
                    subject_code=str(latest_staff_post.pk),
                ).exists())
                active_sleep = Activity.objects.filter(
                    run=run, person=person, status__in=OPEN_ACTIVITY_STATUSES,
                    activity_code=ActivityName.SLEEP.value,
                ).exists()
                open_activity = Activity.objects.filter(
                    run=run, person=person, status__in=OPEN_ACTIVITY_STATUSES,
                ).first()
                route = (route_between(graph, person.location.code, target.code)
                         if target is not None else None)
                if (person.role != Person.Role.STAFF or target is None or route is None
                        or latest_staff_post is None or already_observed
                        or active_sleep or selected.target_location_id != target.code
                        or ((open_activity is not None) != (selected.interrupts_activity is not None))):
                    raise DecisionError("stale_staff_notice_check",
                                        "The staff noticeboard check is no longer eligible")
                if selected.interrupts_activity is not None:
                    _interrupt_for_decision(run=run, person=person, request=request,
                                            context=selected.interrupts_activity,
                                            sequence=next_event_sequence)
                    next_event_sequence += 1
                remaining = route[0]["seconds"] if route else 1
                activity = Activity.objects.create(
                    run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                    activity_code=ActivityName.CHECK_NOTICE.value, status=Activity.Status.RUNNING,
                    origin=person.location, target=target, route=route, route_index=0,
                    stage=ActivityStageName.TRAVEL.value if route else ActivityStageName.SERVICE.value,
                    created_sequence=next_activity_sequence, started_at=run.simulation_time,
                    due_at=run.simulation_time + remaining, duration_seconds=1,
                    remaining_seconds=remaining, open_token=person.code, causal_decision=request,
                )
                next_activity_sequence += 1
                created += 1
                option_payload.update({"activity_id": str(activity.pk),
                                       "board_id": NoticeBoardId.STAFFROOM.value})
            elif isinstance(selected, StaffTaskOfferOption):
                task = StaffTask.objects.select_for_update().select_related(
                    "target", "owner", "offered_by", "offered_to", "causal_event",
                ).get(run=run, code=selected.task_id)
                _validate_staff_task_scope(run, person, task)
                task_code = StaffWorkName(task.template_code)
                definition = STAFF_WORK_DEFINITIONS[task_code]
                service_seconds = _staff_task_service_seconds(run, task.template_code, definition)
                task_action = selected.action
                if task_action == StaffTaskOfferActionName.OFFER:
                    recipient = Person.objects.select_for_update().select_related(
                        "supervisor", "location",
                    ).filter(run=run, code=selected.target_person_id).first()
                    conflict = None
                    if (recipient is None or recipient.role != Person.Role.STAFF
                            or recipient.supervisor_id != person.pk):
                        conflict = StaffTaskOfferConflictName.RECIPIENT_NOT_DIRECT_REPORT
                    elif recipient.job_code not in {job.value for job in definition.eligible_jobs}:
                        conflict = StaffTaskOfferConflictName.RECIPIENT_JOB_INELIGIBLE
                    elif (person.staff_schedule_code and
                          staff_duty_context(person.staff_schedule_code, run.simulation_time,
                                             staff_break_windows)[1]
                          == StaffDutyStateName.OFF_SHIFT):
                        conflict = StaffTaskOfferConflictName.OFFERER_OFF_SHIFT
                    elif (selected.task_code != task_code
                          or task.status != StaffTask.Status.AVAILABLE or task.owner_id is not None
                          or task.available_at > run.simulation_time or task.expires_at <= run.simulation_time):
                        conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
                    elif recipient is not None:
                        reception_deadline = None
                        if task.template_code == StaffWorkName.RECEPTION_SERVICE.value:
                            reception_request = ReceptionServiceRequest.objects.select_for_update().filter(
                                run=run, service_task=task,
                                status=ReceptionServiceRequest.Status.QUEUED,
                            ).first()
                            if (reception_request is None
                                    or not _reception_request_has_open_slot(run, reception_request)
                                    or reception_request.deadline_at <= run.simulation_time):
                                conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
                            elif reception_request is not None:
                                reception_deadline = reception_request.deadline_at
                        recipient_route = route_between(graph, recipient.location.code, task.target.code)
                        if (conflict is None and (recipient_route is None
                                or task.target.code not in recipient.known_location_codes
                                or Person.Role.STAFF not in (task.target.access_roles or
                                                             [Person.Role.GUEST, Person.Role.STAFF]))):
                            conflict = StaffTaskOfferConflictName.TASK_UNREACHABLE
                        elif (conflict is None and not _route_arrives_before_deadline(
                                recipient_route, run.simulation_time, reception_deadline)):
                            conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
                        elif conflict is None:
                            conflict = _staff_task_shift_conflict(
                                recipient, run.simulation_time, recipient_route, service_seconds,
                                task.template_code, staff_break_windows,
                            )
                    offer_expires_at = min(run.simulation_time + definition.review_interval_seconds,
                                           task.expires_at)
                    if conflict is None and offer_expires_at <= run.simulation_time:
                        conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
                    if conflict is not None:
                        actors = [person.code]
                        if recipient is not None:
                            actors.append(recipient.code)
                        _record_staff_task_offer_conflict(
                            run, task, person, request, next_event_sequence, selected, conflict, actors,
                        )
                        next_event_sequence += 1
                        retry_person_codes.add(person.code)
                        event_kind = StaffWorkEventName.CLAIM_CONFLICT.value
                        event_actors = sorted(set(actors))
                        option_payload.update({"task_id": task.code, "task_code": task.template_code,
                                               "task_action": task_action.value,
                                               "conflict_reason": conflict.value})
                    else:
                        task.status = StaffTask.Status.OFFERED
                        task.offered_by = person
                        task.offered_to = recipient
                        task.offer_expires_at = offer_expires_at
                        task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at"])
                        option_payload.update({"task_id": task.code, "task_code": task.template_code,
                                               "task_action": task_action.value,
                                               "task_status": task.status,
                                               "target_person_id": recipient.code,
                                               "offer_expires_at": offer_expires_at})
                        created_event = WorldEvent.objects.create(
                            run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                            kind=StaffWorkEventName.OFFER_CREATED.value,
                            actors=sorted({person.code, recipient.code}), location=task.target,
                            causal_event_sequence=(task.causal_event.sequence if task.causal_event_id else None),
                            causal_decision=request, payload=option_payload.copy(),
                        )
                        task.causal_event = created_event
                        task.save(update_fields=["causal_event"])
                        next_event_sequence += 1
                        wake_event = _interrupt_sleep_for_direct_offer(
                            run=run, recipient=recipient, offer_event=created_event,
                            sequence=next_event_sequence,
                        )
                        if wake_event is not None:
                            next_event_sequence += 1
                        event_kind = StaffWorkEventName.OFFER_CREATED.value
                        event_actors = sorted({person.code, recipient.code})
                        retry_person_codes.add(recipient.code)
                else:
                    offerer = task.offered_by
                    actors = [person.code]
                    if offerer is not None:
                        actors.append(offerer.code)
                    offer_is_current = (
                        task_action in (StaffTaskOfferActionName.ACCEPT, StaffTaskOfferActionName.DECLINE)
                        and task.template_code == selected.task_code.value
                        and task.status == StaffTask.Status.OFFERED and task.owner_id is None
                        and task.offered_to_id == person.pk
                        and task.offered_by_id is not None
                        and person.supervisor_id == task.offered_by_id
                        and selected.offered_by_person_id == task.offered_by.code
                        and selected.offer_expires_at == task.offer_expires_at
                        and task.offer_expires_at is not None
                        and task.offer_expires_at > run.simulation_time
                        and task.expires_at > run.simulation_time
                        and person.job_code in {job.value for job in definition.eligible_jobs}
                    )
                    conflict = None
                    if not offer_is_current:
                        conflict = StaffTaskOfferConflictName.OFFER_NOT_PENDING
                    elif task_action == StaffTaskOfferActionName.ACCEPT:
                        already_owns_task = StaffTask.objects.filter(owner_id=person.pk).exclude(pk=task.pk).exists()
                        has_open_activity = Activity.objects.filter(
                            run=run, person=person, status__in=OPEN_ACTIVITY_STATUSES,
                        ).exists()
                        route = route_between(graph, person.location.code, task.target.code)
                        if already_owns_task:
                            conflict = StaffTaskOfferConflictName.RECIPIENT_ALREADY_OWNS_WORK
                        elif task.template_code == StaffWorkName.RECEPTION_SERVICE.value and (
                                not ReceptionServiceRequest.objects.filter(
                                    run=run, service_task=task,
                                    status=ReceptionServiceRequest.Status.QUEUED,
                                ).exists()
                                or task.reception_service_request.deadline_at <= run.simulation_time):
                            conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
                        elif has_open_activity:
                            conflict = StaffTaskOfferConflictName.RECIPIENT_BUSY
                        elif (route is None or task.target.code not in person.known_location_codes
                              or person.role not in task.target.access_roles):
                            conflict = StaffTaskOfferConflictName.TASK_UNREACHABLE
                        elif (task.template_code == StaffWorkName.RECEPTION_SERVICE.value
                              and not _route_arrives_before_deadline(
                                  route, run.simulation_time,
                                  task.reception_service_request.deadline_at,
                              )):
                            conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
                        else:
                            _, duty_state, _ = staff_duty_context(
                                StaffScheduleName(person.staff_schedule_code), run.simulation_time,
                                staff_break_windows,
                            )
                            frozen_commitment = _frozen_offer_commitment(request, selected, definition)
                            rostered_meal_duty = _rostered_for_meal_task(person, task, staff_break_windows)
                            current_commitment = (
                                StaffWorkCommitmentName.SHIFT_DUTY
                                if duty_state == StaffDutyStateName.ON_SHIFT or rostered_meal_duty else
                                StaffWorkCommitmentName.VOLUNTARY
                                if duty_state == StaffDutyStateName.OFF_SHIFT
                                and definition.allow_off_shift_volunteer else None
                            )
                            option_payload["commitment"] = (
                                frozen_commitment.value if frozen_commitment else None
                            )
                            if current_commitment is None:
                                conflict = (
                                    StaffTaskOfferConflictName.STAFF_OFF_SHIFT
                                    if duty_state == StaffDutyStateName.OFF_SHIFT else
                                    StaffTaskOfferConflictName.WORK_COMMITMENT_CHANGED
                                )
                            elif frozen_commitment != current_commitment:
                                conflict = (
                                    StaffTaskOfferConflictName.STAFF_OFF_SHIFT
                                    if frozen_commitment == StaffWorkCommitmentName.SHIFT_DUTY
                                    and duty_state == StaffDutyStateName.OFF_SHIFT else
                                    StaffTaskOfferConflictName.WORK_COMMITMENT_CHANGED
                                )
                            elif current_commitment == StaffWorkCommitmentName.SHIFT_DUTY:
                                conflict = (None if rostered_meal_duty else _staff_task_shift_conflict(
                                    person, run.simulation_time, route, service_seconds,
                                    task.template_code, staff_break_windows,
                                ))
                        if (conflict is None and task.meal_service_location_id is not None
                                and not MealPreparation.objects.filter(task=task).exists()
                                and not MealRequest.objects.filter(
                                    run=run, service_location_id=task.meal_service_location_id,
                                    status=MealRequestStatusName.PENDING.value,
                                    **({"service_window": task.meal_service_window,
                                        "occurrence_open_at": task.meal_window_open_at,
                                        "occurrence_close_at": task.meal_window_close_at}
                                       if task.meal_service_window else {}),
                                ).exists()):
                            task.status = StaffTask.Status.EXPIRED
                            task.offered_by = None
                            task.offered_to = None
                            task.offer_expires_at = None
                            task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at"])
                            conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
                    if conflict is not None:
                        _record_staff_task_offer_conflict(
                            run, task, person, request, next_event_sequence, selected, conflict, actors,
                        )
                        next_event_sequence += 1
                        retry_person_codes.add(person.code)
                        event_kind = StaffWorkEventName.CLAIM_CONFLICT.value
                        event_actors = sorted(set(actors))
                        option_payload.update({"task_id": task.code, "task_code": task.template_code,
                                               "task_action": task_action.value,
                                               "conflict_reason": conflict.value})
                    elif task_action == StaffTaskOfferActionName.ACCEPT:
                        offer_event_sequence = task.causal_event.sequence if task.causal_event_id else None
                        task.status = StaffTask.Status.CLAIMED
                        task.owner = person
                        task.offered_by = None
                        task.offered_to = None
                        task.offer_expires_at = None
                        task.causal_decision = request
                        task.save(update_fields=["status", "owner", "offered_by", "offered_to",
                                                 "offer_expires_at", "causal_decision"])
                        target = task.target
                        route = route_between(graph, person.location.code, target.code)
                        stage = (ActivityStageName.TRAVEL.value if route else
                                 ActivityStageName.ACCESS_CHECK.value
                                 if task.template_code == StaffWorkName.GUEST_ROOM_CLEANING.value
                                 else ActivityStageName.SERVICE.value)
                        remaining = route[0]["seconds"] if route else service_seconds
                        activity = Activity.objects.create(
                            run=run, person=person, kind=ActivityKindName.STAFF_WORK.value,
                            activity_code=task.template_code, staff_task=task,
                            status=Activity.Status.RUNNING, origin=person.location, target=target,
                            route=route, route_index=0, stage=stage, created_sequence=next_activity_sequence,
                            started_at=run.simulation_time, due_at=run.simulation_time + remaining,
                            duration_seconds=service_seconds, remaining_seconds=remaining,
                            open_token=person.code, causal_decision=request,
                        )
                        next_activity_sequence += 1
                        created += 1
                        option_payload.update({"task_id": task.code, "task_code": task.template_code,
                                               "task_action": task_action.value,
                                               "task_status": task.status,
                                               "activity_id": str(activity.pk)})
                        accepted_event = WorldEvent.objects.create(
                            run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                            kind=StaffWorkEventName.OFFER_ACCEPTED.value,
                            actors=sorted(set(actors)), location=task.target,
                            causal_event_sequence=offer_event_sequence,
                            causal_decision=request, payload=option_payload.copy(),
                        )
                        task.causal_event = accepted_event
                        task.save(update_fields=["causal_event"])
                        next_event_sequence += 1
                        event_kind = StaffWorkEventName.OFFER_ACCEPTED.value
                        event_actors = sorted(set(actors))
                    else:
                        offer_event_sequence = task.causal_event.sequence if task.causal_event_id else None
                        task.status = (StaffTask.Status.EXPIRED if task.expires_at <= run.simulation_time
                                       else StaffTask.Status.AVAILABLE)
                        task.offered_by = None
                        task.offered_to = None
                        task.offer_expires_at = None
                        task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at"])
                        option_payload.update({"task_id": task.code, "task_code": task.template_code,
                                               "task_action": task_action.value,
                                               "task_status": task.status})
                        declined_event = WorldEvent.objects.create(
                            run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                            kind=StaffWorkEventName.OFFER_DECLINED.value,
                            actors=sorted(set(actors)), location=task.target,
                            causal_event_sequence=offer_event_sequence,
                            causal_decision=request, payload=option_payload.copy(),
                        )
                        task.causal_event = declined_event
                        task.save(update_fields=["causal_event"])
                        next_event_sequence += 1
                        event_kind = StaffWorkEventName.OFFER_DECLINED.value
                        event_actors = sorted(set(actors))
                        if task.status == StaffTask.Status.AVAILABLE:
                            review_at = min(run.simulation_time + definition.review_interval_seconds,
                                            task.expires_at)
                            for participant in (offerer, person):
                                if participant is not None and review_at > run.simulation_time:
                                    StaffTaskResponse.objects.update_or_create(
                                        task=task, person=participant,
                                        defaults={"deferred_until": review_at, "causal_decision": request},
                                    )
                            deferred_codes = set(task.responses.filter(
                                deferred_until__gt=run.simulation_time,
                            ).values_list("person__code", flat=True))
                            eligible_codes = [code for code in _eligible_staff_codes(run, definition)
                                              if code not in deferred_codes]
                            retry_person_codes.update(eligible_codes)
                            reopened_event = WorldEvent.objects.create(
                                run=run, sequence=next_event_sequence,
                                simulation_time=run.simulation_time,
                                kind=StaffWorkEventName.AVAILABLE.value,
                                actors=eligible_codes, location=task.target,
                                causal_event_sequence=declined_event.sequence,
                                causal_decision=request,
                                payload={"task_id": task.code, "task_code": task.template_code,
                                         "released_after_offer_decline": True},
                            )
                            task.causal_event = reopened_event
                            task.save(update_fields=["causal_event"])
                            next_event_sequence += 1
            elif isinstance(selected, RoomVisitAccessOption):
                occupancy_observed = False
                visit = RoomVisitRequest.objects.select_for_update().select_related(
                    "requester", "task", "activity", "target", "causal_event",
                ).get(run=run, code=selected.request_id, requester=person)
                if (visit.status != RoomVisitRequest.Status.EXPIRED
                        or visit.deadline_at > run.simulation_time
                        or visit.task.status != StaffTask.Status.PAUSED
                        or visit.task.owner_id != person.pk
                        or visit.activity.status != Activity.Status.INTERRUPTED):
                    raise DecisionError("stale_room_visit", "The timed-out room visit is no longer available")
                if (selected.action == RoomVisitAccessActionName.USE_KEY
                        and Person.objects.filter(run=run, location=visit.target,
                                                  role=Person.Role.GUEST).exists()):
                    visit.status = RoomVisitRequest.Status.CANCELLED
                    visit.save(update_fields=["status"])
                    visit.activity.status = Activity.Status.CANCELLED
                    visit.activity.remaining_seconds = 0
                    visit.activity.resource_requested_at = None
                    visit.activity.open_token = None
                    visit.activity.save(update_fields=["status", "remaining_seconds", "resource_requested_at",
                                                       "open_token"])
                    _release_room_visit_task(run, visit, request)
                    event_kind = RoomVisitEventName.ACCESS_BLOCKED.value
                    event_payload = {"request_id": visit.code, "task_id": visit.task.code,
                                     "observation": "room_occupied", "outcome": "cleaning_not_started"}
                    occupancy_observed = True
                    retry_person_codes.add(person.code)
                elif selected.action == RoomVisitAccessActionName.USE_KEY:
                    visit.status = RoomVisitRequest.Status.RESOLVED
                    visit.save(update_fields=["status"])
                    visit.task.status = StaffTask.Status.CLAIMED
                    visit.task.save(update_fields=["status"])
                    visit.activity.status = Activity.Status.RUNNING
                    visit.activity.stage = ActivityStageName.SERVICE.value
                    visit.activity.remaining_seconds = visit.activity.duration_seconds
                    visit.activity.due_at = run.simulation_time + visit.activity.duration_seconds
                    visit.activity.interrupted_at = None
                    visit.activity.open_token = person.code
                    visit.activity.save(update_fields=["status", "stage", "remaining_seconds", "due_at",
                                                       "interrupted_at", "open_token"])
                    event_kind = RoomVisitEventName.KEY_USED.value
                    event_payload = {"request_id": visit.code, "task_id": visit.task.code,
                                     "activity_id": str(visit.activity_id), "outcome": "empty_room_entered"}
                else:
                    visit.status = RoomVisitRequest.Status.CANCELLED
                    visit.save(update_fields=["status"])
                    visit.activity.status = Activity.Status.CANCELLED
                    visit.activity.remaining_seconds = 0
                    visit.activity.resource_requested_at = None
                    visit.activity.open_token = None
                    visit.activity.save(update_fields=["status", "remaining_seconds", "resource_requested_at",
                                                       "open_token"])
                    _release_room_visit_task(run, visit, request)
                    event_kind = RoomVisitEventName.SKIPPED.value
                    event_payload = {"request_id": visit.code, "task_id": visit.task.code,
                                     "outcome": "housekeeper_left_room"}
                    retry_person_codes.add(person.code)
                outcome_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                    kind=event_kind, actors=[person.code], location=visit.target,
                    causal_event_sequence=visit.causal_event.sequence, causal_decision=request,
                    payload=event_payload,
                )
                before_access_activity = activity_state_before.get(visit.activity.pk)
                after_access_activity = {
                    "status": visit.activity.status, "stage": visit.activity.stage,
                    "wait_reason": visit.activity.wait_reason,
                }
                if before_access_activity is not None and before_access_activity != after_access_activity:
                    activity_history_causes[visit.activity.pk] = (
                        request, outcome_event.sequence,
                        event_payload.get("outcome", event_kind),
                    )
                if occupancy_observed:
                    Evidence.objects.create(
                        run=run, owner=person, subject_kind=EvidenceSubjectKind.WORLD.value,
                        subject_code=visit.target.code, predicate="occupancy", value="occupied",
                        kind=EvidenceKind.OBSERVED.value, source="housekeeping_work_key_entry",
                        learned_at=run.simulation_time, effective_at=run.simulation_time,
                        event=outcome_event,
                    )
                next_event_sequence += 1
                option_payload.update({"room_visit_id": visit.code,
                                       "room_visit_action": selected.action.value})
            elif isinstance(selected, RoomVisitResponseOption):
                response = RoomVisitResponse.objects.select_for_update().select_related(
                    "request", "request__causal_event", "request__target",
                ).get(request__run=run, request__code=selected.request_id, person=person)
                if (response.status != RoomVisitResponse.Status.PENDING
                        or response.request.status != RoomVisitRequest.Status.PENDING
                        or response.request.deadline_at <= run.simulation_time):
                    raise DecisionError("stale_room_visit", "The room visit request is no longer awaiting this response")
                response.status = {
                    RoomVisitResponseActionName.ALLOW: RoomVisitResponse.Status.ALLOWED,
                    RoomVisitResponseActionName.REFUSE: RoomVisitResponse.Status.REFUSED,
                    RoomVisitResponseActionName.IGNORE: RoomVisitResponse.Status.IGNORED,
                }[selected.action]
                response.responded_at = run.simulation_time
                response.causal_decision = request
                response.save(update_fields=["status", "responded_at", "causal_decision"])
                option_payload.update({"room_visit_id": response.request.code,
                                       "room_visit_response": selected.action.value})
                event_kind = RoomVisitEventName.RESPONSE_RECORDED.value
                outcome_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                    kind=event_kind, actors=[person.code], location=response.request.target,
                    causal_event_sequence=response.request.causal_event.sequence,
                    causal_decision=request, payload=option_payload,
                )
                _record_room_visit_experience(
                    event=outcome_event, owner=person, visit=response.request,
                    predicate=EvidencePredicate.ROOM_VISIT_RESPONSE,
                    value={"request_id": response.request.code,
                           "purpose": response.request.purpose,
                           "target_location_code": response.request.target.code,
                           "action": selected.action.value},
                )
                next_event_sequence += 1
                touched_room_visits.add(response.request.code)
            elif isinstance(selected, PressureDeferralOption):
                existing = person.pressure_deferrals.get(selected.pressure.value, {})
                repeat_count = existing.get("repeat_count", 0)
                if (selected.review_at != run.simulation_time + selected.review_interval_seconds
                        or selected.review_interval_seconds != pressure_deferral_review_interval(repeat_count)):
                    raise DecisionError("invalid_pressure_deferral", "Frozen pressure review is inconsistent")
                person.pressure_deferrals = {
                    **person.pressure_deferrals,
                    selected.pressure.value: {
                        "review_at": selected.review_at,
                        "repeat_count": repeat_count + 1,
                        "causal_decision_id": request.pk,
                    },
                }
                person.save(update_fields=["pressure_deferrals"])
                option_payload.update({"deferred_pressure": selected.pressure.value,
                                       "review_at": selected.review_at,
                                       "repeat_count": repeat_count + 1})
            elif isinstance(selected, StaffWorkOption):
                if selected.task_id is None:
                    category_task, _ = _select_room_cleaning_task(
                        run, person, selected.candidate_task_ids, graph, selected.commitment,
                    )
                    if category_task is None:
                        WorldEvent.objects.create(
                            run=run, sequence=next_event_sequence,
                            simulation_time=run.simulation_time,
                            kind=StaffWorkEventName.CLAIM_CONFLICT.value,
                            actors=[person.code], causal_decision=request,
                            payload={"task_code": selected.task_code.value,
                                     "task_action": selected.action.value,
                                     "candidate_count": len(selected.candidate_task_ids),
                                     "outcome": "no_eligible_work"},
                        )
                        next_event_sequence += 1
                        request.status = DecisionRequest.Status.APPLIED
                        request.save(update_fields=["status"])
                        # Resolve this stale frozen choice once. An immediate retry would
                        # present the same category before any new engine event can change eligibility.
                        continue
                    selected = selected.model_copy(update={"task_id": category_task.code})
                task = StaffTask.objects.select_for_update().select_related("target", "owner").get(
                    run=run, code=selected.task_id)
                _validate_staff_task_scope(run, person, task)
                definition = STAFF_WORK_DEFINITIONS[selected.task_code]
                if selected.action == StaffWorkActionName.ACCEPT:
                    reception_conflict = None
                    if task.template_code == StaffWorkName.RECEPTION_SERVICE.value:
                        reception_request = ReceptionServiceRequest.objects.select_for_update().filter(
                            run=run, service_task=task,
                            status=ReceptionServiceRequest.Status.QUEUED,
                        ).select_related("inquiry").first()
                        reception_route = route_between(graph, person.location.code, task.target.code)
                        if (reception_request is None
                                or not _reception_request_has_open_slot(run, reception_request)
                                or reception_request.deadline_at <= run.simulation_time
                                or reception_route is None
                                or run.simulation_time + sum(leg["seconds"] for leg in reception_route)
                                >= reception_request.deadline_at):
                            reception_conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
                        elif person.job_code != StaffJobName.RECEPTIONIST.value:
                            reception_conflict = StaffTaskOfferConflictName.RECIPIENT_JOB_INELIGIBLE
                    service_seconds = _staff_task_service_seconds(run, task.template_code, definition)
                    already_owns_task = StaffTask.objects.filter(
                        owner_id=person.pk).exclude(pk=task.pk).exists()
                    conflict = reception_conflict
                    _, current_duty_state, _ = staff_duty_context(
                        person.staff_schedule_code, run.simulation_time,
                        staff_break_windows,
                    ) if person.staff_schedule_code else (None, None, 0)
                    rostered_meal_window_duty = _rostered_for_meal_task(
                        person, task, staff_break_windows,
                    )
                    expected_commitment = (
                        StaffWorkCommitmentName.SHIFT_DUTY
                        if current_duty_state == StaffDutyStateName.ON_SHIFT
                        or rostered_meal_window_duty else
                        StaffWorkCommitmentName.VOLUNTARY
                        if current_duty_state == StaffDutyStateName.OFF_SHIFT else None
                    )
                    route = route_between(graph, person.location.code, task.target.code)
                    if (task.template_code == StaffWorkName.RECEPTION_SERVICE.value
                            and route is not None):
                        deadline = ReceptionServiceRequest.objects.filter(
                            run=run, service_task=task,
                            status=ReceptionServiceRequest.Status.QUEUED,
                        ).values_list("deadline_at", flat=True).first()
                        if (deadline is not None and run.simulation_time
                                + sum(leg["seconds"] for leg in route) >= deadline):
                            reception_conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
                    if conflict is not None:
                        pass
                    elif reception_conflict is not None:
                        conflict = reception_conflict
                    elif task.status != StaffTask.Status.AVAILABLE or task.owner_id is not None:
                        conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
                    elif already_owns_task:
                        conflict = StaffTaskOfferConflictName.RECIPIENT_ALREADY_OWNS_WORK
                    elif selected.rostered_meal_window_duty != rostered_meal_window_duty:
                        conflict = StaffTaskOfferConflictName.WORK_COMMITMENT_CHANGED
                    elif (route is None or task.target.code not in person.known_location_codes
                          or Person.Role.STAFF not in (task.target.access_roles or
                                                       [Person.Role.GUEST, Person.Role.STAFF])):
                        conflict = StaffTaskOfferConflictName.TASK_UNREACHABLE
                    elif selected.commitment != expected_commitment or expected_commitment is None:
                        conflict = (StaffTaskOfferConflictName.STAFF_OFF_SHIFT
                                    if selected.commitment == StaffWorkCommitmentName.SHIFT_DUTY
                                    and current_duty_state == StaffDutyStateName.OFF_SHIFT
                                    else StaffTaskOfferConflictName.WORK_COMMITMENT_CHANGED)
                    else:
                        conflict = (None if (selected.commitment == StaffWorkCommitmentName.VOLUNTARY
                                             or rostered_meal_window_duty)
                                    else _staff_task_shift_conflict(
                                        person, run.simulation_time, route, service_seconds,
                                        task.template_code, staff_break_windows,
                                    ))
                    if (conflict is None and task.meal_service_location_id is not None
                            and not MealPreparation.objects.filter(task=task).exists()
                            and not MealRequest.objects.filter(
                                run=run, service_location_id=task.meal_service_location_id,
                                status=MealRequestStatusName.PENDING.value,
                                **({"service_window": task.meal_service_window,
                                    "occurrence_open_at": task.meal_window_open_at,
                                    "occurrence_close_at": task.meal_window_close_at}
                                   if task.meal_service_window else {}),
                            ).exists()):
                        task.status = StaffTask.Status.EXPIRED
                        task.save(update_fields=["status"])
                        conflict = StaffTaskOfferConflictName.TASK_UNAVAILABLE
                    if conflict is not None:
                        option_payload.update({"task_id": task.code, "task_code": task.template_code,
                                               "task_action": selected.action.value,
                                               "conflict_reason": conflict.value})
                        event_kind = StaffWorkEventName.CLAIM_CONFLICT.value
                        retry_person_codes.add(person.code)
                    else:
                        if selected.interrupts_activity is not None:
                            _interrupt_for_decision(
                                run=run, person=person, request=request,
                                context=selected.interrupts_activity, sequence=next_event_sequence,
                            )
                            next_event_sequence += 1
                            person.intention = ""
                            person.save(update_fields=["intention"])
                        task.status = StaffTask.Status.CLAIMED
                        task.owner = person
                        task.causal_decision = request
                        if selected.task_code == StaffWorkName.GUEST_NOTICE_POSTING:
                            intent = selected.communication_intent
                            if intent is None:
                                raise DecisionError("notice_intent_missing",
                                                    "Accepting guest notice work requires a selected claim bundle")
                            source_evidence = Evidence.objects.filter(
                                run=run, owner=person, subject_kind="world", subject_code="restaurant",
                                predicate="restaurant_meal_service_report",
                                event__kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
                            ).order_by("-learned_at", "-id").first()
                            if source_evidence is None or not all(
                                    source_evidence.value.get(claim.value) is True
                                    for claim in NOTICE_CLAIM_BUNDLES[intent]):
                                raise DecisionError("notice_source_evidence_missing",
                                                    "The selected notice claims are not in the manager's report")
                            option_payload.update({
                                "communication_intent": intent.value,
                                "claim_ids": [claim.value for claim in NOTICE_CLAIM_BUNDLES[intent]],
                                "board_id": "reception-information-board",
                                "audience": "guests", "word_limit": 24,
                                "source_event_sequence": source_evidence.event.sequence,
                            })
                        task.save(update_fields=["status", "owner", "causal_decision"])
                        target = task.target
                        stage = (ActivityStageName.TRAVEL.value if route else
                                 ActivityStageName.ACCESS_CHECK.value
                                 if task.template_code == StaffWorkName.GUEST_ROOM_CLEANING.value
                                 else ActivityStageName.SERVICE.value)
                        remaining = route[0]["seconds"] if route else service_seconds
                        Activity.objects.create(
                            run=run, person=person, kind=ActivityKindName.STAFF_WORK.value,
                            activity_code=task.template_code,
                            staff_task=task, status=Activity.Status.RUNNING, origin=person.location, target=target,
                            route=route, route_index=0, stage=stage, created_sequence=next_activity_sequence,
                            started_at=run.simulation_time, due_at=run.simulation_time + remaining,
                            duration_seconds=service_seconds, remaining_seconds=remaining,
                            open_token=person.code, causal_decision=request,
                        )
                        next_activity_sequence += 1
                        created += 1
                        event_kind = StaffWorkEventName.ACCEPTED.value
                elif selected.action == StaffWorkActionName.RESUME:
                    if task.status != StaffTask.Status.PAUSED or task.owner_id != person.pk:
                        raise DecisionError("stale_task", "The paused task is no longer owned by this person")
                    activity = task.activities.filter(status=Activity.Status.INTERRUPTED).order_by("-id").first()
                    if activity is None:
                        raise DecisionError("missing_task_activity", "The paused task has no interrupted activity to resume")
                    route = route_between(graph, person.location.code, task.target.code)
                    conflict = (StaffTaskOfferConflictName.TASK_UNREACHABLE if route is None else
                                _staff_task_shift_conflict(
                                    person, run.simulation_time, route,
                                    _paused_task_service_seconds(task, definition),
                                    task.template_code, staff_break_windows,
                                ))
                    if conflict is not None:
                        option_payload.update({"task_id": task.code, "task_code": task.template_code,
                                               "task_action": selected.action.value,
                                               "conflict_reason": conflict.value})
                        event_kind = StaffWorkEventName.CLAIM_CONFLICT.value
                        retry_person_codes.add(person.code)
                    else:
                        activity.status = Activity.Status.RUNNING
                        activity.open_token = person.code
                        activity.interrupted_at = None
                        activity.due_at = run.simulation_time + activity.remaining_seconds
                        activity.save(update_fields=["status", "open_token", "interrupted_at", "due_at"])
                        task.status = StaffTask.Status.CLAIMED
                        task.review_at = None
                        task.review_decision = None
                        task.save(update_fields=["status", "review_at", "review_decision"])
                        created += 1
                        event_kind = StaffWorkEventName.RESUMED.value
                elif selected.action == StaffWorkActionName.RELEASE:
                    if task.status != StaffTask.Status.PAUSED or task.owner_id != person.pk:
                        raise DecisionError("stale_task", "The paused task is no longer owned by this person")
                    if task.template_code == StaffWorkName.KITCHEN_PREPARATION.value:
                        abandoned_activity = task.activities.filter(
                            person=person, status=Activity.Status.INTERRUPTED,
                        ).order_by("-id").first()
                        if abandoned_activity is not None:
                            abandoned_activity.status = Activity.Status.CANCELLED
                            abandoned_activity.completed_at = run.simulation_time
                            abandoned_activity.remaining_seconds = 0
                            abandoned_activity.open_token = None
                            abandoned_activity.save(update_fields=[
                                "status", "completed_at", "remaining_seconds", "open_token",
                            ])
                            option_payload["abandoned_activity_id"] = abandoned_activity.pk
                        slot_ids = list(MealCookSlot.objects.select_for_update().filter(
                            run=run, cook_id=person.pk,
                            current_preparation__task=task,
                            current_preparation__status=MealPreparationStatusName.PREPARING.value,
                        ).values_list("pk", flat=True))
                        MealCookSlot.objects.filter(pk__in=slot_ids).update(current_preparation=None)
                    task.status = (StaffTask.Status.EXPIRED if task.expires_at <= run.simulation_time
                                   else StaffTask.Status.AVAILABLE)
                    task.owner = None
                    task.review_at = None
                    task.review_decision = None
                    task.save(update_fields=["status", "owner", "review_at", "review_decision"])
                    review_at = min(run.simulation_time + definition.review_interval_seconds,
                                    task.expires_at)
                    StaffTaskResponse.objects.update_or_create(
                        task=task, person=person,
                        defaults={"deferred_until": review_at, "causal_decision": request},
                    )
                    eligible_staff = _eligible_staff_codes(run, definition)
                    retry_person_codes.update(eligible_staff)
                    event_actors = sorted(set(eligible_staff) | {person.code})
                    event_kind = StaffWorkEventName.RELEASED.value
                elif selected.action == StaffWorkActionName.DEFER:
                    if task.status != StaffTask.Status.PAUSED or task.owner_id != person.pk:
                        raise DecisionError("stale_task", "The paused task is no longer owned by this person")
                    task.review_at = run.simulation_time + definition.review_interval_seconds
                    task.review_decision = request
                    task.save(update_fields=["review_at", "review_decision"])
                    event_kind = StaffWorkEventName.DEFERRED.value
                option_payload.update({"task_id": task.code, "task_code": task.template_code,
                                       "task_action": selected.action.value,
                                       "task_status": task.status})
                if selected.commitment is not None:
                    option_payload["commitment"] = selected.commitment.value
                task_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                    kind=event_kind, actors=event_actors, location=task.target,
                    causal_event_sequence=(task.causal_event.sequence if task.causal_event_id else None),
                    causal_decision=request, payload=option_payload.copy(),
                )
                if (selected.action == StaffWorkActionName.RELEASE
                        or (selected.action == StaffWorkActionName.ACCEPT
                            and selected.task_code == StaffWorkName.GUEST_NOTICE_POSTING)):
                    task.causal_event = task_event
                    task.save(update_fields=["causal_event"])
                next_event_sequence += 1
            elif isinstance(selected, DecisionOption):
                applied = catalog.apply(
                    f"activity:{selected.activity_code}", selected, {
                        "run": run,
                        "request": request,
                        "packet": packet,
                        "person": person,
                        "graph": graph,
                        "water_travel_route": water_travel_route,
                        "option_payload": option_payload,
                        "retry_person_codes": retry_person_codes,
                        "next_event_sequence": next_event_sequence,
                        "next_activity_sequence": next_activity_sequence,
                        "created": created,
                    },
                )
                next_event_sequence = applied["next_event_sequence"]
                next_activity_sequence = applied["next_activity_sequence"]
                created = applied["created"]
            else:
                raise DecisionError("unregistered_action", "Selected option has no domain action handler")
            if event_kind == DecisionEventName.APPLIED.value:
                applied_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                    kind=DecisionEventName.APPLIED.value, actors=[person.code], location=person.location,
                    causal_decision=request, payload=option_payload,
                )
                next_event_sequence += 1
                if pending_coallocation_approval is not None:
                    proposal, room = pending_coallocation_approval
                    StaffRoomAllocation.objects.create(
                        run=run, person=proposal.requester, room=room,
                        allocated_at=run.simulation_time, causal_event=applied_event,
                        sleeping_place=_assign_staff_room_sleeping_place(run, room),
                    )
                    _finish_staff_room_coallocation(
                        proposal, StaffRoomCoallocationRequest.Status.APPROVED,
                        run.simulation_time, room=room,
                    )
                if pending_time_share_action is not None:
                    proposal, consent, action = pending_time_share_action
                    consent.response_event = applied_event
                    consent.save(update_fields=["status", "responded_at", "response_event"])
                    if action == "holder_accept":
                        proposal.status = StaffRoomTimeShareRequest.Status.PENDING_REQUESTER
                        proposal.save(update_fields=["status"])
                        StaffRoomTimeShareConsent.objects.create(
                            request=proposal, person=proposal.requester,
                            role=StaffRoomTimeShareConsent.Role.REQUESTER,
                        )
                    elif action == "requester_accept":
                        proposal.status = StaffRoomTimeShareRequest.Status.APPROVED
                        proposal.save(update_fields=["status"])
                    else:
                        _finish_staff_room_time_share(
                            proposal, StaffRoomTimeShareRequest.Status.DECLINED, run.simulation_time,
                        )
                if pending_time_share_transfer is not None:
                    proposal, allocation = pending_time_share_transfer
                    source_allocation_event = allocation.causal_event
                    transfer_event = WorldEvent.objects.create(
                        run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                        kind=StaffAccommodationEventName.ROOM_TRANSFERRED.value,
                        actors=sorted([proposal.holder.code, proposal.requester.code]),
                        location=allocation.room,
                        causal_event_sequence=source_allocation_event.sequence,
                        causal_decision=request,
                        payload={"room_code": allocation.room.code,
                                 "sleeping_place_ordinal": proposal.sleeping_place.ordinal,
                                 "previous_holder_id": proposal.holder.code,
                                 "successor_id": proposal.requester.code},
                    )
                    next_event_sequence += 1
                    allocation.person = proposal.requester
                    allocation.allocated_at = run.simulation_time
                    allocation.causal_event = transfer_event
                    allocation.save(update_fields=["person", "allocated_at", "causal_event"])
                    StaffRoomTimeShareTransfer.objects.create(
                        request=proposal, run=run, sleeping_place=proposal.sleeping_place,
                        previous_holder=proposal.holder, successor=proposal.requester,
                        transferred_at=run.simulation_time,
                        source_allocation_event=source_allocation_event,
                        transfer_event=transfer_event,
                    )
                    slot = StaffRoomSleepingPlace.objects.select_for_update().get(
                        pk=proposal.sleeping_place_id, run=run,
                    )
                    slot.generation += 1
                    slot.save(update_fields=["generation"])
                    proposal.status = StaffRoomTimeShareRequest.Status.TRANSFERRED
                    proposal.resolved_at = run.simulation_time
                    proposal.save(update_fields=["status", "resolved_at"])
                    StaffRoomTimeShareReservation.objects.filter(request=proposal).delete()
            elif event_kind == StaffWorkEventName.CLAIM_CONFLICT.value:
                retry_person_codes.add(person.code)
            request.status = DecisionRequest.Status.APPLIED
            request.save(update_fields=["status"])
        for visit_code in sorted(touched_room_visits):
            visit = RoomVisitRequest.objects.select_for_update().select_related(
                "requester", "task", "activity", "target", "causal_event",
            ).get(run=run, code=visit_code)
            responses = list(visit.responses.select_for_update().select_related(
                "person", "causal_decision",
            ).order_by("person_id"))
            if any(item.status == RoomVisitResponse.Status.REFUSED for item in responses):
                visit.status = RoomVisitRequest.Status.RESOLVED
                visit.active_task = None
                visit.save(update_fields=["status", "active_task"])
                visit.activity.status = Activity.Status.CANCELLED
                visit.activity.remaining_seconds = 0
                visit.activity.resource_requested_at = None
                visit.activity.open_token = None
                visit.activity.save(update_fields=["status", "remaining_seconds", "resource_requested_at",
                                                   "open_token"])
                _release_room_visit_task(
                    run, visit, next((item.causal_decision for item in responses
                                      if item.status == RoomVisitResponse.Status.REFUSED), None),
                )
                event_actors = sorted({visit.requester.code,
                                       *(item.person.code for item in responses
                                         if item.status == RoomVisitResponse.Status.REFUSED)})
                outcome_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                    kind=RoomVisitEventName.REFUSED.value, actors=event_actors, location=visit.target,
                    causal_event_sequence=visit.causal_event.sequence,
                    causal_decision=next((item.causal_decision for item in responses
                                          if item.status == RoomVisitResponse.Status.REFUSED), None),
                    payload={"request_id": visit.code, "task_id": visit.task.code,
                             "outcome": "access_refused"},
                )
                _record_room_visit_experience(
                    event=outcome_event, owner=visit.requester, visit=visit,
                    predicate=EvidencePredicate.ROOM_VISIT_RESULT,
                    value={"request_id": visit.code,
                           "outcome": RoomVisitExperienceOutcome.PERMISSION_NOT_GRANTED.value},
                )
                activity_history_causes[visit.activity.pk] = (
                    outcome_event.causal_decision, outcome_event.sequence, "access_refused",
                )
                next_event_sequence += 1
                retry_person_codes.add(visit.requester.code)
            elif responses and all(item.status == RoomVisitResponse.Status.ALLOWED for item in responses):
                consent_decision = next((item.causal_decision for item in responses), None)
                if not _cleaning_window_open(run.simulation_time):
                    outcome_event = _record_cleaning_window_skip(
                        run, requester=visit.requester, task=visit.task, activity=visit.activity,
                        causal_event=visit.causal_event, causal_decision=consent_decision, visit=visit,
                        record_activity_transition=False,
                    )
                    activity_history_causes[visit.activity.pk] = (
                        consent_decision, outcome_event.sequence, "cleaning_window_closed",
                    )
                    retry_person_codes.add(visit.requester.code)
                    next_event_sequence = outcome_event.sequence + 1
                else:
                    visit.status = RoomVisitRequest.Status.RESOLVED
                    visit.active_task = None
                    visit.save(update_fields=["status", "active_task"])
                    visit.activity.status = Activity.Status.RUNNING
                    visit.activity.stage = ActivityStageName.SERVICE.value
                    visit.activity.remaining_seconds = visit.activity.duration_seconds
                    visit.activity.due_at = run.simulation_time + visit.activity.duration_seconds
                    visit.activity.interrupted_at = None
                    visit.activity.open_token = visit.requester.code
                    visit.activity.save(update_fields=["status", "stage", "remaining_seconds", "due_at",
                                                       "interrupted_at", "open_token"])
                    outcome_event = WorldEvent.objects.create(
                        run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                        kind=RoomVisitEventName.CLEANING_STARTED.value, actors=[visit.requester.code],
                        location=visit.target, causal_event_sequence=visit.causal_event.sequence,
                        causal_decision=consent_decision,
                        payload={"request_id": visit.code, "task_id": visit.task.code,
                                 "activity_id": str(visit.activity_id), "outcome": "all_occupants_allowed"},
                    )
                    _record_room_visit_experience(
                        event=outcome_event, owner=visit.requester, visit=visit,
                        predicate=EvidencePredicate.ROOM_VISIT_RESULT,
                        value={"request_id": visit.code,
                               "outcome": RoomVisitExperienceOutcome.ALL_OCCUPANTS_ALLOWED.value},
                    )
                    activity_history_causes[visit.activity.pk] = (
                        outcome_event.causal_decision, outcome_event.sequence, "all_occupants_allowed",
                    )
                    next_event_sequence += 1
        boundary.status = Boundary.Status.APPLIED
        boundary.save(update_fields=["status"])
        for activity in run.activities.select_related("person").filter(
                created_sequence__gte=first_new_activity_sequence).order_by("created_sequence", "id"):
            WorldEvent.objects.create(
                run=run, person=activity.person, activity_pk=activity.pk,
                sequence=next_event_sequence, simulation_time=run.simulation_time,
                kind=ActivityEventName.STARTED.value, actors=[activity.person.code],
                location=activity.person.location, causal_decision=activity.causal_decision,
                payload={"activity_id": activity.pk, "to_status": activity.status,
                         "to_stage": activity.stage, "to_wait_reason": activity.wait_reason,
                         "activity_code": activity.activity_code, "activity_kind": activity.kind},
            )
            next_event_sequence += 1
        applied_decision_ids = [item.pk for item in decisions]
        direct_offer_sequences = run.events.filter(
            kind=StaffWorkEventName.OFFER_CREATED.value,
            causal_decision_id__in=applied_decision_ids,
        ).values("sequence")
        directly_interrupted_activity_ids = set(run.events.filter(
            simulation_time=run.simulation_time,
            kind=ActivityEventName.INTERRUPTED.value,
            activity_pk__in=activity_state_before.keys(),
        ).filter(
            Q(causal_decision_id__in=applied_decision_ids)
            | Q(causal_event_sequence__in=direct_offer_sequences),
        ).values_list("activity_pk", flat=True))
        for activity in run.activities.select_related("person").filter(
                pk__in=activity_state_before.keys()).order_by("created_sequence", "id"):
            before = activity_state_before[activity.pk]
            after = {"status": activity.status, "stage": activity.stage,
                     "wait_reason": activity.wait_reason}
            if before == after:
                continue
            if (after["status"] == Activity.Status.INTERRUPTED
                    and activity.pk in directly_interrupted_activity_ids):
                # Direct decision interruptions and source-linked offer wakes
                # persist their typed event at the point of the transition. Do
                # not emit the same transition again from this snapshot diff.
                continue
            if after["status"] == Activity.Status.COMPLETE:
                event_kind = ActivityEventName.COMPLETED.value
            elif after["status"] == Activity.Status.FAILED:
                event_kind = ActivityEventName.FAILED.value
            elif after["status"] == Activity.Status.CANCELLED:
                event_kind = ActivityEventName.CANCELLED.value
            elif after["status"] == Activity.Status.INTERRUPTED:
                event_kind = ActivityEventName.INTERRUPTED.value
            elif (before["status"] != Activity.Status.RUNNING
                  and after["status"] == Activity.Status.RUNNING):
                event_kind = ActivityEventName.RESUMED.value
            else:
                event_kind = ActivityEventName.STATE_CHANGED.value
            history_cause = activity_history_causes.get(activity.pk)
            history_payload = {
                "activity_id": activity.pk,
                "from_status": before["status"], "to_status": after["status"],
                "from_stage": before["stage"], "to_stage": after["stage"],
                "from_wait_reason": before["wait_reason"],
                "to_wait_reason": after["wait_reason"],
                "activity_code": activity.activity_code, "activity_kind": activity.kind,
            }
            if history_cause is not None and history_cause[2]:
                history_payload["reason_code"] = history_cause[2]
            WorldEvent.objects.create(
                run=run, person=activity.person, activity_pk=activity.pk,
                sequence=next_event_sequence, simulation_time=run.simulation_time,
                kind=event_kind, actors=[activity.person.code], location=activity.person.location,
                causal_decision=(history_cause[0] if history_cause is not None
                                 else activity.causal_decision),
                causal_event_sequence=(history_cause[1] if history_cause is not None else None),
                payload=history_payload,
            )
            next_event_sequence += 1
        if run.history_contract_version == 1:
            max_history_sequence = run.events.filter(
                simulation_time=run.simulation_time,
            ).aggregate(value=Max("sequence"))["value"] or 0
            run.history_coverage_from = run.history_coverage_from or run.simulation_time
            run.history_coverage_through = run.simulation_time
            run.history_coverage_through_sequence = max_history_sequence
        run.revision += 1
        run.status = Run.Status.RUNNING
        updates = ["revision", "status"]
        if run.history_contract_version == 1:
            updates.extend(["history_coverage_from", "history_coverage_through",
                            "history_coverage_through_sequence"])
        run.save(update_fields=updates)
        if reception_queue_changed:
            reception_retry_codes = _ensure_front_reception_service_task(
                run, Location.objects.get(run=run, code="reception"),
            )
            retry_person_codes.update(reception_retry_codes)
        if retry_person_codes:
            freeze_decisions(
                run, person_codes=retry_person_codes, domain_catalog=catalog,
                runtime_owner_id=runtime_owner_id, fencing_generation=fencing_generation,
            )
        if command_id is not None:
            from world.run_runtime_commands import complete_run_command_locked
            complete_run_command_locked(
                run, command_id, runtime_owner_id, fencing_generation,
                {"applied": True, "waiting_for_provider": False,
                 "activities_started": created},
            )
        return created


def resolve_decisions(run, domain_catalog=None, *, runtime_owner_id=None,
                      fencing_generation=None, command_id=None):
    run.refresh_from_db()
    _require_provider_attempt_owner(
        run, runtime_owner_id, fencing_generation, operation="decision resolution",
    )
    _require_current_ruleset(run)
    boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
    if boundary is None or boundary.status == Boundary.Status.APPLIED:
        raise DecisionError("no_pending_boundary", "There is no unapplied decision boundary")
    provider = None
    for decision in boundary.decisions.order_by("id"):
        if decision.status not in (DecisionRequest.Status.ANSWERED, DecisionRequest.Status.APPLIED):
            if provider is None:
                provider = provider_for(run.provider)
            _resolve_one(
                decision.id, provider, runtime_owner_id=runtime_owner_id,
                fencing_generation=fencing_generation,
            )
    boundary.refresh_from_db()
    if boundary.decisions.exclude(status=DecisionRequest.Status.ANSWERED).exclude(
            status=DecisionRequest.Status.APPLIED).exists():
        return {"applied": False, "waiting_for_provider": True, "activities_started": 0}
    started = _apply_boundary(
        boundary.id, domain_catalog=domain_catalog,
        runtime_owner_id=runtime_owner_id, fencing_generation=fencing_generation,
        command_id=command_id,
    )
    if started < 0:
        if started == -1:
            raise DecisionError("room_use_conflict",
                                "The room's current assignment no longer permits this personal activity")
        raise DecisionError("stale_boundary", "The frozen state changed before its choices were applied")
    return {"applied": True, "waiting_for_provider": False, "activities_started": started}


def _pending_notice_distribution_requests(run):
    pending = []
    requests = DecisionRequest.objects.filter(
        boundary__run=run, status=DecisionRequest.Status.APPLIED,
    ).select_related("person", "boundary").order_by("boundary__sequence", "id")
    for request in requests:
        packet = DecisionPacket.model_validate(request.packet)
        selected = next((option for option in packet.options
                         if option.id == (request.answer or {}).get("option_id")), None)
        if not isinstance(selected, NoticeDistributionOption):
            continue
        if selected.mode == NoticeDistributionMode.NONE:
            continue
        expected = {item.board_id.value: item for item in selected.board_assignments}
        existing = list(NoticeBoardPost.objects.filter(
            run=run, decision_request=request,
        ).select_related("source_report_event", "posted_event").order_by("board_id"))
        if existing:
            if ({item.board_id for item in existing} != set(expected)
                    or any(item.source_report_event.sequence != selected.source_report_event_sequence
                           or item.mode != selected.mode.value
                           or item.claim_bundle_id != expected[item.board_id].claim_bundle_id.value
                           or item.claim_ids != [claim.value for claim in
                                                 NOTICE_CLAIM_BUNDLES[expected[item.board_id].claim_bundle_id]]
                           for item in existing)):
                raise DecisionError("notice_post_conflict",
                                    "A prior notice distribution is incomplete or conflicts with its frozen choice")
            continue
        applied_event = WorldEvent.objects.filter(
            run=run, causal_decision=request, kind=DecisionEventName.APPLIED.value,
        ).order_by("sequence").first()
        saved = (applied_event.payload.get("notice_distribution") if applied_event else None)
        expected_payload = {
            "source_report_event_sequence": selected.source_report_event_sequence,
            "mode": selected.mode.value,
            "board_assignments": [
                {"board_id": item.board_id.value,
                 "claim_bundle_id": item.claim_bundle_id.value,
                 "claim_ids": [claim.value for claim in NOTICE_CLAIM_BUNDLES[item.claim_bundle_id]]}
                for item in selected.board_assignments
            ],
        }
        if (request.person.job_code != StaffJobName.HOTEL_MANAGER.value
                or saved != expected_payload):
            raise DecisionError("notice_distribution_conflict",
                                "The applied manager distribution does not match its frozen option")
        source = WorldEvent.objects.filter(
            run=run, sequence=selected.source_report_event_sequence,
            kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
        ).first()
        report_evidence = Evidence.objects.filter(
            run=run, owner=request.person, event=source,
            subject_kind=EvidenceSubjectKind.WORLD.value, subject_code="restaurant",
            predicate="restaurant_meal_service_report",
        ).first() if source else None
        if (source is None or request.person.code not in source.actors or report_evidence is None
                or report_evidence.value != source.payload.get("claims")):
            raise DecisionError("notice_source_evidence_missing",
                                "The accepted notice distribution lost its exact report source")
        pending.append((request, selected, source))
    return pending


def _current_typed_notice_posts(run, watermark):
    latest = {}
    for post in NoticeBoardPost.objects.filter(
        run=run, posted_event__sequence__lte=watermark,
    ).select_related("posted_event").order_by("board_id", "-posted_event__sequence"):
        latest.setdefault(post.board_id, post)
    return latest


def _notice_audience_allows_owner(owner, audience):
    if audience == NoticeAudience.PUBLIC.value:
        return True
    if audience == NoticeAudience.STAFF.value:
        return owner.role == Person.Role.STAFF
    return False


def _record_notice_observation(run, owner, post, trigger_event, trigger_kind, trigger_key):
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
            or not _notice_audience_allows_owner(owner, expected_audience)
            or owner.run_id != run.pk):
        return None
    semantic_key = (f"notice-observation:{owner.pk}:{post.pk}:{trigger_kind}:{trigger_key}")
    if WorldEvent.objects.filter(run=run, kind=NoticeEventName.OBSERVED.value,
                                 payload__semantic_operation_key=semantic_key).exists():
        return None
    sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
    event = WorldEvent.objects.create(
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
    Evidence.objects.create(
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


def _physical_exposure_candidate_inputs_for_run(run, engine_event_rows):
    """Return persisted Stage4 candidates sourced by this advance's events."""
    source_event_ids = {event.pk for event in engine_event_rows if event.pk is not None}
    source_sequences = {event.sequence for event in engine_event_rows if event.sequence is not None}
    if source_sequences:
        # Some supported databases do not populate bulk-created model PKs.
        # Resolve the same persisted event rows by their unique Run sequence.
        source_event_ids.update(WorldEvent.objects.filter(
            run=run, sequence__in=source_sequences,
        ).values_list("pk", flat=True))
    if not source_event_ids:
        return PhysicalExposureCandidate.objects.none()
    return PhysicalExposureCandidate.objects.filter(
        run=run, source_event_id__in=source_event_ids,
    ).select_related("source_event__location", "source_event__person", "recipient", "location")


def _record_candidate_notice_observations(run, candidates):
    """Adapt validated Stage4 physical triggers into existing notice observations."""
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
        if not _notice_audience_allows_owner(owner, audience):
            continue
        trigger_key = f"source-event:{trigger.pk}"
        validated.append((owner, trigger, board_id, trigger_key))

    if not validated:
        return
    board_ids = {row[2] for row in validated}
    max_sequence = max(row[1].sequence for row in validated)
    posts_by_board = {}
    for post in NoticeBoardPost.objects.filter(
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
        _record_notice_observation(
            run, owner, post, trigger, f"{trigger.location.code}_presence", trigger_key,
        )


def _record_typed_notice_observations(run, result, engine_event_rows, old_posts, new_posts):
    candidate_inputs = _physical_exposure_candidate_inputs_for_run(run, engine_event_rows)
    _record_candidate_notice_observations(run, candidate_inputs)
    for item in result.get("events", []):
        if item.get("kind") == NoticeEventName.PASSAGE_ATTEMPTED.value:
            attempt = next((row for row in engine_event_rows
                            if row.kind == NoticeEventName.PASSAGE_ATTEMPTED.value
                            and row.payload.get("attempt_key") == item.get("attempt_key")), None)
            post = old_posts.get(NoticeBoardId.RESTAURANT_ENTRANCE.value)
            owner = Person.objects.filter(run=run, code=item.get("person_id")).select_related("location").first()
            if attempt is not None and owner is not None and post is not None:
                _record_notice_observation(run, owner, post, attempt,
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
                            and row.location_id == (Location.objects.filter(run=run,
                                                        code=item["location_id"]).values_list("id", flat=True).first())
                            and row.simulation_time == item.get("time")), None)
            if trigger is None:
                continue
            post = NoticeBoardPost.objects.filter(
                run=run, board_id=board_id, posted_event__sequence__lt=trigger.sequence,
            ).select_related("posted_event").order_by("-posted_event__sequence").first()
            owner = Person.objects.filter(run=run, code=item.get("person_id")).select_related(
                "location",
            ).first()
            if post is not None and owner is not None:
                activity_id = item.get("activity_id")
                if activity_id is None:
                    continue
                _record_notice_observation(run, owner, post, trigger,
                                           f"{item['location_id']}_presence",
                                           f"activity:{activity_id}")
    for post in new_posts:
        board = NoticeBoardId(post.board_id)
        definition = NOTICE_BOARD_DEFINITIONS[board]
        location_code = definition.get("location_code")
        if location_code is None:
            continue
        location = Location.objects.filter(run=run, code=location_code).first()
        if location is None:
            continue
        occupants = Person.objects.filter(run=run, location=location).select_related("location").order_by("code")
        for owner in occupants:
            if not _notice_audience_allows_owner(owner, post.audience):
                continue
            _record_notice_observation(run, owner, post, post.posted_event,
                                       f"{location_code}_presence", f"post:{post.pk}")


def _prepare_manager_notice_distributions(run):
    prepared = []
    for request, option, source in _pending_notice_distribution_requests(run):
        assignments = [
            (item.board_id.value,
             [claim.value for claim in NOTICE_CLAIM_BUNDLES[item.claim_bundle_id]])
            for item in option.board_assignments
        ]
        compositions = generate_notice_distribution(
            option.mode.value, assignments,
            board_audiences={board_id.value: definition["audience"].value
                             for board_id, definition in NOTICE_BOARD_DEFINITIONS.items()},
        )
        prepared.append({
            "request_id": request.pk,
            "source_report_event_sequence": source.sequence,
            "simulation_time": run.simulation_time,
            "mode": option.mode.value,
            "assignments": [
                {"board_id": assignment.board_id.value,
                 "claim_bundle_id": assignment.claim_bundle_id.value,
                 "claim_ids": [claim.value for claim in NOTICE_CLAIM_BUNDLES[assignment.claim_bundle_id]],
                 "text": compositions[assignment.board_id.value].text,
                 "phrase_ids": list(compositions[assignment.board_id.value].phrase_ids)}
                for assignment in option.board_assignments
            ],
        })
    return prepared


def _persist_manager_notice_distributions(run, distributions, locations_by_code):
    created_posts = []
    for distribution in distributions:
        request = DecisionRequest.objects.select_for_update().select_related(
            "person", "boundary",
        ).get(pk=distribution["request_id"], boundary__run=run,
              status=DecisionRequest.Status.APPLIED)
        packet = DecisionPacket.model_validate(request.packet)
        option = next((item for item in packet.options
                       if item.id == (request.answer or {}).get("option_id")), None)
        if not isinstance(option, NoticeDistributionOption):
            raise DecisionError("notice_distribution_conflict", "Prepared request no longer selects distribution")
        source = WorldEvent.objects.select_for_update().filter(
            run=run, sequence=distribution["source_report_event_sequence"],
            kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
        ).first()
        if (source is None or source.sequence != option.source_report_event_sequence
                or request.person.code not in source.actors):
            raise DecisionError("notice_source_evidence_missing", "The frozen report source changed before posting")
        expected_boards = {item.board_id.value for item in option.board_assignments}
        existing = list(NoticeBoardPost.objects.select_for_update().filter(
            run=run, decision_request=request,
        ).order_by("board_id"))
        if existing:
            expected_by_board = {item.board_id.value: item for item in option.board_assignments}
            if ({item.board_id for item in existing} != expected_boards
                    or any(item.source_report_event_id != source.pk
                           or item.mode != option.mode.value
                           or item.claim_bundle_id != expected_by_board[item.board_id].claim_bundle_id.value
                           or item.claim_ids != [claim.value for claim in
                                                 NOTICE_CLAIM_BUNDLES[
                                                     expected_by_board[item.board_id].claim_bundle_id]]
                           for item in existing)):
                raise DecisionError("notice_post_conflict", "A duplicate or partial manager distribution exists")
            continue
        if {item["board_id"] for item in distribution["assignments"]} != expected_boards:
            raise DecisionError("notice_distribution_conflict", "Generated board set differs from frozen choice")
        for assignment in distribution["assignments"]:
            board_id = NoticeBoardId(assignment["board_id"])
            board = NOTICE_BOARD_DEFINITIONS[board_id]
            board_location = (locations_by_code.get(board.get("location_code"))
                              if board.get("location_code") else None)
            sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
            post_event = WorldEvent.objects.create(
                run=run, sequence=sequence, simulation_time=distribution["simulation_time"],
                kind=NoticeEventName.BOARD_POSTED.value, actors=[], location=board_location,
                causal_event_sequence=source.sequence, causal_decision=request,
                payload={
                    "semantic_operation_key": f"notice-post:{request.pk}:{board_id.value}",
                    "decision_request_id": request.pk,
                    "source_report_event_sequence": source.sequence,
                    "board_id": board_id.value,
                    "audience": board["audience"].value,
                    "mode": distribution["mode"],
                    "claim_bundle_id": assignment["claim_bundle_id"],
                    "claim_ids": assignment["claim_ids"],
                },
            )
            created_posts.append(NoticeBoardPost.objects.create(
                run=run, decision_request=request, source_report_event=source,
                posted_event=post_event, board_id=board_id.value,
                audience=board["audience"].value, mode=distribution["mode"],
                claim_bundle_id=assignment["claim_bundle_id"],
                claim_ids=assignment["claim_ids"], text=assignment["text"],
                phrase_ids=assignment["phrase_ids"],
                published_at=distribution["simulation_time"],
            ))
    return created_posts


def _prepare_completed_notice_generation(run, result, *, before_provider_call=None,
                                         provider_attempt_recorder=None):
    """Generate text outside the persistence transaction and attach it to this engine step."""
    for event in list(result.get("events", [])):
        if (event.get("kind") != StaffWorkEventName.COMPLETED.value
                or event.get("task_code") != StaffWorkName.GUEST_NOTICE_POSTING.value):
            continue
        task = run.staff_tasks.select_related("causal_event").get(code=event["task_id"])
        existing_posts = run.events.filter(
            kind=NoticeEventName.POSTED.value, payload__task_id=task.code,
        ).order_by("sequence")
        existing_post = existing_posts.first()
        if existing_post is not None:
            if (existing_posts.count() != 1
                    or existing_post.payload.get("notice_id") != f"{task.code}:posted"
                    or existing_post.payload.get("board_id") != NOTICE_BOARD_ID
                    or not run.events.filter(
                        kind=StaffWorkEventName.COMPLETED.value,
                        payload__task_id=task.code,
                    ).exists()):
                raise DecisionError("notice_post_conflict",
                                    "The task already has an inconsistent or duplicate posted notice")
            event["_skip_persist"] = True
            event.pop("notice_result", None)
            continue
        person = run.people.get(code=event["person_id"])
        intent = NoticeIntentName(event.get("communication_intent")
                                  or (task.causal_event.payload.get("communication_intent")
                                      if task.causal_event_id else ""))
        source_evidence = Evidence.objects.filter(
            run=run, owner=person, subject_kind="world", subject_code="restaurant",
            predicate="restaurant_meal_service_report",
            event__kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
        ).order_by("-learned_at", "-id").first()
        if (source_evidence is None or not all(
                source_evidence.value.get(claim.value) is True
                for claim in NOTICE_CLAIM_BUNDLES[intent])):
            raise DecisionError("notice_source_evidence_missing",
                                "The notice wording request is not grounded in the manager's report")
        claims = [NOTICE_CLAIM_TEXT[claim] for claim in NOTICE_CLAIM_BUNDLES[intent]]
        try:
            if before_provider_call is not None:
                before_provider_call()
            with bind_provider_attempt_recorder(
                    provider_attempt_recorder, task=ProviderSubmission.Task.NOTICE_GENERATION):
                generated = generate_notice(claims)
        except NoticeGenerationError as error:
            if error.ambiguous:
                raise
            event["kind"] = StaffWorkEventName.PAUSED.value
            event["outcome"] = "Notice wording failed; the manager retains the owned task."
            task_state = next(item for item in result["staff_tasks"] if item["id"] == task.code)
            task_state.update({"status": StaffWorkStatusName.PAUSED.value,
                               "owner_person_id": person.code, "completed_at": None,
                               "review_at": None, "review_decision_id": None})
            activity = next(item for item in result["activities"]
                            if str(item["id"]) == str(event["activity_id"]))
            activity.update({"status": ActivityStatusName.INTERRUPTED.value,
                             "remaining_seconds": activity["duration_seconds"],
                             "open_token": None})
            activity.pop("completed_at", None)
            result["events"].append({
                "kind": NoticeEventName.GENERATION_FAILED.value,
                "time": event["time"], "person_id": person.code,
                "actor_ids": [person.code], "location_id": task.target.code,
                "causal_event_sequence": (task.causal_event.sequence if task.causal_event_id else None),
                "task_id": task.code, "intent": intent.value,
                "claim_ids": [claim.value for claim in NOTICE_CLAIM_BUNDLES[intent]],
                "source_event_sequence": (task.causal_event.payload.get("source_event_sequence")
                                           if task.causal_event_id else source_evidence.event.sequence),
                "failure": error.as_payload(),
            })
        else:
            event["notice_result"] = generated.as_payload()
    result["_manager_notice_distributions"] = _prepare_manager_notice_distributions(run)


def _prepare_completed_notice_interpretations(run, result, *, before_provider_call=None,
                                              provider_attempt_recorder=None):
    """Read the board state persisted when this advance began, before same-time posts."""
    for event in result.get("events", []):
        if event.get("kind") != ActivityEventName.COMPLETED.value:
            continue
        activity = run.activities.select_related("causal_decision", "person").filter(
            pk=event.get("activity_id"), activity_code=ActivityName.READ.value,
            target__code="reception",
        ).first()
        if activity is None or activity.person.role != Person.Role.GUEST:
            continue
        request = activity.causal_decision
        if request is None:
            continue
        packet = DecisionPacket.model_validate(request.packet)
        selected = next((option for option in packet.options
                         if option.id == (request.answer or {}).get("option_id")), None)
        if not isinstance(selected, NoticeReadOption):
            continue
        notice = _reception_notice_event(run, selected.posted_event_sequence)
        typed_post = (NoticeBoardPost.objects.select_related("posted_event").filter(
            run=run, posted_event__sequence=selected.posted_event_sequence,
            board_id=NoticeBoardId.RECEPTION.value, audience=NoticeAudience.PUBLIC.value,
        ).first() if notice is not None and notice.kind == NoticeEventName.BOARD_POSTED.value else None)
        notice_text = (typed_post.text if typed_post is not None else
                       notice.payload.get("text") if notice is not None
                       and notice.kind == NoticeEventName.POSTED.value else None)
        if notice is None or notice_text is None:
            event["notice_read_result"] = {"reader_code": activity.person.code,
                                           "notice_event_sequence": selected.posted_event_sequence,
                                           "text": None, "interpretation": None,
                                           "failure": {"code": "notice_source_missing"}}
            continue
        relevant = Evidence.objects.filter(
            run=run, owner=activity.person,
            predicate=EvidencePredicate.ACTIVITY_OUTCOME.value,
        ).order_by("-learned_at", "-id").values_list("value", flat=True)
        meal_windows = request.packet.get("meal_service_windows", {})
        breakfast = meal_windows.get("breakfast", {})
        reader_context = ([breakfast["meaning"]]
                          if selected.reason_code == NoticeReadReasonName.BREAKFAST_STATUS_UNCERTAIN
                          and isinstance(breakfast, dict) and breakfast.get("meaning") else [])
        if any(
            isinstance(value, dict) and value.get("reason_code") == "meal_service_unavailable"
            for value in relevant
        ):
            reader_context.append("You tried to obtain a meal and service was unavailable.")
        try:
            if before_provider_call is not None:
                before_provider_call()
            with bind_provider_attempt_recorder(
                    provider_attempt_recorder, task=ProviderSubmission.Task.NOTICE_INTERPRETATION):
                interpretation = interpret_notice(notice_text, reader_context)
            value = {"reader_code": activity.person.code,
                     "notice_event_sequence": notice.sequence, "text": notice_text,
                     "interpretation": interpretation.as_payload(), "failure": None}
        except NoticeGenerationError as error:
            if error.ambiguous:
                raise
            value = {"reader_code": activity.person.code,
                     "notice_event_sequence": notice.sequence, "text": notice_text,
                     "interpretation": None, "failure": error.as_payload()}
        event["notice_read_result"] = value


def _advance_has_notice_provider_work(run, result):
    if _pending_notice_distribution_requests(run):
        return True
    for item in result.get("events", []):
        if (item.get("kind") == StaffWorkEventName.COMPLETED.value
                and item.get("task_code") == StaffWorkName.GUEST_NOTICE_POSTING.value):
            return True
        if item.get("kind") != ActivityEventName.COMPLETED.value:
            continue
        activity = run.activities.select_related("causal_decision", "person").filter(
                pk=item.get("activity_id"), activity_code=ActivityName.READ.value,
                target__code="reception", person__role=Person.Role.GUEST,
        ).first()
        if activity is None or activity.causal_decision_id is None:
            continue
        packet = DecisionPacket.model_validate(activity.causal_decision.packet)
        selected = next((option for option in packet.options
                         if option.id == (activity.causal_decision.answer or {}).get("option_id")), None)
        if isinstance(selected, NoticeReadOption):
            return True
    return False


def _lock_advance_provider_owner(run_id, source_revision, owner_id, fencing_generation):
    current_run = Run.objects.select_for_update().get(pk=run_id)
    if owner_id is not None:
        from world.run_runtime_commands import assert_run_lease_locked

        if fencing_generation is None:
            raise ValueError("fencing_generation is required for an owned provider-work transition")
        assert_run_lease_locked(run_id, owner_id, fencing_generation)
    elif fencing_generation is not None:
        raise ValueError("owner_id is required for an owned provider-work transition")
    if current_run.revision != source_revision:
        raise DecisionError("stale_state", "The run changed before provider work could be claimed")
    return current_run


def _claim_advance_provider_work(run, source_revision, *, owner_id=None, fencing_generation=None):
    with transaction.atomic():
        current_run = _lock_advance_provider_owner(
            run.pk, source_revision, owner_id, fencing_generation,
        )
        if current_run.provider_attempt_contract_version == 1 and (
                owner_id is None or fencing_generation is None):
            raise ProviderAttemptHistoryError("Versioned notice work requires a fenced Run owner")
        work, created = AdvanceProviderWork.objects.get_or_create(
            run=current_run, source_revision=source_revision,
            defaults={"status": AdvanceProviderWork.Status.CLAIMED},
        )
        if created:
            if current_run.provider_attempt_contract_version == 1:
                retry_event = WorldEvent.objects.filter(
                    run=current_run, kind="provider_work_retry_authorized",
                    payload__replacement_source_revision=source_revision,
                ).order_by("sequence").last()
                retry_of = None
                if retry_event is not None:
                    previous_revision = retry_event.payload.get("source_revision")
                    previous_work = AdvanceProviderWork.objects.filter(
                        run=current_run, source_revision=previous_revision,
                    ).first()
                    retry_of = (ProviderInvocation.objects.filter(
                        advance_provider_work=previous_work,
                    ).order_by("ordinal", "started_at").last() if previous_work is not None else None)
                    if retry_of is None:
                        raise DecisionError(
                            "provider_retry_history_missing",
                            "Authorized notice retry has no retained prior invocation to link",
                        )
                create_advance_invocation_locked(
                    current_run, work, owner_generation=fencing_generation,
                    retry_of=retry_of, retry_authorization_event=retry_event,
                )
            return work, None
        work = AdvanceProviderWork.objects.select_for_update().get(pk=work.pk)
        if work.status == AdvanceProviderWork.Status.COMPLETED:
            if work.result is None:
                raise DecisionError("provider_work_result_missing",
                                    "Completed provider work has no saved engine result")
            return None, work.result
        if work.status == AdvanceProviderWork.Status.FAILED:
            raise DecisionError(work.error_code or "provider_work_failed",
                                "Provider work failed; use retry_advance_provider_work after confirming "
                                "no worker is active")
    raise DecisionError("advance_provider_work_in_progress",
                        "Provider work for this engine boundary is already in progress")


def _persist_advance_provider_work(work, source_revision, *, owner_id=None,
                                   fencing_generation=None, result=None, error_code=None):
    with transaction.atomic():
        _lock_advance_provider_owner(
            work.run_id, source_revision, owner_id, fencing_generation,
        )
        current = AdvanceProviderWork.objects.select_for_update().get(pk=work.pk)
        if current.source_revision != source_revision or current.status != AdvanceProviderWork.Status.CLAIMED:
            raise DecisionError("provider_work_claim_changed",
                                "Provider work claim changed before its result could be saved")
        current.result = result
        current.status = (AdvanceProviderWork.Status.FAILED if error_code
                          else AdvanceProviderWork.Status.COMPLETED)
        current.error_code = error_code or ""
        current.completed_at = timezone.now()
        current.save(update_fields=["result", "status", "error_code", "completed_at"])
        invocation = current.provider_invocations.filter(
            owner_generation=fencing_generation,
        ).first()
        if invocation is not None:
            recorder = ProviderAttemptRecorder(invocation, owner_id, fencing_generation)
            if error_code:
                ambiguous = recorder.has_ambiguous_submission()
                recorder.finish_invocation_locked(
                    status=(ProviderInvocation.Status.AMBIGUOUS if ambiguous
                            else ProviderInvocation.Status.FAILED),
                    resolution_code=("ambiguous_submission" if ambiguous else "provider_work_failed"),
                    error_code=error_code,
                )
            else:
                recorder.finish_invocation_locked(
                    status=ProviderInvocation.Status.COMPLETED,
                    resolution_code=("provider_submissions_recorded" if recorder.has_submissions()
                                     else "no_provider_call"),
                    result_persisted=True,
                )
        return current


def _revalidate_advance_provider_owner(run_id, source_revision, owner_id, fencing_generation):
    with transaction.atomic():
        _lock_advance_provider_owner(run_id, source_revision, owner_id, fencing_generation)


def _ensure_front_reception_service_task(run, reception):
    """Expose FIFO demand-backed tasks only for currently available service slots."""
    active_services = run.reception_service_requests.filter(
        status=ReceptionServiceRequest.Status.IN_SERVICE,
    ).count()
    available_slots = max(0, run.reception_service_capacity - active_services)
    if available_slots == 0:
        return set()

    requests = list(run.reception_service_requests.filter(
        status=ReceptionServiceRequest.Status.QUEUED,
    ).select_related("causal_event", "service_task").order_by("queued_at", "sequence"))
    if not requests:
        return set()

    definition = STAFF_WORK_DEFINITIONS[StaffWorkName.RECEPTION_SERVICE]
    eligible_codes = _eligible_staff_codes(run, definition)
    created = False
    open_task_statuses = (
        StaffTask.Status.AVAILABLE, StaffTask.Status.OFFERED,
        StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED,
    )
    for request in requests:
        if available_slots == 0:
            break
        if request.service_task_id and request.service_task.status in open_task_statuses:
            available_slots -= 1
            continue

        task_code = f"reception:{request.sequence:06}"
        available_at = run.simulation_time
        available_event = WorldEvent.objects.create(
            run=run,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=available_at, kind=StaffWorkEventName.AVAILABLE.value,
            actors=eligible_codes, location=reception,
            causal_event_sequence=request.causal_event.sequence,
            payload={"task_id": task_code,
                     "task_code": StaffWorkName.RECEPTION_SERVICE.value,
                     "request_id": request.code, "available_at": available_at},
        )
        task, _ = StaffTask.objects.update_or_create(
            run=run, code=task_code,
            defaults={
                "template_code": StaffWorkName.RECEPTION_SERVICE.value,
                "status": StaffTask.Status.AVAILABLE, "target": reception,
                "available_at": available_at,
                "expires_at": max(request.deadline_at, available_at + definition.demand_expiry_seconds),
                "causal_event": available_event, "owner": None, "offered_by": None,
                "offered_to": None, "offer_expires_at": None,
            },
        )
        request.service_task = task
        request.save(update_fields=["service_task"])
        created = True
        available_slots -= 1
    return set(eligible_codes) if created else set()


def _reception_request_has_open_slot(run, request):
    """Allow acceptance only for queued requests inside the current FIFO slot prefix."""
    active_services = run.reception_service_requests.filter(
        status=ReceptionServiceRequest.Status.IN_SERVICE,
    ).count()
    available_slots = max(0, run.reception_service_capacity - active_services)
    if available_slots == 0:
        return False
    eligible_codes = list(run.reception_service_requests.filter(
        status=ReceptionServiceRequest.Status.QUEUED,
    ).order_by("queued_at", "sequence").values_list("code", flat=True)[:available_slots])
    return request.code in eligible_codes


def _guest_board_notices_before_advance(run):
    watermark = run.events.aggregate(value=Max("sequence"))["value"] or 0
    latest_guest_notice = run.events.filter(
        kind=NoticeEventName.POSTED.value,
        sequence__lte=watermark,
        payload__board_id=NOTICE_BOARD_ID,
        payload__audience="guests",
    ).order_by("-sequence").first()
    return watermark, ({NOTICE_BOARD_ID: latest_guest_notice}
                       if latest_guest_notice is not None else {})


def _record_notice_exposure_candidates(run, notice_watermark, notices_by_board,
                                       arrival_events, people_by_code, board_locations):
    for arrival in sorted(arrival_events, key=lambda event: (event.sequence, event.id)):
        if (arrival.run_id != run.id or arrival.kind != "person_arrived"
                or arrival.location_id is None):
            continue
        for person_code in sorted(set(arrival.actors)):
            recipient = people_by_code.get(person_code)
            if (recipient is None or recipient.run_id != run.id
                    or recipient.role != Person.Role.GUEST):
                continue
            for board_id, board_location in board_locations.items():
                notice = notices_by_board.get(board_id)
                if (notice is None or notice.run_id != run.id
                        or notice.sequence > notice_watermark
                        or notice.kind != NoticeEventName.POSTED.value
                        or notice.payload.get("board_id") != board_id
                        or notice.payload.get("audience") != "guests"
                        or arrival.location_id != board_location.id
                        or notice.sequence >= arrival.sequence):
                    continue
                NoticeExposureCandidate.objects.get_or_create(
                    run=run, recipient=recipient, board_id=board_id,
                    posted_notice_event=notice,
                    defaults={"arrival_event": arrival,
                              "candidate_at": arrival.simulation_time},
                )


def _is_supported_locked_crossing_candidate_event(item):
    base_match = (
        item.get("kind") == ActivityEventName.FAILED.value
        and item.get("reason_code") == ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value
    )
    if not base_match:
        return False
    endpoints = {item.get("from_location_code"), item.get("to_location_code")}
    if (item.get("door_id") == "restaurant-entrance:corridor-f0:restaurant"
            and endpoints == {"corridor-f0", "restaurant"}):
        return item.get("location_id") == item.get("from_location_code")
    return (
        item.get("door_id") == "connection-door:lobby:reception"
        and endpoints == {"lobby", "reception"}
        and item.get("location_id") == item.get("from_location_code")
    )


def _persist_physical_exposure_candidates(run, result, source_sequences_by_event_index,
                                          people_by_code, locations_by_code,
                                          source_simulation_time, source_sequence_cursor):
    contract_version = result.get(PHYSICAL_EXPOSURE_CONTRACT_VERSION_KEY, 1)
    if (type(contract_version) is not int
            or contract_version not in (1, PHYSICAL_EXPOSURE_CONTRACT_VERSION)):
        raise DecisionError("physical_candidate_contract_version_invalid",
                            "Physical candidate metadata uses an unsupported contract version")
    if PHYSICAL_EXPOSURE_RECIPIENTS_KEY not in result:
        if contract_version != 1:
            raise DecisionError("physical_candidate_metadata_missing",
                                "A versioned physical candidate result must include its metadata list")
        # A completed pre-feature AdvanceProviderWork result has no event-time
        # recipient set. Preserve its engine outcomes, but break any certified
        # candidate interval rather than inferring from final mutable state.
        run.physical_candidate_contract_version = None
        run.physical_candidate_coverage_from = None
        run.physical_candidate_coverage_from_sequence = None
        run.physical_candidate_coverage_through = None
        run.physical_candidate_coverage_through_sequence = None
        run.save(update_fields=[
            "physical_candidate_contract_version", "physical_candidate_coverage_from",
            "physical_candidate_coverage_from_sequence", "physical_candidate_coverage_through",
            "physical_candidate_coverage_through_sequence",
        ])
        return

    entries = result[PHYSICAL_EXPOSURE_RECIPIENTS_KEY]
    engine_events = result.get("events")
    if not isinstance(entries, list) or not isinstance(engine_events, list):
        raise DecisionError("physical_candidate_metadata_invalid",
                            "Physical candidate metadata must be an event-indexed list")
    recipients_by_event_index = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise DecisionError("physical_candidate_metadata_invalid",
                                "Physical candidate metadata entry must be an object")
        event_index = entry.get("event_index")
        recipient_codes = entry.get("recipient_codes")
        if (type(event_index) is not int or event_index < 0 or event_index >= len(engine_events)
                or event_index in recipients_by_event_index
                or not isinstance(recipient_codes, list)
                or any(not isinstance(code, str) for code in recipient_codes)
                or recipient_codes != sorted(set(recipient_codes))):
            raise DecisionError("physical_candidate_metadata_invalid",
                                "Physical candidate metadata has an invalid or duplicate event association")
        recipients_by_event_index[event_index] = recipient_codes

    expected_source_indices = {
        index for index, item in enumerate(engine_events)
        if item.get("kind") == PersonHistoryEventName.ARRIVED.value
        or (contract_version == PHYSICAL_EXPOSURE_CONTRACT_VERSION
            and _is_supported_locked_crossing_candidate_event(item))
    }
    if set(recipients_by_event_index) != expected_source_indices:
        raise DecisionError("physical_candidate_metadata_incomplete",
                            "Every supported physical candidate source must have event-time metadata")

    persisted_sequence_by_index = {}
    for index in expected_source_indices:
        if index not in source_sequences_by_event_index:
            raise DecisionError("physical_candidate_source_event_missing",
                                "Every physical candidate source must be persisted")
        persisted_sequence_by_index[index] = source_sequences_by_event_index[index]

    source_events = {
        event.sequence: event for event in run.events.filter(
            sequence__in=persisted_sequence_by_index.values(),
        ).select_related("person", "location")
    }
    for event_index in sorted(expected_source_indices):
        item = engine_events[event_index]
        source_sequence = persisted_sequence_by_index[event_index]
        source_event = source_events.get(source_sequence)
        actor = people_by_code.get(item.get("person_id"))
        location = locations_by_code.get(item.get("location_id"))
        common_mismatch = (
            source_event is None or actor is None or location is None
            or source_event.run_id != run.pk
            or source_event.person_id != actor.pk
            or actor.code not in source_event.actors
            or source_event.location_id != location.pk
            or source_event.simulation_time != item.get("time")
        )
        is_arrival = item.get("kind") == PersonHistoryEventName.ARRIVED.value
        if is_arrival:
            source_mismatch = common_mismatch or source_event.kind != PersonHistoryEventName.ARRIVED.value
        else:
            source_mismatch = (
                common_mismatch or not _is_supported_locked_crossing_candidate_event(item)
                or source_event.kind != ActivityEventName.FAILED.value
                or source_event.payload.get("reason_code") != ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value
                or source_event.payload.get("door_id") != item.get("door_id")
                or source_event.payload.get("from_location_code") != item.get("from_location_code")
                or source_event.payload.get("to_location_code") != item.get("to_location_code")
                or source_event.causal_event_sequence is None
            )
        if source_mismatch:
            raise DecisionError("physical_candidate_source_event_mismatch",
                                "Physical candidate metadata must match its exact supported persisted source event")
        for recipient_code in recipients_by_event_index[event_index]:
            recipient = people_by_code.get(recipient_code)
            if (recipient is None or recipient.run_id != run.pk or recipient.pk == actor.pk
                    or recipient.code in source_event.actors):
                raise DecisionError("physical_candidate_recipient_invalid",
                                    "A physical candidate recipient must be another person in the same run")
            candidate, _ = PhysicalExposureCandidate.objects.get_or_create(
                run=run, source_event=source_event, recipient=recipient,
                defaults={"location": location, "candidate_at": source_event.simulation_time},
            )
            if (candidate.location_id != location.pk
                    or candidate.candidate_at != source_event.simulation_time):
                raise DecisionError("physical_candidate_replay_conflict",
                                    "A replayed candidate conflicts with its original source facts")

    last_sequence = run.events.aggregate(value=Max("sequence"))["value"] or 0
    if (run.physical_candidate_contract_version == contract_version
            and run.physical_candidate_coverage_through == source_simulation_time
            and run.physical_candidate_coverage_through_sequence == source_sequence_cursor):
        coverage_from = run.physical_candidate_coverage_from
        coverage_from_sequence = run.physical_candidate_coverage_from_sequence
    else:
        coverage_from = source_simulation_time
        coverage_from_sequence = source_sequence_cursor
    run.physical_candidate_contract_version = contract_version
    run.physical_candidate_coverage_from = coverage_from
    run.physical_candidate_coverage_from_sequence = coverage_from_sequence
    run.physical_candidate_coverage_through = result["simulation_time"]
    run.physical_candidate_coverage_through_sequence = last_sequence
    run.save(update_fields=[
        "physical_candidate_contract_version", "physical_candidate_coverage_from",
        "physical_candidate_coverage_from_sequence", "physical_candidate_coverage_through",
        "physical_candidate_coverage_through_sequence",
    ])


def _finalize_physical_candidate_coverage_cursor(run, result):
    if run.physical_candidate_contract_version not in (1, PHYSICAL_EXPOSURE_CONTRACT_VERSION):
        return
    run.physical_candidate_coverage_through = result["simulation_time"]
    run.physical_candidate_coverage_through_sequence = (
        run.events.aggregate(value=Max("sequence"))["value"] or 0
    )
    run.save(update_fields=[
        "physical_candidate_coverage_through", "physical_candidate_coverage_through_sequence",
    ])


def _selected_intentions_requiring_action(run, domain_catalog=None):
    """Return owners whose latest same-time applied decision selected an intent.

    A persisted intention by itself is not proof that the owner has just chosen
    it at this boundary. Only an applied intention phase opens the follow-on
    action phase; other owners with older/bootstrap intentions must not block
    engine time while unrelated activity progresses.
    """
    catalog = domain_catalog or DOMAIN_CATALOG
    decisions = DecisionRequest.objects.filter(
        boundary__run=run,
        boundary__simulation_time=run.simulation_time,
        status=DecisionRequest.Status.APPLIED,
    ).select_related("boundary").order_by("person_id", "-boundary__sequence", "-pk")
    latest_by_person = {}
    seen_person_ids = set()
    for decision in decisions:
        if decision.person_id in seen_person_ids:
            continue
        seen_person_ids.add(decision.person_id)
        packet = decision.packet
        envelope = packet.get("decision_envelope") or {}
        if envelope.get("phase") != DecisionPhaseName.INTENTION.value:
            continue
        selected_id = (decision.answer or {}).get("option_id")
        selected = next((item for item in packet.get("options", [])
                         if item.get("id") == selected_id), None)
        if (selected and selected.get("kind") == "intention"
                and selected.get("intention_code") in catalog.intentions):
            latest_by_person[decision.person_id] = selected.get("intention_code")
    return latest_by_person


def create_run_runtime(run, *, owner_id=None, fencing_generation=None, domain_catalog=None):
    catalog = domain_catalog or DOMAIN_CATALOG
    run.refresh_from_db()
    _require_current_ruleset(run)
    snapshot = _snapshot(run)
    engine_context = {"revision": run.revision, "simulation_time": snapshot["simulation_time"]}

    def complete_registered_intention(intention_code, person_state, activity_state):
        return catalog.complete_intention(intention_code, {
            "person": person_state,
            "activity": activity_state,
            "action_code": f"activity:{activity_state['activity_code']}",
            "run_id": str(run.pk),
            "simulation_time": engine_context["simulation_time"],
            "base_revision": engine_context["revision"],
        })

    return RunRuntime(
        run_id=run.pk, revision=run.revision, snapshot=snapshot,
        intention_completion_handler=complete_registered_intention,
        owner_id=owner_id, fencing_generation=fencing_generation,
        engine_context=engine_context,
    )


def _suppress_persisted_restaurant_passage_replays(run, result):
    """Keep a crossing observation idempotent when a rebuild replays its segment start."""
    passage_events = [
        item for item in result.get("events", [])
        if item.get("kind") == NoticeEventName.PASSAGE_ATTEMPTED.value
        and isinstance(item.get("attempt_key"), str)
    ]
    if not passage_events:
        return
    attempt_keys = {item["attempt_key"] for item in passage_events}
    persisted_keys = set(run.events.filter(
        kind=NoticeEventName.PASSAGE_ATTEMPTED.value,
        payload__attempt_key__in=attempt_keys,
    ).values_list("payload__attempt_key", flat=True))
    for item in passage_events:
        if item["attempt_key"] in persisted_keys:
            item["_skip_persist"] = True


def advance_run(run, domain_catalog=None, *, runtime=None, owner_id=None, fencing_generation=None,
                command_id=None):
    catalog = domain_catalog or DOMAIN_CATALOG
    run.refresh_from_db()
    _require_provider_attempt_owner(
        run, owner_id, fencing_generation, operation="advancement",
    )
    if owner_id is not None:
        from world.run_runtime_commands import assert_run_lease_locked
        with transaction.atomic():
            Run.objects.select_for_update().get(pk=run.pk)
            assert_run_lease_locked(run.pk, owner_id, fencing_generation)
    elif runtime is not None and runtime.owner_id is not None:
        raise ProviderAttemptHistoryError("Owned RunRuntime advancement requires its fencing context")
    _require_current_ruleset(run)
    if run.status == Run.Status.PAUSED:
        raise DecisionError("run_paused", "Resume the run before advancing it")
    boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
    if boundary and boundary.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
        raise DecisionError("decision_pending", "Resolve the frozen decision boundary before advancing")
    selected_intentions = _selected_intentions_requiring_action(run, catalog)
    open_person_ids = Activity.objects.filter(
        run=run, status__in=OPEN_ACTIVITY_STATUSES,
    ).values("person_id")
    ready_codes = [person.code for person in run.people.filter(
        pk__in=selected_intentions.keys(),
    ).exclude(pk__in=open_person_ids).order_by("id")
                   if person.intention == selected_intentions[person.pk]
                   and person.intention in catalog.intentions]
    if ready_codes:
        phase_boundary = freeze_decisions(
            run, person_codes=ready_codes, domain_catalog=catalog,
            runtime_owner_id=owner_id,
            fencing_generation=fencing_generation, command_id=command_id,
        )
        if phase_boundary is not None and phase_boundary.decisions.exists():
            if runtime is not None:
                runtime.invalidate()
            return {
                "simulation_time": run.simulation_time,
                "event_count": 0,
                "new_decisions": phase_boundary.decisions.count(),
                "no_future_work": False,
                "decision_phase": "action",
            }
    source_revision = run.revision
    if runtime is not None:
        runtime.assert_current(
            run_id=run.pk, revision=source_revision, owner_id=owner_id,
            fencing_generation=fencing_generation,
        )
    notice_watermark, notices_by_board = _guest_board_notices_before_advance(run)
    typed_notice_posts_before = _current_typed_notice_posts(run, notice_watermark)
    engine_snapshot = runtime.state if runtime is not None else _snapshot(run)
    source_activity_arrivals = {
        item["id"]: item.get("resource_requested_at") for item in engine_snapshot["activities"]
    }
    source_activity_snapshots = {item["id"]: item for item in engine_snapshot["activities"]}
    source_person_locations = {item["id"]: item["location_id"] for item in engine_snapshot["people"]}
    def complete_registered_intention(intention_code, person_state, activity_state):
        return catalog.complete_intention(intention_code, {
            "person": person_state,
            "activity": activity_state,
            "action_code": f"activity:{activity_state['activity_code']}",
            "run_id": str(run.pk),
            "simulation_time": engine_snapshot["simulation_time"],
            "base_revision": source_revision,
        })

    result = (runtime.advance_one_boundary(
        run_id=run.pk, revision=source_revision, owner_id=owner_id,
        fencing_generation=fencing_generation,
    ) if runtime is not None else advance_to_next_boundary(
        engine_snapshot, intention_completion_handler=complete_registered_intention,
    ))
    _suppress_persisted_restaurant_passage_replays(run, result)
    provider_work = None
    if _advance_has_notice_provider_work(run, result):
        provider_work, cached_result = _claim_advance_provider_work(
            run, source_revision,
            owner_id=owner_id,
            fencing_generation=fencing_generation,
        )
        if cached_result is not None:
            result = cached_result
            if runtime is not None:
                runtime.invalidate()
    if provider_work is not None:
        before_provider_call = None
        if owner_id is not None:
            before_provider_call = lambda: _revalidate_advance_provider_owner(
                run.pk, source_revision, owner_id, fencing_generation,
            )
        provider_attempt_recorder = None
        if run.provider_attempt_contract_version == 1:
            invocation = ProviderInvocation.objects.get(
                advance_provider_work=provider_work, owner_generation=fencing_generation,
            )
            provider_attempt_recorder = ProviderAttemptRecorder(
                invocation, owner_id, fencing_generation,
            )
        try:
            _prepare_completed_notice_generation(
                run, result, before_provider_call=before_provider_call,
                provider_attempt_recorder=provider_attempt_recorder,
            )
            _prepare_completed_notice_interpretations(
                run, result, before_provider_call=before_provider_call,
                provider_attempt_recorder=provider_attempt_recorder,
            )
        except Exception:
            _persist_advance_provider_work(
                provider_work, source_revision,
                owner_id=owner_id,
                fencing_generation=fencing_generation,
                error_code="provider_work_failed",
            )
            raise
        _persist_advance_provider_work(
            provider_work, source_revision,
            owner_id=owner_id,
            fencing_generation=fencing_generation,
            result=result,
        )
    elif provider_work is None and _advance_has_notice_provider_work(run, result):
        # A completed claim supplied the provider outcomes for this exact revision.
        pass
    else:
        _prepare_completed_notice_generation(run, result)
        _prepare_completed_notice_interpretations(run, result)
    replayed_notice_events = [
        item for item in result.get("events", [])
        if item.get("kind") == StaffWorkEventName.COMPLETED.value
        and item.get("task_code") == StaffWorkName.GUEST_NOTICE_POSTING.value
        and item.get("_skip_persist")
    ]
    if replayed_notice_events:
        if any(item.get("kind") == StaffWorkEventName.COMPLETED.value
               and item.get("task_code") == StaffWorkName.GUEST_NOTICE_POSTING.value
               and not item.get("_skip_persist") for item in result.get("events", [])):
            raise DecisionError("notice_post_conflict",
                                "A replay boundary cannot mix applied and unapplied notice tasks")
        if result["simulation_time"] > run.simulation_time:
            raise DecisionError("notice_post_conflict",
                                "The posted notice exists after the replayed engine boundary")
        if runtime is not None:
            runtime.invalidate()
        return {"simulation_time": run.simulation_time, "event_count": 0,
                "new_decisions": 0, "no_future_work": False, "replayed": True}
    if result.get("no_future_work"):
        with transaction.atomic():
            current_run = Run.objects.select_for_update().get(pk=run.pk)
            if current_run.revision != source_revision:
                raise DecisionError("stale_state", "The run changed while SimPy was advancing")
            if owner_id is not None:
                from world.run_runtime_commands import assert_run_lease_locked
                assert_run_lease_locked(run.pk, owner_id, fencing_generation)
            locations_by_code = {location.code: location for location in current_run.locations.all()}
            created_notice_posts = _persist_manager_notice_distributions(
                current_run, result.get("_manager_notice_distributions", []), locations_by_code,
            )
            _record_typed_notice_observations(
                current_run, result, [], typed_notice_posts_before, created_notice_posts,
            )
            pending_boundary = Boundary.objects.filter(run=current_run).exclude(
                status__in=(Boundary.Status.APPLIED, Boundary.Status.STALE),
            ).exists()
            updates = []
            if created_notice_posts:
                current_run.revision += 1
                updates.append("revision")
            if not pending_boundary:
                for proposal in StaffRoomCoallocationRequest.objects.select_for_update().filter(
                        run=current_run, status=StaffRoomCoallocationRequest.Status.PENDING,
                ).order_by("id"):
                    _finish_staff_room_coallocation(
                        proposal, StaffRoomCoallocationRequest.Status.NOT_COMPLETED,
                        current_run.simulation_time,
                    )
                for proposal in StaffRoomTimeShareRequest.objects.select_for_update().filter(
                        run=current_run, status__in=[StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
                                                     StaffRoomTimeShareRequest.Status.PENDING_REQUESTER,
                                                     StaffRoomTimeShareRequest.Status.APPROVED],
                ).order_by("requested_at", "id"):
                    _finish_staff_room_time_share(
                        proposal, StaffRoomTimeShareRequest.Status.NOT_COMPLETED,
                        current_run.simulation_time,
                    )
                current_run.status = Run.Status.COMPLETE
                updates.append("status")
                if current_run.observation_boundary_pending_at == current_run.simulation_time:
                    current_run.observation_boundary_pending_at = None
                    updates.append("observation_boundary_pending_at")
            if updates:
                current_run.save(update_fields=updates)
            command_result = {"simulation_time": current_run.simulation_time,
                              "event_count": 0, "no_future_work": True}
            if command_id is not None:
                from world.run_runtime_commands import complete_run_command_locked
                complete_run_command_locked(
                    current_run, command_id, owner_id, fencing_generation, command_result,
                )
        if runtime is not None:
            runtime.invalidate()
        return {"simulation_time": run.simulation_time, "event_count": 0, "no_future_work": True}
    with transaction.atomic():
        current_run = Run.objects.select_for_update().get(pk=run.pk)
        if current_run.revision != source_revision:
            raise DecisionError("stale_state", "The run changed while SimPy was advancing")
        if owner_id is not None:
            from world.run_runtime_commands import assert_run_lease_locked
            assert_run_lease_locked(run.pk, owner_id, fencing_generation)
        source_simulation_time = current_run.simulation_time
        source_sequence_cursor = current_run.events.aggregate(value=Max("sequence"))["value"] or 0
        staff_break_windows = run_schedule_for(current_run).staff_breaks
        current_run.simulation_time = result["simulation_time"]
        current_run.revision += 1
        people_by_code = {person.code: person for person in current_run.people.select_related("location")}
        people_by_id = {person.pk: person for person in people_by_code.values()}
        locations_by_code = {location.code: location for location in current_run.locations.all()}
        changed_people = []
        for snapshot_person in result["people"]:
            person = people_by_code[snapshot_person["id"]]
            person.location_id = locations_by_code[snapshot_person["location_id"]].id
            person.intention = snapshot_person.get("intention") or ""
            person.pressure_deferrals = snapshot_person.get("pressure_deferrals", {})
            for field, pressure in NEED_MODEL_FIELDS.items():
                setattr(person, field, pressure_decimal(snapshot_person["needs"][pressure]))
            changed_people.append(person)
        Person.objects.bulk_update(changed_people, ["location", "intention", "pressure_deferrals",
                                                    *NEED_MODEL_FIELDS.keys()])

        snapshot_activities = {item["id"]: item for item in result["activities"]}
        activity_event_times = {
            item["activity_id"]: item["time"] for item in result.get("events", [])
            if item.get("kind") in (ActivityEventName.COMPLETED.value,
                                     ActivityEventName.INTERRUPTED.value,
                                     ActivityEventName.FAILED.value,
                                     ActivityEventName.CANCELLED.value)
            and item.get("activity_id") is not None and item.get("time") is not None
        }
        activities = {item.id: item for item in current_run.activities.filter(pk__in=snapshot_activities)
                      .select_related("causal_decision", "target", "staff_task", "reception_inquiry")}
        activity_states_before_advance = {
            activity_id: {"status": activity.status, "stage": activity.stage,
                          "wait_reason": activity.wait_reason}
            for activity_id, activity in activities.items()
        }
        for activity_id, item in snapshot_activities.items():
            activity = activities[activity_id]
            activity.status = item["status"]
            activity.stage = item["stage"]
            activity.route_index = item["route_index"]
            activity.departure_recorded_route_index = item.get("departure_recorded_route_index")
            activity.remaining_seconds = item["remaining_seconds"]
            activity.resource_requested_at = item.get("resource_requested_at")
            activity.wait_reason = item.get("wait_reason", "")
            activity.due_at = result["simulation_time"] + item["remaining_seconds"]
            if item["status"] == Activity.Status.COMPLETE:
                activity.completed_at = activity_event_times.get(activity_id, result["simulation_time"])
                activity.open_token = None
            elif item["status"] == Activity.Status.INTERRUPTED:
                activity.interrupted_at = activity_event_times.get(activity_id, result["simulation_time"])
                activity.open_token = None
            elif item["status"] == Activity.Status.FAILED:
                activity.open_token = None
            elif item["status"] == Activity.Status.CANCELLED:
                activity.open_token = None
        Activity.objects.bulk_update(
            activities.values(),
            ["status", "stage", "route_index", "departure_recorded_route_index",
             "resource_requested_at", "wait_reason", "remaining_seconds",
             "due_at", "completed_at", "interrupted_at", "open_token"],
        )
        update_fields = ["simulation_time", "revision"]
        if current_run.observation_boundary_pending_at == engine_snapshot["simulation_time"]:
            current_run.observation_boundary_pending_at = None
            update_fields.append("observation_boundary_pending_at")
        current_run.save(update_fields=update_fields)

        snapshot_tasks = {item["id"]: item for item in result.get("staff_tasks", [])}
        tasks = {item.code: item for item in current_run.staff_tasks.filter(code__in=snapshot_tasks)}
        for task_code, item in snapshot_tasks.items():
            task = tasks[task_code]
            task.status = item["status"]
            task.owner = people_by_code.get(item.get("owner_person_id"))
            task.offered_by = people_by_code.get(item.get("offered_by_person_id"))
            task.offered_to = people_by_code.get(item.get("offered_to_person_id"))
            task.offer_expires_at = item.get("offer_expires_at")
            task.review_at = item.get("review_at")
            task.review_decision_id = item.get("review_decision_id")
            task.completed_at = item.get("completed_at")
        snapshot_work_offers = {item["id"]: item for item in result.get("staff_work_offers", [])}
        work_offers = {item.code: item for item in current_run.staff_work_offers.filter(
            code__in=snapshot_work_offers,
        ).select_related("offered_by", "offered_to")}
        for offer_code, item in snapshot_work_offers.items():
            offer = work_offers[offer_code]
            offer.status = item["status"]
            if offer.status != StaffWorkOfferStatusName.PENDING.value:
                offer.active_key = None

        next_event_sequence = (current_run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
        boundary_first_event_sequence = next_event_sequence
        affected = set()
        break_opened = set()
        break_closed = set()
        open_activity_meal_wait_reviews = set()
        reception_work_review_codes = set()
        independently_affected = set()
        event_rows = []
        available_event_sequences = {}
        task_causal_event_sequences = {}
        category_offer_event_sequences = {}
        room_offer_expiry_sequences = {}
        candidate_contract_version = result.get(PHYSICAL_EXPOSURE_CONTRACT_VERSION_KEY, 1)
        if (type(candidate_contract_version) is not int
                or candidate_contract_version not in (1, PHYSICAL_EXPOSURE_CONTRACT_VERSION)):
            raise DecisionError("physical_candidate_contract_version_invalid",
                                "Physical candidate metadata uses an unsupported contract version")
        candidate_metadata_entries = result.get(PHYSICAL_EXPOSURE_RECIPIENTS_KEY, [])
        candidate_event_indices = {
            entry.get("event_index") for entry in candidate_metadata_entries if isinstance(entry, dict)
        } if isinstance(candidate_metadata_entries, list) else set()
        candidate_source_sequences = {}
        scenario_event_sequences = {}
        blocked_attempt_sources = {}
        prior_entrance_sign = _latest_restaurant_entrance_sign_event(current_run)
        entrance_sign_version = (
            prior_entrance_sign.payload.get("sign_version", 0)
            if prior_entrance_sign is not None else 0
        )
        for engine_event_index, item in enumerate(result["events"]):
            if item.get("_skip_persist"):
                if engine_event_index in candidate_event_indices:
                    raise DecisionError("physical_candidate_source_event_skipped",
                                        "A physical candidate source event cannot be skipped from persistence")
                continue
            person = people_by_code.get(item.get("person_id"))
            if item["kind"] in (ActivityEventName.COMPLETED.value, ActivityEventName.INTERRUPTED.value,
                                 ActivityEventName.FAILED.value,
                                 "pressure_threshold_reached", "intention_completed",
                                 PressureDeferralEventName.REVIEW_DUE.value,
                                 StaffWorkEventName.COMPLETED.value, StaffWorkEventName.PAUSED.value,
                                 StaffWorkEventName.REVIEW_DUE.value,
                                  StaffWorkEventName.CATEGORY_OFFER_EXPIRED.value,
                                  StaffWorkEventName.OFFER_EXPIRED.value,
                                  RoomVisitEventName.DEADLINE_REACHED.value,
                                  MealServiceEventName.SEAT_WAIT_EXPIRED.value,
                                  ReceptionServiceEventName.REQUEST_ARRIVED.value):
                if person is not None:
                    affected.add(person.code)
                    independently_affected.add(person.code)
            if item["kind"] == MealServiceEventName.SEAT_QUEUE_JOINED.value and person is not None:
                affected.add(person.code)
                independently_affected.add(person.code)
                open_activity_meal_wait_reviews.add(person.code)
            if item["kind"] == MealServiceEventName.ORDER_READY.value:
                for person_code in {item.get("person_id"), item.get("cook_person_id")} - {None}:
                    affected.add(person_code)
                    independently_affected.add(person_code)
            if (item["kind"] in (StaffScheduleEventName.SHIFT_STARTED.value,
                                  StaffScheduleEventName.SHIFT_ENDED.value,
                                  StaffScheduleEventName.BREAK_CLOSED.value)
                    and person is not None):
                affected.add(person.code)
                independently_affected.add(person.code)
                if item["kind"] == StaffScheduleEventName.BREAK_CLOSED.value:
                    break_closed.add(person.code)
            elif item["kind"] == StaffScheduleEventName.BREAK_OPENED.value and person is not None:
                break_opened.add(person.code)
            if item["kind"] in (StaffWorkEventName.AVAILABLE.value,
                                 StaffWorkEventName.OFFER_EXPIRED.value,
                                 StaffWorkEventName.CATEGORY_OFFER_EXPIRED.value):
                affected.update(item.get("actor_ids", []))
                independently_affected.update(item.get("actor_ids", []))
            task = tasks.get(item.get("task_id"))
            if (item["kind"] == StaffWorkEventName.OFFER_EXPIRED.value
                    and item.get("outcome") == StaffTaskOfferExpiryOutcomeName.RETURNED_TO_AVAILABLE.value
                    and task is not None):
                definition = STAFF_WORK_DEFINITIONS[StaffWorkName(task.template_code)]
                review_at = min(current_run.simulation_time + definition.review_interval_seconds,
                                task.expires_at)
                for person_code in (item.get("offered_by_person_id"),
                                    item.get("offered_to_person_id")):
                    participant = people_by_code.get(person_code)
                    if participant is not None and review_at > current_run.simulation_time:
                        StaffTaskResponse.objects.update_or_create(
                            task=task, person=participant,
                            defaults={"deferred_until": review_at,
                                      "causal_decision_id": (item.get("causal_decision_id")
                                                             or item.get("offer_decision_id"))},
                        )
                eligible_codes = _eligible_staff_codes(current_run, definition)
                affected.update(eligible_codes)
                independently_affected.update(eligible_codes)
            activity_key = item.get("activity_id")
            activity = activities.get(activity_key)
            if activity is None and activity_key is not None:
                try:
                    activity = activities.get(int(activity_key))
                except (TypeError, ValueError):
                    activity = None
            location = locations_by_code.get(item.get("location_id"))
            event_person = people_by_code.get(item.get("person_id"))
            typed_person_event = item["kind"] in {
                PersonHistoryEventName.INITIALIZED.value,
                PersonHistoryEventName.DEPARTED.value,
                PersonHistoryEventName.ARRIVED.value,
                ActivityEventName.STARTED.value,
                ActivityEventName.RESUMED.value,
                ActivityEventName.STATE_CHANGED.value,
            }
            typed_activity_event = item["kind"] in {
                ActivityEventName.STARTED.value,
                ActivityEventName.RESUMED.value,
                ActivityEventName.STATE_CHANGED.value,
                ActivityEventName.COMPLETED.value,
                ActivityEventName.INTERRUPTED.value,
                ActivityEventName.FAILED.value,
                ActivityEventName.CANCELLED.value,
            }
            if typed_person_event and event_person is None:
                raise DecisionError(
                    "history_event_missing_person",
                    "A typed person history event must reference its run person",
                )
            if (typed_activity_event
                    and (activity is None or event_person is None
                         or activity.run_id != current_run.pk
                         or activity.person_id != event_person.pk)):
                raise DecisionError(
                    "history_event_activity_identity_mismatch",
                    "A typed activity event must identify its persisted owner and activity",
                )
            actor_codes = item.get("actor_ids") or ([person.code] if person else [])
            if item["kind"] == MealServiceEventName.ORDER_READY.value:
                actor_codes = sorted({item.get("person_id"), item.get("cook_person_id")} - {None})
            primary_sequence = next_event_sequence
            if engine_event_index in candidate_event_indices:
                # Preserve the established locked-door causal validation below.
                # Exact source-kind and metadata membership are validated by
                # _persist_physical_exposure_candidates after existing causal
                # checks have had the chance to report their domain failure.
                candidate_source_sequences[engine_event_index] = primary_sequence
            primary_event_row = WorldEvent(
                run=current_run, sequence=next_event_sequence, simulation_time=item["time"], kind=item["kind"],
                person=event_person if typed_person_event or activity is not None else None,
                activity_pk=activity.pk if activity is not None else None,
                actors=actor_codes, location=location,
                causal_event_sequence=item.get("causal_event_sequence"),
                         causal_decision_id=(item.get("causal_decision_id") or item.get("offer_decision_id")
                                    or (activity.causal_decision_id if activity else None)),
                payload={key: value for key, value in item.items()
                         if key not in ("kind", "time", "person_id", "actor_ids", "location_id",
                                        "causal_event_sequence", "offer_decision_id", "notice_result",
                                        "notice_read_result", "lock_source_sequence",
                                        "lock_source_event_key")},
            )
            event_rows.append(primary_event_row)
            if item.get("event_key"):
                scenario_event_sequences[item["event_key"]] = primary_sequence
            if item["kind"] in (
                    ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                    ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value):
                closed = item["kind"] == ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value
                entrance_sign_version += 1
                event_rows.append(WorldEvent(
                    run=current_run, sequence=primary_sequence + 1,
                    simulation_time=item["time"],
                    kind=(NoticeEventName.RESTAURANT_ENTRANCE_SIGN_POSTED.value
                          if prior_entrance_sign is None
                          else NoticeEventName.RESTAURANT_ENTRANCE_SIGN_UPDATED.value),
                    actors=[], location=locations_by_code["corridor-f0"],
                    causal_event_sequence=primary_sequence,
                    payload={
                        "semantic_operation_key": f"restaurant-entrance-sign:{item['event_key']}",
                        "board_id": NoticeBoardId.RESTAURANT_ENTRANCE.value,
                        "audience": NoticeAudience.PUBLIC.value,
                        "sign_id": "restaurant-entrance-sign",
                        "sign_version": entrance_sign_version,
                        "door_state": "closed" if closed else "open",
                        "text": ("Restaurant entrance closed" if closed
                                 else "Restaurant entrance open"),
                    },
                ))
                next_event_sequence += 1
                prior_entrance_sign = True
            if (item["kind"] == ActivityEventName.FAILED.value
                    and item.get("reason_code") == ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value):
                blocked_attempt_sources[primary_sequence] = {
                    "source_sequence": item.get("lock_source_sequence"),
                    "source_event_key": item.get("lock_source_event_key"),
                    "door_id": item.get("door_id"),
                    "from_location_code": item.get("from_location_code"),
                    "to_location_code": item.get("to_location_code"),
                }
            if (item["kind"] == StaffWorkEventName.COMPLETED.value
                    and activity is not None
                    and activity.status == Activity.Status.COMPLETE):
                before_activity = activity_states_before_advance.get(activity.pk, {})
                event_rows.append(WorldEvent(
                    run=current_run, person=activity.person, activity_pk=activity.pk,
                    sequence=primary_sequence + 1, simulation_time=item["time"],
                    kind=ActivityEventName.COMPLETED.value, actors=[activity.person.code],
                    location=location, causal_event_sequence=primary_sequence,
                    causal_decision_id=(item.get("causal_decision_id")
                                        or (activity.causal_decision_id if activity else None)),
                    payload={"activity_id": activity.pk,
                             "from_status": before_activity.get("status", Activity.Status.RUNNING),
                             "to_status": Activity.Status.COMPLETE,
                             "from_stage": before_activity.get("stage", activity.stage),
                             "to_stage": activity.stage,
                             "from_wait_reason": before_activity.get("wait_reason", ""),
                             "to_wait_reason": activity.wait_reason,
                             "activity_code": activity.activity_code,
                             "activity_kind": activity.kind},
                ))
                next_event_sequence += 1
            if item["kind"] == StaffWorkEventName.AVAILABLE.value:
                available_event_sequences[item["task_id"]] = next_event_sequence
            elif item["kind"] == StaffAccommodationEventName.ROOM_EXPIRED.value:
                source_sequence = item.get("causal_event_sequence")
                if type(source_sequence) is not int or source_sequence <= 0:
                    raise DecisionError("invalid_staff_room_expiry",
                                        "A room expiry must link to its delivery event")
                room_offer_expiry_sequences[source_sequence] = next_event_sequence
            elif item["kind"] == ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value:
                recipient_code = item.get("recipient_code")
                affected.add(recipient_code)
                independently_affected.add(recipient_code)
            elif item["kind"] == StaffWorkEventName.OFFER_EXPIRED.value:
                task_causal_event_sequences[item["task_id"]] = next_event_sequence
                if (item.get("outcome") == StaffTaskOfferExpiryOutcomeName.RETURNED_TO_AVAILABLE.value
                        and task is not None):
                    deferred_codes = set(task.responses.filter(
                        deferred_until__gt=current_run.simulation_time,
                    ).values_list("person__code", flat=True))
                    eligible_codes = [code for code in _eligible_staff_codes(current_run, definition)
                                      if code not in deferred_codes]
                    reopened_sequence = next_event_sequence + 1
                    event_rows.append(WorldEvent(
                        run=current_run, sequence=reopened_sequence,
                        simulation_time=item["time"], kind=StaffWorkEventName.AVAILABLE.value,
                        actors=eligible_codes, location=location,
                        causal_event_sequence=next_event_sequence,
                        causal_decision_id=(item.get("causal_decision_id")
                                            or item.get("offer_decision_id")),
                        payload={"task_id": task.code, "task_code": task.template_code,
                                 "released_after_offer_expiry": True},
                    ))
                    task_causal_event_sequences[item["task_id"]] = reopened_sequence
                    next_event_sequence += 1
            elif item["kind"] == StaffWorkEventName.CATEGORY_OFFER_EXPIRED.value:
                category_offer_event_sequences[item["category_offer_id"]] = next_event_sequence
                category_offer = work_offers[item["category_offer_id"]]
                definition = STAFF_WORK_DEFINITIONS[StaffWorkName(category_offer.template_code)]
                cooldown_until = min(
                    item["time"] + definition.review_interval_seconds,
                    max((tasks[task_code].expires_at for task_code in category_offer.candidate_task_codes
                         if task_code in tasks), default=item["time"]),
                )
                if cooldown_until > item["time"]:
                    for participant in (category_offer.offered_by, category_offer.offered_to):
                        StaffWorkOfferCooldown.objects.update_or_create(
                            run=current_run, person=participant, template_code=category_offer.template_code,
                            defaults={"deferred_until": cooldown_until,
                                      "causal_decision_id": category_offer.causal_decision_id,
                                      "source_offer": category_offer},
                        )
                        affected.add(participant.code)
                        independently_affected.add(participant.code)
            next_event_sequence += 1
        meal_close_rows_by_window = {}
        for event_row in event_rows:
            if event_row.kind != MealServiceEventName.WINDOW_CLOSED.value:
                continue
            window = event_row.payload.get("service_window")
            meal_close_rows_by_window.setdefault((event_row.simulation_time, window), []).append(event_row)
        for event_row in event_rows:
            if (event_row.kind != ActivityEventName.FAILED.value
                    or event_row.payload.get("reason_code")
                    != ActivityFailureReason.MEAL_WINDOW_CLOSED.value):
                continue
            activity = activities.get(event_row.payload.get("activity_id"))
            owner = people_by_id.get(activity.person_id) if activity is not None else None
            if (activity is None or activity.run_id != current_run.pk
                    or owner is None or owner.run_id != current_run.pk
                    or owner.code not in event_row.actors or not activity.service_window_code):
                raise DecisionError(
                    "meal_close_causal_event_invalid_activity",
                    "A meal-window failure must identify its persisted activity owner and service window",
                )
            close_rows = meal_close_rows_by_window.get(
                (event_row.simulation_time, activity.service_window_code),
                [],
            )
            if len(close_rows) != 1 or owner.code not in close_rows[0].actors:
                raise DecisionError(
                    "meal_close_causal_event_missing",
                    "A meal-window failure must match exactly one shared close event for its owner",
                )
            close_row = close_rows[0]
            if (close_row.run_id != current_run.pk
                    or close_row.kind != MealServiceEventName.WINDOW_CLOSED.value
                    or close_row.simulation_time != event_row.simulation_time
                    or close_row.payload.get("service_window") != activity.service_window_code
                    or (event_row.causal_event_sequence is not None
                        and event_row.causal_event_sequence != close_row.sequence)):
                raise DecisionError(
                    "meal_close_causal_event_mismatch",
                    "A meal-window failure has a conflicting shared close event reference",
                )
            event_row.causal_event_sequence = close_row.sequence

        for event_row in event_rows:
            source_spec = blocked_attempt_sources.get(event_row.sequence)
            if source_spec is None:
                continue
            activity = activities.get(event_row.activity_pk)
            owner = people_by_id.get(activity.person_id) if activity is not None else None
            source_sequence = (source_spec["source_sequence"] or
                               scenario_event_sequences.get(source_spec["source_event_key"]))
            source_event = next((row for row in event_rows if row.sequence == source_sequence), None)
            if source_event is None and source_sequence is not None:
                source_event = current_run.events.filter(sequence=source_sequence).first()
            expected_door = _connection_door_identity(
                source_spec["from_location_code"], source_spec["to_location_code"],
            )
            lock_source_kinds = {
                ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                ScenarioEventName.CONNECTION_DOOR_SECURED.value,
            }
            if (activity is None or owner is None or activity.run_id != current_run.pk
                    or owner.run_id != current_run.pk or owner.code not in event_row.actors
                    or source_spec["door_id"] != expected_door
                    or source_event is None or source_event.run_id != current_run.pk
                    or source_event.kind not in lock_source_kinds
                    or source_event.payload.get("door_id") != expected_door
                    or {source_event.payload.get("origin_code"),
                        source_event.payload.get("destination_code")}
                    != {source_spec["from_location_code"], source_spec["to_location_code"]}
                    or (source_spec["source_event_key"] is not None
                        and source_event.payload.get("event_key") != source_spec["source_event_key"])
                    or (source_event.simulation_time, source_event.sequence)
                    >= (event_row.simulation_time, event_row.sequence)):
                raise DecisionError("invalid_locked_door_activity_failure",
                                    "A blocked crossing must identify its same-run locked doorway source")
            event_row.causal_event_sequence = source_event.sequence

        connection_rows = list(current_run.connections.select_for_update().select_related(
            "origin", "destination",
        ))
        connections_by_direction = {
            (edge.origin.code, edge.destination.code): edge for edge in connection_rows
        }
        connection_states = {}
        for source in sorted(
                (row for row in event_rows if row.kind in (
                    ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                    ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value,
                    ScenarioEventName.CONNECTION_DOOR_SECURED.value,
                    ScenarioEventName.CONNECTION_DOOR_REOPENED.value,
                )), key=lambda row: (row.simulation_time, row.sequence)):
            origin = source.payload.get("origin_code")
            destination = source.payload.get("destination_code")
            if not isinstance(origin, str) or not isinstance(destination, str) or origin == destination:
                raise DecisionError("invalid_connection_door_transition",
                                    "A connection-door source must identify two distinct endpoints")
            forward = connections_by_direction.get((origin, destination))
            reverse = connections_by_direction.get((destination, origin))
            expected_door = _connection_door_identity(origin, destination)
            is_restaurant_event = source.kind in (
                ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value,
            )
            if is_restaurant_event and {origin, destination} != {"corridor-f0", "restaurant"}:
                raise DecisionError("invalid_restaurant_entrance_transition",
                                    "Restaurant entrance events must identify the restaurant entrance")
            try:
                expected_geometry = doorway_between(
                    locations_by_code[origin].map_geometry,
                    locations_by_code[destination].map_geometry,
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise DecisionError("invalid_connection_door_geometry",
                                    "A connection-door transition requires static doorway geometry") from exc
            state_key = (origin, destination)
            reverse_key = (destination, origin)
            if state_key not in connection_states and forward is not None and reverse is not None:
                connection_states[state_key] = forward.is_locked
                connection_states[reverse_key] = reverse.is_locked
            target_locked = source.kind in (
                ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                ScenarioEventName.CONNECTION_DOOR_SECURED.value,
            )
            expected_prior_locked = not target_locked
            if (source.run_id != current_run.pk
                    or source.payload.get("door_id") != expected_door
                    or forward is None or reverse is None
                    or forward.run_id != current_run.pk or reverse.run_id != current_run.pk
                    or forward.door != expected_geometry or reverse.door != expected_geometry
                    or forward.door != reverse.door
                    or connection_states.get(state_key) != expected_prior_locked
                    or connection_states.get(reverse_key) != expected_prior_locked):
                raise DecisionError(
                    ("invalid_restaurant_entrance_transition" if is_restaurant_event
                     else "invalid_connection_door_transition"),
                    "The connection-door transition must match its same-run pair, static geometry and prior state",
                )
            connection_states[state_key] = target_locked
            connection_states[reverse_key] = target_locked
        for item in result.get("connections", []):
            direction = (item["origin"], item["destination"])
            reverse_direction = (item["destination"], item["origin"])
            if direction not in connection_states:
                continue
            edge = connections_by_direction.get(direction)
            reciprocal = connections_by_direction.get(reverse_direction)
            result_reciprocal = next((row for row in result.get("connections", [])
                                      if (row.get("origin"), row.get("destination"))
                                      == reverse_direction), None)
            if (edge is None or reciprocal is None or result_reciprocal is None
                    or bool(item.get("is_locked")) != bool(result_reciprocal.get("is_locked"))
                    or bool(item.get("is_locked")) != connection_states[direction]):
                raise DecisionError("invalid_connection_door_state",
                                    "The persisted connection pair must match its validated source transitions")
            edge.is_locked = bool(item.get("is_locked"))
            reciprocal.is_locked = bool(item.get("is_locked"))
        Connection.objects.bulk_update(connection_rows, ["is_locked"])

        WorldEvent.objects.bulk_create(event_rows)
        _persist_physical_exposure_candidates(
            current_run, result, candidate_source_sequences, people_by_code, locations_by_code,
            source_simulation_time, source_sequence_cursor,
        )
        created_notice_posts = _persist_manager_notice_distributions(
            current_run, result.get("_manager_notice_distributions", []), locations_by_code,
        )
        _record_typed_notice_observations(
            current_run, result, event_rows, typed_notice_posts_before, created_notice_posts,
        )
        if notices_by_board:
            reception = locations_by_code.get("reception")
            arrival_sequences = [row.sequence for row in event_rows
                                 if row.kind == "person_arrived"
                                 and row.location_id == getattr(reception, "id", None)]
            arrivals = current_run.events.filter(
                sequence__in=arrival_sequences,
            ).order_by("sequence") if arrival_sequences else []
            _record_notice_exposure_candidates(
                current_run, notice_watermark, notices_by_board, arrivals,
                people_by_code, {NOTICE_BOARD_ID: reception} if reception is not None else {},
            )
        for item in result["events"]:
            if item["kind"] != "staff_room_coallocation_expired":
                continue
            recipient = StaffRoomCoallocationRecipient.objects.select_for_update().select_related(
                "request",
            ).filter(
                run=current_run, pk=item["recipient_id"], request__code=item["request_id"],
                status=StaffRoomCoallocationRecipient.Status.DELIVERED,
                response_deadline_at=item["time"],
            ).first()
            if recipient is None or item["time"] != current_run.simulation_time:
                raise DecisionError("stale_staff_room_coallocation_expiry",
                                    "The delivered holder proposal is no longer pending at its deadline")
            recipient.status = StaffRoomCoallocationRecipient.Status.EXPIRED
            recipient.save(update_fields=["status"])
            _finish_staff_room_coallocation(
                recipient.request, StaffRoomCoallocationRequest.Status.NOT_APPROVED,
                item["time"],
            )
        for item in result["events"]:
            if item["kind"] == "staff_room_time_share_consent_expired":
                consent = StaffRoomTimeShareConsent.objects.select_for_update().select_related(
                    "request",
                ).filter(
                    request__run=current_run, request__code=item["request_id"],
                    pk=item["consent_id"], status=StaffRoomTimeShareConsent.Status.DELIVERED,
                    response_deadline_at=item["time"],
                ).first()
                if consent is None or item["time"] != current_run.simulation_time:
                    raise DecisionError("stale_staff_room_time_share_expiry",
                                        "The consent is no longer pending at its recorded deadline")
                consent.status = StaffRoomTimeShareConsent.Status.EXPIRED
                consent.save(update_fields=["status"])
                _finish_staff_room_time_share(
                    consent.request, StaffRoomTimeShareRequest.Status.EXPIRED, item["time"],
                )
            elif item["kind"] == "staff_room_time_share_interval_expired":
                proposal = StaffRoomTimeShareRequest.objects.select_for_update().filter(
                    run=current_run, code=item["request_id"],
                    status__in=[StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
                                StaffRoomTimeShareRequest.Status.PENDING_REQUESTER,
                                StaffRoomTimeShareRequest.Status.APPROVED],
                    interval_end_at=item["time"],
                ).first()
                if proposal is None or item["time"] != current_run.simulation_time:
                    raise DecisionError("stale_staff_room_time_share_interval_expiry",
                                        "The proposed interval is no longer active at its endpoint")
                _finish_staff_room_time_share(
                    proposal, StaffRoomTimeShareRequest.Status.EXPIRED, item["time"],
                )
        for item in result["events"]:
            if item["kind"] != StaffAccommodationEventName.ROOM_EXPIRED.value:
                continue
            source_sequence = item["causal_event_sequence"]
            expiry_sequence = room_offer_expiry_sequences.get(source_sequence)
            if expiry_sequence is None:
                raise DecisionError("staff_room_expiry_event_missing",
                                    "A room expiry event was not persisted")
            offer = StaffRoomOffer.objects.select_for_update().select_related("owner").filter(
                run=current_run, causal_event__sequence=source_sequence,
                status=StaffRoomOffer.Status.PENDING, expires_at=item["time"],
            ).first()
            if offer is None or item["time"] != current_run.simulation_time:
                raise DecisionError("stale_staff_room_expiry",
                                    "The staff room offer is no longer pending at its deadline")
            offer.status = StaffRoomOffer.Status.EXPIRED
            offer.save(update_fields=["status"])
            expiry_event = current_run.events.get(sequence=expiry_sequence)
            Evidence.objects.get_or_create(
                run=current_run, owner=offer.owner, event=expiry_event,
                subject_kind=EvidenceSubjectKind.EVENT.value, subject_code=offer.code,
                predicate=EvidencePredicate.STAFF_ACCOMMODATION_OUTCOME.value,
                defaults={
                    "value": {"offer_id": offer.code, "outcome": "no_response"},
                    "kind": EvidenceKind.EXPERIENCED.value,
                    "source": StaffAccommodationEventName.ROOM_EXPIRED.value,
                    "learned_at": item["time"], "effective_at": item["time"],
                },
            )
        if result.get("observation_window_ended"):
            current_run.status = Run.Status.PAUSED
            current_run.save(update_fields=["status"])
            _advance_person_history_watermark(current_run)
            _finalize_physical_candidate_coverage_cursor(current_run, result)
            persisted_engine_event_count = sum(not item.get("_skip_persist") for item in result["events"])
            command_result = {"simulation_time": result["simulation_time"],
                              "event_count": persisted_engine_event_count,
                              "new_decisions": 0, "no_future_work": False,
                              "observation_window_ended": True}
            if command_id is not None:
                from world.run_runtime_commands import complete_run_command_locked
                complete_run_command_locked(
                    current_run, command_id, owner_id, fencing_generation, command_result,
                )
            if runtime is not None:
                runtime.invalidate()
            return command_result
        for offer_code, sequence in category_offer_event_sequences.items():
            offer = work_offers[offer_code]
            offer.causal_event = WorldEvent.objects.get(run=current_run, sequence=sequence)
            offer.save(update_fields=["status", "active_key", "causal_event"])
        for item in result["events"]:
            if item["kind"] != PartyMealEventName.PLAN_OPENING.value:
                continue
            plan = PartyMealPlan.objects.select_for_update().filter(
                run=current_run, code=item.get("plan_code"),
                status=PartyMealPlan.Status.PENDING,
                opening_at=item["time"], service_window=item.get("service_window"),
            ).first()
            if plan is None:
                continue
            opening_row = next((event for event in event_rows
                                if event.kind == PartyMealEventName.PLAN_OPENING.value
                                and event.payload.get("plan_code") == plan.code), None)
            opening_event = (current_run.events.filter(sequence=opening_row.sequence).first()
                             if opening_row is not None else None)
            if opening_event is None or opening_event.simulation_time != plan.opening_at:
                raise DecisionError("party_meal_opening_event_missing",
                                    "A meal plan must freeze at its recorded service opening")
            invitations = list(plan.invitations.select_for_update().filter(
                status__in=(PartyMealInvitation.Status.PENDING,
                            PartyMealInvitation.Status.ACCEPTED,
                            PartyMealInvitation.Status.DECLINED),
            ).select_related("recipient").order_by("recipient__code"))
            accepted = False
            for invitation in invitations:
                if invitation.status == PartyMealInvitation.Status.PENDING:
                    invitation.status = PartyMealInvitation.Status.EXPIRED
                    invitation.responded_at = plan.opening_at
                    invitation.save(update_fields=["status", "responded_at"])
                if invitation.status == PartyMealInvitation.Status.ACCEPTED:
                    accepted = True
                Evidence.objects.get_or_create(
                    run=current_run, owner=invitation.recipient, event=opening_event,
                    subject_kind=EvidenceSubjectKind.EVENT.value, subject_code=plan.code,
                    predicate=EvidencePredicate.PARTY_MEAL_PLAN_OPENING.value,
                    defaults={"value": {"plan_id": plan.code,
                                         "service_window": plan.service_window,
                                         "own_invitation_status": invitation.status},
                              "kind": EvidenceKind.EXPERIENCED.value,
                              "source": "hotel_meal_plan_opening",
                              "learned_at": plan.opening_at, "effective_at": plan.opening_at},
                )
            plan.status = PartyMealPlan.Status.FROZEN if accepted else PartyMealPlan.Status.EXPIRED
            plan.opened_event = opening_event
            plan.save(update_fields=["status", "opened_event"])
        for item in result["events"]:
            if item["kind"] != MealServiceEventName.COHORT_CUTOFF_SET.value:
                continue
            plan = PartyMealPlan.objects.select_for_update().filter(
                run=current_run, code=item.get("plan_code"),
                status__in=(PartyMealPlan.Status.PENDING, PartyMealPlan.Status.FROZEN),
                service_window=item.get("service_window"),
            ).select_related("initiator").first()
            cutoff = item.get("cutoff_at")
            arrival_at = item.get("arrival_at")
            source_person_code = item.get("source_person_id")
            try:
                source_activity_id = int(item.get("source_activity_id"))
            except (TypeError, ValueError):
                source_activity_id = None
            source_activity = (Activity.objects.select_for_update().select_related("person", "target").filter(
                run=current_run, pk=source_activity_id,
            ).first() if source_activity_id is not None else None)
            accepted_member_codes = ({plan.initiator.code} | set(plan.invitations.filter(
                status=PartyMealInvitation.Status.ACCEPTED,
            ).values_list("recipient__code", flat=True)) if plan is not None else set())
            expected_cutoff = None
            if plan is not None and type(arrival_at) is int:
                expected_cutoff = (plan.opening_at + 300 if arrival_at <= plan.opening_at
                                   else arrival_at + 300)
            source_arrival_at = source_activity_arrivals.get(source_activity_id)
            if source_arrival_at is None and source_activity_id in source_activity_snapshots:
                source_snapshot = source_activity_snapshots[source_activity_id]
                route_arrival = next((event for event in result["events"]
                                      if event.get("kind") == "person_arrived"
                                      and str(event.get("activity_id")) == str(source_activity_id)
                                      and event.get("location_id") == source_snapshot["target_location_id"]),
                                     None)
                if route_arrival is not None:
                    source_arrival_at = route_arrival["time"]
                elif (source_person_locations.get(source_snapshot["person_id"])
                      == source_snapshot["target_location_id"]
                      and source_snapshot["route_index"] >= len(source_snapshot["route"])):
                    source_arrival_at = run.simulation_time
            if (plan is None or type(cutoff) is not int or cutoff < plan.opening_at
                    or source_activity is None
                    or source_activity.person.code != source_person_code
                    or source_person_code not in accepted_member_codes
                    or source_activity.activity_code != ActivityName.EAT.value
                    or source_arrival_at is None
                    or source_arrival_at != arrival_at
                    or source_activity.target.code != "restaurant"
                    or source_activity.service_window_code != plan.service_window
                    or expected_cutoff != cutoff):
                raise DecisionError("invalid_party_meal_cutoff",
                                    "A cohort cutoff must match an accepted member's meal arrival and plan opening")
            if plan.cohort_cutoff_at not in (None, cutoff):
                raise DecisionError("party_meal_cutoff_conflict",
                                    "A frozen party meal cohort cannot change its recorded cutoff")
            if plan.cohort_cutoff_at is None:
                plan.cohort_cutoff_at = cutoff
                plan.save(update_fields=["cohort_cutoff_at"])
        for item in result["events"]:
            if item["kind"] != ScenarioEventName.RECEPTION_INQUIRY_PROMPT.value:
                continue
            requester = people_by_code.get(item.get("requester_code"))
            event_row = next((event for event in event_rows
                              if event.kind == ScenarioEventName.RECEPTION_INQUIRY_PROMPT.value
                              and event.simulation_time == item["time"]), None)
            event = (current_run.events.filter(sequence=event_row.sequence).first()
                     if event_row is not None else None)
            try:
                question_code = ReceptionQuestionName(item.get("question_code"))
            except ValueError as error:
                raise DecisionError("invalid_reception_inquiry_prompt",
                                    "The scenario supplied an unsupported reception question") from error
            if (requester is None or requester.role != Person.Role.GUEST
                    or requester.code not in (event.actors if event else [])
                    or item.get("source") != "scenario_injection"
                    or event is None or event.simulation_time != item["time"]):
                raise DecisionError("invalid_reception_inquiry_prompt",
                                    "The scenario inquiry must identify its guest and injected source")
            need_code = f"scenario:road-status:{requester.code}"
            need, created_need = ReceptionInquiryNeed.objects.get_or_create(
                run=current_run, requester=requester,
                trigger_event=event, question_code=question_code.value,
                defaults={"code": need_code, "created_at": item["time"]},
            )
            if (need.code != need_code or need.status != ReceptionInquiryNeed.Status.OPEN
                    or need.created_at != item["time"]):
                raise DecisionError("reception_inquiry_conflict",
                                    "The injected owner inquiry conflicts with its persisted trigger")
            if created_need:
                affected.add(requester.code)
                independently_affected.add(requester.code)
        reception_arrivals = sorted(
            (item for item in result["events"]
             if item["kind"] == ReceptionServiceEventName.REQUEST_ARRIVED.value),
            key=lambda item: (item["time"], activities[item["activity_id"]].created_sequence,
                              str(item["activity_id"])),
        )
        next_reception_sequence = (
            current_run.reception_service_requests.aggregate(value=Max("sequence"))["value"] or 0
        ) + 1
        for item in reception_arrivals:
            activity = activities[item["activity_id"]]
            person = people_by_code[item["person_id"]]
            inquiry = ReceptionInquiryNeed.objects.select_for_update().get(
                run=current_run, code=item["inquiry_id"], requester=person,
                status=ReceptionInquiryNeed.Status.OPEN,
            )
            if person.location_id != locations_by_code["reception"].pk:
                raise DecisionError("invalid_reception_arrival",
                                    "A reception request can queue only after its owner arrives")
            expected_role = (Person.Role.GUEST
                             if inquiry.question_code == ReceptionQuestionName.ROAD_STATUS.value
                             else Person.Role.STAFF
                             if inquiry.question_code in (ReceptionQuestionName.STAFF_ACCOMMODATION.value,
                                                          ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value)
                             else None)
            if expected_role is None or person.role != expected_role:
                raise DecisionError("invalid_reception_request_owner",
                                    "The reception question is not valid for this requester role")
            if inquiry.service_requests.filter(status__in=(
                    ReceptionServiceRequest.Status.QUEUED,
                    ReceptionServiceRequest.Status.IN_SERVICE,
            )).exists():
                raise DecisionError("duplicate_reception_attempt",
                                    "The guest already has an active attempt for this question")
            arrival_event_row = next((event for event in event_rows
                                      if event.kind == ReceptionServiceEventName.REQUEST_ARRIVED.value
                                      and str(event.payload.get("activity_id")) == str(activity.pk)), None)
            arrival_event = (current_run.events.filter(sequence=arrival_event_row.sequence).first()
                             if arrival_event_row is not None else None)
            if arrival_event is None:
                raise ValueError("A reception request must link to its persisted arrival event")
            active_requests = list(current_run.reception_service_requests.filter(
                status__in=(ReceptionServiceRequest.Status.QUEUED,
                            ReceptionServiceRequest.Status.IN_SERVICE),
            ).order_by("queued_at", "sequence"))
            observed_in_service = sum(
                request.status == ReceptionServiceRequest.Status.IN_SERVICE
                for request in active_requests
            )
            wait_seconds = reception_wait_seconds(
                float(person.traits[TraitName.PATIENCE.value]),
                ReceptionWaitPolicy(minimum_seconds=current_run.reception_wait_min_seconds,
                                    maximum_seconds=current_run.reception_wait_max_seconds),
            )
            request_sequence = next_reception_sequence
            request = ReceptionServiceRequest.objects.create(
                run=current_run, inquiry=inquiry,
                code=f"reception:{request_sequence:06}",
                sequence=request_sequence, queued_at=item["time"],
                deadline_at=item["time"] + wait_seconds,
                observed_busy=(observed_in_service >= current_run.reception_service_capacity
                               or _reception_desk_appears_unavailable(current_run, item["time"])),
                observed_queue_ahead=len(active_requests),
                causal_event=arrival_event,
            )
            next_reception_sequence += 1
            WorldEvent.objects.create(
                run=current_run,
                sequence=(current_run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                simulation_time=item["time"],
                kind=ReceptionServiceEventName.REQUEST_QUEUED.value,
                actors=[person.code], location=locations_by_code["reception"],
                causal_event_sequence=arrival_event.sequence,
                causal_decision=activity.causal_decision,
                payload={"request_id": request.code, "inquiry_id": inquiry.code,
                         "request_sequence": request.sequence,
                         "observed_busy": request.observed_busy,
                         "observed_queue_ahead": request.observed_queue_ahead,
                         "deadline_at": request.deadline_at},
            )
            arrival_event.payload = {**arrival_event.payload, "request_id": request.code}
            arrival_event.save(update_fields=["payload"])
            affected.add(person.code)
            independently_affected.add(person.code)
        if reception_arrivals:
            eligible_codes = _ensure_front_reception_service_task(
                current_run, locations_by_code["reception"],
            )
            affected.update(eligible_codes)
            independently_affected.update(eligible_codes)
            reception_work_review_codes.update(eligible_codes)
        reception_service_starts = sorted(
            (item for item in result["events"]
             if item["kind"] == ReceptionServiceEventName.SERVICE_STARTED.value),
            key=lambda item: (item["time"], item["request_id"] or ""),
        )
        for item in reception_service_starts:
            request = ReceptionServiceRequest.objects.select_for_update().select_related(
                "inquiry__requester", "service_task",
            ).get(run=current_run, code=item["request_id"])
            worker = people_by_code[item["person_id"]]
            task = tasks.get(item["task_id"])
            queue_front = current_run.reception_service_requests.filter(
                status=ReceptionServiceRequest.Status.QUEUED,
            ).order_by("queued_at", "sequence").values_list("code", flat=True).first()
            in_service_count = current_run.reception_service_requests.filter(
                status=ReceptionServiceRequest.Status.IN_SERVICE,
            ).count()
            if (request.status != ReceptionServiceRequest.Status.QUEUED
                    or request.service_task_id is None or request.service_task.code != item["task_id"]
                    or task is None or task.template_code != StaffWorkName.RECEPTION_SERVICE.value
                    or task.status != StaffTask.Status.CLAIMED or task.owner_id != worker.pk
                    or queue_front != request.code or in_service_count >= current_run.reception_service_capacity
                    or worker.job_code != StaffJobName.RECEPTIONIST.value
                    or not worker.staff_schedule_code
                    or staff_duty_context(worker.staff_schedule_code, item["time"],
                                          staff_break_windows)[1]
                    != StaffDutyStateName.ON_SHIFT
                    or worker.location_id != locations_by_code["reception"].pk
                    or request.deadline_at <= item["time"]):
                raise DecisionError("stale_reception_service_start",
                                    "Reception service is no longer eligible to start: "
                                    f"request={request.status}/{request.deadline_at}@{item['time']}, "
                                    f"task={getattr(task, 'status', None)}/{getattr(task, 'owner_id', None)}, "
                                    f"service_task={request.service_task.code if request.service_task_id else None}, "
                                    f"item_task={item['task_id']}, front={queue_front}, "
                                    f"in_service={in_service_count}, worker={worker.code}/"
                                    f"{worker.job_code}/{worker.location.code}")
            request.status = ReceptionServiceRequest.Status.IN_SERVICE
            request.service_started_at = item["time"]
            request.save(update_fields=["status", "service_started_at"])
            affected.add(worker.code)
            independently_affected.add(worker.code)

        reception_timeouts = sorted(
            (item for item in result["events"]
             if item["kind"] == ReceptionServiceEventName.REQUEST_TIMED_OUT.value),
            key=lambda item: (item["time"], item["request_id"]),
        )
        for item in reception_timeouts:
            request = ReceptionServiceRequest.objects.select_for_update().select_related(
                "inquiry__requester", "service_task",
            ).get(run=current_run, code=item["request_id"])
            if (request.status != ReceptionServiceRequest.Status.QUEUED
                    or request.deadline_at > item["time"]):
                continue
            timeout_row = next((event for event in event_rows
                                if event.kind == ReceptionServiceEventName.REQUEST_TIMED_OUT.value
                                and event.payload.get("request_id") == request.code), None)
            timeout_event = (current_run.events.filter(sequence=timeout_row.sequence).first()
                             if timeout_row is not None else None)
            if timeout_event is None:
                raise ValueError("A reception timeout must have a persisted source event")
            request.status = ReceptionServiceRequest.Status.TIMED_OUT
            request.closed_at = item["time"]
            request.save(update_fields=["status", "closed_at"])
            if request.service_task_id:
                timed_out_task = tasks.get(request.service_task.code)
                if timed_out_task is not None:
                    travelling_activity = Activity.objects.select_for_update().select_related(
                        "person", "person__location",
                    ).filter(
                        run=current_run, staff_task=timed_out_task,
                        status__in=OPEN_ACTIVITY_STATUSES,
                    ).order_by("-created_sequence").first()
                    if travelling_activity is not None:
                        prior_status = travelling_activity.status
                        prior_stage = travelling_activity.stage
                        prior_wait_reason = travelling_activity.wait_reason
                        travelling_activity.status = Activity.Status.CANCELLED
                        travelling_activity.remaining_seconds = 0
                        travelling_activity.open_token = None
                        travelling_activity.save(update_fields=["status", "remaining_seconds",
                                                                "open_token"])
                        history_sequence = (current_run.events.aggregate(
                            value=Max("sequence"))["value"] or 0) + 1
                        WorldEvent.objects.create(
                            run=current_run, person=travelling_activity.person,
                            activity_pk=travelling_activity.pk, sequence=history_sequence,
                            simulation_time=item["time"],
                            kind=ActivityEventName.CANCELLED.value,
                            actors=[travelling_activity.person.code],
                            location=travelling_activity.person.location,
                            causal_event_sequence=timeout_event.sequence,
                            payload={"activity_id": travelling_activity.pk,
                                     "from_status": prior_status,
                                     "to_status": Activity.Status.CANCELLED,
                                     "from_stage": prior_stage,
                                     "to_stage": travelling_activity.stage,
                                     "from_wait_reason": prior_wait_reason,
                                     "to_wait_reason": travelling_activity.wait_reason,
                                     "activity_code": travelling_activity.activity_code,
                                     "activity_kind": travelling_activity.kind,
                                     "reason_code": "reception_service_deadline"},
                        )
                    timed_out_task.status = StaffTask.Status.EXPIRED
                    timed_out_task.owner = None
                    timed_out_task.offered_by = None
                    timed_out_task.offered_to = None
                    timed_out_task.offer_expires_at = None
                    timed_out_task.completed_at = None
            owner = request.inquiry.requester
            Evidence.objects.get_or_create(
                run=current_run, owner=owner, event=timeout_event,
                subject_kind=EvidenceSubjectKind.EVENT.value, subject_code=request.code,
                predicate="reception_service_outcome",
                defaults={"value": {"request_id": request.code, "outcome": "timed_out"},
                          "kind": EvidenceKind.EXPERIENCED.value,
                          "source": timeout_event.kind, "learned_at": item["time"],
                          "effective_at": item["time"]},
            )
            affected.add(owner.code)
            independently_affected.add(owner.code)

        reception_service_completions = [
            item for item in result["events"]
            if item["kind"] == ReceptionServiceEventName.SERVICE_COMPLETED.value
        ]
        completion_requesters = dict(current_run.reception_service_requests.filter(
            code__in=[item["request_id"] for item in reception_service_completions],
        ).values_list("code", "inquiry__requester_id"))
        reception_service_completions.sort(
            key=lambda item: (item["time"], completion_requesters.get(item["request_id"]),
                              item["request_id"] or ""),
        )
        for item in reception_service_completions:
            request = ReceptionServiceRequest.objects.select_for_update().select_related(
                "inquiry__requester", "service_task", "causal_event",
            ).get(run=current_run, code=item["request_id"])
            worker = people_by_code[item["person_id"]]
            completion_event = next((event for event in event_rows
                                     if event.kind == ReceptionServiceEventName.SERVICE_COMPLETED.value
                                     and event.payload.get("request_id") == request.code), None)
            if (request.status != ReceptionServiceRequest.Status.IN_SERVICE
                    or request.service_task_id is None or request.service_task.code != item["task_id"]
                    or completion_event is None):
                raise DecisionError("stale_reception_service_completion",
                                    "Reception service completion no longer matches its request")
            requester = request.inquiry.requester
            if requester.location_id != locations_by_code["reception"].pk:
                WorldEvent.objects.create(
                    run=current_run,
                    sequence=(current_run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                    simulation_time=item["time"],
                    kind=ReceptionServiceEventName.REQUEST_ABANDONED.value,
                    actors=[worker.code], location=locations_by_code["reception"],
                    causal_event_sequence=completion_event.sequence,
                    causal_decision_id=completion_event.causal_decision_id,
                    payload={"request_id": request.code, "inquiry_id": request.inquiry.code,
                             "reason": "requester_not_present_at_delivery"},
                )
                request.status = ReceptionServiceRequest.Status.ABANDONED
                request.closed_at = item["time"]
                request.save(update_fields=["status", "closed_at"])
                task = tasks.get(request.service_task.code, request.service_task)
                task.status = StaffTask.Status.EXPIRED
                task.owner = None
                task.offered_by = None
                task.offered_to = None
                task.offer_expires_at = None
                task.completed_at = None
                task.save(update_fields=["status", "owner", "offered_by", "offered_to",
                                         "offer_expires_at", "completed_at"])
                affected.add(worker.code)
                independently_affected.add(worker.code)
                continue
            source_record = None
            offered_room = None
            if request.inquiry.question_code == ReceptionQuestionName.STAFF_ACCOMMODATION.value:
                offered_room = Location.objects.select_for_update().filter(
                    run=current_run, sleeping_capacity__isnull=False, party_code="",
                    designated_staff_bedroom=bool(current_run.staff_room_count),
                ).exclude(staff_allocations__run=current_run).exclude(occupants__run=current_run)
                offered_room = offered_room.order_by("code").first()
                response = ({"result": "room_offered", "offer_id": f"room-offer:{request.code}",
                             "room_code": offered_room.code}
                            if offered_room is not None else
                            {"result": "no_room_available",
                             "message": "Reception has no unallocated staff room available now."})
            elif request.inquiry.question_code == ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value:
                source_evidence = None
                response = {"result": "request_received",
                            "message": "Reception will contact a room holder privately if a suitable place is available."}
            else:
                current_staff_evidence = _current_evidence_for_people(
                    current_run, [worker], item["time"],
                )[worker.code]
                source_record = max(
                    (record for record in current_staff_evidence
                     if record.subject_id == "road" and record.predicate == ClaimPredicate.STATUS.value),
                    key=lambda record: (record.effective_at, record.learned_at, record.evidence_id or 0),
                    default=None,
                )
                if source_record is None:
                    response = {"result": "no_current_update",
                                "message": "The receptionist has no road report to share."}
                else:
                    response = {
                        "result": "reported_status", "status": source_record.value,
                        "framing": "latest report the receptionist knows",
                        "effective_at": source_record.effective_at,
                        "source": source_record.source,
                        "source_event_sequence": source_record.source_event_sequence,
                    }
                source_evidence = (Evidence.objects.get(run=current_run, owner=worker,
                                                        pk=source_record.evidence_id)
                                   if source_record is not None else None)
            if request.inquiry.question_code == ReceptionQuestionName.STAFF_ACCOMMODATION.value:
                source_evidence = None
            response_event = WorldEvent.objects.create(
                run=current_run,
                sequence=(current_run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                simulation_time=item["time"],
                kind=ReceptionServiceEventName.RESPONSE_DELIVERED.value,
                actors=sorted({request.inquiry.requester.code, worker.code}),
                location=locations_by_code["reception"],
                causal_event_sequence=completion_event.sequence,
                causal_decision_id=completion_event.causal_decision_id,
                payload={"request_id": request.code, "inquiry_id": request.inquiry.code,
                         "response": response,
                         "source_evidence_id": source_evidence.pk if source_evidence else None},
            )
            if (request.inquiry.question_code == ReceptionQuestionName.STAFF_ACCOMMODATION.value
                    and current_run.scenario in MANAGEMENT_COVERAGE_SCENARIOS
                    and offered_room is None):
                _queue_staff_room_coallocation(
                    current_run, requester, request, response_event,
                )
            if offered_room is not None:
                StaffRoomOffer.objects.create(
                    run=current_run, code=response["offer_id"], request=request,
                    owner=requester, room=offered_room, offered_at=item["time"],
                    expires_at=item["time"] + current_run.staff_room_offer_response_seconds,
                    causal_event=response_event,
                )
            request.status = ReceptionServiceRequest.Status.DELIVERED
            request.response_delivered_at = item["time"]
            request.closed_at = item["time"]
            request.source_evidence = source_evidence
            request.response = response
            request.response_event = response_event
            request.save(update_fields=["status", "response_delivered_at", "closed_at",
                                        "source_evidence", "response", "response_event"])
            inquiry = request.inquiry
            inquiry.status = ReceptionInquiryNeed.Status.ANSWERED
            inquiry.answered_at = item["time"]
            inquiry.resolved_by_request = request
            inquiry.save(update_fields=["status", "answered_at", "resolved_by_request"])
            if request.inquiry.question_code == ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value:
                proposal = _queue_staff_room_time_share(current_run, requester, request)
                if proposal is None:
                    response = {
                        "result": "not_completed",
                        "message": "No eligible sleeping place could be arranged during this off-duty interval.",
                    }
                    response_event.payload = {**response_event.payload, "response": response}
                    response_event.save(update_fields=["payload"])
                else:
                    response = {**response, "result": "request_received"}
                request.response = response
                request.save(update_fields=["response"])
            Evidence.objects.get_or_create(
                run=current_run, owner=inquiry.requester, event=response_event,
                subject_kind=EvidenceSubjectKind.EVENT.value, subject_code=request.code,
                predicate="reception_service_response",
                defaults={"value": response, "kind": EvidenceKind.REPORTED.value,
                          "source": "reception_service_delivery", "learned_at": item["time"],
                          "effective_at": (source_record.effective_at if source_record else item["time"])},
            )
            if source_record is not None:
                Evidence.objects.get_or_create(
                    run=current_run, owner=inquiry.requester, event=response_event,
                    subject_kind=EvidenceSubjectKind.WORLD.value, subject_code="road",
                    predicate=ClaimPredicate.STATUS.value,
                    defaults={"value": source_record.value, "kind": EvidenceKind.REPORTED.value,
                              "source": source_record.source, "learned_at": item["time"],
                              "effective_at": source_record.effective_at},
                )
            affected.add(inquiry.requester.code)
            independently_affected.add(inquiry.requester.code)
        if reception_service_completions or reception_timeouts:
            eligible_codes = _ensure_front_reception_service_task(
                current_run, locations_by_code["reception"],
            )
            affected.update(eligible_codes)
            independently_affected.update(eligible_codes)
            reception_work_review_codes.update(eligible_codes)
        for item in result["events"]:
            read = item.get("notice_read_result")
            if read is None:
                continue
            completion = current_run.events.filter(
                sequence__gte=boundary_first_event_sequence,
                kind=ActivityEventName.COMPLETED.value,
                payload__activity_id=item["activity_id"],
            ).order_by("sequence").first()
            if completion is None:
                raise ValueError("A notice read requires its persisted activity completion event")
            reader = people_by_code[read["reader_code"]]
            notice_event = (current_run.events.filter(sequence=read["notice_event_sequence"]).first()
                            if read["notice_event_sequence"] is not None else None)
            read_event = WorldEvent.objects.create(
                run=current_run,
                sequence=(current_run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                simulation_time=item["time"], kind=NoticeEventName.READ.value,
                actors=[reader.code], location=locations_by_code["reception"],
                causal_event_sequence=completion.sequence,
                causal_decision=completion.causal_decision,
                payload={"board_id": NOTICE_BOARD_ID, "reader_code": reader.code,
                         "notice_event_sequence": read["notice_event_sequence"],
                         "activity_id": str(item["activity_id"])},
            )
            read_post = NoticeBoardPost.objects.select_related("posted_event").filter(
                run=current_run, posted_event__sequence=read["notice_event_sequence"],
                board_id=NoticeBoardId.RECEPTION.value, audience=NoticeAudience.PUBLIC.value,
            ).first()
            if read_post is not None:
                _record_notice_observation(
                    current_run, reader, read_post, read_event, "explicit_guest_read",
                    f"activity:{item['activity_id']}",
                )
            interpretation = read["interpretation"]
            if interpretation is not None:
                Evidence.objects.create(
                    run=current_run, owner=reader, subject_kind=EvidenceSubjectKind.EVENT.value,
                    subject_code=(f"notice:{notice_event.sequence}" if notice_event else "empty-board"),
                    predicate=EvidencePredicate.NOTICE_INTERPRETATION.value,
                    value={"text": read["text"], **interpretation},
                    kind=EvidenceKind.OBSERVED.value, source="notice_read_interpretation",
                    learned_at=item["time"], effective_at=item["time"], event=read_event,
                )
        for item in result["events"]:
            generation = item.get("notice_result")
            if generation is None:
                continue
            completion = current_run.events.filter(
                sequence__gte=boundary_first_event_sequence,
                kind=StaffWorkEventName.COMPLETED.value,
                payload__task_id=item["task_id"],
            ).order_by("sequence").first()
            if completion is None:
                raise ValueError("A posted notice requires its persisted task completion event")
            task = current_run.staff_tasks.select_related("causal_event").get(code=item["task_id"])
            WorldEvent.objects.create(
                run=current_run,
                sequence=(current_run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                simulation_time=item["time"], kind=NoticeEventName.POSTED.value,
                actors=[item["person_id"]], location=locations_by_code["reception"],
                causal_event_sequence=completion.sequence,
                causal_decision=completion.causal_decision,
                payload={
                    "notice_id": f"{task.code}:posted",
                    "task_id": task.code,
                    "board_id": "reception-information-board",
                    "audience": "guests",
                    "text": generation["text"],
                    "claim_ids": list(task.causal_event.payload.get("claim_ids", []))
                    if task.causal_event_id else [],
                    "source_event_sequence": task.causal_event.payload.get("source_event_sequence")
                    if task.causal_event_id else None,
                    "generation": generation,
                },
            )
        for item in result["events"]:
            if item["kind"] != ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value:
                continue
            manager = people_by_code.get(item.get("recipient_code"))
            reporter = people_by_code.get(item.get("reporter_code"))
            pending_report_event = next((event for event in event_rows
                                         if event.kind == ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value
                                         and event.simulation_time == item["time"]
                                         and manager is not None and manager.code in event.actors), None)
            report_event = (WorldEvent.objects.get(run=current_run, sequence=pending_report_event.sequence)
                            if pending_report_event is not None else None)
            if (manager is None or manager.role != Person.Role.STAFF
                    or manager.job_code != StaffJobName.HOTEL_MANAGER.value
                    or reporter is None or reporter.job_code != StaffJobName.HEAD_CHEF.value
                    or report_event is None):
                raise ValueError("The injected Head Chef report must name its manager recipient and source")
            claims = item.get("claims")
            expected_claims = {
                "restaurant_meal_service_unavailable": True,
                "head_chef_reported_food_shortage": True,
                "reopening_time_unknown": True,
            }
            if claims != expected_claims or item.get("effective_at") >= item["time"]:
                raise ValueError("The injected Head Chef report has invalid claims or effective time")
            evidence, _ = Evidence.objects.get_or_create(
                run=current_run, owner=manager, event=report_event,
                subject_kind="world", subject_code="restaurant",
                predicate="restaurant_meal_service_report",
                defaults={"value": claims, "kind": EvidenceKind.REPORTED.value,
                          "source": "head_chef_report", "learned_at": item["time"],
                          "effective_at": item["effective_at"]},
            )
            if evidence.value != claims or evidence.event_id != report_event.pk:
                raise DecisionError("report_evidence_conflict", "The manager's saved report evidence conflicts")
            affected.add(manager.code)
            independently_affected.add(manager.code)
        # Free a completed cohort's durable table claim before persisting any
        # same-boundary order that SimPy assigned the released table.
        completed_meal_activity_ids = {
            item.get("activity_id") for item in result["events"]
            if item["kind"] == ActivityEventName.COMPLETED.value
            and activities.get(item.get("activity_id")) is not None
            and activities[item["activity_id"]].activity_code == ActivityName.EAT.value
        }
        if completed_meal_activity_ids:
            completed_requests = list(MealRequest.objects.select_for_update().filter(
                activity_id__in=completed_meal_activity_ids,
                status=MealRequestStatusName.READY.value,
                table_claim__isnull=False,
            ).select_related("table_claim"))
            completed_cohort_codes = {item.table_claim.cohort_code for item in completed_requests}
            for cohort_code in sorted(completed_cohort_codes):
                claims = list(RestaurantTableClaim.objects.select_for_update().filter(
                    run=current_run, cohort_code=cohort_code, released_at__isnull=True,
                ))
                remaining = MealRequest.objects.filter(table_claim__in=claims).exclude(
                    activity_id__in=completed_meal_activity_ids,
                ).exclude(status=MealRequestStatusName.SERVED.value).exists()
                if claims and not remaining:
                    completed_event = next(item for item in result["events"]
                                           if item.get("activity_id") in completed_meal_activity_ids
                                           and item["kind"] == ActivityEventName.COMPLETED.value)
                    for claim in claims:
                        claim.released_at = completed_event["time"]
                        claim.active_table_code = None
                        claim.save(update_fields=["released_at", "active_table_code"])

        meal_order_items = [item for item in result["events"]
                            if item["kind"] == MealServiceEventName.ORDER_PLACED.value]
        if meal_order_items:
            meal_event_sequences = [event.sequence for event in event_rows
                                    if event.kind == MealServiceEventName.ORDER_PLACED.value]
            meal_events = {str(event.payload["activity_id"]): event for event in current_run.events.filter(
                sequence__in=meal_event_sequences,
            )}
            next_request_sequence = (current_run.meal_requests.aggregate(value=Max("sequence"))["value"] or 0) + 1
            for item in meal_order_items:
                activity = activities[item["activity_id"]]
                person = people_by_code[item["person_id"]]
                service_location = locations_by_code[item["service_location_code"]]
                service_window = MealWindowName(item["service_window"])
                if (activity.run_id != current_run.pk or activity.person_id != person.pk
                        or service_location.run_id != current_run.pk
                        or activity.activity_code != ActivityName.EAT.value
                        or activity.target_id != service_location.pk
                        or activity.service_window_code != service_window.value
                        or person.location_id != service_location.pk
                        or (person.role == Person.Role.GUEST) != (service_window != MealWindowName.STAFF_BREAK)):
                    raise DecisionError("invalid_meal_request", "Meal demand must match its accepted activity and owner")
                causal_event = meal_events.get(str(activity.pk))
                if causal_event is None:
                    raise ValueError("A meal request must have its persisted service-entry event")
                occurrence_open_at, occurrence_close_at = _meal_occurrence_bounds(
                    current_run, item["seat_claimed_at"], service_window, person,
                )
                request, created_request = MealRequest.objects.get_or_create(
                    activity=activity,
                    defaults={
                        "run": current_run, "person": person,
                        "service_location": service_location,
                        "service_window": service_window.value,
                        "requested_at": item["seat_claimed_at"], "sequence": next_request_sequence,
                        "occurrence_open_at": occurrence_open_at,
                        "occurrence_close_at": occurrence_close_at,
                        "status": MealRequestStatusName.PENDING.value,
                        "causal_decision": activity.causal_decision,
                        "causal_event": causal_event,
                    },
                )
                if created_request:
                    next_request_sequence += 1
                elif (request.run_id != current_run.pk or request.person_id != person.pk
                      or request.service_location_id != service_location.pk
                      or request.service_window != service_window.value):
                    raise DecisionError("meal_request_conflict", "A service-entry retry conflicts with its saved request")
                table_code = item.get("table_code")
                cohort_code = item.get("cohort_code")
                if table_code is not None:
                    table = RestaurantTable.objects.select_for_update().filter(
                        run=current_run, code=table_code,
                    ).first()
                    if (table is None or table.seat_capacity < 1
                            or service_location.code != "restaurant"
                            or not isinstance(cohort_code, str) or not cohort_code):
                        raise DecisionError("invalid_restaurant_table_claim",
                                            "A restaurant order must identify a configured table and cohort")
                    claim, _ = RestaurantTableClaim.objects.get_or_create(
                        run=current_run, cohort_code=cohort_code, table=table,
                        defaults={"table": table, "active_table_code": table.code,
                                  "claimed_at": item["seat_claimed_at"]},
                    )
                    if (claim.table_id != table.pk or claim.active_table_code != table.code
                            or claim.released_at is not None
                            or claim.claimed_at != item["seat_claimed_at"]):
                        raise DecisionError("restaurant_table_claim_conflict",
                                            "The saved table cohort claim conflicts with the order")
                    if request.table_claim_id not in (None, claim.pk):
                        raise DecisionError("restaurant_table_claim_conflict",
                                            "A meal request cannot change its table cohort claim")
                    if request.table_claim_id is None:
                        request.table_claim = claim
                        request.save(update_fields=["table_claim"])

        persisted_boundary_events = {event.sequence: event for event in current_run.events.filter(
            sequence__gte=boundary_first_event_sequence,
        )}
        for item in result["events"]:
            if item["kind"] != MealServiceEventName.PREPARATION_STARTED.value:
                continue
            task = current_run.staff_tasks.filter(code=item.get("task_id")).first()
            source_event = next((event for event in persisted_boundary_events.values()
                                 if event.kind == MealServiceEventName.PREPARATION_STARTED.value
                                 and event.payload.get("task_id") == item.get("task_id")), None)
            if task is None or source_event is None:
                raise ValueError("Meal preparation must start from a persisted cook task event")
            _apply_meal_preparation_started(current_run, task, source_event)
        if meal_order_items:
            active_tasks = StaffTask.objects.select_for_update().filter(
                run=current_run,
                template_code=StaffWorkName.KITCHEN_PREPARATION.value,
                status=StaffTask.Status.CLAIMED,
                meal_service_location_id__in={item.service_location_id for item in MealRequest.objects.filter(
                    activity_id__in=[item["activity_id"] for item in meal_order_items],
                )},
                activities__status=Activity.Status.RUNNING,
                activities__stage=ActivityStageName.SERVICE.value,
            ).select_related("owner", "target", "meal_service_location").distinct().order_by("code")
            source_event = min(meal_events.values(), key=lambda event: event.sequence)
            for task in active_tasks:
                _assign_meal_preparations(
                    current_run, task, source_event, task.causal_decision,
                    _meal_task_start_event(current_run, task),
                )
        completed_cooks = _apply_meal_preparation_boundary(
            current_run, result, tasks, activities, persisted_boundary_events,
        )
        affected.update(completed_cooks)
        independently_affected.update(completed_cooks)
        for item in result["events"]:
            if item["kind"] == ActivityEventName.COMPLETED.value:
                activity = activities.get(item.get("activity_id"))
                if activity is not None and activity.activity_code == ActivityName.EAT.value:
                    meal_request = MealRequest.objects.select_for_update().filter(activity=activity).first()
                    if meal_request is not None and meal_request.status == MealRequestStatusName.READY.value:
                        meal_request.status = MealRequestStatusName.SERVED.value
                        meal_request.served_at = item["time"]
                        meal_request.save(update_fields=["status", "served_at"])
                        table_claim = meal_request.table_claim
                        if table_claim is not None:
                            cohort_claims = list(RestaurantTableClaim.objects.select_for_update().filter(
                                run=current_run, cohort_code=table_claim.cohort_code,
                                released_at__isnull=True,
                            ))
                            if (cohort_claims and not MealRequest.objects.filter(
                                    table_claim__in=cohort_claims,
                            ).exclude(status=MealRequestStatusName.SERVED.value).exists()):
                                for cohort_claim in cohort_claims:
                                    cohort_claim.released_at = item["time"]
                                    cohort_claim.active_table_code = None
                                    cohort_claim.save(update_fields=["released_at", "active_table_code"])
                        source = next((event for event in persisted_boundary_events.values()
                                       if event.kind == ActivityEventName.COMPLETED.value
                                       and str(event.payload.get("activity_id")) == str(activity.pk)), None)
                        if source is None:
                            raise ValueError("A served meal must link to its persisted eating completion")
                        preparation = MealPreparation.objects.filter(
                            request=meal_request, status=MealPreparationStatusName.COMPLETE.value,
                        ).order_by("-sequence").first()
                        served_event = WorldEvent.objects.create(
                            run=current_run,
                            sequence=(current_run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                            simulation_time=item["time"], kind=MealServiceEventName.SERVED.value,
                            actors=[meal_request.person.code], location=meal_request.service_location,
                            causal_event_sequence=source.sequence, causal_decision=activity.causal_decision,
                            payload={"request_id": meal_request.pk,
                                     "preparation_id": preparation.code if preparation else None,
                                     "cook_id": preparation.slot.cook.code if preparation else None,
                                     "preparation_seconds": preparation.duration_seconds
                                     if preparation else None},
                        )
                        persisted_boundary_events[served_event.sequence] = served_event
        arrival_events = {str(event.payload["activity_id"]): event for event in event_rows
                          if event.kind == RoomVisitEventName.ARRIVED.value}
        deadline_events = {event.payload["request_id"]: event for event in current_run.events.filter(
            sequence__gte=boundary_first_event_sequence,
            kind=RoomVisitEventName.DEADLINE_REACHED.value,
        )}
        for item in result["events"]:
            if item["kind"] == RoomVisitEventName.ARRIVED.value:
                activity = activities[item["activity_id"]]
                task = tasks[item["task_id"]]
                visit = create_room_visit_request(
                    run=current_run, requester=people_by_code[item["person_id"]], task=task,
                    activity=activity, requested_at=item["time"],
                    arrival_event=arrival_events[str(activity.pk)],
                )
                task.refresh_from_db()
                if visit is not None:
                    response_codes = set(visit.responses.values_list("person__code", flat=True))
                    affected.update(response_codes)
                    independently_affected.update(response_codes)
            elif item["kind"] == RoomVisitEventName.DEADLINE_REACHED.value:
                visit = RoomVisitRequest.objects.select_for_update().select_related(
                    "requester", "task", "activity",
                ).get(run=current_run, code=item["request_id"])
                if (visit.status != RoomVisitRequest.Status.PENDING
                        or visit.deadline_at != current_run.simulation_time):
                    continue
                visit.status = RoomVisitRequest.Status.EXPIRED
                visit.active_task = None
                visit.save(update_fields=["status", "active_task"])
                visit.activity.status = Activity.Status.INTERRUPTED
                visit.activity.interrupted_at = current_run.simulation_time
                visit.activity.open_token = None
                visit.activity.due_at = current_run.simulation_time
                visit.activity.save(update_fields=["status", "interrupted_at", "open_token", "due_at"])
                visit.task.status = StaffTask.Status.PAUSED
                visit.task.save(update_fields=["status"])
                tasks[visit.task.code].status = StaffTask.Status.PAUSED
                deadline_event = deadline_events.get(visit.code)
                if deadline_event is None:
                    raise ValueError("A room-visit deadline must have its persisted source event")
                history_sequence = (current_run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
                WorldEvent.objects.create(
                    run=current_run, person=visit.requester, activity_pk=visit.activity.pk,
                    sequence=history_sequence, simulation_time=current_run.simulation_time,
                    kind=ActivityEventName.INTERRUPTED.value,
                    actors=[visit.requester.code], location=visit.requester.location,
                    causal_event_sequence=deadline_event.sequence,
                    payload={"activity_id": visit.activity.pk,
                             "from_status": Activity.Status.WAITING_ACCESS,
                             "to_status": Activity.Status.INTERRUPTED,
                             "from_stage": visit.activity.stage, "to_stage": visit.activity.stage,
                             "from_wait_reason": visit.activity.wait_reason,
                             "to_wait_reason": visit.activity.wait_reason,
                             "activity_code": visit.activity.activity_code,
                             "activity_kind": visit.activity.kind},
                )
                _record_room_visit_experience(
                    event=deadline_event, owner=visit.requester, visit=visit,
                    predicate=EvidencePredicate.ROOM_VISIT_RESULT,
                    value={"request_id": visit.code,
                           "outcome": RoomVisitExperienceOutcome.PERMISSION_NOT_GRANTED.value},
                )
                affected.add(visit.requester.code)
                independently_affected.add(visit.requester.code)
        terminal_activity_events = current_run.events.filter(
            sequence__gte=boundary_first_event_sequence,
            simulation_time__lte=current_run.simulation_time,
            kind__in=ACTIVITY_EXPERIENCE_OUTCOME_BY_EVENT,
        ).order_by("sequence")
        _record_activity_experiences(
            run=current_run,
            events=terminal_activity_events,
            activities_by_id={str(key): value for key, value in activities.items()},
            people_by_id=people_by_id,
        )
        if available_event_sequences or task_causal_event_sequences:
            task_causal_event_sequences.update(available_event_sequences)
            new_events = {event.sequence: event for event in current_run.events.filter(
                sequence__in=task_causal_event_sequences.values())}
            for task_code, event_sequence in task_causal_event_sequences.items():
                tasks[task_code].causal_event = new_events[event_sequence]
        StaffTask.objects.bulk_update(list(tasks.values()),
                                      ["status", "owner", "review_at", "review_decision",
                                       "completed_at", "causal_event", "offered_by", "offered_to",
                                       "offer_expires_at"])
        new_cook_actors = _ensure_meal_work(current_run)
        _advance_person_history_watermark(current_run)
        new_housekeeping_tasks, housekeeping_actors = _ensure_housekeeping_work(current_run)
        tasks.update({task.code: task for task in new_housekeeping_tasks})
        affected.update(housekeeping_actors)
        independently_affected.update(housekeeping_actors)
        affected.update(new_cook_actors)
        independently_affected.update(new_cook_actors)
        break_only = break_opened - independently_affected
        affected.update(break_opened)
        open_activity_work_reviews = set()
        for item in result["events"]:
            if item.get("kind") == StaffWorkEventName.REVIEW_DUE.value and item.get("person_id"):
                open_activity_work_reviews.add(item["person_id"])
            elif item.get("kind") == StaffWorkEventName.AVAILABLE.value:
                open_activity_work_reviews.update(item.get("actor_ids", []))
            elif item.get("kind") == ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value:
                open_activity_work_reviews.add(item.get("recipient_code"))
        available_tasks = [task for task in tasks.values()
                           if task.status == StaffTask.Status.AVAILABLE]
        for person_code in break_closed:
            person = people_by_code[person_code]
            if any(StaffJobName(person.job_code) in STAFF_WORK_DEFINITIONS[
                    StaffWorkName(task.template_code)].eligible_jobs for task in available_tasks):
                open_activity_work_reviews.add(person_code)
        open_activity_work_reviews.update(new_cook_actors)
        open_activity_work_reviews.update(housekeeping_actors)
        open_activity_work_reviews.update(reception_work_review_codes)
        new_boundary = freeze_decisions(current_run, person_codes=affected,
                                        break_only_person_codes=break_only,
                                        allow_open_activity_person_codes=(open_activity_work_reviews
                                                                         | open_activity_meal_wait_reviews),
                                        meal_seat_observations={
                                            str(item["activity_id"]): item
                                            for item in result["events"]
                                            if item["kind"] == MealServiceEventName.SEAT_QUEUE_JOINED.value
                                        }, domain_catalog=catalog,
                                        runtime_owner_id=owner_id,
                                        fencing_generation=fencing_generation)
        # Empty output at this boundary is not proof that the engine has no future work.
        # advance_run marks completion only from advance_to_next_boundary's explicit signal.
        _advance_person_history_watermark(current_run)
        _finalize_physical_candidate_coverage_cursor(current_run, result)
        persisted_engine_event_count = sum(not item.get("_skip_persist") for item in result["events"])
        command_result = {"simulation_time": result["simulation_time"],
                          "event_count": persisted_engine_event_count,
                          "new_decisions": new_boundary.decisions.count() if new_boundary else 0,
                          "no_future_work": False}
        if command_id is not None:
            from world.run_runtime_commands import complete_run_command_locked
            complete_run_command_locked(
                current_run, command_id, owner_id, fencing_generation, command_result,
            )
    persisted_engine_event_count = sum(not item.get("_skip_persist") for item in result["events"])
    if runtime is not None:
        # Starting meal preparation creates durable absolute timers after the
        # engine has returned its boundary. The retained SimPy stream cannot
        # schedule those SQL-created processes, so rebuild from the committed
        # projection before advancing again.
        meal_preparation_started = any(
            item["kind"] == MealServiceEventName.PREPARATION_STARTED.value
            and not item.get("_skip_persist")
            for item in result["events"]
        )
        if command_result["new_decisions"] or meal_preparation_started:
            runtime.invalidate()
        else:
            # freeze_decisions can persist revision-only intention corrections on a
            # separately loaded Run. That changes the authoritative projection, so
            # discard this environment instead of blessing it with the newer revision.
            current_run.refresh_from_db(fields=["revision"])
            if current_run.revision == source_revision + 1:
                runtime.mark_committed(current_run.revision)
            else:
                runtime.invalidate()
    return command_result


def _room_visit_latest_outcome(visit):
    outcome_kinds = (
        RoomVisitEventName.DEADLINE_REACHED.value,
        RoomVisitEventName.CLEANING_STARTED.value,
        RoomVisitEventName.REFUSED.value,
        RoomVisitEventName.SKIPPED.value,
        RoomVisitEventName.KEY_USED.value,
        RoomVisitEventName.ACCESS_BLOCKED.value,
        StaffWorkEventName.COMPLETED.value,
        StaffWorkEventName.FAILED.value,
    )
    for event in WorldEvent.objects.filter(
            run=visit.run, sequence__gt=visit.causal_event.sequence,
            kind__in=outcome_kinds).order_by("-sequence"):
        payload = event.payload
        if (payload.get("request_id") == visit.code
                or payload.get("room_visit_id") == visit.code
                or str(payload.get("activity_id", "")) == str(visit.activity_id)):
            return {"event_kind": event.kind, "time": event.simulation_time,
                    "outcome": payload.get("outcome") or event.kind}
    return None


def _room_visit_requester_payload(visit):
    return {"role": "requester", "id": visit.code, "status": visit.status,
            "purpose": visit.purpose, "room_id": visit.target.code, "room": visit.target.name,
            "requested_at": visit.requested_at, "deadline_at": visit.deadline_at,
            "latest_outcome": _room_visit_latest_outcome(visit)}


def _room_visit_occupant_payload(response):
    visit = response.request
    return {"role": "occupant", "id": visit.code, "status": visit.status,
            "purpose": visit.purpose, "room_id": visit.target.code, "room": visit.target.name,
            "requester_name": visit.requester.name, "requested_at": visit.requested_at,
            "deadline_at": visit.deadline_at, "response": response.status,
            "responded_at": response.responded_at}


def _latest_applied_decisions(latest_boundary, person_ids):
    if not person_ids:
        return []
    return list(DecisionRequest.objects.filter(
        person_id__in=person_ids,
        boundary__run_id=latest_boundary.run_id,
        boundary__simulation_time=latest_boundary.simulation_time,
        boundary__sequence__lt=latest_boundary.sequence,
        status=DecisionRequest.Status.APPLIED,
    ).annotate(
        _prior_rank=Window(
            expression=RowNumber(),
            partition_by=[F("person_id")],
            order_by=[F("boundary__sequence").desc(), F("pk").desc()],
        ),
    ).filter(
        _prior_rank=1,
    ).select_related("person", "boundary").order_by("person_id")
    )


def _decision_input_signals(latest_boundary, current_decisions):
    """Return fixed, read-only signals for exact repeated input after an applied choice."""
    current = [decision for decision in current_decisions
               if decision.status != DecisionRequest.Status.APPLIED]
    if not current:
        return []

    prior_decisions = _latest_applied_decisions(
        latest_boundary, [decision.person_id for decision in current],
    )
    prior_by_person = {decision.person_id: decision for decision in prior_decisions}

    signals = []
    for decision in current:
        previous = prior_by_person.get(decision.person_id)
        if (previous is None
                or _decision_packet_fingerprint(previous.packet)
                != _decision_packet_fingerprint(decision.packet)):
            continue
        signals.append({
            "signal_code": "repeated_input_after_applied_choice",
            "simulation_time": latest_boundary.simulation_time,
            "boundary_sequence": latest_boundary.sequence,
            "owner_code": decision.person.code,
            "owner_name": decision.person.name,
            "current_decision_id": decision.pk,
            "previous_applied_decision_id": previous.pk,
        })
    return signals


def serialize_run(run):
    run_schedule = run_schedule_for(run)
    people = list(run.people.select_related("location", "supervisor").prefetch_related(
        Prefetch("activities", queryset=Activity.objects.filter(status__in=OPEN_ACTIVITY_STATUSES).select_related(
            "origin", "target"),
                 to_attr="open_activities")).order_by("id"))
    occupants_by_location = {}
    for person in people:
        occupants_by_location[person.location.code] = occupants_by_location.get(person.location.code, 0) + 1
    locations = list(run.locations.order_by("floor", "y", "x"))
    staff_tasks = list(run.staff_tasks.filter(status__in=(StaffTask.Status.SCHEDULED,
                                                          StaffTask.Status.AVAILABLE,
                                                          StaffTask.Status.OFFERED,
                                                          StaffTask.Status.CLAIMED,
                                                          StaffTask.Status.PAUSED))
                       .select_related("target", "owner", "offered_by", "offered_to")
                       .order_by("available_at", "code"))
    owned_tasks = {task.owner_id: task for task in staff_tasks if task.owner_id}
    offers_by_recipient = {}
    for task in staff_tasks:
        if task.status == StaffTask.Status.OFFERED and task.offered_to_id:
            offers_by_recipient.setdefault(task.offered_to_id, []).append(_staff_task_payload(task))
    for offer in run.staff_work_offers.filter(
            status=StaffWorkOfferStatusName.PENDING.value,
            expires_at__gt=run.simulation_time,
    ).select_related("offered_by", "offered_to").order_by("expires_at", "code"):
        offers_by_recipient.setdefault(offer.offered_to_id, []).append(_staff_work_offer_payload(offer))
    room_visits_by_requester = {}
    for visit in run.room_visit_requests.filter(
            status__in=(RoomVisitRequest.Status.PENDING, RoomVisitRequest.Status.EXPIRED),
    ).select_related("requester", "target", "causal_event").order_by("requested_at", "id"):
        room_visits_by_requester[visit.requester_id] = visit
    room_responses_by_occupant = {}
    for response in RoomVisitResponse.objects.filter(
            request__run=run, request__status=RoomVisitRequest.Status.PENDING,
    ).select_related("request", "request__target", "request__requester").order_by(
            "request__requested_at", "request_id"):
        room_responses_by_occupant[response.person_id] = response
    latest_boundary = run.boundaries.order_by("-sequence").first()
    pending = []
    decision_input_signals = []
    if latest_boundary and latest_boundary.status != Boundary.Status.APPLIED:
        now = timezone.now()
        latest_decisions = list(latest_boundary.decisions.select_related("person").order_by("id"))
        decision_input_signals = _decision_input_signals(latest_boundary, latest_decisions)
        for item in latest_decisions:
            claim_age_seconds, claim_is_stale = _decision_claim_state(item, now)
            pending.append({"id": item.id, "person_id": item.person.code, "person_name": item.person.name,
                            "status": item.status, "reasons": item.reasons, "packet": item.packet,
                            "attempt_count": item.attempt_count, "error_code": item.error_code,
                            "claimed_at": item.claimed_at.isoformat() if item.claimed_at else None,
                            "claim_age_seconds": claim_age_seconds,
                            "claim_is_stale": claim_is_stale})
    events = [{"sequence": event.sequence, "time": event.simulation_time, "clock": clock_label(event.simulation_time),
               "kind": event.kind, "actors": event.actors, "location": event.location.name if event.location else None,
               "causal_event_sequence": event.causal_event_sequence,
               "causal_decision_id": event.causal_decision_id,
               "payload": ({key: value for key, value in event.payload.items() if key != "people_ahead"}
                           if event.kind == MealServiceEventName.SEAT_QUEUE_JOINED.value
                           else event.payload)}
              for event in run.events.select_related("location").order_by("-sequence")[:150]][::-1]
    order_counts = {row["status"]: row["count"] for row in run.meal_requests.values("status").annotate(
        count=Count("pk"),
    )}
    active_request_statuses = (MealRequestStatusName.PENDING.value,
                               MealRequestStatusName.PREPARING.value,
                               MealRequestStatusName.READY.value)
    seats_in_use = {row["service_location_id"]: row["count"] for row in run.meal_requests.filter(
        status__in=active_request_statuses,
    ).values("service_location_id").annotate(count=Count("pk"))}
    active_preparations = list(run.meal_preparations.filter(
        status__in=(MealPreparationStatusName.PREPARING.value, MealPreparationStatusName.PAUSED.value),
    ).select_related("request__service_location", "task", "slot__cook", "occupied_slot__cook").order_by("sequence"))
    preparation_counts = {row["status"]: row["count"] for row in run.meal_preparations.values("status").annotate(
        count=Count("pk"),
    )}
    reception_counts = {row["status"]: row["count"] for row in
                        run.reception_service_requests.values("status").annotate(count=Count("pk"))}
    ratio_summary = {}
    if run.scenario == "ratio_staffed_hotel":
        staff_count = sum(person.role == Person.Role.STAFF for person in people)
        guest_people = [person for person in people if person.role == Person.Role.GUEST]
        bedrooms = [location for location in locations if location.sleeping_capacity is not None]
        guest_bedrooms = [location for location in bedrooms if location.party_code]
        ratio_summary = {
            "person_count": len(people),
            "staff_count": staff_count,
            "guest_count": len(guest_people),
            "party_count": len({person.party_code for person in guest_people if person.party_code}),
            "guest_room_count": len(guest_bedrooms),
            "total_bedroom_count": len(bedrooms),
            "bedroom_floor_count": max((location.floor for location in bedrooms), default=0),
        }
    capacity_study_summary = {}
    if run.scenario == CAPACITY_STUDY_SCENARIO:
        staff = [person for person in people if person.role == Person.Role.STAFF]
        staff_counts = Counter((person.job_code, person.staff_schedule_code) for person in staff)
        capacity_study_summary = {
            "selected_guest_count": run.guest_count,
            "guest_count": sum(person.role == Person.Role.GUEST for person in people),
            "total_count": len(people),
            "staff_count": len(staff),
            "staff_counts_by_job_schedule": [
                {"job_code": job_code, "schedule_code": schedule_code, "count": count}
                for (job_code, schedule_code), count in sorted(staff_counts.items())
            ],
        }
    return {
        **ratio_summary,
        **capacity_study_summary,
        "id": run.pk, "scenario": run.scenario,
        "scenario_manifest": scenario_manifest_payload(run), "status": run.status,
        "simulation_time": run.simulation_time, "clock": clock_label(run.simulation_time),
        "seed": run.seed, "bootstrap_ruleset": run.bootstrap_ruleset,
        "schedule": run_schedule.model_dump(mode="json"),
        "observation_end_seconds": run.observation_end_seconds,
        "staff_room_offer_response_seconds": run.staff_room_offer_response_seconds,
        "staff_room_count": run.staff_room_count,
        "staff_room_time_sharing_enabled": run.staff_room_time_sharing_enabled,
        "staff_rooms_per_staff": (
            run.staff_room_count / sum(person.role == Person.Role.STAFF for person in people)
            if run.staff_room_count else 0
        ),
        "observation_window_ended": (run.observation_end_seconds is not None
                                      and run.simulation_time >= run.observation_end_seconds),
        "day": run.simulation_time // SECONDS_PER_DAY + 1,
        "revision": run.revision, "provider": run.provider,
        "meal_slot_capacity": run.meal_slot_capacity,
        "meal_preparation_seconds": run.meal_preparation_seconds,
        "guest_room_cleaning_seconds": run.guest_room_cleaning_seconds,
        "restaurant_tables": [{"code": table.code, "seat_capacity": table.seat_capacity}
                              for table in run.restaurant_tables.order_by("seat_capacity", "code")],
        "people": [{"id": person.code, "name": person.name, "role": person.role,
                    "staff_profile": _staff_profile_payload(person), "party_code": person.party_code,
                    "staff_schedule": _staff_schedule_projection(person, run.simulation_time, run),
                    "age": person.age, "gender": person.gender, "conditions": person.conditions,
                    "location_id": person.location.code, "location_name": person.location.name,
                    "floor": person.location.floor,
                    "needs": {pressure: float(getattr(person, field))
                              for field, pressure in NEED_MODEL_FIELDS.items()},
                    "traits": person.traits, "intention": person.intention or None,
                    "intention_label": (INTENTION_DEFINITIONS[person.intention].label
                                        if person.intention else None),
                    "staff_task": (_staff_task_payload(owned_tasks[person.pk])
                                   if person.pk in owned_tasks else None),
                    "staff_task_offers": offers_by_recipient.get(person.pk, []),
                    "room_visit": (_room_visit_occupant_payload(room_responses_by_occupant[person.pk])
                                   if person.pk in room_responses_by_occupant else
                                   _room_visit_requester_payload(room_visits_by_requester[person.pk])
                                   if person.pk in room_visits_by_requester else None),
                    "activity": ({"kind": person.open_activities[0].kind,
                                  "activity_code": person.open_activities[0].activity_code,
                                  "staff_task_id": (person.open_activities[0].staff_task.code
                                                    if person.open_activities[0].staff_task_id else None),
                                  "status": person.open_activities[0].status,
                                  "stage": person.open_activities[0].stage,
                                  "wait_reason": person.open_activities[0].wait_reason,
                                  "service_window": person.open_activities[0].service_window_code,
                                  "origin_id": person.open_activities[0].origin.code,
                                  "target_id": person.open_activities[0].target.code,
                                  "target": person.open_activities[0].target.name,
                                  "route": person.open_activities[0].route,
                                  "route_index": person.open_activities[0].route_index,
                                  "current_leg": (person.open_activities[0].route[
                                      person.open_activities[0].route_index]
                                      if person.open_activities[0].stage == ActivityStageName.TRAVEL.value
                                      and person.open_activities[0].route_index < len(
                                          person.open_activities[0].route) else None),
                                  "started_at": person.open_activities[0].started_at,
                                  "due_at": person.open_activities[0].due_at,
                                  "remaining_seconds": person.open_activities[0].remaining_seconds}
                                 if person.open_activities else None)} for person in people],
        "staff_tasks": [_staff_task_payload(task) for task in staff_tasks],
        "locations": [_location_state(location) | {"name": location.name,
                                                     "map_geometry": location.map_geometry,
                                                     "occupant_capacity": location.occupant_capacity,
                                                     "marker_grid": marker_grid_for(
                                                         location.map_geometry,
                                                         occupants_by_location.get(location.code, 0))}
                      for location in locations],
        "connections": _connection_state_snapshot(run),
        "pending_decisions": pending,
        "decision_input_signals": decision_input_signals,
        "latest_boundary": ({"sequence": latest_boundary.sequence, "status": latest_boundary.status,
                             "simulation_time": latest_boundary.simulation_time}
                            if latest_boundary else None),
        "events": events,
        "meal_service": {
            "orders": {status.value: order_counts.get(status.value, 0) for status in MealRequestStatusName},
            "unresolved_orders": sum(order_counts.get(status, 0) for status in active_request_statuses),
            "preparations": {status.value: preparation_counts.get(status.value, 0)
                              for status in MealPreparationStatusName},
            "seats": [{"location_code": location.code, "location_name": location.name,
                       "occupants": occupants_by_location.get(location.code, 0),
                       "in_use": seats_in_use.get(location.pk, 0),
                       "capacity": location.capacities.get(ActivityName.EAT.value, 0)}
                      for location in locations if ActivityName.EAT.value in location.activities],
            "active_preparations": [{"code": item.code, "status": item.status,
                                     "location": item.request.service_location.name,
                                     "task_status": item.task.status,
                                     "cook_name": (item.occupied_slot.cook.name
                                                   if hasattr(item, "occupied_slot") else None),
                                     "cook_person_id": (item.occupied_slot.cook.code
                                                        if hasattr(item, "occupied_slot") else None),
                                     "slot_number": (item.occupied_slot.slot_number
                                                     if hasattr(item, "occupied_slot") else None),
                                     "remaining_seconds": item.remaining_seconds}
                                    for item in active_preparations],
        },
        "reception_service": {
            "capacity": run.reception_service_capacity,
            "service_seconds": run.reception_service_seconds,
            "requests": {status.value: reception_counts.get(status.value, 0)
                         for status in ReceptionServiceRequest.Status},
            "queued": reception_counts.get(ReceptionServiceRequest.Status.QUEUED.value, 0),
            "in_service": reception_counts.get(ReceptionServiceRequest.Status.IN_SERVICE.value, 0),
        },
        "counts": {"people": len(people), "events": run.events.count(),
                   "evidence": run.evidence.count(), "activities": run.activities.count()},
    }


PERSON_HISTORY_PREVIEW_LIMIT = 50



def serialize_person(run, code, *, bounded_history=False):
    person = run.people.select_related("location", "supervisor").filter(code=code).first()
    if person is None:
        return None
    evidence = _knowledge(person, run.simulation_time)
    understanding_evidence = _current_evidence_for_people(run, [person], run.simulation_time)[person.code]
    try:
        owned_task = _staff_task_payload(person.owned_staff_task)
    except StaffTask.DoesNotExist:
        owned_task = None
    received_offers = [_staff_task_payload(task) for task in run.staff_tasks.filter(
        status=StaffTask.Status.OFFERED, offered_to=person,
        offer_expires_at__gt=run.simulation_time,
    ).select_related("target", "owner", "offered_by", "offered_to").order_by("offer_expires_at", "code")]
    received_offers.extend(_staff_work_offer_payload(offer) for offer in run.staff_work_offers.filter(
        status=StaffWorkOfferStatusName.PENDING.value, offered_to=person,
        expires_at__gt=run.simulation_time,
    ).select_related("offered_by", "offered_to").order_by("expires_at", "code"))
    sent_room_visits = list(person.sent_room_visit_requests.select_related(
        "target", "requester", "causal_event",
    ).order_by("-requested_at", "-id")[:8])
    received_room_visits = list(person.room_visit_responses.select_related(
        "request", "request__target", "request__requester",
    ).order_by("-request__requested_at", "-id")[:8])
    room_visit_history = [
        _room_visit_requester_payload(visit) | {"requested_at": visit.requested_at}
        for visit in sent_room_visits
    ] + [_room_visit_occupant_payload(response) for response in received_room_visits]
    room_visit_history.sort(key=lambda item: (item["requested_at"], item["id"]))
    recent_meal_requests = list(person.meal_requests.select_related(
        "activity", "service_location", "causal_event",
    ).order_by("-sequence")[:12])
    recent_meal_requests.reverse()
    meal_history = [{"status": request.status, "service_window": request.service_window,
                     "service_location": request.service_location.name,
                     "requested_at": request.requested_at, "ready_at": request.ready_at,
                     "served_at": request.served_at, "activity_status": request.activity.status,
                     "causal_event_sequence": request.causal_event.sequence,
                     "causal_decision_id": request.causal_decision_id}
                    for request in recent_meal_requests]
    seat_activity = person.activities.filter(
        status=Activity.Status.WAITING_RESOURCE,
        wait_reason=ActivityWaitReasonName.SEATING.value,
    ).order_by("-created_sequence").first()
    meal_seat_wait = None
    if seat_activity is not None and seat_activity.resource_requested_at is not None:
        queue_event = run.events.filter(
            kind=MealServiceEventName.SEAT_QUEUE_JOINED.value,
            actors=[person.code], payload__activity_id=seat_activity.pk,
        ).order_by("-sequence").first()
        if queue_event is not None:
            deadline_at = seat_activity.resource_requested_at + meal_seat_wait_seconds(
                person.traits[TraitName.PATIENCE.value])
            meal_seat_wait = {
                "activity_id": str(seat_activity.pk),
                "people_ahead": queue_event.payload["people_ahead"],
                "requested_at": seat_activity.resource_requested_at,
                "deadline_at": deadline_at,
                "remaining_seconds": max(0, deadline_at - run.simulation_time),
                "source_event_sequence": queue_event.sequence,
            }
    reception_requests = list(ReceptionServiceRequest.objects.filter(
        run=run, inquiry__requester=person,
    ).select_related("inquiry", "causal_event", "source_evidence__event", "response_event")
      .order_by("-sequence")[:12])
    reception_requests.reverse()
    reception_history = [{
        "id": item.code,
        "question_code": item.inquiry.question_code,
        "status": item.status,
        "queued_at": item.queued_at,
        "deadline_at": item.deadline_at,
        "remaining_seconds": (max(0, item.deadline_at - run.simulation_time)
                              if item.status == ReceptionServiceRequest.Status.QUEUED else None),
        "observed_busy": item.observed_busy,
        "observed_queue_ahead": item.observed_queue_ahead,
        "service_started_at": item.service_started_at,
        "response_delivered_at": item.response_delivered_at,
        "closed_at": item.closed_at,
        "response": item.response if item.status == ReceptionServiceRequest.Status.DELIVERED else None,
        "source_event_sequence": (item.source_evidence.event.sequence
                                  if item.source_evidence_id and item.source_evidence.event_id else None),
        "causal_event_sequence": item.causal_event.sequence,
        "response_event_sequence": item.response_event.sequence if item.response_event_id else None,
    } for item in reception_requests]
    history_has_older = None
    if bounded_history:
        decision_rows = list(person.decisions.filter(boundary__run_id=run.pk)
                             .select_related("boundary").order_by("-id")
                             [:PERSON_HISTORY_PREVIEW_LIMIT + 1])
        activity_rows = list(person.activities.filter(run_id=run.pk)
                             .select_related("causal_decision")
                             .order_by("-created_sequence", "-id")
                             [:PERSON_HISTORY_PREVIEW_LIMIT + 1])
        event_rows = list(run.events.filter(actors__contains=[person.code]).defer("payload").order_by("-sequence")
                          [:PERSON_HISTORY_PREVIEW_LIMIT + 1])
        history_has_older = {
            "decision_history": len(decision_rows) > PERSON_HISTORY_PREVIEW_LIMIT,
            "activities": len(activity_rows) > PERSON_HISTORY_PREVIEW_LIMIT,
            "events": len(event_rows) > PERSON_HISTORY_PREVIEW_LIMIT,
        }
        decision_rows = list(reversed(decision_rows[:PERSON_HISTORY_PREVIEW_LIMIT]))
        activity_rows = list(reversed(activity_rows[:PERSON_HISTORY_PREVIEW_LIMIT]))
        event_rows = list(reversed(event_rows[:PERSON_HISTORY_PREVIEW_LIMIT]))
        decision_history = [_person_decision_history_payload(item, include_id=True)
                            for item in decision_rows]
        activity_history = [_person_activity_history_payload(item, include_id=True)
                            for item in activity_rows]
        event_history = [_person_event_history_payload(item, include_payload=False)
                         for item in event_rows]
    else:
        decision_history = [_person_decision_history_payload(item)
                            for item in person.decisions.select_related("boundary").order_by("id")]
        activity_history = [_person_activity_history_payload(item)
                            for item in person.activities.select_related("causal_decision")
                            .order_by("created_sequence")]
        event_history = [_person_event_history_payload(event)
                         for event in run.events.filter(actors__contains=[person.code])
                         .order_by("sequence")]
    result = {"id": person.code, "name": person.name, "role": person.role,
            "staff_profile": _staff_profile_payload(person),
            "staff_schedule": _staff_schedule_projection(person, run.simulation_time, run),
            "party_code": person.party_code, "age": person.age, "gender": person.gender,
            "conditions": person.conditions, "location": person.location.name,
            "meal_history": meal_history, "meal_seat_wait": meal_seat_wait,
            "reception_service_history": reception_history,
            "room_visits": room_visit_history,
            "intention": person.intention or None,
            "intention_label": (INTENTION_DEFINITIONS[person.intention].label if person.intention else None),
            "staff_task": owned_task,
            "staff_task_offers": received_offers,
            "pressure_deferrals": person.pressure_deferrals,
            "needs": {pressure: float(getattr(person, field))
                      for field, pressure in NEED_MODEL_FIELDS.items()}, "traits": person.traits,
            "known_evidence": [item.model_dump(mode="json") for item in evidence],
            "known_understanding": [item.model_dump(mode="json") for item in
                                    project_understanding(person.code, understanding_evidence,
                                                         as_of=run.simulation_time)],
            "decision_history": decision_history,
            "activities": activity_history,
            "events": event_history}
    if history_has_older is not None:
        result["history_has_older"] = history_has_older
    return result


def _staff_task_payload(task):
    definition = STAFF_WORK_DEFINITIONS[StaffWorkName(task.template_code)]
    return {"id": task.code, "template_code": task.template_code, "meaning": definition.meaning,
            "status": task.status, "target_id": task.target.code, "target": task.target.name,
            "meal_service_location_id": (task.meal_service_location.code
                                          if task.meal_service_location_id else None),
            "meal_service_window": task.meal_service_window,
            "meal_window_open_at": task.meal_window_open_at,
            "meal_window_close_at": task.meal_window_close_at,
            "available_at": task.available_at, "expires_at": task.expires_at,
            "owner_id": task.owner.code if task.owner_id else None,
            "owner_name": task.owner.name if task.owner_id else None,
            "offered_by_id": task.offered_by.code if task.offered_by_id else None,
            "offered_by_name": task.offered_by.name if task.offered_by_id else None,
            "offered_to_id": task.offered_to.code if task.offered_to_id else None,
            "offered_to_name": task.offered_to.name if task.offered_to_id else None,
            "offer_expires_at": task.offer_expires_at,
            "review_at": task.review_at, "completed_at": task.completed_at}


def _staff_work_offer_payload(offer):
    definition = STAFF_WORK_DEFINITIONS[StaffWorkName(offer.template_code)]
    return {"id": offer.code, "template_code": offer.template_code,
            "meaning": definition.meaning, "status": "offered", "target_id": None, "target": None,
            "category_offer": True, "candidate_count": len(offer.candidate_task_codes),
            "offered_by_id": offer.offered_by.code, "offered_by_name": offer.offered_by.name,
            "offered_to_id": offer.offered_to.code, "offered_to_name": offer.offered_to.name,
            "offer_expires_at": offer.expires_at, "available_at": offer.created_at,
            "expires_at": offer.expires_at}

# Keep the historical `world.services` lookup surface while owning history payloads separately.
from world.person_history_payloads import (  # noqa: E402
    STAFF_TASK_OFFER_EVENT_NAMES as _STAFF_TASK_OFFER_EVENT_NAMES,
    _person_activity_history_payload,
    _person_decision_history_payload,
    _person_event_history_payload,
)
STAFF_TASK_OFFER_EVENT_NAMES = _STAFF_TASK_OFFER_EVENT_NAMES
