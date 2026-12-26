"""Durable room demand selection for v3 housekeeping."""

from heapq import heappop, heappush

from django.db import transaction

from world.codex import STAFF_SCHEDULE_DEFINITIONS, StaffJobName, StaffScheduleName
from world.models import (
    Person,
    Run,
    V3GuestRoomAssignment,
    V3HousekeepingConsent,
    V3HousekeepingEntryResponse,
    V3HousekeepingObligation,
    V3HousekeepingVisit,
    WorldEvent,
)
from world.scenario_contract import ROOM_VISIT_RESPONSE_WINDOW_SECONDS
from world.v3.events import append_event


class HousekeepingRuleError(ValueError):
    pass


def housekeeper_is_available(schedule_code: str, at: int) -> bool:
    schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(schedule_code)]
    if schedule.job_code != StaffJobName.HOUSEKEEPER:
        return False
    second = at % 86_400
    on_shift = (6 * 3600 <= second < 18 * 3600 if schedule.shift.value == "day"
                else second >= 18 * 3600 or second < 6 * 3600)
    return on_shift and not (schedule.break_start_seconds <= second < schedule.break_end_seconds)


def housekeeper_can_start_work(housekeeper: Person, at: int) -> bool:
    """Require scheduled availability and no active non-interruptible sleep."""
    if not housekeeper_is_available(housekeeper.staff_schedule_code, at):
        return False
    from world.models import V3SleepEpisode

    return not V3SleepEpisode.objects.filter(
        run_id=housekeeper.run_id, person_id=housekeeper.pk,
        status__in=(V3SleepEpisode.Status.TRAVELLING, V3SleepEpisode.Status.SLEEPING),
    ).exists()


def housekeeper_has_active_visit(run: Run, housekeeper: Person) -> bool:
    """Whether this housekeeper already owns a visit that has not ended."""
    return run.v3_housekeeping_visits.filter(
        housekeeper=housekeeper,
        status__in=(V3HousekeepingVisit.Status.TRAVELLING,
                    V3HousekeepingVisit.Status.ACCESS_PENDING,
                    V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
                    V3HousekeepingVisit.Status.CLEANING,
                    V3HousekeepingVisit.Status.EXITING,
                    V3HousekeepingVisit.Status.DND_EXITING),
    ).exists()


def select_room_obligation(run_id: int, housekeeper_id: int, at: int) -> V3HousekeepingObligation:
    """Choose the most overdue reachable room, then nearest, then room code."""
    candidates = eligible_room_obligations(run_id, housekeeper_id, at)
    if not candidates:
        raise HousekeepingRuleError("no due room is reachable by this housekeeper")
    return candidates[0]


def eligible_room_obligations(run_id: int, housekeeper_id: int,
                              at: int) -> list[V3HousekeepingObligation]:
    """Return due reachable rooms, deferring each DND obligation after one recorded visit."""
    run = Run.objects.get(pk=run_id)
    if run.execution_version != Run.ExecutionVersion.V3:
        raise HousekeepingRuleError("housekeeping v3 rules require a v3 Run")
    housekeeper = Person.objects.select_related("location").filter(
        pk=housekeeper_id, run=run, role=Person.Role.STAFF,
        job_code=StaffJobName.HOUSEKEEPER.value,
    ).first()
    if housekeeper is None or not housekeeper_can_start_work(housekeeper, at):
        raise HousekeepingRuleError("an on-duty housekeeper is required")
    if housekeeper_has_active_visit(run, housekeeper):
        return []
    if run.v3_meal_service_waits.filter(
            person=housekeeper,
            status__in=("travelling", "waiting"),
    ).exists():
        return []
    due_candidates = list(V3HousekeepingObligation.objects.filter(
        run=run, status=V3HousekeepingObligation.Status.AVAILABLE,
        due_at__lte=at,
    ).select_related("room").order_by("due_at", "room__code"))
    dnd_room_ids = set(V3GuestRoomAssignment.objects.filter(
        run=run, do_not_disturb=True,
    ).values_list("room_id", flat=True))
    dnd_blocked_obligations = set(V3HousekeepingVisit.objects.filter(
        run=run, status=V3HousekeepingVisit.Status.DND_BLOCKED,
        obligation_id__in=[task.pk for task in due_candidates],
    ).values_list("obligation_id", flat=True))
    from world.scenarios.manifest import run_supports_v3_housekeeping_key_entry
    suppressed_obligations = set()
    if run_supports_v3_housekeeping_key_entry(run):
        suppressed_obligations.update(V3HousekeepingVisit.objects.filter(
            run=run,
            status__in=(V3HousekeepingVisit.Status.REFUSED,
                        V3HousekeepingVisit.Status.EXPIRED,
                        V3HousekeepingVisit.Status.STOPPED),
            obligation_id__in=[task.pk for task in due_candidates],
        ).values_list("obligation_id", flat=True))
    candidates = [
        task for task in due_candidates
        if task.pk not in suppressed_obligations
        and (task.room_id not in dnd_room_ids or task.pk not in dnd_blocked_obligations)
    ]
    if not candidates:
        if due_candidates:
            return []
        raise HousekeepingRuleError("there is no due unoccupied guest room")
    distances = _reachable_distances(run, housekeeper.location_id)
    reachable = [task for task in candidates if task.room_id in distances]
    if not reachable:
        return []
    return sorted(reachable, key=lambda task: (task.due_at, distances[task.room_id], task.room.code))


