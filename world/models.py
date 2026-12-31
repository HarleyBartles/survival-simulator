import hashlib
import json
import re
import uuid
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from world.codex import (ActivityKindName, ActivityStageName, ActivityStatusName, ActivityWaitReasonName,
                         DEFAULT_MEAL_PREPARATION_SECONDS, DEFAULT_MEAL_SLOT_CAPACITY,
                         DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS,
                         MealPreparationStatusName,
                         MealRequestStatusName, MealWindowName, SettingName,
                         PartyMealInvitationStatusName, PartyMealPlanStatusName,
                         RoomVisitResponseStatusName, RoomVisitStatusName,
                         RoomVisitPurposeName,
                         ReceptionInquiryStatusName, ReceptionQuestionName,
                         ReceptionServiceRequestStatusName,
                         StaffJobName, StaffScheduleName, StaffWorkName, StaffWorkStatusName,
                         StaffWorkCommitmentName,
                         StaffWorkOfferStatusName,
                         STAFF_JOB_DEFINITIONS)
from world.knowledge import EVIDENCE_KIND_CHOICES, EVIDENCE_SUBJECT_KIND_CHOICES
from world.pressures import PRESSURE_DECIMAL_PLACES
from world.provider_catalog import DECISION_PROVIDER_CATALOG, DEFAULT_DECISION_PROVIDER
from world.scenario_contract import (BOOTSTRAP_RULESET_ID,
                                     DEFAULT_RECEPTION_SERVICE_CAPACITY,
                                     DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
                                     GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS,
                                     MEAL_SLOT_CAPACITY_VALUES)
from world.run_schedule import default_run_schedule_data


def current_bootstrap_ruleset_id():
    return BOOTSTRAP_RULESET_ID


class Run(models.Model):
    class ExecutionVersion(models.TextChoices):
        V2 = "v2", "V2 historical execution"
        V3 = "v3", "V3 Run-owned simulation"

    class Status(models.TextChoices):
        READY = "ready", "Ready"
        RUNNING = "running", "Running"
        PAUSED = "paused", "Paused"
        COMPLETE = "complete", "Complete"

    scenario = models.CharField(max_length=120, default="storm_hotel")
    creation_idempotency_key = models.CharField(
        max_length=128, null=True, blank=True, unique=True,
    )
    creation_payload_hash = models.CharField(max_length=64, null=True, blank=True)
    execution_version = models.CharField(
        max_length=2, choices=ExecutionVersion.choices, default=ExecutionVersion.V2,
    )
    v3_configuration = models.JSONField(null=True, blank=True)
    scenario_manifest = models.JSONField(null=True, blank=True)
    guest_count = models.PositiveSmallIntegerField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.READY)
    simulation_time = models.PositiveBigIntegerField(default=64_800)
    revision = models.PositiveIntegerField(default=0)
    decision_state_version = models.PositiveIntegerField(default=0)
    seed = models.PositiveIntegerField(default=1)
    bootstrap_ruleset = models.CharField(max_length=80, default=current_bootstrap_ruleset_id)
    schedule = models.JSONField(default=default_run_schedule_data)
    observation_end_seconds = models.PositiveBigIntegerField(null=True, blank=True)
    observation_boundary_pending_at = models.PositiveBigIntegerField(null=True, blank=True)
    history_contract_version = models.PositiveSmallIntegerField(null=True, blank=True)
    provider_attempt_contract_version = models.PositiveSmallIntegerField(null=True, blank=True)
    history_coverage_from = models.PositiveBigIntegerField(null=True, blank=True)
    history_coverage_through = models.PositiveBigIntegerField(null=True, blank=True)
    history_coverage_through_sequence = models.PositiveIntegerField(null=True, blank=True)
    physical_candidate_contract_version = models.PositiveSmallIntegerField(null=True, blank=True)
    physical_candidate_coverage_from = models.PositiveBigIntegerField(null=True, blank=True)
    physical_candidate_coverage_from_sequence = models.PositiveIntegerField(null=True, blank=True)
    physical_candidate_coverage_through = models.PositiveBigIntegerField(null=True, blank=True)
    physical_candidate_coverage_through_sequence = models.PositiveIntegerField(null=True, blank=True)
    staff_room_offer_response_seconds = models.PositiveBigIntegerField(
        default=DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS,
    )
    staff_room_count = models.PositiveSmallIntegerField(default=0)
    staff_room_time_sharing_enabled = models.BooleanField(default=False)
    meal_slot_capacity = models.PositiveSmallIntegerField(
        choices=[(value, str(value)) for value in MEAL_SLOT_CAPACITY_VALUES],
        default=DEFAULT_MEAL_SLOT_CAPACITY,
    )
    meal_preparation_seconds = models.PositiveSmallIntegerField(
        default=DEFAULT_MEAL_PREPARATION_SECONDS,
    )
    meal_eating_seconds = models.PositiveSmallIntegerField(default=0)
    guest_room_cleaning_seconds = models.PositiveSmallIntegerField(
        choices=[(value, str(value)) for value in GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS],
        default=DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
    )
    reception_service_capacity = models.PositiveSmallIntegerField(default=DEFAULT_RECEPTION_SERVICE_CAPACITY)
    reception_service_seconds = models.PositiveSmallIntegerField(default=300)
    reception_wait_min_seconds = models.PositiveSmallIntegerField(default=60)
    reception_wait_max_seconds = models.PositiveSmallIntegerField(default=900)
    provider = models.CharField(
        max_length=16,
        choices=[(code.value, definition.label) for code, definition in DECISION_PROVIDER_CATALOG.items()],
        default=DEFAULT_DECISION_PROVIDER.value,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(creation_idempotency_key__isnull=True,
                             creation_payload_hash__isnull=True)
                           | Q(creation_idempotency_key__isnull=False,
                               creation_payload_hash__isnull=False)),
                name="run_creation_idempotency_pair",
            ),
            models.CheckConstraint(
                condition=Q(provider_attempt_contract_version__isnull=True)
                | Q(provider_attempt_contract_version__in=(1, 2)),
                name="run_provider_attempt_version_valid",
            ),
            models.CheckConstraint(
                condition=(Q(scenario="capacity_study", guest_count__in=(60, 80))
                           | (~Q(scenario="capacity_study") & Q(guest_count__isnull=True))),
                name="run_capacity_guest_count_consistent",
            ),
            models.CheckConstraint(condition=Q(reception_service_capacity__gte=1),
                                   name="run_reception_capacity_positive"),
            models.CheckConstraint(condition=Q(reception_service_seconds__gt=0),
                                   name="run_reception_duration_positive"),
            models.CheckConstraint(condition=Q(reception_wait_min_seconds__gt=0),
                                   name="run_reception_wait_min_positive"),
            models.CheckConstraint(condition=Q(reception_wait_max_seconds__gt=F("reception_wait_min_seconds")),
                                   name="run_reception_wait_range_order"),
            models.CheckConstraint(condition=Q(staff_room_offer_response_seconds__gt=0),
                                   name="run_staff_room_offer_response_positive"),
            models.CheckConstraint(condition=(Q(scenario="ratio_staffed_hotel")
                                              | Q(staff_room_count__in=[0, 6])),
                                   name="run_staff_room_count_supported"),
            models.CheckConstraint(
                condition=(Q(staff_room_time_sharing_enabled=False)
                           | Q(staff_room_count=6,
                              scenario__in=["management_coverage_control",
                                            "management_coverage_experimental"])),
                name="run_time_sharing_requires_staff_rooms",
            ),
            models.CheckConstraint(
                condition=(
                    Q(history_contract_version__isnull=True,
                      history_coverage_from__isnull=True,
                      history_coverage_through__isnull=True,
                      history_coverage_through_sequence__isnull=True)
                    | Q(history_contract_version=1,
                        history_coverage_from__isnull=False,
                        history_coverage_through__isnull=False,
                        history_coverage_through_sequence__isnull=False,
                        history_coverage_through__gte=F("history_coverage_from"))
                ),
                name="run_history_coverage_fields_consistent",
            ),
            models.CheckConstraint(
                condition=(
                    Q(physical_candidate_contract_version__isnull=True,
                      physical_candidate_coverage_from__isnull=True,
                      physical_candidate_coverage_from_sequence__isnull=True,
                      physical_candidate_coverage_through__isnull=True,
                      physical_candidate_coverage_through_sequence__isnull=True)
                    | Q(physical_candidate_contract_version__in=(1, 2),
                        physical_candidate_coverage_from__isnull=False,
                        physical_candidate_coverage_from_sequence__isnull=False,
                        physical_candidate_coverage_through__isnull=False,
                        physical_candidate_coverage_through_sequence__isnull=False,
                        physical_candidate_coverage_through__gte=F("physical_candidate_coverage_from"))
                ),
                name="run_phys_candidate_coverage_consistent",
            ),
        ]


class RunRuntimeLease(models.Model):
    run = models.OneToOneField(Run, on_delete=models.CASCADE, related_name="runtime_lease")
    owner_id = models.UUIDField(null=True, blank=True)
    fencing_generation = models.PositiveBigIntegerField(default=0)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)


class RunCommand(models.Model):
    class Kind(models.TextChoices):
        ADVANCE = "advance", "Advance one meaningful boundary"
        RESOLVE = "resolve", "Resolve frozen decisions"
        PAUSE = "pause", "Pause run"
        RESUME = "resume", "Resume run"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        COMPLETE = "complete", "Complete"
        FAILED = "failed", "Failed"

    command_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="commands")
    sequence = models.PositiveBigIntegerField()
    idempotency_key = models.CharField(max_length=128)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    payload = models.JSONField(default=dict)
    payload_hash = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    source_revision = models.PositiveIntegerField(null=True, blank=True)
    owner_generation = models.PositiveBigIntegerField(null=True, blank=True)
    result = models.JSONField(null=True, blank=True)
    error_code = models.CharField(max_length=64, blank=True, default="")
    submitted_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("run", "sequence"), name="uniq_run_command_sequence"),
            models.UniqueConstraint(fields=("run", "idempotency_key"), name="uniq_run_command_key"),
        ]


class V3GuestRoomAssignment(models.Model):
    """Durable v3 guest room assignment, separate from current location."""

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="v3_guest_room_assignments")
    person = models.OneToOneField("Person", on_delete=models.CASCADE, related_name="v3_room_assignment")
    room = models.ForeignKey("Location", on_delete=models.PROTECT, related_name="v3_guest_assignments")
    assigned_at = models.PositiveBigIntegerField()
    do_not_disturb = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("run", "room"), name="v3_guest_room_single_assignment"),
            models.CheckConstraint(condition=Q(assigned_at__gte=0), name="v3_guest_room_assignment_time_valid"),
        ]


class V3ScheduledGuestArrival(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending arrival"
        ARRIVED = "arrived", "Arrived"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="v3_scheduled_guest_arrivals")
    person = models.OneToOneField(
        "Person", on_delete=models.PROTECT, null=True, blank=True,
        related_name="v3_scheduled_arrival",
    )
    guest_code = models.CharField(max_length=80)
    arrival_order = models.PositiveBigIntegerField()
    due_at = models.PositiveBigIntegerField()
    next_checkin_prompt_at = models.PositiveBigIntegerField(null=True, blank=True)
    profile = models.JSONField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    arrived_at = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("run", "guest_code"), name="v3_scheduled_guest_code_unique"),
            models.UniqueConstraint(fields=("run", "arrival_order"), name="v3_scheduled_guest_order_unique"),
            models.CheckConstraint(
                condition=(Q(status="pending", person__isnull=True, arrived_at__isnull=True)
                           | Q(status="arrived", person__isnull=False, arrived_at=F("due_at"))),
                name="v3_scheduled_guest_arrival_status_valid",
            ),
        ]


class V3GuestCheckIn(models.Model):
    class Status(models.TextChoices):
        WAITING = "waiting", "Waiting for reception"
        SERVICING = "servicing", "Being checked in"
        PAUSED = "paused", "Check-in paused"
        TRAVELLING = "travelling", "Travelling to the room"
        COMPLETE = "complete", "Checked in"
        EXPIRED = "expired", "Request expired"

    class ServiceCommitment(models.TextChoices):
        SHIFT_DUTY = "shift_duty", "Scheduled shift duty"
        VOLUNTARY = "voluntary", "Voluntary help"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="v3_guest_checkins")
    guest = models.ForeignKey("Person", on_delete=models.PROTECT, related_name="v3_guest_checkins")
    request_order = models.PositiveBigIntegerField()
    requested_at = models.PositiveBigIntegerField()
    patience_deadline = models.PositiveBigIntegerField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.WAITING)
    receptionist = models.ForeignKey(
        "Person", on_delete=models.PROTECT, null=True, blank=True,
        related_name="v3_owned_checkins",
    )
    service_commitment = models.CharField(
        max_length=16, choices=ServiceCommitment.choices,
        default=ServiceCommitment.SHIFT_DUTY,
    )
    reserved_room = models.ForeignKey(
        "Location", on_delete=models.PROTECT, null=True, blank=True,
        related_name="v3_checkin_reservations",
    )
    service_started_at = models.PositiveBigIntegerField(null=True, blank=True)
    service_due_at = models.PositiveBigIntegerField(null=True, blank=True)
    remaining_service_seconds = models.PositiveIntegerField(default=300)
    travel_due_at = models.PositiveBigIntegerField(null=True, blank=True)
    completed_at = models.PositiveBigIntegerField(null=True, blank=True)
    closed_at = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("run", "request_order"), name="v3_checkin_order_unique"),
            models.CheckConstraint(condition=Q(patience_deadline__gt=F("requested_at")),
                                   name="v3_checkin_patience_after_request"),
            models.CheckConstraint(
                condition=(
                    Q(status="waiting", receptionist__isnull=True, reserved_room__isnull=True,
                      service_started_at__isnull=True, service_due_at__isnull=True,
                      travel_due_at__isnull=True, completed_at__isnull=True, closed_at__isnull=True)
                    | Q(status="servicing", receptionist__isnull=False, reserved_room__isnull=False,
                        service_started_at__isnull=False, service_due_at__isnull=False,
                        travel_due_at__isnull=True, completed_at__isnull=True, closed_at__isnull=True)
                    | Q(status="paused", receptionist__isnull=True, reserved_room__isnull=False,
                        service_started_at__isnull=False, service_due_at__isnull=True,
                        remaining_service_seconds__gte=0, travel_due_at__isnull=True,
                        completed_at__isnull=True, closed_at__isnull=True)
                    | Q(status="travelling", receptionist__isnull=True, reserved_room__isnull=False,
                        service_started_at__isnull=False, service_due_at__isnull=True,
                        travel_due_at__isnull=False, completed_at__isnull=True, closed_at__isnull=True)
                    | Q(status="complete", receptionist__isnull=True, reserved_room__isnull=False,
                        service_started_at__isnull=False, service_due_at__isnull=True,
                        travel_due_at__isnull=True, completed_at__isnull=False, closed_at__isnull=True)
                    | Q(status="expired", receptionist__isnull=True, reserved_room__isnull=True,
                        service_started_at__isnull=True, service_due_at__isnull=True,
                        travel_due_at__isnull=True, completed_at__isnull=True, closed_at__isnull=False)
                ),
                name="v3_checkin_times_match_status",
            ),
        ]


