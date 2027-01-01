"""Frozen owner-scoped D1 choice persistence for v3 Runs."""

from asgiref.sync import async_to_sync
from django.db import transaction
from django.db.models import Q
import inspect
import os
from decimal import Decimal

from uuid import uuid4

from world.codex import (
    ActivityName,
    ACTIVITY_DEFINITIONS,
    CODEX,
    CONDITION_DEFINITIONS,
    CONTRACT_ID,
    CONTRACT_VERSION,
    INTENTION_DEFINITIONS,
    PRESSURE_DEFINITIONS,
    PRESSURE_DEFERRAL_POLICY,
    SETTING_DEFINITIONS,
    STAFF_JOB_DEFINITIONS,
    STAFF_SCHEDULE_DEFINITIONS,
    STAFF_WORK_DEFINITIONS,
    TRAIT_DEFINITIONS,
    DecisionEnvelope,
    DecisionOption,
    GuestCheckInOption,
    GuestCheckInSituation,
    KnownEvidence,
    DecisionPacket,
    MealOpportunityDeclineOption,
    MealServiceWindowDefinition,
    PreServiceMealWaitOption,
    SeatedMealWaitContext,
    SeatedMealWaitOption,
    IntentionChoiceOption,
    HousekeepingCleaningContext,
    HousekeepingCleaningResponseActionName,
    HousekeepingCleaningResponseOption,
    PersonalBeliefMemory,
    DecisionPhaseName,
    IntentionName,
    MealWindowName,
    PressureName,
    PersonState,
    PressureDeferralOption,
    StaffDutyStateName,
    StaffJobName,
    StaffProfile,
    StaffWorkActionName,
    StaffWorkCommitmentName,
    StaffWorkName,
    StaffWorkStatusName,
    StaffWorkOption,
    StaffContactTarget,
    V3StaffWorkOfferOption,
    SettingName,
    StaffScheduleName,
    TraitName,
    WaterRouteLeg,
    pressure_deferral_review_interval,
    staff_duty_context,
)
from world.decision import DecisionError, provider_for
from world.models import (
    Evidence, Person, Run, V3ChoiceRequest, V3GuestCheckIn, V3GuestCheckInDeferral,
    V3CookWorkDeferral, V3MealServiceWait, V3RestaurantOrder, V3SleepEpisode, WorldEvent,
    V3GuestRoomAssignment, V3HousekeepingObligation, V3HousekeepingVisit,
    V3PersonBelief, V3WaterJourney, V3RecreationEpisode, V3CookReturnJourney,
    V3StaffWorkOffer, V3GuestMealScheduleQuestion, V3ReceptionistReturnJourney,
)
from world.run_runtime_commands import assert_run_lease_locked, complete_run_command_locked
from world.provider_attempt_history import (
    ProviderAttemptHistoryError, ProviderAttemptRecorder, bind_provider_attempt_recorder,
    claim_choice_invocation_locked, create_choice_invocation_locked,
)
from world.models import ProviderInvocation, ProviderSubmission
from world.v3.hotel import cook_is_available
from world.v3.hunger import effective_hunger, guest_hunger_choice_due
from world.v3.pressure_definitions import pressure_definitions_for_person
from world.v3.thirst import effective_thirst, tolerance_for
from world.v3.restaurant import (
    effective_cook_slot_capacity, accept_kitchen_work, start_preparation,
)
from world.v3.routing import shortest_route
from world.v3.water import water_source_accessible, water_source_setting


_V3_UNAVAILABLE_TERMS = {
    "meal_service_schedule", "meal_service_window", "party_meal_plan",
    "party_meal_invitation", "party_roster", "party_meal_response",
    "party_meal_plan_opening", "party_meal_plan_cancellation", "sleep",
}
TERMS = {key: meaning for key, meaning in CODEX.items()
         if key not in _V3_UNAVAILABLE_TERMS}
TERMS["v3_sleep"] = (
    "Sleep is a voluntary guest choice in their assigned room. Overnight natural sleep ends when refreshed; "
    "a daytime nap ends when refreshed or after its provisional 90-minute cap. Wake forecasts include route "
    "time and are estimates, not alarms or guarantees."
)


def _knows_meal_service_schedule(run: Run, person: Person, at: int) -> bool:
    return Evidence.objects.filter(
        run=run, owner=person, subject_code="restaurant",
        predicate="meal_service_schedule", learned_at__lte=at,
    ).exists()


def _known_meal_service_location_codes(run: Run, person: Person, at: int) -> set[str]:
    """Project locations named by this person's learned meal-service facts."""
    subject_codes = Evidence.objects.filter(
        run=run, owner=person, predicate="meal_service_schedule", learned_at__lte=at,
    ).values_list("subject_code", flat=True)
    return set(run.locations.filter(code__in=subject_codes).values_list("code", flat=True))


def _guest_meal_choice_location_available(run: Run, guest: Person) -> bool:
    from world.scenarios.manifest import run_supports_first_hotel_public_guest_meal_origins

    if run_supports_first_hotel_public_guest_meal_origins(run):
        from world.v3.restaurant import guest_meal_route

        return guest_meal_route(run, guest, allow_public=True) is not None
    assignment = getattr(guest, "v3_room_assignment", None)
    if assignment is not None and assignment.room_id == guest.location_id:
        return True
    return ((run.scenario_manifest or {}).get("definition_version") in {"5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"}
            and guest.location.code == "restaurant")


def _guest_meal_opportunity_location_available(run: Run, guest: Person) -> bool:
    from world.scenarios.manifest import run_supports_first_hotel_public_guest_meal_origins

    if not run_supports_first_hotel_public_guest_meal_origins(run):
        return _guest_meal_choice_location_available(run, guest)
    from world.v3.restaurant import guest_meal_route

    return guest_meal_route(run, guest, allow_public=True) is not None


def guest_recreation_choice_due(run: Run, guest: Person) -> bool:
    """Return whether this guest can presently choose the declared assigned-room TV activity."""
    from world.scenarios.manifest import run_supports_first_hotel_guest_tv_recreation
    from world.v3.recreation_pressure import effective_recreation

    assignment = getattr(guest, "v3_room_assignment", None)
    if (not run_supports_first_hotel_guest_tv_recreation(run)
            or assignment is None
            or V3RecreationEpisode.objects.filter(
                run=run, person=guest,
                status__in=(V3RecreationEpisode.Status.TRAVELLING,
                            V3RecreationEpisode.Status.WATCHING,
                            V3RecreationEpisode.Status.READING),
            ).exists()
            or effective_recreation(
                guest.recreation, guest.recreation_growth_remainder,
            ) < Decimal(str(PRESSURE_DEFINITIONS[PressureName.RECREATION].offers_at))):
        return False

    state = (guest.pressure_deferrals or {}).get("recreation", {})
    if state.get("review_at") is not None and state["review_at"] > run.simulation_time:
        return False
    room = assignment.room
    if "watch_tv" not in room.activities or "guest" not in room.access_roles:
        return False

    route, _ = shortest_route(run, guest.location_id, room.pk)
    return route is not None


def _guest_reading_options(run: Run, guest: Person | None, *,
                           room_unavailable: bool = False) -> tuple[list[DecisionOption], list, set[str]]:
    """Build read choices from owner facts, the guest's assignment, and live routes."""
    from world.scenarios.manifest import run_supports_first_hotel_guest_reading
    from world.knowledge import EvidencePredicate, KnownEvidence
    from world.v3.recreation_pressure import effective_recreation

    if (guest is None or not run_supports_first_hotel_guest_reading(run)
            or effective_recreation(
                guest.recreation, guest.recreation_growth_remainder,
            ) < Decimal(str(PRESSURE_DEFINITIONS[PressureName.RECREATION].offers_at))):
        return [], [], set()
    if V3RecreationEpisode.objects.filter(
        run=run, person=guest,
        status__in=(V3RecreationEpisode.Status.TRAVELLING,
                    V3RecreationEpisode.Status.WATCHING,
                    V3RecreationEpisode.Status.READING),
    ).exists():
        return [], [], set()
    public_facts = list(Evidence.objects.filter(
        run=run, owner=guest,
        predicate=EvidencePredicate.READING_PLACE_OFFERED.value,
        subject_code__in=("lobby", "lounge"),
    ).select_related("event").order_by("subject_code", "-learned_at", "-pk"))
    facts_by_code = {}
    locations = {place.code: place for place in run.locations.filter(
        code__in=("lobby", "lounge"),
    )}
    for fact in public_facts:
        place = locations.get(fact.subject_code)
        if (fact.event_id is not None and fact.value == {
                "activity_code": ActivityName.READ.value, "place_code": fact.subject_code,
        } and place is not None
                and "read" in place.activities
                and (not place.access_roles or guest.role in place.access_roles)
                and guest.role in place.known_to_roles):
            facts_by_code.setdefault(place.code, fact)
    room_fact = _personal_room_fact(run, guest)
    assignment = getattr(guest, "v3_room_assignment", None)
    candidates = []
    if (not room_unavailable and assignment is not None and room_fact is not None
            and room_fact.subject_code == assignment.room.code
            and "read" in assignment.room.activities
            and guest.role in assignment.room.access_roles):
        candidates.append((assignment.room, room_fact, False))
    candidates.extend((locations[code], fact, True)
                      for code, fact in sorted(facts_by_code.items()))
    options, known = [], []
    known_codes = set()
    connections = {(edge.origin.code, edge.destination.code): edge.travel_seconds
                   for edge in run.connections.select_related("origin", "destination")}
    for place, fact, is_public in candidates:
        route, travel_seconds = shortest_route(run, guest.location_id, place.pk)
        if route is None or (route and route[0] != guest.location.code):
            continue
        legs = [WaterRouteLeg(
            origin_location_id=origin, destination_location_id=destination,
            travel_seconds=connections[(origin, destination)],
        ) for origin, destination in zip(route, route[1:])]
        options.append(DecisionOption(
            id=f"reading:{place.code}", kind="recreation_reading",
            target_location_id=place.code, origin_location_id=guest.location.code,
            activity_code=ActivityName.READ.value,
            intention_code=IntentionName.RECREATION,
            setting=(SettingName.PRIVATE.value if not is_public else
                     SettingName.QUIET_PUBLIC.value if place.code == "lobby" else
                     SettingName.COMMUNAL.value),
            reason=(f"Your recreation pressure {effective_recreation(guest.recreation, guest.recreation_growth_remainder):.3f} "
                    f"has reached the leisure threshold. {place.name} offers reading."),
            label=("Read in your room" if not is_public else f"Go to {place.name} and read")
            if travel_seconds else f"Read in the {place.name.lower()}",
            estimated_duration_seconds=travel_seconds + ACTIVITY_DEFINITIONS[ActivityName.READ].duration_seconds,
            travel_route=legs, route_duration_seconds=travel_seconds,
            reading_place_evidence_id=fact.pk if is_public else None,
            reading_place_event_sequence=fact.event.sequence if is_public else None,
        ))
        if is_public:
            known_codes.add(place.code)
            known.append(KnownEvidence(
                subject_kind=fact.subject_kind, subject_id=fact.subject_code,
                predicate=fact.predicate, value=fact.value, kind=fact.kind,
                source=fact.source, learned_at=fact.learned_at,
                effective_at=fact.effective_at,
                source_event_sequence=fact.event.sequence,
            ))
    return options, known, known_codes


def _meal_opportunity_considered(run: Run, person: Person, service_window,
                                 window_bounds=None) -> bool:
    from world.v3.meal_schedule import meal_service_window_at

    if window_bounds is None:
        active = meal_service_window_at(run, run.simulation_time)
        if active is None or active[0] != service_window:
            return False
        start, end = active[1:]
    else:
        start, end = window_bounds
    for choice in V3ChoiceRequest.objects.filter(
            run=run, person=person, status=V3ChoiceRequest.Status.APPLIED,
    ).only("packet", "answer"):
        packet_time = choice.packet.get("simulation_time")
        if type(packet_time) is not int or not start <= packet_time < end:
            continue
        selected_id = (choice.answer or {}).get("answer", {}).get("option_id")
        envelope = choice.packet.get("decision_envelope") or {}
        if envelope.get("phase") == DecisionPhaseName.INTENTION.value:
            offered_food = any(
                item.get("kind") == "intention"
                and item.get("intention_code") == IntentionName.OBTAIN_FOOD.value
                and any(action_id.startswith("meal:")
                        for action_id in item.get("feasible_action_ids", ()))
                for item in choice.packet.get("options", ())
            )
            if offered_food and selected_id != f"intention:{IntentionName.OBTAIN_FOOD.value}":
                return True
            continue
        if any(
                option.get("kind") in {"restaurant_meal_choice", "meal_opportunity_decline"}
                and option.get("service_window") == service_window.value
                for option in choice.packet.get("options", ())):
            return True
    return False


def _guest_meal_opportunity_available(run: Run, person: Person) -> bool:
    from world.scenarios.manifest import (
        run_supports_first_hotel_guest_meal_opportunities,
        run_supports_first_hotel_restaurant_lifecycle,
    )
    from world.v3.meal_schedule import meal_service_window_at

    if (person.role != Person.Role.GUEST
            or not run_supports_first_hotel_guest_meal_opportunities(run)
            or not _knows_meal_service_schedule(run, person, run.simulation_time)
            or not _guest_meal_opportunity_location_available(run, person)):
        return False
    active = meal_service_window_at(run, run.simulation_time)
    return active is not None and not _meal_opportunity_considered(run, person, active[0])


def _guest_meal_opportunity_due(run: Run, person: Person) -> bool:
    from world.v3.meal_schedule import (
        guest_meal_opportunity_attention_at, meal_service_window_at,
    )

    if not _guest_meal_opportunity_available(run, person):
        return False
    active = meal_service_window_at(run, run.simulation_time)
    return (guest_meal_opportunity_attention_at(
        run, person.code, active[0], active[1], active[2],
    ) <= run.simulation_time)


def _guest_pre_service_meal_opportunity_due(run: Run, person: Person) -> bool:
    from world.scenarios.manifest import run_supports_first_hotel_restaurant_lifecycle
    from world.run_schedule import run_schedule_for
    from world.v3.meal_schedule import (
        guest_pre_service_meal_attention_at, meal_service_wait_deadline,
        next_meal_service_window_after,
    )

    if (person.role != Person.Role.GUEST
            or not run_supports_first_hotel_restaurant_lifecycle(run)
            or not _knows_meal_service_schedule(run, person, run.simulation_time)):
        return False
    opening = meal_service_wait_deadline(run, run.simulation_time)
    lead = run_schedule_for(run).pre_service_meal_wait_lead_seconds
    if opening is None or lead <= 0:
        return False
    service = next_meal_service_window_after(run, run.simulation_time)
    if service is None or service[1] != opening or opening - run.simulation_time > lead:
        return False
    attention_at = guest_pre_service_meal_attention_at(
        run, person.code, service[0], opening, lead,
    )
    known_at = Evidence.objects.filter(
        run=run, owner=person, subject_code="restaurant",
        predicate="meal_service_schedule", learned_at__lte=run.simulation_time,
    ).order_by("learned_at").values_list("learned_at", flat=True).first()
    return (attention_at <= run.simulation_time
            or (known_at is not None and known_at >= opening - lead))


def _staff_has_active_meal_journey(run: Run, staff: Person) -> bool:
    """Whether this staff member is still travelling, waiting, or dining."""
    return (
        V3RestaurantOrder.objects.filter(
            run=run, person=staff,
            status__in=(V3RestaurantOrder.Status.TRAVELLING,
                        V3RestaurantOrder.Status.RETURNING,
                        V3RestaurantOrder.Status.WAIT_CHOICE,
                        V3RestaurantOrder.Status.WAITING,
                        V3RestaurantOrder.Status.SEATED,
                        V3RestaurantOrder.Status.PREPARING,
                        V3RestaurantOrder.Status.READY,
                        V3RestaurantOrder.Status.EATING),
        ).exists()
        or V3MealServiceWait.objects.filter(
            run=run, person=staff,
            status__in=(V3MealServiceWait.Status.TRAVELLING,
                        V3MealServiceWait.Status.WAITING),
        ).exists()
    )


def _staff_has_active_work(run: Run, staff: Person, *,
                           exclude_receptionist_return_journey_id: int | None = None) -> bool:
    """Keep an early meal opportunity out of accepted work and active journeys."""
    from world.models import StaffTask, V3CookReturnJourney

    if V3RestaurantOrder.objects.filter(
            run=run, cook=staff, status=V3RestaurantOrder.Status.PREPARING,
    ).exists():
        return True
    if V3CookReturnJourney.objects.filter(
            run=run, active_cook=staff,
            status=V3CookReturnJourney.Status.TRAVELLING,
    ).exists():
        return True
    receptionist_returns = V3ReceptionistReturnJourney.objects.filter(
            run=run, active_receptionist=staff,
            status=V3ReceptionistReturnJourney.Status.TRAVELLING,
    )
    if exclude_receptionist_return_journey_id is not None:
        receptionist_returns = receptionist_returns.exclude(
            pk=exclude_receptionist_return_journey_id,
        )
    if receptionist_returns.exists():
        return True
    if V3GuestCheckIn.objects.filter(
            run=run, receptionist=staff,
            status__in=(V3GuestCheckIn.Status.TRAVELLING,
                        V3GuestCheckIn.Status.SERVICING),
    ).exists():
        return True
    if _staff_has_active_meal_journey(run, staff):
        return True
    if V3WaterJourney.objects.filter(
            run=run, active_person=staff,
            status__in=(V3WaterJourney.Status.TRAVELLING,
                        V3WaterJourney.Status.DRINKING),
    ).exists():
        return True
    if V3SleepEpisode.objects.filter(
            run=run, person=staff,
            status__in=(V3SleepEpisode.Status.TRAVELLING,
                        V3SleepEpisode.Status.SLEEPING),
    ).exists():
        return True
    if V3HousekeepingVisit.objects.filter(
            run=run, housekeeper=staff,
            status__in=(V3HousekeepingVisit.Status.TRAVELLING,
                        V3HousekeepingVisit.Status.ACCESS_PENDING,
                        V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
                        V3HousekeepingVisit.Status.CLEANING,
                        V3HousekeepingVisit.Status.EXITING,
                        V3HousekeepingVisit.Status.DND_EXITING),
    ).exists():
        return True
    return StaffTask.objects.filter(
        run=run, owner=staff,
        status__in=(StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED),
    ).exists()


def _staff_restaurant_travel_seconds(run: Run, staff: Person) -> int | None:
    restaurant = run.locations.filter(code="restaurant").first()
    if restaurant is None:
        return None
    route, travel_seconds = shortest_route(run, staff.location_id, restaurant.pk)
    return travel_seconds if route is not None else None


def _staff_meal_opportunity_available(run: Run, staff: Person, at: int | None = None) -> bool:
    from world.scenarios.manifest import run_supports_first_hotel_staff_meal_opportunities
    from world.v3.meal_schedule import meal_service_window_at

    at = run.simulation_time if at is None else at
    if (staff.role != Person.Role.STAFF
            or not run_supports_first_hotel_staff_meal_opportunities(run)
            or not _knows_meal_service_schedule(run, staff, at)
            or _staff_has_active_work(run, staff)
            or _staff_restaurant_travel_seconds(run, staff) is None):
        return False
    _, duty_state, _ = staff_duty_context(staff.staff_schedule_code, at)
    if duty_state not in (StaffDutyStateName.BREAK_AVAILABLE, StaffDutyStateName.OFF_SHIFT):
        return False
    active = meal_service_window_at(run, at)
    return active is not None and not _meal_opportunity_considered(run, staff, active[0])


def next_staff_meal_opportunity_boundary(run: Run) -> int | None:
    """Find an informed staff break or shift-end boundary during open meal service."""
    from world.scenario_contract import SECONDS_PER_DAY
    from world.codex import STAFF_SHIFT_DEFINITIONS
    from world.v3.meal_schedule import meal_service_window_at
    from world.scenarios.manifest import run_supports_first_hotel_staff_meal_opportunities

    if not run_supports_first_hotel_staff_meal_opportunities(run):
        return None
    known_staff = run.people.filter(
        role=Person.Role.STAFF,
        pk__in=Evidence.objects.filter(
            run=run, predicate="meal_service_schedule",
            learned_at__lte=run.simulation_time,
        ).values_list("owner_id", flat=True),
    ).only("pk", "code", "staff_schedule_code")
    day_start = run.simulation_time - run.simulation_time % SECONDS_PER_DAY
    boundaries = []
    for staff in known_staff:
        schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(staff.staff_schedule_code)]
        shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
        for day_offset in (0, 1):
            base = day_start + day_offset * SECONDS_PER_DAY
            shift_end = base + shift.end_seconds
            if shift.start_seconds > shift.end_seconds:
                shift_end += SECONDS_PER_DAY
            for candidate in (base + schedule.break_start_seconds, shift_end):
                if candidate <= run.simulation_time:
                    continue
                active = meal_service_window_at(run, candidate)
                if active is not None and not _meal_opportunity_considered(
                        run, staff, active[0], active[1:]):
                    boundaries.append(candidate)
    return min(boundaries, default=None)


def next_guest_meal_opportunity_boundary(run: Run) -> int | None:
    """Find the next staggered fallback time for an informed guest."""
    from world.scenarios.manifest import (
        run_supports_first_hotel_guest_meal_opportunities,
        run_supports_first_hotel_restaurant_lifecycle,
    )
    from world.scenario_contract import SECONDS_PER_DAY
    from world.v3.meal_schedule import (
        guest_meal_opportunity_attention_at, guest_pre_service_meal_attention_at,
        meal_windows_for_run,
    )

    if not run_supports_first_hotel_guest_meal_opportunities(run):
        return None
    windows = meal_windows_for_run(run)
    schedule_known = set(Evidence.objects.filter(
        run=run, owner__role=Person.Role.GUEST,
        predicate="meal_service_schedule", learned_at__lte=run.simulation_time,
    ).values_list("owner_id", flat=True))
    boundaries = []
    from world.scenarios.manifest import run_supports_first_hotel_restaurant_lifecycle
    from world.run_schedule import run_schedule_for
    pre_service_lead = (run_schedule_for(run).pre_service_meal_wait_lead_seconds
                        if run_supports_first_hotel_restaurant_lifecycle(run) else 0)
    current_day = run.simulation_time // SECONDS_PER_DAY
    for guest in run.people.filter(pk__in=schedule_known).only("pk", "code"):
        for day in (current_day, current_day + 1):
            for name, window in windows.items():
                start = day * SECONDS_PER_DAY + window["start_seconds"]
                end = day * SECONDS_PER_DAY + window["end_seconds"]
                if end <= run.simulation_time:
                    continue
                if _meal_opportunity_considered(
                        run, guest, MealWindowName(name), (start, end)):
                    continue
                boundary = guest_meal_opportunity_attention_at(
                    run, guest.code, name, start, end,
                )
                if boundary > run.simulation_time:
                    boundaries.append(boundary)
                if pre_service_lead:
                    opening = start
                    if run.simulation_time < opening:
                        pre_service = guest_pre_service_meal_attention_at(
                            run, guest.code, name, opening, pre_service_lead,
                        )
                        if pre_service > run.simulation_time:
                            boundaries.append(pre_service)
    return min(boundaries, default=None)


def _meal_opportunity_reason(run: Run, person: Person, service_window) -> str:
    from world.v3.hunger import effective_hunger
    from world.v3.meal_schedule import (
        meal_service_window_at, next_meal_service_window_after,
    )

    active = meal_service_window_at(run, run.simulation_time)
    next_service = next_meal_service_window_after(run, run.simulation_time)
    if active is None or next_service is None or active[0] != service_window:
        raise DecisionError("meal_opportunity_unavailable", "Known service window is no longer open")

    def clock_label(at):
        day_seconds = at % 86_400
        hours, remainder = divmod(day_seconds, 3600)
        return f"{hours:02}:{remainder // 60:02}"

    next_name, next_open, next_close = next_service
    hunger = effective_hunger(person.hunger, person.hunger_growth_remainder)
    hydration = (" and clears thirst"
                 if (run.scenario_manifest or {}).get("definition_version") in {"15", "16", "17", "18", "19", "20", "21", "22", "23"} else "")
    return (
        f"{service_window.value.title()} is open from {clock_label(active[1])} "
        f"to {clock_label(active[2])}. Next service is {next_name.value} "
        f"{clock_label(next_open)}-{clock_label(next_close)}. Your current hunger is {hunger:.3f}. "
        f"A standard meal, if served and eaten, reduces hunger by 0.75{hydration}."
    )


def _validate_meal_opportunity(run: Run, person: Person,
                               service_window: MealWindowName) -> None:
    from world.scenarios.manifest import (
        run_supports_first_hotel_guest_meal_opportunities,
        run_supports_first_hotel_staff_meal_opportunities,
    )
    from world.v3.meal_schedule import meal_service_window_at

    active = meal_service_window_at(run, run.simulation_time)
    eligible_owner = (
        person.role == Person.Role.GUEST
        and run_supports_first_hotel_guest_meal_opportunities(run)
        and _guest_meal_opportunity_location_available(run, person)
    ) or (
        person.role == Person.Role.STAFF
        and run_supports_first_hotel_staff_meal_opportunities(run)
        and not _staff_has_active_work(run, person)
        and staff_duty_context(person.staff_schedule_code, run.simulation_time)[1]
        in (StaffDutyStateName.BREAK_AVAILABLE, StaffDutyStateName.OFF_SHIFT)
    )
    if (not eligible_owner
            or not _knows_meal_service_schedule(run, person, run.simulation_time)
            or active is None or active[0] != service_window):
        raise DecisionError(
            "meal_opportunity_unavailable",
            "Meal opportunity is no longer known, open, or eligible for this person",
        )


def _meal_service_choice(run: Run, person: Person, meal_due: bool, *,
                         opportunity: bool = False) -> DecisionOption | None:
    if not meal_due and not opportunity:
        return None
    from world.v3.meal_schedule import (
        is_meal_service_open_at, meal_service_wait_deadline,
        next_meal_service_window_after,
    )
    if (run.scenario_manifest or {}).get("definition_version") in {"5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"}:
        if is_meal_service_open_at(run, run.simulation_time):
            from world.v3.meal_schedule import meal_service_window_at
            active_window = meal_service_window_at(run, run.simulation_time)
            informed_opportunity = opportunity and active_window is not None
            estimated_travel_seconds = 0
            from world.scenarios.manifest import run_supports_first_hotel_public_guest_meal_origins
            if (person.role == Person.Role.GUEST
                    and run_supports_first_hotel_public_guest_meal_origins(run)):
                from world.v3.restaurant import guest_meal_route
                route = guest_meal_route(run, person, allow_public=True)
                if route is None:
                    return None
                _, estimated_travel_seconds = route
            elif person.role == Person.Role.STAFF and informed_opportunity:
                travel_seconds = _staff_restaurant_travel_seconds(run, person)
                if travel_seconds is None:
                    return None
                estimated_travel_seconds = travel_seconds
            return DecisionOption(
                id="meal:standard", kind="restaurant_meal_choice",
                service_window=(active_window[0] if informed_opportunity else None),
                target_location_id="restaurant", activity_code=ActivityName.ORDER_STANDARD_MEAL.value,
                intention_code=IntentionName.OBTAIN_FOOD, setting=SettingName.DINING.value,
                reason=(_meal_opportunity_reason(run, person, active_window[0])
                        if informed_opportunity else
                        "Your hunger has reached your tolerance and meal service is open."),
                label="Go to the restaurant for the standard meal",
                estimated_duration_seconds=estimated_travel_seconds,
            )
        if not _knows_meal_service_schedule(run, person, run.simulation_time):
            return None
        opening = meal_service_wait_deadline(run, run.simulation_time)
        from world.run_schedule import run_schedule_for
        lead = run_schedule_for(run).pre_service_meal_wait_lead_seconds
        if opening is None or lead <= 0 or opening - run.simulation_time > lead:
            return None
        service = next_meal_service_window_after(run, run.simulation_time)
        if person.role == Person.Role.GUEST and service is not None:
            from world.scenarios.manifest import run_supports_first_hotel_restaurant_lifecycle
            if run_supports_first_hotel_restaurant_lifecycle(run):
                from world.v3.restaurant import guest_meal_route
                route_result = guest_meal_route(run, person, allow_public=True)
                if route_result is None:
                    return None
                _, route_seconds = route_result
                return PreServiceMealWaitOption(
                    id="meal:wait-for-service", kind="pre_service_meal_wait",
                    target_location_id="restaurant", service_location_code="restaurant",
                    service_window=service[0], opening_at=opening,
                    route_duration_estimate_seconds=route_seconds,
                    activity_code=ActivityName.PRE_SERVICE_MEAL_WAIT.value,
                    intention_code=IntentionName.OBTAIN_FOOD,
                    setting=SettingName.DINING.value,
                    reason=(f"Your hunger has reached your tolerance. You know "
                            f"{service[0].value} service opens at "
                            f"{opening % 86_400 // 3600:02}:{opening % 3600 // 60:02}. "
                            f"You can choose whether to travel there and wait."),
                    label="Choose whether to travel to the restaurant and wait",
                    estimated_duration_seconds=0,
                )
        return DecisionOption(
            id="meal:wait-for-service", kind="restaurant_meal_wait_choice",
            target_location_id="restaurant", activity_code=ActivityName.ORDER_STANDARD_MEAL.value,
            intention_code=IntentionName.OBTAIN_FOOD, setting=SettingName.DINING.value,
            reason="Meal service opens within an hour. You can travel to the restaurant and wait there.",
            label="Go to the restaurant and wait for service", estimated_duration_seconds=0,
        )
    return DecisionOption(
        id="meal:standard", kind="restaurant_meal_choice",
        target_location_id="restaurant", activity_code=ActivityName.ORDER_STANDARD_MEAL.value,
        intention_code=IntentionName.OBTAIN_FOOD, setting=SettingName.DINING.value,
        reason="Your hunger has reached your tolerance and a standard meal is available.",
        label="Go to the restaurant for the standard meal", estimated_duration_seconds=0,
    )


def _meal_choice_available_for_due_hunger(run: Run, person: Person) -> bool:
    meal = _meal_service_choice(run, person, True)
    if meal is None:
        return False
    return (not isinstance(meal, PreServiceMealWaitOption)
            or person.role != Person.Role.GUEST
            or _guest_pre_service_meal_opportunity_due(run, person))