@transaction.atomic
def claim_room_obligation(run_id: int, housekeeper_id: int, at: int) -> V3HousekeepingObligation:
    """Durably claim the highest-priority room obligation after work selection."""
    run = Run.objects.select_for_update().get(pk=run_id)
    if at < run.simulation_time:
        raise HousekeepingRuleError("claim time cannot precede the Run clock")
    task = select_room_obligation(run.pk, housekeeper_id, at)
    task = V3HousekeepingObligation.objects.select_for_update().get(pk=task.pk)
    if task.status != V3HousekeepingObligation.Status.AVAILABLE:
        raise HousekeepingRuleError("room obligation was claimed by another worker")
    task.status = V3HousekeepingObligation.Status.CLAIMED
    task.owner_id = housekeeper_id
    task.claimed_at = at
    task.save(update_fields=["status", "owner", "claimed_at"])
    return task


@transaction.atomic
def start_room_visit(obligation_id: int, housekeeper_id: int, at: int) -> V3HousekeepingVisit:
    """Persist travel toward a claimed room without entering or notifying occupants."""
    obligation = V3HousekeepingObligation.objects.select_related("run", "room").get(pk=obligation_id)
    run = Run.objects.select_for_update().get(pk=obligation.run_id)
    task = V3HousekeepingObligation.objects.select_for_update().get(pk=obligation_id)
    housekeeper = Person.objects.select_for_update().select_related("location").get(
        pk=housekeeper_id, run=run, role=Person.Role.STAFF,
        job_code=StaffJobName.HOUSEKEEPER.value,
    )
    if (task.status != V3HousekeepingObligation.Status.CLAIMED
            or task.owner_id != housekeeper_id or at < run.simulation_time):
        raise HousekeepingRuleError("room visit requires this housekeeper's current claim")
    if not housekeeper_can_start_work(housekeeper, at):
        raise HousekeepingRuleError(
            "a new room visit requires an available housekeeper outside sleep, off-shift, or break"
        )
    route, travel_seconds = _shortest_route(run, housekeeper.location_id, task.room_id)
    if route is None:
        raise HousekeepingRuleError("the claimed room is no longer reachable")
    return V3HousekeepingVisit.objects.create(
        run=run, obligation=task, housekeeper=housekeeper,
        route=route, started_at=at, arrived_at=at + travel_seconds,
    )


@transaction.atomic
def arrive_at_room(visit_id: int, at: int) -> V3HousekeepingVisit:
    """Recheck DND at arrival, then request private permission from each occupant."""
    visit = V3HousekeepingVisit.objects.select_related("run", "obligation__room").get(pk=visit_id)
    run = Run.objects.select_for_update().get(pk=visit.run_id)
    visit = V3HousekeepingVisit.objects.select_for_update().get(pk=visit_id)
    if visit.status != V3HousekeepingVisit.Status.TRAVELLING or visit.arrived_at != at:
        raise HousekeepingRuleError("housekeeper may arrive only at the committed travel time")
    occupants = list(Person.objects.select_for_update().filter(
        run=run, location_id=visit.obligation.room_id,
    ).order_by("code"))
    sleeping = V3GuestRoomAssignment.objects.filter(
        run=run, room_id=visit.obligation.room_id, person__in=occupants,
        do_not_disturb=True,
    ).exists()
    if sleeping:
        visit.status = V3HousekeepingVisit.Status.DND_BLOCKED
        visit.save(update_fields=["status"])
        _release_obligation(visit.obligation_id)
        append_event(
            run, "v3.housekeeping.dnd_blocked", at=at,
            person_id=visit.housekeeper_id,
            actors=(visit.housekeeper.code,),
            location_id=visit.obligation.room_id,
            payload={"visit_id": visit.pk, "obligation_id": visit.obligation_id,
                     "sign_checked_before_access": True,
                     "knock_attempted": False,
                     "work_outcome": "not_done_dnd"},
        )
        return visit
    if occupants:
        visit.access_deadline_at = at + ROOM_VISIT_RESPONSE_WINDOW_SECONDS
        visit.status = V3HousekeepingVisit.Status.ACCESS_PENDING
        visit.save(update_fields=["access_deadline_at", "status"])
        V3HousekeepingConsent.objects.bulk_create([
            V3HousekeepingConsent(visit=visit, occupant=occupant)
            for occupant in occupants
        ])
        append_event(
            run, "v3.housekeeping.access_requested", at=at,
            person_id=visit.housekeeper_id,
            actors=(visit.housekeeper.code,),
            location_id=visit.obligation.room_id,
            payload={"visit_id": visit.pk, "access_deadline_at": visit.access_deadline_at},
        )
    else:
        _begin_cleaning(visit, at)
        append_event(
            run, "v3.housekeeping.cleaning_started", at=at,
            person_id=visit.housekeeper_id, actors=(visit.housekeeper.code,),
            location_id=visit.obligation.room_id,
            payload={"visit_id": visit.pk, "cleaning_due_at": visit.cleaning_due_at,
                     "occupant_consent_required": False},
        )
    return visit