class V3GuestMealScheduleQuestion(models.Model):
    """One co-present request for a receptionist to share the saved meal schedule."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending response"
        ANSWERED = "answered", "Answered"
        DECLINED = "declined", "Declined"
        UNAVAILABLE = "unavailable", "Recipient unavailable"

    run = models.ForeignKey(Run, on_delete=models.CASCADE,
                            related_name="v3_guest_meal_schedule_questions")
    guest = models.ForeignKey("Person", on_delete=models.PROTECT,
                              related_name="v3_meal_schedule_questions_asked")
    receptionist = models.ForeignKey("Person", on_delete=models.PROTECT,
                                     related_name="v3_meal_schedule_questions_received")
    source_evidence = models.ForeignKey("Evidence", on_delete=models.PROTECT,
                                        related_name="v3_schedule_questions")
    ask_choice = models.OneToOneField("V3ChoiceRequest", on_delete=models.PROTECT,
                                      related_name="meal_schedule_question_asked")
    request_event = models.OneToOneField("WorldEvent", on_delete=models.PROTECT,
                                         related_name="v3_meal_schedule_question_requested")
    response_choice = models.OneToOneField(
        "V3ChoiceRequest", on_delete=models.PROTECT, null=True, blank=True,
        related_name="meal_schedule_question_response",
    )
    response_event = models.OneToOneField(
        "WorldEvent", on_delete=models.PROTECT, null=True, blank=True,
        related_name="v3_meal_schedule_question_answered",
    )
    requested_at = models.PositiveBigIntegerField()
    resolved_at = models.PositiveBigIntegerField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(status="pending", resolved_at__isnull=True,
                             response_event__isnull=True)
                           | Q(status="answered", resolved_at__isnull=False,
                               response_choice__isnull=False, response_event__isnull=False)
                           | Q(status="declined", resolved_at__isnull=False,
                               response_choice__isnull=False, response_event__isnull=True)
                           | Q(status="unavailable", resolved_at__isnull=False,
                               response_event__isnull=True)),
                name="v3_guest_schedule_question_status_fields_match",
            ),
        ]


class V3GuestCheckInDeferral(models.Model):
    """A Receptionist declined one waiting guest request and is not re-prompted for it."""

    checkin = models.ForeignKey(
        V3GuestCheckIn, on_delete=models.CASCADE, related_name="receptionist_deferrals",
    )
    receptionist = models.ForeignKey(
        "Person", on_delete=models.PROTECT, related_name="v3_declined_checkins",
    )
    choice = models.OneToOneField(
        "V3ChoiceRequest", on_delete=models.PROTECT, related_name="reception_checkin_deferral",
    )
    deferred_at = models.PositiveBigIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("checkin", "receptionist"), name="v3_checkin_receptionist_once",
        )]
        indexes = [models.Index(fields=("receptionist", "deferred_at"),
                                name="v3_checkin_defer_staff_idx")]


class V3RestaurantOrder(models.Model):
    class Status(models.TextChoices):
        TRAVELLING = "travelling", "Travelling to the restaurant"
        RETURNING = "returning", "Returning to the assigned room"
        WAIT_CHOICE = "wait_choice", "Choosing whether to wait for a table"
        WAITING = "waiting", "Waiting for a table"
        SEATED = "seated", "Seated"
        PREPARING = "preparing", "Preparing"
        READY = "ready", "Ready"
        EATING = "eating", "Eating"
        SERVED = "served", "Served"
        LEFT = "left", "Left before preparation"
        BURNED = "burned", "Burned"
        DISCARDED = "discarded", "Finished meal left unclaimed"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="v3_restaurant_orders")
    choice_request = models.ForeignKey(
        "V3ChoiceRequest", on_delete=models.PROTECT, null=True, blank=True,
        related_name="restaurant_orders",
    )
    accepted_work_choice = models.ForeignKey(
        "V3ChoiceRequest", on_delete=models.PROTECT, null=True, blank=True,
        related_name="accepted_restaurant_work_orders",
    )
    accepted_work_commitment = models.CharField(max_length=16, blank=True, default="")
    wait_choice_request = models.ForeignKey(
        "V3ChoiceRequest", on_delete=models.PROTECT, null=True, blank=True,
        related_name="restaurant_wait_orders",
    )
    seated_wait_choice_request = models.ForeignKey(
        "V3ChoiceRequest", on_delete=models.PROTECT, null=True, blank=True,
        related_name="restaurant_seated_wait_orders",
    )
    consumption_choice_request = models.ForeignKey(
        "V3ChoiceRequest", on_delete=models.PROTECT, null=True, blank=True,
        related_name="restaurant_consumption_orders",
    )
    person = models.ForeignKey("Person", on_delete=models.PROTECT, related_name="v3_restaurant_orders")
    return_location = models.ForeignKey(
        "Location", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="v3_restaurant_return_orders",
    )
    arrival_order = models.PositiveBigIntegerField()
    arrived_at = models.PositiveBigIntegerField()
    seated_at = models.PositiveBigIntegerField(null=True, blank=True)
    seated_wait_review_at = models.PositiveBigIntegerField(null=True, blank=True)
    arrival_due_at = models.PositiveBigIntegerField(null=True, blank=True)
    travel_route = models.JSONField(default=list)
    patience_deadline = models.PositiveBigIntegerField()
    meal_choice = models.CharField(max_length=32, blank=True, default="")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.WAITING)
    table = models.ForeignKey("RestaurantTable", on_delete=models.PROTECT, null=True, blank=True,
                              related_name="v3_orders")
    cook = models.ForeignKey("Person", on_delete=models.PROTECT, null=True, blank=True,
                             related_name="v3_cooking_orders")
    ordered_at = models.PositiveBigIntegerField(null=True, blank=True)
    preparation_due_at = models.PositiveBigIntegerField(null=True, blank=True)
    eating_due_at = models.PositiveBigIntegerField(null=True, blank=True)
    meal_outcome = models.CharField(max_length=16, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("run", "arrival_order"), name="v3_restaurant_arrival_order_unique"),
            models.CheckConstraint(condition=Q(patience_deadline__gte=F("arrived_at")),
                                   name="v3_restaurant_patience_after_arrival"),
            models.CheckConstraint(
                condition=(Q(status="preparing", preparation_due_at__isnull=False, ordered_at__isnull=False)
                           | Q(status__in=["travelling", "returning", "wait_choice", "waiting", "seated", "ready", "eating", "served", "left", "burned", "discarded"])),
                name="v3_restaurant_preparation_due_matches_status",
            ),
            models.CheckConstraint(
                condition=(Q(status__in=["travelling", "returning"], arrival_due_at__isnull=False)
                           | Q(status__in=["wait_choice", "waiting", "seated", "preparing", "ready", "eating", "served", "left", "burned", "discarded"],
                               arrival_due_at__isnull=True)),
                name="v3_restaurant_arrival_due_matches_status",
            ),
            models.CheckConstraint(
                condition=(Q(status="eating", eating_due_at__isnull=False)
                           | Q(status__in=["travelling", "returning", "wait_choice", "waiting", "seated", "preparing", "ready", "served", "left", "burned", "discarded"],
                               eating_due_at__isnull=True)),
                name="v3_restaurant_eating_due_matches_status",
            ),
            models.CheckConstraint(
                condition=(Q(seated_wait_review_at__isnull=True)
                           | Q(status__in=["seated", "preparing"],
                               seated_at__isnull=False,
                               seated_wait_review_at__gt=F("seated_at"))),
                name="v3_restaurant_seated_review_matches_status",
            ),
            models.CheckConstraint(
                condition=(Q(accepted_work_choice__isnull=True, accepted_work_commitment="")
                           | Q(accepted_work_choice__isnull=False,
                               accepted_work_commitment__in=["shift_duty", "voluntary"])),
                name="v3_restaurant_work_acceptance_pair",
            ),
        ]


class V3CookReturnJourney(models.Model):
    """A cook's accepted travel back to the kitchen before meal preparation."""

    class Status(models.TextChoices):
        TRAVELLING = "travelling", "Returning to the kitchen"
        COMPLETE = "complete", "Arrived and started preparation"
        UNAVAILABLE = "unavailable", "Could not start preparation"

    run = models.ForeignKey(Run, on_delete=models.CASCADE,
                            related_name="v3_cook_return_journeys")
    order = models.ForeignKey(V3RestaurantOrder, on_delete=models.PROTECT,
                              related_name="cook_return_journeys")
    cook = models.ForeignKey("Person", on_delete=models.PROTECT,
                             related_name="v3_cook_return_journeys")
    active_cook = models.OneToOneField(
        "Person", null=True, blank=True, on_delete=models.PROTECT,
        related_name="active_v3_cook_return_journey",
    )
    active_order = models.OneToOneField(
        V3RestaurantOrder, null=True, blank=True, on_delete=models.PROTECT,
        related_name="active_cook_return_journey",
    )
    choice = models.OneToOneField("V3ChoiceRequest", on_delete=models.PROTECT,
                                  related_name="cook_return_journey")
    commitment = models.CharField(
        max_length=16,
        choices=[(item.value, item.value) for item in StaffWorkCommitmentName],
    )
    status = models.CharField(max_length=16, choices=Status.choices)
    route = models.JSONField(default=list)
    started_at = models.PositiveBigIntegerField()
    arrival_due_at = models.PositiveBigIntegerField(null=True, blank=True)
    terminal_at = models.PositiveBigIntegerField(null=True, blank=True)
    failure_code = models.CharField(max_length=48, blank=True, default="")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(status="travelling", active_cook=F("cook"),
                             active_order=F("order"), arrival_due_at__isnull=False,
                             terminal_at__isnull=True, failure_code="")
                           | Q(status="complete", active_cook__isnull=True,
                              active_order__isnull=True, arrival_due_at__isnull=True,
                              terminal_at__isnull=False, failure_code="")
                           | Q(status="unavailable", active_cook__isnull=True,
                              active_order__isnull=True, arrival_due_at__isnull=True,
                              terminal_at__isnull=False, failure_code__gt="")),
                name="v3_cook_return_status_has_deadline",
            ),
            models.CheckConstraint(
                condition=Q(arrival_due_at__isnull=True) | Q(arrival_due_at__gt=F("started_at")),
                name="v3_cook_return_arrival_after_start",
            ),
            models.CheckConstraint(
                condition=Q(terminal_at__isnull=True) | Q(terminal_at__gte=F("started_at")),
                name="v3_cook_return_terminal_after_start",
            ),
        ]
        indexes = [models.Index(fields=("run", "status", "arrival_due_at"),
                                name="v3_cook_return_due_idx")]


class V3ReceptionistReturnJourney(models.Model):
    """A receptionist's accepted travel to the lobby for a waiting guest."""

    class Status(models.TextChoices):
        TRAVELLING = "travelling", "Travelling to reception"
        COMPLETE = "complete", "Arrived and started service"
        UNAVAILABLE = "unavailable", "Could not start service"

    run = models.ForeignKey(Run, on_delete=models.CASCADE,
                            related_name="v3_receptionist_return_journeys")
    checkin = models.ForeignKey(V3GuestCheckIn, on_delete=models.PROTECT,
                                related_name="receptionist_return_journeys")
    receptionist = models.ForeignKey("Person", on_delete=models.PROTECT,
                                     related_name="v3_receptionist_return_journeys")
    active_receptionist = models.OneToOneField(
        "Person", null=True, blank=True, on_delete=models.PROTECT,
        related_name="active_v3_receptionist_return_journey",
    )
    active_checkin = models.OneToOneField(
        V3GuestCheckIn, null=True, blank=True, on_delete=models.PROTECT,
        related_name="active_receptionist_return_journey",
    )
    choice = models.OneToOneField("V3ChoiceRequest", on_delete=models.PROTECT,
                                  related_name="receptionist_return_journey")
    commitment = models.CharField(max_length=16, choices=[
        ("shift_duty", "shift_duty"), ("voluntary", "voluntary"),
    ])
    status = models.CharField(max_length=16, choices=Status.choices)
    route = models.JSONField(default=list)
    started_at = models.PositiveBigIntegerField()
    arrival_due_at = models.PositiveBigIntegerField(null=True, blank=True)
    terminal_at = models.PositiveBigIntegerField(null=True, blank=True)
    failure_code = models.CharField(max_length=48, blank=True, default="")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(status="travelling", active_receptionist=F("receptionist"),
                             active_checkin=F("checkin"), arrival_due_at__isnull=False,
                             terminal_at__isnull=True, failure_code="")
                           | Q(status="complete", active_receptionist__isnull=True,
                              active_checkin__isnull=True, arrival_due_at__isnull=True,
                              terminal_at__isnull=False, failure_code="")
                           | Q(status="unavailable", active_receptionist__isnull=True,
                              active_checkin__isnull=True, arrival_due_at__isnull=True,
                              terminal_at__isnull=False, failure_code__gt="")),
                name="v3_reception_return_state_valid",
            ),
            models.CheckConstraint(
                condition=Q(arrival_due_at__isnull=True) | Q(arrival_due_at__gt=F("started_at")),
                name="v3_reception_return_arrival_after_start",
            ),
            models.CheckConstraint(
                condition=Q(terminal_at__isnull=True) | Q(terminal_at__gte=F("started_at")),
                name="v3_reception_return_terminal_after_start",
            ),
        ]
        indexes = [models.Index(fields=("run", "status", "arrival_due_at"),
                                name="v3_recept_return_due_idx")]


