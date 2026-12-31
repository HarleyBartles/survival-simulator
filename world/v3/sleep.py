"""Seeded fatigue pressure and person-chosen sleep timing for v3 guests."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from django.db import transaction

from world.v3.seeded_draws import draw_decimal, stable_integer
from world.models import (Person, Run, V3ChoiceRequest, V3GuestRoomAssignment,
                          V3HousekeepingVisit, V3SleepEpisode)
from world.run_runtime_commands import assert_run_lease_locked, complete_run_command_locked


PROFILE_OCCURRENCE = "initial-guest"
FATIGUE_SCALE = 1_000
RATE_SCALE = 100_000
REMAINDER_DENOMINATOR = 360_000
NIGHT_START = 20 * 3600
DAY_START = 6 * 3600
NAP_CAP_SECONDS = 90 * 60
NAP_REVIEW_SECONDS = 2 * 3600
FATIGUE_REVIEW_SECONDS = 3600
INITIAL_WAKE_MIN_SECONDS = 6 * 3600
INITIAL_WAKE_MAX_SECONDS = 8 * 3600
INITIAL_WAKE_STEP_SECONDS = 15 * 60
INITIAL_AWAKE_CAP_SECONDS = 14 * 3600


@dataclass(frozen=True)
class FatigueProfile:
    growth_per_hour: Decimal
    tolerance: Decimal
    recovery_seconds: int


def profile_for(seed: int, person_code: str, *, occurrence: str = PROFILE_OCCURRENCE) -> FatigueProfile:
    """Return stable per-person v1 fatigue assumptions for a new person."""
    growth = draw_decimal(seed, person_code, "fatigue-growth-per-hour", occurrence,
                           Decimal("0.04500"), Decimal("0.05500"), Decimal("0.00001"))
    tolerance = draw_decimal(seed, person_code, "fatigue-tolerance", occurrence,
                              Decimal("0.800"), Decimal("0.950"), Decimal("0.001"))
    # Triangular 5-10 hour distribution, mode 9 hours, with a versioned stable draw.
    u = Decimal(stable_integer(seed, person_code, "sleep-recovery-duration",
                                occurrence, 1_000_000)) / 1_000_000
    hours = (Decimal(5) + (u * 20).sqrt()) if u < Decimal("0.8") else (
        Decimal(10) - ((1 - u) * 5).sqrt()
    )
    recovery_seconds = int((hours * 3600).to_integral_value(rounding=ROUND_HALF_UP))
    return FatigueProfile(growth, tolerance, recovery_seconds)


def initial_guest_fatigue(seed: int, person_code: str, created_at: int,
                          growth_per_hour: Decimal, *,
                          occurrence: str = PROFILE_OCCURRENCE) -> tuple[Decimal, int]:
    """Derive an initial pressure from a seeded wake-clock assumption, not history."""
    wake_steps = ((INITIAL_WAKE_MAX_SECONDS - INITIAL_WAKE_MIN_SECONDS)
                  // INITIAL_WAKE_STEP_SECONDS) + 1
    wake_at = INITIAL_WAKE_MIN_SECONDS + INITIAL_WAKE_STEP_SECONDS * stable_integer(
        seed, person_code, "fatigue-initial-wake-clock", occurrence, wake_steps,
    )
    second_of_day = int(created_at) % 86_400
    awake_seconds = min(max(0, second_of_day - wake_at), INITIAL_AWAKE_CAP_SECONDS)
    return grow_fatigue(Decimal("0"), 0, growth_per_hour, awake_seconds)


def effective_fatigue(fatigue: Decimal, remainder: int) -> Decimal:
    return Decimal(fatigue) + Decimal(int(remainder or 0)) / Decimal(REMAINDER_DENOMINATOR * FATIGUE_SCALE)


def grow_fatigue(fatigue: Decimal, remainder: int, growth_per_hour: Decimal,
                 elapsed_seconds: int) -> tuple[Decimal, int]:
    if elapsed_seconds < 0:
        raise ValueError("fatigue cannot advance across negative time")
    if elapsed_seconds == 0:
        return Decimal(fatigue), int(remainder or 0)
    rate_units = int(Decimal(growth_per_hour) * RATE_SCALE)
    if Decimal(rate_units) / RATE_SCALE != Decimal(growth_per_hour):
        raise ValueError("fatigue growth rate must use the stable five-place scale")
    current_milli = int(Decimal(fatigue) * FATIGUE_SCALE)
    added, next_remainder = divmod(int(remainder or 0) + rate_units * elapsed_seconds,
                                   REMAINDER_DENOMINATOR)
    if current_milli + added >= FATIGUE_SCALE:
        return Decimal("1.000"), 0
    return Decimal(current_milli + added) / FATIGUE_SCALE, next_remainder


def seconds_until_tolerance(fatigue: Decimal, remainder: int, tolerance: Decimal,
                            growth_per_hour: Decimal) -> int | None:
    threshold_milli = int(Decimal(tolerance) * FATIGUE_SCALE)
    current = int(Decimal(fatigue) * FATIGUE_SCALE) * REMAINDER_DENOMINATOR + int(remainder or 0)
    distance = threshold_milli * REMAINDER_DENOMINATOR - current
    if distance <= 0:
        return 0
    rate_units = int(Decimal(growth_per_hour) * RATE_SCALE)
    return (distance + rate_units - 1) // rate_units if rate_units > 0 else None


def sleep_kind_at(simulation_time: int) -> str:
    seconds = simulation_time % 86_400
    return "natural" if seconds >= NIGHT_START or seconds < DAY_START else "nap"


def predicted_wake_at(arrival_at: int, fatigue_at_arrival: Decimal, recovery_seconds: int,
                      kind: str) -> int:
    natural_seconds = int((Decimal(fatigue_at_arrival) * recovery_seconds)
                          .to_integral_value(rounding=ROUND_CEILING))
    if natural_seconds <= 0:
        raise ValueError("sleep requires positive fatigue")
    if kind == "nap":
        natural_seconds = min(natural_seconds, NAP_CAP_SECONDS)
    return arrival_at + natural_seconds


def sleep_choice_due(person, at: int) -> bool:
    if (person.fatigue_growth_per_hour is None or person.fatigue_tolerance is None
            or person.fatigue_recovery_seconds is None):
        return False
    review_at = (person.pressure_deferrals or {}).get("fatigue", {}).get("review_at")
    return (effective_fatigue(person.fatigue, person.fatigue_growth_remainder)
            >= person.fatigue_tolerance and (review_at is None or review_at <= at))


def next_sleep_review(person, at: int) -> int | None:
    if any(getattr(person, field, None) is None for field in
           ("fatigue_growth_per_hour", "fatigue_tolerance", "fatigue_recovery_seconds")):
        return None
    review_at = (person.pressure_deferrals or {}).get("fatigue", {}).get("review_at")
    if review_at is not None and int(review_at) > at:
        return int(review_at)
    if sleep_choice_due(person, at):
        return None
    crossing = seconds_until_tolerance(person.fatigue, person.fatigue_growth_remainder,
                                       person.fatigue_tolerance,
                                       person.fatigue_growth_per_hour)
    return at + crossing if crossing is not None else None


def next_person_fatigue_boundary(person, at: int) -> int | None:
    review_at = next_sleep_review(person, at)
    if person.role != Person.Role.STAFF:
        return review_at
    from world.codex import StaffDutyStateName, staff_duty_context
    _, duty_state, remaining_shift = staff_duty_context(person.staff_schedule_code, at)
    if duty_state == StaffDutyStateName.OFF_SHIFT:
        return review_at
    shift_end = at + remaining_shift
    if review_at is None or review_at <= shift_end:
        return shift_end
    return review_at


def sync_person_fatigue_timers(runtime, run) -> None:
    """Project each profiled person's next threshold or shift boundary into SimPy."""
    active = set(run.v3_sleep_episodes.filter(
        status__in=("travelling", "sleeping"),
    ).values_list("person_id", flat=True))
    timers = {}
    for person in run.people.exclude(fatigue_growth_per_hour__isnull=True).order_by("code"):
        if person.pk in active:
            continue
        due_at = next_person_fatigue_boundary(person, run.simulation_time)
        if due_at is not None and due_at > run.simulation_time:
            timers[person.pk] = due_at
    runtime.replace_person_fatigue_timers(timers)


