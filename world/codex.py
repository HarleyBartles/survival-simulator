"""Typed meanings shared by the simulation engine and decision adapter."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr, field_validator,
                      model_serializer, model_validator)

from world.knowledge import (EvidencePredicate, KnownEvidence, KnownUnderstanding,
                             NoticeInterpretationProjection, NoticeObservationProjection)
from world.scenario_contract import (LIVE_START,
                                     MEAL_SLOT_CAPACITY_VALUES, MEAL_WINDOWS, SECONDS_PER_DAY)


PREVIOUS_CONTRACT_VERSION = 39
MIN_SUPPORTED_CONTRACT_VERSION = 36
CONTRACT_VERSION = 54
STAFF_ROOM_RELEASE_CONTRACT_VERSION = 37
STAFF_WORK_COMMITMENT_CONTRACT_VERSION = 39
STAFF_SLEEP_CONTRACT_VERSION = 45
STAFF_MEAL_CONTRACT_VERSION = 46
STAFF_MEAL_OPPORTUNITY_CONTRACT_VERSION = 53
CONTRACT_ID = "hotel-person-decision"

DEFAULT_MEAL_SLOT_CAPACITY = 4
DEFAULT_MEAL_PREPARATION_SECONDS = 15 * 60
DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS = 900
DEFAULT_PRE_SERVICE_MEAL_WAIT_LEAD_SECONDS = 3_600
PRE_SERVICE_MEAL_WAIT_LEAD_SECONDS_OPTIONS = (0, 900, 1_800, 3_600)


class PressureName(StrEnum):
    HUNGER = "hunger"
    THIRST = "thirst"
    FATIGUE = "fatigue"
    RECREATION = "recreation"
    DANGER = "danger"


class ActivityName(StrEnum):
    EAT = "eat"
    ORDER_STANDARD_MEAL = "order_standard_meal"
    CONSUME_STANDARD_MEAL = "consume_standard_meal"
    PRE_SERVICE_MEAL_WAIT = "pre_service_meal_wait"
    DRINK_WATER = "drink_water"
    TRAVEL_TO_WATER_SOURCE = "travel_to_water_source"
    REST = "rest"
    SLEEP = "sleep"
    WATCH_TV = "watch_tv"
    READ = "read"
    CHECK_NOTICE = "check_notice"
    PLAY_GAMES = "play_games"
    SHELTER = "shelter"


class MealWindowName(StrEnum):
    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"
    STAFF_BREAK = "staff_break"


class PartyMealPlanStatusName(StrEnum):
    PENDING = "pending"
    FROZEN = "frozen"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class PartyMealInvitationStatusName(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    WITHDRAWN = "withdrawn"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class PartyMealActionName(StrEnum):
    PROPOSE = "propose"
    ACCEPT = "accept"
    DECLINE = "decline"
    WITHDRAW = "withdraw"
    CANCEL = "cancel"


class ActivityStatusName(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_RESOURCE = "waiting_resource"
    WAITING_ACCESS = "waiting_access"
    COMPLETE = "complete"
    INTERRUPTED = "interrupted"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ActivityKindName(StrEnum):
    PERSONAL_ACTIVITY = "pursue_activity"
    STAFF_WORK = "staff_task"
    RECEPTION_INQUIRY = "reception_inquiry"


class ActivityStageName(StrEnum):
    TRAVEL = "travel"
    ACCESS_CHECK = "access_check"
    SERVICE = "service"


class ActivityFailureReason(StrEnum):
    OFFERING_UNAVAILABLE = "offering_unavailable"
    MEAL_WINDOW_CLOSED = "meal_window_closed"
    MEAL_SERVICE_UNAVAILABLE = "meal_service_unavailable"
    ROOM_ASSIGNMENT_CHANGED = "room_assignment_changed"
    BEDROOM_OCCUPANCY_FULL = "bedroom_occupancy_full"
    PHYSICAL_DOOR_LOCKED = "physical_door_locked"


class ActivityInterruptionReasonName(StrEnum):
    DECISION_SELECTED_OTHER_ACTIVITY = "decision_selected_other_activity"
    MEAL_SEAT_PATIENCE_EXPIRED = "meal_seat_patience_expired"
    DIRECT_SUPERVISOR_OFFER = "direct_supervisor_offer"


class ActivityResourceName(StrEnum):
    SEAT = "seat"


class ActivityWaitReasonName(StrEnum):
    MEAL_PREPARATION = "meal_preparation"
    SEATING = "seating"


class MealRequestStatusName(StrEnum):
    PENDING = "pending"
    PREPARING = "preparing"
    READY = "ready"
    SERVED = "served"
    CANCELLED = "cancelled"


class MealPreparationStatusName(StrEnum):
    PREPARING = "preparing"
    PAUSED = "paused"
    COMPLETE = "complete"
    FAILED = "failed"
    CANCELLED = "cancelled"


class MealServiceEventName(StrEnum):
    ORDER_PLACED = "meal_order_placed"
    WINDOW_CLOSED = "meal_service_window_closed"
    ORDER_ASSIGNED = "meal_order_assigned_to_cook"
    PREPARATION_STARTED = "meal_preparation_started"
    PREPARATION_PAUSED = "meal_preparation_paused"
    PREPARATION_BURNT = "meal_preparation_burnt"
    ORDER_READY = "meal_order_ready"
    SERVED = "meal_served"
    REQUEST_CANCELLED = "meal_request_cancelled"
    SEAT_QUEUE_JOINED = "meal_seat_queue_joined"
    SEAT_WAIT_EXPIRED = "meal_seat_wait_expired"
    TABLE_RELEASED = "restaurant_table_released"
    TABLE_ALLOCATION_COMMITTED = "restaurant_table_allocation_committed"
    TABLE_ALLOCATION_RELEASED = "restaurant_table_allocation_released"
    COHORT_CUTOFF_SET = "party_meal_cohort_cutoff_set"


class PartyMealEventName(StrEnum):
    CHECKIN_INFORMATION_PROVIDED = "guest_checkin_information_provided"
    PLAN_PROPOSED = "party_meal_plan_proposed"
    PLAN_PROPOSAL_SUPERSEDED = "party_meal_proposal_superseded"
    INVITATION_SENT = "party_meal_invitation_sent"
    INVITATION_ACCEPTED = "party_meal_invitation_accepted"
    INVITATION_DECLINED = "party_meal_invitation_declined"
    INVITATION_WITHDRAWN = "party_meal_invitation_withdrawn"
    INVITATION_RESPONSE_SUPERSEDED = "party_meal_invitation_response_superseded"
    PLAN_OPENING = "party_meal_plan_opening"
    PLAN_CANCELLED = "party_meal_plan_cancelled"
    CANCELLATION_DELIVERED = "party_meal_plan_cancellation_delivered"


class ScenarioEventName(StrEnum):
    RESTAURANT_MEAL_SERVICE_CLOSED = "restaurant_meal_service_closed"
    RESTAURANT_MEAL_SERVICE_REOPENED = "restaurant_meal_service_reopened"
    HEAD_CHEF_REPORTED_FOOD_STOCKOUT = "head_chef_reported_food_stockout"
    RECEPTION_INQUIRY_PROMPT = "reception_inquiry_prompt_injected"
    STAFF_ACCOMMODATION_POLICY_PROVIDED = "staff_accommodation_policy_provided"
    RESTAURANT_ENTRANCE_SECURED = "restaurant_entrance_secured"
    RESTAURANT_ENTRANCE_REOPENED = "restaurant_entrance_reopened"
    CONNECTION_DOOR_SECURED = "connection_door_secured"
    CONNECTION_DOOR_REOPENED = "connection_door_reopened"


class HousekeepingDemandEventName(StrEnum):
    GENERATION_DUE = "housekeeping_demand_generation_due"
    MISSED = "housekeeping_clean_missed"


class NoticeEventName(StrEnum):
    POSTED = "guest_notice_posted"
    GENERATION_FAILED = "guest_notice_generation_failed"
    READ = "guest_notice_read"
    BOARD_POSTED = "notice_board_posted"
    PASSAGE_ATTEMPTED = "restaurant_board_passage_attempted"
    OBSERVED = "notice_board_observed"
    RESTAURANT_ENTRANCE_SIGN_POSTED = "restaurant_entrance_sign_posted"
    RESTAURANT_ENTRANCE_SIGN_UPDATED = "restaurant_entrance_sign_updated"
    RESTAURANT_ENTRANCE_SIGN_READ = "restaurant_entrance_sign_read"


class ReceptionQuestionName(StrEnum):
    ROAD_STATUS = "road_status"
    STAFF_ACCOMMODATION = "staff_accommodation"
    STAFF_ROOM_TIME_SHARING = "staff_room_time_sharing"


class StaffRoomOfferActionName(StrEnum):
    ACCEPT = "accept"
    DECLINE = "decline"


class ReceptionInquiryStatusName(StrEnum):
    OPEN = "open"
    ANSWERED = "answered"


class ReceptionServiceRequestStatusName(StrEnum):
    QUEUED = "queued"
    IN_SERVICE = "in_service"
    DELIVERED = "delivered"
    ABANDONED = "abandoned"
    TIMED_OUT = "timed_out"


class ReceptionServiceWaitActionName(StrEnum):
    WAIT = "wait"
    LEAVE = "leave"


class ReceptionServiceEventName(StrEnum):
    INQUIRY_CREATED = "reception_inquiry_created"
    REQUEST_ARRIVED = "reception_request_arrived"
    REQUEST_QUEUED = "reception_request_queued"
    WAIT_SELECTED = "reception_wait_selected"
    SERVICE_STARTED = "reception_service_started"
    SERVICE_COMPLETED = "reception_service_completed"
    RESPONSE_DELIVERED = "reception_response_delivered"
    REQUEST_ABANDONED = "reception_request_abandoned"
    REQUEST_TIMED_OUT = "reception_request_timed_out"


class StaffAccommodationEventName(StrEnum):
    ROOM_ACCEPTED = "staff_room_offer_accepted"
    ROOM_DECLINED = "staff_room_offer_declined"
    ROOM_UNAVAILABLE = "staff_room_offer_unavailable"
    ROOM_EXPIRED = "staff_room_offer_expired"
    ROOM_RELEASED = "staff_room_released"
    ROOM_TRANSFERRED = "staff_room_allocation_transferred"


class StaffWorkCreationModeName(StrEnum):
    SCHEDULED = "scheduled"
    DEMAND_DRIVEN = "demand_driven"


class ActivityEventName(StrEnum):
    COMPLETED = "activity_completed"
    INTERRUPTED = "activity_interrupted"
    FAILED = "activity_failed"
    CANCELLED = "activity_cancelled"
    STARTED = "activity_started"
    RESUMED = "activity_resumed"
    STATE_CHANGED = "activity_state_changed"


class PersonHistoryEventName(StrEnum):
    INITIALIZED = "person_state_initialized"
    DEPARTED = "person_departed"
    ARRIVED = "person_arrived"


class DecisionEventName(StrEnum):
    APPLIED = "decision_applied"
    INTENTION_ABANDONED = "intention_abandoned"


class PressureDeferralEventName(StrEnum):
    REVIEW_DUE = "pressure_deferral_review_due"
    CLEARED = "pressure_deferral_cleared"


class SettingName(StrEnum):
    PRIVATE = "private"
    COMMUNAL = "communal"
    QUIET_PUBLIC = "quiet_public"
    DINING = "dining"
    STAFF_ONLY = "staff_only"


class ConditionName(StrEnum):
    WET = "wet"


class IntentionName(StrEnum):
    OBTAIN_FOOD = "obtain_food"
    QUENCH_THIRST = "quench_thirst"
    GET_WATER = "get_water"
    REST = "rest"
    RECREATION = "recreation"
    REDUCE_PERCEIVED_DANGER = "reduce_perceived_danger"
    HANDLE_MEAL_WAIT = "handle_meal_wait"
    HANDLE_NOTICE = "handle_notice"
    HANDLE_RECEPTION_COMMUNICATION = "handle_reception_communication"
    DO_WORK = "do_work"
    RESPOND_TO_TASK = "respond_to_task"
    HANDLE_ROOM_VISIT = "handle_room_visit"
    COORDINATE_PARTY_MEAL = "coordinate_party_meal"
    SEEK_RECEPTION_SERVICE = "seek_reception_service"
    ARRANGE_STAFF_ACCOMMODATION = "arrange_staff_accommodation"
    DEFER_PRESSURE = "defer_pressure"


class TraitName(StrEnum):
    COMPOSURE = "composure"
    RISK_TOLERANCE = "risk_tolerance"
    PATIENCE = "patience"
    SOCIAL_PREFERENCE = "social_preference"
    COOKING_SKILL = "cooking_skill"


class DepartmentName(StrEnum):
    MANAGEMENT = "management"
    FRONT_DESK = "front_desk"
    HOUSEKEEPING = "housekeeping"
    SECURITY = "security"
    KITCHEN = "kitchen"
    RESTAURANT_BAR = "restaurant_bar"
    MAINTENANCE = "maintenance"
    FIRST_AID = "first_aid"


class StaffJobName(StrEnum):
    HOTEL_MANAGER = "hotel_manager"
    DEPUTY_MANAGER = "deputy_manager"
    RECEPTIONIST = "receptionist"
    HOUSEKEEPER = "housekeeper"
    SECURITY_OFFICER = "security_officer"
    HEAD_CHEF = "head_chef"
    COOK = "cook"
    RESTAURANT_BAR_ATTENDANT = "restaurant_bar_attendant"
    MAINTENANCE_TECHNICIAN = "maintenance_technician"
    FIRST_AID_ATTENDANT = "first_aid_attendant"


class StaffFamilyName(StrEnum):
    MANAGEMENT = "management"
    RECEPTION = "reception"
    KITCHEN = "kitchen"
    RESTAURANT_BAR = "restaurant_bar"
    HOUSEKEEPING = "housekeeping"
    MAINTENANCE = "maintenance"
    SECURITY = "security"
    FIRST_AID = "first_aid"


class StaffShiftName(StrEnum):
    DAY = "day"
    OVERNIGHT = "overnight"
    COVERAGE_DAY = "coverage_day"
    COVERAGE_OVERNIGHT = "coverage_overnight"


class StaffDutyStateName(StrEnum):
    ON_SHIFT = "on_shift"
    OFF_SHIFT = "off_shift"
    BREAK_AVAILABLE = "break_available"


class StaffScheduleName(StrEnum):
    DAY_MANAGER = "day_manager"
    OVERNIGHT_DEPUTY = "overnight_deputy"
    COVERAGE_LATE_MANAGER = "coverage_late_manager"
    COVERAGE_LATE_DEPUTY = "coverage_late_deputy"
    DAY_RECEPTIONIST = "day_receptionist"
    DAY_HOUSEKEEPER = "day_housekeeper"
    DAY_SECURITY = "day_security"
    DAY_HEAD_CHEF = "day_head_chef"
    DAY_COOK_EARLY = "day_cook_early"
    DAY_COOK_LATE = "day_cook_late"
    OVERNIGHT_RECEPTIONIST = "overnight_receptionist"
    OVERNIGHT_SECURITY = "overnight_security"
    OVERNIGHT_COOK_EARLY = "overnight_cook_early"
    OVERNIGHT_COOK_LATE = "overnight_cook_late"
    R_DAY_HOTEL_MANAGER = "r_day_hotel_manager"
    R_SWING_DEPUTY = "r_swing_deputy"
    R_NIGHT_DEPUTY = "r_night_deputy"
    R_DAY_RECEPTION = "r_day_reception"
    R_SWING_RECEPTION = "r_swing_reception"
    R_NIGHT_RECEPTION = "r_night_reception"
    R_DAY_COOK = "r_day_cook"
    R_SWING_COOK = "r_swing_cook"
    R_OVERNIGHT_HEAD_CHEF = "r_overnight_head_chef"
    R_OVERNIGHT_COOK = "r_overnight_cook"
    R_DAY_RESTBAR = "r_day_restbar"
    R_SWING_RESTBAR = "r_swing_restbar"
    R_NIGHT_RESTBAR = "r_night_restbar"
    R_DAY_HOUSEKEEPER = "r_day_housekeeper"
    R_SWING_HOUSEKEEPER = "r_swing_housekeeper"
    R_NIGHT_HOUSEKEEPER = "r_night_housekeeper"
    R_DAY_MAINTENANCE = "r_day_maintenance"
    R_SWING_MAINTENANCE = "r_swing_maintenance"
    R_NIGHT_MAINTENANCE = "r_night_maintenance"
    R_DAY_SECURITY = "r_day_security"
    R_SWING_SECURITY = "r_swing_security"
    R_NIGHT_SECURITY = "r_night_security"
    R_DAY_FIRSTAID = "r_day_firstaid"
    R_SWING_FIRSTAID = "r_swing_firstaid"
    R_NIGHT_FIRSTAID = "r_night_firstaid"


class StaffScheduleEventName(StrEnum):
    SHIFT_STARTED = "staff_shift_started"
    SHIFT_ENDED = "staff_shift_ended"
    BREAK_OPENED = "staff_break_window_opened"
    BREAK_CLOSED = "staff_break_window_closed"


class StaffWorkName(StrEnum):
    KITCHEN_PREPARATION = "kitchen_preparation"
    GUEST_ROOM_CLEANING = "guest_room_cleaning"
    GUEST_NOTICE_POSTING = "guest_notice_posting"
    RECEPTION_SERVICE = "reception_service"


class NoticeClaimName(StrEnum):
    RESTAURANT_MEAL_SERVICE_UNAVAILABLE = "restaurant_meal_service_unavailable"
    HEAD_CHEF_REPORTED_FOOD_SHORTAGE = "head_chef_reported_food_shortage"
    REOPENING_TIME_UNKNOWN = "reopening_time_unknown"


class NoticeIntentName(StrEnum):
    STATUS_ONLY = "status_only"
    STATUS_AND_SOURCE = "status_and_source"
    STATUS_SOURCE_AND_UNKNOWN_REOPENING = "status_source_and_unknown_reopening"


class NoticeReadReasonName(StrEnum):
    BREAKFAST_STATUS_UNCERTAIN = "breakfast_status_uncertain"
    SERVICE_CAUSE_OR_REOPENING_UNCERTAIN = "service_cause_or_reopening_uncertain"


NOTICE_BOARD_ID = "reception-information-board"
NOTICE_READING_SECONDS = 60


class NoticeBoardId(StrEnum):
    RECEPTION = "reception-information-board"
    RESTAURANT_ENTRANCE = "restaurant-public-entrance-board"
    STAFFROOM = "staffroom-information-board"


class NoticeAudience(StrEnum):
    PUBLIC = "public"
    STAFF = "staff"


class NoticeDistributionMode(StrEnum):
    NONE = "none"
    MIRROR = "mirror"
    PER_BOARD = "per_board"


NOTICE_BOARD_DEFINITIONS = {
    NoticeBoardId.RECEPTION: {"location_code": "reception", "audience": NoticeAudience.PUBLIC},
    NoticeBoardId.RESTAURANT_ENTRANCE: {
        "edge": ("corridor-f0", "restaurant"), "audience": NoticeAudience.PUBLIC,
    },
    NoticeBoardId.STAFFROOM: {"location_code": "staff-room", "audience": NoticeAudience.STAFF},
}


NOTICE_INTENT_LABELS = {
    NoticeIntentName.STATUS_ONLY: "Service status only",
    NoticeIntentName.STATUS_AND_SOURCE: "Service status and the kitchen food shortage",
    NoticeIntentName.STATUS_SOURCE_AND_UNKNOWN_REOPENING: (
        "Service status, the kitchen food shortage, and no known reopening time"
    ),
}
NOTICE_CLAIM_BUNDLES = {
    NoticeIntentName.STATUS_ONLY: (NoticeClaimName.RESTAURANT_MEAL_SERVICE_UNAVAILABLE,),
    NoticeIntentName.STATUS_AND_SOURCE: (
        NoticeClaimName.RESTAURANT_MEAL_SERVICE_UNAVAILABLE,
        NoticeClaimName.HEAD_CHEF_REPORTED_FOOD_SHORTAGE,
    ),
    NoticeIntentName.STATUS_SOURCE_AND_UNKNOWN_REOPENING: (
        NoticeClaimName.RESTAURANT_MEAL_SERVICE_UNAVAILABLE,
        NoticeClaimName.HEAD_CHEF_REPORTED_FOOD_SHORTAGE,
        NoticeClaimName.REOPENING_TIME_UNKNOWN,
    ),
}
NOTICE_CLAIM_TEXT = {
    NoticeClaimName.RESTAURANT_MEAL_SERVICE_UNAVAILABLE: (
        "The restaurant cannot serve breakfast."
    ),
    NoticeClaimName.HEAD_CHEF_REPORTED_FOOD_SHORTAGE: (
        "The kitchen has run out of food."
    ),
    NoticeClaimName.REOPENING_TIME_UNKNOWN: "No restock or reopening time is known.",
}


class StaffWorkTargetScopeName(StrEnum):
    FIXED_LOCATION = "fixed_location"
    GUEST_ROOMS = "guest_rooms"


class StaffWorkStatusName(StrEnum):
    SCHEDULED = "scheduled"
    AVAILABLE = "available"
    OFFERED = "offered"
    CLAIMED = "claimed"
    PAUSED = "paused"
    COMPLETE = "complete"
    FAILED = "failed"
    EXPIRED = "expired"


class StaffWorkActionName(StrEnum):
    ACCEPT = "accept"
    RESUME = "resume"
    RELEASE = "release"
    DEFER = "defer"


class StaffWorkCommitmentName(StrEnum):
    SHIFT_DUTY = "shift_duty"
    VOLUNTARY = "voluntary"


class StaffTaskOfferActionName(StrEnum):
    OFFER = "offer"
    ACCEPT = "accept"
    DECLINE = "decline"


class StaffTaskOfferConflictName(StrEnum):
    TASK_UNAVAILABLE = "task_unavailable"
    RECIPIENT_NOT_DIRECT_REPORT = "recipient_not_direct_report"
    RECIPIENT_JOB_INELIGIBLE = "recipient_job_ineligible"
    OFFER_NOT_PENDING = "offer_not_pending"
    RECIPIENT_ALREADY_OWNS_WORK = "recipient_already_owns_work"
    RECIPIENT_BUSY = "recipient_busy"
    TASK_UNREACHABLE = "task_unreachable"
    STAFF_OFF_SHIFT = "staff_off_shift"
    OFFERER_OFF_SHIFT = "offerer_off_shift"
    INSUFFICIENT_SHIFT_TIME = "insufficient_shift_time"
    WORK_COMMITMENT_CHANGED = "work_commitment_changed"


class StaffTaskOfferExpiryOutcomeName(StrEnum):
    RETURNED_TO_AVAILABLE = "returned_to_available"
    TASK_EXPIRED = "task_expired"


class StaffWorkOfferStatusName(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    EXPIRED = "expired"
    UNAVAILABLE = "unavailable"


class RoomVisitResponseActionName(StrEnum):
    ALLOW = "allow"
    REFUSE = "refuse"
    IGNORE = "ignore"


class RoomVisitAccessActionName(StrEnum):
    USE_KEY = "use_key"
    LEAVE = "leave"


class RoomVisitStatusName(StrEnum):
    PENDING = "pending"
    RESOLVED = "resolved"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class RoomVisitPurposeName(StrEnum):
    GUEST_ROOM_CLEANING = "guest_room_cleaning"


class RoomVisitResponseStatusName(StrEnum):
    PENDING = "pending"
    ALLOWED = "allowed"
    REFUSED = "refused"
    IGNORED = "ignored"


class HousekeepingCleaningResponseActionName(StrEnum):
    ALLOW_CLEANING = "allow_cleaning"
    ASK_TO_LEAVE = "ask_to_leave"
    LET_FINISH = "let_finish"


class RoomVisitEventName(StrEnum):
    ARRIVED = "room_visit_arrived"
    REQUESTED = "room_visit_requested"
    RESPONSE_RECORDED = "room_visit_response_recorded"
    DEADLINE_REACHED = "room_visit_deadline_reached"
    CLEANING_STARTED = "room_cleaning_started"
    REFUSED = "room_visit_refused"
    SKIPPED = "room_visit_skipped"
    KEY_USED = "room_visit_key_used"
    ACCESS_BLOCKED = "room_visit_access_blocked"


class StaffWorkEventName(StrEnum):
    AVAILABLE = "staff_task_available"
    ACCEPTED = "staff_task_accepted"
    DEFERRED = "staff_task_deferred"
    PAUSED = "staff_task_paused"
    RESUMED = "staff_task_resumed"
    RELEASED = "staff_task_released"
    COMPLETED = "staff_task_completed"
    FAILED = "staff_task_failed"
    CLAIM_CONFLICT = "staff_task_claim_conflict"
    REVIEW_DUE = "staff_task_review_due"
    EXPIRED = "staff_task_expired"
    OFFER_CREATED = "staff_task_offer_created"
    OFFER_ACCEPTED = "staff_task_offer_accepted"
    OFFER_DECLINED = "staff_task_offer_declined"
    OFFER_EXPIRED = "staff_task_offer_expired"
    CATEGORY_OFFER_EXPIRED = "staff_work_category_offer_expired"


class TypedModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


NormalizedScalar = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
SignedPressureEffect = Annotated[float, Field(ge=-1, le=1, allow_inf_nan=False)]


class PressureDefinition(TypedModel):
    meaning: str
    zero: str
    one: str
    offers_at: NormalizedScalar
    growth_per_hour: float = Field(ge=0, allow_inf_nan=False)
    model_field: str


class PressureDeferralPolicy(TypedModel):
    first_review_seconds: int = Field(gt=0, strict=True)
    repeated_review_multiplier: int = Field(ge=1, strict=True)
    maximum_review_seconds: int = Field(gt=0, strict=True)


class PressureDeferralState(TypedModel):
    review_at: int | None = Field(default=None, ge=0, strict=True)
    repeat_count: int = Field(default=0, ge=0, strict=True)
    causal_decision_id: int | None = Field(default=None, gt=0, strict=True)


class PressureDeferralOption(TypedModel):
    id: str
    kind: Literal["pressure_deferral"]
    pressure: PressureName
    review_at: int = Field(gt=0, strict=True)
    review_interval_seconds: int = Field(gt=0, strict=True)
    reason: str
    label: str
    estimated_duration_seconds: Literal[0] = 0


PRESSURE_DEFERRAL_POLICY = PressureDeferralPolicy(
    first_review_seconds=900,
    repeated_review_multiplier=2,
    maximum_review_seconds=14_400,
)


def pressure_deferral_review_interval(repeat_count):
    interval = PRESSURE_DEFERRAL_POLICY.first_review_seconds
    while repeat_count > 0 and interval < PRESSURE_DEFERRAL_POLICY.maximum_review_seconds:
        interval = min(interval * PRESSURE_DEFERRAL_POLICY.repeated_review_multiplier,
                       PRESSURE_DEFERRAL_POLICY.maximum_review_seconds)
        repeat_count -= 1
    return interval


class ActivityContextEligibility(TypedModel):
    role: Literal["guest", "staff"]
    settings: list[SettingName] = Field(min_length=1)


class MealServiceRequirement(TypedModel):
    guest_location_code: str
    staff_location_code: str
    staff_window: Literal[MealWindowName.STAFF_BREAK] = MealWindowName.STAFF_BREAK
    requires_staff_break: StrictBool = True


class ActivityDefinition(TypedModel):
    pressure: PressureName
    duration_seconds: int = Field(gt=0, strict=True)
    duration_min_seconds: int | None = Field(default=None, gt=0, strict=True)
    duration_max_seconds: int | None = Field(default=None, gt=0, strict=True)
    effect: dict[PressureName, SignedPressureEffect]
    shared_resource: ActivityResourceName | None = None
    may_precede_due_work: StrictBool = False
    ongoing_effects_per_hour: dict[PressureName, SignedPressureEffect] = Field(default_factory=dict)
    eligible_contexts: list[ActivityContextEligibility] = Field(min_length=1)
    meal_service: "MealServiceRequirement | None" = None
    local_only: StrictBool = False
    requires_staff_break_in_staff_space: StrictBool = False
    interruptible_by_decision: StrictBool = False
    interruptible_wait_reasons: list[ActivityWaitReasonName] = Field(default_factory=list)
    discretionary: StrictBool = False
    verb: str
    local_label: str
    remote_label: str

    @model_validator(mode="after")
    def valid_duration_range(self):
        if (self.duration_min_seconds is None) != (self.duration_max_seconds is None):
            raise ValueError("activity duration range must define both bounds")
        if (self.duration_min_seconds is not None
                and self.duration_min_seconds > self.duration_max_seconds):
            raise ValueError("activity duration range minimum must not exceed its maximum")
        return self


class MealServiceWindowDefinition(TypedModel):
    label: str
    start_seconds: StrictInt = Field(ge=0, lt=SECONDS_PER_DAY)
    end_seconds: StrictInt = Field(gt=0, le=SECONDS_PER_DAY)
    meaning: str

    @model_validator(mode="after")
    def positive_window(self):
        if self.start_seconds >= self.end_seconds:
            raise ValueError("meal service window must start before it ends")
        return self


MEAL_SERVICE_WINDOWS = {
    MealWindowName(name): MealServiceWindowDefinition(
        label=name.title(), start_seconds=window[0], end_seconds=window[1],
        meaning=f"Guest meal service is open from {window[0] // 3600:02}:{window[0] % 3600 // 60:02} "
                f"to {window[1] // 3600:02}:{window[1] % 3600 // 60:02}.",
    )
    for name, window in MEAL_WINDOWS
}


def meal_window_at(simulation_time: int, meal_windows=None) -> MealWindowName | None:
    """Return the active guest meal window; windows include start and exclude end."""
    clock_time = simulation_time % SECONDS_PER_DAY
    windows = MEAL_SERVICE_WINDOWS if meal_windows is None else meal_windows
    return next((MealWindowName(name) for name, window in windows.items()
                 if getattr(window, "start_seconds", window.get("start_seconds")
                            if isinstance(window, dict) else None) <= clock_time
                 < getattr(window, "end_seconds", window.get("end_seconds")
                           if isinstance(window, dict) else None)), None)


def next_meal_opening_after(simulation_time: int, meal_windows=None):
    """Return the next guest meal opening as (absolute time, window), strictly after now."""
    windows = MEAL_SERVICE_WINDOWS if meal_windows is None else meal_windows
    day_start = simulation_time - simulation_time % SECONDS_PER_DAY
    openings = []
    for raw_name, window in windows.items():
        name = MealWindowName(raw_name)
        if name == MealWindowName.STAFF_BREAK:
            continue
        start = getattr(window, "start_seconds", window.get("start_seconds")
                        if isinstance(window, dict) else None)
        opening = day_start + start
        if opening <= simulation_time:
            opening += SECONDS_PER_DAY
        openings.append((opening, name))
    return min(openings, default=None)


class SettingDefinition(TypedModel):
    meaning: str
    privacy: NormalizedScalar
    social_opportunity: NormalizedScalar


class TraitDefinition(TypedModel):
    meaning: str
    zero: str
    one: str
    mechanical_effect: str


class StaffJobDefinition(TypedModel):
    title: str
    department: DepartmentName


class StaffShiftDefinition(TypedModel):
    label: str
    meaning: str
    start_seconds: StrictInt = Field(ge=0, lt=SECONDS_PER_DAY)
    end_seconds: StrictInt = Field(ge=0, lt=SECONDS_PER_DAY)
    bootstrap_hotel_arrival_window: tuple[StrictInt, StrictInt]
    bootstrap_wake_window: tuple[StrictInt, StrictInt] | None = None
    bootstrap_meal_window: tuple[StrictInt, StrictInt]

    @model_validator(mode="after")
    def nonzero_shift(self):
        if self.start_seconds == self.end_seconds:
            raise ValueError("staff shift must have a nonzero duration")
        if self.start_seconds > self.end_seconds and self.bootstrap_wake_window is None:
            raise ValueError("overnight staff shift requires a bootstrap wake window")
        windows = [("arrival", self.bootstrap_hotel_arrival_window),
                   ("meal", self.bootstrap_meal_window)]
        if self.bootstrap_wake_window is not None:
            windows.append(("wake", self.bootstrap_wake_window))
        for name, window in windows:
            if (len(window) != 2 or window[0] < 0 or window[0] >= window[1]
                    or window[1] > SECONDS_PER_DAY):
                raise ValueError(f"staff bootstrap {name} window must have positive duration")
        return self


class StaffScheduleDefinition(TypedModel):
    shift: StaffShiftName
    job_code: StaffJobName
    break_start_seconds: StrictInt = Field(ge=0, lt=SECONDS_PER_DAY)
    break_end_seconds: StrictInt = Field(gt=0, le=SECONDS_PER_DAY)
    break_meaning: str = "Optional scheduled time for pressure-backed personal activities; never a forced break."

    @model_validator(mode="after")
    def valid_break_window(self):
        if self.break_start_seconds >= self.break_end_seconds:
            raise ValueError("staff break window must start before it ends within one day")
        if self.break_end_seconds - self.break_start_seconds != 60 * 60:
            raise ValueError("staff break opportunity must be one hour")
        return self


class StaffWorkDefinition(TypedModel):
    meaning: str
    eligible_jobs: tuple[StaffJobName, ...]
    target_scope: StaffWorkTargetScopeName
    location_code: str | None = None
    duration_seconds: int = Field(gt=0, strict=True)
    review_interval_seconds: int = Field(gt=0, strict=True)
    creation_mode: StaffWorkCreationModeName = StaffWorkCreationModeName.SCHEDULED
    demand_expiry_seconds: int | None = Field(default=None, gt=0, strict=True)
    first_available_at: int = Field(default=LIVE_START, ge=0, strict=True)
    recurrence_interval_seconds: int | None = Field(default=None, gt=0, strict=True)
    occurrence_count: int | None = Field(default=None, gt=0, strict=True)
    allow_off_shift_volunteer: StrictBool = True
    completion_outcome: str

    @model_validator(mode="after")
    def target_definition_matches_scope(self):
        if self.creation_mode == StaffWorkCreationModeName.DEMAND_DRIVEN:
            if (self.demand_expiry_seconds is None or self.recurrence_interval_seconds is not None
                    or self.occurrence_count is not None):
                raise ValueError("demand-driven work cannot declare recurring occurrences")
        elif (self.demand_expiry_seconds is not None
              or self.recurrence_interval_seconds is None or self.occurrence_count is None):
            raise ValueError("scheduled work requires recurrence and occurrence count")
        if (self.target_scope == StaffWorkTargetScopeName.FIXED_LOCATION
                and not self.location_code):
            raise ValueError("fixed-location staff work requires a location code")
        if (self.target_scope == StaffWorkTargetScopeName.GUEST_ROOMS
                and self.location_code is not None):
            raise ValueError("guest-room staff work cannot also declare a fixed location")
        return self


class StaffSupervisor(TypedModel):
    id: str
    name: str
    job_code: StaffJobName


class StaffDirectReportContext(TypedModel):
    id: str
    name: str
    job_code: StaffJobName


class StaffProfile(TypedModel):
    job_code: StaffJobName
    title: str
    department: DepartmentName
    reports_to: StaffSupervisor | None = None
    schedule_code: StaffScheduleName | None = None
    shift_code: StaffShiftName | None = None
    duty_state: StaffDutyStateName | None = None
    remaining_shift_seconds: StrictInt | None = Field(default=None, ge=0)
    break_start_seconds: StrictInt | None = Field(default=None, ge=0, lt=SECONDS_PER_DAY)
    break_end_seconds: StrictInt | None = Field(default=None, gt=0, le=SECONDS_PER_DAY)

    @model_validator(mode="after")
    def catalog_values_match_job(self):
        definition = STAFF_JOB_DEFINITIONS[self.job_code]
        if self.title != definition.title or self.department != definition.department:
            raise ValueError("staff title and department must match the canonical job catalog")
        schedule_fields = (self.schedule_code, self.shift_code, self.duty_state,
                           self.remaining_shift_seconds)
        if any(value is not None for value in schedule_fields) and any(value is None for value in schedule_fields):
            raise ValueError("staff schedule context must include schedule, shift, duty state and remaining time")
        if self.schedule_code is not None:
            schedule = STAFF_SCHEDULE_DEFINITIONS[self.schedule_code]
            if schedule.job_code != self.job_code or schedule.shift != self.shift_code:
                raise ValueError("staff schedule context must match the catalogued job and shift")
        if ((self.break_start_seconds is None) != (self.break_end_seconds is None)
                or (self.break_start_seconds is not None
                    and self.break_start_seconds >= self.break_end_seconds)):
            raise ValueError("staff break schedule context must be a valid interval")
        return self


class ConditionDefinition(TypedModel):
    type: Literal["boolean"]
    meaning: str
    effect: str


class IntentionDefinition(TypedModel):
    pressure: PressureName | None = None
    label: str
    meaning: str


CODEX = {
    "need": "A changing condition that can create pressure for an action.",
    "pressure": "A normalized urgency scalar from 0 (no current pressure) to 1 (highest defined urgency); intermediate values are model intensity, not probability.",
    "pressure_rate": "A signed pressure change per simulated hour. While an activity is running, its ongoing effect is added to the pressure's baseline growth rate.",
    "pressure_deferral": "A person's purposeful choice to postpone one eligible pressure activity until a scheduled review; it does not move the person, interrupt current activity, satisfy the pressure, or imply a generic wait.",
    "trait": "A normalized, stable profile scalar whose zero and one meanings are defined per trait; it informs choice and is not a probability.",
    "setting_scalar": "A normalized model value from 0 (none) to 1 (highest defined level); it describes a setting, not a probability.",
    "privacy": "A normalized setting scalar: 0 means no privacy and 1 means full privacy.",
    "social_opportunity": "A normalized setting scalar: 0 means no social opportunity and 1 means the highest modeled opportunity.",
    "activity_effect": "A signed change to a normalized pressure applied once when an activity completes; the resulting pressure is clamped to 0 through 1.",
    "eligible_activity_context": "A role and setting pair in which an activity may be offered; physical location access alone does not grant permission to use every activity there.",
    "activity_shared_resource": "A typed scarce facility an activity must claim while using it; no declared resource means no shared queue.",
    "seat": "One physical place at a dining table, held from seating and order placement through meal completion.",
    "meal_request": "One person's meal order, created atomically with their seat claim after reaching service; it remains tied to that eater and supplies no other person.",
    "party_meal_plan": "One guest's time-bounded proposal to coordinate a named meal window; it records shared intent but does not choose another person's meal or reserve a table.",
    "party_meal_invitation": "A private, source-linked request for one guest to accept or decline a proposed shared meal before it opens; no response expires at opening.",
    "party_roster": "This guest's source-linked understanding of which named guests share their check-in party; the persisted grouping alone is not personal knowledge or dining consent.",
    "meal_service_schedule": "Meal service opening and closing times provided to this guest by hotel check-in information, with simulated seconds from the day's start.",
    "party_meal_response": "This recipient's own accepted, declined or withdrawn response to one source-linked meal invitation.",
    "party_meal_plan_opening": "The named meal plan's opening boundary and this recipient's own invitation status; it does not disclose other recipients' responses.",
    "party_meal_plan_cancellation": "A direct notice to an invited participant that the initiator cancelled the pending shared-meal plan.",
    "activity_ongoing_effect": "An additional signed per-hour pressure change applied only while the activity is in its running service phase; it is added to baseline pressure growth and is separate from completion effects.",
    "simulation_time": "Integer simulated seconds since Day 1 00:00, never wall time; 64,800 seconds is Day 1 18:00.",
    "evidence": "A source-attributed record available to one person; learned time is distinct from the world time it describes.",
    "evidence_kind": "Observed, reported, experienced, or generated evidence describes how this person acquired the record.",
    "activity_outcome": "A person's own completed, failed, or interrupted timed activity; its value identifies the activity and outcome and includes a target or reason only when the source event establishes it.",
    "activity_interruption": "The person's currently open activity, including its status, stage and remaining time, when a newly selected eligible action will interrupt it.",
    "activity_outcome_value": "A JSON object with activity_code, outcome (completed, failed, or interrupted), and target_location_code; reason_code is included only when the source event identifies a reason the owner experienced. A meal-seat patience expiry also includes the elapsed wait in wait_duration_seconds and the originating service_window_code.",
    "sleep": "A guest activity in the guest's assigned bedroom that lasts a seeded 6-9 simulated hours, restores fatigue at 0.072 per hour, and is not interrupted by ordinary need thresholds.",
    "staff_accommodation_outcome": "This staff member's own reception offer response and resulting room availability or exclusive run-long bedroom allocation.",
    "notice_interpretation": "This guest's own source-linked understanding of a posted notice after an explicit read; it records an uncertain interpretation, not verified notice truth.",
    "notice_observation": "This person's source-linked sighting of an audience-eligible current notice at its physical board; it does not expose text, record a read, establish interpretation, or create belief.",
    "restaurant_entrance_sign_read": "This person's explicit reading of the public restaurant entrance sign and the exact text/state it displayed; it does not prove a bystander's observation, an interpretation or belief, or the person's choice to attempt passage.",
    "meal_seat_patience_expired": "This person's bounded wait for a meal seat ended before a seat opened. The wait did not create a meal order or satisfy hunger; its duration and service window come from the source event.",
    "room_visit_request": "A time-bounded housekeeping request to enter a named guest room for a stated purpose; it is delivered only to its requester and each actual occupant and does not imply permission or establish occupancy.",
    "room_visit_response": "This person's private allow, refuse, or ignore choice for a delivered room-entry request; silence or an unanswered timeout is not a response and reveals no other occupant's choice.",
    "room_visit_result": "A refusal, timeout, or all-occupants-allowed outcome explicitly delivered to the housekeeper; it does not identify private individual responses unless the source event does.",
    "understanding": "A person-specific projection of time-scoped claims from their own evidence; it preserves support, disagreement, and explicit correction without asserting world truth.",
    "claim_status": "Consistent means all eligible sources for this time-scoped claim agree; disputed means they conflict; corrected means an explicit source-linked correction changed this person's view. None of these statuses asserts world truth.",
    "evidence_correction": "A new evidence record explicitly supersedes one earlier evidence record for the same subject and predicate; the original record remains available.",
    "intention": "A person's current broad purpose, distinct from its concrete activity. Its pressure and feasible options determine whether it remains supported; it grants no hidden knowledge or physical ability.",
    "opportunity": "An engine-verified action that can address a current pressure or duty.",
    "known_location": "A hotel location this person knows about; knowledge is separate from a route or permission to enter.",
    "reachable_location": "A location connected by a currently available hotel route from the person's current position.",
    "option": "A specific opportunity eligible for this person now and offered to Jev.",
    "activity": "Timed engine work that carries out a selected option and can be interrupted.",
    "activity_kind": "Personal pressure-backed activity or accepted staff work; each is timed through the shared lifecycle.",
    "staff_work_definition": "A typed recurring work pattern describing eligible jobs, location, timing, duration, review interval, and completion meaning.",
    "staff_task": "One scheduled occurrence of staff work with current availability, optional single owner, status, expiry, and causal source.",
    "staff_task_action": "Accept claims an available task; resume restarts its paused activity; release clears its owner; defer retains ownership until a declared review time.",
    "staff_task_status": "Scheduled, available, offered, claimed, paused, complete, failed, or expired; claimed and paused tasks have exactly one owner; offered tasks have one recipient and no owner.",
    "staff_task_offer": "A time-bounded supervisor offer for an existing due task; it reserves the task but does not transfer ownership until the recipient accepts.",
    "staff_task_offer_action": "Offer reserves due eligible work for one direct report; accept claims it; decline releases the reservation without claiming it.",
    "staff_task_offer_commitment": "An accepted offer records scheduled shift duty or voluntary off-shift help; voluntary help never counts toward scheduled coverage.",
    "staff_task_offer_conflict_reason": "A stable cause explaining why a frozen offer or response could not change the task.",
    "staff_task_offer_expiry_outcome": "An expired offer either returns its task to the available pool or expires it at the task deadline.",
    "direct_report": "A direct report's stable identity and catalogued job eligibility; it includes no live location, activity, needs, health, or private knowledge.",
    "facility": "A place feature that makes one or more typed activities possible.",
    "setting": "A codex-defined description of privacy and social opportunity at a location.",
    "outcome": "The recorded result of resolving an activity or event.",
    "observation": "A fact a person directly perceived; being nearby is not proof they noticed it.",
    "report": "A sourced claim received from another person; it is not direct observation.",
    "staff_profile": "A staff member's own catalogued job and department, with direct-supervisor identity when relevant to the decision; it grants no access, trust, hidden knowledge, task acceptance, or information about other workers' live state.",
    "staff_schedule": "This person's own canonical shift assignment, current duty state and remaining scheduled shift time; it exposes no coworker's roster or current state.",
    "staff_duty_state": "Off shift means the scheduled shift is not active; on shift means work time is active; break available means the person's scheduled voluntary break window is open. A break is never forced.",
    "remaining_shift_seconds": "Seconds remaining until this person's scheduled shift ends; absent while off duty.",
    "staff_work_commitment": "Shift duty is real, suitable work accepted during a scheduled shift; voluntary help is a choice to take outstanding work while off duty and does not count as scheduled coverage.",
    "allow_off_shift_volunteer": "Whether this typed work definition can be accepted as voluntary help while the worker is off shift.",
    "may_precede_due_work": "A typed activity policy allowing one bounded pressure or safety action to happen before already-due shift work; the worker is reconsidered at that activity's expected completion.",
    "staff_work_demand": "A person-scoped aggregate of queued orders and current cook-slot capacity, including oldest wait age and preparation time; it contains no diner identities or private need values.",
    "reception_inquiry": "A guest-owned unresolved question that can ground asking reception; the provider sees the question and reason, not the answer or other guests' requests.",
    "staff_accommodation_policy": "You were told that staffed reception can arrange a personal staff bedroom; this does not tell you which rooms are available.",
    "staff_room_offer": "A room personally offered to this staff member by reception; the offer does not grant access until accepted and current eligibility is rechecked.",
    "reception_service_request": "One durable queue attempt for a reception inquiry; leaving or timing out closes the attempt but leaves the question unresolved until a reply is delivered.",
    "reception_queue_observation": "A requester's own snapshot of visible reception busyness and people ahead; it does not reveal identities, private state, or later queue changes.",
    "reception_wait": "A purposeful wait for this person's own reception request, bounded by a patience deadline and distinct from meal-seat waiting.",
    "reception_report": "The latest source-linked road report a receptionist personally knows, with its effective time; it is not proof of current road truth.",
    "meal_slot_capacity": "Maximum number of separate meal orders one cook can prepare concurrently while committed to an accepted kitchen task.",
    "meal_preparation_seconds": "Simulated seconds each separate meal order takes to prepare; this is independent of cook slot count and provider latency.",
    "staff_break_activity": "A fatigue or recreation activity in a staff-only setting that an on-shift employee may choose only while their break window is open; this does not interrupt active work.",
    "meal_service_window": "A half-open simulated-time period when guest meal service accepts new requests; staff meals use the person's own scheduled break window.",
    "job_code": "The stable identifier for a role in the canonical staff job catalog; its display title and department are derived from that catalog.",
    "department": "The organizational area assigned by the canonical staff job catalog; it does not imply additional authority or room access.",
    "reports_to": "The named direct supervisor this staff member knows; it does not include coworkers or subordinate state.",
}

PRESSURE_DEFINITIONS = {
    PressureName.HUNGER: PressureDefinition(meaning="Unmet need for food", zero="No current hunger pressure",
                                            one="Highest defined hunger urgency", offers_at=0.3,
                                            growth_per_hour=0.055, model_field="hunger"),
    PressureName.THIRST: PressureDefinition(meaning="Unmet need for non-alcoholic drink",
                                            zero="No current thirst pressure",
                                            one="Highest defined thirst urgency", offers_at=0.25,
                                            growth_per_hour=0.06, model_field="thirst"),
    PressureName.FATIGUE: PressureDefinition(meaning="Need for sleep or rest",
                                            zero="No current fatigue pressure",
                                            one="Highest defined fatigue urgency", offers_at=0.45,
                                            growth_per_hour=0.035, model_field="fatigue"),
    PressureName.RECREATION: PressureDefinition(meaning="Need for leisure or social diversion",
                                               zero="No current recreation pressure",
                                               one="Highest defined recreation urgency", offers_at=0.45,
                                               growth_per_hour=0.05, model_field="recreation"),
    PressureName.DANGER: PressureDefinition(meaning="Danger this person has perceived",
                                           zero="No perceived danger", one="Highest defined perceived threat",
                                           offers_at=0.2, growth_per_hour=0, model_field="perceived_danger"),
}

ACTIVITY_DEFINITIONS = {
    ActivityName.ORDER_STANDARD_MEAL: ActivityDefinition(
        pressure=PressureName.HUNGER, duration_seconds=1, effect={},
        eligible_contexts=[ActivityContextEligibility(role="guest", settings=[SettingName.DINING]),
                           ActivityContextEligibility(role="staff", settings=[SettingName.DINING])],
        verb="Get a standard meal", local_label="Get a meal at the restaurant",
        remote_label="Get a meal at {location}",
    ),
    ActivityName.CONSUME_STANDARD_MEAL: ActivityDefinition(
        pressure=PressureName.HUNGER, duration_seconds=1,
        effect={PressureName.HUNGER: -0.75},
        eligible_contexts=[ActivityContextEligibility(role="guest", settings=[SettingName.DINING]),
                           ActivityContextEligibility(role="staff", settings=[SettingName.DINING])],
        verb="Eat the prepared meal", local_label="Eat the prepared meal",
        remote_label="Eat the prepared meal at {location}",
    ),
    ActivityName.EAT: ActivityDefinition(pressure=PressureName.HUNGER, duration_seconds=600,
                                         effect={PressureName.HUNGER: -0.75}, verb="Eat",
                                         shared_resource=ActivityResourceName.SEAT,
                                         interruptible_wait_reasons=[ActivityWaitReasonName.SEATING],
                                         meal_service=MealServiceRequirement(
                                             guest_location_code="restaurant",
                                             staff_location_code="staff-room",
                                         ),
                                         eligible_contexts=[
                                             ActivityContextEligibility(role="guest", settings=[SettingName.DINING]),
                                             ActivityContextEligibility(role="staff", settings=[SettingName.STAFF_ONLY]),
                                         ],
                                         local_label="Eat here", remote_label="Eat at {location}"),
    ActivityName.PRE_SERVICE_MEAL_WAIT: ActivityDefinition(
        pressure=PressureName.HUNGER, duration_seconds=1, effect={},
        eligible_contexts=[
            ActivityContextEligibility(role="guest", settings=[SettingName.DINING]),
            ActivityContextEligibility(role="staff", settings=[SettingName.DINING]),
        ],
        verb="Wait for meal service", local_label="Travel to the restaurant and wait for opening",
        remote_label="Travel to {location} and wait for meal service",
    ),
    ActivityName.DRINK_WATER: ActivityDefinition(pressure=PressureName.THIRST, duration_seconds=5,
                                                 effect={PressureName.THIRST: -1.0}, local_only=True,
                                                 may_precede_due_work=True,
                                                 eligible_contexts=[
                                                     ActivityContextEligibility(
                                                         role="guest", settings=[SettingName.PRIVATE,
                                                                                 SettingName.COMMUNAL,
                                                                                 SettingName.DINING]),
                                                     ActivityContextEligibility(
                                                         role="staff", settings=[SettingName.COMMUNAL,
                                                                                 SettingName.DINING,
                                                                                 SettingName.STAFF_ONLY]),
                                                 ],
                                                 verb="Drink water", local_label="Drink water here",
                                                 remote_label="Drink water at {location}"),
    ActivityName.TRAVEL_TO_WATER_SOURCE: ActivityDefinition(
        pressure=PressureName.THIRST, duration_seconds=1, effect={}, may_precede_due_work=True,
        interruptible_by_decision=True,
        eligible_contexts=[
            ActivityContextEligibility(role=role, settings=list(SettingName))
            for role in ("guest", "staff")
        ],
        verb="Travel to water source", local_label="Travel to known water source",
        remote_label="Travel to {location} for water",
    ),
    ActivityName.REST: ActivityDefinition(pressure=PressureName.FATIGUE, duration_seconds=1_200,
                                          effect={PressureName.FATIGUE: -0.3},
                                          ongoing_effects_per_hour={PressureName.FATIGUE: -0.14}, verb="Rest",
                                          requires_staff_break_in_staff_space=True,
                                          eligible_contexts=[
                                              ActivityContextEligibility(role="guest", settings=[SettingName.PRIVATE]),
                                              ActivityContextEligibility(role="staff", settings=[SettingName.STAFF_ONLY]),
                                          ],
                                          local_label="Rest here", remote_label="Rest at {location}"),
    ActivityName.SLEEP: ActivityDefinition(pressure=PressureName.FATIGUE, duration_seconds=7 * 3_600,
                                           duration_min_seconds=6 * 3_600,
                                           duration_max_seconds=9 * 3_600,
                                           effect={},
                                           ongoing_effects_per_hour={PressureName.FATIGUE: -0.072},
                                           verb="Sleep",
                                           eligible_contexts=[
                                               ActivityContextEligibility(role="guest", settings=[SettingName.PRIVATE]),
                                               ActivityContextEligibility(role="staff", settings=[SettingName.PRIVATE]),
                                           ],
                                           local_label="Sleep here", remote_label="Sleep at {location}"),
    ActivityName.WATCH_TV: ActivityDefinition(pressure=PressureName.RECREATION, duration_seconds=1_800,
                                              effect={PressureName.RECREATION: -0.3}, verb="Watch TV",
                                              interruptible_by_decision=True,
                                              discretionary=True,
                                              requires_staff_break_in_staff_space=True,
                                              eligible_contexts=[
                                                  ActivityContextEligibility(role="guest", settings=[
                                                      SettingName.PRIVATE, SettingName.COMMUNAL]),
                                                  ActivityContextEligibility(role="staff", settings=[
                                                      SettingName.STAFF_ONLY, SettingName.COMMUNAL]),
                                              ],
                                              local_label="Watch TV here", remote_label="Watch TV at {location}"),
    ActivityName.READ: ActivityDefinition(pressure=PressureName.RECREATION, duration_seconds=1_200,
                                          effect={PressureName.RECREATION: -0.2}, verb="Read",
                                          interruptible_by_decision=True,
                                          discretionary=True,
                                          requires_staff_break_in_staff_space=True,
                                          eligible_contexts=[
                                              ActivityContextEligibility(role="guest", settings=[
                                                  SettingName.PRIVATE, SettingName.COMMUNAL,
                                                  SettingName.QUIET_PUBLIC]),
                                              ActivityContextEligibility(role="staff", settings=[
                                                  SettingName.STAFF_ONLY, SettingName.COMMUNAL,
                                                  SettingName.QUIET_PUBLIC]),
                                          ],
                                          local_label="Read here", remote_label="Read at {location}"),
    ActivityName.CHECK_NOTICE: ActivityDefinition(
        pressure=PressureName.RECREATION, duration_seconds=1, effect={},
        verb="Check the staffroom noticeboard",
        eligible_contexts=[ActivityContextEligibility(role="staff", settings=[SettingName.STAFF_ONLY])],
        local_label="Check the staffroom noticeboard", remote_label="Check the staffroom noticeboard",
    ),
    ActivityName.PLAY_GAMES: ActivityDefinition(pressure=PressureName.RECREATION, duration_seconds=1_800,
                                                effect={PressureName.RECREATION: -0.25}, verb="Play games",
                                                interruptible_by_decision=True,
                                                discretionary=True,
                                                eligible_contexts=[
                                                    ActivityContextEligibility(role="guest", settings=[
                                                        SettingName.COMMUNAL]),
                                                    ActivityContextEligibility(role="staff", settings=[
                                                        SettingName.COMMUNAL]),
                                                ],
                                                local_label="Play games here", remote_label="Play games at {location}"),
    ActivityName.SHELTER: ActivityDefinition(pressure=PressureName.DANGER, duration_seconds=300,
                                             effect={PressureName.DANGER: -0.1}, verb="Take shelter",
                                             may_precede_due_work=True,
                                             eligible_contexts=[
                                                 ActivityContextEligibility(role="guest", settings=list(SettingName)),
                                                 ActivityContextEligibility(role="staff", settings=list(SettingName)),
                                             ],
                                             local_label="Take shelter here", remote_label="Take shelter at {location}"),
}


def activity_is_interruptible(activity_code, status, wait_reason=None):
    """Return whether this activity state may be interrupted by a new decision."""
    try:
        definition = ACTIVITY_DEFINITIONS.get(ActivityName(activity_code))
    except ValueError:
        return False
    if definition is None:
        return False
    if definition.interruptible_by_decision:
        return True
    return (ActivityStatusName(status) == ActivityStatusName.WAITING_RESOURCE
            and wait_reason is not None
            and ActivityWaitReasonName(wait_reason) in definition.interruptible_wait_reasons)
SETTING_DEFINITIONS = {
    SettingName.PRIVATE: SettingDefinition(meaning="Private activity with little expected social contact",
                                           privacy=0.95, social_opportunity=0.05),
    SettingName.COMMUNAL: SettingDefinition(meaning="Shared guest space where company may be present",
                                            privacy=0.1, social_opportunity=0.9),
    SettingName.QUIET_PUBLIC: SettingDefinition(meaning="Public hotel area with limited social expectation",
                                                privacy=0.35, social_opportunity=0.25),
    SettingName.DINING: SettingDefinition(meaning="Shared dining space with ordinary interaction possible",
                                          privacy=0.1, social_opportunity=0.75),
    SettingName.STAFF_ONLY: SettingDefinition(meaning="Shared staff space restricted to hotel staff",
                                              privacy=0.2, social_opportunity=0.8),
}
NEED_MODEL_FIELDS = {definition.model_field: name.value for name, definition in PRESSURE_DEFINITIONS.items()}

TRAIT_DEFINITIONS = {
    TraitName.COMPOSURE: TraitDefinition(meaning="Stable ability to stay deliberate under pressure",
                                         zero="Least able to stay deliberate", one="Most able to stay deliberate",
                                         mechanical_effect="informs choice only"),
    TraitName.RISK_TOLERANCE: TraitDefinition(meaning="Stable preference for more or less risk",
                                              zero="Strongly prefers safer options",
                                              one="Most willing to accept risk",
                                              mechanical_effect="informs choice only"),
    TraitName.PATIENCE: TraitDefinition(meaning="Stable tolerance for delay",
                                        zero="Least tolerant of delay", one="Most tolerant of delay",
                                        mechanical_effect="sets the bounded wait budget for a meal seat"),
    TraitName.SOCIAL_PREFERENCE: TraitDefinition(meaning="Stable preference for social company",
                                                 zero="Prefers solitude", one="Prefers company",
                                                 mechanical_effect="informs choice only"),
    TraitName.COOKING_SKILL: TraitDefinition(
        meaning="Stable normalized ability that may influence how many separate orders a cook can manage concurrently",
        zero="Lowest candidate concurrent-order capacity",
        one="Highest candidate concurrent-order capacity",
        mechanical_effect=("Candidate input to per-cook order-slot capacity only after fixed-capacity evaluation; "
                           "it does not change per-order preparation time, food quality or job eligibility."),
    ),
}
CONDITION_DEFINITIONS = {
    ConditionName.WET: ConditionDefinition(type="boolean",
                                           meaning="This person got wet while outside during the storm",
                                           effect="descriptive condition only in this prototype"),
}
STAFF_JOB_DEFINITIONS = {
    StaffJobName.HOTEL_MANAGER: StaffJobDefinition(title="Hotel Manager", department=DepartmentName.MANAGEMENT),
    StaffJobName.DEPUTY_MANAGER: StaffJobDefinition(title="Deputy Manager", department=DepartmentName.MANAGEMENT),
    StaffJobName.RECEPTIONIST: StaffJobDefinition(title="Receptionist", department=DepartmentName.FRONT_DESK),
    StaffJobName.HOUSEKEEPER: StaffJobDefinition(title="Housekeeper", department=DepartmentName.HOUSEKEEPING),
    StaffJobName.SECURITY_OFFICER: StaffJobDefinition(title="Security Officer", department=DepartmentName.SECURITY),
    StaffJobName.HEAD_CHEF: StaffJobDefinition(title="Head Chef", department=DepartmentName.KITCHEN),
    StaffJobName.COOK: StaffJobDefinition(title="Cook", department=DepartmentName.KITCHEN),
    StaffJobName.RESTAURANT_BAR_ATTENDANT: StaffJobDefinition(
        title="Restaurant/Bar Attendant", department=DepartmentName.RESTAURANT_BAR),
    StaffJobName.MAINTENANCE_TECHNICIAN: StaffJobDefinition(
        title="Maintenance Technician", department=DepartmentName.MAINTENANCE),
    StaffJobName.FIRST_AID_ATTENDANT: StaffJobDefinition(
        title="First Aid Attendant", department=DepartmentName.FIRST_AID),
}
STAFF_JOB_FAMILY = {
    StaffJobName.HOTEL_MANAGER: StaffFamilyName.MANAGEMENT,
    StaffJobName.DEPUTY_MANAGER: StaffFamilyName.MANAGEMENT,
    StaffJobName.RECEPTIONIST: StaffFamilyName.RECEPTION,
    StaffJobName.HOUSEKEEPER: StaffFamilyName.HOUSEKEEPING,
    StaffJobName.SECURITY_OFFICER: StaffFamilyName.SECURITY,
    StaffJobName.HEAD_CHEF: StaffFamilyName.KITCHEN,
    StaffJobName.COOK: StaffFamilyName.KITCHEN,
    StaffJobName.RESTAURANT_BAR_ATTENDANT: StaffFamilyName.RESTAURANT_BAR,
    StaffJobName.MAINTENANCE_TECHNICIAN: StaffFamilyName.MAINTENANCE,
    StaffJobName.FIRST_AID_ATTENDANT: StaffFamilyName.FIRST_AID,
}


def validate_staff_job_family_catalog(mapping=STAFF_JOB_FAMILY):
    if set(mapping) != set(StaffJobName):
        raise ValueError("staff job family map must cover every typed staff job exactly once")
    if any(not isinstance(family, StaffFamilyName) for family in mapping.values()):
        raise ValueError("staff job family map values must be typed family codes")
    if set(mapping.values()) != set(StaffFamilyName):
        raise ValueError("staff job family map must represent all eight typed families")


validate_staff_job_family_catalog()


STAFF_SHIFT_DEFINITIONS = {
    StaffShiftName.DAY: StaffShiftDefinition(label="Day shift",
                                             meaning="Scheduled on-duty coverage from 06:00 to 18:00.",
                                             start_seconds=6 * 60 * 60,
                                             end_seconds=18 * 60 * 60,
                                             bootstrap_hotel_arrival_window=(3 * 60 * 60, 4 * 60 * 60),
                                             bootstrap_meal_window=(4 * 60 * 60, 5 * 60 * 60)),
    StaffShiftName.OVERNIGHT: StaffShiftDefinition(label="Overnight shift",
                                                   meaning="Scheduled on-duty coverage from 18:00 to 06:00.",
                                                   start_seconds=18 * 60 * 60,
                                                   end_seconds=6 * 60 * 60,
                                                   bootstrap_hotel_arrival_window=(16 * 60 * 60 + 15 * 60,
                                                                                   17 * 60 * 60),
                                                   bootstrap_wake_window=(14 * 60 * 60,
                                                                          15 * 60 * 60 + 30 * 60),
                                                   bootstrap_meal_window=(17 * 60 * 60, 18 * 60 * 60)),
    StaffShiftName.COVERAGE_DAY: StaffShiftDefinition(
        label="Coverage day shift",
        meaning="Scheduled on-duty coverage from 08:00 to 20:00.",
        start_seconds=8 * 60 * 60, end_seconds=20 * 60 * 60,
        bootstrap_hotel_arrival_window=(3 * 60 * 60, 4 * 60 * 60),
        bootstrap_meal_window=(4 * 60 * 60, 5 * 60 * 60)),
    StaffShiftName.COVERAGE_OVERNIGHT: StaffShiftDefinition(
        label="Coverage overnight shift",
        meaning="Scheduled on-duty coverage from 20:00 to 08:00.",
        start_seconds=20 * 60 * 60, end_seconds=8 * 60 * 60,
        bootstrap_hotel_arrival_window=(16 * 60 * 60 + 15 * 60, 17 * 60 * 60),
        bootstrap_wake_window=(14 * 60 * 60, 15 * 60 * 60 + 30 * 60),
        bootstrap_meal_window=(17 * 60 * 60, 18 * 60 * 60)),
}
STAFF_SCHEDULE_DEFINITIONS = {
    StaffScheduleName.DAY_MANAGER: StaffScheduleDefinition(
        shift=StaffShiftName.DAY, job_code=StaffJobName.HOTEL_MANAGER,
        break_start_seconds=13 * 60 * 60, break_end_seconds=14 * 60 * 60),
    StaffScheduleName.OVERNIGHT_DEPUTY: StaffScheduleDefinition(
        shift=StaffShiftName.OVERNIGHT, job_code=StaffJobName.DEPUTY_MANAGER,
        break_start_seconds=1 * 60 * 60, break_end_seconds=2 * 60 * 60),
    StaffScheduleName.COVERAGE_LATE_MANAGER: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_DAY, job_code=StaffJobName.HOTEL_MANAGER,
        break_start_seconds=13 * 60 * 60, break_end_seconds=14 * 60 * 60),
    StaffScheduleName.COVERAGE_LATE_DEPUTY: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_OVERNIGHT, job_code=StaffJobName.DEPUTY_MANAGER,
        break_start_seconds=1 * 60 * 60, break_end_seconds=2 * 60 * 60),
    StaffScheduleName.DAY_RECEPTIONIST: StaffScheduleDefinition(
        shift=StaffShiftName.DAY, job_code=StaffJobName.RECEPTIONIST,
        break_start_seconds=10 * 60 * 60, break_end_seconds=11 * 60 * 60),
    StaffScheduleName.DAY_HOUSEKEEPER: StaffScheduleDefinition(
        shift=StaffShiftName.DAY, job_code=StaffJobName.HOUSEKEEPER,
        break_start_seconds=14 * 60 * 60, break_end_seconds=15 * 60 * 60),
    StaffScheduleName.DAY_SECURITY: StaffScheduleDefinition(
        shift=StaffShiftName.DAY, job_code=StaffJobName.SECURITY_OFFICER,
        break_start_seconds=15 * 60 * 60, break_end_seconds=16 * 60 * 60),
    StaffScheduleName.DAY_HEAD_CHEF: StaffScheduleDefinition(
        shift=StaffShiftName.DAY, job_code=StaffJobName.HEAD_CHEF,
        break_start_seconds=11 * 60 * 60, break_end_seconds=12 * 60 * 60),
    StaffScheduleName.DAY_COOK_EARLY: StaffScheduleDefinition(
        shift=StaffShiftName.DAY, job_code=StaffJobName.COOK,
        break_start_seconds=10 * 60 * 60, break_end_seconds=11 * 60 * 60),
    StaffScheduleName.DAY_COOK_LATE: StaffScheduleDefinition(
        shift=StaffShiftName.DAY, job_code=StaffJobName.COOK,
        break_start_seconds=14 * 60 * 60, break_end_seconds=15 * 60 * 60),
    StaffScheduleName.OVERNIGHT_RECEPTIONIST: StaffScheduleDefinition(
        shift=StaffShiftName.OVERNIGHT, job_code=StaffJobName.RECEPTIONIST,
        break_start_seconds=0, break_end_seconds=60 * 60),
    StaffScheduleName.OVERNIGHT_SECURITY: StaffScheduleDefinition(
        shift=StaffShiftName.OVERNIGHT, job_code=StaffJobName.SECURITY_OFFICER,
        break_start_seconds=2 * 60 * 60, break_end_seconds=3 * 60 * 60),
    StaffScheduleName.OVERNIGHT_COOK_EARLY: StaffScheduleDefinition(
        shift=StaffShiftName.OVERNIGHT, job_code=StaffJobName.COOK,
        break_start_seconds=20 * 60 * 60, break_end_seconds=21 * 60 * 60),
    StaffScheduleName.OVERNIGHT_COOK_LATE: StaffScheduleDefinition(
        shift=StaffShiftName.OVERNIGHT, job_code=StaffJobName.COOK,
        break_start_seconds=21 * 60 * 60, break_end_seconds=22 * 60 * 60),
    StaffScheduleName.R_DAY_HOTEL_MANAGER: StaffScheduleDefinition(
        shift=StaffShiftName.DAY, job_code=StaffJobName.HOTEL_MANAGER,
        break_start_seconds=15 * 60 * 60, break_end_seconds=16 * 60 * 60),
    StaffScheduleName.R_SWING_DEPUTY: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_DAY, job_code=StaffJobName.DEPUTY_MANAGER,
        break_start_seconds=14 * 60 * 60, break_end_seconds=15 * 60 * 60),
    StaffScheduleName.R_NIGHT_DEPUTY: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_OVERNIGHT, job_code=StaffJobName.DEPUTY_MANAGER,
        break_start_seconds=6 * 60 * 60, break_end_seconds=7 * 60 * 60),
    StaffScheduleName.R_DAY_RECEPTION: StaffScheduleDefinition(
        shift=StaffShiftName.DAY, job_code=StaffJobName.RECEPTIONIST,
        break_start_seconds=15 * 60 * 60, break_end_seconds=16 * 60 * 60),
    StaffScheduleName.R_SWING_RECEPTION: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_DAY, job_code=StaffJobName.RECEPTIONIST,
        break_start_seconds=14 * 60 * 60, break_end_seconds=15 * 60 * 60),
    StaffScheduleName.R_NIGHT_RECEPTION: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_OVERNIGHT, job_code=StaffJobName.RECEPTIONIST,
        break_start_seconds=6 * 60 * 60, break_end_seconds=7 * 60 * 60),
    StaffScheduleName.R_DAY_COOK: StaffScheduleDefinition(
        shift=StaffShiftName.DAY, job_code=StaffJobName.COOK,
        break_start_seconds=15 * 60 * 60, break_end_seconds=16 * 60 * 60),
    StaffScheduleName.R_SWING_COOK: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_DAY, job_code=StaffJobName.COOK,
        break_start_seconds=14 * 60 * 60, break_end_seconds=15 * 60 * 60),
    StaffScheduleName.R_OVERNIGHT_HEAD_CHEF: StaffScheduleDefinition(
        shift=StaffShiftName.OVERNIGHT, job_code=StaffJobName.HEAD_CHEF,
        break_start_seconds=23 * 60 * 60, break_end_seconds=24 * 60 * 60),
    StaffScheduleName.R_OVERNIGHT_COOK: StaffScheduleDefinition(
        shift=StaffShiftName.OVERNIGHT, job_code=StaffJobName.COOK,
        break_start_seconds=22 * 60 * 60, break_end_seconds=23 * 60 * 60),
    StaffScheduleName.R_DAY_RESTBAR: StaffScheduleDefinition(
        shift=StaffShiftName.DAY, job_code=StaffJobName.RESTAURANT_BAR_ATTENDANT,
        break_start_seconds=15 * 60 * 60, break_end_seconds=16 * 60 * 60),
    StaffScheduleName.R_SWING_RESTBAR: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_DAY, job_code=StaffJobName.RESTAURANT_BAR_ATTENDANT,
        break_start_seconds=14 * 60 * 60, break_end_seconds=15 * 60 * 60),
    StaffScheduleName.R_NIGHT_RESTBAR: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_OVERNIGHT, job_code=StaffJobName.RESTAURANT_BAR_ATTENDANT,
        break_start_seconds=6 * 60 * 60, break_end_seconds=7 * 60 * 60),
    StaffScheduleName.R_DAY_HOUSEKEEPER: StaffScheduleDefinition(
        shift=StaffShiftName.DAY, job_code=StaffJobName.HOUSEKEEPER,
        break_start_seconds=15 * 60 * 60, break_end_seconds=16 * 60 * 60),
    StaffScheduleName.R_SWING_HOUSEKEEPER: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_DAY, job_code=StaffJobName.HOUSEKEEPER,
        break_start_seconds=14 * 60 * 60, break_end_seconds=15 * 60 * 60),
    StaffScheduleName.R_NIGHT_HOUSEKEEPER: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_OVERNIGHT, job_code=StaffJobName.HOUSEKEEPER,
        break_start_seconds=6 * 60 * 60, break_end_seconds=7 * 60 * 60),
    StaffScheduleName.R_DAY_MAINTENANCE: StaffScheduleDefinition(
        shift=StaffShiftName.DAY, job_code=StaffJobName.MAINTENANCE_TECHNICIAN,
        break_start_seconds=15 * 60 * 60, break_end_seconds=16 * 60 * 60),
    StaffScheduleName.R_SWING_MAINTENANCE: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_DAY, job_code=StaffJobName.MAINTENANCE_TECHNICIAN,
        break_start_seconds=14 * 60 * 60, break_end_seconds=15 * 60 * 60),
    StaffScheduleName.R_NIGHT_MAINTENANCE: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_OVERNIGHT, job_code=StaffJobName.MAINTENANCE_TECHNICIAN,
        break_start_seconds=6 * 60 * 60, break_end_seconds=7 * 60 * 60),
    StaffScheduleName.R_DAY_SECURITY: StaffScheduleDefinition(
        shift=StaffShiftName.DAY, job_code=StaffJobName.SECURITY_OFFICER,
        break_start_seconds=15 * 60 * 60, break_end_seconds=16 * 60 * 60),
    StaffScheduleName.R_SWING_SECURITY: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_DAY, job_code=StaffJobName.SECURITY_OFFICER,
        break_start_seconds=14 * 60 * 60, break_end_seconds=15 * 60 * 60),
    StaffScheduleName.R_NIGHT_SECURITY: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_OVERNIGHT, job_code=StaffJobName.SECURITY_OFFICER,
        break_start_seconds=6 * 60 * 60, break_end_seconds=7 * 60 * 60),
    StaffScheduleName.R_DAY_FIRSTAID: StaffScheduleDefinition(
        shift=StaffShiftName.DAY, job_code=StaffJobName.FIRST_AID_ATTENDANT,
        break_start_seconds=15 * 60 * 60, break_end_seconds=16 * 60 * 60),
    StaffScheduleName.R_SWING_FIRSTAID: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_DAY, job_code=StaffJobName.FIRST_AID_ATTENDANT,
        break_start_seconds=14 * 60 * 60, break_end_seconds=15 * 60 * 60),
    StaffScheduleName.R_NIGHT_FIRSTAID: StaffScheduleDefinition(
        shift=StaffShiftName.COVERAGE_OVERNIGHT, job_code=StaffJobName.FIRST_AID_ATTENDANT,
        break_start_seconds=6 * 60 * 60, break_end_seconds=7 * 60 * 60),
}


def _schedule_break_window(schedule_name, schedule, break_windows=None):
    if break_windows is None:
        return schedule.break_start_seconds, schedule.break_end_seconds
    override = break_windows.get(schedule_name, break_windows.get(schedule_name.value))
    if override is None:
        return schedule.break_start_seconds, schedule.break_end_seconds
    if isinstance(override, dict):
        return override["start_seconds"], override["end_seconds"]
    return override.start_seconds, override.end_seconds


def staff_duty_context(schedule_code: StaffScheduleName | str, simulation_time: int,
                       break_windows=None):
    """Resolve one staff member's shift and break state from the canonical rota."""
    schedule_name = StaffScheduleName(schedule_code)
    schedule = STAFF_SCHEDULE_DEFINITIONS[schedule_name]
    shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
    break_start, break_end = _schedule_break_window(schedule_name, schedule, break_windows)
    if (break_start, break_end) != (schedule.break_start_seconds, schedule.break_end_seconds):
        schedule = schedule.model_copy(update={"break_start_seconds": break_start,
                                               "break_end_seconds": break_end})
    clock_time = simulation_time % SECONDS_PER_DAY
    if shift.start_seconds < shift.end_seconds:
        on_shift = shift.start_seconds <= clock_time < shift.end_seconds
        remaining = shift.end_seconds - clock_time if on_shift else 0
    else:
        on_shift = clock_time >= shift.start_seconds or clock_time < shift.end_seconds
        remaining = ((SECONDS_PER_DAY - clock_time) + shift.end_seconds
                     if clock_time >= shift.start_seconds else shift.end_seconds - clock_time) if on_shift else 0
    on_break = (on_shift and schedule.break_start_seconds <= clock_time < schedule.break_end_seconds)
    duty_state = (StaffDutyStateName.BREAK_AVAILABLE if on_break else
                  StaffDutyStateName.ON_SHIFT if on_shift else StaffDutyStateName.OFF_SHIFT)
    return schedule, duty_state, remaining