class V3MealServiceWait(models.Model):
    """A person's chosen travel and wait for a known next meal opening."""

    class Status(models.TextChoices):
        TRAVELLING = "travelling", "Travelling to meal service"
        WAITING = "waiting", "Waiting for meal service to open"
        COMPLETE = "complete", "Meal service opened"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="v3_meal_service_waits")
    person = models.ForeignKey("Person", on_delete=models.PROTECT, related_name="v3_meal_service_waits")
    choice_request = models.ForeignKey(
        "V3ChoiceRequest", on_delete=models.PROTECT, related_name="meal_service_waits",
    )
    origin_location = models.ForeignKey(
        "Location", on_delete=models.PROTECT, related_name="v3_meal_wait_origins",
    )
    travel_route = models.JSONField(default=list)
    started_at = models.PositiveBigIntegerField()
    arrival_due_at = models.PositiveBigIntegerField()
    service_open_due_at = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices)
    completed_at = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(service_open_due_at__gt=F("started_at")),
                name="v3_meal_wait_open_after_start",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="travelling", completed_at__isnull=True)
                    | Q(status="waiting", completed_at__isnull=True)
                    | (Q(status="complete")
                       & Q(completed_at__gte=F("service_open_due_at"))
                       & Q(completed_at__gte=F("arrival_due_at")))
                ),
                name="v3_meal_wait_completion_matches_status",
            ),
        ]


class V3CookWorkDeferral(models.Model):
    """A cook declined one seated order and is not prompted for it again."""

    order = models.ForeignKey(
        V3RestaurantOrder, on_delete=models.CASCADE, related_name="cook_deferrals",
    )
    cook = models.ForeignKey(
        "Person", on_delete=models.PROTECT, related_name="v3_declined_cook_orders",
    )
    choice = models.OneToOneField(
        "V3ChoiceRequest", on_delete=models.PROTECT, related_name="cook_work_deferral",
    )
    deferred_at = models.PositiveBigIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("order", "cook"), name="v3_cook_order_deferred_once",
        )]


class V3ChoiceRequest(models.Model):
    class Status(models.TextChoices):
        FROZEN = "frozen", "Frozen"
        ANSWERED = "answered", "Answered"
        APPLIED = "applied", "Applied"
        STALE = "stale", "Stale"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="v3_choices")
    person = models.ForeignKey("Person", on_delete=models.PROTECT, related_name="v3_choices")
    request_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    source_revision = models.PositiveIntegerField()
    packet = models.JSONField()
    presentation = models.JSONField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.FROZEN)
    answer = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("run", "person", "source_revision"),
                                    name="v3_one_choice_person_revision"),
        ]


class V3StaffWorkOffer(models.Model):
    class Status(models.TextChoices):
        PENDING = StaffWorkOfferStatusName.PENDING.value, "Pending response"
        ACCEPTED = StaffWorkOfferStatusName.ACCEPTED.value, "Accepted"
        DECLINED = StaffWorkOfferStatusName.DECLINED.value, "Declined"
        UNAVAILABLE = StaffWorkOfferStatusName.UNAVAILABLE.value, "Unavailable"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="v3_staff_work_offers")
    code = models.CharField(max_length=140)
    task_code = models.CharField(max_length=40,
                                 choices=[(item.value, item.value) for item in StaffWorkName])
    task_id = models.CharField(max_length=120)
    communicated_facts = models.JSONField()
    offered_by = models.ForeignKey("Person", on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="sent_v3_staff_work_offers")
    offered_to = models.ForeignKey("Person", on_delete=models.PROTECT,
                                   related_name="received_v3_staff_work_offers")
    created_at = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices,
                              default=Status.PENDING)
    commitment = models.CharField(
        max_length=16,
        choices=[(item.value, item.value) for item in StaffWorkCommitmentName],
        null=True, blank=True,
    )
    manager_choice = models.OneToOneField(
        V3ChoiceRequest, on_delete=models.PROTECT, null=True, blank=True,
        related_name="created_work_offers",
    )
    response_choice = models.OneToOneField(
        V3ChoiceRequest, on_delete=models.PROTECT, null=True, blank=True,
        related_name="responded_work_offers",
    )
    offer_event = models.ForeignKey(
        "WorldEvent", on_delete=models.PROTECT, null=True, blank=True,
        related_name="v3_staff_work_offers_created",
    )
    response_event = models.ForeignKey(
        "WorldEvent", on_delete=models.PROTECT, null=True, blank=True,
        related_name="v3_staff_work_offers_responded",
    )
    resolved_at = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("run", "code"),
                                    name="unique_v3_run_staff_work_offer_code"),
            models.UniqueConstraint(fields=("run", "task_code", "task_id", "offered_to"),
                                    name="unique_v3_task_recipient_offer"),
            models.CheckConstraint(
                condition=(Q(status=StaffWorkOfferStatusName.PENDING.value,
                             response_event__isnull=True,
                             resolved_at__isnull=True, commitment__isnull=True)
                           | Q(status=StaffWorkOfferStatusName.ACCEPTED.value,
                               response_choice__isnull=False, response_event__isnull=False,
                               resolved_at__isnull=False, commitment__isnull=False)
                           | Q(status__in=[StaffWorkOfferStatusName.DECLINED.value,
                                          StaffWorkOfferStatusName.UNAVAILABLE.value],
                               response_choice__isnull=False, response_event__isnull=False,
                               resolved_at__isnull=False, commitment__isnull=True)),
                name="v3_staff_work_offer_fields_match_status",
            ),
        ]