@transaction.atomic
def respond_to_visit(visit_id: int, occupant_id: int, action: str,
                     at: int) -> V3HousekeepingVisit:
    visit = V3HousekeepingVisit.objects.select_related("run", "obligation").get(pk=visit_id)
    run = Run.objects.select_for_update().get(pk=visit.run_id)
    visit = V3HousekeepingVisit.objects.select_for_update().get(pk=visit_id)
    consent = V3HousekeepingConsent.objects.select_for_update().filter(
        visit=visit, occupant_id=occupant_id,
    ).first()
    if (visit.status != V3HousekeepingVisit.Status.ACCESS_PENDING or consent is None
            or consent.status not in (V3HousekeepingConsent.Status.PENDING,
                                      V3HousekeepingConsent.Status.IGNORED)
            or visit.access_deadline_at is None or at >= visit.access_deadline_at):
        raise HousekeepingRuleError("room consent is no longer answerable")
    if consent.occupant.location_id != visit.obligation.room_id:
        raise HousekeepingRuleError("only a current room occupant may answer its access request")
    if action not in {"allow", "refuse", "ignore"}:
        raise HousekeepingRuleError("room access response must be allow, refuse, or ignore")
    request_event_sequence = WorldEvent.objects.filter(
        run=run, kind="v3.housekeeping.access_requested",
        payload__visit_id=visit.pk,
    ).values_list("sequence", flat=True).first()
    if request_event_sequence is None:
        raise HousekeepingRuleError("room access response has no durable request event")
    consent.status = {
        "allow": V3HousekeepingConsent.Status.ALLOWED,
        "refuse": V3HousekeepingConsent.Status.REFUSED,
        "ignore": V3HousekeepingConsent.Status.IGNORED,
    }[action]
    consent.responded_at = at
    consent.save(update_fields=["status", "responded_at"])
    if action == "refuse":
        visit.status = V3HousekeepingVisit.Status.REFUSED
        visit.save(update_fields=["status"])
        _release_obligation(visit.obligation_id)
    elif not visit.consents.exclude(status=V3HousekeepingConsent.Status.ALLOWED).exists():
        _begin_cleaning(visit, at)
    if action == "refuse":
        append_event(
            run, "v3.housekeeping.access_refused", at=at,
            person_id=visit.housekeeper_id, actors=(visit.housekeeper.code,),
            location_id=visit.obligation.room_id,
            causal_event_sequence=request_event_sequence,
            payload={"visit_id": visit.pk, "outcome": "permission_not_granted"},
        )
    if action == "allow" and visit.status == V3HousekeepingVisit.Status.CLEANING:
        append_event(
            run, "v3.housekeeping.cleaning_started", at=at,
            person_id=visit.housekeeper_id, actors=(visit.housekeeper.code,),
            location_id=visit.obligation.room_id,
            causal_event_sequence=request_event_sequence,
            payload={"visit_id": visit.pk,
                     "cleaning_due_at": visit.cleaning_due_at,
                     "occupant_consent_required": True},
        )
    return visit


@transaction.atomic
def expire_visit_access(visit_id: int, at: int) -> V3HousekeepingVisit:
    visit = V3HousekeepingVisit.objects.select_related("run").get(pk=visit_id)
    run = Run.objects.select_for_update().get(pk=visit.run_id)
    visit = V3HousekeepingVisit.objects.select_for_update().get(pk=visit_id)
    if (visit.status != V3HousekeepingVisit.Status.ACCESS_PENDING
            or visit.access_deadline_at != at):
        raise HousekeepingRuleError("consent expires only at its original deadline")
    occupants = list(Person.objects.select_for_update().filter(
        run=run, location_id=visit.obligation.room_id,
        role=Person.Role.GUEST,
    ).order_by("code"))
    visit.consents.filter(status__in=(V3HousekeepingConsent.Status.PENDING,
                                      V3HousekeepingConsent.Status.IGNORED)).update(
        status=V3HousekeepingConsent.Status.EXPIRED,
    )
    event = append_event(
        run, "v3.housekeeping.access_expired", at=at,
        person_id=visit.housekeeper_id, actors=(visit.housekeeper.code,),
        location_id=visit.obligation.room_id,
        payload={"visit_id": visit.pk, "obligation_id": visit.obligation_id},
    )
    dnd = _room_dnd_enabled(run, visit.obligation.room_id, occupants)
    if dnd:
        visit.status = V3HousekeepingVisit.Status.DND_BLOCKED
        visit.save(update_fields=["status"])
        _release_obligation(visit.obligation_id)
        append_event(
            run, "v3.housekeeping.dnd_blocked", at=at,
            person_id=visit.housekeeper_id, actors=(visit.housekeeper.code,),
            location_id=visit.obligation.room_id,
            causal_event_sequence=event.sequence,
            payload={"visit_id": visit.pk, "obligation_id": visit.obligation_id,
                     "sign_checked_before_access": True,
                     "knock_attempted": True,
                     "work_outcome": "not_done_dnd"},
        )
        return visit

    from world.scenarios.manifest import run_supports_v3_housekeeping_key_entry
    definition7 = run_supports_v3_housekeeping_key_entry(run)
    has_any_answer = visit.consents.filter(
        status=V3HousekeepingConsent.Status.ALLOWED,
    ).exists()
    has_explicit_refusal = visit.consents.filter(
        status=V3HousekeepingConsent.Status.REFUSED,
    ).exists()
    if definition7 and not has_any_answer and not has_explicit_refusal:
        # Total silence permits entry with the work key, but not cleaning.
        housekeeper = Person.objects.select_for_update().get(pk=visit.housekeeper_id)
        housekeeper.location_id = visit.obligation.room_id
        housekeeper.save(update_fields=["location"])
        if occupants:
            visit.status = V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING
            visit.entry_response_deadline_at = at + ROOM_VISIT_RESPONSE_WINDOW_SECONDS
            visit.save(update_fields=["status", "entry_response_deadline_at"])
        if occupants:
            V3HousekeepingEntryResponse.objects.bulk_create([
                V3HousekeepingEntryResponse(visit=visit, occupant=occupant)
                for occupant in occupants
            ])
        key_event = append_event(
            run, "v3.housekeeping.work_key_used", at=at,
            person_id=visit.housekeeper_id, actors=(visit.housekeeper.code,),
            location_id=visit.obligation.room_id,
            causal_event_sequence=event.sequence,
            payload={"visit_id": visit.pk,
                     **({"entry_response_deadline_at": visit.entry_response_deadline_at}
                        if occupants else {})},
        )
        if not occupants:
            _begin_cleaning(visit, at)
            append_event(
                run, "v3.housekeeping.cleaning_started", at=at,
                person_id=visit.housekeeper_id, actors=(visit.housekeeper.code,),
                location_id=visit.obligation.room_id,
                causal_event_sequence=key_event.sequence,
                payload={"visit_id": visit.pk, "cleaning_due_at": visit.cleaning_due_at,
                         "occupant_consent_required": False,
                         "room_empty_at_entry": True},
            )
        return visit

    if definition7 and has_explicit_refusal:
        visit.status = V3HousekeepingVisit.Status.REFUSED
        visit.save(update_fields=["status"])
        _release_obligation(visit.obligation_id)
        append_event(
            run, "v3.housekeeping.access_refused", at=at,
            person_id=visit.housekeeper_id, actors=(visit.housekeeper.code,),
            location_id=visit.obligation.room_id,
            causal_event_sequence=event.sequence,
            payload={"visit_id": visit.pk, "outcome": "permission_not_granted"},
        )
        return visit

    visit.status = V3HousekeepingVisit.Status.EXPIRED
    visit.save(update_fields=["status"])
    _release_obligation(visit.obligation_id)
    return visit