def next_staff_shift_start(schedule_code: StaffScheduleName | str, simulation_time: int) -> int:
    """Return the next scheduled shift start after this simulation instant."""
    schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(schedule_code)]
    shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
    day_start = simulation_time - simulation_time % SECONDS_PER_DAY
    today_start = day_start + shift.start_seconds
    if simulation_time < today_start:
        return today_start
    return today_start + SECONDS_PER_DAY


def staff_work_fits_shift(schedule_code: StaffScheduleName | str, simulation_time: int,
                          travel_seconds: int, service_seconds: int, break_windows=None):
    """Whether a new task can be reached and completed before this shift ends."""
    _, duty_state, remaining = staff_duty_context(schedule_code, simulation_time, break_windows)
    return (duty_state != StaffDutyStateName.OFF_SHIFT
            and travel_seconds >= 0 and service_seconds > 0
            and travel_seconds + service_seconds <= remaining)


def staff_work_fits_shift_and_break(schedule_code: StaffScheduleName | str, simulation_time: int,
                                   travel_seconds: int, service_seconds: int, break_windows=None):
    """Whether work starts on shift and finishes by both shift end and the next break."""
    schedule, duty_state, remaining = staff_duty_context(schedule_code, simulation_time, break_windows)
    if (duty_state != StaffDutyStateName.ON_SHIFT or travel_seconds < 0 or service_seconds <= 0
            or travel_seconds + service_seconds > remaining):
        return False
    clock_time = simulation_time % SECONDS_PER_DAY
    seconds_to_break = (schedule.break_start_seconds - clock_time) % SECONDS_PER_DAY
    return travel_seconds + service_seconds <= seconds_to_break