class V3PersonBelief(models.Model):
    """Owner-private narrator claim, distinct from world evidence."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUPERSEDED = "superseded", "Superseded"
        RETRACTED = "retracted", "Retracted"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="v3_person_beliefs")
    owner = models.ForeignKey("Person", on_delete=models.PROTECT, related_name="v3_beliefs")
    origin_choice = models.ForeignKey(V3ChoiceRequest, on_delete=models.PROTECT,
                                      related_name="generated_beliefs")
    origin_submission = models.ForeignKey("ProviderSubmission", on_delete=models.PROTECT,
                                          related_name="generated_beliefs")
    ordinal = models.PositiveSmallIntegerField()
    claim = models.CharField(max_length=600)
    uncertainty = models.DecimalField(max_digits=19, decimal_places=18)
    source_ids = models.JSONField(default=list)
    source_input_digest = models.CharField(max_length=64)
    model_code = models.CharField(max_length=64)
    prompt_version = models.CharField(max_length=64)
    simulation_time = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    revision_of = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="revisions")

    def clean(self):
        errors = {}
        choice = self.origin_choice if self.origin_choice_id else None
        if choice is not None:
            if self.run_id != choice.run_id:
                errors["run"] = "must match the originating choice's Run"
            if self.owner_id != choice.person_id:
                errors["owner"] = "must match the person who owns the originating choice"

            presentation = choice.presentation or {}
            saved_input = presentation.get("input")
            references = saved_input.get("source_references", []) if isinstance(saved_input, dict) else []
            valid_source_ids = {
                item.get("id") for item in references
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            }
            if (not isinstance(self.source_ids, list) or not self.source_ids
                    or len(self.source_ids) > 4
                    or any(not isinstance(item, str) or not item for item in self.source_ids)
                    or len(self.source_ids) != len(set(self.source_ids))
                    or not set(self.source_ids) <= valid_source_ids):
                errors["source_ids"] = "must uniquely reference this choice's saved narrator input"
            if isinstance(saved_input, dict):
                digest = hashlib.sha256(json.dumps(
                    saved_input, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                ).encode("utf-8")).hexdigest()
                if self.source_input_digest != digest:
                    errors["source_input_digest"] = "must match the exact saved narrator input"
            else:
                errors["source_input_digest"] = "requires the originating choice's saved narrator input"

        submission = self.origin_submission if self.origin_submission_id else None
        if submission is not None:
            invocation = submission.invocation
            if (choice is None or invocation.v3_choice_request_id != choice.pk
                    or invocation.run_id != self.run_id
                    or submission.task != ProviderSubmission.Task.PERSON_PRESENTATION
                    or submission.status != ProviderSubmission.Status.ANSWERED):
                errors["origin_submission"] = "must be the answered presentation submission for this choice"

        if self.revision_of_id:
            prior = self.revision_of
            if prior.pk == self.pk:
                errors["revision_of"] = "cannot refer to itself"
            elif prior.run_id != self.run_id or prior.owner_id != self.owner_id:
                errors["revision_of"] = "must belong to the same Run and person"
            elif prior.status != self.Status.ACTIVE:
                errors["revision_of"] = "must refer to an active belief"

        if not re.fullmatch(r"[0-9a-f]{64}", self.source_input_digest or ""):
            errors["source_input_digest"] = "must be a lowercase SHA-256 digest"
        if (self.uncertainty is not None
                and not Decimal("0") <= self.uncertainty <= Decimal("1")):
            errors["uncertainty"] = "must be between zero and one"
        if errors:
            raise ValidationError(errors)

    class Meta:
        db_table = "world_v3_owner_belief_memory"
        constraints = [
            models.UniqueConstraint(fields=("origin_choice", "ordinal"),
                                    name="v3_belief_choice_ordinal_unique"),
            models.CheckConstraint(condition=Q(uncertainty__gte=0, uncertainty__lte=1),
                                   name="v3_belief_uncertainty_range"),
            models.CheckConstraint(condition=Q(ordinal__gte=1, ordinal__lte=2),
                                   name="v3_belief_ordinal_bounded"),
        ]
        indexes = [models.Index(fields=("run", "owner", "status", "simulation_time"),
                                name="v3_belief_owner_status_idx")]


class V3HousekeepingObligation(models.Model):
    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        CLAIMED = "claimed", "Claimed"
        CLEANING = "cleaning", "Cleaning"
        PAUSED = "paused", "Paused"
        COMPLETED = "completed", "Completed"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="v3_housekeeping_obligations")
    room = models.ForeignKey("Location", on_delete=models.PROTECT,
                             related_name="v3_housekeeping_obligations")
    due_at = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.AVAILABLE)
    owner = models.ForeignKey("Person", on_delete=models.PROTECT, null=True, blank=True,
                              related_name="v3_housekeeping_obligations")
    claimed_at = models.PositiveBigIntegerField(null=True, blank=True)
    completed_at = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("run", "room", "due_at"),
                                    name="v3_housekeeping_room_due_unique"),
        ]


class V3HousekeepingVisit(models.Model):
    class Status(models.TextChoices):
        TRAVELLING = "travelling", "Travelling to room"
        ACCESS_PENDING = "access_pending", "Waiting for occupant consent"
        ENTRY_PERMISSION_PENDING = "entry_permission_pending", "Waiting for in-room permission"
        CLEANING = "cleaning", "Cleaning"
        EXITING = "exiting", "Leaving after a guest stop request"
        DND_EXITING = "dnd_exiting", "Leaving after Do Not Disturb was enabled"
        COMPLETED = "completed", "Completed"
        REFUSED = "refused", "Refused"
        EXPIRED = "expired", "Consent expired"
        DND_BLOCKED = "dnd_blocked", "Do not disturb"
        STOPPED = "stopped", "Stopped by guest"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="v3_housekeeping_visits")
    obligation = models.ForeignKey(V3HousekeepingObligation, on_delete=models.PROTECT,
                                   related_name="visits")
    housekeeper = models.ForeignKey("Person", on_delete=models.PROTECT,
                                    related_name="v3_housekeeping_visits")
    route = models.JSONField(default=list)
    started_at = models.PositiveBigIntegerField()
    arrived_at = models.PositiveBigIntegerField()
    access_deadline_at = models.PositiveBigIntegerField(null=True, blank=True)
    entry_response_deadline_at = models.PositiveBigIntegerField(null=True, blank=True)
    cleaning_started_at = models.PositiveBigIntegerField(null=True, blank=True)
    cleaning_due_at = models.PositiveBigIntegerField(null=True, blank=True)
    exit_due_at = models.PositiveBigIntegerField(null=True, blank=True)
    completed_at = models.PositiveBigIntegerField(null=True, blank=True)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.TRAVELLING)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(arrived_at__gte=F("started_at")),
                                   name="v3_housekeeping_visit_arrival_after_start"),
            models.CheckConstraint(
                condition=(Q(status__in=("exiting", "dnd_exiting"), exit_due_at__isnull=False)
                           | (~Q(status__in=("exiting", "dnd_exiting"))
                              & Q(exit_due_at__isnull=True))),
                name="v3_housekeeping_exit_deadline_matches_status",
            ),
            models.CheckConstraint(
                condition=(Q(status="entry_permission_pending",
                             entry_response_deadline_at__isnull=False)
                           | (~Q(status="entry_permission_pending")
                              & Q(entry_response_deadline_at__isnull=True))),
                name="v3_housekeeping_entry_deadline_matches_status",
            ),
        ]


class V3HousekeepingConsent(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ALLOWED = "allowed", "Allowed"
        REFUSED = "refused", "Refused"
        IGNORED = "ignored", "Ignored"
        EXPIRED = "expired", "Expired"

    visit = models.ForeignKey(V3HousekeepingVisit, on_delete=models.CASCADE, related_name="consents")
    occupant = models.ForeignKey("Person", on_delete=models.PROTECT,
                                 related_name="v3_housekeeping_consents")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    responded_at = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("visit", "occupant"),
                                    name="v3_housekeeping_consent_occupant_unique"),
        ]


class V3HousekeepingEntryResponse(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ALLOWED = "allowed", "Allowed cleaning"
        ASKED_TO_LEAVE = "asked_to_leave", "Asked housekeeper to leave"
        EXPIRED = "expired", "Response deadline expired"
        DEPARTED = "departed", "Guest left before responding"
        CANCELLED = "cancelled", "Visit ended before responding"

    visit = models.ForeignKey(V3HousekeepingVisit, on_delete=models.CASCADE,
                              related_name="entry_responses")
    occupant = models.ForeignKey("Person", on_delete=models.PROTECT,
                                 related_name="v3_housekeeping_entry_responses")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    responded_at = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("visit", "occupant"),
                                    name="v3_housekeeping_entry_occupant_unique"),
            models.CheckConstraint(
                condition=(Q(status__in=("allowed", "asked_to_leave"),
                             responded_at__isnull=False)
                           | (Q(status__in=("pending", "expired", "departed", "cancelled"))
                              & Q(responded_at__isnull=True))),
                name="v3_housekeeping_entry_response_time_matches_status",
            ),
        ]


class Location(models.Model):
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="locations")
    code = models.CharField(max_length=80)
    name = models.CharField(max_length=120)
    floor = models.SmallIntegerField(default=0)
    x = models.DecimalField(max_digits=7, decimal_places=2)
    y = models.DecimalField(max_digits=7, decimal_places=2)
    activities = models.JSONField(default=list)
    capacities = models.JSONField(default=dict)
    access_roles = models.JSONField(default=list)
    known_to_roles = models.JSONField(default=list)
    party_code = models.CharField(max_length=80, blank=True)
    setting = models.CharField(max_length=24, choices=[(item.value, item.value) for item in SettingName],
                               default=SettingName.QUIET_PUBLIC.value)
    map_geometry = models.JSONField(default=dict)
    occupant_capacity = models.PositiveSmallIntegerField(default=1)
    sleeping_capacity = models.PositiveSmallIntegerField(null=True, blank=True)
    designated_staff_bedroom = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "code"], name="unique_run_location_code"),
            models.CheckConstraint(
                condition=Q(sleeping_capacity__isnull=True) | Q(sleeping_capacity__gt=0),
                name="location_sleeping_capacity_positive",
            ),
        ]


class RestaurantTable(models.Model):
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="restaurant_tables")
    code = models.CharField(max_length=80)
    seat_capacity = models.PositiveSmallIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "code"], name="unique_run_restaurant_table_code"),
            models.CheckConstraint(condition=Q(seat_capacity__gt=0),
                                   name="restaurant_table_seat_capacity_positive"),
        ]
        ordering = ["seat_capacity", "code"]


class RestaurantTableClaim(models.Model):
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="restaurant_table_claims")
    table = models.ForeignKey(RestaurantTable, on_delete=models.PROTECT, related_name="claims")
    cohort_code = models.CharField(max_length=120)
    active_table_code = models.CharField(max_length=80, null=True, blank=True)
    claimed_at = models.PositiveBigIntegerField()
    released_at = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "cohort_code", "table"], name="unique_run_table_cohort_claim"),
            models.UniqueConstraint(fields=["run", "active_table_code"],
                                    name="unique_active_run_restaurant_table_claim"),
            models.CheckConstraint(condition=Q(released_at__isnull=True) | Q(released_at__gte=F("claimed_at")),
                                   name="restaurant_table_claim_release_after_claim"),
            models.CheckConstraint(
                condition=(Q(released_at__isnull=True, active_table_code__isnull=False)
                           | Q(released_at__isnull=False, active_table_code__isnull=True)),
                name="restaurant_table_claim_active_code_matches_release",
            ),
        ]


class StaffRoomAllocation(models.Model):
    """A run-long personal bedroom grant for one staff member."""
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="staff_room_allocations")
    person = models.ForeignKey("Person", on_delete=models.PROTECT, related_name="room_allocations")
    room = models.ForeignKey("Location", on_delete=models.PROTECT, related_name="staff_allocations")
    allocated_at = models.PositiveBigIntegerField()
    causal_event = models.ForeignKey("WorldEvent", on_delete=models.PROTECT,
                                     related_name="staff_room_allocations")
    sleeping_place = models.ForeignKey("StaffRoomSleepingPlace", on_delete=models.PROTECT,
                                       null=True, blank=True, related_name="allocations")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "person"], name="unique_run_staff_room_owner"),
            models.UniqueConstraint(fields=["sleeping_place"], name="unique_active_staff_sleeping_place"),
        ]


class StaffRoomSleepingPlace(models.Model):
    """Stable abstract sleeping entitlement slot, not a physical bed identity."""
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="staff_sleeping_places")
    room = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="staff_sleeping_places")
    ordinal = models.PositiveSmallIntegerField()
    generation = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "room", "ordinal"],
                                    name="unique_run_staff_sleep_place_ordinal"),
            models.CheckConstraint(condition=Q(ordinal__gt=0), name="staff_sleep_place_ordinal_positive"),
        ]


class StaffRoomTimeShareRequest(models.Model):
    class Status(models.TextChoices):
        PENDING_HOLDER = "pending_holder", "Pending holder"
        PENDING_REQUESTER = "pending_requester", "Pending requester"
        APPROVED = "approved", "Approved"
        DECLINED = "declined", "Declined"
        CANCELLED = "cancelled", "Cancelled"
        EXPIRED = "expired", "Expired"
        NOT_COMPLETED = "not_completed", "Not completed"
        STALE = "stale", "Stale"
        TRANSFERRED = "transferred", "Transferred"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="staff_room_time_share_requests")
    code = models.CharField(max_length=160)
    sleeping_place = models.ForeignKey(StaffRoomSleepingPlace, on_delete=models.PROTECT,
                                       related_name="time_share_requests")
    reception_request = models.OneToOneField("ReceptionServiceRequest", on_delete=models.PROTECT,
                                             related_name="staff_room_time_share_request")
    requester = models.ForeignKey("Person", on_delete=models.PROTECT,
                                  related_name="staff_room_time_share_requests")
    holder = models.ForeignKey("Person", on_delete=models.PROTECT,
                               related_name="staff_room_time_share_holders")
    requested_at = models.PositiveBigIntegerField()
    interval_end_at = models.PositiveBigIntegerField()
    sleeping_place_generation = models.PositiveIntegerField()
    holder_allocation_event_sequence = models.PositiveBigIntegerField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING_HOLDER)
    resolved_at = models.PositiveBigIntegerField(null=True, blank=True)
    reception_response_event = models.ForeignKey("WorldEvent", on_delete=models.PROTECT,
                                                 related_name="staff_room_time_share_requests")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "code"], name="unique_run_staff_time_share_code"),
            models.CheckConstraint(condition=Q(interval_end_at__gt=F("requested_at")),
                                   name="staff_time_share_interval_positive"),
            models.CheckConstraint(
                condition=(Q(status__in=["pending_holder", "pending_requester", "approved"],
                             resolved_at__isnull=True)
                           | Q(status__in=["declined", "cancelled", "expired", "not_completed",
                                           "stale", "transferred"], resolved_at__isnull=False)),
                name="staff_time_share_resolution_matches_status",
            ),
        ]


class StaffRoomTimeShareReservation(models.Model):
    """Database-enforced single successor reservation for a logical place."""
    sleeping_place = models.OneToOneField(StaffRoomSleepingPlace, on_delete=models.CASCADE,
                                          related_name="active_reservation")
    request = models.OneToOneField(StaffRoomTimeShareRequest, on_delete=models.CASCADE,
                                   related_name="reservation")


class StaffRoomTimeShareConsent(models.Model):
    class Role(models.TextChoices):
        HOLDER = "holder", "Holder"
        REQUESTER = "requester", "Requester"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending delivery"
        DELIVERED = "delivered", "Delivered"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        EXPIRED = "expired", "Expired"
        CANCELLED = "cancelled", "Cancelled"
        STALE = "stale", "Stale"

    request = models.ForeignKey(StaffRoomTimeShareRequest, on_delete=models.CASCADE,
                                related_name="consents")
    person = models.ForeignKey("Person", on_delete=models.PROTECT, related_name="staff_time_share_consents")
    role = models.CharField(max_length=12, choices=Role.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    delivered_at = models.PositiveBigIntegerField(null=True, blank=True)
    response_deadline_at = models.PositiveBigIntegerField(null=True, blank=True)
    responded_at = models.PositiveBigIntegerField(null=True, blank=True)
    response_event = models.ForeignKey("WorldEvent", on_delete=models.PROTECT, null=True, blank=True,
                                       related_name="staff_time_share_consent_responses")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["request", "person", "role"],
                                    name="unique_staff_time_share_consent_party"),
            models.CheckConstraint(
                condition=(Q(status="pending", delivered_at__isnull=True,
                             response_deadline_at__isnull=True, responded_at__isnull=True,
                             response_event__isnull=True)
                           | Q(status="delivered", delivered_at__isnull=False,
                               response_deadline_at__gt=F("delivered_at"), responded_at__isnull=True,
                               response_event__isnull=True)
                           | Q(status__in=["accepted", "declined"], delivered_at__isnull=False,
                               response_deadline_at__gt=F("delivered_at"), responded_at__isnull=False,
                               responded_at__gte=F("delivered_at"),
                               responded_at__lt=F("response_deadline_at"),
                               response_event__isnull=False)
                           | Q(status__in=["expired", "cancelled", "stale"],
                               responded_at__isnull=True)),
                name="staff_time_share_consent_delivery_valid",
            ),
        ]


class StaffRoomTimeShareTransfer(models.Model):
    """Immutable record of the explicit permission transfer, separate from consent."""
    request = models.OneToOneField(StaffRoomTimeShareRequest, on_delete=models.PROTECT,
                                   related_name="transfer")
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="staff_room_time_share_transfers")
    sleeping_place = models.ForeignKey(StaffRoomSleepingPlace, on_delete=models.PROTECT,
                                       related_name="transfers")
    previous_holder = models.ForeignKey("Person", on_delete=models.PROTECT,
                                        related_name="staff_room_time_share_departures")
    successor = models.ForeignKey("Person", on_delete=models.PROTECT,
                                  related_name="staff_room_time_share_arrivals")
    transferred_at = models.PositiveBigIntegerField()
    source_allocation_event = models.ForeignKey("WorldEvent", on_delete=models.PROTECT,
                                                related_name="staff_room_time_share_source_transfers")
    transfer_event = models.ForeignKey("WorldEvent", on_delete=models.PROTECT,
                                       related_name="staff_room_time_share_transfers")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["transfer_event"], name="unique_staff_time_share_transfer_event"),
        ]


class StaffRoomOffer(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        UNAVAILABLE = "unavailable", "Unavailable"
        EXPIRED = "expired", "Expired"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="staff_room_offers")
    code = models.CharField(max_length=140)
    request = models.OneToOneField("ReceptionServiceRequest", on_delete=models.PROTECT,
                                   related_name="staff_room_offer")
    owner = models.ForeignKey("Person", on_delete=models.PROTECT, related_name="staff_room_offers")
    room = models.ForeignKey("Location", on_delete=models.PROTECT, related_name="staff_room_offers")
    offered_at = models.PositiveBigIntegerField()
    expires_at = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    responded_at = models.PositiveBigIntegerField(null=True, blank=True)
    causal_event = models.ForeignKey("WorldEvent", on_delete=models.PROTECT,
                                     related_name="staff_room_offers")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "code"], name="unique_run_staff_room_offer_code"),
            models.CheckConstraint(
                condition=(Q(status__in=["pending", "expired"], responded_at__isnull=True)
                           | Q(status__in=["accepted", "declined", "unavailable"],
                               responded_at__isnull=False,
                               responded_at__lt=F("expires_at"))),
                name="staff_room_offer_response_matches_status",
            ),
            models.CheckConstraint(condition=Q(expires_at__gt=F("offered_at")),
                                   name="staff_room_offer_expiry_after_offer"),
        ]


class StaffRoomCoallocationRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        NOT_APPROVED = "not_approved", "Not approved"
        NOT_COMPLETED = "not_completed", "Not completed"
        CANCELLED = "cancelled", "Cancelled"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="staff_room_coallocation_requests")
    code = models.CharField(max_length=160)
    requester = models.ForeignKey("Person", on_delete=models.PROTECT,
                                  related_name="staff_room_coallocation_requests")
    room = models.ForeignKey(Location, on_delete=models.PROTECT,
                             related_name="staff_room_coallocation_requests")
    requested_at = models.PositiveBigIntegerField()
    source_event_sequence = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    resolved_at = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "code"], name="unique_run_staff_coallocation_code"),
            models.CheckConstraint(
                condition=(Q(status="pending", resolved_at__isnull=True)
                           | Q(status__in=["approved", "not_approved", "not_completed", "cancelled"],
                               resolved_at__isnull=False)),
                name="staff_coallocation_resolution_matches_status",
            ),
        ]


class StaffRoomCoallocationRecipient(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending delivery"
        DELIVERED = "delivered", "Delivered"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        EXPIRED = "expired", "Expired"
        CANCELLED = "cancelled", "Cancelled"
        STALE = "stale", "Stale"

    request = models.ForeignKey(StaffRoomCoallocationRequest, on_delete=models.CASCADE,
                                related_name="recipients")
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="staff_room_coallocation_recipients")
    holder = models.ForeignKey("Person", on_delete=models.PROTECT,
                               related_name="staff_room_coallocation_proposals")
    allocation_event_sequence = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    delivered_at = models.PositiveBigIntegerField(null=True, blank=True)
    response_deadline_at = models.PositiveBigIntegerField(null=True, blank=True)
    responded_at = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["request", "holder"], name="unique_coallocation_request_holder"),
            models.CheckConstraint(
                condition=(Q(status="pending", delivered_at__isnull=True,
                             response_deadline_at__isnull=True, responded_at__isnull=True)
                           | Q(status="delivered", delivered_at__isnull=False,
                               response_deadline_at__gt=F("delivered_at"), responded_at__isnull=True)
                           | Q(status__in=["accepted", "declined"], delivered_at__isnull=False,
                               response_deadline_at__gt=F("delivered_at"),
                               responded_at__isnull=False, responded_at__gte=F("delivered_at"),
                               responded_at__lt=F("response_deadline_at"))
                           | Q(status__in=["expired", "cancelled", "stale"],
                               responded_at__isnull=True)),
                name="coallocation_recipient_delivery_status_valid",
            ),
        ]


class StaffRoomCoallocationUpdate(models.Model):
    """A private owner-scoped status projection awaiting a natural decision packet."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        NOT_APPROVED = "not_approved", "Not approved"
        NOT_COMPLETED = "not_completed", "Not completed"
        CANCELLED = "cancelled", "Cancelled"

    class Audience(models.TextChoices):
        REQUESTER = "requester", "Requester"
        HOLDER = "holder", "Holder"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="staff_room_coallocation_updates")
    request = models.ForeignKey(StaffRoomCoallocationRequest, on_delete=models.CASCADE,
                                related_name="updates")
    owner = models.ForeignKey("Person", on_delete=models.PROTECT,
                              related_name="staff_room_coallocation_updates")
    audience = models.CharField(max_length=12, choices=Audience.choices)
    status = models.CharField(max_length=16, choices=Status.choices)
    changed_at = models.PositiveBigIntegerField()
    packet_delivered_at = models.PositiveBigIntegerField(null=True, blank=True)
    room = models.ForeignKey(Location, on_delete=models.PROTECT, null=True, blank=True,
                             related_name="staff_room_coallocation_updates")
    sleeping_entitlements = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["request", "owner", "audience", "status"],
                                    name="unique_coallocation_update_state_owner"),
            models.CheckConstraint(
                condition=(Q(status="approved", audience="requester",
                             room__isnull=False, sleeping_entitlements=1)
                           | Q(status="approved", audience="holder",
                               room__isnull=True, sleeping_entitlements__isnull=True)
                           | Q(status__in=["pending", "not_approved", "not_completed", "cancelled"],
                               room__isnull=True, sleeping_entitlements__isnull=True)),
                name="coallocation_update_disclosure_matches_status",
            ),
        ]