def sync_sleep_timers(runtime, run) -> None:
    timers = {}
    for episode in run.v3_sleep_episodes.filter(
            status__in=(V3SleepEpisode.Status.TRAVELLING, V3SleepEpisode.Status.SLEEPING)):
        due_at = (episode.arrival_due_at if episode.status == V3SleepEpisode.Status.TRAVELLING
                  else episode.wake_due_at)
        if due_at is None:
            raise ValueError("active sleep episode is missing its durable deadline")
        timers[episode.pk] = due_at
    runtime.replace_sleep_timers(timers)


@transaction.atomic
def apply_sleep_choice(choice_id: int, *, owner_id, generation, command_id=None):
    """Apply one frozen sleep choice and persist its natural wake deadline."""
    initial = V3ChoiceRequest.objects.select_related("run").get(pk=choice_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    assert_run_lease_locked(run.pk, owner_id, generation)
    choice = V3ChoiceRequest.objects.select_for_update().get(pk=choice_id)
    person = Person.objects.select_for_update().get(pk=choice.person_id, run=run)
    if (choice.status != V3ChoiceRequest.Status.ANSWERED
            or choice.source_revision != run.revision):
        raise ValueError("sleep choice is not current and answered")
    option_id = choice.answer["answer"]["option_id"]
    packet_options = choice.packet.get("options", ())
    option = next((item for item in packet_options if item.get("id") == option_id), None)
    destination = sleep_location_for(person)
    if (option is None or option_id not in ("sleep:natural", "sleep:nap")
            or person.fatigue_recovery_seconds is None or destination is None
            or not sleep_route_available(person)):
        raise ValueError("sleep option is no longer feasible")
    if person.fatigue_growth_per_hour is None or person.fatigue_tolerance is None:
        raise ValueError("person has no persisted fatigue profile")
    if V3SleepEpisode.objects.filter(
            person=person,
            status__in=(V3SleepEpisode.Status.TRAVELLING,
                        V3SleepEpisode.Status.SLEEPING),
    ).exists():
        raise ValueError("guest already has an active sleep episode")
    if not sleep_choice_due(person, run.simulation_time):
        raise ValueError("guest fatigue is below the current rest decision boundary")
    from world.v3.routing import shortest_route
    route, travel_seconds = shortest_route(run, person.location_id, destination.pk)
    if route is None:
        raise ValueError("sleep destination is unreachable")
    if person.job_code == "receptionist" and person.location.code == "lobby":
        from world.v3.checkin import pause_reception_service_before_departure
        pause_reception_service_before_departure(run, person, run.simulation_time)
    selected_at = run.simulation_time
    arrival_at = selected_at + travel_seconds
    fatigue_at_arrival_value, fatigue_at_arrival_remainder = grow_fatigue(
        person.fatigue, person.fatigue_growth_remainder,
        person.fatigue_growth_per_hour, travel_seconds,
    )
    kind = "natural" if option_id == "sleep:natural" else "nap"
    fatigue_at_arrival = effective_fatigue(fatigue_at_arrival_value,
                                           fatigue_at_arrival_remainder)
    wake_at = predicted_wake_at(arrival_at, fatigue_at_arrival,
                                person.fatigue_recovery_seconds, kind)
    if option.get("expected_wake_at") != wake_at:
        raise ValueError("sleep forecast no longer matches frozen choice")
    episode = V3SleepEpisode.objects.create(
        run=run, person=person, active_person=person, choice=choice, kind=kind,
        return_location=(person.location if person.role == Person.Role.STAFF else None),
        status=(V3SleepEpisode.Status.TRAVELLING if travel_seconds
                else V3SleepEpisode.Status.SLEEPING),
        selected_at=selected_at,
        arrival_due_at=arrival_at if travel_seconds else None,
        sleep_started_at=None if travel_seconds else selected_at,
        wake_due_at=wake_at, initial_fatigue=person.fatigue,
        recovery_seconds=person.fatigue_recovery_seconds, route=route,
        wake_reason=("nap_cap" if kind == "nap" and
                     wake_at < arrival_at + int(fatigue_at_arrival * person.fatigue_recovery_seconds)
                     else "refreshed"),
        initial_fatigue_remainder=person.fatigue_growth_remainder,
        dnd_was_enabled=(person.v3_room_assignment.do_not_disturb
                         if person.role == Person.Role.GUEST else False),
    )
    from world.v3.events import append_event
    append_event(run, "v3.sleep.chosen", at=selected_at, person_id=person.pk,
                 actors=(person.code,), location_id=person.location_id,
                 payload={"episode_id": episode.pk, "choice_request_id": choice.pk,
                          "kind": kind, "wake_predicted_at": wake_at,
                          "travel_route": route})
    if not travel_seconds:
        person.fatigue_growth_remainder = 0
        person.save(update_fields=["fatigue_growth_remainder"])
        dnd_enabled = False
        if person.role == Person.Role.GUEST:
            assignment = V3GuestRoomAssignment.objects.select_for_update().get(run=run, person=person)
            if not assignment.do_not_disturb:
                assignment.do_not_disturb = True
                assignment.save(update_fields=["do_not_disturb"])
            dnd_enabled = assignment.do_not_disturb
        sleep_event = append_event(
            run, "v3.sleep.started", at=selected_at, person_id=person.pk,
            actors=(person.code,), location_id=person.location_id,
            payload={"episode_id": episode.pk, "wake_predicted_at": wake_at},
        )
        if dnd_enabled:
            from world.v3.housekeeping import exit_key_entry_for_dnd
            for visit_id in V3HousekeepingVisit.objects.filter(
                    run=run, obligation__room_id=person.location_id,
                    status=V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
            ).values_list("pk", flat=True):
                exit_key_entry_for_dnd(
                    visit_id, selected_at,
                    causal_event_sequence=sleep_event.sequence,
                )
    from world.v3.beliefs import persist_applied_scene_beliefs
    persist_applied_scene_beliefs(choice)
    choice.status = V3ChoiceRequest.Status.APPLIED
    choice.save(update_fields=["status"])
    run.revision += 1
    run.decision_state_version += 1
    run.save(update_fields=["revision", "decision_state_version"])
    result = {"id": run.pk, "revision": run.revision,
              "decision_state_version": run.decision_state_version,
              "simulation_time": run.simulation_time,
              "applied_choice_id": choice.pk, "sleep_episode_id": episode.pk,
              "wake_due_at": wake_at, "sleep_kind": kind}
    if command_id is not None:
        complete_run_command_locked(run, command_id, owner_id, generation, result)
    return choice, episode, result


@transaction.atomic
def settle_sleep_boundary(episode_id: int, *, at: int) -> V3SleepEpisode:
    """Commit natural refresh or nap cap at its durable simulation boundary."""
    episode = V3SleepEpisode.objects.select_for_update().select_related("run").get(pk=episode_id)
    run = Run.objects.select_for_update().get(pk=episode.run_id)
    episode = V3SleepEpisode.objects.select_for_update().get(pk=episode_id)
    if (episode.status != V3SleepEpisode.Status.SLEEPING or episode.wake_due_at != at
            or run.simulation_time != at or episode.sleep_started_at is None):
        raise ValueError("sleep settlement must match the active durable boundary")
    person = Person.objects.select_for_update().get(pk=episode.person_id, run=run)
    elapsed = at - episode.sleep_started_at
    initial_fatigue = effective_fatigue(episode.initial_fatigue,
                                        episode.initial_fatigue_remainder)
    person.fatigue = max(Decimal("0.000"),
                         initial_fatigue
                         - Decimal(elapsed) / Decimal(episode.recovery_seconds))
    person.fatigue_growth_remainder = 0
    fields = ["fatigue", "fatigue_growth_remainder"]
    if person.role == Person.Role.STAFF and episode.return_location_id is not None:
        person.location_id = episode.return_location_id
        fields.append("location")
    if (episode.kind == V3SleepEpisode.Kind.NAP and episode.wake_reason == "nap_cap"
            and person.fatigue_tolerance is not None
            and person.fatigue >= person.fatigue_tolerance):
        state = dict(person.pressure_deferrals or {})
        state["fatigue"] = {"review_at": at + NAP_REVIEW_SECONDS, "repeat_count": 0}
        person.pressure_deferrals = state
        fields.append("pressure_deferrals")
    person.save(update_fields=fields)
    assignment = (V3GuestRoomAssignment.objects.select_for_update().filter(
        run=run, person=person,
    ).first() if person.role == Person.Role.GUEST else None)
    if assignment is not None and assignment.do_not_disturb != episode.dnd_was_enabled:
        assignment.do_not_disturb = episode.dnd_was_enabled
        assignment.save(update_fields=["do_not_disturb"])
    episode.status = V3SleepEpisode.Status.COMPLETE
    episode.active_person = None
    episode.wake_at = at
    episode.save(update_fields=["status", "active_person", "wake_at"])
    from world.v3.events import append_event
    append_event(run, "v3.sleep.woke", at=at, person_id=person.pk,
                 actors=(person.code,), location_id=person.location_id,
                 payload={"episode_id": episode.pk, "wake_reason": episode.wake_reason,
                          "remaining_fatigue": str(person.fatigue)})
    from world.v3.choices import clear_active_intention
    clear_active_intention(run, person, reason="rested", choice_id=episode.choice_id)
    return episode


@transaction.atomic
def arrive_for_sleep_boundary(episode_id: int, *, at: int) -> V3SleepEpisode:
    """Finish a routed bedroom journey and start recovery from committed fatigue."""
    episode = V3SleepEpisode.objects.select_for_update().select_related("run").get(pk=episode_id)
    run = Run.objects.select_for_update().get(pk=episode.run_id)
    episode = V3SleepEpisode.objects.select_for_update().get(pk=episode_id)
    person = Person.objects.select_for_update().get(pk=episode.person_id, run=run)
    if (episode.status != V3SleepEpisode.Status.TRAVELLING
            or episode.arrival_due_at != at or run.simulation_time != at):
        raise ValueError("sleep arrival must match its durable boundary")
    if not sleep_route_available(person):
        episode.status = V3SleepEpisode.Status.CANCELLED
        episode.active_person = None
        episode.arrival_due_at = None
        episode.save(update_fields=["status", "active_person", "arrival_due_at"])
        return episode
    destination = sleep_location_for(person)
    if destination is None:
        raise ValueError("sleep destination is no longer available")
    from world.v3.routing import shortest_route
    route, _ = shortest_route(run, person.location_id, destination.pk)
    if route is None or route != episode.route:
        episode.status = V3SleepEpisode.Status.CANCELLED
        episode.active_person = None
        episode.arrival_due_at = None
        episode.save(update_fields=["status", "active_person", "arrival_due_at"])
        return episode
    person.location_id = destination.pk
    person.save(update_fields=["location"])
    if person.role == Person.Role.GUEST:
        assignment = V3GuestRoomAssignment.objects.select_for_update().get(run=run, person=person)
        episode.dnd_was_enabled = assignment.do_not_disturb
        if not assignment.do_not_disturb:
            assignment.do_not_disturb = True
            assignment.save(update_fields=["do_not_disturb"])
    episode.sleep_started_at = at
    episode.arrival_due_at = None
    effective_at_arrival = effective_fatigue(person.fatigue,
                                             person.fatigue_growth_remainder)
    episode.initial_fatigue = person.fatigue
    episode.initial_fatigue_remainder = person.fatigue_growth_remainder
    person.fatigue_growth_remainder = 0
    person.save(update_fields=["fatigue_growth_remainder"])
    episode.wake_due_at = predicted_wake_at(at, effective_at_arrival,
                                            episode.recovery_seconds, episode.kind)
    episode.status = V3SleepEpisode.Status.SLEEPING
    episode.save(update_fields=["sleep_started_at", "arrival_due_at", "initial_fatigue",
                                "initial_fatigue_remainder",
                                "wake_due_at", "status", "dnd_was_enabled"])
    from world.v3.events import append_event
    sleep_event = append_event(
        run, "v3.sleep.started", at=at, person_id=person.pk,
        actors=(person.code,), location_id=person.location_id,
        payload={"episode_id": episode.pk, "wake_predicted_at": episode.wake_due_at},
    )
    if person.role == Person.Role.GUEST:
        from world.v3.housekeeping import exit_key_entry_for_dnd
        for visit_id in V3HousekeepingVisit.objects.filter(
                run=run, obligation__room_id=person.location_id,
                status=V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
        ).values_list("pk", flat=True):
            exit_key_entry_for_dnd(
                visit_id, at, causal_event_sequence=sleep_event.sequence,
            )
    return episode


def sleep_route_available(person) -> bool:
    destination = sleep_location_for(person)
    if destination is None:
        return False
    from world.models import V3HousekeepingVisit
    if person.role == Person.Role.GUEST and V3HousekeepingVisit.objects.filter(
            run_id=person.run_id, obligation__room_id=destination.pk,
            status__in=(V3HousekeepingVisit.Status.CLEANING,
                        V3HousekeepingVisit.Status.EXITING)).exists():
        return False
    from world.v3.routing import shortest_route
    route, _ = shortest_route(person.run, person.location_id, destination.pk)
    return route is not None


def sleep_location_for(person):
    if person.role == Person.Role.GUEST:
        assignment = room_assignment_for(person)
        return assignment.room if assignment is not None and assignment.run_id == person.run_id else None
    if person.role == Person.Role.STAFF:
        from world.codex import StaffDutyStateName, staff_duty_context
        _, duty_state, _ = staff_duty_context(person.staff_schedule_code, person.run.simulation_time)
        if duty_state != StaffDutyStateName.OFF_SHIFT:
            return None
        return person.run.locations.filter(code="staffroom").first()
    return None


def room_assignment_for(person):
    try:
        return person.v3_room_assignment
    except V3GuestRoomAssignment.DoesNotExist:
        return None