def _water_options(run: Run, person: Person) -> tuple[list[DecisionOption], list, set[str]]:
    """Build local or owner-evidence-backed water choices from current topology."""
    if (person.thirst_growth_per_hour is None
            or effective_thirst(person.thirst, person.thirst_growth_remainder) < tolerance_for(person)):
        return [], [], set()
    from world.models import V3WaterJourney
    if V3WaterJourney.objects.filter(
            run=run, active_person=person,
            status__in=(V3WaterJourney.Status.TRAVELLING, V3WaterJourney.Status.DRINKING),
    ).exists():
        return [], [], set()
    from world.knowledge import EvidencePredicate, KnownEvidence

    if water_source_accessible(person, person.location):
        return [DecisionOption(
            id="water:drink-here", kind="local_pressure_action",
            target_location_id=person.location.code,
            activity_code=ActivityName.DRINK_WATER.value,
            intention_code=IntentionName.QUENCH_THIRST, setting=water_source_setting(person.location),
            reason=f"Your thirst {effective_thirst(person.thirst, person.thirst_growth_remainder):.3f} has reached the water threshold.",
            label="Drink water here", estimated_duration_seconds=5,
        )], [], set()

    evidence = list(Evidence.objects.filter(
        run=run, owner=person,
        predicate=EvidencePredicate.WATER_SOURCE_OFFERED.value, value=True,
    ).select_related("event").order_by("subject_code", "pk"))
    locations = {location.code: location for location in run.locations.all()}
    valid_by_source = {}
    for fact in evidence:
        location = locations.get(fact.subject_code)
        if (fact.event_id is None or location is None
                or not water_source_accessible(person, location)):
            continue
        current = valid_by_source.get(fact.subject_code)
        if current is None or (fact.learned_at, fact.effective_at, fact.pk) > (
                current.learned_at, current.effective_at, current.pk):
            valid_by_source[fact.subject_code] = fact
    valid = [valid_by_source[code] for code in sorted(valid_by_source)[:30]]
    known_codes = {fact.subject_code for fact in valid}
    known = [KnownEvidence(
        subject_kind=fact.subject_kind, subject_id=fact.subject_code,
        predicate=fact.predicate, value=fact.value, kind=fact.kind, source=fact.source,
        learned_at=fact.learned_at, effective_at=fact.effective_at,
        source_event_sequence=fact.event.sequence,
    ) for fact in valid]
    options = []
    for fact in valid:
        target = locations[fact.subject_code]
        route, travel_seconds = shortest_route(run, person.location_id, target.pk)
        if route is None or travel_seconds <= 0:
            continue
        connections = {(edge.origin.code, edge.destination.code): edge.travel_seconds
                       for edge in run.connections.select_related("origin", "destination")}
        legs = [WaterRouteLeg(
            origin_location_id=origin, destination_location_id=destination,
            travel_seconds=connections[(origin, destination)],
        ) for origin, destination in zip(route, route[1:])]
        options.append(DecisionOption(
            id=f"water:travel:{target.code}", kind="travel_to_water",
            target_location_id=target.code,
            activity_code=ActivityName.TRAVEL_TO_WATER_SOURCE.value,
            intention_code=IntentionName.QUENCH_THIRST, setting=water_source_setting(target),
            reason=f"You know water is offered at {target.name}, and a route is currently reachable.",
            label=f"Go to {target.name} for water", estimated_duration_seconds=travel_seconds,
            water_source_evidence_id=fact.pk,
            water_source_event_sequence=fact.event.sequence, water_route=legs,
        ))
    return options, known, known_codes


def _known_checkin_service_observations(run: Run, person: Person) -> list:
    """Return the owner's source-linked check-in observations available now."""
    from world.knowledge import (
        EvidenceKind,
        EvidencePredicate,
        EvidenceSubjectKind,
        KnownEvidence,
    )

    candidates = list(Evidence.objects.filter(
        run=run,
        owner=person,
        predicate=EvidencePredicate.CHECKIN_SERVICE_OBSERVED.value,
        learned_at__lte=run.simulation_time,
    ).select_related("event", "event__location").order_by("-learned_at", "-pk")[:30])
    known = []
    for fact in reversed(candidates):
        source = fact.event
        if (source is None or source.run_id != run.pk
                or source.kind != "v3.guest.checkin_service_started"
                or source.location_id is None
                or fact.kind != EvidenceKind.OBSERVED.value
                or fact.source != "v3.guest.checkin_service_started"
                or fact.subject_kind != EvidenceSubjectKind.EVENT.value
                or fact.subject_code != f"world-event:{source.sequence}"
                or fact.learned_at != source.simulation_time
                or fact.effective_at != source.simulation_time
                or not isinstance(fact.value, dict)
                or fact.value.get("event_kind") != source.kind
                or fact.value.get("participants") != source.actors
                or fact.value.get("location_code") != source.location.code
                or person.code in source.actors):
            continue
        known.append(KnownEvidence(
            subject_kind=fact.subject_kind,
            subject_id=fact.subject_code,
            predicate=fact.predicate,
            value=fact.value,
            kind=fact.kind,
            source=fact.source,
            learned_at=fact.learned_at,
            effective_at=fact.effective_at,
            source_event_sequence=source.sequence,
        ))
    return known


def _known_guest_arrival_observations(run: Run, person: Person) -> list:
    """Return only this person's source-linked, as-of scheduled-arrival witnesses."""
    from world.knowledge import (
        EvidenceKind,
        EvidencePredicate,
        EvidenceSubjectKind,
        KnownEvidence,
    )
    from world.scenarios.manifest import run_supports_first_hotel_arrival_awareness

    if not run_supports_first_hotel_arrival_awareness(run):
        return []
    candidates = Evidence.objects.filter(
        run=run,
        owner=person,
        predicate=EvidencePredicate.GUEST_ARRIVAL_OBSERVED.value,
        learned_at__lte=run.simulation_time,
    ).select_related("event", "event__location").order_by("-learned_at", "-pk")[:30]
    known = []
    for fact in reversed(list(candidates)):
        source = fact.event
        value = fact.value
        if (source is None or source.run_id != run.pk
                or source.kind != "v3.guest.arrived"
                or source.location_id is None
                or fact.kind != EvidenceKind.OBSERVED.value
                or fact.source != source.kind
                or fact.subject_kind != EvidenceSubjectKind.EVENT.value
                or fact.subject_code != f"world-event:{source.sequence}"
                or fact.learned_at != source.simulation_time
                or fact.effective_at != source.simulation_time
                or not isinstance(value, dict)
                or set(value) != {"person_code", "location_code"}
                or value.get("person_code") not in source.actors
                or len(source.actors) != 1
                or value.get("location_code") != source.location.code
                or source.location.code != "lobby"
                or person.code in source.actors):
            continue
        known.append(KnownEvidence(
            subject_kind=fact.subject_kind,
            subject_id=fact.subject_code,
            predicate=fact.predicate,
            value=value,
            kind=fact.kind,
            source=fact.source,
            learned_at=fact.learned_at,
            effective_at=fact.effective_at,
            source_event_sequence=source.sequence,
        ))
    return known


@transaction.atomic
def _select_singleton_intention(run_id: int, person_id: int, expected_revision: int,
                                intention: IntentionName, action_ids: list[str], *,
                                owner_id=None, fencing_generation=None) -> int:
    """Commit an unambiguous intention before freezing its action phase."""
    run = Run.objects.select_for_update().get(pk=run_id)
    if owner_id is not None:
        assert_run_lease_locked(run.pk, owner_id, fencing_generation)
    if run.revision != expected_revision:
        raise DecisionError("stale_choice_packet", "Run changed before the singleton intention committed")
    person = Person.objects.select_for_update().get(pk=person_id, run=run)
    if person.intention:
        if person.intention != intention.value:
            raise DecisionError("active_intention_changed", "Person already has another active intention")
        event = WorldEvent.objects.filter(
            run=run, person=person, kind="v3.intention.selected",
            payload__intention_code=intention.value,
        ).order_by("-sequence").first()
        if event is None:
            raise DecisionError("intention_event_missing", "Active intention has no committed selection event")
        return event.sequence
    person.intention = intention.value
    person.save(update_fields=["intention"])
    event = _append_intention_selected_event(
        run, person, intention, action_ids=action_ids, selection_mode="singleton",
    )
    _advance_decision_state(run)
    run.revision += 1
    run.save(update_fields=["revision"])
    return event.sequence


@transaction.atomic
def _abandon_active_intention(run_id: int, person_id: int, expected_revision: int, *,
                              owner_id=None, fencing_generation=None) -> int:
    """Clear an unsupported intention and append its causal event under one Run lock."""
    run = Run.objects.select_for_update().get(pk=run_id)
    if owner_id is not None:
        assert_run_lease_locked(run.pk, owner_id, fencing_generation)
    if run.revision != expected_revision:
        raise DecisionError("stale_choice_packet", "Run changed before the intention was abandoned")
    person = Person.objects.select_for_update().get(pk=person_id, run=run)
    if not person.intention:
        return run.revision
    active = person.intention
    person.intention = ""
    person.save(update_fields=["intention"])
    from world.v3.events import append_event
    append_event(
        run, "v3.intention.abandoned", person_id=person.pk,
        actors=(person.code,), location_id=person.location_id,
        payload={"intention_code": active, "reason": "no_feasible_action"},
    )
    _advance_decision_state(run)
    run.revision += 1
    run.save(update_fields=["revision"])
    return run.revision


def _append_intention_selected_event(run: Run, person: Person, intention: IntentionName,
                                     *, action_ids: list[str], selection_mode: str,
                                     choice_id: int | None = None):
    from world.v3.events import append_event

    return append_event(
        run, "v3.intention.selected", person_id=person.pk,
        actors=(person.code,), location_id=person.location_id,
        payload={"intention_code": intention.value, "feasible_action_ids": action_ids,
                 "selection_mode": selection_mode, "choice_request_id": choice_id},
    )


def clear_active_intention(run: Run, person: Person, *, reason: str,
                           choice_id: int | None = None, at: int | None = None) -> None:
    if not person.intention:
        return
    from world.v3.events import append_event

    code = person.intention
    person.intention = ""
    person.save(update_fields=["intention"])
    append_event(
        run, "v3.intention.completed", at=at, person_id=person.pk,
        actors=(person.code,), location_id=person.location_id,
        payload={"intention_code": code, "reason": reason,
                 "choice_request_id": choice_id},
    )


def _phase_options(run: Run, person: Person, options: list, candidate_intentions: dict[str, str], *,
                   owner_id=None, fencing_generation=None):
    """Return a v40+ intention or action phase with its causal predecessor."""
    grouped: dict[str, list] = {}
    for option in options:
        code = candidate_intentions[option.id]
        grouped.setdefault(code, []).append(option)
    if not grouped:
        raise DecisionError("no_intention_candidates", "Cannot freeze an empty personal phase")

    from world.scenarios.manifest import run_supports_first_hotel_hydration

    if not run_supports_first_hotel_hydration(run) and not person.intention:
        # Keep the existing flat choice contract for pre-hydration and
        # unversioned Runs. The phase lifecycle is pinned by the persisted
        # first-hotel hydration definition, and a saved intention still needs
        # its action phase after process recovery.
        active = next(iter(grouped)) if len(grouped) == 1 else None
        phase = (DecisionPhaseName.COMPETING if len(grouped) > 1
                 else DecisionPhaseName.ACTION)
        return phase, active, options, candidate_intentions, None

    active = person.intention or None
    if active is not None and active not in grouped:
        _abandon_active_intention(
            run.pk, person.pk, run.revision, owner_id=owner_id,
            fencing_generation=fencing_generation,
        )
        person.refresh_from_db(fields=["intention"])
        run.refresh_from_db(fields=["revision", "decision_state_version"])
        active = None

    if active is None and len(grouped) > 1:
        intention_options = [IntentionChoiceOption(
            id=f"intention:{code}", kind="intention", intention_code=IntentionName(code),
            label=INTENTION_DEFINITIONS[IntentionName(code)].label,
            reason=INTENTION_DEFINITIONS[IntentionName(code)].meaning,
            feasible_action_ids=[option.id for option in group],
        ) for code, group in sorted(grouped.items())]
        return DecisionPhaseName.INTENTION, None, intention_options, {}, None

    if active is None:
        code = next(iter(grouped))
        intention = IntentionName(code)
        predecessor = _select_singleton_intention(
            run.pk, person.pk, run.revision, intention,
            [option.id for option in grouped[code]], owner_id=owner_id,
            fencing_generation=fencing_generation,
        )
        person.refresh_from_db(fields=["intention"])
        run.refresh_from_db(fields=["revision"])
        active = intention.value
    else:
        predecessor = WorldEvent.objects.filter(
            run=run, person=person, kind="v3.intention.selected",
            payload__intention_code=active,
        ).order_by("-sequence").values_list("sequence", flat=True).first()
        if predecessor is None:
            raise DecisionError("intention_event_missing", "Active intention has no committed selection event")

    action_options = grouped[active]
    return (DecisionPhaseName.ACTION, active, action_options,
            {option.id: active for option in action_options}, predecessor)


def validate_water_choice(run: Run, person: Person, selected: DecisionOption) -> None:
    """Recheck owner evidence, current offer/access and exact route under Run lock."""
    if V3RecreationEpisode.objects.filter(
            run=run, person=person,
            status__in=(V3RecreationEpisode.Status.TRAVELLING,
                        V3RecreationEpisode.Status.WATCHING,
                        V3RecreationEpisode.Status.READING),
    ).exists():
        raise DecisionError("water_choice_unavailable", "Person is engaged in recreation")
    if (person.thirst_growth_per_hour is None
            or effective_thirst(person.thirst, person.thirst_growth_remainder) < tolerance_for(person)):
        raise DecisionError("water_choice_unavailable", "Person thirst is below the water threshold")
    from world.knowledge import EvidencePredicate

    if selected.kind == "local_pressure_action":
        location = person.location
        if (selected.activity_code != ActivityName.DRINK_WATER.value
                or selected.target_location_id != location.code
                or not water_source_accessible(person, location)):
            raise DecisionError("water_choice_unavailable", "Local water is no longer offered or accessible")
        return
    if selected.kind != "travel_to_water":
        raise DecisionError("water_choice_unavailable", "Unknown water action")
    fact = Evidence.objects.select_related("event").filter(
        pk=selected.water_source_evidence_id, run=run, owner=person,
        predicate=EvidencePredicate.WATER_SOURCE_OFFERED.value, value=True,
    ).first()
    target = run.locations.filter(code=selected.target_location_id).first()
    if (fact is None or fact.event_id is None or target is None
            or fact.subject_code != target.code
            or fact.event.sequence != selected.water_source_event_sequence
            or not water_source_accessible(person, target)):
        raise DecisionError("water_choice_unavailable", "Known water source changed or is not accessible")
    route, seconds = shortest_route(run, person.location_id, target.pk)
    expected = list(zip(route, route[1:])) if route else []
    supplied = [(leg.origin_location_id, leg.destination_location_id)
                for leg in selected.water_route]
    edges = {(edge.origin.code, edge.destination.code): edge.travel_seconds
             for edge in run.connections.select_related("origin", "destination")}
    if (route is None or route[0] != person.location.code or route[-1] != target.code
            or supplied != expected or seconds != selected.estimated_duration_seconds
            or any(leg.travel_seconds != edges.get((leg.origin_location_id,
                                                     leg.destination_location_id))
                   for leg in selected.water_route)):
        raise DecisionError("water_choice_unavailable", "Water route changed before application")


async def _choose(provider, packet):
    result = provider.choose(packet)
    if inspect.isawaitable(result):
        result = await result
    return result


@transaction.atomic
def freeze_choice(run_id: int, person_id: int, packet_data: dict, *, owner_id=None,
                  fencing_generation=None) -> V3ChoiceRequest:
    run = Run.objects.select_for_update().get(pk=run_id)
    if owner_id is not None:
        assert_run_lease_locked(run.pk, owner_id, fencing_generation)
    if run.execution_version != Run.ExecutionVersion.V3:
        raise DecisionError("wrong_execution_version", "v3 choices require a v3 Run")
    person = run.people.filter(pk=person_id).first()
    if person is None:
        raise DecisionError("unknown_person", "Choice owner does not belong to this Run")
    packet = DecisionPacket.model_validate(packet_data)
    if packet.person.id != person.code or packet.simulation_time != run.simulation_time:
        raise DecisionError("stale_choice_packet", "Choice packet owner or simulation time is stale")
    beliefs = list(V3PersonBelief.objects.filter(
        run=run, owner=person, status=V3PersonBelief.Status.ACTIVE,
    ).order_by("-simulation_time", "-pk")[:5])
    personal_beliefs = [
        PersonalBeliefMemory(
            id=str(belief.pk), claim=belief.claim,
            uncertainty=float(belief.uncertainty), source_ids=belief.source_ids,
            origin_choice_id=belief.origin_choice_id,
            simulation_time=belief.simulation_time,
            revision_of_id=str(belief.revision_of_id) if belief.revision_of_id else None,
        )
        for belief in reversed(beliefs)
    ]
    packet = packet.model_copy(update={"personal_beliefs": personal_beliefs})
    choice = V3ChoiceRequest.objects.create(
        run=run, person=person, source_revision=run.revision,
        packet=packet.model_dump(mode="json"),
    )
    _advance_decision_state(run)
    return choice


def _advance_decision_state(run: Run) -> None:
    """Version frozen, answered and applied choice state under the Run lock."""
    run.decision_state_version += 1
    run.save(update_fields=["decision_state_version"])


def resolve_frozen_choice(choice_id: int, *, owner_id=None, fencing_generation=None) -> V3ChoiceRequest:
    """Call the configured D1 provider outside SQL, then fence the answer save."""
    choice = V3ChoiceRequest.objects.select_related("run").get(pk=choice_id)
    if choice.status != V3ChoiceRequest.Status.FROZEN:
        raise DecisionError("choice_not_frozen", "Choice request is not awaiting a provider")
    packet = DecisionPacket.model_validate(choice.packet)
    if os.environ.get("V3_SCENE_ENABLED") == "1":
        if owner_id is None or fencing_generation is None:
            raise DecisionError("choice_owner_required", "Narration requires the fenced Run owner")
        from world.v3.presentation import presentation_for
        scene = presentation_for(choice_id, owner_id, fencing_generation)
        packet = packet.model_copy(update={"presentation": scene})
    recorder = None
    stale_before_submission = False
    if choice.run.provider_attempt_contract_version == 2:
        if owner_id is None or fencing_generation is None:
            raise DecisionError("choice_owner_required", "Versioned choice needs the fenced Run owner")
        with transaction.atomic():
            run = Run.objects.select_for_update().get(pk=choice.run_id)
            assert_run_lease_locked(run.pk, owner_id, fencing_generation)
            current = V3ChoiceRequest.objects.select_for_update().get(pk=choice_id)
            if current.status != V3ChoiceRequest.Status.FROZEN:
                raise DecisionError("choice_not_frozen", "Choice request is not awaiting a provider")
            if (current.source_revision != run.revision
                    or run.execution_version != Run.ExecutionVersion.V3):
                current.status = V3ChoiceRequest.Status.STALE
                current.save(update_fields=["status"])
                _advance_decision_state(run)
                stale_before_submission = True
            else:
                invocation = current.provider_invocations.order_by("-ordinal").first()
                if invocation is None:
                    invocation = create_choice_invocation_locked(
                        run, current, owner_generation=fencing_generation,
                    )
                    _advance_decision_state(run)
                elif (invocation.status == ProviderInvocation.Status.STARTED
                      and invocation.owner_generation == fencing_generation):
                    pass
                elif invocation.status in (ProviderInvocation.Status.STARTED,
                                           ProviderInvocation.Status.AMBIGUOUS):
                    try:
                        invocation = claim_choice_invocation_locked(
                            run, current, invocation, owner_generation=fencing_generation,
                        )
                    except ProviderAttemptHistoryError as error:
                        raise DecisionError("ambiguous_choice_provider", str(error)) from error
                elif invocation.status != ProviderInvocation.Status.COMPLETED:
                    raise DecisionError("failed_choice_provider", "Prior provider attempt failed")
                else:
                    raise DecisionError("choice_already_submitted", "Choice already has a provider attempt")
                recorder = ProviderAttemptRecorder(invocation, owner_id, fencing_generation)
                if invocation.submissions.filter(
                        task=ProviderSubmission.Task.PERSON_DECISION,
                        status__in=(ProviderSubmission.Status.STARTED,
                                    ProviderSubmission.Status.AMBIGUOUS),
                ).exists():
                    raise DecisionError("ambiguous_choice_provider", "Prior D1 delivery is unresolved")
        if stale_before_submission:
            raise DecisionError("stale_choice", "Choice source changed before provider submission")
        try:
            with bind_provider_attempt_recorder(recorder, task=ProviderSubmission.Task.PERSON_DECISION):
                answer, evidence = async_to_sync(_choose)(provider_for(choice.run.provider), packet)
        except Exception as error:
            recorder.mark_started_submissions_ambiguous()
            with transaction.atomic():
                run = Run.objects.select_for_update().get(pk=choice.run_id)
                assert_run_lease_locked(run.pk, owner_id, fencing_generation)
                current = V3ChoiceRequest.objects.select_for_update().get(pk=choice_id)
                if current.status == V3ChoiceRequest.Status.FROZEN:
                    recorder.finish_invocation_locked(
                        status=(ProviderInvocation.Status.AMBIGUOUS
                                if recorder.has_ambiguous_submission()
                                else ProviderInvocation.Status.FAILED),
                        resolution_code="provider_failure",
                        error_code=getattr(error, "code", "provider_error"),
                    )
                    _advance_decision_state(run)
            raise
    else:
        answer, evidence = async_to_sync(_choose)(provider_for(choice.run.provider), packet)
    stale = False
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=choice.run_id)
        if recorder is not None:
            assert_run_lease_locked(run.pk, owner_id, fencing_generation)
        current = V3ChoiceRequest.objects.select_for_update().get(pk=choice_id)
        if (run.execution_version != Run.ExecutionVersion.V3
                or run.revision != current.source_revision
                or current.status != V3ChoiceRequest.Status.FROZEN):
            current.status = V3ChoiceRequest.Status.STALE
            current.save(update_fields=["status"])
            stale = True
        else:
            current.status = V3ChoiceRequest.Status.ANSWERED
            current.answer = {
                "answer": answer.model_dump(mode="json"),
                "provider_evidence": evidence,
            }
            current.save(update_fields=["status", "answer"])
            if recorder is not None:
                recorder.finish_invocation_locked(
                    status=ProviderInvocation.Status.COMPLETED,
                    resolution_code="provider_answered", answer_persisted=True,
                )
        _advance_decision_state(run)
    if stale:
        raise DecisionError("stale_choice_answer", "Run changed while D1 was resolving the choice")
    return current


def due_seated_meal_reviews(run: Run):
    """Return owner-eligible seated reviews, sharing one rule with the resolver."""
    from world.scenarios.manifest import run_supports_first_hotel_restaurant_lifecycle
    if not run_supports_first_hotel_restaurant_lifecycle(run):
        return V3RestaurantOrder.objects.none()
    active_wait_people = set(run.v3_sleep_episodes.filter(
        status__in=(V3SleepEpisode.Status.TRAVELLING, V3SleepEpisode.Status.SLEEPING),
    ).values_list("person_id", flat=True))
    active_wait_people.update(run.v3_water_journeys.filter(
        status__in=(V3WaterJourney.Status.TRAVELLING, V3WaterJourney.Status.DRINKING),
    ).values_list("active_person_id", flat=True))
    active_wait_people.update(run.v3_recreation_episodes.filter(
        status__in=(V3RecreationEpisode.Status.TRAVELLING,
                    V3RecreationEpisode.Status.WATCHING,
                    V3RecreationEpisode.Status.READING),
    ).values_list("person_id", flat=True))
    return V3RestaurantOrder.objects.filter(
        run=run, status__in=(V3RestaurantOrder.Status.SEATED,
                            V3RestaurantOrder.Status.PREPARING),
        seated_wait_review_at__lte=run.simulation_time,
        person__location__code="restaurant",
    ).exclude(
        status=V3RestaurantOrder.Status.PREPARING,
        preparation_due_at__lte=run.simulation_time,
    ).exclude(person_id__in=active_wait_people).order_by(
        "seated_wait_review_at", "arrival_order", "person__code",
    )


def next_choice_available(run: Run) -> bool:
    """Report whether a guest or staff member can make a choice now."""
    from world.models import V3GuestCheckIn, V3ScheduledGuestArrival
    from world.scenarios.manifest import (
        run_supports_first_hotel_checkin,
        run_supports_first_hotel_restaurant_lifecycle,
    )

    if V3ChoiceRequest.objects.filter(
            run=run, source_revision=run.revision,
            status__in=(V3ChoiceRequest.Status.FROZEN, V3ChoiceRequest.Status.ANSWERED),
    ).exists():
        return True
    if V3RestaurantOrder.objects.filter(
            run=run, status=V3RestaurantOrder.Status.WAIT_CHOICE,
    ).exists():
        return True
    from world.v3.work_dispatch import next_work_dispatch
    if next_work_dispatch(run) is not None:
        return True
    if V3StaffWorkOffer.objects.filter(
            run=run, status=V3StaffWorkOffer.Status.PENDING,
            response_choice__isnull=True,
    ).exists():
        return True
    if due_seated_meal_reviews(run).exists():
        return True
    from world.v3.housekeeping import active_housekeeping_visit_for_occupant
    from world.v3.sleep import sleep_choice_due, sleep_route_available
    active_sleepers = set(run.v3_sleep_episodes.filter(
        status__in=("travelling", "sleeping"),
    ).values_list("person_id", flat=True))
    active_water_people = set(run.v3_water_journeys.filter(
        status__in=(V3WaterJourney.Status.TRAVELLING, V3WaterJourney.Status.DRINKING),
    ).values_list("active_person_id", flat=True))
    active_recreation_people = set(run.v3_recreation_episodes.filter(
        status__in=(V3RecreationEpisode.Status.TRAVELLING,
                    V3RecreationEpisode.Status.WATCHING,
                    V3RecreationEpisode.Status.READING),
    ).values_list("person_id", flat=True))
    active_recreation_housekeeping_people = set(run.v3_recreation_episodes.filter(
        status__in=(V3RecreationEpisode.Status.WATCHING,
                    V3RecreationEpisode.Status.READING),
    ).values_list("person_id", flat=True))
    active_checkin_guests = set(run.v3_guest_checkins.filter(
        status__in=(V3GuestCheckIn.Status.SERVICING, V3GuestCheckIn.Status.TRAVELLING),
    ).values_list("guest_id", flat=True))
    active_service_waiters = set(run.v3_meal_service_waits.filter(
        status__in=(V3MealServiceWait.Status.TRAVELLING, V3MealServiceWait.Status.WAITING),
    ).values_list("person_id", flat=True))
    for guest in Person.objects.filter(
            run=run, role=Person.Role.GUEST, v3_room_assignment__isnull=False,
    ).select_related("v3_room_assignment", "location").order_by("code"):
        has_water_choice = bool(_water_options(run, guest)[0])
        if (guest.pk not in active_sleepers and guest.pk not in active_water_people
                and guest.pk not in active_service_waiters
                and (guest.pk not in active_recreation_people
                     or guest.pk in active_recreation_housekeeping_people)
                and active_housekeeping_visit_for_occupant(run, guest) is not None):
            return True
        if (guest.pk not in active_sleepers and guest.pk not in active_water_people
                and guest.pk not in active_recreation_people
                and guest.pk not in active_checkin_guests
                and guest.pk not in active_service_waiters
                and ((_guest_meal_choice_location_available(run, guest)
                      and guest_hunger_choice_due(guest, run.simulation_time)
                      and _meal_choice_available_for_due_hunger(run, guest))
                     or _guest_meal_opportunity_due(run, guest)
                     or (sleep_choice_due(guest, run.simulation_time)
                         and sleep_route_available(guest))
                      or has_water_choice or guest_recreation_choice_due(run, guest))
                and not V3RestaurantOrder.objects.filter(
                    run=run, person=guest,
                    status__in=(V3RestaurantOrder.Status.TRAVELLING,
                                V3RestaurantOrder.Status.RETURNING,
                                V3RestaurantOrder.Status.WAIT_CHOICE,
                                V3RestaurantOrder.Status.WAITING,
                                V3RestaurantOrder.Status.SEATED,
                                V3RestaurantOrder.Status.PREPARING,
                                V3RestaurantOrder.Status.READY,
                                V3RestaurantOrder.Status.EATING),
                ).exists()):
            return True
    eating_diners = set(run.v3_restaurant_orders.filter(
        status=V3RestaurantOrder.Status.EATING,
    ).values_list("person_id", flat=True))
    for staff in Person.objects.filter(
            run=run, role=Person.Role.STAFF,
    ).select_related("location").order_by("code"):
        if staff.pk not in eating_diners and staff_personal_choice_due(staff, run.simulation_time):
            return True
    seated_orders = V3RestaurantOrder.objects.filter(
            run=run, status=V3RestaurantOrder.Status.SEATED,
            person__location__code="restaurant",
    )
    if seated_orders.exists() and eligible_cook_for_run(run) is not None:
        return True
    ready_orders = V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.READY,
        person__location__code="restaurant",
    ).select_related("person", "person__location")
    for ready_order in ready_orders:
        if (not run_supports_first_hotel_restaurant_lifecycle(run)
                or ready_meal_has_competing_choice(run, ready_order)):
            return True
    if run_supports_first_hotel_checkin(run):
        from world.v3.checkin import receptionist_is_present
        active_water_people = set(run.v3_water_journeys.filter(
            status__in=(V3WaterJourney.Status.TRAVELLING, V3WaterJourney.Status.DRINKING),
        ).values_list("active_person_id", flat=True))

        arrivals = V3ScheduledGuestArrival.objects.filter(
            run=run, status=V3ScheduledGuestArrival.Status.ARRIVED,
            person__v3_room_assignment__isnull=True,
        ).exclude(
            person__v3_guest_checkins__status__in=(
                V3GuestCheckIn.Status.WAITING, V3GuestCheckIn.Status.SERVICING,
                V3GuestCheckIn.Status.PAUSED, V3GuestCheckIn.Status.TRAVELLING,
            ),
        ).select_related("person").order_by("arrival_order")
        if any(item.person_id not in active_water_people
               and (item.next_checkin_prompt_at is None
               or item.next_checkin_prompt_at <= run.simulation_time
               ) for item in arrivals):
            return True
        active_service = V3GuestCheckIn.objects.filter(
            run=run, status=V3GuestCheckIn.Status.SERVICING,
        ).exists()
        if not active_service and eligible_receptionists_for_checkin(run):
            return True
    from world.v3.housekeeping import (
        eligible_room_obligations, housekeeper_can_start_work,
    )

    active_housekeepers = set(run.v3_housekeeping_visits.filter(status__in=(
        V3HousekeepingVisit.Status.TRAVELLING,
        V3HousekeepingVisit.Status.ACCESS_PENDING,
        V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
        V3HousekeepingVisit.Status.CLEANING,
        V3HousekeepingVisit.Status.EXITING,
        V3HousekeepingVisit.Status.DND_EXITING,
    )).values_list("housekeeper_id", flat=True))
    active_housekeepers.update(active_water_people)
    if not run.v3_housekeeping_obligations.filter(
            status=V3HousekeepingObligation.Status.AVAILABLE,
            due_at__lte=run.simulation_time,
    ).exists():
        return False
    return any(
        person.pk not in active_housekeepers
        and housekeeper_can_start_work(person, run.simulation_time)
        and eligible_room_obligations(run.pk, person.pk, run.simulation_time)
        for person in run.people.filter(role=Person.Role.STAFF, job_code=StaffJobName.HOUSEKEEPER)
    )