class Connection(models.Model):
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="connections")
    origin = models.ForeignKey(Location, on_delete=models.CASCADE, related_name="outgoing")
    destination = models.ForeignKey(Location, on_delete=models.CASCADE, related_name="incoming")
    travel_seconds = models.PositiveIntegerField()
    door = models.JSONField(default=dict)
    is_locked = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["origin", "destination"], name="unique_route_edge")]
        indexes = [models.Index(fields=["run", "origin"])]


class Person(models.Model):
    class Role(models.TextChoices):
        GUEST = "guest", "Guest"
        STAFF = "staff", "Staff"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="people")
    code = models.CharField(max_length=80)
    party_code = models.CharField(max_length=80, blank=True)
    name = models.CharField(max_length=120)
    role = models.CharField(max_length=16, choices=Role.choices)
    job_code = models.CharField(max_length=32, null=True, blank=True,
                                choices=[(job.value, STAFF_JOB_DEFINITIONS[job].title)
                                         for job in StaffJobName])
    staff_schedule_code = models.CharField(
        max_length=32, null=True, blank=True,
        choices=[(schedule.value, schedule.value.replace("_", " ").title())
                 for schedule in StaffScheduleName],
    )
    supervisor = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="direct_reports")
    age = models.PositiveSmallIntegerField()
    gender = models.CharField(max_length=16)
    conditions = models.JSONField(default=dict)
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="occupants")
    hunger = models.DecimalField(max_digits=PRESSURE_DECIMAL_PLACES + 2,
                                 decimal_places=PRESSURE_DECIMAL_PLACES, default=0)
    hunger_growth_per_hour = models.DecimalField(
        max_digits=6, decimal_places=5, null=True, blank=True,
    )
    hunger_tolerance = models.DecimalField(
        max_digits=5, decimal_places=3, null=True, blank=True,
    )
    hunger_growth_remainder = models.PositiveIntegerField(default=0)
    thirst = models.DecimalField(max_digits=PRESSURE_DECIMAL_PLACES + 2,
                                 decimal_places=PRESSURE_DECIMAL_PLACES, default=0)
    thirst_growth_per_hour = models.DecimalField(
        max_digits=6, decimal_places=5, null=True, blank=True,
    )
    thirst_tolerance = models.DecimalField(
        max_digits=5, decimal_places=3, null=True, blank=True,
    )
    thirst_growth_remainder = models.PositiveBigIntegerField(null=True, blank=True)
    fatigue = models.DecimalField(max_digits=PRESSURE_DECIMAL_PLACES + 2,
                                  decimal_places=PRESSURE_DECIMAL_PLACES, default=0)
    fatigue_growth_per_hour = models.DecimalField(
        max_digits=6, decimal_places=5, null=True, blank=True,
    )
    fatigue_tolerance = models.DecimalField(
        max_digits=5, decimal_places=3, null=True, blank=True,
    )
    fatigue_recovery_seconds = models.PositiveIntegerField(null=True, blank=True)
    fatigue_growth_remainder = models.PositiveBigIntegerField(default=0)
    recreation = models.DecimalField(max_digits=PRESSURE_DECIMAL_PLACES + 2,
                                    decimal_places=PRESSURE_DECIMAL_PLACES, default=0)
    recreation_growth_per_hour = models.DecimalField(
        max_digits=6, decimal_places=5, null=True, blank=True,
    )
    recreation_growth_remainder = models.PositiveIntegerField(default=0)
    perceived_danger = models.DecimalField(max_digits=PRESSURE_DECIMAL_PLACES + 2,
                                          decimal_places=PRESSURE_DECIMAL_PLACES, default=0)
    traits = models.JSONField(default=dict)
    intention = models.CharField(max_length=120, blank=True)
    known_location_codes = models.JSONField(default=list)
    pressure_deferrals = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "code"], name="unique_run_person_code"),
            models.CheckConstraint(
                condition=(
                    Q(role="guest", job_code__isnull=True, supervisor__isnull=True)
                    | Q(role="staff", job_code=StaffJobName.HOTEL_MANAGER.value,
                        supervisor__isnull=True)
                    | Q(role="staff", job_code__in=[job.value for job in StaffJobName
                                                     if job != StaffJobName.HOTEL_MANAGER],
                        supervisor__isnull=False)
                ),
                name="person_role_staff_identity",
            ),
            models.CheckConstraint(
                condition=(
                    Q(role="guest", staff_schedule_code__isnull=True)
                    | Q(role="staff", staff_schedule_code__isnull=False,
                        staff_schedule_code__in=[schedule.value for schedule in StaffScheduleName])
                ),
                name="person_role_staff_schedule",
            ),
            *[
                models.CheckConstraint(condition=Q(**{f"{field}__gte": 0, f"{field}__lte": 1}),
                                       name=f"person_{field}_normalized")
                for field in ("hunger", "thirst", "fatigue", "recreation", "perceived_danger")
            ],
            models.CheckConstraint(
                condition=(Q(hunger_growth_per_hour__isnull=True)
                           | Q(hunger_growth_per_hour__gte="0.04000",
                               hunger_growth_per_hour__lte="0.07000")),
                name="person_hunger_growth_rate_v3_range",
            ),
            models.CheckConstraint(
                condition=(Q(hunger_tolerance__isnull=True)
                           | Q(hunger_tolerance__gte="0.250", hunger_tolerance__lte="0.550")),
                name="person_hunger_tolerance_v3_range",
            ),
            models.CheckConstraint(
                condition=Q(hunger_growth_remainder__gte=0, hunger_growth_remainder__lt=360_000),
                name="person_hunger_growth_remainder_v3_range",
            ),
            models.CheckConstraint(
                condition=(Q(thirst_growth_per_hour__isnull=True)
                           | Q(thirst_growth_per_hour="0.06000")
                           | Q(thirst_growth_per_hour__gte="0.03500",
                               thirst_growth_per_hour__lte="0.04500")),
                name="person_thirst_growth_rate_v3_range",
            ),
            models.CheckConstraint(
                condition=(Q(thirst_tolerance__isnull=True)
                           | Q(thirst_tolerance__gte="0.220",
                               thirst_tolerance__lte="0.320")),
                name="person_thirst_tolerance_v3_range",
            ),
            models.CheckConstraint(
                condition=(Q(thirst_growth_remainder__isnull=True)
                           | Q(thirst_growth_remainder__gte=0,
                               thirst_growth_remainder__lt=360_000)),
                name="person_thirst_remainder_v3_range",
            ),
            models.CheckConstraint(
                condition=(Q(fatigue_growth_per_hour__isnull=True)
                           | Q(fatigue_growth_per_hour__gte="0.04500",
                               fatigue_growth_per_hour__lte="0.05500")),
                name="person_fatigue_growth_v3_range",
            ),
            models.CheckConstraint(
                condition=(Q(fatigue_tolerance__isnull=True)
                           | Q(fatigue_tolerance__gte="0.800", fatigue_tolerance__lte="0.950")),
                name="person_fatigue_tolerance_v3_range",
            ),
            models.CheckConstraint(
                condition=(Q(fatigue_recovery_seconds__isnull=True)
                           | Q(fatigue_recovery_seconds__gte=18_000,
                               fatigue_recovery_seconds__lte=36_000)),
                name="person_fatigue_recovery_v3_range",
            ),
            models.CheckConstraint(
                condition=Q(fatigue_growth_remainder__gte=0,
                            fatigue_growth_remainder__lt=360_000),
                name="person_fatigue_remainder_v3_range",
            ),
            models.CheckConstraint(
                condition=(Q(recreation_growth_per_hour__isnull=True)
                           | Q(recreation_growth_per_hour__gte="0.04500",
                               recreation_growth_per_hour__lte="0.05500")),
                name="person_recreation_growth_v3_range",
            ),
            models.CheckConstraint(
                condition=Q(recreation_growth_remainder__gte=0,
                            recreation_growth_remainder__lt=360_000),
                name="person_recreation_remainder_v3_range",
            ),
        ]


class V3SleepEpisode(models.Model):
    class Kind(models.TextChoices):
        NATURAL = "natural", "Natural sleep"
        NAP = "nap", "Nap"

    class Status(models.TextChoices):
        TRAVELLING = "travelling", "Travelling to room"
        SLEEPING = "sleeping", "Sleeping"
        COMPLETE = "complete", "Complete"
        CANCELLED = "cancelled", "Cancelled"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="v3_sleep_episodes")
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="v3_sleep_episodes")
    active_person = models.OneToOneField(
        Person, null=True, blank=True, on_delete=models.CASCADE,
        related_name="active_v3_sleep_episode",
    )
    return_location = models.ForeignKey(
        Location, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="v3_sleep_return_episodes",
    )
    choice = models.OneToOneField("V3ChoiceRequest", on_delete=models.PROTECT,
                                  related_name="sleep_episode")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    status = models.CharField(max_length=12, choices=Status.choices)
    selected_at = models.PositiveBigIntegerField()
    arrival_due_at = models.PositiveBigIntegerField(null=True, blank=True)
    sleep_started_at = models.PositiveBigIntegerField(null=True, blank=True)
    wake_due_at = models.PositiveBigIntegerField()
    wake_at = models.PositiveBigIntegerField(null=True, blank=True)
    initial_fatigue = models.DecimalField(max_digits=10, decimal_places=8)
    initial_fatigue_remainder = models.PositiveIntegerField(default=0)
    recovery_seconds = models.PositiveIntegerField()
    dnd_was_enabled = models.BooleanField(default=False)
    route = models.JSONField(default=list)
    wake_reason = models.CharField(max_length=32, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(status__in=("travelling", "sleeping"),
                             active_person=F("person"))
                           | Q(status__in=("complete", "cancelled"),
                              active_person__isnull=True)),
                name="v3_sleep_active_person_matches_status",
            ),
            models.CheckConstraint(condition=Q(initial_fatigue__gte=0, initial_fatigue__lte=1),
                                   name="v3_sleep_initial_fatigue_normalized"),
            models.CheckConstraint(condition=Q(initial_fatigue_remainder__gte=0,
                                               initial_fatigue_remainder__lt=360_000),
                                   name="v3_sleep_initial_remainder_valid"),
            models.CheckConstraint(condition=Q(recovery_seconds__gte=18_000,
                                               recovery_seconds__lte=36_000),
                                   name="v3_sleep_recovery_bounded"),
            models.CheckConstraint(
                condition=(Q(status="travelling", arrival_due_at__isnull=False,
                             sleep_started_at__isnull=True)
                           | Q(status="sleeping", arrival_due_at__isnull=True,
                              sleep_started_at__isnull=False)
                           | Q(status__in=("complete", "cancelled"))),
                name="v3_sleep_status_times_consistent",
            ),
            models.CheckConstraint(condition=Q(wake_due_at__gte=F("selected_at")),
                                   name="v3_sleep_wake_after_selection"),
        ]
        indexes = [models.Index(fields=["run", "status", "wake_due_at"])]


class V3WaterJourney(models.Model):
    class Status(models.TextChoices):
        TRAVELLING = "travelling", "Travelling"
        ARRIVED = "arrived", "Arrived"
        DRINKING = "drinking", "Drinking"
        COMPLETE = "complete", "Complete"
        INTERRUPTED = "interrupted", "Interrupted"
        FAILED = "failed", "Failed"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="v3_water_journeys")
    person = models.ForeignKey(Person, on_delete=models.PROTECT,
                               related_name="v3_water_journeys")
    active_person = models.ForeignKey(
        Person, on_delete=models.PROTECT, null=True, blank=True,
        related_name="active_v3_water_journeys",
    )
    source_location = models.ForeignKey(Location, on_delete=models.PROTECT,
                                        related_name="v3_water_journeys")
    choice_request = models.ForeignKey(
        "V3ChoiceRequest", on_delete=models.PROTECT, related_name="water_journeys",
    )
    drink_choice_request = models.ForeignKey(
        "V3ChoiceRequest", on_delete=models.PROTECT, null=True, blank=True,
        related_name="water_drinks",
    )
    status = models.CharField(max_length=24, choices=Status.choices)
    route = models.JSONField(default=list)
    started_at = models.PositiveBigIntegerField()
    arrival_due_at = models.PositiveBigIntegerField(null=True, blank=True)
    arrived_at = models.PositiveBigIntegerField(null=True, blank=True)
    drink_started_at = models.PositiveBigIntegerField(null=True, blank=True)
    drink_due_at = models.PositiveBigIntegerField(null=True, blank=True)
    completed_at = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "active_person"],
                                    name="v3_one_active_water_journey_per_person"),
            models.CheckConstraint(
                condition=(Q(status__in=("travelling", "drinking"),
                             active_person=F("person"))
                           | Q(status__in=("arrived", "complete", "interrupted", "failed"),
                              active_person__isnull=True)),
                name="v3_water_active_person_matches_status",
            ),
            models.CheckConstraint(
                condition=(Q(status="travelling", arrival_due_at__isnull=False,
                             drink_due_at__isnull=True)
                           | Q(status="arrived", arrival_due_at__isnull=True,
                              drink_due_at__isnull=True, arrived_at__isnull=False)
                           | Q(status="drinking", arrival_due_at__isnull=True,
                              drink_started_at__isnull=False, drink_due_at__isnull=False)
                           | Q(status__in=("complete", "interrupted", "failed"))),
                name="v3_water_status_has_phase_deadline",
            ),
        ]