def meal_service_windows_for(person, meal_windows=None, staff_break_windows=None):
    """Add only this staff member's canonical break window to their decision packet."""
    windows = MEAL_SERVICE_WINDOWS.copy()
    if meal_windows is not None:
        for raw_name, interval in meal_windows.items():
            name = MealWindowName(raw_name)
            default = MEAL_SERVICE_WINDOWS[name]
            start = getattr(interval, "start_seconds", interval.get("start_seconds")
                            if isinstance(interval, dict) else None)
            end = getattr(interval, "end_seconds", interval.get("end_seconds")
                          if isinstance(interval, dict) else None)
            windows[name] = default.model_copy(update={"start_seconds": start, "end_seconds": end})
    profile = person.staff_profile
    if profile is not None and profile.schedule_code is not None:
        schedule = STAFF_SCHEDULE_DEFINITIONS[profile.schedule_code]
        break_start, break_end = _schedule_break_window(
            profile.schedule_code, schedule, staff_break_windows,
        )
        windows[MealWindowName.STAFF_BREAK] = MealServiceWindowDefinition(
            label="Scheduled staff break",
            start_seconds=break_start,
            end_seconds=break_end,
            meaning="This person's optional meal opportunity in the staff room during their scheduled break.",
        )
    return windows

STAFF_WORK_DEFINITIONS = {
    StaffWorkName.KITCHEN_PREPARATION: StaffWorkDefinition(
        meaning="Prepare diner orders in the cook's independently timed open order slots.",
        eligible_jobs=(StaffJobName.COOK,), target_scope=StaffWorkTargetScopeName.FIXED_LOCATION,
        location_code="kitchen", duration_seconds=DEFAULT_MEAL_PREPARATION_SECONDS,
        review_interval_seconds=900, creation_mode=StaffWorkCreationModeName.DEMAND_DRIVEN,
        demand_expiry_seconds=SECONDS_PER_DAY,
        completion_outcome="All currently assigned meal orders finished preparation.",
    ),
    StaffWorkName.GUEST_ROOM_CLEANING: StaffWorkDefinition(
        meaning="Clean this guest room.",
        eligible_jobs=(StaffJobName.HOUSEKEEPER,), target_scope=StaffWorkTargetScopeName.GUEST_ROOMS,
        duration_seconds=600, review_interval_seconds=86_400,
        creation_mode=StaffWorkCreationModeName.DEMAND_DRIVEN,
        demand_expiry_seconds=SECONDS_PER_DAY,
        allow_off_shift_volunteer=False,
        completion_outcome="Guest room cleaning completed after access was permitted.",
    ),
    StaffWorkName.GUEST_NOTICE_POSTING: StaffWorkDefinition(
        meaning="Write and post one guest notice at the reception information board.",
        eligible_jobs=(StaffJobName.HOTEL_MANAGER,), target_scope=StaffWorkTargetScopeName.FIXED_LOCATION,
        location_code="reception", duration_seconds=900, review_interval_seconds=900,
        creation_mode=StaffWorkCreationModeName.DEMAND_DRIVEN,
        demand_expiry_seconds=SECONDS_PER_DAY,
        completion_outcome="The manager's guest notice was posted at reception.",
    ),
    StaffWorkName.RECEPTION_SERVICE: StaffWorkDefinition(
        meaning="Provide one requested face-to-face reception service.",
        eligible_jobs=(StaffJobName.RECEPTIONIST,),
        target_scope=StaffWorkTargetScopeName.FIXED_LOCATION,
        location_code="reception", duration_seconds=300, review_interval_seconds=900,
        creation_mode=StaffWorkCreationModeName.DEMAND_DRIVEN,
        demand_expiry_seconds=900, allow_off_shift_volunteer=False,
        completion_outcome="The receptionist completed the guest's information request.",
    ),
}
INTENTION_DEFINITIONS = {
    IntentionName.OBTAIN_FOOD: IntentionDefinition(
        pressure=PressureName.HUNGER, label="Get food", meaning="Reduce the person's hunger by eating."),
    IntentionName.QUENCH_THIRST: IntentionDefinition(
        pressure=PressureName.THIRST, label="Quench thirst",
        meaning="Reduce thirst by drinking plentiful non-alcoholic water."),
    IntentionName.GET_WATER: IntentionDefinition(
        pressure=PressureName.THIRST, label="Get water",
        meaning="Obtain water by pursuing a personally known, currently feasible source."),
    IntentionName.REST: IntentionDefinition(
        pressure=PressureName.FATIGUE, label="Rest", meaning="Reduce fatigue through a feasible rest activity."),
    IntentionName.RECREATION: IntentionDefinition(
        pressure=PressureName.RECREATION, label="Find recreation",
        meaning="Reduce recreation pressure through a feasible leisure activity."),
    IntentionName.REDUCE_PERCEIVED_DANGER: IntentionDefinition(
        pressure=PressureName.DANGER, label="Respond to perceived danger",
        meaning="Reduce perceived danger through a feasible shelter activity."),
    IntentionName.HANDLE_MEAL_WAIT: IntentionDefinition(
        label="Handle the current meal wait", meaning="Choose a valid next action for this active meal wait."),
    IntentionName.HANDLE_NOTICE: IntentionDefinition(
        label="Handle a notice", meaning="Choose a currently available notice or communication action."),
    IntentionName.HANDLE_RECEPTION_COMMUNICATION: IntentionDefinition(
        label="Respond to a guest's question", meaning="Choose whether to communicate a known hotel fact to a co-present guest."),
    IntentionName.DO_WORK: IntentionDefinition(
        label="Do available work", meaning="Choose a currently eligible work action."),
    IntentionName.RESPOND_TO_TASK: IntentionDefinition(
        label="Handle a task offer", meaning="Choose a valid response to the task offer."),
    IntentionName.HANDLE_ROOM_VISIT: IntentionDefinition(
        label="Handle a room visit", meaning="Choose a valid response or next action for the room visit."),
    IntentionName.COORDINATE_PARTY_MEAL: IntentionDefinition(
        label="Coordinate a party meal", meaning="Choose a valid party meal plan action."),
    IntentionName.SEEK_RECEPTION_SERVICE: IntentionDefinition(
        label="Seek reception service", meaning="Choose a valid reception request or queue action."),
    IntentionName.ARRANGE_STAFF_ACCOMMODATION: IntentionDefinition(
        label="Arrange staff accommodation", meaning="Choose a valid staff room, allocation or time-sharing action."),
    IntentionName.DEFER_PRESSURE: IntentionDefinition(
        label="Defer one pressure", meaning="Choose whether to defer this eligible pressure until its review time."),
}
INTENTION_FOR_PRESSURE = {
    definition.pressure: intention for intention, definition in INTENTION_DEFINITIONS.items()
    if definition.pressure is not None
}