def eligible_receptionists_for_checkin(run: Run) -> list[Person]:
    """Return on-duty desk staff eligible for the oldest live request."""
    from world.v3.checkin import receptionist_service_commitment

    pending = V3GuestCheckIn.objects.filter(
        run=run, status__in=(V3GuestCheckIn.Status.WAITING, V3GuestCheckIn.Status.PAUSED),
    ).filter(
        Q(status=V3GuestCheckIn.Status.PAUSED)
        | Q(status=V3GuestCheckIn.Status.WAITING, patience_deadline__gt=run.simulation_time),
    ).order_by("request_order").first()
    if pending is None:
        return []
    receptionists = Person.objects.filter(
        run=run, role=Person.Role.STAFF, job_code=StaffJobName.RECEPTIONIST.value,
    ).select_related("location", "supervisor").order_by("code")
    active_meal_waiters = set(run.v3_meal_service_waits.filter(
        status__in=(V3MealServiceWait.Status.TRAVELLING,
                    V3MealServiceWait.Status.WAITING),
    ).values_list("person_id", flat=True))
    eligible = [person for person in receptionists
            if person.pk not in active_meal_waiters
            and receptionist_service_commitment(run, person, run.simulation_time) is not None
            and (pending.status == V3GuestCheckIn.Status.PAUSED
                 or not V3GuestCheckInDeferral.objects.filter(
                     checkin=pending, receptionist=person,
                 ).exists())]
    return sorted(eligible, key=lambda person: (
        receptionist_service_commitment(run, person, run.simulation_time)
        != V3GuestCheckIn.ServiceCommitment.SHIFT_DUTY, person.code,
    ))


def cook_work_orders(run: Run, cook: Person, commitment: StaffWorkCommitmentName,
                     *, exclude_return_journey_id: int | None = None):
    """Return real seated demand this cook may consider under the current commitment."""
    orders = V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.SEATED,
        person__location__code="restaurant",
    ).select_related("person").order_by("arrival_order", "person__code", "pk")
    from world.scenarios.manifest import run_supports_first_hotel_wait_expiry_choice
    if run_supports_first_hotel_wait_expiry_choice(run):
        orders = orders.exclude(person_id=cook.pk)
    if commitment == StaffWorkCommitmentName.VOLUNTARY:
        orders = orders.exclude(cook_deferrals__cook=cook)
    reservations = V3CookReturnJourney.objects.filter(
        run=run, status=V3CookReturnJourney.Status.TRAVELLING,
        active_order__isnull=False,
    )
    if exclude_return_journey_id is not None:
        reservations = reservations.exclude(pk=exclude_return_journey_id)
    orders = orders.exclude(pk__in=reservations.values("active_order_id"))
    candidates = list(orders)
    if candidates:
        from world.models import V3StaffWorkOffer
        declined_task_ids = set(V3StaffWorkOffer.objects.filter(
            run=run, offered_to=cook,
            task_code=StaffWorkName.KITCHEN_PREPARATION.value,
            task_id__in=[f"v3-order:{order.pk}" for order in candidates],
            status__in=(V3StaffWorkOffer.Status.DECLINED,
                        V3StaffWorkOffer.Status.UNAVAILABLE),
        ).values_list("task_id", flat=True))
        candidates = [order for order in candidates
                      if f"v3-order:{order.pk}" not in declined_task_ids]
    return candidates


def cook_work_commitment(run: Run, cook: Person, *, allow_remote_shift_duty: bool = False
                         ) -> StaffWorkCommitmentName | None:
    """Resolve scheduled duty or explicit off-duty volunteer eligibility for seated demand."""
    if (cook.run_id != run.pk or cook.role != Person.Role.STAFF
            or cook.job_code != StaffJobName.COOK.value):
        return None
    if _staff_has_active_meal_journey(run, cook):
        return None
    if V3RestaurantOrder.objects.filter(
            run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
    ).exists():
        return None
    if V3CookReturnJourney.objects.filter(
            run=run, active_cook=cook,
            status=V3CookReturnJourney.Status.TRAVELLING,
    ).exists():
        return None
    _, duty_state, _ = staff_duty_context(cook.staff_schedule_code, run.simulation_time)
    if duty_state == StaffDutyStateName.ON_SHIFT:
        if _staff_has_active_work(run, cook):
            return None
        kitchen = run.locations.filter(code="kitchen").first()
        if kitchen is None:
            return None
        if cook.location_id != kitchen.pk:
            active_reading = V3RecreationEpisode.objects.filter(
                run=run, person=cook, status=V3RecreationEpisode.Status.READING,
            ).exists()
            if not allow_remote_shift_duty and not active_reading:
                return None
            route, travel_seconds = shortest_route(run, cook.location_id, kitchen.pk)
            if route is None or travel_seconds <= 0:
                return None
        return (StaffWorkCommitmentName.SHIFT_DUTY
                if cook_work_orders(run, cook, StaffWorkCommitmentName.SHIFT_DUTY) else None)
    if duty_state not in (StaffDutyStateName.OFF_SHIFT, StaffDutyStateName.BREAK_AVAILABLE):
        return None
    from world.scenarios.manifest import (
        run_supports_first_hotel_staff_recreation,
        run_supports_manager_directed_work, run_supports_off_duty_cook_volunteer,
    )
    if duty_state == StaffDutyStateName.BREAK_AVAILABLE and not run_supports_manager_directed_work(run):
        return None
    if cook.location.code != "kitchen":
        kitchen = run.locations.filter(code="kitchen").first()
        if (not run_supports_first_hotel_staff_recreation(run) or kitchen is None
                or shortest_route(run, cook.location_id, kitchen.pk)[0] is None):
            return None
    if (duty_state == StaffDutyStateName.OFF_SHIFT
            and not run_supports_off_duty_cook_volunteer(run)):
        return None
    if not cook_work_orders(run, cook, StaffWorkCommitmentName.VOLUNTARY):
        return None
    if V3WaterJourney.objects.filter(
            run=run, active_person=cook,
            status__in=(V3WaterJourney.Status.TRAVELLING, V3WaterJourney.Status.DRINKING),
    ).exists():
        return None
    if V3MealServiceWait.objects.filter(
            run=run, person=cook,
            status__in=(V3MealServiceWait.Status.TRAVELLING, V3MealServiceWait.Status.WAITING),
    ).exists():
        return None
    if V3SleepEpisode.objects.filter(
            run=run, person=cook,
            status__in=(V3SleepEpisode.Status.TRAVELLING, V3SleepEpisode.Status.SLEEPING),
    ).exists():
        return None
    if V3RestaurantOrder.objects.filter(
            run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
    ).exists():
        return None
    return StaffWorkCommitmentName.VOLUNTARY


def _cook_work_options(run: Run, cook: Person,
                       commitment: StaffWorkCommitmentName) -> list[StaffWorkOption]:
    remaining_shift = (_shift_end(cook.staff_schedule_code, run.simulation_time)
                       - run.simulation_time
                       if commitment == StaffWorkCommitmentName.SHIFT_DUTY else None)
    options = []
    for order in cook_work_orders(run, cook, commitment):
        order_key = f"v3-order:{order.pk}"
        kitchen = run.locations.filter(code="kitchen").first()
        return_seconds = 0
        if cook.location_id != kitchen.pk:
            route, return_seconds = shortest_route(run, cook.location_id, kitchen.pk)
            if route is None:
                continue
        options.append(StaffWorkOption(
            id=f"accept-v3-order-{order.pk}", kind="task",
            action=StaffWorkActionName.ACCEPT, task_id=order_key,
            task_code=StaffWorkName.KITCHEN_PREPARATION,
            task_status=StaffWorkStatusName.AVAILABLE, owner_person_id=None,
            commitment=commitment, remaining_shift_seconds=remaining_shift,
            reason=(
                "A diner is seated and waiting for a meal. Accepting starts this selected meal; "
                "other eligible seated orders may then fill your free cook slots in FIFO order "
                "under the same commitment, each with its own preparation timer."
                if effective_cook_slot_capacity(run) > 1
                else "A diner is seated and waiting for a meal. Accepting starts this selected meal."
            ),
            label=f"Prepare the meal for {order.person.name}",
            estimated_duration_seconds=return_seconds + run.meal_preparation_seconds,
        ))
        if commitment == StaffWorkCommitmentName.VOLUNTARY:
            options.append(StaffWorkOption(
                id=f"defer-v3-order-{order.pk}", kind="task",
                action=StaffWorkActionName.DEFER, task_id=order_key,
                task_code=StaffWorkName.KITCHEN_PREPARATION,
                task_status=StaffWorkStatusName.AVAILABLE, owner_person_id=None,
                commitment=commitment, remaining_shift_seconds=None,
                reason=("You can decline this meal request; another available cook may choose it, "
                        "and you will not be prompted again for this order."),
                label=f"Decline this meal request for {order.person.name}",
                estimated_duration_seconds=0,
            ))
    return options


def eligible_cook_for_run(run: Run):
    """Return an on-duty cook first, then an eligible off-duty volunteer."""
    active_water_people = set(run.v3_water_journeys.filter(
        status__in=(V3WaterJourney.Status.TRAVELLING, V3WaterJourney.Status.DRINKING),
    ).values_list("active_person_id", flat=True))
    active_meal_waiters = set(run.v3_meal_service_waits.filter(
        status__in=(V3MealServiceWait.Status.TRAVELLING,
                    V3MealServiceWait.Status.WAITING),
    ).values_list("person_id", flat=True))
    cooks = Person.objects.filter(
            run=run, role=Person.Role.STAFF, job_code=StaffJobName.COOK,
            location__code="kitchen",
    ).select_related("location").order_by("code")
    for cook in cooks:
        if (cook.pk not in active_water_people and cook.pk not in active_meal_waiters
                and cook_work_commitment(run, cook) == StaffWorkCommitmentName.SHIFT_DUTY):
            return cook
    for cook in cooks:
        if (cook.pk not in active_water_people and cook.pk not in active_meal_waiters
                and cook_work_commitment(run, cook) == StaffWorkCommitmentName.VOLUNTARY):
            return cook
    return None


def next_cook_work_boundary(run: Run) -> int | None:
    """Return the next kitchen shift or break end that can reconsider seated demand."""
    if not V3RestaurantOrder.objects.filter(
            run=run, status=V3RestaurantOrder.Status.SEATED,
            person__location__code="restaurant",
    ).exists():
        return None
    from world.codex import next_staff_shift_start
    active_water_people = set(run.v3_water_journeys.filter(
        status__in=(V3WaterJourney.Status.TRAVELLING, V3WaterJourney.Status.DRINKING),
    ).values_list("active_person_id", flat=True))
    active_meal_waiters = set(run.v3_meal_service_waits.filter(
        status__in=(V3MealServiceWait.Status.TRAVELLING, V3MealServiceWait.Status.WAITING),
    ).values_list("person_id", flat=True))
    boundaries = []
    for cook in Person.objects.filter(
            run=run, role=Person.Role.STAFF, job_code=StaffJobName.COOK,
            location__code="kitchen",
    ).select_related("location").order_by("code"):
        if cook.pk in active_water_people or cook.pk in active_meal_waiters:
            continue
        schedule, duty, _ = staff_duty_context(cook.staff_schedule_code, run.simulation_time)
        if duty == StaffDutyStateName.OFF_SHIFT:
            due = next_staff_shift_start(cook.staff_schedule_code, run.simulation_time)
        elif duty == StaffDutyStateName.BREAK_AVAILABLE:
            due = (run.simulation_time - run.simulation_time % 86_400
                   + schedule.break_end_seconds)
        else:
            continue
        if due > run.simulation_time:
            boundaries.append(due)
    return min(boundaries, default=None)


def _staff_reading_options(run: Run, staff: Person):
    """Build read choices from this staff owner's known, feasible declared places."""
    from world.codex import ActivityName, IntentionName, SettingName
    from world.v3.routing import shortest_route
    from world.v3.recreation_pressure import effective_recreation
    from world.v3.staff_recreation import staff_reading_places

    options, evidence, place_codes = [], [], set()
    connections = {(edge.origin.code, edge.destination.code): edge.travel_seconds
                   for edge in run.connections.select_related("origin", "destination")}
    for place, fact in staff_reading_places(run, staff, run.simulation_time):
        route, travel_seconds = shortest_route(run, staff.location_id, place.pk)
        if route is None:
            continue
        legs = [WaterRouteLeg(
            origin_location_id=origin, destination_location_id=destination,
            travel_seconds=connections[(origin, destination)],
        ) for origin, destination in zip(route, route[1:])]
        setting = (SettingName.STAFF_ONLY if place.code == "staffroom" else
                   SettingName.QUIET_PUBLIC if place.code == "lobby" else
                   SettingName.COMMUNAL)
        options.append(DecisionOption(
            id=f"reading:{place.code}", kind="recreation_reading",
            target_location_id=place.code, origin_location_id=staff.location.code,
            activity_code=ActivityName.READ.value,
            intention_code=IntentionName.RECREATION, setting=setting,
            reason=(f"Your recreation pressure {effective_recreation(staff.recreation, staff.recreation_growth_remainder):.3f} "
                    f"has reached the leisure threshold. {place.name} offers reading."),
            label=(f"Go to the {place.name.lower()} and read" if travel_seconds
                   else f"Read in the {place.name.lower()}"),
            estimated_duration_seconds=(travel_seconds
                                        + ACTIVITY_DEFINITIONS[ActivityName.READ].duration_seconds),
            travel_route=legs, route_duration_seconds=travel_seconds,
            reading_place_evidence_id=fact.pk,
            reading_place_event_sequence=fact.event.sequence,
        ))
        place_codes.add(place.code)
        evidence.append(KnownEvidence(
            subject_kind=fact.subject_kind, subject_id=fact.subject_code,
            predicate=fact.predicate, value=fact.value, kind=fact.kind,
            source=fact.source, learned_at=fact.learned_at,
            effective_at=fact.effective_at,
            source_event_sequence=fact.event.sequence,
        ))
    return options, evidence, place_codes


def staff_personal_choice_due(staff: Person, at: int) -> bool:
    """Whether idle staff has an eligible personal pressure choice."""
    from world.v3.sleep import sleep_choice_due, sleep_route_available

    if staff.role != Person.Role.STAFF:
        return False
    from world.v3.staff_recreation import active_episode_for
    if active_episode_for(staff) is not None:
        return False
    if V3CookReturnJourney.objects.filter(
            run=staff.run, active_cook=staff,
            status=V3CookReturnJourney.Status.TRAVELLING,
    ).exists():
        return False
    if V3ReceptionistReturnJourney.objects.filter(
            run=staff.run, active_receptionist=staff,
            status=V3ReceptionistReturnJourney.Status.TRAVELLING,
    ).exists():
        return False
    if V3MealServiceWait.objects.filter(
            run=staff.run, person=staff,
            status__in=(V3MealServiceWait.Status.TRAVELLING,
                        V3MealServiceWait.Status.WAITING),
    ).exists():
        return False
    if V3WaterJourney.objects.filter(
            run=staff.run, active_person=staff,
            status__in=(V3WaterJourney.Status.TRAVELLING, V3WaterJourney.Status.DRINKING),
    ).exists():
        return False
    meal_due = (staff_meal_choice_due(staff, at)
                and _meal_choice_available_for_due_hunger(staff.run, staff))
    meal_opportunity = _staff_meal_opportunity_available(staff.run, staff, at)
    has_ready_meal = V3RestaurantOrder.objects.filter(
        run=staff.run, person=staff, status=V3RestaurantOrder.Status.READY,
        person__location__code="restaurant",
    ).exists()
    if has_ready_meal:
        meal_due = False
        meal_opportunity = False
    sleep_due = sleep_choice_due(staff, at) and sleep_route_available(staff)
    water_due = bool(_water_options(staff.run, staff)[0])
    recreation_due = bool(_staff_reading_options(staff.run, staff)[0])
    if not (meal_due or meal_opportunity or sleep_due or water_due or recreation_due):
        return False
    if V3SleepEpisode.objects.filter(
            run=staff.run, person=staff,
            status__in=(V3SleepEpisode.Status.TRAVELLING,
                        V3SleepEpisode.Status.SLEEPING),
    ).exists():
        return False
    if V3RestaurantOrder.objects.filter(
            run=staff.run, person=staff,
            status__in=(V3RestaurantOrder.Status.TRAVELLING,
                        V3RestaurantOrder.Status.RETURNING,
                        V3RestaurantOrder.Status.WAIT_CHOICE,
                        V3RestaurantOrder.Status.WAITING,
                        V3RestaurantOrder.Status.SEATED,
                        V3RestaurantOrder.Status.PREPARING,
                        V3RestaurantOrder.Status.READY,
                        V3RestaurantOrder.Status.EATING),
    ).exists():
        return False
    if V3RestaurantOrder.objects.filter(
            run=staff.run, cook=staff, status=V3RestaurantOrder.Status.PREPARING,
    ).exists():
        return False
    return not V3HousekeepingVisit.objects.filter(
        run=staff.run, housekeeper=staff,
        status__in=(V3HousekeepingVisit.Status.TRAVELLING,
                    V3HousekeepingVisit.Status.ACCESS_PENDING,
                    V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
                    V3HousekeepingVisit.Status.CLEANING,
                    V3HousekeepingVisit.Status.EXITING,
                    V3HousekeepingVisit.Status.DND_EXITING),
    ).exists()


def freeze_manager_work_choice(run_id: int, manager_id: int, *, owner_id=None,
                               fencing_generation=None) -> V3ChoiceRequest:
    """Freeze one manager/deputy's typed choices over current staff demand."""
    from world.scenarios.manifest import run_supports_manager_directed_work

    run = Run.objects.get(pk=run_id)
    manager = Person.objects.select_related("location").filter(
        pk=manager_id, run=run, role=Person.Role.STAFF,
        job_code__in=(StaffJobName.HOTEL_MANAGER.value, StaffJobName.DEPUTY_MANAGER.value),
    ).first()
    if manager is None or not run_supports_manager_directed_work(run):
        raise DecisionError("manager_offers_unavailable", "Manager-directed work is not enabled here")
    _, manager_duty, _ = staff_duty_context(manager.staff_schedule_code, run.simulation_time)
    if (manager_duty != StaffDutyStateName.ON_SHIFT
            or staff_personal_choice_due(manager, run.simulation_time)
            or V3SleepEpisode.objects.filter(
                run=run, person=manager,
                status__in=(V3SleepEpisode.Status.TRAVELLING, V3SleepEpisode.Status.SLEEPING),
            ).exists()
            or V3WaterJourney.objects.filter(
                run=run, active_person=manager,
                status__in=(V3WaterJourney.Status.TRAVELLING, V3WaterJourney.Status.DRINKING),
            ).exists()):
        raise DecisionError("manager_offers_unavailable", "Manager is not available to contact staff")
    tasks = []
    reserved_order_ids = V3CookReturnJourney.objects.filter(
        run=run, status=V3CookReturnJourney.Status.TRAVELLING,
    ).values("active_order_id")
    for order in V3RestaurantOrder.objects.filter(
            run=run, status=V3RestaurantOrder.Status.SEATED,
            person__location__code="restaurant",
    ).exclude(pk__in=reserved_order_ids).select_related("person").order_by("arrival_order", "person__code"):
        tasks.append((StaffWorkName.KITCHEN_PREPARATION, f"v3-order:{order.pk}", "kitchen", "Kitchen",
                      {"need": "A seated diner is waiting for meal preparation.",
                       "guest_name": order.person.name},
                      f"Prepare the seated meal for {order.person.name}"))
    has_active_checkin_service = V3GuestCheckIn.objects.filter(
        run=run, status=V3GuestCheckIn.Status.SERVICING,
    ).exists()
    for checkin in (() if has_active_checkin_service else V3GuestCheckIn.objects.filter(
            run=run, status__in=(V3GuestCheckIn.Status.WAITING, V3GuestCheckIn.Status.PAUSED),
    ).filter(Q(status=V3GuestCheckIn.Status.PAUSED)
             | Q(patience_deadline__gt=run.simulation_time)).select_related(
                 "guest",
             ).order_by("request_order")):
        if V3ReceptionistReturnJourney.objects.filter(
                run=run, active_checkin=checkin,
                status=V3ReceptionistReturnJourney.Status.TRAVELLING,
        ).exists():
            continue
        tasks.append((StaffWorkName.RECEPTION_SERVICE, f"v3-checkin:{checkin.pk}", "lobby", "Lobby",
                      {"need": "A guest is waiting for check-in service.",
                       "guest_name": checkin.guest.name, "request_status": checkin.status},
                      f"Provide check-in service for {checkin.guest.name}"))
    for obligation in V3HousekeepingObligation.objects.filter(
            run=run, status=V3HousekeepingObligation.Status.AVAILABLE,
            due_at__lte=run.simulation_time,
    ).select_related("room").order_by("due_at", "room__code"):
        tasks.append((StaffWorkName.GUEST_ROOM_CLEANING, f"v3-room-obligation:{obligation.pk}",
                      obligation.room.code, obligation.room.name,
                      {"need": "This room has a due housekeeping obligation.",
                       "room_code": obligation.room.code},
                      f"Clean room {obligation.room.code}"))
    all_staff = list(run.people.filter(role=Person.Role.STAFF).order_by("code"))
    contacts = {}
    options = []
    work_definitions = {}
    for task_code, task_id, location_id, location_name, facts, label in tasks:
        if len(options) >= 40:
            break
        definition = STAFF_WORK_DEFINITIONS[task_code]
        if task_code == StaffWorkName.RECEPTION_SERVICE:
            from world.scenarios.manifest import run_supports_off_duty_reception_volunteer
            definition = definition.model_copy(update={
                "allow_off_shift_volunteer": run_supports_off_duty_reception_volunteer(run),
            })
        work_definitions[task_code] = definition
        for recipient in all_staff:
            if (recipient.pk == manager.pk
                    or recipient.job_code not in {job.value for job in definition.eligible_jobs}
                    or V3StaffWorkOffer.objects.filter(
                        run=run, task_code=task_code.value, task_id=task_id,
                        offered_to=recipient,
                    ).exists()):
                continue
            if task_code == StaffWorkName.KITCHEN_PREPARATION:
                _, recipient_duty, _ = staff_duty_context(
                    recipient.staff_schedule_code, run.simulation_time,
                )
                commitment = cook_work_commitment(
                    run, recipient, allow_remote_shift_duty=True,
                )
                order = V3RestaurantOrder.objects.filter(
                    run=run, pk=int(task_id.removeprefix("v3-order:")),
                ).first()
                if (commitment is None or order is None
                        or order not in cook_work_orders(run, recipient, commitment)):
                    continue
                if (recipient_duty != StaffDutyStateName.ON_SHIFT
                        and V3CookWorkDeferral.objects.filter(
                            order_id=int(task_id.removeprefix("v3-order:")),
                            cook=recipient,
                        ).exists()):
                    continue
            elif task_code == StaffWorkName.RECEPTION_SERVICE:
                checkin_id = int(task_id.removeprefix("v3-checkin:"))
                if (V3GuestCheckIn.objects.filter(
                        pk=checkin_id, status=V3GuestCheckIn.Status.WAITING,
                ).exists() and V3GuestCheckInDeferral.objects.filter(
                    checkin_id=checkin_id, receptionist=recipient,
                ).exists()):
                    continue
                from world.v3.checkin import receptionist_offer_commitment
                if receptionist_offer_commitment(run, recipient, run.simulation_time) is None:
                    continue
                if V3ReceptionistReturnJourney.objects.filter(
                        run=run, active_checkin_id=checkin_id,
                        status=V3ReceptionistReturnJourney.Status.TRAVELLING,
                ).exists():
                    continue
            if task_code == StaffWorkName.GUEST_ROOM_CLEANING:
                from world.v3.housekeeping import eligible_room_obligations
                try:
                    eligible_room_ids = {
                        item.pk for item in eligible_room_obligations(
                            run.pk, recipient.pk, run.simulation_time,
                        )
                    }
                except ValueError:
                    eligible_room_ids = set()
                obligation_id = int(task_id.removeprefix("v3-room-obligation:"))
                if obligation_id not in eligible_room_ids:
                    continue
            contacts[recipient.code] = StaffContactTarget(
                id=recipient.code, name=recipient.name, job_code=StaffJobName(recipient.job_code),
            )
            estimated_duration = definition.duration_seconds
            communicated_facts = dict(facts)
            if task_code == StaffWorkName.KITCHEN_PREPARATION:
                prep_seconds = run.meal_preparation_seconds
                travel_seconds = 0
                target_location = run.locations.filter(code=location_id).first()
                if target_location is not None and recipient.location_id != target_location.pk:
                    _, route_seconds = shortest_route(run, recipient.location_id, target_location.pk)
                    if route_seconds is None:
                        continue
                    travel_seconds = route_seconds
                estimated_duration = prep_seconds + travel_seconds
                communicated_facts.update({
                    "meal_preparation_seconds": prep_seconds,
                    "travel_seconds": travel_seconds,
                    "estimated_duration_seconds": estimated_duration,
                })
            if task_code == StaffWorkName.RECEPTION_SERVICE:
                target_location = run.locations.filter(code=location_id).first()
                if target_location is not None and recipient.location_id != target_location.pk:
                    _, route_seconds = shortest_route(
                        run, recipient.location_id, target_location.pk,
                    )
                    if route_seconds is None:
                        continue
                    estimated_duration += route_seconds
            options.append(V3StaffWorkOfferOption(
                id=f"offer:{task_code.value}:{task_id}:{recipient.code}",
                kind="v3_staff_work_offer", action="offer", task_code=task_code,
                task_id=task_id, target_person_id=recipient.code,
                target_person_name=recipient.name,
                target_job_code=StaffJobName(recipient.job_code),
                target_location_id=location_id, target_location_name=location_name,
                communicated_facts=communicated_facts, reason=facts["need"], label=label,
                estimated_duration_seconds=estimated_duration,
            ))
            if len(options) >= 40:
                break
    if not options:
        raise DecisionError("no_manager_work_offers", "There is no unoffered eligible staff for live work")
    job = StaffJobName(manager.job_code)
    schedule, duty, remaining = staff_duty_context(manager.staff_schedule_code, run.simulation_time)
    job_definition = STAFF_JOB_DEFINITIONS[job]
    profile = StaffProfile(
        job_code=job, title=job_definition.title, department=job_definition.department,
        schedule_code=StaffScheduleName(manager.staff_schedule_code), shift_code=schedule.shift,
        duty_state=duty, remaining_shift_seconds=remaining,
        break_start_seconds=schedule.break_start_seconds,
        break_end_seconds=schedule.break_end_seconds,
    )
    state = PersonState(
        id=manager.code, name=manager.name, role="staff", staff_profile=profile,
        age=manager.age,
        gender=manager.gender,
        conditions=manager.conditions, location_id=manager.location.code,
        known_location_codes=[manager.location.code],
        needs={"hunger": float(manager.hunger), "thirst": float(manager.thirst),
               "fatigue": float(manager.fatigue), "recreation": float(manager.recreation),
               "danger": float(manager.perceived_danger)},
        traits={trait.value: float(manager.traits.get(trait.value, 0.5))
                for trait in TRAIT_DEFINITIONS if trait != TraitName.COOKING_SKILL},
    )
    intention = IntentionName.RESPOND_TO_TASK
    packet = DecisionPacket(
        request_id=str(uuid4()), contract_id=CONTRACT_ID, contract_version=CONTRACT_VERSION,
        decision_envelope=DecisionEnvelope(
            phase=DecisionPhaseName.ACTION, active_intention=intention.value,
            candidate_ids=[option.id for option in options],
            candidate_intentions={option.id: intention.value for option in options},
        ),
        simulation_time=run.simulation_time, terms=TERMS, person=state,
        meal_slot_capacity=effective_cook_slot_capacity(run),
        meal_preparation_seconds=run.meal_preparation_seconds,
        pressure_definitions=PRESSURE_DEFINITIONS,
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        trait_definitions=TRAIT_DEFINITIONS, condition_definitions=CONDITION_DEFINITIONS,
        intention_definitions={intention: INTENTION_DEFINITIONS[intention]},
        activity_definitions=ACTIVITY_DEFINITIONS,
        staff_work_definitions=work_definitions,
        known_evidence=[], staff_contacts=list(contacts.values()), options=options,
    )
    return freeze_choice(run.pk, manager.pk, packet.model_dump(mode="json"),
                         owner_id=owner_id, fencing_generation=fencing_generation)