class V3RecreationEpisode(models.Model):
    class Status(models.TextChoices):
        TRAVELLING = "travelling", "Travelling to activity"
        WATCHING = "watching", "Watching TV"
        READING = "reading", "Reading"
        COMPLETE = "complete", "Complete"
        INTERRUPTED = "interrupted", "Interrupted"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="v3_recreation_episodes")
    person = models.ForeignKey(Person, on_delete=models.PROTECT,
                               related_name="v3_recreation_episodes")
    active_person = models.OneToOneField(
        Person, null=True, blank=True, on_delete=models.PROTECT,
        related_name="active_v3_recreation_episode",
    )
    location = models.ForeignKey(Location, on_delete=models.PROTECT,
                                 related_name="v3_recreation_episodes")
    activity_code = models.CharField(max_length=40, default="watch_tv")
    choice = models.OneToOneField("V3ChoiceRequest", on_delete=models.PROTECT,
                                  related_name="recreation_episode")
    status = models.CharField(max_length=16, choices=Status.choices)
    route = models.JSONField(default=list)
    selected_at = models.PositiveBigIntegerField()
    arrival_due_at = models.PositiveBigIntegerField(null=True, blank=True)
    activity_started_at = models.PositiveBigIntegerField(null=True, blank=True)
    activity_due_at = models.PositiveBigIntegerField(null=True, blank=True)
    completed_at = models.PositiveBigIntegerField(null=True, blank=True)

    @property
    def room(self):
        """Compatibility view for historical TV episode readers."""
        return self.location

    @property
    def room_id(self):
        return self.location_id

    @property
    def watch_started_at(self):
        return self.activity_started_at

    @property
    def watch_due_at(self):
        return self.activity_due_at

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("run", "active_person"),
                                    name="v3_one_active_recreation_per_person"),
            models.CheckConstraint(
                condition=(Q(status__in=("travelling", "watching", "reading"), active_person=F("person"))
                           | Q(status__in=("complete", "interrupted"),
                               active_person__isnull=True)),
                name="v3_recreation_active_person_matches_status",
            ),
            models.CheckConstraint(
                condition=(Q(status="travelling", activity_code__in=("watch_tv", "read"),
                             arrival_due_at__isnull=False,
                             activity_started_at__isnull=True, activity_due_at__isnull=True)
                           | Q(status="watching", activity_code="watch_tv",
                              arrival_due_at__isnull=True,
                              activity_started_at__isnull=False, activity_due_at__isnull=False)
                           | Q(status="reading", activity_code="read",
                              arrival_due_at__isnull=True, activity_started_at__isnull=False,
                              activity_due_at__isnull=False)
                           | Q(status__in=("complete", "interrupted"))),
                name="v3_recreation_status_has_deadline",
            ),
        ]
        indexes = [models.Index(fields=["run", "status", "arrival_due_at"]),
                   models.Index(fields=["run", "status", "activity_due_at"])]


class Activity(models.Model):
    class Status(models.TextChoices):
        QUEUED = ActivityStatusName.QUEUED.value, "Queued"
        RUNNING = ActivityStatusName.RUNNING.value, "Running"
        WAITING_RESOURCE = ActivityStatusName.WAITING_RESOURCE.value, "Waiting for resource"
        WAITING_ACCESS = ActivityStatusName.WAITING_ACCESS.value, "Waiting for room access"
        COMPLETE = ActivityStatusName.COMPLETE.value, "Complete"
        INTERRUPTED = ActivityStatusName.INTERRUPTED.value, "Interrupted"
        FAILED = ActivityStatusName.FAILED.value, "Failed"
        CANCELLED = ActivityStatusName.CANCELLED.value, "Cancelled"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="activities")
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="activities")
    kind = models.CharField(max_length=40,
                            choices=[(item.value, item.value) for item in ActivityKindName])
    activity_code = models.CharField(max_length=40, blank=True)
    service_window_code = models.CharField(
        max_length=24, blank=True,
        choices=[(item.value, item.value.replace("_", " ").title())
                 for item in MealWindowName if item != MealWindowName.STAFF_BREAK],
    )
    wait_reason = models.CharField(
        max_length=24, blank=True,
        choices=[(item.value, item.value.replace("_", " ").title()) for item in ActivityWaitReasonName],
    )
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.QUEUED)
    origin = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="activities_from")
    target = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="activities_to")
    route = models.JSONField(default=list)
    route_index = models.PositiveSmallIntegerField(default=0)
    departure_recorded_route_index = models.PositiveSmallIntegerField(null=True, blank=True)
    stage = models.CharField(max_length=24, default=ActivityStageName.TRAVEL.value)
    created_sequence = models.PositiveIntegerField()
    resource_requested_at = models.PositiveBigIntegerField(null=True, blank=True)
    started_at = models.PositiveBigIntegerField()
    due_at = models.PositiveBigIntegerField()
    duration_seconds = models.PositiveIntegerField(default=0)
    remaining_seconds = models.PositiveIntegerField(default=0)
    completed_at = models.PositiveBigIntegerField(null=True, blank=True)
    interrupted_at = models.PositiveBigIntegerField(null=True, blank=True)
    open_token = models.CharField(max_length=80, null=True, blank=True)
    causal_decision = models.ForeignKey("DecisionRequest", on_delete=models.SET_NULL,
                                        null=True, blank=True, related_name="activities")
    staff_task = models.ForeignKey("StaffTask", on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="activities")
    reception_inquiry = models.ForeignKey(
        "ReceptionInquiryNeed", on_delete=models.PROTECT, null=True, blank=True,
        related_name="activities",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "open_token"], name="one_open_activity_token_per_run"),
            models.CheckConstraint(
                condition=(
                    Q(kind=ActivityKindName.RECEPTION_INQUIRY.value, activity_code="",
                      reception_inquiry__isnull=False, staff_task__isnull=True)
                    | (~Q(kind=ActivityKindName.RECEPTION_INQUIRY.value)
                       & Q(reception_inquiry__isnull=True))
                ),
                name="reception_activity_matches_inquiry",
            ),
        ]
        indexes = [
            models.Index(fields=["run", "status", "due_at"]),
            models.Index(fields=["run", "person", "created_sequence"]),
        ]


class StaffTask(models.Model):
    class Status(models.TextChoices):
        SCHEDULED = StaffWorkStatusName.SCHEDULED.value, "Scheduled"
        AVAILABLE = StaffWorkStatusName.AVAILABLE.value, "Available"
        OFFERED = StaffWorkStatusName.OFFERED.value, "Offered"
        CLAIMED = StaffWorkStatusName.CLAIMED.value, "Claimed"
        PAUSED = StaffWorkStatusName.PAUSED.value, "Paused"
        COMPLETE = StaffWorkStatusName.COMPLETE.value, "Complete"
        FAILED = StaffWorkStatusName.FAILED.value, "Failed"
        EXPIRED = StaffWorkStatusName.EXPIRED.value, "Expired"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="staff_tasks")
    code = models.CharField(max_length=100)
    template_code = models.CharField(max_length=40,
                                     choices=[(item.value, item.value) for item in StaffWorkName])
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SCHEDULED)
    target = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="staff_tasks")
    meal_service_location = models.ForeignKey(
        Location, on_delete=models.PROTECT, null=True, blank=True,
        related_name="meal_service_tasks",
    )
    meal_service_window = models.CharField(max_length=24, null=True, blank=True)
    meal_window_open_at = models.PositiveBigIntegerField(null=True, blank=True)
    meal_window_close_at = models.PositiveBigIntegerField(null=True, blank=True)
    available_at = models.PositiveBigIntegerField()
    expires_at = models.PositiveBigIntegerField()
    owner = models.OneToOneField(Person, on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="owned_staff_task")
    offered_by = models.ForeignKey(Person, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="offered_staff_tasks")
    offered_to = models.ForeignKey(Person, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="received_staff_task_offers")
    offer_expires_at = models.PositiveBigIntegerField(null=True, blank=True)
    causal_event = models.ForeignKey("WorldEvent", on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="staff_tasks")
    causal_decision = models.ForeignKey("DecisionRequest", on_delete=models.SET_NULL,
                                        null=True, blank=True, related_name="claimed_staff_tasks")
    completed_at = models.PositiveBigIntegerField(null=True, blank=True)
    review_at = models.PositiveBigIntegerField(null=True, blank=True)
    review_decision = models.ForeignKey("DecisionRequest", on_delete=models.SET_NULL,
                                        null=True, blank=True, related_name="reviewed_staff_tasks")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "code"], name="unique_run_staff_task_code"),
            models.CheckConstraint(
                condition=(Q(status__in=[StaffWorkStatusName.CLAIMED.value,
                                         StaffWorkStatusName.PAUSED.value], owner__isnull=False)
                           | Q(status__in=[StaffWorkStatusName.SCHEDULED.value,
                                          StaffWorkStatusName.AVAILABLE.value,
                                          StaffWorkStatusName.OFFERED.value,
                                          StaffWorkStatusName.COMPLETE.value,
                                          StaffWorkStatusName.FAILED.value,
                                          StaffWorkStatusName.EXPIRED.value], owner__isnull=True)),
                name="staff_task_owner_matches_status",
            ),
            models.CheckConstraint(
                condition=(Q(status=StaffWorkStatusName.OFFERED.value,
                             offered_by__isnull=False, offered_to__isnull=False,
                             offer_expires_at__isnull=False)
                           | Q(status__in=[StaffWorkStatusName.SCHEDULED.value,
                                          StaffWorkStatusName.AVAILABLE.value,
                                          StaffWorkStatusName.CLAIMED.value,
                                          StaffWorkStatusName.PAUSED.value,
                                          StaffWorkStatusName.COMPLETE.value,
                                          StaffWorkStatusName.FAILED.value,
                                          StaffWorkStatusName.EXPIRED.value],
                               offered_by__isnull=True, offered_to__isnull=True,
                               offer_expires_at__isnull=True)),
                name="staff_task_offer_fields_match_status",
            ),
        ]
        indexes = [models.Index(fields=["run", "status", "available_at"])]


class StaffWorkOffer(models.Model):
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="staff_work_offers")
    code = models.CharField(max_length=140)
    template_code = models.CharField(max_length=40,
                                     choices=[(item.value, item.value) for item in StaffWorkName])
    offered_by = models.ForeignKey(Person, on_delete=models.PROTECT, related_name="sent_staff_work_offers")
    offered_to = models.ForeignKey(Person, on_delete=models.PROTECT, related_name="received_staff_work_offers")
    candidate_task_codes = models.JSONField(default=list)
    created_at = models.PositiveBigIntegerField()
    expires_at = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=[(item.value, item.value) for item in StaffWorkOfferStatusName],
                              default=StaffWorkOfferStatusName.PENDING.value)
    active_key = models.CharField(max_length=200, null=True, blank=True)
    causal_decision = models.ForeignKey("DecisionRequest", on_delete=models.SET_NULL,
                                        null=True, blank=True, related_name="created_staff_work_offers")
    resolved_by_decision = models.ForeignKey("DecisionRequest", on_delete=models.SET_NULL,
                                             null=True, blank=True, related_name="resolved_staff_work_offers")
    causal_event = models.ForeignKey("WorldEvent", on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="staff_work_offers")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "code"], name="unique_run_staff_work_offer_code"),
            models.UniqueConstraint(fields=["run", "active_key"], name="unique_active_staff_work_offer_key"),
            models.CheckConstraint(
                condition=(Q(status=StaffWorkOfferStatusName.PENDING.value,
                             active_key__isnull=False, expires_at__gt=F("created_at"))
                           | Q(status__in=[StaffWorkOfferStatusName.ACCEPTED.value,
                                          StaffWorkOfferStatusName.DECLINED.value,
                                          StaffWorkOfferStatusName.EXPIRED.value,
                                          StaffWorkOfferStatusName.UNAVAILABLE.value],
                               active_key__isnull=True)),
                name="staff_work_offer_active_key_matches_status",
            ),
        ]
        indexes = [models.Index(fields=["run", "offered_to", "status", "expires_at"]),
                   models.Index(fields=["run", "status", "expires_at"])]


class StaffWorkOfferCooldown(models.Model):
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="staff_work_offer_cooldowns")
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="staff_work_offer_cooldowns")
    template_code = models.CharField(max_length=40,
                                     choices=[(item.value, item.value) for item in StaffWorkName])
    deferred_until = models.PositiveBigIntegerField()
    causal_decision = models.ForeignKey("DecisionRequest", on_delete=models.SET_NULL,
                                        null=True, blank=True, related_name="staff_work_offer_cooldowns")
    source_offer = models.ForeignKey(StaffWorkOffer, on_delete=models.SET_NULL,
                                     null=True, blank=True, related_name="cooldowns")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["run", "person", "template_code"],
                                                name="unique_staff_work_offer_cooldown")]
        indexes = [models.Index(fields=["run", "person", "deferred_until"])]


class MealRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = MealRequestStatusName.PENDING.value, "Pending"
        PREPARING = MealRequestStatusName.PREPARING.value, "Preparing"
        READY = MealRequestStatusName.READY.value, "Ready"
        SERVED = MealRequestStatusName.SERVED.value, "Served"
        CANCELLED = MealRequestStatusName.CANCELLED.value, "Cancelled"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="meal_requests")
    person = models.ForeignKey(Person, on_delete=models.PROTECT, related_name="meal_requests")
    activity = models.OneToOneField(Activity, on_delete=models.PROTECT, related_name="meal_request")
    service_location = models.ForeignKey(Location, on_delete=models.PROTECT,
                                         related_name="meal_requests")
    service_window = models.CharField(
        max_length=24,
        choices=[(item.value, item.value.replace("_", " ").title()) for item in MealWindowName],
    )
    requested_at = models.PositiveBigIntegerField()
    occurrence_open_at = models.PositiveBigIntegerField(null=True, blank=True)
    occurrence_close_at = models.PositiveBigIntegerField(null=True, blank=True)
    sequence = models.PositiveIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    causal_decision = models.ForeignKey("DecisionRequest", on_delete=models.SET_NULL,
                                        null=True, blank=True, related_name="meal_requests")
    causal_event = models.ForeignKey("WorldEvent", on_delete=models.PROTECT,
                                     related_name="meal_requests")
    table_claim = models.ForeignKey(RestaurantTableClaim, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="meal_requests")
    ready_at = models.PositiveBigIntegerField(null=True, blank=True)
    served_at = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "sequence"], name="unique_run_meal_request_sequence"),
            models.CheckConstraint(
                condition=(Q(status__in=[MealRequestStatusName.READY.value,
                                         MealRequestStatusName.SERVED.value], ready_at__isnull=False)
                           | Q(status__in=[MealRequestStatusName.PENDING.value,
                                          MealRequestStatusName.PREPARING.value,
                                          MealRequestStatusName.CANCELLED.value], ready_at__isnull=True)),
                name="meal_request_ready_time_matches_status",
            ),
            models.CheckConstraint(
                condition=(Q(status=MealRequestStatusName.SERVED.value, served_at__isnull=False)
                           | Q(status__in=[MealRequestStatusName.PENDING.value,
                                          MealRequestStatusName.PREPARING.value,
                                          MealRequestStatusName.READY.value,
                                          MealRequestStatusName.CANCELLED.value], served_at__isnull=True)),
                name="meal_request_served_time_matches_status",
            ),
        ]
        indexes = [
            models.Index(fields=["run", "status", "requested_at", "sequence"]),
        ]