@transaction.atomic
def respond_to_entry_permission(visit_id: int, occupant_id: int, action: str,
                                at: int) -> V3HousekeepingVisit:
    """Apply one guest's private permission decision after work-key entry."""
    initial = V3HousekeepingVisit.objects.select_related("run").get(pk=visit_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    visit = V3HousekeepingVisit.objects.select_for_update().select_related(
        "obligation__room", "housekeeper",
    ).get(pk=visit_id, run=run)
    occupant = Person.objects.select_for_update().get(pk=occupant_id, run=run)
    response = V3HousekeepingEntryResponse.objects.select_for_update().filter(
        visit=visit, occupant=occupant,
    ).first()
    if (at != run.simulation_time
            or visit.status != V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING
            or visit.entry_response_deadline_at is None
            or at >= visit.entry_response_deadline_at
            or response is None or response.status != V3HousekeepingEntryResponse.Status.PENDING
            or occupant.role != Person.Role.GUEST
            or occupant.location_id != visit.obligation.room_id):
        raise HousekeepingRuleError("in-room permission is no longer answerable")
    if action not in {"allow_cleaning", "ask_to_leave"}:
        raise HousekeepingRuleError("in-room permission must allow cleaning or ask the housekeeper to leave")

    _mark_departed_entry_responses(visit)
    if _room_dnd_enabled(run, visit.obligation.room_id):
        _cancel_pending_entry_responses(visit)
        dnd_event = _record_post_entry_dnd(run, visit, at, _dnd_cause_event(run, visit))
        _begin_housekeeper_exit(
            visit, at, dnd=True, causal_event_sequence=dnd_event.sequence,
        )
        return visit
    response.status = (V3HousekeepingEntryResponse.Status.ALLOWED
                       if action == "allow_cleaning"
                       else V3HousekeepingEntryResponse.Status.ASKED_TO_LEAVE)
    response.responded_at = at
    response.save(update_fields=["status", "responded_at"])
    if action == "ask_to_leave":
        _cancel_pending_entry_responses(visit)
        _begin_housekeeper_exit(
            visit, at, dnd=False,
            causal_event_sequence=_work_key_event(visit).sequence,
        )
        return visit

    _mark_departed_entry_responses(visit)
    current_occupant_ids = set(Person.objects.filter(
        run=run, role=Person.Role.GUEST, location_id=visit.obligation.room_id,
    ).values_list("pk", flat=True))
    permitted_ids = set(visit.entry_responses.filter(
        status=V3HousekeepingEntryResponse.Status.ALLOWED,
        occupant_id__in=current_occupant_ids,
    ).values_list("occupant_id", flat=True))
    if current_occupant_ids == permitted_ids:
        _start_consented_cleaning(visit, at, _work_key_event(visit).sequence)
    return visit


@transaction.atomic
def expire_entry_permission(visit_id: int, at: int) -> V3HousekeepingVisit:
    """Settle the in-room response window without treating silence as permission."""
    initial = V3HousekeepingVisit.objects.select_related("run").get(pk=visit_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    visit = V3HousekeepingVisit.objects.select_for_update().select_related(
        "obligation__room", "housekeeper",
    ).get(pk=visit_id, run=run)
    if (visit.status != V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING
            or visit.entry_response_deadline_at != at or at != run.simulation_time):
        raise HousekeepingRuleError("in-room permission expires only at its original deadline")
    _mark_departed_entry_responses(visit)
    occupants = list(Person.objects.select_for_update().filter(
        run=run, role=Person.Role.GUEST, location_id=visit.obligation.room_id,
    ).order_by("code"))
    if _room_dnd_enabled(run, visit.obligation.room_id, occupants):
        _cancel_pending_entry_responses(visit)
        event = _record_post_entry_dnd(run, visit, at, _dnd_cause_event(run, visit))
        _begin_housekeeper_exit(
            visit, at, dnd=True, causal_event_sequence=event.sequence,
        )
        return visit

    pending = visit.entry_responses.filter(
        status=V3HousekeepingEntryResponse.Status.PENDING,
    )
    pending.update(status=V3HousekeepingEntryResponse.Status.EXPIRED)
    current_ids = {person.pk for person in occupants}
    allowed_ids = set(visit.entry_responses.filter(
        status=V3HousekeepingEntryResponse.Status.ALLOWED,
        occupant_id__in=current_ids,
    ).values_list("occupant_id", flat=True))
    if not current_ids or current_ids == allowed_ids:
        _start_consented_cleaning(
            visit, at, _work_key_event(visit).sequence,
            no_occupants=not current_ids,
        )
        return visit

    event = append_event(
        run, "v3.housekeeping.entry_permission_expired", at=at,
        person_id=visit.housekeeper_id, actors=(visit.housekeeper.code,),
        location_id=visit.obligation.room_id,
        causal_event_sequence=_work_key_event(visit).sequence,
        payload={"visit_id": visit.pk, "outcome": "permission_not_granted"},
    )
    _cancel_pending_entry_responses(visit)
    _begin_housekeeper_exit(visit, at, dnd=False, causal_event_sequence=event.sequence)
    return visit


@transaction.atomic
def exit_key_entry_for_dnd(visit_id: int, at: int, *, causal_event_sequence: int) -> None:
    """Send a housekeeper out when a guest enables DND before cleaning permission."""
    initial = V3HousekeepingVisit.objects.select_related("run").get(pk=visit_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    visit = V3HousekeepingVisit.objects.select_for_update().select_related(
        "obligation__room", "housekeeper",
    ).get(pk=visit_id, run=run)
    if visit.status != V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING:
        return
    if not _room_dnd_enabled(run, visit.obligation.room_id):
        return
    _mark_departed_entry_responses(visit)
    _cancel_pending_entry_responses(visit)
    event = _record_post_entry_dnd(run, visit, at, causal_event_sequence)
    _begin_housekeeper_exit(
        visit, at, dnd=True, causal_event_sequence=event.sequence,
    )


def _start_consented_cleaning(visit: V3HousekeepingVisit, at: int,
                              causal_event_sequence: int, *, no_occupants: bool = False) -> None:
    _begin_cleaning(visit, at)
    append_event(
        visit.run, "v3.housekeeping.cleaning_started", at=at,
        person_id=visit.housekeeper_id, actors=(visit.housekeeper.code,),
        location_id=visit.obligation.room_id,
        causal_event_sequence=causal_event_sequence,
        payload={"visit_id": visit.pk, "cleaning_due_at": visit.cleaning_due_at,
                 "occupant_consent_required": not no_occupants,
                 "room_empty_at_start": no_occupants},
    )


def _begin_housekeeper_exit(visit: V3HousekeepingVisit, at: int, *, dnd: bool,
                            causal_event_sequence: int) -> None:
    route, travel_seconds = _shortest_route(
        visit.run, visit.obligation.room_id, visit.run.locations.get(code="lobby").pk,
    )
    if route is None or travel_seconds <= 0:
        raise HousekeepingRuleError("the cleaner cannot safely exit the guest room")
    visit.status = (V3HousekeepingVisit.Status.DND_EXITING if dnd
                    else V3HousekeepingVisit.Status.EXITING)
    visit.entry_response_deadline_at = None
    visit.exit_due_at = at + travel_seconds
    visit.save(update_fields=["status", "entry_response_deadline_at", "exit_due_at"])
    append_event(
        visit.run, ("v3.housekeeping.dnd_exit_requested" if dnd
                    else "v3.housekeeping.permission_exit_requested"),
        at=at, person_id=visit.housekeeper_id, actors=(visit.housekeeper.code,),
        location_id=visit.obligation.room_id,
        causal_event_sequence=causal_event_sequence,
        payload={"visit_id": visit.pk, "exit_due_at": visit.exit_due_at},
    )


def _room_dnd_enabled(run: Run, room_id: int, occupants=None) -> bool:
    assignments = V3GuestRoomAssignment.objects.filter(
        run=run, room_id=room_id, do_not_disturb=True,
    )
    if occupants is None:
        assignments = assignments.filter(person__location_id=room_id)
    else:
        occupant_ids = [person.pk for person in occupants]
        if not occupant_ids:
            return False
        assignments = assignments.filter(person_id__in=occupant_ids)
    return assignments.exists()


def _cancel_pending_entry_responses(visit: V3HousekeepingVisit) -> None:
    visit.entry_responses.filter(
        status=V3HousekeepingEntryResponse.Status.PENDING,
    ).update(status=V3HousekeepingEntryResponse.Status.CANCELLED)


def _mark_departed_entry_responses(visit: V3HousekeepingVisit) -> None:
    visit.entry_responses.filter(
        status=V3HousekeepingEntryResponse.Status.PENDING,
    ).exclude(occupant__location_id=visit.obligation.room_id).update(
        status=V3HousekeepingEntryResponse.Status.DEPARTED,
    )


def _work_key_event(visit: V3HousekeepingVisit) -> WorldEvent:
    event = visit.run.events.filter(
        kind="v3.housekeeping.work_key_used", payload__visit_id=visit.pk,
    ).order_by("sequence").first()
    if event is None:
        raise HousekeepingRuleError("in-room permission has no durable work-key event")
    return event


def _dnd_cause_event(run: Run, visit: V3HousekeepingVisit) -> int:
    event = run.events.filter(
        kind="v3.sleep.started", person__location_id=visit.obligation.room_id,
    ).order_by("-sequence").first()
    return event.sequence if event is not None else _work_key_event(visit).sequence


def _record_post_entry_dnd(run: Run, visit: V3HousekeepingVisit, at: int,
                           causal_event_sequence: int) -> WorldEvent:
    return append_event(
        run, "v3.housekeeping.dnd_enabled_after_entry", at=at,
        person_id=visit.housekeeper_id, actors=(visit.housekeeper.code,),
        location_id=visit.obligation.room_id,
        causal_event_sequence=causal_event_sequence,
        payload={"visit_id": visit.pk, "outcome": "cleaning_not_started"},
    )


@transaction.atomic
def complete_cleaning(visit_id: int, at: int) -> V3HousekeepingVisit:
    visit = V3HousekeepingVisit.objects.select_related("run").get(pk=visit_id)
    run = Run.objects.select_for_update().get(pk=visit.run_id)
    visit = V3HousekeepingVisit.objects.select_for_update().get(pk=visit_id)
    if (visit.status != V3HousekeepingVisit.Status.CLEANING
            or visit.cleaning_due_at != at):
        raise HousekeepingRuleError("cleaning completes only at its original due time")
    visit.status = V3HousekeepingVisit.Status.COMPLETED
    visit.completed_at = at
    visit.save(update_fields=["status", "completed_at"])
    task = V3HousekeepingObligation.objects.select_for_update().get(pk=visit.obligation_id)
    task.status = V3HousekeepingObligation.Status.COMPLETED
    task.completed_at = at
    task.owner = visit.housekeeper
    task.save(update_fields=["status", "completed_at", "owner"])
    continue_event = run.events.filter(
        kind="v3.housekeeping.guest_allowed_cleaning_to_continue",
        payload__visit_id=visit.pk,
    ).order_by("sequence").first()
    cleaning_started = run.events.filter(
        kind="v3.housekeeping.cleaning_started", payload__visit_id=visit.pk,
    ).order_by("sequence").first()
    if cleaning_started is None:
        raise HousekeepingRuleError("cleaning completion has no durable start event")
    causal_event = continue_event or cleaning_started
    append_event(
        run, "v3.housekeeping.cleaning_completed", at=at,
        person_id=visit.housekeeper_id, actors=(visit.housekeeper.code,),
        location_id=visit.obligation.room_id,
        payload={"visit_id": visit.pk, "obligation_id": task.pk,
                 "room_code": task.room.code,
                 **({"choice_request_id": continue_event.payload.get("choice_request_id")}
                    if continue_event is not None else {})},
        causal_event_sequence=causal_event.sequence,
    )
    return visit


@transaction.atomic
def active_cleaning_visit_for_occupant(run: Run, occupant: Person) -> V3HousekeepingVisit | None:
    """Find the active visit visible to a guest physically back in their room."""
    if occupant.role != Person.Role.GUEST or occupant.location_id is None:
        return None
    visit = V3HousekeepingVisit.objects.select_related(
        "obligation__room", "housekeeper",
    ).filter(
        run=run, status=V3HousekeepingVisit.Status.CLEANING,
        obligation__room_id=occupant.location_id,
        housekeeper__location_id=occupant.location_id,
    ).order_by("cleaning_started_at", "pk").first()
    if visit is not None:
        from world.scenarios.manifest import run_supports_v3_housekeeping_key_entry
        if (not run_supports_v3_housekeeping_key_entry(run)
                and not V3GuestRoomAssignment.objects.filter(
                    run=run, person=occupant, room_id=occupant.location_id,
                ).exists()):
            return None
    if visit is not None and run.events.filter(
            person=occupant, kind="v3.housekeeping.guest_allowed_cleaning_to_continue",
            payload__visit_id=visit.pk,
    ).exists():
        return None
    return visit


@transaction.atomic
def active_housekeeping_visit_for_occupant(run: Run,
                                           occupant: Person) -> V3HousekeepingVisit | None:
    """Find a key-entry permission or active-cleaning decision for this guest."""
    if occupant.role != Person.Role.GUEST or occupant.location_id is None:
        return None
    visit = V3HousekeepingVisit.objects.select_related(
        "obligation__room", "housekeeper",
    ).filter(
        run=run,
        status__in=(V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
                    V3HousekeepingVisit.Status.CLEANING),
        obligation__room_id=occupant.location_id,
        housekeeper__location_id=occupant.location_id,
    ).order_by("started_at", "pk").first()
    if visit is None:
        return None
    if visit.status == V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING:
        if visit.entry_responses.filter(
                occupant=occupant,
                status=V3HousekeepingEntryResponse.Status.PENDING,
        ).exists():
            return visit
        return None
    from world.scenarios.manifest import run_supports_v3_housekeeping_key_entry
    if (not run_supports_v3_housekeeping_key_entry(run)
            and not V3GuestRoomAssignment.objects.filter(
                run=run, person=occupant, room_id=occupant.location_id,
            ).exists()):
        return None
    if run.events.filter(
            person=occupant, kind="v3.housekeeping.guest_allowed_cleaning_to_continue",
            payload__visit_id=visit.pk,
    ).exists():
        return None
    return visit


@transaction.atomic
def request_cleaning_stop(visit_id: int, occupant_id: int, at: int,
                          *, choice_request_id: int | None = None) -> V3HousekeepingVisit:
    """Honor an occupant's stop request, then time the cleaner's actual exit."""
    initial = V3HousekeepingVisit.objects.select_related("run").get(pk=visit_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    visit = V3HousekeepingVisit.objects.select_for_update().select_related(
        "obligation__room", "housekeeper",
    ).get(pk=visit_id, run=run)
    occupant = Person.objects.select_for_update().get(pk=occupant_id, run=run)
    if (at != run.simulation_time
            or visit.status != V3HousekeepingVisit.Status.CLEANING
            or occupant.role != Person.Role.GUEST
            or occupant.location_id != visit.obligation.room_id
            or visit.housekeeper.location_id != visit.obligation.room_id):
        raise HousekeepingRuleError("only a current room occupant can stop active cleaning")
    route, travel_seconds = _shortest_route(
        run, visit.housekeeper.location_id, run.locations.get(code="lobby").pk,
    )
    if route is None or travel_seconds <= 0:
        raise HousekeepingRuleError("the cleaner cannot safely exit the guest room")
    cleaning_started = run.events.filter(
        kind="v3.housekeeping.cleaning_started", payload__visit_id=visit.pk,
    ).order_by("sequence").first()
    if cleaning_started is None:
        raise HousekeepingRuleError("cleaner stop has no durable cleaning start event")
    visit.status = V3HousekeepingVisit.Status.EXITING
    visit.exit_due_at = at + travel_seconds
    visit.save(update_fields=["status", "exit_due_at"])
    append_event(
        run, "v3.housekeeping.cleaner_stop_requested", at=at,
        person_id=occupant.pk,
        actors=(occupant.code, visit.housekeeper.code),
        location_id=visit.obligation.room_id,
        payload={"visit_id": visit.pk, "exit_route": route,
                 "exit_due_at": visit.exit_due_at,
                 **({"choice_request_id": choice_request_id}
                    if choice_request_id is not None else {})},
        causal_event_sequence=cleaning_started.sequence,
    )
    return visit


@transaction.atomic
def let_cleaning_finish(visit_id: int, occupant_id: int, at: int,
                        *, choice_request_id: int) -> V3HousekeepingVisit:
    """Record the occupant's choice to let the current cleaning continue."""
    initial = V3HousekeepingVisit.objects.select_related("run").get(pk=visit_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    visit = V3HousekeepingVisit.objects.select_for_update().select_related(
        "obligation__room", "housekeeper",
    ).get(pk=visit_id, run=run)
    occupant = Person.objects.select_for_update().get(pk=occupant_id, run=run)
    if (at != run.simulation_time
            or visit.status != V3HousekeepingVisit.Status.CLEANING
            or occupant.role != Person.Role.GUEST
            or occupant.location_id != visit.obligation.room_id
            or visit.housekeeper.location_id != visit.obligation.room_id):
        raise HousekeepingRuleError("only the current room occupant can answer active cleaning")
    cleaning_started = run.events.filter(
        kind="v3.housekeeping.cleaning_started", payload__visit_id=visit.pk,
    ).order_by("sequence").first()
    if cleaning_started is None:
        raise HousekeepingRuleError("cleaning response has no durable start event")
    append_event(
        run, "v3.housekeeping.guest_allowed_cleaning_to_continue", at=at,
        person_id=occupant.pk, actors=(occupant.code, visit.housekeeper.code),
        location_id=visit.obligation.room_id,
        payload={"visit_id": visit.pk, "housekeeper_code": visit.housekeeper.code,
                 "choice_request_id": choice_request_id},
        causal_event_sequence=cleaning_started.sequence,
    )
    return visit


@transaction.atomic
def finish_housekeeper_exit(visit_id: int, at: int) -> V3HousekeepingVisit:
    """Move the cleaner out before releasing an interrupted room obligation."""
    initial = V3HousekeepingVisit.objects.select_related("run").get(pk=visit_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    visit = V3HousekeepingVisit.objects.select_for_update().select_related(
        "obligation__room", "housekeeper",
    ).get(pk=visit_id, run=run)
    if (visit.status not in (V3HousekeepingVisit.Status.EXITING,
                             V3HousekeepingVisit.Status.DND_EXITING)
            or visit.exit_due_at != at):
        raise HousekeepingRuleError("cleaner exits only at the requested due time")
    dnd_exit = visit.status == V3HousekeepingVisit.Status.DND_EXITING
    lobby = run.locations.get(code="lobby")
    housekeeper = Person.objects.select_for_update().get(pk=visit.housekeeper_id, run=run)
    housekeeper.location = lobby
    housekeeper.save(update_fields=["location"])
    visit.status = (V3HousekeepingVisit.Status.DND_BLOCKED if dnd_exit
                    else V3HousekeepingVisit.Status.STOPPED)
    visit.exit_due_at = None
    visit.save(update_fields=["status", "exit_due_at"])
    _release_obligation(visit.obligation_id)
    stop_event = run.events.filter(
        kind="v3.housekeeping.cleaner_stop_requested", payload__visit_id=visit.pk,
    ).order_by("-sequence").first()
    exit_event = stop_event or run.events.filter(
        kind__in=("v3.housekeeping.permission_exit_requested",
                  "v3.housekeeping.dnd_exit_requested"),
        payload__visit_id=visit.pk,
    ).order_by("-sequence").first()
    if exit_event is None:
        raise HousekeepingRuleError("cleaner exit has no durable exit request")
    append_event(
        run, ("v3.housekeeping.dnd_exit_completed" if dnd_exit
              else "v3.housekeeping.cleaner_exited_after_stop" if stop_event is not None
              else "v3.housekeeping.permission_exit_completed"), at=at,
        person_id=housekeeper.pk,
        actors=(housekeeper.code,), location_id=lobby.pk,
        payload={"visit_id": visit.pk, "obligation_id": visit.obligation_id,
                 "room_available": True,
                 **({"choice_request_id": stop_event.payload.get("choice_request_id")}
                    if stop_event is not None else {})},
        causal_event_sequence=exit_event.sequence,
    )
    return visit


def _begin_cleaning(visit: V3HousekeepingVisit, at: int) -> None:
    duration = visit.run.v3_configuration["effective_settings"]["room_cleaning_seconds"]
    housekeeper = Person.objects.select_for_update().get(pk=visit.housekeeper_id)
    housekeeper.location_id = visit.obligation.room_id
    housekeeper.save(update_fields=["location"])
    visit.status = V3HousekeepingVisit.Status.CLEANING
    visit.cleaning_started_at = at
    visit.cleaning_due_at = at + duration
    visit.entry_response_deadline_at = None
    visit.save(update_fields=["status", "cleaning_started_at", "cleaning_due_at",
                              "entry_response_deadline_at"])
    V3HousekeepingObligation.objects.filter(pk=visit.obligation_id).update(
        status=V3HousekeepingObligation.Status.CLEANING,
    )


def _release_obligation(obligation_id: int) -> None:
    V3HousekeepingObligation.objects.filter(pk=obligation_id).update(
        status=V3HousekeepingObligation.Status.AVAILABLE, owner=None,
    )


def _shortest_route(run: Run, origin_id: int, target_id: int):
    graph = {}
    for first, second, seconds in run.connections.filter(is_locked=False).values_list(
            "origin_id", "destination_id", "travel_seconds"):
        graph.setdefault(first, []).append((second, seconds))
    frontier = [(0, (origin_id,), origin_id)]
    best = {origin_id: (0, (origin_id,))}
    while frontier:
        distance, path, location_id = heappop(frontier)
        if best.get(location_id) != (distance, path):
            continue
        if location_id == target_id:
            codes = list(run.locations.filter(pk__in=path).in_bulk().values())
            by_id = {location.pk: location.code for location in codes}
            return [by_id[item] for item in path], distance
        for destination, seconds in graph.get(location_id, ()):
            candidate = (distance + seconds, path + (destination,))
            if candidate < best.get(destination, (float("inf"), ())):
                best[destination] = candidate
                heappush(frontier, (candidate[0], candidate[1], destination))
    return None, None


def sync_housekeeping_timers(runtime, run: Run) -> None:
    """Project active durable visit phases into the one Run environment."""
    if run.execution_version != Run.ExecutionVersion.V3:
        raise HousekeepingRuleError("housekeeping timers require a v3 Run")
    visits = run.v3_housekeeping_visits.filter(status__in=(
        V3HousekeepingVisit.Status.TRAVELLING,
        V3HousekeepingVisit.Status.ACCESS_PENDING,
        V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
        V3HousekeepingVisit.Status.CLEANING,
        V3HousekeepingVisit.Status.EXITING,
        V3HousekeepingVisit.Status.DND_EXITING,
    ))
    for visit in visits:
        if visit.status == V3HousekeepingVisit.Status.TRAVELLING:
            phase, due_at = "arrive", visit.arrived_at
        elif visit.status == V3HousekeepingVisit.Status.ACCESS_PENDING:
            phase, due_at = "expire_access", visit.access_deadline_at
        elif visit.status == V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING:
            phase, due_at = "expire_entry_permission", visit.entry_response_deadline_at
        elif visit.status in (V3HousekeepingVisit.Status.EXITING,
                              V3HousekeepingVisit.Status.DND_EXITING):
            phase, due_at = "exit_room", visit.exit_due_at
        else:
            phase, due_at = "complete_cleaning", visit.cleaning_due_at
        if due_at is None:
            raise HousekeepingRuleError("active visit is missing its durable due time")
        runtime.schedule_housekeeping(visit.pk, phase, due_at)


def _reachable_distances(run: Run, origin_id: int) -> dict[int, int]:
    graph = {}
    for start_id, end_id, seconds in run.connections.filter(is_locked=False).values_list(
            "origin_id", "destination_id", "travel_seconds"):
        graph.setdefault(start_id, []).append((end_id, seconds))
    distances = {origin_id: 0}
    frontier = [(0, origin_id)]
    while frontier:
        distance, location_id = heappop(frontier)
        if distance != distances[location_id]:
            continue
        for destination_id, seconds in graph.get(location_id, ()):
            candidate = distance + seconds
            if candidate < distances.get(destination_id, float("inf")):
                distances[destination_id] = candidate
                heappush(frontier, (candidate, destination_id))
    return distances