@transaction.atomic
def apply_manager_work_choice(choice_id: int, *, owner_id=None, fencing_generation=None,
                              command_id=None):
    """Commit one selected existing-demand offer under the Run lock."""
    from world.codex import StaffTaskOfferActionName
    from world.v3.events import append_event
    from world.scenarios.manifest import run_supports_manager_directed_work

    initial = V3ChoiceRequest.objects.select_related("run").get(pk=choice_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    if owner_id is not None:
        assert_run_lease_locked(run.pk, owner_id, fencing_generation)
    choice = V3ChoiceRequest.objects.select_for_update().select_related("person").get(pk=choice_id)
    manager = Person.objects.select_for_update().get(pk=choice.person_id, run=run)
    if (choice.status != V3ChoiceRequest.Status.ANSWERED
            or choice.source_revision != run.revision
            or not run_supports_manager_directed_work(run)
            or manager.job_code not in (StaffJobName.HOTEL_MANAGER.value,
                                        StaffJobName.DEPUTY_MANAGER.value)):
        raise DecisionError("stale_manager_offer", "Manager offer choice is no longer current")
    packet = DecisionPacket.model_validate(choice.packet)
    selected = next((option for option in packet.options
                     if option.id == (choice.answer or {}).get("answer", {}).get("option_id")), None)
    if (not isinstance(selected, V3StaffWorkOfferOption)
            or selected.action != StaffTaskOfferActionName.OFFER):
        raise DecisionError("invalid_manager_offer", "Answer does not identify a typed work offer")
    recipient = Person.objects.select_for_update().filter(
        run=run, code=selected.target_person_id, role=Person.Role.STAFF,
        job_code=selected.target_job_code.value,
    ).first()
    definition = packet.staff_work_definitions[selected.task_code]
    if (recipient is None or recipient.job_code not in {job.value for job in definition.eligible_jobs}
            or V3StaffWorkOffer.objects.filter(
                run=run, task_code=selected.task_code.value, task_id=selected.task_id,
                offered_to=recipient,
            ).exists()):
        choice.status = V3ChoiceRequest.Status.STALE
        choice.save(update_fields=["status"])
        _advance_decision_state(run)
        run.revision += 1
        run.save(update_fields=["revision"])
        result = {"id": run.pk, "revision": run.revision,
                  "decision_state_version": run.decision_state_version,
                  "simulation_time": run.simulation_time,
                  "applied_choice_id": choice.pk, "offer_id": None}
        if command_id is not None:
            complete_run_command_locked(run, command_id, owner_id, fencing_generation, result)
        return choice, None, result
    # Recheck that the typed task still exists in the owning domain.
    live = False
    if selected.task_code == StaffWorkName.KITCHEN_PREPARATION:
        live = V3RestaurantOrder.objects.filter(
            run=run, pk=selected.task_id.removeprefix("v3-order:"),
            status=V3RestaurantOrder.Status.SEATED, person__location__code="restaurant",
        ).exists()
    elif selected.task_code == StaffWorkName.RECEPTION_SERVICE:
        try:
            checkin_id = int(selected.task_id.removeprefix("v3-checkin:"))
        except ValueError:
            checkin_id = -1
        live = V3GuestCheckIn.objects.filter(
            run=run, pk=checkin_id,
        ).filter(Q(status=V3GuestCheckIn.Status.PAUSED)
                 | Q(status=V3GuestCheckIn.Status.WAITING,
                     patience_deadline__gt=run.simulation_time)).exists()
    elif selected.task_code == StaffWorkName.GUEST_ROOM_CLEANING:
        try:
            obligation_id = int(selected.task_id.removeprefix("v3-room-obligation:"))
        except ValueError:
            obligation_id = -1
        live = V3HousekeepingObligation.objects.filter(
            run=run, pk=obligation_id, status=V3HousekeepingObligation.Status.AVAILABLE,
            due_at__lte=run.simulation_time,
        ).exists()
    if not live:
        choice.status = V3ChoiceRequest.Status.STALE
        choice.save(update_fields=["status"])
        _advance_decision_state(run)
        run.revision += 1
        run.save(update_fields=["revision"])
        result = {"id": run.pk, "revision": run.revision,
                  "decision_state_version": run.decision_state_version,
                  "simulation_time": run.simulation_time,
                  "applied_choice_id": choice.pk, "offer_id": None}
        if command_id is not None:
            complete_run_command_locked(run, command_id, owner_id, fencing_generation, result)
        return choice, None, result
    offer = V3StaffWorkOffer.objects.create(
        run=run, code=f"offer-{choice.pk}-{recipient.code}",
        task_code=selected.task_code.value, task_id=selected.task_id,
        communicated_facts={
            **selected.communicated_facts,
            "label": selected.label,
            "target_location_id": selected.target_location_id,
            "target_location_name": selected.target_location_name,
            "estimated_duration_seconds": selected.estimated_duration_seconds,
        },
        offered_by=manager, offered_to=recipient, created_at=run.simulation_time,
        manager_choice=choice,
    )
    event = append_event(
        run, "v3.staff_work.offer_created", at=run.simulation_time,
        person_id=recipient.pk, actors=(manager.code, recipient.code),
        location_id=manager.location_id,
        payload={"offer_id": offer.code, "task_code": offer.task_code,
                 "task_id": offer.task_id, "offered_to_person_id": recipient.code,
                 "communicated_facts": offer.communicated_facts,
                 "choice_request_id": choice.pk},
    )
    offer.offer_event = event
    offer.save(update_fields=["offer_event"])
    choice.status = V3ChoiceRequest.Status.APPLIED
    choice.save(update_fields=["status"])
    _advance_decision_state(run)
    run.revision += 1
    run.save(update_fields=["revision"])
    result = {
        "id": run.pk, "revision": run.revision,
        "decision_state_version": run.decision_state_version,
        "simulation_time": run.simulation_time,
        "applied_choice_id": choice.pk, "offer_id": offer.pk,
    }
    if command_id is not None:
        complete_run_command_locked(run, command_id, owner_id, fencing_generation, result)
    return choice, offer, result


@transaction.atomic
def freeze_staff_work_offer_response(run_id: int, offer_id: int, *, owner_id=None,
                                     fencing_generation=None) -> V3ChoiceRequest:
    """Deliver an offer as a private accept/decline choice to its recipient."""
    run = Run.objects.select_for_update().get(pk=run_id)
    if owner_id is not None:
        assert_run_lease_locked(run.pk, owner_id, fencing_generation)
    offer = V3StaffWorkOffer.objects.select_related(
        "offered_to__location", "offered_by",
    ).select_for_update().filter(
        pk=offer_id, run=run, status=V3StaffWorkOffer.Status.PENDING,
        response_choice__isnull=True,
    ).first()
    if offer is None:
        raise DecisionError("work_offer_unavailable", "Offer is no longer awaiting a response")
    recipient = offer.offered_to
    if staff_personal_choice_due(recipient, run.simulation_time):
        raise DecisionError("staff_personal_choice_due", "Resolve the recipient's personal choice first")
    from world.v3.staff_recreation import active_episode_for, interruption_context
    active_recreation = active_episode_for(recipient)
    active_activity = (interruption_context(active_recreation, run.simulation_time)
                       if active_recreation is not None else None)
    definition = STAFF_WORK_DEFINITIONS[StaffWorkName(offer.task_code)]
    if offer.task_code == StaffWorkName.RECEPTION_SERVICE.value:
        from world.scenarios.manifest import run_supports_off_duty_reception_volunteer
        definition = definition.model_copy(update={
            "allow_off_shift_volunteer": run_supports_off_duty_reception_volunteer(run),
        })
    is_kitchen = offer.task_code == StaffWorkName.KITCHEN_PREPARATION.value
    schedule, duty, remaining = staff_duty_context(
        recipient.staff_schedule_code, run.simulation_time,
    )
    job = StaffJobName(recipient.job_code)
    job_definition = STAFF_JOB_DEFINITIONS[job]
    profile = StaffProfile(
        job_code=job, title=job_definition.title, department=job_definition.department,
        schedule_code=StaffScheduleName(recipient.staff_schedule_code),
        shift_code=schedule.shift, duty_state=duty, remaining_shift_seconds=remaining,
        break_start_seconds=schedule.break_start_seconds,
        break_end_seconds=schedule.break_end_seconds,
    )
    state = PersonState(
        id=recipient.code, name=recipient.name, role="staff", staff_profile=profile,
        age=recipient.age,
        gender=recipient.gender,
        conditions=recipient.conditions, location_id=recipient.location.code,
        known_location_codes=sorted(set(recipient.known_location_codes + [recipient.location.code])),
        needs={"hunger": float(recipient.hunger), "thirst": float(recipient.thirst),
               "fatigue": float(recipient.fatigue), "recreation": float(recipient.recreation),
               "danger": float(recipient.perceived_danger)},
        traits={trait.value: float(recipient.traits.get(trait.value, 0.5))
                for trait in TRAIT_DEFINITIONS if trait != TraitName.COOKING_SKILL
                or job == StaffJobName.COOK},
    )
    commitment = None
    if is_kitchen:
        commitment = cook_work_commitment(
            run, recipient, allow_remote_shift_duty=True,
        )
        if commitment is not None:
            order_code = offer.task_id.removeprefix("v3-order:")
            if not order_code.isdigit() or int(order_code) not in {
                order.pk for order in cook_work_orders(run, recipient, commitment)
            }:
                commitment = None
    elif duty == StaffDutyStateName.ON_SHIFT:
        commitment = StaffWorkCommitmentName.SHIFT_DUTY
    elif (duty in (StaffDutyStateName.OFF_SHIFT, StaffDutyStateName.BREAK_AVAILABLE)
          and definition.allow_off_shift_volunteer):
        commitment = StaffWorkCommitmentName.VOLUNTARY
    preparing_count = (V3RestaurantOrder.objects.filter(
        run=run, cook=recipient, status=V3RestaurantOrder.Status.PREPARING,
    ).count() if is_kitchen else 0)
    capacity = effective_cook_slot_capacity(run)
    if is_kitchen:
        work_name = "kitchen meal preparation"
    elif offer.task_code == StaffWorkName.RECEPTION_SERVICE.value:
        work_name = "reception service"
    else:
        work_name = "room cleaning"
    if duty == StaffDutyStateName.ON_SHIFT:
        duty_description = f"This {work_name} is part of your scheduled shift work."
    elif duty in (StaffDutyStateName.OFF_SHIFT, StaffDutyStateName.BREAK_AVAILABLE):
        duty_description = f"Any {work_name} help is voluntary rather than a scheduled duty task."
    else:
        duty_description = "Your current duty state does not allow this task right now."
    facts = dict(offer.communicated_facts)
    if is_kitchen:
        prep_seconds = run.meal_preparation_seconds
        kitchen = run.locations.filter(code="kitchen").first()
        travel_seconds = 0
        if kitchen is None:
            commitment = None
        elif recipient.location_id != kitchen.pk:
            route, route_seconds = shortest_route(run, recipient.location_id, kitchen.pk)
            if route is None:
                commitment = None
            else:
                travel_seconds = route_seconds
        facts.update({
            "recipient_commitment": duty_description,
            "meal_preparation_seconds": prep_seconds,
            "travel_seconds": travel_seconds,
            "estimated_duration_seconds": prep_seconds + travel_seconds,
            "concurrent_meal_capacity": capacity,
            "meals_in_preparation": preparing_count,
            "free_meal_slots": max(0, capacity - preparing_count),
            "follow_on_assignment_policy": (
                "The accepted order starts first. While this commitment remains eligible, "
                "the engine may assign other eligible seated meals FIFO into free slots; "
                "each meal keeps its own preparation deadline."
                if capacity > 1 else "No additional concurrent meal slots are available."
            ),
        })
    else:
        facts["recipient_commitment"] = duty_description
    common = {
        "kind": "v3_staff_work_offer", "task_code": offer.task_code,
        "task_id": offer.task_id, "offer_id": offer.code,
        "target_person_id": recipient.code,
        "target_location_id": offer.communicated_facts.get("target_location_id"),
        "target_location_name": offer.communicated_facts.get("target_location_name"),
        "communicated_facts": facts,
        "reason": offer.communicated_facts.get(
            "need", "Management identified existing work that needs attention.",
        ),
        "label": offer.communicated_facts.get("label", "Respond to the offered hotel work"),
        "estimated_duration_seconds": int(facts.get("estimated_duration_seconds", definition.duration_seconds)),
    }
    if offer.offered_by_id is not None:
        common["offered_by_person_id"] = offer.offered_by.code
        common["offered_by_person_name"] = offer.offered_by.name
    options = []
    if is_kitchen:
        accept_label = "Accept and prepare the seated meal"
        decline_label = "Decline and leave the meal unassigned"
    elif offer.task_code == StaffWorkName.RECEPTION_SERVICE.value:
        accept_label = "Accept the check-in work"
        decline_label = "Decline and leave the guest waiting"
    else:
        accept_label = "Accept the room-cleaning work"
        decline_label = "Decline and leave the room work available"
    if commitment is not None:
        options.append(V3StaffWorkOfferOption(
            id=f"accept:{offer.code}", action="accept", commitment=commitment,
            interrupts_activity=active_activity,
            label=accept_label,
            reason=(f"{common['reason']} {duty_description} "
                    f"This task takes {facts.get('estimated_duration_seconds', 0)} seconds "
                    f"including {facts.get('travel_seconds', 0)} seconds of travel."),
            **{key: value for key, value in common.items() if key not in ("label", "reason")},
        ))
    options.append(V3StaffWorkOfferOption(
        id=f"decline:{offer.code}", action="decline", commitment=None,
        label=decline_label,
        reason=(f"Declining leaves this task available for another qualified staff offer. "
                f"{duty_description}"),
        **{key: value for key, value in common.items() if key not in ("label", "reason")},
    ))
    intention = IntentionName.RESPOND_TO_TASK
    packet = DecisionPacket(
        request_id=str(uuid4()), contract_id=CONTRACT_ID, contract_version=CONTRACT_VERSION,
        decision_envelope=DecisionEnvelope(
            phase=DecisionPhaseName.ACTION, active_intention=intention.value,
            candidate_ids=[option.id for option in options],
            candidate_intentions={option.id: intention.value for option in options},
        ),
        simulation_time=run.simulation_time, terms=TERMS,
        person=state.model_copy(update={
            "activity_id": active_activity.activity_id if active_activity else None,
        }),
        meal_slot_capacity=effective_cook_slot_capacity(run),
        meal_preparation_seconds=run.meal_preparation_seconds,
        pressure_definitions=PRESSURE_DEFINITIONS,
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        trait_definitions=TRAIT_DEFINITIONS, condition_definitions=CONDITION_DEFINITIONS,
        intention_definitions={intention: INTENTION_DEFINITIONS[intention]},
        activity_definitions=ACTIVITY_DEFINITIONS,
        active_activity=active_activity,
        staff_work_definitions={StaffWorkName(offer.task_code): definition},
        known_evidence=[], options=options,
    )
    choice = freeze_choice(run.pk, recipient.pk, packet.model_dump(mode="json"),
                           owner_id=owner_id, fencing_generation=fencing_generation)
    offer.response_choice = choice
    offer.save(update_fields=["response_choice"])
    return choice


@transaction.atomic
def _start_offered_v3_task(run, offer, recipient, choice, commitment):
    """Apply one task inside a savepoint so stale acceptance leaves no partial claim."""
    from world.v3.events import append_event

    if offer.task_code == StaffWorkName.KITCHEN_PREPARATION.value:
        order_id = int(offer.task_id.removeprefix("v3-order:"))
        order = V3RestaurantOrder.objects.select_for_update().filter(
            pk=order_id, run=run, status=V3RestaurantOrder.Status.SEATED,
            person__location__code="restaurant",
        ).first()
        valid_commitment = cook_work_commitment(
            run, recipient, allow_remote_shift_duty=True,
        )
        if (order is None or valid_commitment != commitment
                or V3RestaurantOrder.objects.filter(
                    run=run, cook=recipient,
                    status=V3RestaurantOrder.Status.PREPARING,
                ).exists()
                or order not in cook_work_orders(run, recipient, commitment)):
            return False
        accept_kitchen_work(
            order.pk, recipient.pk, run.simulation_time, run.meal_preparation_seconds,
            choice_request_id=choice.pk, commitment=commitment,
            allow_remote_shift_duty=True,
        )
        return True
    if offer.task_code == StaffWorkName.RECEPTION_SERVICE.value:
        checkin_id = int(offer.task_id.removeprefix("v3-checkin:"))
        checkin = V3GuestCheckIn.objects.select_for_update().select_related(
            "guest", "reserved_room",
        ).filter(pk=checkin_id, run=run).first()
        from world.v3.checkin import accept_reception_work, receptionist_offer_commitment
        current_commitment = receptionist_offer_commitment(run, recipient, run.simulation_time)
        if (checkin is None or current_commitment is None
                or current_commitment.value != commitment.value):
            return False
        accept_reception_work(
            run, recipient, checkin, run.simulation_time,
            commitment=current_commitment, choice_id=choice.pk,
        )
        return True
    if offer.task_code == StaffWorkName.GUEST_ROOM_CLEANING.value:
        obligation_id = int(offer.task_id.removeprefix("v3-room-obligation:"))
        from world.v3.housekeeping import (
            eligible_room_obligations, housekeeper_can_start_work,
            housekeeper_has_active_visit, start_room_visit,
        )
        eligible_ids = {task.pk for task in eligible_room_obligations(
            run.pk, recipient.pk, run.simulation_time,
        )}
        obligation = V3HousekeepingObligation.objects.select_for_update().filter(
            pk=obligation_id, run=run,
            status=V3HousekeepingObligation.Status.AVAILABLE,
            due_at__lte=run.simulation_time,
        ).first()
        if (obligation is None or obligation.pk not in eligible_ids
                or commitment != StaffWorkCommitmentName.SHIFT_DUTY
                or not housekeeper_can_start_work(recipient, run.simulation_time)
                or housekeeper_has_active_visit(run, recipient)):
            return False
        obligation.status = V3HousekeepingObligation.Status.CLAIMED
        obligation.owner = recipient
        obligation.claimed_at = run.simulation_time
        obligation.save(update_fields=["status", "owner", "claimed_at"])
        visit = start_room_visit(obligation.pk, recipient.pk, run.simulation_time)
        append_event(
            run, "v3.housekeeping.work_accepted", at=run.simulation_time,
            person_id=recipient.pk, actors=(recipient.code,), location_id=recipient.location_id,
            payload={"visit_id": visit.pk, "obligation_id": obligation.pk,
                     "room_code": obligation.room.code, "choice_request_id": choice.pk,
                     "offer_id": offer.code, "commitment": commitment.value},
        )
        return True
    return False


def ready_meal_has_competing_choice(run: Run, order: V3RestaurantOrder) -> bool:
    """Whether the diner has another currently feasible personal action beside eating."""
    from world.scenarios.manifest import run_supports_first_hotel_restaurant_lifecycle
    from world.v3.sleep import sleep_choice_due, sleep_route_available

    if (not run_supports_first_hotel_restaurant_lifecycle(run)
            or order.status != V3RestaurantOrder.Status.READY
            or order.person.location.code != "restaurant"):
        return False
    diner = order.person
    if (diner.role == Person.Role.STAFF
            and V3StaffWorkOffer.objects.filter(
                run=run, offered_to=diner, status=V3StaffWorkOffer.Status.PENDING,
            ).exists()):
        return True
    if diner.role == Person.Role.GUEST:
        if _water_options(run, diner)[0]:
            return True
        if sleep_choice_due(diner, run.simulation_time) and sleep_route_available(diner):
            return True
        return (guest_recreation_choice_due(run, diner)
                or bool(_guest_reading_options(run, diner)[0]))
    return (sleep_choice_due(diner, run.simulation_time) and sleep_route_available(diner)
            or bool(_water_options(run, diner)[0])
            or bool(_staff_reading_options(run, diner)[0]))


@transaction.atomic
def apply_staff_work_offer_response(choice_id: int, *, owner_id=None,
                                    fencing_generation=None, command_id=None):
    """Record a private response and start accepted work through its domain rules."""
    from world.codex import StaffTaskOfferActionName
    from world.v3.events import append_event
    from world.scenarios.manifest import run_supports_manager_directed_work

    initial = V3ChoiceRequest.objects.select_related("run").get(pk=choice_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    if owner_id is not None:
        assert_run_lease_locked(run.pk, owner_id, fencing_generation)
    choice = V3ChoiceRequest.objects.select_for_update().select_related("person").get(pk=choice_id)
    offer = V3StaffWorkOffer.objects.select_for_update().select_related(
        "offered_by", "offered_to",
    ).filter(run=run, response_choice=choice, status=V3StaffWorkOffer.Status.PENDING).first()
    if (offer is None or choice.status != V3ChoiceRequest.Status.ANSWERED
            or not run_supports_manager_directed_work(run)
            or choice.person_id != offer.offered_to_id):
        raise DecisionError("stale_work_offer_response", "Offer response is no longer current")
    packet = DecisionPacket.model_validate(choice.packet)
    selected = next((option for option in packet.options
                     if option.id == (choice.answer or {}).get("answer", {}).get("option_id")), None)
    if not isinstance(selected, V3StaffWorkOfferOption) or selected.offer_id != offer.code:
        raise DecisionError("invalid_work_offer_response", "Answer does not identify this recipient's offer")
    recipient = Person.objects.select_for_update().select_related("location").get(
        pk=offer.offered_to_id, run=run,
    )
    unavailable = choice.source_revision != run.revision
    commitment = None
    if selected.action == StaffTaskOfferActionName.ACCEPT:
        commitment = selected.commitment
        if not unavailable:
            try:
                unavailable = not _start_offered_v3_task(run, offer, recipient, choice, commitment)
            except (ValueError, TypeError):
                unavailable = True
            if not unavailable:
                from world.v3.staff_recreation import interrupt_staff_recreation_for_work
                interrupt_staff_recreation_for_work(
                    run, recipient, choice, task_code=offer.task_code,
                    task_id=offer.task_id,
                )
    elif selected.action != StaffTaskOfferActionName.DECLINE:
        raise DecisionError("invalid_work_offer_response", "Unsupported response to staff work offer")
    status = (V3StaffWorkOffer.Status.UNAVAILABLE if unavailable else
              V3StaffWorkOffer.Status.DECLINED
              if selected.action == StaffTaskOfferActionName.DECLINE else
              V3StaffWorkOffer.Status.ACCEPTED)
    response_event = append_event(
        run, "v3.staff_work.offer_response", at=run.simulation_time,
        person_id=recipient.pk,
        actors=(recipient.code, *((offer.offered_by.code,) if offer.offered_by_id else ())),
        location_id=recipient.location_id,
        payload={"offer_id": offer.code, "task_code": offer.task_code,
                 "task_id": offer.task_id, "response": selected.action.value,
                 "status": status, "choice_request_id": choice.pk,
                 "offer_event_sequence": offer.offer_event.sequence},
        causal_event_sequence=offer.offer_event.sequence,
    )
    offer.status = status
    offer.commitment = commitment if status == V3StaffWorkOffer.Status.ACCEPTED else None
    offer.response_event = response_event
    offer.resolved_at = run.simulation_time
    offer.save(update_fields=["status", "commitment", "response_event", "resolved_at"])
    choice.status = V3ChoiceRequest.Status.APPLIED
    choice.save(update_fields=["status"])
    _advance_decision_state(run)
    run.revision += 1
    run.save(update_fields=["revision"])
    result = {
        "id": run.pk, "revision": run.revision,
        "decision_state_version": run.decision_state_version,
        "simulation_time": run.simulation_time,
        "applied_choice_id": choice.pk, "offer_id": offer.pk,
        "offer_status": offer.status,
    }
    if command_id is not None:
        complete_run_command_locked(run, command_id, owner_id, fencing_generation, result)
    return choice, offer, result


def staff_meal_choice_due(staff: Person, at: int) -> bool:
    """Whether due staff hunger meets the canonical break/off-shift window."""
    from world.codex import StaffDutyStateName, staff_duty_context

    if (staff.role != Person.Role.STAFF or not guest_hunger_choice_due(staff, at)):
        return False
    _, duty_state, _ = staff_duty_context(staff.staff_schedule_code, at)
    return duty_state in (StaffDutyStateName.BREAK_AVAILABLE, StaffDutyStateName.OFF_SHIFT)


def freeze_cook_choice(run_id: int, cook_id: int) -> V3ChoiceRequest:
    """Freeze scheduled or voluntary kitchen work for one cook's D1 decision."""
    run = Run.objects.get(pk=run_id)
    cook = Person.objects.select_related("location").filter(
        pk=cook_id, run=run, role=Person.Role.STAFF, job_code=StaffJobName.COOK.value,
    ).first()
    if cook is None:
        raise DecisionError("cook_unavailable", "The cook is unavailable")
    if run.v3_meal_service_waits.filter(
            person=cook,
            status__in=(V3MealServiceWait.Status.TRAVELLING,
                        V3MealServiceWait.Status.WAITING),
    ).exists():
        raise DecisionError("cook_unavailable", "The cook is travelling to or waiting for meal service")
    commitment = cook_work_commitment(run, cook)
    pending = (cook_work_orders(run, cook, commitment) if commitment is not None else [])
    if not pending:
        if not V3RestaurantOrder.objects.filter(
                run=run, status=V3RestaurantOrder.Status.SEATED,
                person__location__code="restaurant",
        ).exists():
            raise DecisionError("no_kitchen_demand", "There are no seated diners awaiting a cook")
        if not cook_is_available(cook.staff_schedule_code, run.simulation_time):
            raise DecisionError("cook_off_shift", "The cook is outside their shift or break")
        raise DecisionError("cook_unavailable", "The cook is not eligible for this kitchen demand")

    schedule, duty_state, profile_remaining_shift = staff_duty_context(
        cook.staff_schedule_code, run.simulation_time,
    )
    remaining_shift = (profile_remaining_shift
                       if commitment == StaffWorkCommitmentName.SHIFT_DUTY else None)
    job = StaffJobName(cook.job_code)
    job_definition = STAFF_JOB_DEFINITIONS[job]
    profile = StaffProfile(
        job_code=job, title=job_definition.title, department=job_definition.department,
        schedule_code=StaffScheduleName(cook.staff_schedule_code),
        shift_code=schedule.shift, duty_state=duty_state,
        remaining_shift_seconds=profile_remaining_shift,
        break_start_seconds=schedule.break_start_seconds,
        break_end_seconds=schedule.break_end_seconds,
    )
    state = PersonState(
        id=cook.code, name=cook.name, role="staff", staff_profile=profile,
        age=cook.age, gender=cook.gender,
        conditions=cook.conditions, location_id=cook.location.code,
        known_location_codes=sorted(set(cook.known_location_codes + [cook.location.code])),
        needs={"hunger": float(cook.hunger), "thirst": float(cook.thirst),
               "fatigue": float(cook.fatigue), "recreation": float(cook.recreation),
               "danger": float(cook.perceived_danger)},
        traits={trait.value: float(cook.traits.get(trait.value, 0.5))
                for trait in TRAIT_DEFINITIONS},
        pressure_deferrals=cook.pressure_deferrals,
    )
    options = [option.model_dump(mode="json")
               for option in _cook_work_options(run, cook, commitment)]
    from world.v3.staff_recreation import active_episode_for, interruption_context
    active_recreation = active_episode_for(cook)
    active_activity = (interruption_context(active_recreation, run.simulation_time)
                       if active_recreation is not None else None)
    for option in options:
        if option.get("action") == StaffWorkActionName.ACCEPT.value:
            option["interrupts_activity"] = (active_activity.model_dump(mode="json")
                                               if active_activity else None)
    packet = DecisionPacket(
        request_id=str(uuid4()), contract_id=CONTRACT_ID, contract_version=CONTRACT_VERSION,
        decision_envelope=DecisionEnvelope(
            phase=DecisionPhaseName.ACTION, active_intention=IntentionName.DO_WORK.value,
            candidate_ids=[option["id"] for option in options],
            candidate_intentions={option["id"]: IntentionName.DO_WORK.value for option in options},
        ),
        simulation_time=run.simulation_time, terms=TERMS,
        person=state.model_copy(update={
            "activity_id": active_activity.activity_id if active_activity else None,
        }),
        meal_service_windows={},
        meal_slot_capacity=effective_cook_slot_capacity(run),
        meal_preparation_seconds=run.meal_preparation_seconds,
        pressure_definitions=PRESSURE_DEFINITIONS,
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        trait_definitions=TRAIT_DEFINITIONS,
        condition_definitions=CONDITION_DEFINITIONS,
        intention_definitions=INTENTION_DEFINITIONS,
        activity_definitions=ACTIVITY_DEFINITIONS,
        active_activity=active_activity,
        setting_definitions=SETTING_DEFINITIONS,
        staff_work_definitions={
            StaffWorkName.KITCHEN_PREPARATION: STAFF_WORK_DEFINITIONS[
                StaffWorkName.KITCHEN_PREPARATION
            ].model_copy(update={"duration_seconds": run.meal_preparation_seconds}),
        },
        known_evidence=[], options=options,
    )
    return freeze_choice(run.pk, cook.pk, packet.model_dump(mode="json"))


def freeze_housekeeper_choice(run_id: int, housekeeper_id: int) -> V3ChoiceRequest:
    """Offer the cleaning work category; the engine assigns its due room."""
    from world.v3.housekeeping import (
        eligible_room_obligations, housekeeper_can_start_work,
        housekeeper_has_active_visit,
    )

    run = Run.objects.get(pk=run_id)
    housekeeper = Person.objects.select_related("location").filter(
        pk=housekeeper_id, run=run, role=Person.Role.STAFF,
        job_code=StaffJobName.HOUSEKEEPER.value,
    ).first()
    if housekeeper is None or not housekeeper_can_start_work(housekeeper, run.simulation_time):
        raise DecisionError(
            "housekeeper_unavailable",
            "Housekeeper is outside their shift or break, or has an active sleep episode",
        )
    if housekeeper_has_active_visit(run, housekeeper):
        raise DecisionError("housekeeper_busy", "Housekeeper already has an active room visit")
    obligations = eligible_room_obligations(run.pk, housekeeper.pk, run.simulation_time)
    if not obligations:
        raise DecisionError("no_housekeeping_demand", "There are no due reachable rooms awaiting cleaning")
    schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(housekeeper.staff_schedule_code)]
    remaining_shift = _shift_end(housekeeper.staff_schedule_code, run.simulation_time) - run.simulation_time
    profile = StaffProfile(
        job_code=StaffJobName.HOUSEKEEPER,
        title=STAFF_JOB_DEFINITIONS[StaffJobName.HOUSEKEEPER].title,
        department=STAFF_JOB_DEFINITIONS[StaffJobName.HOUSEKEEPER].department,
        schedule_code=StaffScheduleName(housekeeper.staff_schedule_code),
        shift_code=schedule.shift, duty_state=StaffDutyStateName.ON_SHIFT,
        remaining_shift_seconds=remaining_shift,
        break_start_seconds=schedule.break_start_seconds,
        break_end_seconds=schedule.break_end_seconds,
    )
    state = PersonState(
        id=housekeeper.code, name=housekeeper.name, role="staff", staff_profile=profile,
        age=housekeeper.age,
        gender=housekeeper.gender,
        conditions=housekeeper.conditions, location_id=housekeeper.location.code,
        known_location_codes=sorted(set(housekeeper.known_location_codes + [housekeeper.location.code])),
        needs={"hunger": float(housekeeper.hunger), "thirst": float(housekeeper.thirst),
               "fatigue": float(housekeeper.fatigue), "recreation": float(housekeeper.recreation),
               "danger": float(housekeeper.perceived_danger)},
        traits={trait.value: float(housekeeper.traits.get(trait.value, 0.5))
                for trait in TRAIT_DEFINITIONS if trait != TraitName.COOKING_SKILL},
        pressure_deferrals=housekeeper.pressure_deferrals,
    )
    from world.v3.staff_recreation import active_episode_for, interruption_context
    active_recreation = active_episode_for(housekeeper)
    active_activity = (interruption_context(active_recreation, run.simulation_time)
                       if active_recreation is not None else None)
    options = [StaffWorkOption(
        id="accept-v3-room-cleaning", kind="task", action=StaffWorkActionName.ACCEPT,
        task_id="v3-category:guest_room_cleaning",
        task_code=StaffWorkName.GUEST_ROOM_CLEANING,
        task_status=StaffWorkStatusName.AVAILABLE, owner_person_id=None,
        commitment=StaffWorkCommitmentName.SHIFT_DUTY,
        remaining_shift_seconds=remaining_shift,
        reason=(f"{len(obligations)} due guest room(s) can be reached from the housekeeper's "
                "current position."),
        label="Clean guest rooms", estimated_duration_seconds=run.v3_configuration[
            "effective_settings"]["room_cleaning_seconds"],
        interrupts_activity=active_activity,
    )]
    packet = DecisionPacket(
        request_id=str(uuid4()), contract_id=CONTRACT_ID, contract_version=CONTRACT_VERSION,
        decision_envelope=DecisionEnvelope(
            phase=DecisionPhaseName.ACTION, active_intention=IntentionName.DO_WORK.value,
            candidate_ids=[option.id for option in options],
            candidate_intentions={option.id: IntentionName.DO_WORK.value for option in options},
        ),
        simulation_time=run.simulation_time, terms=TERMS,
        person=state.model_copy(update={
            "activity_id": active_activity.activity_id if active_activity else None,
        }),
        meal_service_windows={},
        meal_slot_capacity=effective_cook_slot_capacity(run),
        meal_preparation_seconds=run.meal_preparation_seconds,
        pressure_definitions=PRESSURE_DEFINITIONS,
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        trait_definitions=TRAIT_DEFINITIONS,
        condition_definitions=CONDITION_DEFINITIONS,
        intention_definitions=INTENTION_DEFINITIONS,
        activity_definitions=ACTIVITY_DEFINITIONS,
        active_activity=active_activity,
        staff_work_definitions={StaffWorkName.GUEST_ROOM_CLEANING:
            STAFF_WORK_DEFINITIONS[StaffWorkName.GUEST_ROOM_CLEANING]},
        known_evidence=[], options=options,
    )
    return freeze_choice(run.pk, housekeeper.pk, packet.model_dump(mode="json"))


def freeze_staff_personal_choice(run_id: int, staff_id: int, *, owner_id=None,
                                 fencing_generation=None) -> V3ChoiceRequest:
    """Freeze one idle staff member's due meal and/or sleep pressure choices."""
    from world.codex import staff_duty_context
    from world.v3.sleep import (
        effective_fatigue, grow_fatigue, predicted_wake_at,
        sleep_choice_due, sleep_location_for, sleep_route_available,
    )

    run = Run.objects.get(pk=run_id)
    staff = Person.objects.select_related("location", "supervisor").filter(
        pk=staff_id, run=run, role=Person.Role.STAFF,
    ).first()
    if staff is None or not staff_personal_choice_due(staff, run.simulation_time):
        raise DecisionError("staff_choice_unavailable", "Staff member has no current personal choice")
    meal_due = (staff_meal_choice_due(staff, run.simulation_time)
                and _meal_choice_available_for_due_hunger(run, staff))
    meal_opportunity = _staff_meal_opportunity_available(run, staff)
    ready_meal_order = V3RestaurantOrder.objects.filter(
        run=run, person=staff, status=V3RestaurantOrder.Status.READY,
        person__location__code="restaurant",
    ).order_by("arrival_order").first()
    if ready_meal_order is not None:
        meal_due = False
        meal_opportunity = False
    fatigue_due = (sleep_choice_due(staff, run.simulation_time)
                   and sleep_route_available(staff))
    water_options, water_evidence, water_source_codes = _water_options(run, staff)
    reading_options, reading_evidence, reading_place_codes = _staff_reading_options(run, staff)
    destination = sleep_location_for(staff) if fatigue_due else None
    schedule, duty_state, remaining_shift = staff_duty_context(
        staff.staff_schedule_code, run.simulation_time,
    )
    job = StaffJobName(staff.job_code)
    definition = STAFF_JOB_DEFINITIONS[job]
    profile = StaffProfile(
        job_code=job, title=definition.title, department=definition.department,
        schedule_code=StaffScheduleName(staff.staff_schedule_code),
        shift_code=schedule.shift, duty_state=duty_state,
        remaining_shift_seconds=remaining_shift,
        break_start_seconds=schedule.break_start_seconds,
        break_end_seconds=schedule.break_end_seconds,
    )
    state = PersonState(
        id=staff.code, name=staff.name, role="staff", staff_profile=profile,
        age=staff.age,
        gender=staff.gender,
        conditions=staff.conditions, location_id=staff.location.code,
        known_location_codes=sorted(set(staff.known_location_codes + [staff.location.code]
                                        + list(_known_meal_service_location_codes(
                                            run, staff, run.simulation_time,
                                        ))
                                        + list(water_source_codes)
                                        + list(reading_place_codes))),
        needs={"hunger": float(effective_hunger(staff.hunger, staff.hunger_growth_remainder)),
               "thirst": float(staff.thirst),
               "fatigue": float(effective_fatigue(staff.fatigue,
                                                    staff.fatigue_growth_remainder)),
               "recreation": float(staff.recreation),
               "danger": float(staff.perceived_danger)},
        pressure_tolerances={key: float(value) for key, value in (
            (PressureName.HUNGER, staff.hunger_tolerance),
            (PressureName.FATIGUE, staff.fatigue_tolerance),
            (PressureName.THIRST, tolerance_for(staff) if staff.thirst_growth_per_hour is not None else None),
            (PressureName.RECREATION, PRESSURE_DEFINITIONS[PressureName.RECREATION].offers_at
             if staff.recreation_growth_per_hour is not None else None),
        ) if value is not None},
        pressure_growth_per_hour={key: float(value) for key, value in (
            (PressureName.HUNGER, staff.hunger_growth_per_hour),
            (PressureName.FATIGUE, staff.fatigue_growth_per_hour),
            (PressureName.THIRST, staff.thirst_growth_per_hour),
            (PressureName.RECREATION, staff.recreation_growth_per_hour),
        ) if value is not None},
        traits={trait.value: float(staff.traits.get(trait.value, 0.5))
                for trait in TRAIT_DEFINITIONS
                if trait != TraitName.COOKING_SKILL or job == StaffJobName.COOK},
        pressure_deferrals=staff.pressure_deferrals,
    )
    options = []
    activities = {}
    intentions = {}
    settings = {}
    candidate_intentions = {}
    options.extend(water_options)
    for option in water_options:
        activities[ActivityName(option.activity_code)] = ACTIVITY_DEFINITIONS[
            ActivityName(option.activity_code)
        ]
        setting = SettingName(option.setting)
        settings[setting] = SETTING_DEFINITIONS[setting]
        intentions[option.intention_code] = INTENTION_DEFINITIONS[option.intention_code]
        candidate_intentions[option.id] = option.intention_code.value
    if reading_options:
        options.extend(reading_options)
        activities[ActivityName.READ] = ACTIVITY_DEFINITIONS[ActivityName.READ]
        intentions[IntentionName.RECREATION] = INTENTION_DEFINITIONS[IntentionName.RECREATION]
        candidate_intentions.update({option.id: IntentionName.RECREATION.value
                                     for option in reading_options})
        settings.update({SettingName(option.setting): SETTING_DEFINITIONS[SettingName(option.setting)]
                         for option in reading_options})
        recreation_state = (staff.pressure_deferrals or {}).get("recreation", {})
        recreation_interval = pressure_deferral_review_interval(
            int(recreation_state.get("repeat_count", 0)),
        )
        defer_recreation = PressureDeferralOption(
            id="defer:recreation", kind="pressure_deferral",
            pressure=PressureName.RECREATION,
            review_at=run.simulation_time + recreation_interval,
            review_interval_seconds=recreation_interval,
            reason=f"You can stay where you are and reconsider reading after {_human_duration(recreation_interval)}.",
            label="Wait and reconsider reading later",
        )
        options.append(defer_recreation)
        candidate_intentions[defer_recreation.id] = IntentionName.RECREATION.value
    if ready_meal_order is not None:
        consume = DecisionOption(
            id=f"consume:{ready_meal_order.pk}", kind="restaurant_consume_choice",
            target_location_id="restaurant",
            activity_code=ActivityName.CONSUME_STANDARD_MEAL.value,
            intention_code=IntentionName.OBTAIN_FOOD, setting=SettingName.DINING.value,
            reason="The meal you chose earlier is ready at your table. Eating it begins the saved meal duration.",
            label="Begin eating the prepared meal",
            estimated_duration_seconds=run.meal_eating_seconds,
        )
        options.append(consume)
        activities[ActivityName.CONSUME_STANDARD_MEAL] = ACTIVITY_DEFINITIONS[
            ActivityName.CONSUME_STANDARD_MEAL
        ]
        settings[SettingName.DINING] = SETTING_DEFINITIONS[SettingName.DINING]
        intentions[IntentionName.OBTAIN_FOOD] = INTENTION_DEFINITIONS[
            IntentionName.OBTAIN_FOOD
        ]
        candidate_intentions[consume.id] = IntentionName.OBTAIN_FOOD.value
    if meal_due or meal_opportunity:
        meal = _meal_service_choice(
            run, staff, meal_due, opportunity=meal_opportunity,
        )
        hunger_state = (staff.pressure_deferrals or {}).get("hunger", {})
        hunger_interval = pressure_deferral_review_interval(int(hunger_state.get("repeat_count", 0)))
        defer_hunger = PressureDeferralOption(
            id="defer:hunger", kind="pressure_deferral", pressure=PressureName.HUNGER,
            review_at=run.simulation_time + hunger_interval,
            review_interval_seconds=hunger_interval,
            reason=f"You can stay where you are and reconsider eating after {_human_duration(hunger_interval)}.",
            label="Wait and reconsider food later",
        )
        if meal is not None:
            options.append(meal)
            activities[ActivityName.ORDER_STANDARD_MEAL] = ACTIVITY_DEFINITIONS[
                ActivityName.ORDER_STANDARD_MEAL
            ]
            settings[SettingName.DINING] = SETTING_DEFINITIONS[SettingName.DINING]
            candidate_intentions[meal.id] = IntentionName.OBTAIN_FOOD.value
        if meal_opportunity and not meal_due:
            from world.v3.meal_schedule import meal_service_window_at
            active_window = meal_service_window_at(run, run.simulation_time)[0]
            decline = MealOpportunityDeclineOption(
                id=f"meal:pass:{active_window.value}",
                kind="meal_opportunity_decline", service_window=active_window,
                reason="You can pass on this meal opportunity and continue with your other plans.",
                label="Skip this meal opportunity", estimated_duration_seconds=0,
            )
            options.append(decline)
            candidate_intentions[decline.id] = IntentionName.OBTAIN_FOOD.value
        if meal_due:
            options.append(defer_hunger)
        intentions[IntentionName.OBTAIN_FOOD] = INTENTION_DEFINITIONS[IntentionName.OBTAIN_FOOD]
        if meal_due:
            candidate_intentions[defer_hunger.id] = IntentionName.OBTAIN_FOOD.value
    if fatigue_due:
        _, travel_seconds = shortest_route(run, staff.location_id, destination.pk)
        arrival_at = run.simulation_time + travel_seconds
        fatigue_at_arrival, remainder_at_arrival = grow_fatigue(
            staff.fatigue, staff.fatigue_growth_remainder,
            staff.fatigue_growth_per_hour, travel_seconds,
        )
        wake_at = predicted_wake_at(
            arrival_at, effective_fatigue(fatigue_at_arrival, remainder_at_arrival),
            staff.fatigue_recovery_seconds, "natural",
        )
        wake_label = (f"Day {wake_at // 86_400 + 1}, "
                      f"{wake_at % 86_400 // 3600:02}:{wake_at % 3600 // 60:02}")
        sleep = DecisionOption(
            id="sleep:natural", kind="sleep_choice", target_location_id=destination.code,
            activity_code=ActivityName.SLEEP.value, intention_code=IntentionName.REST,
            setting=SettingName.PRIVATE.value,
            reason=(f"Your fatigue {effective_fatigue(staff.fatigue, staff.fatigue_growth_remainder):.3f} "
                    f"has reached your {staff.fatigue_tolerance:.3f} tolerance. "
                    f"You may be refreshed around {wake_label}."),
            label="Sleep until refreshed", estimated_duration_seconds=wake_at - run.simulation_time,
            expected_wake_at=wake_at, expected_wake_label=wake_label,
            travel_seconds=travel_seconds,
        )
        fatigue_state = (staff.pressure_deferrals or {}).get("fatigue", {})
        fatigue_interval = 3_600
        defer_fatigue = PressureDeferralOption(
            id="defer:fatigue", kind="pressure_deferral", pressure=PressureName.FATIGUE,
            review_at=run.simulation_time + fatigue_interval,
            review_interval_seconds=fatigue_interval,
            reason=f"You can stay where you are and reconsider resting after {_human_duration(fatigue_interval)}.",
            label="Wait and reconsider resting later",
        )
        activity = ACTIVITY_DEFINITIONS[ActivityName.SLEEP].model_copy(update={
            "duration_seconds": wake_at - arrival_at,
            "duration_min_seconds": wake_at - arrival_at,
            "duration_max_seconds": wake_at - arrival_at,
            "ongoing_effects_per_hour": {
                PressureName.FATIGUE: float(Decimal(-3600) / Decimal(staff.fatigue_recovery_seconds)),
            },
        })
        options.extend((sleep, defer_fatigue))
        activities[ActivityName.SLEEP] = activity
        settings[SettingName.PRIVATE] = SETTING_DEFINITIONS[SettingName.PRIVATE]
        intentions[IntentionName.REST] = INTENTION_DEFINITIONS[IntentionName.REST]
        candidate_intentions[sleep.id] = IntentionName.REST.value
        candidate_intentions[defer_fatigue.id] = IntentionName.REST.value
    staff_work_definitions = {}
    if job == StaffJobName.COOK:
        commitment = cook_work_commitment(run, staff)
        if commitment == StaffWorkCommitmentName.VOLUNTARY:
            work_options = _cook_work_options(run, staff, commitment)
            options.extend(work_options)
            intentions[IntentionName.DO_WORK] = INTENTION_DEFINITIONS[IntentionName.DO_WORK]
            candidate_intentions.update({option.id: IntentionName.DO_WORK.value
                                         for option in work_options})
            staff_work_definitions[StaffWorkName.KITCHEN_PREPARATION] = (
                STAFF_WORK_DEFINITIONS[StaffWorkName.KITCHEN_PREPARATION].model_copy(
                    update={"duration_seconds": run.meal_preparation_seconds},
                )
            )
    phase, active_intention, options, candidate_intentions, predecessor = _phase_options(
        run, staff, options, candidate_intentions, owner_id=owner_id,
        fencing_generation=fencing_generation,
    )
    intention_keys = ({IntentionName(active_intention)} if active_intention is not None else
                      {IntentionName(candidate_intentions[option.id])
                       if option.id in candidate_intentions else option.intention_code
                       for option in options})
    meal_context_active = meal_opportunity or any(
        isinstance(option, MealOpportunityDeclineOption)
        or (isinstance(option, DecisionOption)
            and option.kind == "restaurant_meal_choice")
        or (isinstance(option, IntentionChoiceOption)
            and option.intention_code == IntentionName.OBTAIN_FOOD
            and any(action_id.startswith("meal:") for action_id in option.feasible_action_ids))
        for option in options
    )
    from world.scenarios.manifest import run_supports_first_hotel_staff_meal_opportunities
    from world.v3.meal_schedule import meal_windows_for_run
    saved_meal_windows = (
        meal_windows_for_run(run)
        if (meal_context_active and run_supports_first_hotel_staff_meal_opportunities(run)
            and _knows_meal_service_schedule(run, staff, run.simulation_time))
        else None
    )
    packet = DecisionPacket(
        request_id=str(uuid4()), contract_id=CONTRACT_ID, contract_version=CONTRACT_VERSION,
        decision_envelope=DecisionEnvelope(
            phase=phase,
            active_intention=active_intention,
            candidate_ids=[option.id for option in options],
            candidate_intentions=candidate_intentions,
            predecessor_boundary_sequence=predecessor,
        ),
        simulation_time=run.simulation_time, terms=TERMS, person=state,
        meal_slot_capacity=effective_cook_slot_capacity(run),
        meal_preparation_seconds=run.meal_preparation_seconds,
        meal_service_windows=(
            {MealWindowName(name): MealServiceWindowDefinition(
                label=name.title(), start_seconds=window["start_seconds"],
                end_seconds=window["end_seconds"],
                meaning=(f"Your {name} service is open from "
                         f"{window['start_seconds'] // 3600:02}:"
                         f"{window['start_seconds'] % 3600 // 60:02} to "
                         f"{window['end_seconds'] // 3600:02}:"
                         f"{window['end_seconds'] % 3600 // 60:02}."),
            ) for name, window in saved_meal_windows.items()}
            if saved_meal_windows is not None else {}
        ), pressure_definitions=pressure_definitions_for_person(staff),
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        intention_definitions=intentions,
        activity_definitions=activities,
        setting_definitions=settings,
        staff_work_definitions=staff_work_definitions,
        known_evidence=[*water_evidence, *reading_evidence,
                        *_relevant_meal_schedule_evidence(run, staff, options)],
        options=options,
    )
    return freeze_choice(run.pk, staff.pk, packet.model_dump(mode="json"),
                         owner_id=owner_id, fencing_generation=fencing_generation)


def freeze_receptionist_checkin_choice(run_id: int, receptionist_id: int, *, owner_id=None,
                                       fencing_generation=None) -> V3ChoiceRequest:
    """Offer real queued check-in work to one eligible Receptionist."""
    from world.models import V3GuestCheckIn
    from world.v3.checkin import receptionist_service_commitment

    run = Run.objects.get(pk=run_id)
    receptionist = Person.objects.select_related("location", "supervisor").filter(
        pk=receptionist_id, run=run, role=Person.Role.STAFF,
        job_code=StaffJobName.RECEPTIONIST.value,
    ).first()
    commitment = (receptionist_service_commitment(run, receptionist, run.simulation_time)
                  if receptionist is not None else None)
    if receptionist is None or commitment is None:
        raise DecisionError("receptionist_unavailable", "Receptionist is away, unavailable, or cannot volunteer")
    service_active = V3GuestCheckIn.objects.filter(
        run=run, status=V3GuestCheckIn.Status.SERVICING,
    ).exists()
    pending = None if service_active else V3GuestCheckIn.objects.select_related(
        "guest",
    ).filter(
        run=run,
    ).filter(
        Q(status=V3GuestCheckIn.Status.PAUSED)
        | Q(status=V3GuestCheckIn.Status.WAITING,
            patience_deadline__gt=run.simulation_time),
    ).order_by("request_order").first()
    if pending is None:
        raise DecisionError("no_reception_work", "There is no guest check-in work available")
    from world.scenarios.manifest import run_supports_off_duty_reception_volunteer
    reception_work_definition = STAFF_WORK_DEFINITIONS[
        StaffWorkName.RECEPTION_SERVICE
    ].model_copy(update={
        "allow_off_shift_volunteer": run_supports_off_duty_reception_volunteer(run),
    })
    if (pending.status == V3GuestCheckIn.Status.WAITING
            and V3GuestCheckInDeferral.objects.filter(
                checkin=pending, receptionist=receptionist,
            ).exists()):
        raise DecisionError("reception_work_declined", "This Receptionist already declined this request")
    schedule, duty, remaining = staff_duty_context(
        receptionist.staff_schedule_code, run.simulation_time,
    )
    job = StaffJobName.RECEPTIONIST
    definition = STAFF_JOB_DEFINITIONS[job]
    profile = StaffProfile(
        job_code=job, title=definition.title, department=definition.department,
        schedule_code=StaffScheduleName(receptionist.staff_schedule_code),
        shift_code=schedule.shift, duty_state=duty, remaining_shift_seconds=remaining,
        break_start_seconds=schedule.break_start_seconds,
        break_end_seconds=schedule.break_end_seconds,
    )
    state = PersonState(
        id=receptionist.code, name=receptionist.name, role="staff", staff_profile=profile,
        age=receptionist.age,
        gender=receptionist.gender,
        conditions=receptionist.conditions, location_id=receptionist.location.code,
        known_location_codes=sorted(set(receptionist.known_location_codes
                                        + [receptionist.location.code])),
        needs={"hunger": float(receptionist.hunger), "thirst": float(receptionist.thirst),
               "fatigue": float(receptionist.fatigue), "recreation": float(receptionist.recreation),
               "danger": float(receptionist.perceived_danger)},
        pressure_tolerances={key: float(value) for key, value in (
            (PressureName.HUNGER, receptionist.hunger_tolerance),
            (PressureName.FATIGUE, receptionist.fatigue_tolerance),
            (PressureName.THIRST, tolerance_for(receptionist) if receptionist.thirst_growth_per_hour is not None else None),
        ) if value is not None},
        pressure_growth_per_hour={key: float(value) for key, value in (
            (PressureName.HUNGER, receptionist.hunger_growth_per_hour),
            (PressureName.FATIGUE, receptionist.fatigue_growth_per_hour),
            (PressureName.THIRST, receptionist.thirst_growth_per_hour),
        ) if value is not None},
        traits={trait.value: float(receptionist.traits.get(trait.value, 0.5))
                for trait in TRAIT_DEFINITIONS if trait != TraitName.COOKING_SKILL},
        pressure_deferrals=receptionist.pressure_deferrals,
    )
    task_id = f"v3-checkin:{pending.pk}"
    task_status = (StaffWorkStatusName.PAUSED if pending.status == V3GuestCheckIn.Status.PAUSED
                   else StaffWorkStatusName.AVAILABLE)
    action = (StaffWorkActionName.RESUME if pending.status == V3GuestCheckIn.Status.PAUSED
              else StaffWorkActionName.ACCEPT)
    from world.v3.staff_recreation import active_episode_for, interruption_context
    active_recreation = active_episode_for(receptionist)
    active_activity = (interruption_context(active_recreation, run.simulation_time)
                       if active_recreation is not None else None)
    work_options = [
            StaffWorkOption(
                id=f"{'resume' if action == StaffWorkActionName.RESUME else 'accept'}-checkin:{pending.pk}",
                kind="task", action=action,
                task_id=task_id, task_code=StaffWorkName.RECEPTION_SERVICE,
                task_status=task_status, owner_person_id=None,
                commitment=StaffWorkCommitmentName(commitment),
                remaining_shift_seconds=(remaining if commitment
                    == V3GuestCheckIn.ServiceCommitment.SHIFT_DUTY else None),
                reason="An arriving guest is waiting for check-in. Their room remains private to the engine until you complete and communicate the assignment.",
                label=f"{'Resume' if action == StaffWorkActionName.RESUME else 'Accept'} check-in for {pending.guest.name}",
                estimated_duration_seconds=pending.remaining_service_seconds,
                interrupts_activity=active_activity,
            ),
    ]
    if pending.status == V3GuestCheckIn.Status.WAITING:
        work_options.append(StaffWorkOption(
            id=f"defer-checkin:{pending.pk}", kind="task",
            action=StaffWorkActionName.DEFER, task_id=task_id,
            task_code=StaffWorkName.RECEPTION_SERVICE,
            task_status=StaffWorkStatusName.AVAILABLE, owner_person_id=None,
            commitment=StaffWorkCommitmentName.VOLUNTARY,
            reason=("You can decline this guest's current request. Another eligible Receptionist "
                    "will be considered; you will not be prompted again for this request."),
            label="Decline this check-in request",
            estimated_duration_seconds=0,
        ))
    if staff_personal_choice_due(receptionist, run.simulation_time):
        personal_choice = freeze_staff_personal_choice(
            run.pk, receptionist.pk, owner_id=owner_id,
            fencing_generation=fencing_generation,
        )
        personal_packet = DecisionPacket.model_validate(personal_choice.packet)
        envelope = personal_packet.decision_envelope.model_copy(update={
            "candidate_ids":[*personal_packet.decision_envelope.candidate_ids,
                             *(option.id for option in work_options)],
            "candidate_intentions":{
                **personal_packet.decision_envelope.candidate_intentions,
                **{option.id: IntentionName.DO_WORK.value for option in work_options},
            },
        })
        merged_packet = personal_packet.model_copy(update={
            "decision_envelope": envelope,
            "options": [*personal_packet.options, *work_options],
            "intention_definitions": {
                **personal_packet.intention_definitions,
                IntentionName.DO_WORK: INTENTION_DEFINITIONS[IntentionName.DO_WORK],
            },
            "staff_work_definitions": {
                **personal_packet.staff_work_definitions,
                StaffWorkName.RECEPTION_SERVICE:
                    reception_work_definition,
            },
        })
        personal_choice.packet = merged_packet.model_dump(mode="json")
        personal_choice.save(update_fields=["packet"])
        return personal_choice
    intention = IntentionName.DO_WORK
    packet = DecisionPacket(
        request_id=str(uuid4()), contract_id=CONTRACT_ID, contract_version=CONTRACT_VERSION,
        decision_envelope=DecisionEnvelope(
            phase=DecisionPhaseName.ACTION, active_intention=intention.value,
            candidate_ids=[option.id for option in work_options],
            candidate_intentions={option.id: intention.value for option in work_options},
        ),
        simulation_time=run.simulation_time, terms=TERMS,
        person=state.model_copy(update={
            "activity_id": active_activity.activity_id if active_activity else None,
        }),
        meal_service_windows={}, meal_slot_capacity=effective_cook_slot_capacity(run),
        meal_preparation_seconds=run.meal_preparation_seconds,
        pressure_definitions=pressure_definitions_for_person(receptionist),
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        intention_definitions={intention: INTENTION_DEFINITIONS[intention]},
        activity_definitions=ACTIVITY_DEFINITIONS, setting_definitions=SETTING_DEFINITIONS,
        active_activity=active_activity,
        staff_work_definitions={StaffWorkName.RECEPTION_SERVICE:
                                reception_work_definition},
        known_evidence=[], options=work_options,
    )
    return freeze_choice(run.pk, receptionist.pk, packet.model_dump(mode="json"),
                         owner_id=owner_id, fencing_generation=fencing_generation)


def _personal_room_fact(run: Run, guest: Person):
    from world.knowledge import EvidencePredicate
    from world.scenarios.manifest import (
        run_supports_first_hotel_checkin,
        run_supports_first_hotel_restaurant_lifecycle,
    )

    if not run_supports_first_hotel_checkin(run):
        return None
    return Evidence.objects.filter(
        run=run, owner=guest,
        predicate=EvidencePredicate.PERSONAL_ROOM_ASSIGNMENT.value,
        learned_at__lte=run.simulation_time,
    ).order_by("-learned_at", "-effective_at", "-pk").first()


def freeze_arriving_guest_choice(run_id: int, guest_id: int, *, owner_id=None,
                                 fencing_generation=None) -> V3ChoiceRequest:
    """Freeze reception choices alongside any already-eligible lobby pressure action."""
    from world.models import V3GuestCheckIn, V3ScheduledGuestArrival
    from world.scenarios.manifest import run_supports_first_hotel_guest_tv_recreation
    from world.v3.checkin import receptionist_is_present

    run = Run.objects.get(pk=run_id)
    guest = Person.objects.select_related("location").filter(
        pk=guest_id, run=run, role=Person.Role.GUEST,
    ).first()
    arrival = V3ScheduledGuestArrival.objects.filter(
        run=run, person=guest, status=V3ScheduledGuestArrival.Status.ARRIVED,
    ).first() if guest else None
    if (guest is None or arrival is None or guest.location.code != "lobby"
            or V3GuestRoomAssignment.objects.filter(person=guest).exists()):
        raise DecisionError("guest_checkin_unavailable", "Guest is not an unassigned arrival at reception")
    if V3GuestCheckIn.objects.filter(
        run=run, guest=guest,
        status__in=(V3GuestCheckIn.Status.WAITING, V3GuestCheckIn.Status.SERVICING,
                    V3GuestCheckIn.Status.PAUSED, V3GuestCheckIn.Status.TRAVELLING),
    ).exists():
        raise DecisionError("guest_checkin_unavailable", "Guest already has an active check-in request")
    if V3WaterJourney.objects.filter(
            run=run, active_person=guest,
            status__in=(V3WaterJourney.Status.TRAVELLING, V3WaterJourney.Status.DRINKING),
    ).exists():
        raise DecisionError("guest_checkin_unavailable", "Guest is busy with a water action")
    if arrival.next_checkin_prompt_at is not None and arrival.next_checkin_prompt_at > run.simulation_time:
        raise DecisionError("guest_checkin_not_due", "Guest is not due to reconsider check-in")
    active_service = V3GuestCheckIn.objects.filter(
        run=run, status=V3GuestCheckIn.Status.SERVICING,
    ).exists()
    receptionist_present = any(
        receptionist_is_present(person, run.simulation_time)
        for person in Person.objects.filter(
            run=run, role=Person.Role.STAFF, job_code=StaffJobName.RECEPTIONIST.value,
        ).select_related("location").order_by("code")
    )
    desk_status = "busy" if active_service else "available" if receptionist_present else "unattended"
    active_request = V3GuestCheckIn.objects.filter(
        run=run, guest=guest,
        status__in=(V3GuestCheckIn.Status.WAITING,
                            V3GuestCheckIn.Status.SERVICING,
                            V3GuestCheckIn.Status.PAUSED),
    ).order_by("request_order").first()
    queue_count = V3GuestCheckIn.objects.filter(
        run=run, status__in=(V3GuestCheckIn.Status.WAITING,
                            V3GuestCheckIn.Status.SERVICING,
                            V3GuestCheckIn.Status.PAUSED),
    ).count()
    request_status = "not_requested"
    wait_deadline = None
    if active_request is not None:
        request_status = active_request.status
        wait_deadline = active_request.patience_deadline
    request_status = {
        V3GuestCheckIn.Status.WAITING: "waiting",
        V3GuestCheckIn.Status.SERVICING: "servicing",
        V3GuestCheckIn.Status.PAUSED: "paused",
    }.get(request_status, request_status)
    situation = GuestCheckInSituation(
        desk_status=desk_status, request_status=request_status,
        queue_count=queue_count, wait_deadline=wait_deadline,
    )
    state = PersonState(
        id=guest.code, name=guest.name, role="guest", age=guest.age,
        gender=guest.gender,
        conditions=guest.conditions, location_id=guest.location.code,
        known_location_codes=sorted(set(guest.known_location_codes + [guest.location.code])),
        needs={"hunger": float(effective_hunger(guest.hunger, guest.hunger_growth_remainder)),
               "thirst": float(effective_thirst(guest.thirst, guest.thirst_growth_remainder)),
               "fatigue": float(guest.fatigue), "recreation": float(guest.recreation),
               "danger": float(guest.perceived_danger)},
        pressure_tolerances={key: float(value) for key, value in (
            (PressureName.HUNGER, guest.hunger_tolerance),
            (PressureName.FATIGUE, guest.fatigue_tolerance),
            (PressureName.THIRST, tolerance_for(guest) if guest.thirst_growth_per_hour is not None else None),
            (PressureName.RECREATION,
             float(PRESSURE_DEFINITIONS[PressureName.RECREATION].offers_at)
             if run_supports_first_hotel_guest_tv_recreation(run) else None),
        ) if value is not None},
        pressure_growth_per_hour={key: float(value) for key, value in (
            (PressureName.HUNGER, guest.hunger_growth_per_hour),
            (PressureName.FATIGUE, guest.fatigue_growth_per_hour),
            (PressureName.THIRST, guest.thirst_growth_per_hour),
        ) if value is not None},
        traits={trait.value: float(guest.traits.get(trait.value, 0.5))
                for trait in TRAIT_DEFINITIONS if trait != TraitName.COOKING_SKILL},
        pressure_deferrals=guest.pressure_deferrals,
    )
    options = [
        GuestCheckInOption(
            id="checkin:request", kind="guest_checkin", action="request",
            reason="You can ask reception to check you in. A room is not assigned until a Receptionist completes the service.",
            label="Ask reception to check you in",
        ),
        GuestCheckInOption(
            id="checkin:defer", kind="guest_checkin", action="defer",
            review_at=run.simulation_time + 900,
            reason="You can stay in the lobby and reconsider asking reception later.",
            label="Stay in the lobby and reconsider later",
        ),
    ]
    from world.scenarios.manifest import run_supports_first_hotel_direct_reception_communication
    from world.v3.reception_communication import (
        current_meal_schedule_fact, eligible_meal_schedule_receptionists,
    )
    if (run_supports_first_hotel_direct_reception_communication(run)
            and current_meal_schedule_fact(run, guest) is None):
        declined_receptionist_ids = set(V3GuestMealScheduleQuestion.objects.filter(
            run=run, guest=guest, status=V3GuestMealScheduleQuestion.Status.DECLINED,
        ).values_list("receptionist_id", flat=True))
        for receptionist in eligible_meal_schedule_receptionists(run):
            if receptionist.pk in declined_receptionist_ids:
                continue
            options.append(GuestCheckInOption(
                id=f"ask-meal-hours:{receptionist.code}", kind="guest_checkin",
                action="ask_meal_hours", recipient_person_id=receptionist.code,
                recipient_person_name=receptionist.name,
                reason="You can ask this receptionist, who is here with you, about restaurant meal hours.",
                label=f"Ask {receptionist.name} about restaurant meal hours",
            ))
    intention = IntentionName.SEEK_RECEPTION_SERVICE
    water_options, water_evidence, water_source_codes = _water_options(run, guest)
    options.extend(water_options)
    state.known_location_codes = sorted(set(state.known_location_codes + list(water_source_codes)))
    intentions = {intention: INTENTION_DEFINITIONS[intention]}
    activity_definitions = {}
    setting_definitions = {}
    for option in water_options:
        intentions[option.intention_code] = INTENTION_DEFINITIONS[option.intention_code]
        activity_name = ActivityName(option.activity_code)
        activity_definitions[activity_name] = ACTIVITY_DEFINITIONS[activity_name]
        setting_definitions[SettingName(option.setting)] = SETTING_DEFINITIONS[SettingName(option.setting)]
    candidate_intentions = {
        option.id: (intention.value if isinstance(option, GuestCheckInOption)
                    else option.intention_code.value)
        for option in options
    }
    packet = DecisionPacket(
        request_id=str(uuid4()), contract_id=CONTRACT_ID, contract_version=CONTRACT_VERSION,
        decision_envelope=DecisionEnvelope(
            phase=DecisionPhaseName.COMPETING,
            active_intention=None,
            candidate_ids=[option.id for option in options],
            candidate_intentions=candidate_intentions,
        ),
        simulation_time=run.simulation_time, terms=TERMS, person=state,
        guest_checkin_situation=situation,
        meal_service_windows={}, meal_slot_capacity=effective_cook_slot_capacity(run),
        meal_preparation_seconds=run.meal_preparation_seconds,
        pressure_definitions=pressure_definitions_for_person(guest),
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        intention_definitions=intentions,
        activity_definitions=activity_definitions, setting_definitions=setting_definitions,
        known_evidence=[*water_evidence,
                        *_known_checkin_service_observations(run, guest),
                        *_known_guest_arrival_observations(run, guest)][-30:],
        options=options,
    )
    return freeze_choice(run.pk, guest.pk, packet.model_dump(mode="json"),
                         owner_id=owner_id, fencing_generation=fencing_generation)


def _known_personal_room_code(run: Run, guest: Person) -> str | None:
    from world.scenarios.manifest import run_supports_first_hotel_checkin

    if not run_supports_first_hotel_checkin(run):
        return guest.v3_room_assignment.room.code
    fact = _personal_room_fact(run, guest)
    return fact.value.get("room_code") if fact and isinstance(fact.value, dict) else None


def _relevant_room_evidence(run: Run, guest: Person, options: list) -> list:
    room_relevant = any(
        option.kind in {"sleep_choice", "restaurant_meal_choice", "recreation_reading"}
        or (option.kind == "intention" and any(
            action_id.startswith("sleep:")
            for action_id in option.feasible_action_ids
        ))
        for option in options
    )
    if not room_relevant:
        return []
    fact = _personal_room_fact(run, guest)
    if fact is None:
        return []
    from world.knowledge import KnownEvidence
    return [KnownEvidence(
        subject_kind=fact.subject_kind,
        subject_id=fact.subject_code,
        predicate=fact.predicate,
        value=fact.value,
        kind=fact.kind,
        source=fact.source,
        learned_at=fact.learned_at,
        effective_at=fact.effective_at,
        source_event_sequence=fact.event.sequence if fact.event_id else None,
    )]


def _relevant_meal_schedule_evidence(run: Run, person: Person, options: list) -> list:
    """Return this owner's schedule fact only when a meal choice makes it relevant."""
    schedule_relevant = any(
        option.kind in {"restaurant_meal_choice", "restaurant_meal_wait_choice",
                        "pre_service_meal_wait",
                        "restaurant_consume_choice"}
        or (isinstance(option, IntentionChoiceOption)
            and option.intention_code == IntentionName.OBTAIN_FOOD
            and any(action_id.startswith("meal:") for action_id in option.feasible_action_ids))
        or isinstance(option, MealOpportunityDeclineOption)
        or (isinstance(option, PressureDeferralOption)
            and option.pressure == PressureName.HUNGER)
        for option in options
    )
    from world.scenarios.manifest import run_supports_first_hotel_meal_windows
    if not run_supports_first_hotel_meal_windows(run) or not schedule_relevant:
        return []
    from world.knowledge import EvidencePredicate, EvidenceSubjectKind, KnownEvidence
    fact = Evidence.objects.filter(
        run=run, owner=person, subject_kind=EvidenceSubjectKind.WORLD.value,
        subject_code="restaurant", predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
        learned_at__lte=run.simulation_time,
    ).order_by("-learned_at", "-pk").first()
    if fact is None:
        return []
    return [KnownEvidence(
        subject_kind=fact.subject_kind, subject_id=fact.subject_code,
        predicate=fact.predicate, value=fact.value, kind=fact.kind,
        source=fact.source, learned_at=fact.learned_at,
        effective_at=fact.effective_at,
        source_event_sequence=fact.event.sequence if fact.event_id else None,
    )]


def freeze_guest_choice(run_id: int, guest_id: int, *, owner_id=None,
                        fencing_generation=None) -> V3ChoiceRequest:
    """Freeze feasible personal pressure or active room-visit choices for a guest."""
    run = Run.objects.get(pk=run_id)
    guest = Person.objects.select_related("location", "v3_room_assignment").filter(
        pk=guest_id, run=run, role=Person.Role.GUEST,
    ).first()
    from world.v3.sleep import (FATIGUE_REVIEW_SECONDS, effective_fatigue, predicted_wake_at,
                                grow_fatigue, sleep_choice_due, sleep_kind_at,
                                sleep_route_available, room_assignment_for)
    from world.scenarios.manifest import run_supports_first_hotel_restaurant_lifecycle
    assignment = room_assignment_for(guest) if guest is not None else None
    if (guest is not None and V3GuestCheckIn.objects.filter(
            run=run, guest=guest,
            status__in=(V3GuestCheckIn.Status.SERVICING, V3GuestCheckIn.Status.TRAVELLING),
    ).exists()):
        raise DecisionError("guest_choice_unavailable", "Guest is completing check-in or travelling to their room")
    if (guest is not None and V3MealServiceWait.objects.filter(
            run=run, person=guest,
            status__in=(V3MealServiceWait.Status.TRAVELLING,
                        V3MealServiceWait.Status.WAITING),
    ).exists()):
        raise DecisionError("guest_choice_unavailable", "Guest is travelling to or waiting for meal service")
    from world.v3.housekeeping import active_housekeeping_visit_for_occupant
    housekeeping_visit = (active_housekeeping_visit_for_occupant(run, guest)
                          if guest is not None else None)
    active_meal = (guest is not None and V3RestaurantOrder.objects.filter(
        run=run, person=guest,
        status__in=(V3RestaurantOrder.Status.TRAVELLING,
                    V3RestaurantOrder.Status.RETURNING,
                    V3RestaurantOrder.Status.WAIT_CHOICE,
                    V3RestaurantOrder.Status.WAITING,
                    V3RestaurantOrder.Status.SEATED,
                    V3RestaurantOrder.Status.PREPARING,
                    V3RestaurantOrder.Status.READY,
                    V3RestaurantOrder.Status.EATING),
    ).exists())
    ready_meal_order = (V3RestaurantOrder.objects.filter(
        run=run, person=guest, status=V3RestaurantOrder.Status.READY,
        person__location__code="restaurant",
    ).order_by("arrival_order").first()
        if guest is not None and run_supports_first_hotel_restaurant_lifecycle(run)
        else None)
    ready_meal_reconsideration = ready_meal_order is not None
    active_service_wait = (guest is not None and V3MealServiceWait.objects.filter(
        run=run, person=guest,
        status__in=(V3MealServiceWait.Status.TRAVELLING,
                    V3MealServiceWait.Status.WAITING),
    ).exists())
    active_recreation_episode = (V3RecreationEpisode.objects.filter(
        run=run, person=guest,
        status__in=(V3RecreationEpisode.Status.TRAVELLING,
                    V3RecreationEpisode.Status.WATCHING,
                    V3RecreationEpisode.Status.READING),
    ).first() if guest is not None else None)
    active_recreation = active_recreation_episode is not None
    hunger_candidate = (guest is not None
                        and _guest_meal_choice_location_available(run, guest)
                        and not active_meal and not active_service_wait
                        and guest_hunger_choice_due(guest, run.simulation_time)
                        and _meal_choice_available_for_due_hunger(run, guest))
    meal_opportunity = bool(
        guest is not None and not active_meal and not active_service_wait
        and _guest_meal_opportunity_available(run, guest)
    )
    from world.scenarios.manifest import run_supports_first_hotel_checkin
    room_identity_available = (
        guest is not None and (
            not run_supports_first_hotel_checkin(run)
            or _known_personal_room_code(run, guest) is not None
        )
    )
    fatigue_candidate = (guest is not None and room_identity_available
                         and sleep_choice_due(guest, run.simulation_time)
                         and sleep_route_available(guest))
    water_options, water_evidence, water_source_codes = (
        _water_options(run, guest) if guest is not None else ([], [], set())
    )
    thirst_candidate = bool(water_options) and (not active_meal or ready_meal_reconsideration)
    from world.scenarios.manifest import (
        run_supports_first_hotel_guest_tv_recreation,
        run_supports_first_hotel_guest_recreation_growth,
    )
    from world.v3.recreation_pressure import effective_recreation
    recreation_defer = ((guest.pressure_deferrals or {}).get("recreation", {})
                        if guest is not None else {})
    recreation_due = bool(
        guest is not None and run_supports_first_hotel_guest_tv_recreation(run)
        and effective_recreation(
            guest.recreation, guest.recreation_growth_remainder,
        ) >= Decimal(str(
            PRESSURE_DEFINITIONS[PressureName.RECREATION].offers_at,
        ))
        and (recreation_defer.get("review_at") is None
             or recreation_defer["review_at"] <= run.simulation_time)
    )
    tv_option = None
    if recreation_due and assignment is not None and not active_recreation \
            and housekeeping_visit is None:
        room = assignment.room
        if "watch_tv" in room.activities and room.access_roles and "guest" in room.access_roles:
            route, travel_seconds = shortest_route(run, guest.location_id, room.pk)
            if route is not None:
                edges = {(edge.origin.code, edge.destination.code): edge.travel_seconds
                         for edge in run.connections.select_related("origin", "destination")}
                legs = [WaterRouteLeg(
                    origin_location_id=origin,
                    destination_location_id=destination,
                    travel_seconds=edges[(origin, destination)],
                ) for origin, destination in zip(route, route[1:])]
                duration = ACTIVITY_DEFINITIONS[ActivityName.WATCH_TV].duration_seconds
                tv_option = DecisionOption(
                    id="tv:assigned-room", kind="recreation_tv",
                    target_location_id=room.code, origin_location_id=guest.location.code,
                    activity_code=ActivityName.WATCH_TV.value,
                    intention_code=IntentionName.RECREATION,
                    setting=SettingName.PRIVATE.value,
                    reason=(
                        f"Your recreation pressure {effective_recreation(guest.recreation, guest.recreation_growth_remainder):.3f} "
                        "has reached "
                            "the leisure threshold. Your assigned room has a TV."),
                    label=("Watch TV here" if travel_seconds == 0
                           else f"Go to your room and watch TV"),
                    estimated_duration_seconds=travel_seconds + duration,
                    travel_route=legs, route_duration_seconds=travel_seconds,
                )
    reading_options, reading_evidence, reading_place_codes = _guest_reading_options(
        run, guest, room_unavailable=housekeeping_visit is not None,
    )
    if (guest is None or assignment is None
            or guest.v3_sleep_episodes.filter(
                status__in=("travelling", "sleeping"),
            ).exists()
            or guest.v3_water_journeys.filter(
                status__in=(V3WaterJourney.Status.TRAVELLING,
                            V3WaterJourney.Status.DRINKING),
            ).exists()
            or (active_recreation and not (
                housekeeping_visit is not None
                and active_recreation_episode.status in (
                    V3RecreationEpisode.Status.WATCHING,
                    V3RecreationEpisode.Status.READING,
                )
            ))
            or not (hunger_candidate or meal_opportunity or fatigue_candidate or thirst_candidate
                    or tv_option is not None or bool(reading_options)
                    or housekeeping_visit is not None)
            or (active_meal and housekeeping_visit is None
                and not ready_meal_reconsideration)):
        raise DecisionError("guest_choice_unavailable", "Guest has no current restaurant journey choice")
    state = PersonState(
        id=guest.code, name=guest.name, role="guest", age=guest.age,
        gender=guest.gender,
        conditions=guest.conditions, location_id=guest.location.code,
        known_location_codes=sorted(set(guest.known_location_codes + [guest.location.code]
                                        + list(_known_meal_service_location_codes(
                                            run, guest, run.simulation_time,
                                        ))
                                        + list(water_source_codes)
                                        + list(reading_place_codes))),
        personal_room_code=_known_personal_room_code(run, guest),
        needs={"hunger": float(effective_hunger(
                   guest.hunger, guest.hunger_growth_remainder,
               )), "thirst": float(guest.thirst),
               "fatigue": float(effective_fatigue(guest.fatigue,
                                                   guest.fatigue_growth_remainder)),
               "recreation": float(effective_recreation(
                   guest.recreation, guest.recreation_growth_remainder,
               )),
               "danger": float(guest.perceived_danger)},
        pressure_tolerances={key: float(value) for key, value in (
            (PressureName.HUNGER, guest.hunger_tolerance),
            (PressureName.FATIGUE, guest.fatigue_tolerance),
            (PressureName.THIRST, tolerance_for(guest) if guest.thirst_growth_per_hour is not None else None),
            (PressureName.RECREATION,
             PRESSURE_DEFINITIONS[PressureName.RECREATION].offers_at
             if run_supports_first_hotel_guest_tv_recreation(run) else None),
        ) if value is not None},
        pressure_growth_per_hour={key: float(value) for key, value in (
            (PressureName.HUNGER, guest.hunger_growth_per_hour),
            (PressureName.FATIGUE, guest.fatigue_growth_per_hour),
            (PressureName.THIRST, guest.thirst_growth_per_hour),
            (PressureName.RECREATION,
             guest.recreation_growth_per_hour
             if run_supports_first_hotel_guest_recreation_growth(run) else None),
        ) if value is not None},
        traits={trait.value: float(guest.traits.get(trait.value, 0.5))
                for trait in TRAIT_DEFINITIONS if trait != TraitName.COOKING_SKILL},
        pressure_deferrals=guest.pressure_deferrals,
    )
    hunger_due = hunger_candidate
    fatigue_due = fatigue_candidate
    options = []
    if housekeeping_visit is not None:
        if housekeeping_visit.status == V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING:
            options.extend((
                HousekeepingCleaningResponseOption(
                    id=f"housekeeping-allow:{housekeeping_visit.pk}",
                    kind="housekeeping_cleaning_response", visit_id=housekeeping_visit.pk,
                    action=HousekeepingCleaningResponseActionName.ALLOW_CLEANING,
                    reason=(f"{housekeeping_visit.housekeeper.name} entered with a work key "
                            "after nobody answered. You can let the housekeeper clean."),
                    label="Allow cleaning", estimated_duration_seconds=0,
                ),
                HousekeepingCleaningResponseOption(
                    id=f"housekeeping-stop:{housekeeping_visit.pk}",
                    kind="housekeeping_cleaning_response", visit_id=housekeeping_visit.pk,
                    action=HousekeepingCleaningResponseActionName.ASK_TO_LEAVE,
                    reason=(f"{housekeeping_visit.housekeeper.name} entered with a work key "
                            "after nobody answered. You can ask them to leave."),
                    label="Ask the housekeeper to leave", estimated_duration_seconds=0,
                ),
            ))
        else:
            options.extend((
                HousekeepingCleaningResponseOption(
                    id=f"housekeeping-stop:{housekeeping_visit.pk}",
                    kind="housekeeping_cleaning_response", visit_id=housekeeping_visit.pk,
                    action=HousekeepingCleaningResponseActionName.ASK_TO_LEAVE,
                    reason=(f"{housekeeping_visit.housekeeper.name} is cleaning your room. "
                            "You can ask them to leave before using the room."),
                    label="Ask the housekeeper to leave", estimated_duration_seconds=0,
                ),
                HousekeepingCleaningResponseOption(
                    id=f"housekeeping-continue:{housekeeping_visit.pk}",
                    kind="housekeeping_cleaning_response", visit_id=housekeeping_visit.pk,
                    action=HousekeepingCleaningResponseActionName.LET_FINISH,
                    reason="The housekeeper can finish the current room cleaning.",
                    label="Let the housekeeper finish", estimated_duration_seconds=0,
                ),
            ))
    options.extend(water_options)
    if ready_meal_reconsideration:
        options.append(DecisionOption(
            id=f"consume:{ready_meal_order.pk}", kind="restaurant_consume_choice",
            target_location_id="restaurant",
            activity_code=ActivityName.CONSUME_STANDARD_MEAL.value,
            intention_code=IntentionName.OBTAIN_FOOD, setting=SettingName.DINING.value,
            reason="The meal you chose earlier is ready at your table. Eating it begins the saved meal duration.",
            label="Begin eating the prepared meal",
            estimated_duration_seconds=run.meal_eating_seconds,
        ))
    if tv_option is not None:
        options.append(tv_option)
    options.extend(reading_options)
    if tv_option is not None or reading_options:
        repeat_count = int(recreation_defer.get("repeat_count", 0))
        interval = pressure_deferral_review_interval(repeat_count)
        options.append(PressureDeferralOption(
            id="defer:recreation", kind="pressure_deferral",
            pressure=PressureName.RECREATION,
            review_at=run.simulation_time + interval, review_interval_seconds=interval,
            reason=f"You can stay where you are and reconsider leisure after {_human_duration(interval)}.",
            label="Wait and reconsider later",
        ))
    if hunger_due or meal_opportunity:
        meal = _meal_service_choice(
            run, guest, hunger_due, opportunity=meal_opportunity,
        )
        if meal is not None:
            options.append(meal)
        if meal_opportunity and not hunger_due:
            from world.v3.meal_schedule import meal_service_window_at
            active_window = meal_service_window_at(run, run.simulation_time)
            options.append(MealOpportunityDeclineOption(
                id=f"meal:pass:{active_window[0].value}",
                kind="meal_opportunity_decline", service_window=active_window[0],
                reason="You can pass on this meal opportunity and continue with your other plans.",
                label="Skip this meal opportunity", estimated_duration_seconds=0,
            ))
    if hunger_due:
        hunger_deferral = (guest.pressure_deferrals or {}).get("hunger", {})
        interval = pressure_deferral_review_interval(int(hunger_deferral.get("repeat_count", 0)))
        options.append(PressureDeferralOption(
            id="defer:hunger", kind="pressure_deferral", pressure=PressureName.HUNGER,
            review_at=run.simulation_time + interval, review_interval_seconds=interval,
            reason=f"You can stay where you are and reconsider food after {_human_duration(interval)}.",
            label="Wait and reconsider food later",
        ))
    if fatigue_due:
        options.append(PressureDeferralOption(
            id="defer:fatigue", kind="pressure_deferral", pressure=PressureName.FATIGUE,
            review_at=run.simulation_time + FATIGUE_REVIEW_SECONDS,
            review_interval_seconds=FATIGUE_REVIEW_SECONDS,
            reason="You can stay where you are and reconsider resting after an hour.",
            label="Wait and reconsider resting later",
        ))
    if fatigue_due:
        kind = sleep_kind_at(run.simulation_time)
        _, travel_seconds = shortest_route(
            run, guest.location_id, assignment.room_id,
        )
        arrival_at = run.simulation_time + travel_seconds
        fatigue_at_arrival, remainder_at_arrival = grow_fatigue(
            guest.fatigue, guest.fatigue_growth_remainder,
            guest.fatigue_growth_per_hour, travel_seconds,
        )
        wake_at = predicted_wake_at(
            arrival_at, effective_fatigue(fatigue_at_arrival, remainder_at_arrival),
            guest.fatigue_recovery_seconds, kind,
        )
        day_seconds = wake_at % 86_400
        hours, remainder = divmod(day_seconds, 3600)
        minutes = remainder // 60
        wake_label = f"Day {wake_at // 86_400 + 1}, {hours:02}:{minutes:02}"
        options.append(DecisionOption(
            id=f"sleep:{kind}", kind="sleep_choice", target_location_id=assignment.room.code,
            activity_code=ActivityName.SLEEP.value, intention_code=IntentionName.REST,
            setting=SettingName.PRIVATE.value,
            reason=(f"Your fatigue {effective_fatigue(guest.fatigue, guest.fatigue_growth_remainder):.3f} "
                    f"has reached your {guest.fatigue_tolerance:.3f} tolerance. "
                    f"You may be refreshed around {wake_label}."),
            label=("Sleep until refreshed" if kind == "natural" else "Take a nap"),
            estimated_duration_seconds=wake_at - run.simulation_time,
            expected_wake_at=wake_at, expected_wake_label=wake_label,
            travel_seconds=travel_seconds,
        ))
    if active_recreation:
        options = [option for option in options
                   if isinstance(option, HousekeepingCleaningResponseOption)]
    candidate_intentions = {}
    for option in options:
        if isinstance(option, HousekeepingCleaningResponseOption):
            candidate_intentions[option.id] = IntentionName.HANDLE_ROOM_VISIT.value
        elif option.id.startswith("sleep:") or option.id == "defer:fatigue":
            candidate_intentions[option.id] = IntentionName.REST.value
        elif (option.id == "defer:recreation" or option.id == "tv:assigned-room"
              or option.kind == "recreation_reading"):
            candidate_intentions[option.id] = IntentionName.RECREATION.value
        elif isinstance(option, DecisionOption):
            candidate_intentions[option.id] = option.intention_code.value
        else:
            candidate_intentions[option.id] = IntentionName.OBTAIN_FOOD.value
    activity_keys = set()
    if any(option.id == "meal:standard" for option in options):
        activity_keys.add(ActivityName.ORDER_STANDARD_MEAL)
    if ready_meal_reconsideration:
        activity_keys.add(ActivityName.CONSUME_STANDARD_MEAL)
    if any(isinstance(option, PreServiceMealWaitOption) for option in options):
        activity_keys.add(ActivityName.PRE_SERVICE_MEAL_WAIT)
    elif any(option.id == "meal:wait-for-service" for option in options):
        activity_keys.add(ActivityName.ORDER_STANDARD_MEAL)
    if meal_opportunity and any(option.id == "meal:standard" for option in options):
        activity_keys.add(ActivityName.CONSUME_STANDARD_MEAL)
    if fatigue_due:
        activity_keys.add(ActivityName.SLEEP)
    if tv_option is not None:
        activity_keys.add(ActivityName.WATCH_TV)
    if reading_options:
        activity_keys.add(ActivityName.READ)
    activity_keys.update(ActivityName(option.activity_code) for option in water_options)
    setting_keys = ({SettingName.DINING} if any(
        option.id in {"meal:standard", "meal:wait-for-service"}
        or option.kind == "restaurant_consume_choice"
        or isinstance(option, MealOpportunityDeclineOption) for option in options
    ) else set())
    if fatigue_due:
        setting_keys.add(SettingName.PRIVATE)
    if tv_option is not None:
        setting_keys.add(SettingName.PRIVATE)
    setting_keys.update(SettingName(option.setting) for option in reading_options)
    setting_keys.update(SettingName(option.setting) for option in water_options)
    activity_definitions = {key: ACTIVITY_DEFINITIONS[key] for key in activity_keys}
    if fatigue_due:
        sleep_option = next(item for item in options if item.id.startswith("sleep:"))
        recovery_duration = sleep_option.expected_wake_at - run.simulation_time - sleep_option.travel_seconds
        recovery_rate = float(Decimal(-3600) / Decimal(guest.fatigue_recovery_seconds))
        activity_definitions[ActivityName.SLEEP] = ACTIVITY_DEFINITIONS[
            ActivityName.SLEEP
        ].model_copy(update={
            "duration_seconds": recovery_duration,
            "duration_min_seconds": recovery_duration,
            "duration_max_seconds": recovery_duration,
            "ongoing_effects_per_hour": {PressureName.FATIGUE: recovery_rate},
        })
    phase, active_intention, options, candidate_intentions, predecessor = _phase_options(
        run, guest, options, candidate_intentions, owner_id=owner_id,
        fencing_generation=fencing_generation,
    )
    meal_context_active = meal_opportunity or any(
        isinstance(option, (MealOpportunityDeclineOption, PreServiceMealWaitOption))
        or (isinstance(option, DecisionOption)
            and option.kind == "restaurant_meal_choice")
        or (isinstance(option, IntentionChoiceOption)
            and option.intention_code == IntentionName.OBTAIN_FOOD
            and any(action_id.startswith("meal:") for action_id in option.feasible_action_ids))
        for option in options
    )
    from world.scenarios.manifest import run_supports_first_hotel_guest_meal_opportunities
    from world.v3.meal_schedule import meal_windows_for_run
    saved_meal_windows = (
        meal_windows_for_run(run)
        if (meal_context_active and run_supports_first_hotel_guest_meal_opportunities(run)
            and _knows_meal_service_schedule(run, guest, run.simulation_time))
        else None
    )
    intention_keys = ({IntentionName(active_intention)} if active_intention is not None else
                      {IntentionName(candidate_intentions[option.id])
                       if option.id in candidate_intentions else option.intention_code
                       for option in options})
    from world.run_schedule import run_schedule_for
    packet = DecisionPacket(
        request_id=str(uuid4()), contract_id=CONTRACT_ID, contract_version=CONTRACT_VERSION,
        decision_envelope=DecisionEnvelope(
            phase=phase,
            active_intention=active_intention,
            candidate_ids=[option.id for option in options],
            candidate_intentions=candidate_intentions,
            predecessor_boundary_sequence=predecessor,
        ),
        simulation_time=run.simulation_time, terms=TERMS, person=state,
        pre_service_meal_wait_lead_seconds=(
            run_schedule_for(run).pre_service_meal_wait_lead_seconds
            if run_supports_first_hotel_restaurant_lifecycle(run) else 0
        ),
        meal_service_windows=(
            {MealWindowName(name): MealServiceWindowDefinition(
                label=name.title(), start_seconds=window["start_seconds"],
                end_seconds=window["end_seconds"],
                meaning=(f"Guest {name} service is open from "
                         f"{window['start_seconds'] // 3600:02}:"
                         f"{window['start_seconds'] % 3600 // 60:02} to "
                         f"{window['end_seconds'] // 3600:02}:"
                         f"{window['end_seconds'] % 3600 // 60:02}."),
            ) for name, window in saved_meal_windows.items()}
            if saved_meal_windows is not None else {}
        ),
        meal_slot_capacity=effective_cook_slot_capacity(run),
        meal_preparation_seconds=run.meal_preparation_seconds,
        pressure_definitions=pressure_definitions_for_person(guest),
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        intention_definitions={key: INTENTION_DEFINITIONS[key] for key in intention_keys},
        activity_definitions=activity_definitions,
        setting_definitions={key: SETTING_DEFINITIONS[key] for key in setting_keys},
        known_evidence=[*water_evidence, *reading_evidence,
                        *_relevant_room_evidence(run, guest, options),
                        *_relevant_meal_schedule_evidence(run, guest, options)],
        active_housekeeping_cleaning=(HousekeepingCleaningContext(
            visit_id=housekeeping_visit.pk, room_code=housekeeping_visit.obligation.room.code,
            housekeeper_code=housekeeping_visit.housekeeper.code,
            phase=("permission" if housekeeping_visit.status
                   == V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING else "cleaning"),
            response_deadline_at=(housekeeping_visit.entry_response_deadline_at
                                  if housekeeping_visit.status
                                  == V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING else None),
            cleaning_due_at=(housekeeping_visit.cleaning_due_at
                             if housekeeping_visit.status
                             == V3HousekeepingVisit.Status.CLEANING else None),
        ) if housekeeping_visit is not None and any(
            isinstance(option, HousekeepingCleaningResponseOption) for option in options
        ) else None),
        options=options,
    )
    return freeze_choice(run.pk, guest.pk, packet.model_dump(mode="json"),
                         owner_id=owner_id, fencing_generation=fencing_generation)


def freeze_restaurant_wait_choice(run_id: int, order_id: int, *, owner_id=None,
                                  fencing_generation=None) -> V3ChoiceRequest:
    """Offer the diner's initial wait or post-expiry continue-or-leave choice."""

    run = Run.objects.get(pk=run_id)
    order = V3RestaurantOrder.objects.select_related(
        "person", "person__location", "person__v3_room_assignment", "return_location",
    ).filter(pk=order_id, run=run, status=V3RestaurantOrder.Status.WAIT_CHOICE).first()
    if order is None:
        raise DecisionError("restaurant_wait_unavailable", "Diner has no current full-table choice")
    diner = order.person
    from world.v3.restaurant import restaurant_return_location
    return_location = restaurant_return_location(order)
    route, travel_seconds = shortest_route(run, diner.location_id, return_location.pk)
    if route is None:
        raise DecisionError("restaurant_unreachable", "Diner return location is not reachable from the restaurant")
    from world.scenarios.manifest import run_supports_first_hotel_wait_expiry_choice
    from world.v3.meal_schedule import (
        meal_service_window_at, next_meal_service_close_after,
    )
    expiry_reconsideration = (
        order.wait_choice_request_id is not None
        and run_supports_first_hotel_wait_expiry_choice(run)
    )
    return_destination = "your room" if diner.role == Person.Role.GUEST else return_location.name
    if expiry_reconsideration:
        active_window = meal_service_window_at(run, run.simulation_time)
        if active_window is None:
            raise DecisionError("restaurant_wait_unavailable", "Meal service is closed")
        service_name = active_window[0].replace("_", " ").title()
        service_close = active_window[2] % 86_400
        service_close_label = f"{service_close // 3600:02}:{(service_close % 3600) // 60:02}"
        close_due_at = next_meal_service_close_after(run, run.simulation_time)
        remaining_service = close_due_at - run.simulation_time
        continuation_seconds = min(600, remaining_service)
        options = [
            DecisionOption(
                id=f"continue:{order.pk}", kind="restaurant_wait_choice",
                target_location_id="restaurant",
                activity_code=ActivityName.PRE_SERVICE_MEAL_WAIT.value,
                intention_code=IntentionName.OBTAIN_FOOD,
                setting=SettingName.DINING.value,
                reason=(f"Your ten-minute wait ended without a seat. {service_name} service "
                        f"closes at {service_close_label}. You can keep waiting for up to "
                        f"{_human_duration(continuation_seconds)} or leave now."),
                label="Continue waiting", estimated_duration_seconds=continuation_seconds,
            ),
            DecisionOption(
                id=f"leave:{order.pk}", kind="restaurant_wait_choice",
                target_location_id=return_location.code,
                activity_code=ActivityName.PRE_SERVICE_MEAL_WAIT.value,
                intention_code=IntentionName.OBTAIN_FOOD,
                setting=SettingName.DINING.value,
                reason=(f"Your ten-minute wait ended without a seat. {service_name} service "
                        f"closes at {service_close_label}. You can return to {return_destination}."),
                label="Leave and return", estimated_duration_seconds=travel_seconds,
            ),
        ]
    else:
        options = [
            DecisionOption(
                id=f"wait:{order.pk}", kind="restaurant_wait_choice",
                target_location_id="restaurant",
                activity_code=ActivityName.PRE_SERVICE_MEAL_WAIT.value,
                intention_code=IntentionName.OBTAIN_FOOD,
                setting=SettingName.DINING.value,
                reason=(f"Every restaurant table is occupied. You can wait up to "
                        f"{_human_duration(600)} for a seat. If no seat is available then, "
                        f"you will choose whether to keep waiting or return to {return_destination}."),
                label="Wait for a table", estimated_duration_seconds=600,
            ),
            DecisionOption(
                id=f"leave:{order.pk}", kind="restaurant_wait_choice",
                target_location_id=return_location.code,
                activity_code=ActivityName.PRE_SERVICE_MEAL_WAIT.value,
                intention_code=IntentionName.OBTAIN_FOOD,
                setting=SettingName.DINING.value,
                reason=f"You can return to {return_destination} instead of waiting for a table.",
                label="Leave and return", estimated_duration_seconds=travel_seconds,
            ),
        ]
    phase, active_intention, options, candidate_intentions, predecessor = _phase_options(
        run, diner, options,
        {option.id: IntentionName.OBTAIN_FOOD.value for option in options},
        owner_id=owner_id, fencing_generation=fencing_generation,
    )
    if diner.role == Person.Role.GUEST:
        room = diner.v3_room_assignment.room
        state = PersonState(
            id=diner.code, name=diner.name, role="guest", age=diner.age,
            gender=diner.gender,
            conditions=diner.conditions, location_id=diner.location.code,
            known_location_codes=sorted(set(diner.known_location_codes
                                            + [diner.location.code, return_location.code])),
            personal_room_code=_known_personal_room_code(run, diner),
            needs={"hunger": float(diner.hunger), "thirst": float(diner.thirst),
                   "fatigue": float(diner.fatigue), "recreation": float(diner.recreation),
                   "danger": float(diner.perceived_danger)},
            pressure_tolerances={PressureName.HUNGER: float(diner.hunger_tolerance)}
            if diner.hunger_tolerance is not None else {},
            pressure_growth_per_hour={PressureName.HUNGER: float(diner.hunger_growth_per_hour)}
            if diner.hunger_growth_per_hour is not None else {},
            traits={trait.value: float(diner.traits.get(trait.value, 0.5))
                    for trait in TRAIT_DEFINITIONS if trait != TraitName.COOKING_SKILL},
            pressure_deferrals=diner.pressure_deferrals,
        )
    else:
        schedule, duty_state, remaining_shift = staff_duty_context(
            diner.staff_schedule_code, run.simulation_time,
        )
        job = StaffJobName(diner.job_code)
        definition = STAFF_JOB_DEFINITIONS[job]
        profile = StaffProfile(
            job_code=job, title=definition.title, department=definition.department,
            reports_to=None, schedule_code=StaffScheduleName(diner.staff_schedule_code),
            shift_code=schedule.shift, duty_state=duty_state,
            remaining_shift_seconds=remaining_shift,
            break_start_seconds=schedule.break_start_seconds,
            break_end_seconds=schedule.break_end_seconds,
        )
        state = PersonState(
            id=diner.code, name=diner.name, role="staff", staff_profile=profile,
            age=diner.age, gender=diner.gender,
            conditions=diner.conditions, location_id=diner.location.code,
            known_location_codes=sorted(set(diner.known_location_codes
                                            + [diner.location.code, return_location.code])),
            needs={"hunger": float(diner.hunger), "thirst": float(diner.thirst),
                   "fatigue": float(diner.fatigue), "recreation": float(diner.recreation),
                   "danger": float(diner.perceived_danger)},
            pressure_tolerances={key: float(value) for key, value in (
                (PressureName.HUNGER, diner.hunger_tolerance),
                (PressureName.FATIGUE, diner.fatigue_tolerance),
            ) if value is not None},
            pressure_growth_per_hour={key: float(value) for key, value in (
                (PressureName.HUNGER, diner.hunger_growth_per_hour),
                (PressureName.FATIGUE, diner.fatigue_growth_per_hour),
            ) if value is not None},
            traits={trait.value: float(diner.traits.get(trait.value, 0.5))
                    for trait in TRAIT_DEFINITIONS
                    if trait != TraitName.COOKING_SKILL or job == StaffJobName.COOK},
            pressure_deferrals=diner.pressure_deferrals,
        )
    packet = DecisionPacket(
        request_id=str(uuid4()), contract_id=CONTRACT_ID, contract_version=CONTRACT_VERSION,
        decision_envelope=DecisionEnvelope(
            phase=phase,
            active_intention=active_intention,
            candidate_ids=[option.id for option in options],
            candidate_intentions=candidate_intentions,
            predecessor_boundary_sequence=predecessor,
        ),
        simulation_time=run.simulation_time, terms=TERMS, person=state,
        meal_service_windows={}, meal_slot_capacity=effective_cook_slot_capacity(run),
        meal_preparation_seconds=run.meal_preparation_seconds,
        pressure_definitions=pressure_definitions_for_person(diner),
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        intention_definitions={IntentionName.OBTAIN_FOOD:
                               INTENTION_DEFINITIONS[IntentionName.OBTAIN_FOOD]},
        activity_definitions={ActivityName.PRE_SERVICE_MEAL_WAIT:
                              ACTIVITY_DEFINITIONS[ActivityName.PRE_SERVICE_MEAL_WAIT]},
        setting_definitions={SettingName.DINING: SETTING_DEFINITIONS[SettingName.DINING]},
        known_evidence=[], options=options,
    )
    return freeze_choice(run.pk, diner.pk, packet.model_dump(mode="json"),
                         owner_id=owner_id, fencing_generation=fencing_generation)


def _human_duration(seconds: int) -> str:
    """Render a review or wait interval at the granularity it actually uses."""
    seconds = max(0, int(seconds))
    if seconds % 3600 == 0 and seconds >= 3600:
        hours = seconds // 3600
        return f"{hours} hour" if hours == 1 else f"{hours} hours"
    if seconds % 60 == 0 and seconds >= 60:
        minutes = seconds // 60
        return f"{minutes} minute" if minutes == 1 else f"{minutes} minutes"
    return f"{seconds} seconds"


def freeze_ready_meal_choice(run_id: int, guest_id: int, *, owner_id=None,
                             fencing_generation=None) -> V3ChoiceRequest:
    """Offer a diner their own prepared meal as a choice to eat now."""
    run = Run.objects.get(pk=run_id)
    diner = Person.objects.select_related("location", "v3_room_assignment", "supervisor").filter(
        pk=guest_id, run=run, role__in=(Person.Role.GUEST, Person.Role.STAFF),
        location__code="restaurant",
    ).first()
    order = V3RestaurantOrder.objects.filter(
        run=run, person=diner, status=V3RestaurantOrder.Status.READY,
    ).order_by("arrival_order").first() if diner is not None else None
    if diner is None or order is None:
        raise DecisionError("ready_meal_unavailable", "Diner has no prepared meal to eat")
    if diner.role == Person.Role.GUEST:
        state = PersonState(
            id=diner.code, name=diner.name, role="guest", age=diner.age,
            gender=diner.gender,
            conditions=diner.conditions, location_id=diner.location.code,
            known_location_codes=sorted(set(diner.known_location_codes + [diner.location.code])),
            personal_room_code=_known_personal_room_code(run, diner),
            needs={"hunger": float(diner.hunger), "thirst": float(diner.thirst),
                   "fatigue": float(diner.fatigue), "recreation": float(diner.recreation),
                   "danger": float(diner.perceived_danger)},
            pressure_tolerances={PressureName.HUNGER: float(diner.hunger_tolerance)}
            if diner.hunger_tolerance is not None else {},
            pressure_growth_per_hour={PressureName.HUNGER: float(diner.hunger_growth_per_hour)}
            if diner.hunger_growth_per_hour is not None else {},
            traits={trait.value: float(diner.traits.get(trait.value, 0.5))
                    for trait in TRAIT_DEFINITIONS if trait != TraitName.COOKING_SKILL},
            pressure_deferrals=diner.pressure_deferrals,
        )
    else:
        schedule, duty_state, remaining_shift = staff_duty_context(
            diner.staff_schedule_code, run.simulation_time,
        )
        job = StaffJobName(diner.job_code)
        definition = STAFF_JOB_DEFINITIONS[job]
        profile = StaffProfile(
            job_code=job, title=definition.title, department=definition.department,
            reports_to=None, schedule_code=StaffScheduleName(diner.staff_schedule_code),
            shift_code=schedule.shift, duty_state=duty_state,
            remaining_shift_seconds=remaining_shift,
            break_start_seconds=schedule.break_start_seconds,
            break_end_seconds=schedule.break_end_seconds,
        )
        state = PersonState(
            id=diner.code, name=diner.name, role="staff", staff_profile=profile,
            age=diner.age, gender=diner.gender,
            conditions=diner.conditions, location_id=diner.location.code,
            known_location_codes=sorted(set(diner.known_location_codes + [diner.location.code])),
            needs={"hunger": float(diner.hunger), "thirst": float(diner.thirst),
                   "fatigue": float(diner.fatigue), "recreation": float(diner.recreation),
                   "danger": float(diner.perceived_danger)},
            pressure_tolerances={key: float(value) for key, value in (
                (PressureName.HUNGER, diner.hunger_tolerance),
                (PressureName.FATIGUE, diner.fatigue_tolerance),
            ) if value is not None},
            pressure_growth_per_hour={key: float(value) for key, value in (
                (PressureName.HUNGER, diner.hunger_growth_per_hour),
                (PressureName.FATIGUE, diner.fatigue_growth_per_hour),
            ) if value is not None},
            traits={trait.value: float(diner.traits.get(trait.value, 0.5))
                    for trait in TRAIT_DEFINITIONS
                    if trait != TraitName.COOKING_SKILL or job == StaffJobName.COOK},
            pressure_deferrals=diner.pressure_deferrals,
        )
    option = DecisionOption(
        id=f"consume:{order.pk}", kind="restaurant_consume_choice",
        target_location_id="restaurant", activity_code=ActivityName.CONSUME_STANDARD_MEAL.value,
        intention_code=IntentionName.OBTAIN_FOOD, setting=SettingName.DINING.value,
        reason="The meal you ordered is ready at your table.",
        label="Eat the prepared meal", estimated_duration_seconds=0,
    )
    phase, active_intention, options, candidate_intentions, predecessor = _phase_options(
        run, diner, [option], {option.id: IntentionName.OBTAIN_FOOD.value},
        owner_id=owner_id, fencing_generation=fencing_generation,
    )
    packet = DecisionPacket(
        request_id=str(uuid4()), contract_id=CONTRACT_ID, contract_version=CONTRACT_VERSION,
        decision_envelope=DecisionEnvelope(
            phase=phase, active_intention=active_intention,
            candidate_ids=[item.id for item in options],
            candidate_intentions=candidate_intentions,
            predecessor_boundary_sequence=predecessor,
        ),
        simulation_time=run.simulation_time, terms=TERMS, person=state,
        meal_service_windows={},
        meal_slot_capacity=effective_cook_slot_capacity(run),
        meal_preparation_seconds=run.meal_preparation_seconds,
        pressure_definitions=pressure_definitions_for_person(diner),
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        intention_definitions={IntentionName.OBTAIN_FOOD:
                               INTENTION_DEFINITIONS[IntentionName.OBTAIN_FOOD]},
        activity_definitions={ActivityName.CONSUME_STANDARD_MEAL:
                              ACTIVITY_DEFINITIONS[ActivityName.CONSUME_STANDARD_MEAL]},
        setting_definitions={SettingName.DINING: SETTING_DEFINITIONS[SettingName.DINING]},
        known_evidence=[], options=options,
    )
    return freeze_choice(run.pk, diner.pk, packet.model_dump(mode="json"),
                         owner_id=owner_id, fencing_generation=fencing_generation)


def freeze_seated_meal_wait_choice(run_id: int, order_id: int, *, owner_id=None,
                                   fencing_generation=None) -> V3ChoiceRequest:
    """Freeze the diner-only continue-or-leave review for a due seated order."""
    from world.scenarios.manifest import run_supports_first_hotel_restaurant_lifecycle

    run = Run.objects.get(pk=run_id)
    order = V3RestaurantOrder.objects.select_related(
        "person", "person__location", "person__v3_room_assignment__room",
        "return_location",
    ).filter(pk=order_id, run=run).first()
    if (order is None or not run_supports_first_hotel_restaurant_lifecycle(run)
            or order.status not in (V3RestaurantOrder.Status.SEATED,
                                    V3RestaurantOrder.Status.PREPARING)
            or order.person.location.code != "restaurant"
            or order.seated_at is None or order.seated_wait_review_at is None
            or order.seated_wait_review_at > run.simulation_time
            or (order.status == V3RestaurantOrder.Status.PREPARING
                and order.preparation_due_at is not None
                and order.preparation_due_at <= run.simulation_time)):
        raise DecisionError("seated_meal_wait_unavailable",
                            "Diner has no due seated meal review")
    diner = order.person
    patience = float(diner.traits.get(TraitName.PATIENCE.value, 0.5))
    target = (diner.v3_room_assignment.room if diner.role == Person.Role.GUEST
              else order.return_location)
    if target is None:
        raise DecisionError("seated_meal_wait_unavailable",
                            "Diner has no saved return location")
    route, travel_seconds = shortest_route(run, diner.location_id, target.pk)
    if route is None:
        raise DecisionError("seated_meal_wait_unavailable",
                            "Diner cannot return to their saved location")
    context = SeatedMealWaitContext(
        order_id=order.pk, seated_at=order.seated_at,
        elapsed_wait_seconds=run.simulation_time - order.seated_at,
        review_due_at=order.seated_wait_review_at, patience=patience,
    )
    common = {
        "order_id": order.pk, "kind": "restaurant_seated_wait_choice",
    }
    options = [
        SeatedMealWaitOption(
            id=f"seated-meal:continue:{order.pk}", **common,
            action="continue_waiting",
            reason=(f"You have waited {context.elapsed_wait_seconds // 60} minutes. "
                    f"Your meal has not arrived yet. Your patience is {patience:.2f}. "
                    f"You can stay for another 15 minutes."),
            label="Continue waiting for the meal",
            estimated_duration_seconds=0,
        ),
        SeatedMealWaitOption(
            id=f"seated-meal:leave:{order.pk}", **common,
            action="leave_without_eating", target_location_id=target.code,
            reason=(f"You have waited {context.elapsed_wait_seconds // 60} minutes. "
                    f"Your meal has not arrived yet. Your patience is {patience:.2f}. "
                    f"Leaving releases your table; "
                    f"your return trip takes {travel_seconds} seconds."),
            label="Leave without eating and return to your saved location",
            estimated_duration_seconds=travel_seconds,
        ),
    ]
    if diner.role == Person.Role.GUEST:
        state = PersonState(
            id=diner.code, name=diner.name, role="guest", age=diner.age,
            gender=diner.gender, conditions=diner.conditions,
            location_id=diner.location.code,
            known_location_codes=sorted(set(diner.known_location_codes + [diner.location.code])),
            personal_room_code=_known_personal_room_code(run, diner),
            needs={"hunger": float(diner.hunger), "thirst": float(diner.thirst),
                   "fatigue": float(diner.fatigue), "recreation": float(diner.recreation),
                   "danger": float(diner.perceived_danger)},
            traits={trait.value: float(diner.traits.get(trait.value, 0.5))
                    for trait in TRAIT_DEFINITIONS if trait != TraitName.COOKING_SKILL},
            pressure_tolerances={PressureName.HUNGER: float(diner.hunger_tolerance)}
            if diner.hunger_tolerance is not None else {},
            pressure_growth_per_hour={PressureName.HUNGER: float(diner.hunger_growth_per_hour)}
            if diner.hunger_growth_per_hour is not None else {},
        )
    else:
        schedule, duty, remaining = staff_duty_context(
            diner.staff_schedule_code, run.simulation_time,
        )
        job = StaffJobName(diner.job_code)
        definition = STAFF_JOB_DEFINITIONS[job]
        profile = StaffProfile(
            job_code=job, title=definition.title, department=definition.department,
            reports_to=None, schedule_code=StaffScheduleName(diner.staff_schedule_code),
            shift_code=schedule.shift, duty_state=duty,
            remaining_shift_seconds=remaining,
            break_start_seconds=schedule.break_start_seconds,
            break_end_seconds=schedule.break_end_seconds,
        )
        state = PersonState(
            id=diner.code, name=diner.name, role="staff", staff_profile=profile,
            age=diner.age, gender=diner.gender, conditions=diner.conditions,
            location_id=diner.location.code,
            known_location_codes=sorted(set(diner.known_location_codes + [diner.location.code])),
            needs={"hunger": float(diner.hunger), "thirst": float(diner.thirst),
                   "fatigue": float(diner.fatigue), "recreation": float(diner.recreation),
                   "danger": float(diner.perceived_danger)},
            traits={trait.value: float(diner.traits.get(trait.value, 0.5))
                    for trait in TRAIT_DEFINITIONS
                    if trait != TraitName.COOKING_SKILL or job == StaffJobName.COOK},
        )
    packet = DecisionPacket(
        request_id=str(uuid4()), contract_id=CONTRACT_ID,
        contract_version=CONTRACT_VERSION,
        decision_envelope=DecisionEnvelope(
            phase=DecisionPhaseName.ACTION, active_intention=IntentionName.OBTAIN_FOOD,
            candidate_ids=[option.id for option in options],
            candidate_intentions={option.id: IntentionName.OBTAIN_FOOD.value
                                  for option in options},
        ),
        simulation_time=run.simulation_time, terms=TERMS, person=state,
        meal_service_windows={},
        meal_slot_capacity=None,
        meal_preparation_seconds=None,
        pressure_definitions=pressure_definitions_for_person(diner),
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        intention_definitions={IntentionName.OBTAIN_FOOD:
                               INTENTION_DEFINITIONS[IntentionName.OBTAIN_FOOD]},
        activity_definitions={ActivityName.ORDER_STANDARD_MEAL:
                              ACTIVITY_DEFINITIONS[ActivityName.ORDER_STANDARD_MEAL]},
        setting_definitions={SettingName.DINING:
                             SETTING_DEFINITIONS[SettingName.DINING]},
        known_evidence=[], seated_meal_wait=context, options=options,
    )
    return freeze_choice(run.pk, diner.pk, packet.model_dump(mode="json"),
                         owner_id=owner_id, fencing_generation=fencing_generation)


def apply_guest_choice(choice_id: int, *, owner_id=None, fencing_generation=None,
                       command_id=None) -> tuple[V3ChoiceRequest, V3RestaurantOrder | None, dict]:
    """Commit one frozen guest action and its durable domain transition."""
    from world.v3.restaurant import (
        accept_table_wait, begin_restaurant_journey, leave_table_decision,
    )
    from world.v3.housekeeping import let_cleaning_finish, request_cleaning_stop

    stale = False
    order = None
    water_journey = None
    with transaction.atomic():
        choice = V3ChoiceRequest.objects.select_related("person", "run").get(pk=choice_id)
        run = Run.objects.select_for_update().get(pk=choice.run_id)
        if owner_id is not None:
            assert_run_lease_locked(run.pk, owner_id, fencing_generation)
        choice = V3ChoiceRequest.objects.select_for_update().get(pk=choice_id)
        if (run.revision != choice.source_revision
                or choice.status != V3ChoiceRequest.Status.ANSWERED):
            choice.status = V3ChoiceRequest.Status.STALE
            choice.save(update_fields=["status"])
            _advance_decision_state(run)
            stale = True
        else:
            packet = DecisionPacket.model_validate(choice.packet)
            option_id = choice.answer["answer"]["option_id"]
            selected = next((option for option in packet.options if option.id == option_id), None)
            if isinstance(selected, IntentionChoiceOption):
                envelope = packet.decision_envelope
                if (envelope is None or envelope.phase != DecisionPhaseName.INTENTION
                        or selected.id not in envelope.candidate_ids):
                    raise DecisionError("invalid_intention_choice", "Answer is not a frozen intention candidate")
                person = Person.objects.select_for_update().get(pk=choice.person_id, run=run)
                if person.intention:
                    raise DecisionError("active_intention_changed", "Person already has an active intention")
                person.intention = selected.intention_code.value
                person.save(update_fields=["intention"])
                _append_intention_selected_event(
                    run, person, selected.intention_code,
                    action_ids=selected.feasible_action_ids,
                    selection_mode="provider", choice_id=choice.pk,
                )
                from world.v3.beliefs import persist_applied_scene_beliefs
                persist_applied_scene_beliefs(choice)
                choice.status = V3ChoiceRequest.Status.APPLIED
                choice.save(update_fields=["status"])
                _advance_decision_state(run)
                run.revision += 1
                run.save(update_fields=["revision"])
                result = {
                    "id": run.pk, "revision": run.revision,
                    "decision_state_version": run.decision_state_version,
                    "simulation_time": run.simulation_time,
                    "applied_choice_id": choice.pk,
                    "selected_intention": person.intention,
                    "intention_event_sequence": WorldEvent.objects.filter(
                        run=run, person=person, kind="v3.intention.selected",
                    ).order_by("-sequence").values_list("sequence", flat=True).first(),
                }
                if command_id is not None:
                    complete_run_command_locked(
                        run, command_id, owner_id, fencing_generation, result,
                    )
                return choice, None, result
            deferred_until = None
            meal_choice = None
            recreation_episode = None
            if (isinstance(selected, DecisionOption)
                    and selected.kind == "recreation_tv"
                    and selected.id == "tv:assigned-room"):
                person = Person.objects.select_for_update().select_related(
                    "location", "v3_room_assignment__room",
                ).get(pk=choice.person_id, run=run)
                from world.scenarios.manifest import run_supports_first_hotel_guest_tv_recreation
                if not run_supports_first_hotel_guest_tv_recreation(run):
                    raise DecisionError("recreation_unavailable", "In-room TV is unavailable in this Run")
                if person.role != Person.Role.GUEST or V3RecreationEpisode.objects.filter(
                        run=run, person=person,
                        status__in=(V3RecreationEpisode.Status.TRAVELLING,
                                    V3RecreationEpisode.Status.WATCHING,
                                    V3RecreationEpisode.Status.READING),
                ).exists():
                    raise DecisionError("recreation_unavailable", "Guest is already engaged in an activity")
                from world.v3.recreation import begin_recreation_episode
                recreation_episode = begin_recreation_episode(run, person, choice, selected.model_dump())
            elif isinstance(selected, SeatedMealWaitOption):
                from world.scenarios.manifest import run_supports_first_hotel_restaurant_lifecycle
                if not run_supports_first_hotel_restaurant_lifecycle(run):
                    raise DecisionError("seated_meal_wait_unavailable",
                                        "Seated meal reconsideration is unavailable in this Run")
                try:
                    order_id = int(selected.order_id)
                except (TypeError, ValueError) as error:
                    raise DecisionError("invalid_guest_choice",
                                        "Seated meal choice has an invalid order") from error
                from world.v3.restaurant import resolve_seated_meal_wait
                order = resolve_seated_meal_wait(
                    order_id, run.simulation_time, action=selected.action,
                    choice_request_id=choice.pk, person_id=choice.person_id,
                )
            elif (isinstance(selected, DecisionOption)
                    and selected.kind == "recreation_reading"
                    and selected.activity_code == ActivityName.READ.value):
                person = Person.objects.select_for_update().select_related(
                    "location", "v3_room_assignment__room",
                ).get(pk=choice.person_id, run=run)
                from world.v3.recreation import begin_recreation_episode
                recreation_episode = begin_recreation_episode(run, person, choice, selected.model_dump())
            elif (isinstance(selected, DecisionOption)
                    and selected.kind in {"local_pressure_action", "travel_to_water"}):
                person = Person.objects.select_for_update().select_related("location").get(
                    pk=choice.person_id, run=run,
                )
                validate_water_choice(run, person, selected)
                from world.v3.water import begin_local_water_drink, begin_water_travel
                if selected.kind == "local_pressure_action":
                    water_journey = begin_local_water_drink(run, person, choice, selected)
                else:
                    if (person.job_code == StaffJobName.RECEPTIONIST.value
                            and person.location.code == "lobby"
                            and selected.target_location_id != person.location.code):
                        from world.v3.checkin import pause_reception_service_before_departure
                        pause_reception_service_before_departure(run, person, run.simulation_time)
                    water_journey = begin_water_travel(run, person, choice, selected)
            elif (isinstance(selected, PressureDeferralOption)
                    and selected.id in {"defer:hunger", "defer:fatigue", "defer:recreation"}):
                person = Person.objects.select_for_update().get(pk=choice.person_id, run=run)
                from world.v3.sleep import sleep_choice_due, sleep_route_available
                pressure = (PressureName.HUNGER if selected.id == "defer:hunger"
                            else PressureName.FATIGUE if selected.id == "defer:fatigue"
                            else PressureName.RECREATION)
                pressure_is_due = ((staff_meal_choice_due(person, run.simulation_time)
                                    if person.role == Person.Role.STAFF else
                                    guest_hunger_choice_due(person, run.simulation_time))
                                   if pressure == PressureName.HUNGER
                                   else sleep_choice_due(person, run.simulation_time)
                                   and sleep_route_available(person))
                if pressure == PressureName.RECREATION:
                    from world.v3.recreation_pressure import effective_recreation
                    deferral = (person.pressure_deferrals or {}).get("recreation", {})
                    if person.role == Person.Role.STAFF:
                        from world.scenarios.manifest import run_supports_first_hotel_staff_recreation
                        from world.v3.staff_recreation import staff_reading_places

                        pressure_is_due = (
                            run_supports_first_hotel_staff_recreation(run)
                            and bool(staff_reading_places(run, person, run.simulation_time))
                        )
                    else:
                        from world.scenarios.manifest import run_supports_first_hotel_guest_tv_recreation

                        pressure_is_due = (
                            run_supports_first_hotel_guest_tv_recreation(run)
                            and effective_recreation(
                                person.recreation, person.recreation_growth_remainder,
                            ) >= Decimal(str(
                                PRESSURE_DEFINITIONS[PressureName.RECREATION].offers_at,
                            ))
                            and (deferral.get("review_at") is None
                                 or deferral["review_at"] <= run.simulation_time)
                        )
                if not pressure_is_due:
                    raise DecisionError("guest_choice_unavailable",
                                        f"Person {pressure.value} is below their threshold")
                state = dict(person.pressure_deferrals or {})
                previous = state.get(pressure.value, {})
                state[pressure.value] = {
                    "review_at": selected.review_at,
                    "repeat_count": int(previous.get("repeat_count", 0)) + 1,
                }
                person.pressure_deferrals = state
                person.save(update_fields=["pressure_deferrals"])
                clear_active_intention(run, person, reason="pressure_deferred",
                                       choice_id=choice.pk)
                deferred_until = selected.review_at
            elif isinstance(selected, MealOpportunityDeclineOption):
                diner = Person.objects.select_for_update().select_related("location").get(
                    pk=choice.person_id, run=run,
                )
                _validate_meal_opportunity(run, diner, selected.service_window)
                from world.v3.events import append_event
                append_event(
                    run, "v3.restaurant.meal_opportunity_passed", at=run.simulation_time,
                    person_id=diner.pk, actors=(diner.code,), location_id=diner.location_id,
                    payload={"service_window": selected.service_window.value,
                             "choice_request_id": choice.pk},
                )
                clear_active_intention(
                    run, diner, reason="meal_opportunity_passed", choice_id=choice.pk,
                )
            elif isinstance(selected, DecisionOption) and selected.id == "meal:standard":
                diner = Person.objects.select_for_update().get(pk=choice.person_id, run=run)
                hunger_due = (
                    staff_meal_choice_due(diner, run.simulation_time)
                    if diner.role == Person.Role.STAFF else
                    diner.hunger_tolerance is not None
                    and effective_hunger(diner.hunger, diner.hunger_growth_remainder)
                    >= diner.hunger_tolerance
                )
                opportunity_in_packet = any(
                    isinstance(option, MealOpportunityDeclineOption)
                    and option.service_window == selected.service_window
                    for option in packet.options
                )
                if (not hunger_due and not opportunity_in_packet):
                    raise DecisionError("meal_choice_unavailable", "Diner hunger or schedule no longer allows a meal")
                if selected.service_window is not None:
                    _validate_meal_opportunity(run, diner, selected.service_window)
                from world.v3.meal_schedule import is_meal_service_open_at
                if ((run.scenario_manifest or {}).get("definition_version") in {"5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"}
                        and not is_meal_service_open_at(run, run.simulation_time)):
                    raise DecisionError("meal_service_closed", "Meal service is currently closed")
                if diner.job_code == StaffJobName.RECEPTIONIST.value:
                    from world.v3.checkin import pause_reception_service_before_departure
                    pause_reception_service_before_departure(run, diner, run.simulation_time)
                meal_choice = "standard"
                order = begin_restaurant_journey(
                    run.pk, choice.person_id, run.simulation_time,
                    patience_seconds=600, meal_choice=meal_choice,
                    choice_request_id=choice.pk,
                )
            elif isinstance(selected, DecisionOption) and selected.id == "meal:wait-for-service":
                diner = Person.objects.select_for_update().get(pk=choice.person_id, run=run)
                hunger_due = (staff_meal_choice_due(diner, run.simulation_time)
                              if diner.role == Person.Role.STAFF else
                              diner.hunger_tolerance is not None
                              and effective_hunger(diner.hunger, diner.hunger_growth_remainder)
                              >= diner.hunger_tolerance)
                from world.v3.meal_schedule import meal_service_wait_deadline
                if (not hunger_due
                        or not _knows_meal_service_schedule(run, diner, run.simulation_time)
                        or meal_service_wait_deadline(run, run.simulation_time) is None):
                    raise DecisionError("meal_service_wait_unavailable", "Meal service wait is no longer eligible")
                if diner.job_code == StaffJobName.RECEPTIONIST.value:
                    from world.v3.checkin import pause_reception_service_before_departure
                    pause_reception_service_before_departure(run, diner, run.simulation_time)
                from world.v3.meal_service_wait import begin_meal_service_wait
                begin_meal_service_wait(run, diner, choice, run.simulation_time)
            elif (isinstance(selected, DecisionOption)
                  and selected.kind == "restaurant_wait_choice"):
                try:
                    order_id = int(selected.id.split(":", maxsplit=1)[1])
                except (IndexError, ValueError) as error:
                    raise DecisionError("invalid_guest_choice", "Wait choice has an invalid order ID") from error
                if not V3RestaurantOrder.objects.filter(
                        pk=order_id, run=run, person_id=choice.person_id,
                        status=V3RestaurantOrder.Status.WAIT_CHOICE,
                ).exists():
                    raise DecisionError("restaurant_wait_unavailable", "Diner no longer has this table choice")
                if selected.id.startswith("wait:"):
                    order = accept_table_wait(
                        order_id, run.simulation_time, patience_seconds=600,
                        choice_request_id=choice.pk,
                    )
                elif selected.id.startswith("continue:"):
                    from world.scenarios.manifest import run_supports_first_hotel_wait_expiry_choice
                    from world.v3.meal_schedule import (
                        is_meal_service_open_at, next_meal_service_close_after,
                    )
                    if (not run_supports_first_hotel_wait_expiry_choice(run)
                            or not is_meal_service_open_at(run, run.simulation_time)):
                        raise DecisionError("restaurant_wait_unavailable",
                                            "Meal service is no longer open for a continued wait")
                    close_at = next_meal_service_close_after(run, run.simulation_time)
                    patience_seconds = min(600, close_at - run.simulation_time)
                    if patience_seconds <= 0:
                        raise DecisionError("restaurant_wait_unavailable",
                                            "Meal service is closing")
                    order = accept_table_wait(
                        order_id, run.simulation_time, patience_seconds=patience_seconds,
                        choice_request_id=choice.pk,
                    )
                elif selected.id.startswith("leave:"):
                    order = leave_table_decision(
                        order_id, run.simulation_time, choice_request_id=choice.pk,
                    )
                else:
                    raise DecisionError("invalid_guest_choice", "Wait choice names an unknown action")
            elif isinstance(selected, HousekeepingCleaningResponseOption):
                from world.v3.recreation import interrupt_recreation_for_housekeeping
                interrupt_recreation_for_housekeeping(run, choice.person_id, choice)
                from world.v3.housekeeping import respond_to_entry_permission
                visit = V3HousekeepingVisit.objects.filter(
                    pk=selected.visit_id, run=run,
                ).first()
                if visit is None:
                    raise DecisionError("housekeeping_cleaning_unavailable",
                                        "Guest has no current housekeeper in their room")
                from world.scenarios.manifest import run_supports_v3_housekeeping_key_entry
                if (not run_supports_v3_housekeeping_key_entry(run)
                        and not V3GuestRoomAssignment.objects.filter(
                            run=run, person_id=choice.person_id,
                            room_id=visit.obligation.room_id,
                        ).exists()):
                    raise DecisionError("housekeeping_cleaning_unavailable",
                                        "Guest has no current cleaner in their assigned room")
                if (visit.status == V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING
                        and selected.action
                        in (HousekeepingCleaningResponseActionName.ALLOW_CLEANING,
                            HousekeepingCleaningResponseActionName.ASK_TO_LEAVE)):
                    visit = respond_to_entry_permission(
                        selected.visit_id, choice.person_id,
                        selected.action.value, run.simulation_time,
                    )
                elif (visit.status == V3HousekeepingVisit.Status.CLEANING
                      and selected.action == HousekeepingCleaningResponseActionName.ASK_TO_LEAVE):
                    visit = request_cleaning_stop(
                        selected.visit_id, choice.person_id, run.simulation_time,
                        choice_request_id=choice.pk,
                    )
                elif (visit.status == V3HousekeepingVisit.Status.CLEANING
                      and selected.action == HousekeepingCleaningResponseActionName.LET_FINISH):
                    visit = let_cleaning_finish(
                        selected.visit_id, choice.person_id, run.simulation_time,
                        choice_request_id=choice.pk,
                    )
                else:
                    raise DecisionError("invalid_guest_choice", "Unknown housekeeping response")
            else:
                raise DecisionError("invalid_guest_choice", "Guest answer does not name an offered action")
            if isinstance(selected, HousekeepingCleaningResponseOption):
                person = Person.objects.select_for_update().get(pk=choice.person_id, run=run)
                clear_active_intention(run, person, reason="room_visit_handled",
                                       choice_id=choice.pk)
            elif isinstance(selected, DecisionOption) and selected.id.startswith("leave:"):
                person = Person.objects.select_for_update().get(pk=choice.person_id, run=run)
                clear_active_intention(run, person, reason="goal_abandoned",
                                       choice_id=choice.pk)
            from world.v3.beliefs import persist_applied_scene_beliefs
            persist_applied_scene_beliefs(choice)
            choice.status = V3ChoiceRequest.Status.APPLIED
            choice.save(update_fields=["status"])
            _advance_decision_state(run)
            run.revision += 1
            run.save(update_fields=["revision"])
            result = {
                "id": run.pk, "revision": run.revision,
                "decision_state_version": run.decision_state_version,
                "simulation_time": run.simulation_time,
                "applied_choice_id": choice.pk,
                "selected_meal": meal_choice,
                "restaurant_order_id": order.pk if order is not None else None,
                "arrival_due_at": order.arrival_due_at if order is not None else None,
                "water_journey_id": water_journey.pk if water_journey is not None else None,
                "water_status": water_journey.status if water_journey is not None else None,
                "water_due_at": ((water_journey.arrival_due_at or water_journey.drink_due_at)
                                 if water_journey is not None else None),
                "recreation_episode_id": (recreation_episode.pk
                                          if recreation_episode is not None else None),
                "recreation_status": (recreation_episode.status
                                      if recreation_episode is not None else None),
                "deferred_until": deferred_until,
            }
            if command_id is not None:
                complete_run_command_locked(
                    run, command_id, owner_id, fencing_generation, result,
                )
    if stale:
        raise DecisionError("stale_guest_choice", "Run or guest changed before choice application")
    return choice, order, result


def apply_ready_meal_choice(choice_id: int, *, owner_id=None, fencing_generation=None,
                            command_id=None) -> tuple[V3ChoiceRequest, V3RestaurantOrder, dict]:
    """Commit the ready-meal choice, starting timed eating for new v3 Runs."""
    stale = False
    with transaction.atomic():
        choice = V3ChoiceRequest.objects.select_related("person", "run").get(pk=choice_id)
        run = Run.objects.select_for_update().get(pk=choice.run_id)
        if owner_id is not None:
            assert_run_lease_locked(run.pk, owner_id, fencing_generation)
        choice = V3ChoiceRequest.objects.select_for_update().get(pk=choice_id)
        if (run.revision != choice.source_revision
                or choice.status != V3ChoiceRequest.Status.ANSWERED):
            choice.status = V3ChoiceRequest.Status.STALE
            choice.save(update_fields=["status"])
            _advance_decision_state(run)
            stale = True
        else:
            packet = DecisionPacket.model_validate(choice.packet)
            option_id = choice.answer["answer"]["option_id"]
            selected = next((option for option in packet.options if option.id == option_id), None)
            order_id = int(option_id.removeprefix("consume:")) if option_id.startswith("consume:") else None
            order = V3RestaurantOrder.objects.select_for_update().filter(
                pk=order_id, run=run, person_id=choice.person_id,
                status=V3RestaurantOrder.Status.READY,
                person__location__code="restaurant",
            ).first()
            if (selected is None or selected.activity_code != ActivityName.CONSUME_STANDARD_MEAL.value
                    or order is None):
                choice.status = V3ChoiceRequest.Status.STALE
                choice.save(update_fields=["status"])
                _advance_decision_state(run)
                stale = True
            else:
                guest = Person.objects.select_for_update().get(pk=choice.person_id, run=run)
                order.consumption_choice_request = choice
                timed_eating = (
                    run.execution_version == Run.ExecutionVersion.V3
                    and run.bootstrap_ruleset not in {"v3.declared_hotel.v1",
                                                      "v3.declared_hotel.v2"}
                    and run.meal_eating_seconds > 0
                )
                if timed_eating:
                    order.status = V3RestaurantOrder.Status.EATING
                    order.eating_due_at = run.simulation_time + run.meal_eating_seconds
                    order.save(update_fields=["status", "consumption_choice_request",
                                              "eating_due_at"])
                    from world.v3.events import append_event

                    append_event(
                        run, "v3.restaurant.eating_started", at=run.simulation_time,
                        person_id=guest.pk, actors=(guest.code,),
                        location_id=guest.location_id,
                        payload={"order_id": order.pk,
                                 "choice_request_id": choice.pk,
                                 "eating_due_at": order.eating_due_at},
                    )
                else:
                    from world.v3.restaurant import apply_completed_meal_effects

                    apply_completed_meal_effects(run, guest)
                    order.status = V3RestaurantOrder.Status.SERVED
                    order.meal_outcome = "consumed"
                    order.table = None
                    if guest.role == Person.Role.STAFF:
                        from world.v3.restaurant import restaurant_return_location
                        target = restaurant_return_location(order)
                        route, travel_seconds = shortest_route(run, guest.location_id, target.pk)
                        if route is None:
                            raise DecisionError("restaurant_unreachable",
                                                "Staff work location is not reachable from the restaurant")
                        order.status = V3RestaurantOrder.Status.RETURNING
                        order.arrival_due_at = run.simulation_time + travel_seconds
                        order.travel_route = route
                    order.save(update_fields=["status", "meal_outcome", "table",
                                              "consumption_choice_request",
                                              "arrival_due_at", "travel_route"])
                    from world.v3.events import append_event
                    from world.scenarios.manifest import run_supports_first_hotel_meal_hydration

                    append_event(
                        run, "v3.restaurant.meal_consumed", at=run.simulation_time,
                        person_id=guest.pk, actors=(guest.code,),
                        location_id=guest.location_id,
                        payload={"order_id": order.pk, "hunger_after": str(guest.hunger),
                                 "choice_request_id": choice.pk,
                                 **({"meal_drink_included": True}
                                    if run_supports_first_hotel_meal_hydration(run) else {})},
                    )
                    clear_active_intention(run, guest, reason="food_eaten",
                                           choice_id=choice.pk)
                    from world.v3.restaurant import allocate_waiters

                    allocate_waiters(run, run.simulation_time)
                from world.v3.beliefs import persist_applied_scene_beliefs
                persist_applied_scene_beliefs(choice)
                choice.status = V3ChoiceRequest.Status.APPLIED
                choice.save(update_fields=["status"])
                _advance_decision_state(run)
                run.revision += 1
                run.save(update_fields=["revision"])
                order_result = (
                    {"eating_order_id": order.pk}
                    if order.status == V3RestaurantOrder.Status.EATING
                    else {"consumed_order_id": order.pk}
                )
                result = {
                    "id": run.pk, "revision": run.revision,
                    "decision_state_version": run.decision_state_version,
                    "simulation_time": run.simulation_time,
                    "applied_choice_id": choice.pk, **order_result,
                    "hunger": str(guest.hunger),
                }
                if command_id is not None:
                    complete_run_command_locked(
                        run, command_id, owner_id, fencing_generation, result,
                    )
    if stale:
        raise DecisionError("stale_ready_meal_choice", "Run or ready meal changed before eating")
    return choice, order, result


def apply_guest_checkin_choice(choice_id: int, *, owner_id=None, fencing_generation=None,
                               command_id=None):
    """Commit an arriving guest's request or chosen reconsideration boundary."""
    from world.models import V3ScheduledGuestArrival
    from world.v3.checkin import request_checkin
    from world.v3.events import append_event

    stale = False
    checkin = None
    with transaction.atomic():
        choice = V3ChoiceRequest.objects.select_related("person", "run").get(pk=choice_id)
        run = Run.objects.select_for_update().get(pk=choice.run_id)
        if owner_id is not None:
            assert_run_lease_locked(run.pk, owner_id, fencing_generation)
        choice = V3ChoiceRequest.objects.select_for_update().get(pk=choice_id)
        if (run.revision != choice.source_revision
                or choice.status != V3ChoiceRequest.Status.ANSWERED):
            choice.status = V3ChoiceRequest.Status.STALE
            choice.save(update_fields=["status"])
            _advance_decision_state(run)
            stale = True
        else:
            packet = DecisionPacket.model_validate(choice.packet)
            selected = next((option for option in packet.options
                             if option.id == choice.answer["answer"]["option_id"]), None)
            if not isinstance(selected, GuestCheckInOption):
                raise DecisionError("invalid_guest_checkin_choice", "Answer does not name a frozen check-in action")
            arrival = V3ScheduledGuestArrival.objects.select_for_update().filter(
                run=run, person=choice.person,
                status=V3ScheduledGuestArrival.Status.ARRIVED,
            ).first()
            if (arrival is None or choice.person.location.code != "lobby"
                    or V3GuestRoomAssignment.objects.filter(person=choice.person).exists()):
                choice.status = V3ChoiceRequest.Status.STALE
                choice.save(update_fields=["status"])
                _advance_decision_state(run)
                stale = True
            else:
                from world.v3.beliefs import persist_applied_scene_beliefs
                if selected.action == "request":
                    checkin = request_checkin(run, choice.person, run.simulation_time)
                    arrival.next_checkin_prompt_at = None
                    arrival.save(update_fields=["next_checkin_prompt_at"])
                elif selected.action == "defer":
                    arrival.next_checkin_prompt_at = selected.review_at
                    arrival.save(update_fields=["next_checkin_prompt_at"])
                    append_event(
                        run, "v3.guest.checkin_deferred", at=run.simulation_time,
                        person_id=choice.person_id, actors=(choice.person.code,),
                        location_id=choice.person.location_id,
                        payload={"review_at": selected.review_at},
                    )
                else:
                    from world.v3.reception_communication import create_meal_schedule_question
                    create_meal_schedule_question(
                        run, choice.person, selected.recipient_person_id, choice,
                    )
                    arrival.next_checkin_prompt_at = None
                    arrival.save(update_fields=["next_checkin_prompt_at"])
                persist_applied_scene_beliefs(choice)
                choice.status = V3ChoiceRequest.Status.APPLIED
                choice.save(update_fields=["status"])
                _advance_decision_state(run)
                run.revision += 1
                run.save(update_fields=["revision"])
                result = {
                    "id": run.pk, "revision": run.revision,
                    "decision_state_version": run.decision_state_version,
                    "simulation_time": run.simulation_time,
                    "applied_choice_id": choice.pk,
                    "checkin_id": checkin.pk if checkin else None,
                    "checkin_status": checkin.status if checkin else None,
                    "review_at": selected.review_at if selected.action == "defer" else None,
                }
                if command_id is not None:
                    complete_run_command_locked(run, command_id, owner_id,
                                                fencing_generation, result)
    if stale:
        raise DecisionError("stale_guest_checkin_choice", "Run or guest changed before check-in choice")
    return choice, checkin, result


def apply_receptionist_checkin_choice(choice_id: int, *, owner_id=None,
                                      fencing_generation=None, command_id=None):
    """Commit one Receptionist's explicit acceptance or resumption of real work."""
    from world.models import V3GuestCheckIn
    from world.v3.checkin import (
        accept_checkin, receptionist_service_commitment,
    )

    stale = False
    checkin = None
    with transaction.atomic():
        choice = V3ChoiceRequest.objects.select_related("person", "run").get(pk=choice_id)
        run = Run.objects.select_for_update().get(pk=choice.run_id)
        if owner_id is not None:
            assert_run_lease_locked(run.pk, owner_id, fencing_generation)
        choice = V3ChoiceRequest.objects.select_for_update().get(pk=choice_id)
        receptionist = Person.objects.select_for_update().select_related("location").get(
            pk=choice.person_id, run=run,
        )
        if (run.revision != choice.source_revision
                or choice.status != V3ChoiceRequest.Status.ANSWERED):
            choice.status = V3ChoiceRequest.Status.STALE
            choice.save(update_fields=["status"])
            _advance_decision_state(run)
            stale = True
        else:
            packet = DecisionPacket.model_validate(choice.packet)
            selected = next((option for option in packet.options
                             if option.id == choice.answer["answer"]["option_id"]), None)
            if (not isinstance(selected, StaffWorkOption)
                    or selected.task_code != StaffWorkName.RECEPTION_SERVICE
                    or not selected.task_id or not selected.task_id.startswith("v3-checkin:")):
                raise DecisionError("invalid_reception_checkin_choice", "Answer does not name a frozen reception task")
            current_commitment = receptionist_service_commitment(
                run, receptionist, run.simulation_time,
            )
            expected_commitment = (StaffWorkCommitmentName.SHIFT_DUTY
                                   if current_commitment
                                   == V3GuestCheckIn.ServiceCommitment.SHIFT_DUTY
                                   else StaffWorkCommitmentName.VOLUNTARY
                                   if current_commitment
                                   == V3GuestCheckIn.ServiceCommitment.VOLUNTARY else None)
            if (selected.action != StaffWorkActionName.DEFER
                    and expected_commitment != selected.commitment):
                choice.status = V3ChoiceRequest.Status.STALE
                choice.save(update_fields=["status"])
                _advance_decision_state(run)
                stale = True
            checkin_id = int(selected.task_id.removeprefix("v3-checkin:"))
            checkin = V3GuestCheckIn.objects.select_for_update().select_related(
                "guest", "receptionist", "reserved_room",
            ).filter(pk=checkin_id, run=run).first()
            if stale:
                pass
            elif checkin is None:
                choice.status = V3ChoiceRequest.Status.STALE
                choice.save(update_fields=["status"])
                _advance_decision_state(run)
                stale = True
            elif selected.action == StaffWorkActionName.DEFER:
                if (checkin.status != V3GuestCheckIn.Status.WAITING
                        or run.simulation_time >= checkin.patience_deadline
                        or V3GuestCheckInDeferral.objects.filter(
                            checkin=checkin, receptionist=receptionist,
                        ).exists()):
                    choice.status = V3ChoiceRequest.Status.STALE
                    choice.save(update_fields=["status"])
                    _advance_decision_state(run)
                    stale = True
                else:
                    V3GuestCheckInDeferral.objects.create(
                        checkin=checkin, receptionist=receptionist,
                        choice=choice, deferred_at=run.simulation_time,
                    )
            elif selected.action in (StaffWorkActionName.ACCEPT, StaffWorkActionName.RESUME):
                try:
                    accept_checkin(
                        run, receptionist, checkin, run.simulation_time,
                        commitment=V3GuestCheckIn.ServiceCommitment(selected.commitment),
                    )
                    from world.v3.staff_recreation import interrupt_staff_recreation_for_work
                    interrupt_staff_recreation_for_work(
                        run, receptionist, choice, task_code=selected.task_code.value,
                        task_id=selected.task_id,
                    )
                except ValueError:
                    choice.status = V3ChoiceRequest.Status.STALE
                    choice.save(update_fields=["status"])
                    _advance_decision_state(run)
                    stale = True
            else:
                raise DecisionError("invalid_reception_checkin_choice", "Unsupported reception task action")
            if not stale:
                from world.v3.beliefs import persist_applied_scene_beliefs
                persist_applied_scene_beliefs(choice)
                choice.status = V3ChoiceRequest.Status.APPLIED
                choice.save(update_fields=["status"])
                _advance_decision_state(run)
                run.revision += 1
                run.save(update_fields=["revision"])
                result = {
                    "id": run.pk, "revision": run.revision,
                    "decision_state_version": run.decision_state_version,
                    "simulation_time": run.simulation_time,
                    "applied_choice_id": choice.pk,
                    "checkin_id": checkin.pk,
                    "checkin_status": checkin.status,
                    "deferred": selected.action == StaffWorkActionName.DEFER,
                    "service_due_at": checkin.service_due_at,
                    "remaining_service_seconds": checkin.remaining_service_seconds,
                }
                if command_id is not None:
                    complete_run_command_locked(run, command_id, owner_id,
                                                fencing_generation, result)
    if stale:
        raise DecisionError("stale_reception_checkin_choice", "Run, request, or Receptionist changed before choice")
    return choice, checkin, result


def _shift_end(schedule_code: str, at: int) -> int:
    second = at % 86_400
    day_start = at - second
    shift = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(schedule_code)].shift
    if shift.value == "day":
        return day_start + 18 * 3600
    return day_start + (6 * 3600 if second < 6 * 3600 else 30 * 3600)