class MealCookSlot(models.Model):
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="meal_cook_slots")
    cook = models.ForeignKey(Person, on_delete=models.PROTECT, related_name="meal_cook_slots")
    slot_number = models.PositiveSmallIntegerField()
    current_preparation = models.OneToOneField(
        "MealPreparation", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="occupied_slot",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "cook", "slot_number"],
                                    name="unique_run_cook_meal_slot"),
            models.CheckConstraint(condition=Q(slot_number__gte=1, slot_number__lte=6),
                                   name="meal_cook_slot_number_in_range"),
        ]


class MealPreparation(models.Model):
    class Status(models.TextChoices):
        PREPARING = MealPreparationStatusName.PREPARING.value, "Preparing"
        PAUSED = MealPreparationStatusName.PAUSED.value, "Paused"
        COMPLETE = MealPreparationStatusName.COMPLETE.value, "Complete"
        FAILED = MealPreparationStatusName.FAILED.value, "Failed"
        CANCELLED = MealPreparationStatusName.CANCELLED.value, "Cancelled"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="meal_preparations")
    code = models.CharField(max_length=120)
    sequence = models.PositiveIntegerField()
    request = models.ForeignKey(MealRequest, on_delete=models.PROTECT, related_name="preparations")
    active_request = models.ForeignKey(
        MealRequest, on_delete=models.PROTECT, null=True, blank=True,
        related_name="active_preparations",
    )
    task = models.ForeignKey(StaffTask, on_delete=models.PROTECT, related_name="meal_preparations")
    slot = models.ForeignKey(MealCookSlot, on_delete=models.PROTECT, related_name="preparations")
    status = models.CharField(max_length=16, choices=Status.choices)
    started_at = models.PositiveBigIntegerField()
    due_at = models.PositiveBigIntegerField(null=True, blank=True)
    duration_seconds = models.PositiveSmallIntegerField()
    remaining_seconds = models.PositiveSmallIntegerField()
    completed_at = models.PositiveBigIntegerField(null=True, blank=True)
    causal_event = models.ForeignKey("WorldEvent", on_delete=models.PROTECT,
                                     related_name="meal_preparations")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "code"], name="unique_run_meal_preparation_code"),
            models.UniqueConstraint(fields=["run", "sequence"], name="unique_run_meal_preparation_sequence"),
            models.CheckConstraint(
                condition=(Q(status=MealPreparationStatusName.COMPLETE.value, completed_at__isnull=False)
                           | Q(status__in=[MealPreparationStatusName.PREPARING.value,
                                           MealPreparationStatusName.PAUSED.value,
                                           MealPreparationStatusName.FAILED.value,
                                           MealPreparationStatusName.CANCELLED.value],
                               completed_at__isnull=True)),
                name="meal_preparation_completion_matches_status",
            ),
            models.UniqueConstraint(fields=["run", "active_request"],
                                    name="unique_active_meal_request_attempt"),
            models.CheckConstraint(
                condition=(Q(status__in=[MealPreparationStatusName.PREPARING.value,
                                         MealPreparationStatusName.PAUSED.value],
                             active_request__isnull=False, active_request=F("request"))
                           | Q(status__in=[MealPreparationStatusName.COMPLETE.value,
                                          MealPreparationStatusName.FAILED.value,
                                          MealPreparationStatusName.CANCELLED.value],
                               active_request__isnull=True)),
                name="meal_preparation_active_request_matches_status",
            ),
        ]
        indexes = [models.Index(fields=["run", "status", "due_at", "sequence"]),
                   models.Index(fields=["task", "status", "slot"])]


class StaffTaskResponse(models.Model):
    task = models.ForeignKey(StaffTask, on_delete=models.CASCADE, related_name="responses")
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="staff_task_responses")
    deferred_until = models.PositiveBigIntegerField()
    causal_decision = models.ForeignKey("DecisionRequest", on_delete=models.SET_NULL,
                                        null=True, blank=True, related_name="deferred_staff_tasks")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["task", "person"], name="one_staff_task_response")]
        indexes = [models.Index(fields=["person", "deferred_until"])]


class RoomVisitRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = RoomVisitStatusName.PENDING.value, "Pending"
        RESOLVED = RoomVisitStatusName.RESOLVED.value, "Resolved"
        EXPIRED = RoomVisitStatusName.EXPIRED.value, "Expired"
        CANCELLED = RoomVisitStatusName.CANCELLED.value, "Cancelled"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="room_visit_requests")
    code = models.CharField(max_length=140)
    task = models.ForeignKey(StaffTask, on_delete=models.PROTECT, related_name="room_visit_requests")
    active_task = models.OneToOneField(StaffTask, on_delete=models.PROTECT, null=True, blank=True,
                                       related_name="+")
    activity = models.OneToOneField(Activity, on_delete=models.PROTECT, related_name="room_visit_request")
    requester = models.ForeignKey(Person, on_delete=models.PROTECT, related_name="sent_room_visit_requests")
    target = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="room_visit_requests")
    purpose = models.CharField(max_length=40,
                               choices=[(item.value, item.value) for item in RoomVisitPurposeName])
    requested_at = models.PositiveBigIntegerField()
    deadline_at = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    causal_event = models.ForeignKey("WorldEvent", on_delete=models.PROTECT, related_name="room_visit_requests")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "code"], name="unique_run_room_visit_code"),
            models.CheckConstraint(
                condition=(Q(status=RoomVisitStatusName.PENDING.value, active_task=F("task"))
                           | Q(status__in=[RoomVisitStatusName.RESOLVED.value,
                                          RoomVisitStatusName.EXPIRED.value,
                                          RoomVisitStatusName.CANCELLED.value],
                               active_task__isnull=True)),
                name="room_visit_active_task_matches_status",
            ),
            models.CheckConstraint(condition=Q(deadline_at__gt=F("requested_at")),
                                   name="room_visit_deadline_after_request"),
        ]
        indexes = [models.Index(fields=["run", "status", "deadline_at"])]


class RoomVisitResponse(models.Model):
    class Status(models.TextChoices):
        PENDING = RoomVisitResponseStatusName.PENDING.value, "Pending"
        ALLOWED = RoomVisitResponseStatusName.ALLOWED.value, "Allowed"
        REFUSED = RoomVisitResponseStatusName.REFUSED.value, "Refused"
        IGNORED = RoomVisitResponseStatusName.IGNORED.value, "Ignored"

    request = models.ForeignKey(RoomVisitRequest, on_delete=models.CASCADE, related_name="responses")
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="room_visit_responses")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    responded_at = models.PositiveBigIntegerField(null=True, blank=True)
    causal_decision = models.ForeignKey("DecisionRequest", on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name="room_visit_responses")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["request", "person"], name="one_room_visit_response_per_person"),
            models.CheckConstraint(
                condition=(Q(status=RoomVisitResponseStatusName.PENDING.value, responded_at__isnull=True)
                           | Q(status__in=[RoomVisitResponseStatusName.ALLOWED.value,
                                           RoomVisitResponseStatusName.REFUSED.value,
                                           RoomVisitResponseStatusName.IGNORED.value],
                               responded_at__isnull=False)),
                name="room_visit_response_time_matches_status",
            ),
        ]
        indexes = [models.Index(fields=["person", "status"])]


class ReceptionInquiryNeed(models.Model):
    class Status(models.TextChoices):
        OPEN = ReceptionInquiryStatusName.OPEN.value, "Open"
        ANSWERED = ReceptionInquiryStatusName.ANSWERED.value, "Answered"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="reception_inquiries")
    requester = models.ForeignKey(Person, on_delete=models.PROTECT, related_name="reception_inquiries")
    code = models.CharField(max_length=120)
    question_code = models.CharField(max_length=40,
                                    choices=[(item.value, item.value) for item in ReceptionQuestionName])
    trigger_event = models.ForeignKey("WorldEvent", on_delete=models.PROTECT,
                                     related_name="reception_inquiry_needs")
    created_at = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN)
    answered_at = models.PositiveBigIntegerField(null=True, blank=True)
    resolved_by_request = models.OneToOneField(
        "ReceptionServiceRequest", on_delete=models.PROTECT, null=True, blank=True,
        related_name="resolved_inquiry",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "code"], name="unique_run_reception_inquiry_code"),
            models.UniqueConstraint(fields=["run", "requester", "trigger_event", "question_code"],
                                    name="unique_reception_inquiry_trigger"),
            models.CheckConstraint(
                condition=(Q(status=ReceptionInquiryStatusName.OPEN.value,
                             answered_at__isnull=True, resolved_by_request__isnull=True)
                           | Q(status=ReceptionInquiryStatusName.ANSWERED.value,
                               answered_at__isnull=False, resolved_by_request__isnull=False)),
                name="reception_inquiry_answer_matches_status",
            ),
        ]
        indexes = [models.Index(fields=["run", "requester", "status"])]


class ReceptionServiceRequest(models.Model):
    class Status(models.TextChoices):
        QUEUED = ReceptionServiceRequestStatusName.QUEUED.value, "Queued"
        IN_SERVICE = ReceptionServiceRequestStatusName.IN_SERVICE.value, "In service"
        DELIVERED = ReceptionServiceRequestStatusName.DELIVERED.value, "Delivered"
        ABANDONED = ReceptionServiceRequestStatusName.ABANDONED.value, "Abandoned"
        TIMED_OUT = ReceptionServiceRequestStatusName.TIMED_OUT.value, "Timed out"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="reception_service_requests")
    inquiry = models.ForeignKey(ReceptionInquiryNeed, on_delete=models.PROTECT,
                                related_name="service_requests")
    code = models.CharField(max_length=140)
    active_attempt_key = models.CharField(max_length=140, null=True, blank=True, editable=False)
    sequence = models.PositiveIntegerField()
    queued_at = models.PositiveBigIntegerField()
    deadline_at = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    observed_busy = models.BooleanField(default=False)
    observed_queue_ahead = models.PositiveIntegerField(default=0)
    service_task = models.OneToOneField(StaffTask, on_delete=models.PROTECT, null=True, blank=True,
                                        related_name="reception_service_request")
    service_started_at = models.PositiveBigIntegerField(null=True, blank=True)
    response_delivered_at = models.PositiveBigIntegerField(null=True, blank=True)
    closed_at = models.PositiveBigIntegerField(null=True, blank=True)
    source_evidence = models.ForeignKey("Evidence", on_delete=models.PROTECT, null=True, blank=True,
                                        related_name="reception_responses")
    response = models.JSONField(default=dict)
    causal_event = models.ForeignKey("WorldEvent", on_delete=models.PROTECT,
                                     related_name="reception_service_requests")
    response_event = models.ForeignKey("WorldEvent", on_delete=models.PROTECT, null=True, blank=True,
                                       related_name="reception_service_responses")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "code"], name="unique_run_reception_request_code"),
            models.UniqueConstraint(fields=["run", "sequence"], name="unique_run_reception_sequence"),
            models.UniqueConstraint(fields=["run", "active_attempt_key"],
                                   name="unique_active_reception_attempt_per_need"),
            models.CheckConstraint(condition=Q(deadline_at__gt=F("queued_at")),
                                   name="reception_deadline_after_queue"),
            models.CheckConstraint(
                condition=(
                    Q(status=ReceptionServiceRequestStatusName.QUEUED.value,
                      service_started_at__isnull=True, response_delivered_at__isnull=True,
                      closed_at__isnull=True, response_event__isnull=True,
                      active_attempt_key__isnull=False)
                    | Q(status=ReceptionServiceRequestStatusName.IN_SERVICE.value,
                        service_started_at__isnull=False, response_delivered_at__isnull=True,
                        closed_at__isnull=True, response_event__isnull=True,
                        service_task__isnull=False, active_attempt_key__isnull=False)
                    | Q(status=ReceptionServiceRequestStatusName.DELIVERED.value,
                        service_started_at__isnull=False, response_delivered_at__isnull=False,
                        active_attempt_key__isnull=True,
                        closed_at=F("response_delivered_at"), response_event__isnull=False)
                    | Q(status__in=[ReceptionServiceRequestStatusName.ABANDONED.value,
                                   ReceptionServiceRequestStatusName.TIMED_OUT.value],
                        closed_at__isnull=False, response_delivered_at__isnull=True,
                        response_event__isnull=True, active_attempt_key__isnull=True)
                ),
                name="reception_request_times_match_status",
            ),
        ]
        indexes = [models.Index(fields=["run", "status", "deadline_at"]),
                   models.Index(fields=["run", "queued_at", "sequence"])]

    def save(self, *args, **kwargs):
        active_statuses = (self.Status.QUEUED, self.Status.IN_SERVICE)
        active_key = str(self.inquiry_id) if self.status in active_statuses else None
        if self.active_attempt_key != active_key:
            self.active_attempt_key = active_key
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | {"active_attempt_key"}
        super().save(*args, **kwargs)


class Boundary(models.Model):
    class Status(models.TextChoices):
        FROZEN = "frozen", "Frozen"
        ANSWERED = "answered", "Answered"
        APPLIED = "applied", "Applied"
        STALE = "stale", "Stale"
        FAILED = "failed", "Failed"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="boundaries")
    sequence = models.PositiveIntegerField()
    simulation_time = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.FROZEN)
    base_revision = models.PositiveIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["run", "sequence"], name="unique_run_boundary")]