def serialize_catalog(catalog):
    """Serialize enum-keyed, validated definitions for JSON API boundaries."""
    return {name.value: definition.model_dump(mode="json")
            for name, definition in catalog.items()}


class PersonState(TypedModel):
    id: str
    name: str
    role: Literal["guest", "staff"]
    staff_profile: StaffProfile | None = None
    party_code: str | None = None
    age: int = Field(ge=0, le=120)
    gender: Literal["female", "male", "nonbinary", "unspecified"]
    conditions: dict[str, StrictBool] = Field(default_factory=dict)
    location_id: str
    personal_room_code: str | None = None
    personal_room_allocation_event_sequence: StrictInt | None = Field(default=None, exclude=True)
    is_asleep: StrictBool = Field(default=False, exclude=True)
    known_location_codes: list[str] = Field(default_factory=list)
    needs: dict[str, NormalizedScalar]
    pressure_tolerances: dict[PressureName, NormalizedScalar] = Field(default_factory=dict)
    pressure_growth_per_hour: dict[PressureName, float] = Field(default_factory=dict)
    traits: dict[str, NormalizedScalar]
    intention: IntentionName | None = None
    activity_id: str | None = None
    pressure_deferrals: dict[PressureName, PressureDeferralState] = Field(default_factory=dict)

    @field_validator("needs")
    @classmethod
    def declared_needs_only(cls, values):
        if not set(values).issubset({item.value for item in PressureName}):
            raise ValueError("person needs must use declared pressure names")
        return values

    @field_validator("pressure_tolerances")
    @classmethod
    def declared_pressure_tolerances_only(cls, values):
        if not set(values).issubset(set(PressureName)):
            raise ValueError("person pressure tolerances must use declared pressure names")
        return values

    @field_validator("pressure_growth_per_hour")
    @classmethod
    def declared_pressure_growth_only(cls, values):
        if (not set(values).issubset(set(PressureName))
                or any(not 0 <= rate <= 1 for rate in values.values())):
            raise ValueError("person pressure growth must use declared pressure names and bounded rates")
        return values

    @field_validator("traits")
    @classmethod
    def declared_traits_only(cls, values):
        if not set(values).issubset({item.value for item in TraitName}):
            raise ValueError("person traits must use declared trait names")
        return values

    @model_validator(mode="after")
    def cooking_skill_is_cook_specific(self):
        if (TraitName.COOKING_SKILL.value in self.traits
                and (self.staff_profile is None or self.staff_profile.job_code != StaffJobName.COOK)):
            raise ValueError("cooking skill is only present on eligible cook profiles")
        return self

    @field_validator("conditions")
    @classmethod
    def declared_conditions_only(cls, values):
        if not set(values).issubset({item.value for item in ConditionName}):
            raise ValueError("person conditions must use declared condition names")
        return values

    @field_validator("known_location_codes")
    @classmethod
    def unique_known_locations(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("known location codes must be unique")
        return values

    @model_validator(mode="after")
    def staff_profile_matches_role(self):
        if self.role == "staff" and self.staff_profile is None:
            raise ValueError("staff decision state must include its own staff profile")
        if self.role == "guest" and self.staff_profile is not None:
            raise ValueError("guest decision state cannot include a staff profile")
        if self.role == "staff":
            profile = self.staff_profile
            if profile.job_code == StaffJobName.HOTEL_MANAGER:
                if profile.reports_to is not None:
                    raise ValueError("hotel manager must not have a direct supervisor")
            elif profile.reports_to is not None:
                if profile.reports_to.id == self.id:
                    raise ValueError("staff member cannot report to themself")
                expected_supervisor = (StaffJobName.HEAD_CHEF if profile.job_code == StaffJobName.COOK
                                       else StaffJobName.HOTEL_MANAGER)
                if profile.reports_to.job_code != expected_supervisor:
                    raise ValueError("staff direct supervisor does not match the reporting structure")
        return self

    @model_validator(mode="after")
    def private_room_grant_identity_is_staff_scoped(self):
        if (self.personal_room_allocation_event_sequence is not None
                and (self.role != "staff" or self.personal_room_code is None
                     or self.personal_room_allocation_event_sequence <= 0)):
            raise ValueError("staff room grant identity requires this staff member's active room")
        return self


class ActivityInterruptionContext(TypedModel):
    activity_id: str
    activity_code: ActivityName
    status: ActivityStatusName
    stage: ActivityStageName
    remaining_seconds: StrictInt = Field(ge=0)
    wait_reason: ActivityWaitReasonName | None = None


class MealSeatWaitPolicy(TypedModel):
    minimum_seconds: StrictInt = Field(gt=0)
    maximum_seconds: StrictInt = Field(gt=0)

    @model_validator(mode="after")
    def maximum_exceeds_minimum(self):
        if self.maximum_seconds < self.minimum_seconds:
            raise ValueError("maximum seat wait must not be shorter than its minimum")
        return self


class ReceptionWaitPolicy(TypedModel):
    minimum_seconds: StrictInt = Field(gt=0)
    maximum_seconds: StrictInt = Field(gt=0)

    @model_validator(mode="after")
    def maximum_exceeds_minimum(self):
        if self.maximum_seconds < self.minimum_seconds:
            raise ValueError("maximum reception wait must not be shorter than its minimum")
        return self


RECEPTION_WAIT_POLICY = ReceptionWaitPolicy(minimum_seconds=60, maximum_seconds=900)


def reception_wait_seconds(patience, policy=RECEPTION_WAIT_POLICY):
    """Map normalized patience to a finite reception wait budget."""
    value = float(patience)
    if not 0 <= value <= 1:
        raise ValueError("patience must be normalized between zero and one")
    policy = ReceptionWaitPolicy.model_validate(policy)
    span = policy.maximum_seconds - policy.minimum_seconds
    return policy.minimum_seconds + int(span * value)


class ReceptionServiceWaitContext(TypedModel):
    request_id: str
    owner_id: str
    question_code: ReceptionQuestionName
    queued_at: StrictInt = Field(ge=0)
    observed_busy: StrictBool
    observed_queue_ahead: StrictInt = Field(ge=0)
    deadline_at: StrictInt = Field(gt=0)


class ReceptionServiceWaitOption(TypedModel):
    id: str
    kind: Literal["reception_service_wait"]
    request_id: str
    action: ReceptionServiceWaitActionName
    reason: str
    label: str
    estimated_duration_seconds: Literal[0] = 0


class GuestCheckInSituation(TypedModel):
    desk_status: Literal["available", "busy", "unattended"]
    request_status: Literal["not_requested", "waiting", "servicing", "paused"]
    queue_count: StrictInt = Field(ge=0)
    wait_deadline: StrictInt | None = Field(default=None, ge=0)


class GuestCheckInOption(TypedModel):
    id: StrictStr
    kind: Literal["guest_checkin"]
    action: Literal["request", "defer", "ask_meal_hours"]
    recipient_person_id: StrictStr | None = None
    recipient_person_name: StrictStr | None = None
    review_at: StrictInt | None = Field(default=None, ge=0)
    reason: StrictStr
    label: StrictStr
    estimated_duration_seconds: Literal[0] = 0

    @model_validator(mode="after")
    def defer_has_a_review_boundary(self):
        if (self.action == "defer") != (self.review_at is not None):
            raise ValueError("check-in deferral must name its review boundary")
        recipient_present = (self.recipient_person_id is not None
                             and self.recipient_person_name is not None)
        if ((self.action == "ask_meal_hours" and not recipient_present)
                or (self.action != "ask_meal_hours"
                    and (self.recipient_person_id is not None
                         or self.recipient_person_name is not None))):
            raise ValueError("meal-hours questions must name one receptionist")
        return self


class GuestMealScheduleResponseOption(TypedModel):
    id: StrictStr
    kind: Literal["guest_meal_schedule_response"]
    question_id: StrictInt = Field(gt=0)
    guest_person_id: StrictStr
    guest_person_name: StrictStr
    action: Literal["answer", "decline"]
    reason: StrictStr
    label: StrictStr
    estimated_duration_seconds: Literal[0] = 0


MEAL_SEAT_WAIT_POLICY = MealSeatWaitPolicy(minimum_seconds=300, maximum_seconds=1_800)


def meal_seat_wait_seconds(patience, policy=MEAL_SEAT_WAIT_POLICY):
    """Map normalized patience to its finite seat-wait budget using one linear policy."""
    value = float(patience)
    if not 0 <= value <= 1:
        raise ValueError("patience must be normalized between zero and one")
    policy = MealSeatWaitPolicy.model_validate(policy)
    span = policy.maximum_seconds - policy.minimum_seconds
    return policy.minimum_seconds + int(span * value)


class MealSeatWaitContext(TypedModel):
    activity_id: str
    people_ahead: StrictInt = Field(ge=0)
    requested_at: StrictInt = Field(ge=0)
    deadline_at: StrictInt = Field(gt=0)
    policy: MealSeatWaitPolicy = Field(
        default_factory=lambda: MEAL_SEAT_WAIT_POLICY.model_copy(deep=True),
    )


class MealSeatWaitOption(TypedModel):
    id: str
    kind: Literal["meal_seat_wait"]
    activity_id: str
    action: Literal["continue_waiting"]
    people_ahead: StrictInt = Field(ge=0)
    deadline_at: StrictInt = Field(gt=0)
    reason: str
    label: str
    estimated_duration_seconds: Literal[0] = 0


class SeatedMealWaitContext(TypedModel):
    order_id: StrictInt = Field(gt=0)
    seated_at: StrictInt = Field(ge=0)
    elapsed_wait_seconds: StrictInt = Field(ge=0)
    review_due_at: StrictInt = Field(gt=0)
    patience: StrictFloat | StrictInt = Field(ge=0, le=1)


class SeatedMealWaitOption(TypedModel):
    id: str
    kind: Literal["restaurant_seated_wait_choice"]
    order_id: StrictInt = Field(gt=0)
    action: Literal["continue_waiting", "leave_without_eating"]
    target_location_id: str | None = None
    reason: str
    label: str
    estimated_duration_seconds: StrictInt = Field(ge=0)


class NoticeReadOption(TypedModel):
    id: str
    kind: Literal["notice_read"]
    board_id: Literal["reception-information-board"]
    target_location_id: Literal["reception"]
    posted_event_sequence: StrictInt | None = Field(default=None, gt=0)
    reason_code: NoticeReadReasonName
    interrupts_activity: "ActivityInterruptionContext | None" = None
    reason: str
    label: str
    estimated_duration_seconds: Literal[60] = NOTICE_READING_SECONDS


class RestaurantEntranceSignReadOption(TypedModel):
    id: str
    kind: Literal["restaurant_entrance_sign_read"]
    sign_event_sequence: StrictInt = Field(gt=0)
    reason: str
    label: str
    estimated_duration_seconds: Literal[60] = NOTICE_READING_SECONDS


class NoticeBoardAssignment(TypedModel):
    board_id: NoticeBoardId
    claim_bundle_id: NoticeIntentName


class NoticeDistributionOption(TypedModel):
    id: str
    kind: Literal["notice_distribution"]
    source_report_event_sequence: StrictInt = Field(gt=0)
    mode: NoticeDistributionMode
    board_assignments: list[NoticeBoardAssignment] = Field(max_length=3)
    reason: str
    label: str

    @model_validator(mode="after")
    def canonical_distribution(self):
        assignments = self.board_assignments
        ids = [item.board_id for item in assignments]
        if ids != sorted(ids, key=lambda item: list(NoticeBoardId).index(item)):
            raise ValueError("notice board assignments must use canonical board order")
        if len(set(ids)) != len(ids):
            raise ValueError("notice distribution cannot assign a board more than once")
        if self.mode == NoticeDistributionMode.NONE:
            if assignments:
                raise ValueError("no-distribution choice cannot select boards")
        elif not assignments:
            raise ValueError("notice distribution must select at least one board")
        elif self.mode == NoticeDistributionMode.MIRROR:
            if len({item.claim_bundle_id for item in assignments}) != 1:
                raise ValueError("mirrored boards must use one identical claim bundle")
        elif self.mode == NoticeDistributionMode.PER_BOARD:
            if len(assignments) < 2 or len({item.claim_bundle_id for item in assignments}) == 1:
                raise ValueError("per-board distribution requires distinct bundle assignments")
        return self


class StaffNoticeCheckOption(TypedModel):
    id: str
    kind: Literal["staff_notice_check"]
    target_location_id: Literal["staff-room"]
    interrupts_activity: "ActivityInterruptionContext | None" = None
    reason: str
    label: str = "Go check the staffroom noticeboard"
    estimated_duration_seconds: Literal[0] = 0


class NoticeBoardLocationFact(TypedModel):
    board_id: Literal["staffroom-information-board"]
    location_code: Literal["staff-room"]


class WaterRouteLeg(TypedModel):
    origin_location_id: str
    destination_location_id: str
    travel_seconds: StrictInt = Field(gt=0)


class DecisionOption(TypedModel):
    id: str
    kind: str
    target_location_id: str | None = None
    service_window: MealWindowName | None = None
    service_location_code: str | None = None
    activity_code: str
    interrupts_activity: "ActivityInterruptionContext | None" = None
    intention_code: IntentionName
    setting: str
    reason: str
    label: str
    estimated_duration_seconds: int = Field(ge=0)
    expected_wake_at: StrictInt | None = Field(default=None, ge=0)
    expected_wake_label: StrictStr | None = Field(default=None, max_length=80)
    travel_seconds: StrictInt | None = Field(default=None, ge=0)
    water_source_evidence_id: StrictInt | None = Field(default=None, gt=0)
    water_source_event_sequence: StrictInt | None = Field(default=None, gt=0)
    reading_place_evidence_id: StrictInt | None = Field(default=None, gt=0)
    reading_place_event_sequence: StrictInt | None = Field(default=None, gt=0)
    water_route: list[WaterRouteLeg] = Field(default_factory=list)
    travel_route: list[WaterRouteLeg] = Field(default_factory=list)
    origin_location_id: str | None = None
    route_duration_seconds: StrictInt | None = Field(default=None, ge=0)

    @field_validator("activity_code")
    @classmethod
    def declared_activity_only(cls, value):
        if value not in {item.value for item in ActivityName}:
            raise ValueError("option activity must use a declared activity name")
        return value

    @field_validator("setting")
    @classmethod
    def declared_setting_only(cls, value):
        if value not in {item.value for item in SettingName}:
            raise ValueError("option setting must use a declared setting name")
        return value

    @model_validator(mode="after")
    def water_travel_metadata_matches_kind(self):
        is_water_travel = self.kind == "travel_to_water"
        has_source_metadata = (self.water_source_evidence_id is not None
                               and self.water_source_event_sequence is not None
                               and bool(self.water_route))
        if is_water_travel:
            if (self.activity_code != ActivityName.TRAVEL_TO_WATER_SOURCE.value
                    or self.target_location_id is None or not has_source_metadata
                    or sum(leg.travel_seconds for leg in self.water_route)
                    != self.estimated_duration_seconds):
                raise ValueError("water travel requires its own source, route and travel activity")
            if any(left.destination_location_id != right.origin_location_id
                   for left, right in zip(self.water_route, self.water_route[1:])):
                raise ValueError("water travel route legs must be contiguous")
        elif (self.activity_code == ActivityName.TRAVEL_TO_WATER_SOURCE.value
              or self.water_source_evidence_id is not None
              or self.water_source_event_sequence is not None or self.water_route):
            raise ValueError("water travel metadata is reserved for the typed travel option")
        has_wake_forecast = (self.expected_wake_at is not None
                             and self.expected_wake_label is not None
                             and self.travel_seconds is not None)
        if self.kind == "sleep_choice":
            if not has_wake_forecast:
                raise ValueError("sleep choices require a predicted wake time and readable label")
        elif (self.expected_wake_at is not None or self.expected_wake_label is not None
              or self.travel_seconds is not None):
            raise ValueError("wake forecasts are reserved for sleep choices")
        return self


class PreServiceMealWaitOption(DecisionOption):
    kind: Literal["pre_service_meal_wait"]
    opening_at: StrictInt = Field(gt=0)
    route_duration_estimate_seconds: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def meal_wait_metadata_is_typed(self):
        if (self.activity_code != ActivityName.PRE_SERVICE_MEAL_WAIT.value
                or self.target_location_id != "restaurant"
                or self.service_location_code != "restaurant"
                or self.service_window in (None, MealWindowName.STAFF_BREAK)
                or self.estimated_duration_seconds != 0):
            raise ValueError("pre-service meal waiting requires a guest restaurant opening and no activity duration")
        return self


class MealOpportunityDeclineOption(TypedModel):
    id: StrictStr
    kind: Literal["meal_opportunity_decline"]
    service_window: MealWindowName
    reason: StrictStr
    label: StrictStr
    estimated_duration_seconds: Literal[0] = 0

    @model_validator(mode="after")
    def meal_service_window_only(self):
        if self.service_window == MealWindowName.STAFF_BREAK:
            raise ValueError("meal opportunity cannot use a staff-break window")
        return self


class StaffWorkDemandContext(TypedModel):
    pending_orders: StrictInt = Field(ge=0)
    orders_in_preparation: StrictInt = Field(ge=0)
    oldest_wait_seconds: StrictInt = Field(ge=0)
    free_slots: StrictInt = Field(ge=0)
    slot_capacity: StrictInt = Field(ge=1, le=6)
    preparation_seconds: StrictInt = Field(gt=0)


class StaffWorkOption(TypedModel):
    id: str
    kind: Literal["task"]
    action: StaffWorkActionName
    task_id: str | None
    candidate_task_ids: list[str] = Field(default_factory=list)
    task_code: StaffWorkName
    task_status: StaffWorkStatusName
    communication_intent: NoticeIntentName | None = None
    owner_person_id: str | None = None
    commitment: StaffWorkCommitmentName | None = None
    rostered_meal_window_duty: StrictBool = False
    meal_demand: StaffWorkDemandContext | None = None
    remaining_shift_seconds: StrictInt | None = Field(default=None, ge=0)
    interrupts_activity: "ActivityInterruptionContext | None" = None
    reason: str
    label: str
    estimated_duration_seconds: int = Field(ge=0)

    @model_validator(mode="after")
    def communication_intent_matches_task_action(self):
        requires_intent = (self.task_code == StaffWorkName.GUEST_NOTICE_POSTING
                           and self.action == StaffWorkActionName.ACCEPT)
        if requires_intent != (self.communication_intent is not None):
            raise ValueError("accepting guest notice work requires one communication intent")
        if self.candidate_task_ids:
            if (self.task_id is not None or self.task_code != StaffWorkName.GUEST_ROOM_CLEANING
                    or self.action != StaffWorkActionName.ACCEPT
                    or self.task_status != StaffWorkStatusName.AVAILABLE
                    or self.owner_person_id is not None
                    or self.candidate_task_ids != sorted(set(self.candidate_task_ids))):
                raise ValueError("category work choices require stable unowned room-cleaning candidates")
        elif self.task_id is None:
            raise ValueError("concrete work choices require a task ID")
        return self


class StaffTaskOfferOption(TypedModel):
    id: str
    kind: Literal["staff_task_offer"]
    action: StaffTaskOfferActionName
    task_id: str | None
    offer_id: str | None = None
    candidate_task_ids: list[str] = Field(default_factory=list)
    task_code: StaffWorkName
    task_status: StaffWorkStatusName
    commitment: StaffWorkCommitmentName | None = None
    owner_person_id: str | None = None
    target_person_id: str
    target_location_id: str | None = None
    target_location_name: str | None = None
    offered_by_person_id: str | None = None
    offer_expires_at: int | None = Field(default=None, ge=0, strict=True)
    reason: str
    label: str
    estimated_duration_seconds: int = Field(ge=0)

    @model_validator(mode="after")
    def commitment_matches_offer_action(self):
        if (self.action in (StaffTaskOfferActionName.OFFER, StaffTaskOfferActionName.DECLINE)
                and self.commitment is not None):
            raise ValueError("offer and decline actions do not carry an acceptance commitment")
        if self.candidate_task_ids:
            if (self.action != StaffTaskOfferActionName.OFFER or self.task_id is not None
                    or self.task_code != StaffWorkName.GUEST_ROOM_CLEANING or self.offer_id is not None
                    or self.target_location_id is not None or self.target_location_name is not None
                    or self.candidate_task_ids != sorted(set(self.candidate_task_ids))):
                raise ValueError("category work offers require stable room-cleaning candidates")
        elif self.task_id is None:
            if (self.offer_id is None or self.action not in (StaffTaskOfferActionName.ACCEPT,
                                                             StaffTaskOfferActionName.DECLINE)
                    or self.task_code != StaffWorkName.GUEST_ROOM_CLEANING
                    or self.target_location_id is not None or self.target_location_name is not None):
                raise ValueError("category responses require a pending work offer")
        elif self.target_location_id is None or self.target_location_name is None:
            raise ValueError("concrete task offers require a target location")
        return self


class StaffContactTarget(TypedModel):
    """A stable staff identity and job used by typed work offer choices."""

    id: str
    name: str
    job_code: StaffJobName


class V3StaffWorkOfferOption(TypedModel):
    id: str
    kind: Literal["v3_staff_work_offer"]
    action: StaffTaskOfferActionName
    task_code: StaffWorkName
    task_id: str
    offer_id: str | None = None
    target_person_id: str | None = None
    target_person_name: str | None = None
    target_job_code: StaffJobName | None = None
    offered_by_person_id: str | None = None
    offered_by_person_name: str | None = None
    commitment: StaffWorkCommitmentName | None = None
    target_location_id: str | None = None
    target_location_name: str | None = None
    communicated_facts: dict[str, str | int | bool] = Field(default_factory=dict)
    interrupts_activity: "ActivityInterruptionContext | None" = None
    reason: str
    label: str
    estimated_duration_seconds: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def option_matches_offer_action(self):
        if self.action == StaffTaskOfferActionName.OFFER:
            if (self.offer_id is not None or self.target_person_id is None
                    or self.target_person_name is None or self.target_job_code is None
                    or self.offered_by_person_id is not None
                    or self.offered_by_person_name is not None or self.commitment is not None):
                raise ValueError("manager work offers require one typed staff target")
            if not self.communicated_facts:
                raise ValueError("manager work offers must communicate why the task is needed")
        elif (self.offer_id is None or self.target_person_id is None
              or self.target_person_name is not None or self.target_job_code is not None
              or ((self.offered_by_person_id is None) != (self.offered_by_person_name is None))
              or (self.offered_by_person_id is None
                  and self.communicated_facts.get("dispatch_source") != "management_work_queue")):
            raise ValueError("recipient choices require one identified pending work offer")
        if ((self.action == StaffTaskOfferActionName.ACCEPT)
                != (self.commitment is not None)):
            raise ValueError("only accepting a work offer carries a duty commitment")
        return self


class RoomVisitPrompt(TypedModel):
    request_id: str
    purpose: RoomVisitPurposeName
    requested_at: int = Field(ge=0)
    deadline_at: int = Field(gt=0)

    @model_validator(mode="after")
    def deadline_follows_request(self):
        if self.deadline_at <= self.requested_at:
            raise ValueError("room visit response deadline must follow the request")
        return self


class RoomVisitResponseOption(TypedModel):
    id: str
    kind: Literal["room_visit_response"]
    request_id: str
    action: RoomVisitResponseActionName
    reason: str
    label: str
    estimated_duration_seconds: Literal[0] = 0


class HousekeepingCleaningContext(TypedModel):
    visit_id: StrictInt = Field(gt=0)
    room_code: StrictStr
    housekeeper_code: StrictStr
    phase: Literal["permission", "cleaning"] = "cleaning"
    response_deadline_at: StrictInt | None = Field(default=None, gt=0)
    cleaning_due_at: StrictInt | None = Field(default=None, gt=0)


class HousekeepingCleaningResponseOption(TypedModel):
    id: str
    kind: Literal["housekeeping_cleaning_response"]
    visit_id: StrictInt = Field(gt=0)
    action: HousekeepingCleaningResponseActionName
    reason: str
    label: str
    estimated_duration_seconds: Literal[0] = 0


class PartyMealProposalContext(TypedModel):
    service_window: MealWindowName
    opening_at: StrictInt = Field(gt=0)
    invitee_ids: list[StrictStr] = Field(min_length=1, max_length=2)
    roster_evidence_id: StrictInt = Field(gt=0)
    schedule_evidence_id: StrictInt = Field(gt=0)


class PartyMealProposalOption(TypedModel):
    id: str
    kind: Literal["party_meal"]
    action: Literal[PartyMealActionName.PROPOSE]
    service_window: MealWindowName
    opening_at: StrictInt = Field(gt=0)
    invitee_ids: list[StrictStr] = Field(min_length=1, max_length=2)
    roster_evidence_id: StrictInt = Field(gt=0)
    schedule_evidence_id: StrictInt = Field(gt=0)
    reason: str
    label: str
    estimated_duration_seconds: Literal[0] = 0


class PartyMealInvitationContext(TypedModel):
    invitation_id: StrictStr
    plan_id: StrictStr
    initiator_id: StrictStr
    initiator_name: StrictStr
    service_window: MealWindowName
    opening_at: StrictInt = Field(gt=0)
    source_event_sequence: StrictInt = Field(gt=0)
    status: PartyMealInvitationStatusName


class PartyMealResponseOption(TypedModel):
    id: str
    kind: Literal["party_meal"]
    action: Literal[PartyMealActionName.ACCEPT, PartyMealActionName.DECLINE,
                    PartyMealActionName.WITHDRAW]
    invitation_id: StrictStr
    reason: str
    label: str
    estimated_duration_seconds: Literal[0] = 0


class PartyMealCancellationOption(TypedModel):
    id: str
    kind: Literal["party_meal"]
    action: Literal[PartyMealActionName.CANCEL]
    plan_id: StrictStr
    reason: str
    label: str
    estimated_duration_seconds: Literal[0] = 0


class RoomVisitAccessPrompt(TypedModel):
    request_id: str
    task_id: str
    target_location_id: str
    deadline_at: int = Field(gt=0)
    permission_granted: Literal[False] = False


class RoomVisitAccessOption(TypedModel):
    id: str
    kind: Literal["room_visit_access"]
    request_id: str
    action: RoomVisitAccessActionName
    reason: str
    label: str
    estimated_duration_seconds: Literal[0] = 0


class ReceptionInquiryNeedContext(TypedModel):
    id: str
    owner_id: str
    question_code: ReceptionQuestionName
    status: ReceptionInquiryStatusName
    trigger_event_sequence: StrictInt = Field(gt=0)
    reason: str = "You still need the latest road report."


class StaffRoomOfferContext(TypedModel):
    offer_id: str
    owner_id: str
    room_code: str
    expires_at: StrictInt = Field(gt=0)


class StaffRoomCoallocationContext(TypedModel):
    request_id: StrictStr
    owner_id: StrictStr
    requester_name: StrictStr
    room_code: StrictStr
    response_deadline_at: StrictInt = Field(gt=0)


class StaffRoomCoallocationOutcome(TypedModel):
    request_id: StrictStr
    status: Literal["pending", "approved", "not_approved", "not_completed", "cancelled"]
    room_code: StrictStr | None = None
    sleeping_entitlements: StrictInt | None = Field(default=None, ge=1)


class StaffRoomTimeSharingContext(TypedModel):
    request_id: StrictStr
    owner_id: StrictStr
    phase: Literal["holder_consent", "requester_consent", "holder_handover",
                   "holder_waiting", "requester_waiting", "requester_handover",
                   "successor_release"]
    interval_start_at: StrictInt = Field(ge=0)
    interval_end_at: StrictInt = Field(gt=0)
    response_deadline_at: StrictInt | None = Field(default=None, gt=0)
    generation: StrictInt = Field(ge=0, strict=True)
    allocation_event_sequence: StrictInt = Field(gt=0, strict=True)
    requester_name: StrictStr | None = None
    room_code: StrictStr | None = None
    sleeping_place_ordinal: StrictInt | None = Field(default=None, gt=0)


class StaffRoomOfferOption(TypedModel):
    id: str
    kind: Literal["staff_room_offer"]
    offer_id: str
    action: StaffRoomOfferActionName
    room_code: str
    reason: str
    label: str
    estimated_duration_seconds: Literal[0] = 0


class StaffRoomReleaseOption(TypedModel):
    id: str
    kind: Literal["staff_room_release"]
    room_code: StrictStr
    allocation_event_sequence: StrictInt = Field(gt=0, strict=True)
    reason: str
    label: str
    estimated_duration_seconds: Literal[0] = 0


class StaffRoomCoallocationOption(TypedModel):
    id: str
    kind: Literal["staff_room_coallocation"]
    request_id: StrictStr
    action: Literal["accept", "decline"]
    reason: str
    label: str
    estimated_duration_seconds: Literal[0] = 0


class StaffRoomTimeSharingOption(TypedModel):
    id: StrictStr
    kind: Literal["staff_room_time_sharing"]
    request_id: StrictStr
    action: Literal["holder_accept", "holder_decline", "requester_accept", "requester_decline",
                    "cancel", "handover", "release"]
    sleeping_place_generation: StrictInt = Field(ge=0, strict=True)
    allocation_event_sequence: StrictInt = Field(gt=0, strict=True)
    reason: StrictStr
    label: StrictStr
    estimated_duration_seconds: Literal[0] = 0


class StaffRoomTimeSharingRequestOption(TypedModel):
    id: StrictStr
    kind: Literal["staff_room_time_sharing_request"]
    target_location_id: Literal["reception"] = "reception"
    target_location_name: StrictStr
    interval_start_at: StrictInt = Field(ge=0)
    interval_end_at: StrictInt = Field(gt=0)
    interrupts_activity: "ActivityInterruptionContext | None" = None
    reason: StrictStr
    label: StrictStr
    estimated_duration_seconds: Literal[0] = 0


class DecisionPhaseName(StrEnum):
    JOINT = "joint"
    INTENTION = "intention"
    ACTION = "action"
    COMPETING = "competing"


class DecisionEnvelope(TypedModel):
    phase: DecisionPhaseName
    active_intention: StrictStr | None = None
    predecessor_boundary_sequence: StrictInt | None = Field(default=None, ge=1)
    candidate_ids: list[StrictStr] = Field(min_length=1, max_length=255)
    candidate_intentions: dict[StrictStr, StrictStr] = Field(default_factory=dict, max_length=255)

    @field_validator("candidate_ids")
    @classmethod
    def unique_candidate_ids(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("decision envelope candidates must be unique")
        return value


class IntentionChoiceOption(TypedModel):
    id: StrictStr
    kind: Literal["intention"]
    intention_code: IntentionName
    label: StrictStr
    reason: StrictStr
    feasible_action_ids: list[StrictStr] = Field(min_length=1, max_length=255)

    @field_validator("feasible_action_ids")
    @classmethod
    def unique_feasible_actions(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("an intention candidate cannot repeat a feasible action")
        return value


class StaffAccommodationRequestOption(TypedModel):
    id: str
    kind: Literal["staff_accommodation_request"]
    action: Literal["ask"] = "ask"
    target_location_id: Literal["reception"] = "reception"
    target_location_name: str
    interrupts_activity: "ActivityInterruptionContext | None" = None
    reason: str
    label: str
    estimated_duration_seconds: Literal[0] = 0


class ReceptionInquiryOption(TypedModel):
    id: str
    kind: Literal["reception_inquiry"]
    action: Literal["ask"] = "ask"
    inquiry_id: str
    question_code: ReceptionQuestionName
    target_location_id: Literal["reception"] = "reception"
    target_location_name: str
    interrupts_activity: "ActivityInterruptionContext | None" = None
    reason: str
    label: str
    estimated_duration_seconds: int = Field(ge=0)


class PersonalBeliefMemory(TypedModel):
    """Owner-private subjective claim frozen into a later D1 packet."""

    id: StrictStr = Field(min_length=1, max_length=160)
    claim: StrictStr = Field(min_length=1, max_length=600)
    uncertainty: StrictFloat | StrictInt = Field(ge=0, le=1)
    source_ids: list[StrictStr] = Field(min_length=1, max_length=4)
    origin_choice_id: StrictInt = Field(gt=0)
    simulation_time: StrictInt = Field(ge=0)
    revision_of_id: StrictStr | None = None

    @field_validator("claim")
    @classmethod
    def trim_claim(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("belief claim cannot be blank")
        return value

    @field_validator("source_ids")
    @classmethod
    def unique_sources(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("belief source IDs must be unique")
        return value


class DecisionPacket(TypedModel):
    request_id: str
    presentation: str | None = None
    contract_id: str
    contract_version: StrictInt
    decision_envelope: DecisionEnvelope | None = None
    simulation_time: int = Field(ge=0)
    meal_slot_capacity: StrictInt | None = Field(default=None, ge=1, le=6)
    meal_preparation_seconds: StrictInt | None = Field(default=None, gt=0)
    pre_service_meal_wait_lead_seconds: StrictInt = Field(default=0, ge=0)
    terms: dict[str, str]
    person: PersonState
    personal_beliefs: list[PersonalBeliefMemory] = Field(default_factory=list, max_length=5)
    active_activity: "ActivityInterruptionContext | None" = None
    meal_seat_wait: MealSeatWaitContext | None = None
    seated_meal_wait: SeatedMealWaitContext | None = None
    reception_inquiry_need: ReceptionInquiryNeedContext | None = None
    reception_service_wait: ReceptionServiceWaitContext | None = None
    guest_checkin_situation: GuestCheckInSituation | None = None
    staff_room_offer: StaffRoomOfferContext | None = None
    staff_room_coallocation: StaffRoomCoallocationContext | None = None
    staff_room_coallocation_outcomes: list[StaffRoomCoallocationOutcome] = Field(default_factory=list)
    staff_room_time_sharing: list[StaffRoomTimeSharingContext] = Field(default_factory=list)
    direct_reports: list[StaffDirectReportContext] = Field(default_factory=list, max_length=20)
    staff_contacts: list[StaffContactTarget] = Field(default_factory=list, max_length=40)
    pressure_definitions: dict[PressureName, PressureDefinition]
    pressure_deferral_policy: PressureDeferralPolicy
    meal_service_windows: dict[MealWindowName, MealServiceWindowDefinition] = Field(
        default_factory=lambda: MEAL_SERVICE_WINDOWS.copy(),
    )
    trait_definitions: dict[TraitName, TraitDefinition] = Field(default_factory=dict)
    condition_definitions: dict[ConditionName, ConditionDefinition] = Field(default_factory=dict)
    intention_definitions: dict[IntentionName, IntentionDefinition] = Field(default_factory=dict)
    activity_definitions: dict[ActivityName, ActivityDefinition] = Field(default_factory=dict)
    setting_definitions: dict[SettingName, SettingDefinition] = Field(default_factory=dict)
    known_evidence: list[KnownEvidence] = Field(max_length=30)
    known_understanding: list[KnownUnderstanding] = Field(default_factory=list, max_length=30)
    notice_interpretations: NoticeInterpretationProjection = Field(default_factory=NoticeInterpretationProjection)
    notice_observations: NoticeObservationProjection = Field(default_factory=NoticeObservationProjection)
    known_notice_board_locations: list[NoticeBoardLocationFact] = Field(default_factory=list, max_length=1)
    staff_work_definitions: dict[StaffWorkName, StaffWorkDefinition] = Field(default_factory=dict)
    room_visit_requests: list[RoomVisitPrompt] = Field(default_factory=list, max_length=255)
    room_visit_access: list[RoomVisitAccessPrompt] = Field(default_factory=list, max_length=255)
    active_housekeeping_cleaning: HousekeepingCleaningContext | None = None
    party_meal_invitations: list[PartyMealInvitationContext] = Field(default_factory=list, max_length=255)
    options: list[IntentionChoiceOption | PreServiceMealWaitOption | MealOpportunityDeclineOption | DecisionOption | PressureDeferralOption | MealSeatWaitOption | SeatedMealWaitOption | NoticeReadOption |
                  RestaurantEntranceSignReadOption |
                  NoticeDistributionOption | StaffNoticeCheckOption |
                  StaffWorkOption | StaffTaskOfferOption | V3StaffWorkOfferOption |
                  RoomVisitResponseOption | RoomVisitAccessOption |
                  HousekeepingCleaningResponseOption |
                  PartyMealProposalOption | PartyMealResponseOption | PartyMealCancellationOption |
                  ReceptionInquiryOption | ReceptionServiceWaitOption | StaffRoomOfferOption |
                  GuestCheckInOption | GuestMealScheduleResponseOption |
                  StaffRoomReleaseOption | StaffRoomCoallocationOption |
                  StaffAccommodationRequestOption | StaffRoomTimeSharingOption |
                  StaffRoomTimeSharingRequestOption] = Field(
        min_length=1, max_length=255,
    )

    @model_serializer(mode="wrap")
    def serialize_contract_fields(self, handler):
        data = handler(self)
        if self.contract_version < 41:
            data.pop("pre_service_meal_wait_lead_seconds", None)
        if self.contract_version < 50:
            data.pop("staff_contacts", None)
        return data

    @model_validator(mode="after")
    def restaurant_configuration_matches_packet_context(self):
        configuration_fields = {
            "meal_slot_capacity", "meal_preparation_seconds",
        }
        if self.seated_meal_wait is None:
            if (self.meal_slot_capacity is None
                    or self.meal_preparation_seconds is None):
                raise ValueError(
                    "meal capacity and preparation duration are required outside seated-wait packets"
                )
        elif (not configuration_fields.issubset(self.model_fields_set)
              or self.meal_slot_capacity is not None
              or self.meal_preparation_seconds is not None):
            raise ValueError(
                "seated-wait packets must explicitly set kitchen configuration values to null"
            )
        return self

    @model_validator(mode="after")
    def intention_activity_pairs_are_supported(self):
        if self.pre_service_meal_wait_lead_seconds not in PRE_SERVICE_MEAL_WAIT_LEAD_SECONDS_OPTIONS:
            raise ValueError("pre-service meal wait lead must be a declared run setting")
        expected_interruption = self.active_activity
        envelope = self.decision_envelope
        if envelope is not None:
            option_ids = [option.id for option in self.options]
            if envelope.candidate_ids != option_ids:
                raise ValueError("decision envelope must name the exact frozen candidates")
            if envelope.phase == DecisionPhaseName.INTENTION:
                if envelope.active_intention is not None or not all(
                        isinstance(option, IntentionChoiceOption) for option in self.options):
                    raise ValueError("intention phase must contain only intention candidates")
                if any(option.intention_code not in self.intention_definitions for option in self.options):
                    raise ValueError("intention phase candidates require declared intention definitions")
                if envelope.candidate_intentions:
                    raise ValueError("intention phase cannot declare action candidate intentions")
            if envelope.phase == DecisionPhaseName.ACTION and any(
                    isinstance(option, IntentionChoiceOption) for option in self.options):
                raise ValueError("action phase cannot contain intention candidates")
            if envelope.phase == DecisionPhaseName.ACTION:
                if (envelope.active_intention is None
                        or envelope.active_intention not in {item.value for item in self.intention_definitions}):
                    raise ValueError("action phase requires a declared active intention")
                if set(envelope.candidate_intentions) != set(option_ids):
                    raise ValueError("action phase must declare the intention for every frozen candidate")
                if any(code != envelope.active_intention for code in envelope.candidate_intentions.values()):
                    raise ValueError("action candidates must match the selected active intention")
                if any(isinstance(option, DecisionOption)
                       and option.intention_code.value != envelope.active_intention
                       for option in self.options):
                    raise ValueError("candidate intention must match the selected active intention")
            if envelope.phase == DecisionPhaseName.COMPETING:
                if (envelope.active_intention is not None
                        or set(envelope.candidate_intentions) != set(option_ids)
                        or any(code not in {item.value for item in self.intention_definitions}
                               for code in envelope.candidate_intentions.values())):
                    raise ValueError("competing choices require one declared intention per option")
                if any(isinstance(option, DecisionOption)
                       and envelope.candidate_intentions.get(option.id) != option.intention_code.value
                       for option in self.options):
                    raise ValueError("competing option intention must match its typed action")
            if envelope.phase == DecisionPhaseName.JOINT and self.contract_version >= 40:
                raise ValueError("new decision packets must declare an intention or action phase")
        elif self.contract_version >= 40:
            raise ValueError("new decision packets require a versioned decision envelope")
        if expected_interruption is not None:
            definition = self.activity_definitions.get(expected_interruption.activity_code)
            interruptible = bool(definition and (
                definition.interruptible_by_decision
                or (expected_interruption.status == ActivityStatusName.WAITING_RESOURCE
                    and expected_interruption.wait_reason in definition.interruptible_wait_reasons)
            ))
            if (not interruptible
                    or self.person.activity_id != expected_interruption.activity_id):
                raise ValueError("active activity context must identify this person's interruptible activity")
        meal_schedule_known = any(
            item.predicate == "meal_service_schedule"
            and item.subject_id == "restaurant"
            for item in self.known_evidence
        )
        for option in self.options:
            if isinstance(option, MealOpportunityDeclineOption):
                active_window = meal_window_at(self.simulation_time, self.meal_service_windows)
                opportunity_role_supported = (
                    (self.person.role == "guest" and self.contract_version >= 52)
                    or (self.person.role == "staff"
                        and self.contract_version >= STAFF_MEAL_OPPORTUNITY_CONTRACT_VERSION)
                )
                if (not opportunity_role_supported
                        or not meal_schedule_known or active_window != option.service_window
                        or option.id != f"meal:pass:{option.service_window.value}"):
                    raise ValueError("meal opportunity pass requires the owner's known open service window")
            elif (isinstance(option, DecisionOption)
                  and option.kind == "restaurant_meal_choice"
                  and option.service_window is not None
                  and ((self.contract_version >= 52 and self.person.role == "guest")
                       or (self.contract_version >= STAFF_MEAL_OPPORTUNITY_CONTRACT_VERSION
                           and self.person.role == "staff"))):
                if (not meal_schedule_known
                        or meal_window_at(self.simulation_time, self.meal_service_windows)
                        != option.service_window):
                    raise ValueError("meal opportunity requires the owner's current known window")
        seat_wait_options = [option for option in self.options if isinstance(option, MealSeatWaitOption)]
        if seat_wait_options:
            option = seat_wait_options[0]
            wait = self.meal_seat_wait
            if (len(seat_wait_options) != 1 or wait is None or expected_interruption is None
                    or expected_interruption.activity_code != ActivityName.EAT
                    or expected_interruption.status != ActivityStatusName.WAITING_RESOURCE
                    or expected_interruption.wait_reason != ActivityWaitReasonName.SEATING
                    or option.activity_id != wait.activity_id
                    or option.activity_id != expected_interruption.activity_id
                    or self.person.activity_id != option.activity_id
                    or option.people_ahead != wait.people_ahead
                    or option.deadline_at != wait.deadline_at
                    or wait.deadline_at != wait.requested_at + meal_seat_wait_seconds(
                        self.person.traits[TraitName.PATIENCE.value], wait.policy)):
                raise ValueError("continue-waiting option must match this person's active seat wait")
        elif self.meal_seat_wait is not None:
            raise ValueError("seat-wait context requires a matching continue-waiting option")
        seated_wait_options = [option for option in self.options
                               if isinstance(option, SeatedMealWaitOption)]
        if seated_wait_options:
            context = self.seated_meal_wait
            actions = {option.action for option in seated_wait_options}
            leave = next((option for option in seated_wait_options
                          if option.action == "leave_without_eating"), None)
            if (len(seated_wait_options) != 2 or context is None
                    or actions != {"continue_waiting", "leave_without_eating"}
                    or {option.order_id for option in seated_wait_options} != {context.order_id}
                    or context.elapsed_wait_seconds != self.simulation_time - context.seated_at
                    or context.elapsed_wait_seconds < 900
                    or context.review_due_at > self.simulation_time
                    or context.patience != self.person.traits.get("patience")
                    or leave is None or leave.target_location_id is None):
                raise ValueError("seated meal wait choices must match this person's due review")
        elif self.seated_meal_wait is not None:
            raise ValueError("seated meal wait context requires continue or leave choices")
        visit_request_ids = {request.request_id for request in self.room_visit_requests}
        if len(visit_request_ids) != len(self.room_visit_requests):
            raise ValueError("room visit prompt identifiers must be unique within one packet")
        cleaning_options = [option for option in self.options
                            if isinstance(option, HousekeepingCleaningResponseOption)]
        if cleaning_options:
            context = self.active_housekeeping_cleaning
            expected_actions = (
                {HousekeepingCleaningResponseActionName.ASK_TO_LEAVE,
                 HousekeepingCleaningResponseActionName.ALLOW_CLEANING}
                if context is not None and context.phase == "permission"
                else {HousekeepingCleaningResponseActionName.ASK_TO_LEAVE,
                      HousekeepingCleaningResponseActionName.LET_FINISH}
            )
            valid_context = bool(
                context is not None
                and ((context.phase == "permission"
                      and context.response_deadline_at is not None
                      and context.cleaning_due_at is None)
                     or (context.phase == "cleaning"
                         and context.response_deadline_at is None
                         and context.cleaning_due_at is not None))
            )
            minimum_contract_version = (
                49 if context is not None and context.phase == "permission" else 44
            )
            if (self.contract_version < minimum_contract_version or self.person.role != "guest"
                    or not valid_context or self.person.location_id != context.room_code
                    or {option.visit_id for option in cleaning_options} != {context.visit_id}
                    or {option.action for option in cleaning_options} != expected_actions):
                raise ValueError("cleaning responses must match this guest's active room visit")
        elif self.active_housekeeping_cleaning is not None:
            raise ValueError("active cleaning context requires its guest decision options")
        for option in self.options:
            if isinstance(option, (IntentionChoiceOption, SeatedMealWaitOption)):
                continue
            if isinstance(option, PreServiceMealWaitOption):
                next_opening = next_meal_opening_after(self.simulation_time, self.meal_service_windows)
                hunger_threshold = self.pressure_definitions[PressureName.HUNGER].offers_at
                activity = self.activity_definitions.get(ActivityName.PRE_SERVICE_MEAL_WAIT)
                if (self.contract_version < 41 or self.person.role != "guest"
                        or self.person.needs.get(PressureName.HUNGER.value, 0) < hunger_threshold
                        or self.pre_service_meal_wait_lead_seconds == 0
                        or activity is None or activity.pressure != PressureName.HUNGER
                        or not any(context.role == "guest" and SettingName.DINING in context.settings
                                   for context in activity.eligible_contexts)
                        or option.intention_code != IntentionName.OBTAIN_FOOD
                        or option.setting != SettingName.DINING.value
                        or option.service_window is None or next_opening is None
                        or (option.opening_at, option.service_window) != next_opening
                        or not 0 < option.opening_at - self.simulation_time
                        <= self.pre_service_meal_wait_lead_seconds
                        or option.target_location_id not in self.person.known_location_codes
                        or option.interrupts_activity != expected_interruption):
                    raise ValueError("pre-service meal wait must match this hungry guest's known upcoming opening")
                continue
            if (isinstance(option, DecisionOption)
                    and option.kind in {"restaurant_meal_choice", "restaurant_consume_choice",
                                        "restaurant_wait_choice"}
                    and self.person.role == "staff"):
                if self.contract_version < STAFF_MEAL_CONTRACT_VERSION:
                    raise ValueError("staff restaurant choices require the staff meal contract")
                if option.kind == "restaurant_meal_choice":
                    activity = self.activity_definitions.get(ActivityName.ORDER_STANDARD_MEAL)
                    hunger_due = self.person.needs.get(PressureName.HUNGER.value, 0) >= (
                        self.person.pressure_tolerances.get(
                            PressureName.HUNGER,
                            self.pressure_definitions[PressureName.HUNGER].offers_at,
                        )
                    )
                    informed_opportunity = (
                        self.contract_version >= STAFF_MEAL_OPPORTUNITY_CONTRACT_VERSION
                        and option.service_window is not None and meal_schedule_known
                        and meal_window_at(self.simulation_time, self.meal_service_windows)
                        == option.service_window
                    )
                    if (self.person.staff_profile is None
                            or self.person.staff_profile.duty_state not in
                            (StaffDutyStateName.BREAK_AVAILABLE, StaffDutyStateName.OFF_SHIFT)
                            or (not hunger_due and not informed_opportunity)
                            or activity is None
                            or not any(context.role == "staff"
                                       and SettingName.DINING in context.settings
                                       for context in activity.eligible_contexts)):
                        raise ValueError("staff meal choice must match due hunger or a known open meal opportunity")
                elif option.kind == "restaurant_consume_choice":
                    activity = self.activity_definitions.get(ActivityName.CONSUME_STANDARD_MEAL)
                    if (self.person.location_id != "restaurant" or activity is None
                            or not any(context.role == "staff"
                                       and SettingName.DINING in context.settings
                                       for context in activity.eligible_contexts)):
                        raise ValueError("staff meal consumption requires a ready meal at the restaurant")
                elif (self.person.location_id != "restaurant"
                      or option.target_location_id not in self.person.known_location_codes):
                    raise ValueError("staff table choice requires a known return location from the restaurant")
                continue
            if isinstance(option, DecisionOption) and option.kind == "travel_to_water":
                water_intention = (IntentionName.QUENCH_THIRST if self.contract_version >= 40
                                   else IntentionName.GET_WATER)
                if (option.intention_code != water_intention
                        or option.water_route[0].origin_location_id != self.person.location_id
                        or option.water_route[-1].destination_location_id != option.target_location_id
                        or option.target_location_id not in self.person.known_location_codes
                        or self.person.needs.get(PressureName.THIRST.value, 0)
                        < self.pressure_definitions[PressureName.THIRST].offers_at
                        or option.interrupts_activity != expected_interruption):
                    raise ValueError("water travel must match this owner's thirst, known destination, route and activity")
            if isinstance(option, PartyMealResponseOption):
                invitation_contexts = {item.invitation_id: item for item in self.party_meal_invitations}
                context = invitation_contexts.get(option.invitation_id)
                expected_status = (PartyMealInvitationStatusName.ACCEPTED
                                   if option.action == PartyMealActionName.WITHDRAW
                                   else PartyMealInvitationStatusName.PENDING)
                if (self.person.role != "guest" or context is None
                        or context.status != expected_status):
                    raise ValueError("party meal responses must match this guest's own invitation state")
                continue
            if isinstance(option, PartyMealCancellationOption):
                if self.person.role != "guest":
                    raise ValueError("only a guest can cancel their own party meal plan")
                continue
            if isinstance(option, PartyMealProposalOption):
                if self.person.role != "guest" or self.person.party_code is None:
                    raise ValueError("party meal proposals require a guest with an introduced party roster")
                continue
            if isinstance(option, PressureDeferralOption):
                if self.contract_version >= 42:
                    available_pressures = {
                        self.activity_definitions[ActivityName(candidate.activity_code)].pressure
                        for candidate in self.options if isinstance(candidate, DecisionOption)
                    }
                    review_interval = (pressure_deferral_review_interval(
                        self.person.pressure_deferrals.get(
                            option.pressure, PressureDeferralState(),
                        ).repeat_count,
                    ) if option.pressure in (PressureName.HUNGER,
                                              PressureName.RECREATION) else 3_600)
                    schedule_fact = next((fact for fact in self.known_evidence
                                          if fact.predicate == "meal_service_schedule"
                                          and fact.subject_id == "restaurant"
                                          and isinstance(fact.value, dict)), None)
                    local_second = self.simulation_time % 86_400
                    known_closed_meal_service = bool(
                        option.pressure == PressureName.HUNGER and schedule_fact
                        and not any(window.get("start_seconds", 0) <= local_second
                                    < window.get("end_seconds", 0)
                                    for window in schedule_fact.value.values()
                                    if isinstance(window, dict))
                    )
                    unknown_meal_service_schedule = (
                        option.pressure == PressureName.HUNGER and schedule_fact is None
                    )
                    if (not (option.pressure in available_pressures
                             or known_closed_meal_service
                             or unknown_meal_service_schedule)
                            or self.person.needs.get(option.pressure.value, 0)
                            < self.person.pressure_tolerances.get(
                                option.pressure,
                                self.pressure_definitions[option.pressure].offers_at,
                            )
                            or self.person.pressure_deferrals.get(
                                option.pressure, PressureDeferralState(),
                            ).review_at not in (None, self.simulation_time)
                            or option.review_interval_seconds != review_interval
                            or option.review_at != self.simulation_time + review_interval):
                        raise ValueError("pressure deferral must match an eligible v3 pressure review")
                    continue
                activity_options = [candidate for candidate in self.options
                                    if isinstance(candidate, DecisionOption)]
                deferral_options = [candidate for candidate in self.options
                                    if isinstance(candidate, PressureDeferralOption)]
                if (len(self.options) != 2 or len(deferral_options) != 1 or len(activity_options) != 1
                        or self.person.needs.get(option.pressure.value, 0)
                        < self.person.pressure_tolerances.get(
                            option.pressure, self.pressure_definitions[option.pressure].offers_at,
                        )
                        or self.person.pressure_deferrals.get(option.pressure, PressureDeferralState()).review_at
                        not in (None, self.simulation_time)):
                    raise ValueError("pressure deferral requires exactly two choices and one eligible activity "
                                     "at a review boundary")
                definition = self.activity_definitions[ActivityName(activity_options[0].activity_code)]
                if definition.pressure != option.pressure:
                    raise ValueError("pressure deferral must match the sole offered activity")
                if option.review_interval_seconds != pressure_deferral_review_interval(
                        self.person.pressure_deferrals.get(option.pressure, PressureDeferralState()).repeat_count):
                    raise ValueError("pressure deferral review interval does not match the codex policy")
                if option.review_at != self.simulation_time + option.review_interval_seconds:
                    raise ValueError("pressure deferral review must follow the frozen decision time")
                continue
            if (self.contract_version >= 42 and isinstance(option, DecisionOption)
                    and option.kind == "sleep_choice"):
                fatigue_tolerance = self.person.pressure_tolerances.get(
                    PressureName.FATIGUE,
                    self.pressure_definitions[PressureName.FATIGUE].offers_at,
                )
                if self.person.role == "guest":
                    destination = self.person.personal_room_code
                    eligible = destination is not None
                elif (self.person.role == "staff"
                      and self.contract_version >= STAFF_SLEEP_CONTRACT_VERSION):
                    destination = "staffroom"
                    eligible = (
                        self.person.staff_profile is not None
                        and self.person.staff_profile.duty_state == StaffDutyStateName.OFF_SHIFT
                    )
                else:
                    destination = None
                    eligible = False
                if (not eligible
                        or option.activity_code != ActivityName.SLEEP.value
                        or option.intention_code != IntentionName.REST
                        or option.target_location_id != destination
                        or option.expected_wake_at is None
                        or option.expected_wake_at <= self.simulation_time
                        or option.travel_seconds is None
                        or not option.expected_wake_label
                        or self.person.needs.get(PressureName.FATIGUE.value, 0) < fatigue_tolerance):
                    raise ValueError("sleep choice must match this fatigued person's eligible rest destination")
                continue
            if isinstance(option, MealSeatWaitOption):
                continue
            if isinstance(option, RoomVisitAccessOption):
                access_ids = {request.request_id for request in self.room_visit_access}
                if (self.person.role != "staff"
                        or self.person.staff_profile.job_code != StaffJobName.HOUSEKEEPER
                        or option.request_id not in access_ids):
                    raise ValueError("room access choices require this housekeeper's timed-out visit")
                continue
            if isinstance(option, RoomVisitResponseOption):
                if self.person.role != "guest" or option.request_id not in visit_request_ids:
                    raise ValueError("room visit responses require this guest's own pending request")
                continue
            if isinstance(option, HousekeepingCleaningResponseOption):
                continue
            if isinstance(option, StaffAccommodationRequestOption):
                policy_known = any(
                    item.predicate == EvidencePredicate.STAFF_ACCOMMODATION_POLICY.value
                    and item.subject_id == "hotel" for item in self.known_evidence
                )
                if (self.person.role != "staff" or self.person.staff_profile is None
                        or self.person.staff_profile.duty_state != StaffDutyStateName.OFF_SHIFT
                        or self.person.personal_room_code is not None or not policy_known
                        or self.staff_room_offer is not None
                        or self.person.needs.get(PressureName.FATIGUE.value, 0)
                        < self.pressure_definitions[PressureName.FATIGUE].offers_at
                        or option.interrupts_activity != expected_interruption):
                    raise ValueError("staff accommodation request must match this person's fatigue, duty, room, "
                                     "policy knowledge and current activity")
                continue
            if isinstance(option, StaffRoomTimeSharingRequestOption):
                if (self.person.role != "staff" or self.person.staff_profile is None
                        or self.person.staff_profile.duty_state != StaffDutyStateName.OFF_SHIFT
                        or self.person.personal_room_code is not None
                        or self.person.needs.get(PressureName.FATIGUE.value, 0)
                        < self.pressure_definitions[PressureName.FATIGUE].offers_at
                        or option.interval_start_at != self.simulation_time
                        or option.interval_end_at != next_staff_shift_start(
                            self.person.staff_profile.schedule_code, self.simulation_time)
                        or option.interrupts_activity != expected_interruption):
                    raise ValueError("time-sharing request must match this person's off-duty interval and eligibility")
                continue
            if isinstance(option, StaffRoomOfferOption):
                context = self.staff_room_offer
                if (self.person.role != "staff" or context is None
                        or context.owner_id != self.person.id
                        or option.offer_id != context.offer_id or option.room_code != context.room_code):
                    raise ValueError("staff room responses must match this person's current offer")
                continue
            if isinstance(option, StaffRoomReleaseOption):
                if (self.contract_version < STAFF_ROOM_RELEASE_CONTRACT_VERSION
                        or self.person.role != "staff" or self.person.staff_profile is None
                        or self.person.is_asleep
                        or self.person.personal_room_code != option.room_code
                        or self.person.location_id == option.room_code
                        or self.person.needs.get(PressureName.FATIGUE.value, 0)
                        >= self.pressure_definitions[PressureName.FATIGUE].offers_at
                        or (self.person.personal_room_allocation_event_sequence is not None
                            and option.allocation_event_sequence
                            != self.person.personal_room_allocation_event_sequence)):
                    raise ValueError("staff room release must match this awake owner's active grant")
                continue
            if isinstance(option, StaffRoomCoallocationOption):
                context = self.staff_room_coallocation
                if (self.person.role != "staff" or context is None
                        or context.owner_id != self.person.id
                        or option.request_id != context.request_id):
                    raise ValueError("co-allocation response must match this holder's proposal")
                continue
            if isinstance(option, StaffRoomTimeSharingOption):
                if (self.person.role != "staff" or not any(
                        context.owner_id == self.person.id and context.request_id == option.request_id
                        for context in self.staff_room_time_sharing)):
                    raise ValueError("time-sharing action must match this person's private relay")
                continue
            if isinstance(option, StaffWorkOption):
                definition = self.staff_work_definitions.get(option.task_code)
                if definition is None:
                    raise ValueError(f"Task option {option.id!r} has no declared work definition")
                if self.person.role != "staff" or self.person.staff_profile.job_code not in definition.eligible_jobs:
                    raise ValueError(f"Task option {option.id!r} is not eligible for this person's job")
                if option.action == StaffWorkActionName.ACCEPT:
                    if option.task_status != StaffWorkStatusName.AVAILABLE or option.owner_person_id is not None:
                        raise ValueError("only unowned available work can be accepted")
                    expected_commitment = (
                        StaffWorkCommitmentName.SHIFT_DUTY
                        if (self.person.staff_profile.duty_state == StaffDutyStateName.ON_SHIFT
                            or (self.person.staff_profile.duty_state == StaffDutyStateName.BREAK_AVAILABLE
                                and not definition.allow_off_shift_volunteer)
                            or option.rostered_meal_window_duty)
                        else StaffWorkCommitmentName.VOLUNTARY
                        if (self.person.staff_profile.duty_state == StaffDutyStateName.OFF_SHIFT
                            or (self.person.staff_profile.duty_state == StaffDutyStateName.BREAK_AVAILABLE
                                and definition.allow_off_shift_volunteer))
                        else None
                    )
                    if expected_commitment is None or option.commitment != expected_commitment:
                        raise ValueError("work acceptance must distinguish scheduled duty from voluntary help")
                    expected_remaining = (self.person.staff_profile.remaining_shift_seconds
                                          if self.person.staff_profile.duty_state == StaffDutyStateName.ON_SHIFT
                                          else None)
                    if option.remaining_shift_seconds != expected_remaining:
                        raise ValueError("work option remaining shift time must match the frozen staff profile")
                    if (option.rostered_meal_window_duty
                            and option.task_code != StaffWorkName.KITCHEN_PREPARATION):
                        raise ValueError("only meal-window kitchen duty may extend a rostered shift")
                    if option.interrupts_activity != expected_interruption:
                        raise ValueError("work acceptance must preserve the frozen activity interruption context")
                elif option.action in (StaffWorkActionName.RESUME, StaffWorkActionName.RELEASE,
                                       StaffWorkActionName.DEFER):
                    declines_available_reception = (
                        option.action == StaffWorkActionName.DEFER
                        and option.task_code == StaffWorkName.RECEPTION_SERVICE
                        and option.task_status in (StaffWorkStatusName.AVAILABLE,
                                                   StaffWorkStatusName.PAUSED)
                        and option.owner_person_id is None
                        and option.commitment == StaffWorkCommitmentName.VOLUNTARY
                    )
                    declines_voluntary_cook_work = (
                        option.action == StaffWorkActionName.DEFER
                        and option.task_code == StaffWorkName.KITCHEN_PREPARATION
                        and option.task_status == StaffWorkStatusName.AVAILABLE
                        and option.owner_person_id is None
                        and option.commitment == StaffWorkCommitmentName.VOLUNTARY
                    )
                    resumes_handed_off_reception = (
                        option.action == StaffWorkActionName.RESUME
                        and option.task_code == StaffWorkName.RECEPTION_SERVICE
                        and option.task_status == StaffWorkStatusName.PAUSED
                        and option.owner_person_id is None
                        and option.commitment == StaffWorkCommitmentName.SHIFT_DUTY
                        and option.remaining_shift_seconds
                        == self.person.staff_profile.remaining_shift_seconds
                    )
                    if (not declines_available_reception and not declines_voluntary_cook_work
                            and not resumes_handed_off_reception
                            and (option.task_status != StaffWorkStatusName.PAUSED
                                 or option.owner_person_id != self.person.id)):
                        raise ValueError("paused work actions are only valid for the owning person")
                    if option.interrupts_activity is not None:
                        raise ValueError("paused work responses cannot interrupt another activity")
                    if (option.commitment is not None and not declines_available_reception
                            and not declines_voluntary_cook_work
                            and not resumes_handed_off_reception):
                        raise ValueError("paused work responses do not carry a new work commitment")
                else:
                    raise ValueError("unsupported staff work action")
                continue
            if isinstance(option, DecisionOption):
                required_interruption = (expected_interruption
                                         if expected_interruption is not None and option.kind != "continue" else None)
                if option.interrupts_activity != required_interruption:
                    raise ValueError("activity choices must match the frozen interruption context")
            if isinstance(option, StaffTaskOfferOption):
                definition = self.staff_work_definitions.get(option.task_code)
                if definition is None:
                    raise ValueError(f"Task offer {option.id!r} has no declared work definition")
                if self.person.role != "staff" or self.person.staff_profile is None:
                    raise ValueError("task offers require a staff decision owner")
                if option.action == StaffTaskOfferActionName.OFFER:
                    direct_report = next((item for item in self.direct_reports
                                          if item.id == option.target_person_id), None)
                    if (option.task_status != StaffWorkStatusName.AVAILABLE
                            or option.owner_person_id is not None or direct_report is None
                            or direct_report.job_code not in definition.eligible_jobs
                            or direct_report.id == self.person.id
                            or option.offered_by_person_id is not None
                            or option.offer_expires_at is not None):
                        raise ValueError("offers require unowned available work and an eligible direct report")
                elif option.action in (StaffTaskOfferActionName.ACCEPT,
                                       StaffTaskOfferActionName.DECLINE):
                    if (option.task_status != StaffWorkStatusName.OFFERED
                            or option.owner_person_id is not None
                            or option.target_person_id != self.person.id
                            or self.person.staff_profile.job_code not in definition.eligible_jobs
                            or self.person.staff_profile.reports_to is None
                            or option.offered_by_person_id != self.person.staff_profile.reports_to.id
                            or option.offer_expires_at is None
                            or option.offer_expires_at <= self.simulation_time):
                        raise ValueError("offer responses are only valid for this person's pending offer")
                    if (self.contract_version >= STAFF_WORK_COMMITMENT_CONTRACT_VERSION
                            and option.action == StaffTaskOfferActionName.ACCEPT):
                        duty_state = self.person.staff_profile.duty_state
                        expected_commitment = (
                            StaffWorkCommitmentName.VOLUNTARY
                            if duty_state == StaffDutyStateName.OFF_SHIFT
                            and definition.allow_off_shift_volunteer else
                            StaffWorkCommitmentName.SHIFT_DUTY
                            if duty_state == StaffDutyStateName.ON_SHIFT else None
                        )
                        if expected_commitment is None or option.commitment != expected_commitment:
                            raise ValueError("offer acceptance commitment must match current duty eligibility")
                    elif (option.action == StaffTaskOfferActionName.ACCEPT
                          and option.commitment is not None):
                        raise ValueError("legacy offer acceptance cannot carry a commitment")
                    elif option.action == StaffTaskOfferActionName.DECLINE and option.commitment is not None:
                        raise ValueError("declining an offer does not carry an acceptance commitment")
                else:
                    raise ValueError("unsupported task offer action")
                continue
            if isinstance(option, V3StaffWorkOfferOption):
                definition = self.staff_work_definitions.get(option.task_code)
                if (self.contract_version < 50 or definition is None
                        or self.person.role != "staff" or self.person.staff_profile is None):
                    raise ValueError("v3 work offers require a v50 staff packet and declared task")
                if option.action == StaffTaskOfferActionName.OFFER:
                    target = next((item for item in self.staff_contacts
                                   if item.id == option.target_person_id), None)
                    if (self.person.staff_profile.job_code not in {
                            StaffJobName.HOTEL_MANAGER, StaffJobName.DEPUTY_MANAGER}
                            or target is None or target.job_code not in definition.eligible_jobs
                            or target.id == self.person.id or not option.task_id):
                        raise ValueError("manager work offers require a qualified contact and existing task")
                else:
                    if (option.target_person_id != self.person.id
                            or self.person.staff_profile.job_code not in definition.eligible_jobs
                            or not option.offer_id):
                        raise ValueError("v3 offer responses require the eligible recipient")
                    if (option.action == StaffTaskOfferActionName.ACCEPT
                            and option.commitment not in (StaffWorkCommitmentName.SHIFT_DUTY,
                                                          StaffWorkCommitmentName.VOLUNTARY)):
                        raise ValueError("v3 work acceptance must identify duty or voluntary commitment")
                    if option.action == StaffTaskOfferActionName.ACCEPT:
                        if option.interrupts_activity != expected_interruption:
                            raise ValueError("accepted v3 work offer must match the frozen interruption context")
                    elif option.interrupts_activity is not None:
                        raise ValueError("declining a v3 work offer cannot interrupt an activity")
                continue
            if isinstance(option, NoticeReadOption):
                if self.person.role != "guest" or option.interrupts_activity != expected_interruption:
                    raise ValueError("board reading is guest work and must preserve interruption context")
                if self.contract_version >= 39 and option.posted_event_sequence is None:
                    raise ValueError("v39 board-reading options must identify the exact posted notice")
                continue
            if isinstance(option, RestaurantEntranceSignReadOption):
                if (self.contract_version < 40 or self.person.role not in {"guest", "staff"}
                        or self.person.location_id != "corridor-f0"
                        or option.sign_event_sequence <= 0):
                    raise ValueError("restaurant sign reading requires a current hotel person at its entrance")
                continue
            if isinstance(option, NoticeDistributionOption):
                if (self.contract_version < 39 or self.person.role != "staff"
                        or self.person.staff_profile is None
                        or self.person.staff_profile.job_code != StaffJobName.HOTEL_MANAGER.value):
                    raise ValueError("notice distribution requires a v39 Hotel Manager packet")
                continue
            if isinstance(option, StaffNoticeCheckOption):
                if (self.contract_version < 39 or self.person.role != "staff"
                        or option.interrupts_activity != expected_interruption
                        or not any(fact.board_id == "staffroom-information-board"
                                   and fact.location_code == "staff-room"
                                   for fact in self.known_notice_board_locations)):
                    raise ValueError("staff noticeboard check requires the known staffroom board fact")
                continue
            if isinstance(option, ReceptionInquiryOption):
                need = self.reception_inquiry_need
                if (self.person.role != "guest" or need is None
                        or need.owner_id != self.person.id
                        or need.status != ReceptionInquiryStatusName.OPEN
                        or option.inquiry_id != need.id
                        or option.question_code != need.question_code
                        or "reception" not in self.person.known_location_codes
                        or option.interrupts_activity != expected_interruption):
                    raise ValueError("reception inquiry option must match this guest's open need")
                continue
            if isinstance(option, ReceptionServiceWaitOption):
                wait = self.reception_service_wait
                eligible_role = (self.person.role == "guest"
                                 and wait is not None
                                 and wait.question_code == ReceptionQuestionName.ROAD_STATUS) or (
                                     self.person.role == "staff"
                                     and wait is not None
                                     and wait.question_code == ReceptionQuestionName.STAFF_ACCOMMODATION)
                if (not eligible_role or wait is None
                        or wait.owner_id != self.person.id
                        or option.request_id != wait.request_id):
                    raise ValueError("reception waiting choices require this guest's own queued request")
                continue
            if isinstance(option, GuestCheckInOption):
                situation = self.guest_checkin_situation
                if (self.person.role != "guest" or self.person.location_id != "lobby"
                        or self.person.personal_room_code is not None or situation is None
                        or situation.request_status in {"waiting", "servicing"}
                        or (situation.request_status == "paused" and option.action == "request")):
                    raise ValueError("guest check-in choice must match this unassigned lobby guest")
                if ((option.action == "defer") != (option.review_at is not None)):
                    raise ValueError("check-in deferral must match a review time")
                continue
            if isinstance(option, GuestMealScheduleResponseOption):
                if (self.contract_version < 51 or self.person.role != "staff"
                        or self.person.staff_profile is None
                        or self.person.staff_profile.job_code != StaffJobName.RECEPTIONIST):
                    raise ValueError("meal-schedule responses require a v51 Receptionist packet")
                continue
            if isinstance(option, MealOpportunityDeclineOption):
                continue
            intention = self.intention_definitions.get(option.intention_code)
            if intention is None:
                raise ValueError(f"Option {option.id!r} has no declared intention definition")
            activity = self.activity_definitions.get(ActivityName(option.activity_code))
            if activity is None:
                raise ValueError(f"Option {option.id!r} has no declared activity definition")
            if not any(context.role == self.person.role
                       and SettingName(option.setting) in context.settings
                       for context in activity.eligible_contexts):
                raise ValueError(f"Option {option.id!r} is not eligible for this person's role and setting")
            if activity.pressure != intention.pressure:
                raise ValueError(
                    f"Option {option.id!r} activity pressure does not support its intention"
                )
            if activity.meal_service is not None:
                meal = activity.meal_service
                if self.person.role == "guest":
                    guest_windows = {name: window for name, window in self.meal_service_windows.items()
                                     if name != MealWindowName.STAFF_BREAK}
                    expected_window = meal_window_at(self.simulation_time, guest_windows)
                    expected_location = meal.guest_location_code
                else:
                    on_break = False
                    if self.person.staff_profile and self.person.staff_profile.schedule_code:
                        _, current_duty, _ = staff_duty_context(
                            self.person.staff_profile.schedule_code, self.simulation_time,
                            ({self.person.staff_profile.schedule_code: {
                                "start_seconds": self.person.staff_profile.break_start_seconds,
                                "end_seconds": self.person.staff_profile.break_end_seconds,
                            }} if self.person.staff_profile.break_start_seconds is not None else None),
                        )
                        on_break = current_duty == StaffDutyStateName.BREAK_AVAILABLE
                    expected_window = (meal.staff_window
                                       if (on_break and self.person.staff_profile is not None
                                           and self.person.staff_profile.duty_state
                                           == StaffDutyStateName.BREAK_AVAILABLE
                                           and meal.requires_staff_break)
                                       else None)
                    expected_location = meal.staff_location_code
                    if expected_window is not None:
                        break_window = self.meal_service_windows.get(MealWindowName.STAFF_BREAK)
                        schedule = STAFF_SCHEDULE_DEFINITIONS[self.person.staff_profile.schedule_code]
                        expected_break_start = (self.person.staff_profile.break_start_seconds
                                                if self.person.staff_profile.break_start_seconds is not None
                                                else schedule.break_start_seconds)
                        expected_break_end = (self.person.staff_profile.break_end_seconds
                                              if self.person.staff_profile.break_end_seconds is not None
                                              else schedule.break_end_seconds)
                        if (break_window is None
                                or break_window.start_seconds != expected_break_start
                                or break_window.end_seconds != expected_break_end):
                            raise ValueError("staff meal packet must include this person's scheduled break window")
                actual_location = option.target_location_id or self.person.location_id
                if (expected_window is None or option.service_window != expected_window
                        or option.service_location_code != expected_location
                        or actual_location != expected_location):
                    raise ValueError(
                        f"Option {option.id!r} does not match this person's current meal service"
                    )
            elif (option.service_window is not None or option.service_location_code is not None) and not (
                    isinstance(option, PreServiceMealWaitOption)
                    or (isinstance(option, DecisionOption)
                        and option.kind == "restaurant_meal_choice"
                        and option.service_window is not None
                        and ((self.contract_version >= 52 and self.person.role == "guest")
                             or (self.contract_version >= STAFF_MEAL_OPPORTUNITY_CONTRACT_VERSION
                                 and self.person.role == "staff")))):
                raise ValueError(f"Option {option.id!r} includes metadata for a non-meal activity")
        offer_target_ids = {
            option.target_person_id for option in self.options
            if isinstance(option, StaffTaskOfferOption) and option.action == StaffTaskOfferActionName.OFFER
        }
        direct_report_ids = [report.id for report in self.direct_reports]
        if (len(direct_report_ids) != len(set(direct_report_ids))
                or set(direct_report_ids) != offer_target_ids):
            raise ValueError("direct-report context must match task offer choices")
        v3_offer_targets = {
            option.target_person_id for option in self.options
            if isinstance(option, V3StaffWorkOfferOption)
            and option.action == StaffTaskOfferActionName.OFFER
        }
        staff_contact_ids = [contact.id for contact in self.staff_contacts]
        if (len(staff_contact_ids) != len(set(staff_contact_ids))
                or set(staff_contact_ids) != v3_offer_targets
                or (self.staff_contacts and self.person.staff_profile is None)
                or (self.staff_contacts and self.person.staff_profile.job_code not in {
                    StaffJobName.HOTEL_MANAGER, StaffJobName.DEPUTY_MANAGER
                })):
            raise ValueError("manager staff contacts must match v3 offer targets")
        return self

    @field_validator("meal_slot_capacity")
    @classmethod
    def meal_slot_capacity_is_declared(cls, value):
        if value is not None and value not in MEAL_SLOT_CAPACITY_VALUES:
            raise ValueError("meal slot capacity must be a declared experiment value")
        return value

    @field_validator("meal_preparation_seconds")
    @classmethod
    def meal_preparation_duration_is_supported(cls, value):
        if value is not None and not 1 <= value <= 32_767:
            raise ValueError("meal preparation duration must be between 1 and 32767 seconds")
        return value

    @field_validator("contract_id")
    @classmethod
    def current_contract_id_only(cls, value):
        if value != CONTRACT_ID:
            raise ValueError("Decision packet contract identifier is unsupported")
        return value

    @field_validator("contract_version")
    @classmethod
    def current_contract_version_only(cls, value):
        if not MIN_SUPPORTED_CONTRACT_VERSION <= value <= CONTRACT_VERSION:
            raise ValueError("Decision packet contract version is unsupported")
        return value


class ChoiceAnswer(TypedModel):
    request_id: str
    option_id: str
    provider: str
    model: str | None = None
    probabilities: dict[str, float] = Field(default_factory=dict)
    usage: dict = Field(default_factory=dict)