def apply_cook_choice(choice_id: int, *, owner_id=None, fencing_generation=None,
                      command_id=None) -> tuple[V3ChoiceRequest, V3RestaurantOrder, dict]:
    """Revalidate and durably apply the cook's selected seated order."""
    stale = False
    order = None
    result = None
    journey = None
    with transaction.atomic():
        choice = V3ChoiceRequest.objects.select_related("person", "run").get(pk=choice_id)
        run = Run.objects.select_for_update().get(pk=choice.run_id)
        if owner_id is not None:
            assert_run_lease_locked(run.pk, owner_id, fencing_generation)
        choice = V3ChoiceRequest.objects.select_for_update().get(pk=choice_id)
        cook = Person.objects.select_for_update().select_related("location").get(
            pk=choice.person_id, run=run,
        )
        stale = (run.execution_version != Run.ExecutionVersion.V3
                 or run.revision != choice.source_revision
                 or choice.status != V3ChoiceRequest.Status.ANSWERED)
        if stale:
            choice.status = V3ChoiceRequest.Status.STALE
            choice.save(update_fields=["status"])
            _advance_decision_state(run)
        else:
            packet = DecisionPacket.model_validate(choice.packet)
            selected_id = choice.answer["answer"]["option_id"]
            selected = next((option for option in packet.options if option.id == selected_id), None)
            if (not isinstance(selected, StaffWorkOption)
                    or selected.task_code != StaffWorkName.KITCHEN_PREPARATION
                    or selected.action not in (StaffWorkActionName.ACCEPT, StaffWorkActionName.DEFER)
                    or selected.commitment not in (StaffWorkCommitmentName.SHIFT_DUTY,
                                                   StaffWorkCommitmentName.VOLUNTARY)):
                raise DecisionError("invalid_cook_choice", "Cook answer does not name a frozen kitchen task")
            try:
                if not selected.task_id.startswith("v3-order:"):
                    raise ValueError("invalid order prefix")
                order_id = int(selected.task_id.removeprefix("v3-order:"))
            except (TypeError, ValueError) as error:
                raise DecisionError("invalid_cook_choice", "Cook answer has an invalid order identity") from error
            order = V3RestaurantOrder.objects.select_for_update().select_related(
                "run", "person__location",
            ).filter(
                pk=order_id, run=run, status=V3RestaurantOrder.Status.SEATED,
                person__location__code="restaurant",
            ).first()
            if order is None:
                choice.status = V3ChoiceRequest.Status.STALE
                choice.save(update_fields=["status"])
                _advance_decision_state(run)
                stale = True
            elif (cook_work_commitment(run, cook) != selected.commitment
                  or order.pk not in {
                      eligible_order.pk for eligible_order in cook_work_orders(
                          run, cook, selected.commitment,
                      )
                  }):
                choice.status = V3ChoiceRequest.Status.STALE
                choice.save(update_fields=["status"])
                _advance_decision_state(run)
                stale = True
            elif (selected.action == StaffWorkActionName.DEFER
                  and selected.commitment != StaffWorkCommitmentName.VOLUNTARY):
                raise DecisionError("invalid_cook_choice", "Scheduled kitchen work cannot be declined as volunteer work")
            else:
                deferred = selected.action == StaffWorkActionName.DEFER
                if deferred:
                    V3CookWorkDeferral.objects.create(
                        order=order, cook=cook, choice=choice,
                        deferred_at=run.simulation_time,
                    )
                    from world.v3.events import append_event
                    append_event(
                        run, "v3.kitchen.work_deferred", at=run.simulation_time,
                        person_id=cook.pk, actors=(cook.code, order.person.code),
                        location_id=cook.location_id,
                        payload={"order_id": order.pk, "choice_request_id": choice.pk,
                                 "commitment": selected.commitment.value},
                    )
                else:
                    order, journey = accept_kitchen_work(
                        order.pk, cook.pk, run.simulation_time,
                        run.meal_preparation_seconds, choice_request_id=choice.pk,
                        commitment=selected.commitment,
                    )
                    from world.v3.staff_recreation import interrupt_staff_recreation_for_work
                    interrupt_staff_recreation_for_work(
                        run, cook, choice, task_code=selected.task_code.value,
                        task_id=selected.task_id,
                    )
                from world.v3.beliefs import persist_applied_scene_beliefs
                persist_applied_scene_beliefs(choice)
                choice.status = V3ChoiceRequest.Status.APPLIED
                choice.save(update_fields=["status"])
                _advance_decision_state(run)
                run.revision += 1
                run.save(update_fields=["revision"])
                result = {
                    "id": run.pk, "revision": run.revision,
                    "decision_state_version": run.decision_state_version,
                    "simulation_time": run.simulation_time,
                    "applied_choice_id": choice.pk,
                    "prepared_order_id": None if deferred or journey else order.pk,
                    "preparation_due_at": (None if deferred or journey
                                           else order.preparation_due_at),
                    "cook_return_journey_id": journey.pk if journey else None,
                    "cook_return_due_at": journey.arrival_due_at if journey else None,
                    "deferred": deferred,
                    "order_status": order.status,
                }
                if command_id is not None:
                    complete_run_command_locked(
                        run, command_id, owner_id, fencing_generation, result,
                    )
    if stale:
        raise DecisionError("stale_cook_choice", "Run, cook, or diner changed before application")
    return choice, order, result