class AdvanceProviderWork(models.Model):
    class Status(models.TextChoices):
        CLAIMED = "claimed", "Claimed"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="advance_provider_work")
    source_revision = models.PositiveIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.CLAIMED)
    result = models.JSONField(null=True, blank=True)
    error_code = models.CharField(max_length=48, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["run", "source_revision"], name="unique_advance_provider_work_revision",
        )]


class DecisionRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CLAIMED = "claimed", "Claimed"
        ANSWERED = "answered", "Answered"
        FAILED = "failed", "Failed"
        APPLIED = "applied", "Applied"

    boundary = models.ForeignKey(Boundary, on_delete=models.CASCADE, related_name="decisions")
    person = models.ForeignKey(Person, on_delete=models.PROTECT, related_name="decisions")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    packet = models.JSONField()
    reasons = models.JSONField(default=list)
    causal_event_sequences = models.JSONField(default=list)
    answer = models.JSONField(null=True, blank=True)
    provider_evidence = models.JSONField(default=dict)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    claim_token = models.CharField(max_length=36, blank=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=48, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["boundary", "person"], name="one_decision_per_boundary_person")]
        indexes = [models.Index(fields=["boundary", "status", "id"])]


class ProviderInvocation(models.Model):
    """Durable write-ahead record for one logical provider-backed resolution."""

    class Status(models.TextChoices):
        STARTED = "started", "Started"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        AMBIGUOUS = "ambiguous", "Ambiguous"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="provider_invocations")
    decision_request = models.ForeignKey(
        DecisionRequest, on_delete=models.RESTRICT, null=True, blank=True,
        related_name="provider_invocations",
    )
    advance_provider_work = models.ForeignKey(
        AdvanceProviderWork, on_delete=models.RESTRICT, null=True, blank=True,
        related_name="provider_invocations",
    )
    v3_choice_request = models.ForeignKey(
        V3ChoiceRequest, on_delete=models.RESTRICT, null=True, blank=True,
        related_name="provider_invocations",
    )
    source_revision = models.PositiveIntegerField()
    ordinal = models.PositiveIntegerField()
    owner_generation = models.PositiveBigIntegerField()
    claim_token = models.CharField(max_length=36)
    requested_provider = models.CharField(max_length=24)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.STARTED)
    resolution_code = models.CharField(max_length=64, blank=True, default="")
    error_category = models.CharField(max_length=64, blank=True, default="")
    answer_persisted = models.BooleanField(default=False)
    result_persisted = models.BooleanField(default=False)
    retry_of = models.ForeignKey(
        "self", on_delete=models.RESTRICT, null=True, blank=True,
        related_name="authorized_retries",
    )
    retry_authorization_event = models.ForeignKey(
        "WorldEvent", on_delete=models.RESTRICT, null=True, blank=True,
        related_name="authorized_provider_invocations",
    )
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(decision_request__isnull=False, advance_provider_work__isnull=True,
                             v3_choice_request__isnull=True)
                           | Q(decision_request__isnull=True, advance_provider_work__isnull=False,
                              v3_choice_request__isnull=True)
                           | Q(decision_request__isnull=True, advance_provider_work__isnull=True,
                              v3_choice_request__isnull=False)),
                name="provider_invocation_one_source",
            ),
            models.UniqueConstraint(
                fields=("decision_request", "ordinal"),
                name="provider_invocation_decision_ordinal",
            ),
            models.UniqueConstraint(
                fields=("advance_provider_work", "ordinal"),
                name="provider_invocation_work_ordinal",
            ),
            models.UniqueConstraint(
                fields=("v3_choice_request", "ordinal"),
                name="provider_invocation_v3_choice_ordinal",
            ),
        ]
        indexes = [models.Index(fields=("run", "status", "started_at"),
                                name="prov_inv_run_status_idx")]


class ProviderSubmission(models.Model):
    """One inference HTTP POST, committed before sending, with a guarded terminal outcome."""

    class Status(models.TextChoices):
        STARTED = "started", "Started"
        ANSWERED = "answered", "Answered"
        PROVIDER_ERROR = "provider_error", "Provider error"
        INVALID_RESPONSE = "invalid_response", "Invalid response"
        AMBIGUOUS = "ambiguous", "Ambiguous"
        CANCELLED_BEFORE_SEND = "cancelled_before_send", "Cancelled before send"

    class Task(models.TextChoices):
        PERSON_DECISION = "person_decision", "Person decision"
        PERSON_PRESENTATION = "person_presentation", "Person presentation"
        NOTICE_GENERATION = "notice_generation", "Notice generation"
        NOTICE_INTERPRETATION = "notice_interpretation", "Notice interpretation"

    class Provider(models.TextChoices):
        SYSTEM_ONE = "system_one", "System One"
        JEV = "jev", "Jev"
        OLLAMA = "ollama", "Ollama"
        OPENROUTER = "openrouter", "OpenRouter"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invocation = models.ForeignKey(
        ProviderInvocation, on_delete=models.RESTRICT, related_name="submissions",
    )
    ordinal = models.PositiveIntegerField()
    task = models.CharField(max_length=32, choices=Task.choices)
    provider = models.CharField(max_length=24, choices=Provider.choices)
    owner_generation = models.PositiveBigIntegerField(default=0)
    model_code = models.CharField(max_length=64, blank=True, default="")
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.STARTED)
    error_category = models.CharField(max_length=64, blank=True, default="")
    input_tokens = models.PositiveIntegerField(null=True, blank=True)
    output_tokens = models.PositiveIntegerField(null=True, blank=True)
    elapsed_ms = models.PositiveIntegerField(null=True, blank=True)
    fallback_from = models.ForeignKey(
        "self", on_delete=models.RESTRICT, null=True, blank=True,
        related_name="fallback_submissions",
    )
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=("invocation", "ordinal"), name="provider_submission_ordinal",
        )]
        indexes = [models.Index(fields=("invocation", "status"),
                                name="provider_submission_status_idx")]


class Evidence(models.Model):
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="evidence")
    owner = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="known_evidence")
    subject_kind = models.CharField(max_length=16, choices=EVIDENCE_SUBJECT_KIND_CHOICES)
    subject_code = models.CharField(max_length=80)
    predicate = models.CharField(max_length=80)
    value = models.JSONField()
    kind = models.CharField(max_length=16, choices=EVIDENCE_KIND_CHOICES)
    source = models.CharField(max_length=120)
    learned_at = models.BigIntegerField()
    effective_at = models.BigIntegerField()
    event = models.ForeignKey("WorldEvent", on_delete=models.PROTECT, null=True, blank=True)
    corrects = models.ForeignKey("self", on_delete=models.RESTRICT, null=True, blank=True,
                                 related_name="corrections")

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["event", "owner", "subject_kind", "subject_code", "predicate"],
            name="evidence_event_owner_fact_unique",
        )]
        indexes = [
            models.Index(fields=["run", "owner", "subject_kind", "subject_code", "predicate"]),
            models.Index(fields=["run", "owner", "learned_at", "id"], name="evidence_asof_idx"),
        ]


class WorldEvent(models.Model):
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="events")
    person = models.ForeignKey(Person, on_delete=models.CASCADE, null=True, blank=True,
                               related_name="history_events")
    activity_pk = models.PositiveIntegerField(null=True, blank=True)
    sequence = models.PositiveIntegerField()
    simulation_time = models.BigIntegerField()
    kind = models.CharField(max_length=80)
    actors = models.JSONField(default=list)
    location = models.ForeignKey(Location, on_delete=models.SET_NULL, null=True, blank=True)
    causal_event_sequence = models.PositiveIntegerField(null=True, blank=True)
    causal_decision = models.ForeignKey(DecisionRequest, on_delete=models.SET_NULL, null=True, blank=True)
    payload = models.JSONField(default=dict)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["run", "sequence"], name="unique_run_event")]
        indexes = [
            models.Index(fields=["run", "simulation_time", "sequence"]),
            models.Index(fields=["run", "person", "simulation_time", "sequence"],
                         name="event_person_time_seq_idx"),
        ]


class NoticeExposureCandidate(models.Model):
    """A durable candidate opportunity, not evidence that its owner noticed a post."""

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="notice_exposure_candidates")
    recipient = models.ForeignKey(Person, on_delete=models.CASCADE,
                                  related_name="notice_exposure_candidates")
    board_id = models.CharField(max_length=80)
    posted_notice_event = models.ForeignKey(
        WorldEvent, on_delete=models.PROTECT, related_name="notice_exposure_candidates_posted",
    )
    arrival_event = models.ForeignKey(
        WorldEvent, on_delete=models.PROTECT, related_name="notice_exposure_candidates_arrived",
    )
    candidate_at = models.PositiveBigIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["run", "recipient", "board_id", "posted_notice_event"],
            name="notice_candidate_once_uq",
        )]
        indexes = [models.Index(
            fields=["run", "recipient", "candidate_at"],
            name="notice_candidate_owner_time",
        )]


class PhysicalExposureCandidate(models.Model):
    """A source-linked physical possibility, not an observation or knowledge claim."""

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="physical_exposure_candidates")
    source_event = models.ForeignKey(
        WorldEvent, on_delete=models.RESTRICT, related_name="physical_exposure_candidates",
    )
    recipient = models.ForeignKey(
        Person, on_delete=models.CASCADE, related_name="physical_exposure_candidates",
    )
    location = models.ForeignKey(Location, on_delete=models.RESTRICT,
                                 related_name="physical_exposure_candidates")
    candidate_at = models.PositiveBigIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["run", "source_event", "recipient"], name="phys_candidate_once",
        )]
        indexes = [models.Index(
            fields=["run", "recipient", "candidate_at"], name="phys_candidate_owner_time",
        )]


class NoticeBoardPost(models.Model):
    """Audience-protected wording for one board selected by one manager request."""

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="notice_board_posts")
    decision_request = models.ForeignKey(
        DecisionRequest, on_delete=models.PROTECT, related_name="notice_board_posts",
    )
    source_report_event = models.ForeignKey(
        WorldEvent, on_delete=models.PROTECT, related_name="notice_board_posts_from_report",
    )
    posted_event = models.OneToOneField(
        WorldEvent, on_delete=models.PROTECT, related_name="notice_board_post_content",
    )
    board_id = models.CharField(max_length=80)
    audience = models.CharField(max_length=16)
    mode = models.CharField(max_length=16)
    claim_bundle_id = models.CharField(max_length=80)
    claim_ids = models.JSONField(default=list)
    text = models.CharField(max_length=512)
    phrase_ids = models.JSONField(default=list)
    published_at = models.PositiveBigIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["decision_request", "board_id"], name="notice_post_request_board_uq",
        )]
        indexes = [models.Index(
            fields=["run", "board_id", "published_at", "id"], name="notice_post_board_time_idx",
        )]


class PartyMealPlan(models.Model):
    class Status(models.TextChoices):
        PENDING = PartyMealPlanStatusName.PENDING.value, "Pending"
        FROZEN = PartyMealPlanStatusName.FROZEN.value, "Frozen"
        CANCELLED = PartyMealPlanStatusName.CANCELLED.value, "Cancelled"
        EXPIRED = PartyMealPlanStatusName.EXPIRED.value, "Expired"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="party_meal_plans")
    code = models.CharField(max_length=80)
    party_code = models.CharField(max_length=80)
    initiator = models.ForeignKey(Person, on_delete=models.PROTECT, related_name="initiated_meal_plans")
    service_window = models.CharField(max_length=24, choices=[
        (item.value, item.value.replace("_", " ").title()) for item in MealWindowName
        if item != MealWindowName.STAFF_BREAK
    ])
    opening_at = models.PositiveBigIntegerField()
    cohort_cutoff_at = models.PositiveBigIntegerField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    roster_evidence = models.ForeignKey(Evidence, on_delete=models.PROTECT,
                                        related_name="party_meal_plans")
    schedule_evidence = models.ForeignKey(Evidence, on_delete=models.PROTECT,
                                          related_name="scheduled_party_meal_plans")
    causal_event = models.ForeignKey(WorldEvent, on_delete=models.PROTECT,
                                     related_name="party_meal_plans")
    opened_event = models.ForeignKey(WorldEvent, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="opened_party_meal_plans")
    cancelled_event = models.ForeignKey(WorldEvent, on_delete=models.PROTECT, null=True, blank=True,
                                        related_name="cancelled_party_meal_plans")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "code"], name="unique_run_party_meal_plan_code"),
            models.UniqueConstraint(fields=["run", "party_code", "service_window", "opening_at"],
                                    name="one_party_meal_plan_per_party_window"),
        ]
        indexes = [models.Index(fields=["run", "status", "opening_at"])]


class PartyMealInvitation(models.Model):
    class Status(models.TextChoices):
        PENDING = PartyMealInvitationStatusName.PENDING.value, "Pending"
        ACCEPTED = PartyMealInvitationStatusName.ACCEPTED.value, "Accepted"
        DECLINED = PartyMealInvitationStatusName.DECLINED.value, "Declined"
        WITHDRAWN = PartyMealInvitationStatusName.WITHDRAWN.value, "Withdrawn"
        EXPIRED = PartyMealInvitationStatusName.EXPIRED.value, "Expired"
        CANCELLED = PartyMealInvitationStatusName.CANCELLED.value, "Cancelled"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="party_meal_invitations")
    plan = models.ForeignKey(PartyMealPlan, on_delete=models.CASCADE, related_name="invitations")
    code = models.CharField(max_length=80)
    recipient = models.ForeignKey(Person, on_delete=models.PROTECT, related_name="party_meal_invitations")
    causal_event = models.ForeignKey(WorldEvent, on_delete=models.PROTECT,
                                     related_name="party_meal_invitations")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    responded_at = models.PositiveBigIntegerField(null=True, blank=True)
    response_event = models.ForeignKey(WorldEvent, on_delete=models.PROTECT, null=True, blank=True,
                                       related_name="party_meal_invitation_responses")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "code"], name="unique_run_party_meal_invite_code"),
            models.UniqueConstraint(fields=["plan", "recipient"],
                                    name="one_party_meal_invitation_per_recipient"),
        ]
        indexes = [models.Index(fields=["run", "recipient", "status", "plan"])]