def apply_housekeeper_choice(choice_id: int, *, owner_id=None, fencing_generation=None,
                             command_id=None):
    """Commit the selected room task and start the housekeeper's routed visit."""
    from world.v3.housekeeping import (
        HousekeepingRuleError, claim_room_obligation, start_room_visit,
    )

    stale = False
    with transaction.atomic():
        choice = V3ChoiceRequest.objects.select_related("person", "run").get(pk=choice_id)
        run = Run.objects.select_for_update().get(pk=choice.run_id)
        if owner_id is not None:
            assert_run_lease_locked(run.pk, owner_id, fencing_generation)
        choice = V3ChoiceRequest.objects.select_for_update().get(pk=choice_id)
        if (run.revision != choice.source_revision
                or choice.status != V3ChoiceRequest.Status.ANSWERED):
            choice.status = V3ChoiceRequest.Status.STALE
            choice.save(update_fields=["status"])
            _advance_decision_state(run)
            stale = True
        else:
            packet = DecisionPacket.model_validate(choice.packet)
            option = next((item for item in packet.options
                           if item.id == choice.answer["answer"]["option_id"]), None)
            if (not isinstance(option, StaffWorkOption)
                    or option.task_code != StaffWorkName.GUEST_ROOM_CLEANING
                    or option.task_id != "v3-category:guest_room_cleaning"):
                raise DecisionError("invalid_housekeeper_choice", "Answer does not name a room-cleaning task")
            try:
                task = claim_room_obligation(run.pk, choice.person_id, run.simulation_time)
            except HousekeepingRuleError:
                choice.status = V3ChoiceRequest.Status.STALE
                choice.save(update_fields=["status"])
                _advance_decision_state(run)
                stale = True
            else:
                task = V3HousekeepingObligation.objects.select_related("room").get(pk=task.pk)
                visit = start_room_visit(task.pk, choice.person_id, run.simulation_time)
                from world.v3.events import append_event

                append_event(
                    run, "v3.housekeeping.work_accepted", at=run.simulation_time,
                    person_id=choice.person_id,
                    actors=(choice.person.code,), location_id=choice.person.location_id,
                    payload={"visit_id": visit.pk, "obligation_id": task.pk,
                             "room_code": task.room.code,
                             "arrived_at": visit.arrived_at,
                             "choice_request_id": choice.pk},
                )
                from world.v3.staff_recreation import interrupt_staff_recreation_for_work
                interrupt_staff_recreation_for_work(
                    run, choice.person, choice, task_code=option.task_code.value,
                    task_id=f"v3-room-obligation:{task.pk}",
                )
                from world.v3.beliefs import persist_applied_scene_beliefs
                persist_applied_scene_beliefs(choice)
                choice.status = V3ChoiceRequest.Status.APPLIED
                choice.save(update_fields=["status"])
                _advance_decision_state(run)
                run.revision += 1
                run.save(update_fields=["revision"])
                result = {"id": run.pk, "revision": run.revision,
                          "decision_state_version": run.decision_state_version,
                          "simulation_time": run.simulation_time,
                          "applied_choice_id": choice.pk, "visit_id": visit.pk,
                          "room_code": task.room.code, "arrived_at": visit.arrived_at}
                if command_id is not None:
                    complete_run_command_locked(run, command_id, owner_id,
                                                fencing_generation, result)
    if stale:
        raise DecisionError("stale_housekeeper_choice", "Run or room demand changed before choice application")
    return choice, visit, result
