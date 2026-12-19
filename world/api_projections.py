"""Read-only Run and person API projections and their ORM query ownership."""

from collections import Counter

from django.db.models import Count, F, Prefetch, Window
from django.db.models.functions import RowNumber
from django.utils import timezone

from world.activity_status import OPEN_ACTIVITY_STATUSES
from world.capacity_study import CAPACITY_STUDY_SCENARIO
from world.codex import (
    ActivityName, ActivityStageName, ActivityWaitReasonName, INTENTION_DEFINITIONS,
    MealPreparationStatusName, MealRequestStatusName, MealServiceEventName,
    NEED_MODEL_FIELDS, SECONDS_PER_DAY, StaffWorkOfferStatusName, TraitName,
    meal_seat_wait_seconds,
)
from world.connection_projections import _connection_state_snapshot
from world.decision_claims import _decision_claim_state
from world.decision_packet_fingerprint import _decision_packet_fingerprint
from world.knowledge_projection import project_understanding
from world.location_projections import _location_state
from world.map_layout import marker_grid_for
from world.models import (
    Activity, Boundary, DecisionRequest, Person, ReceptionServiceRequest, RoomVisitRequest,
    RoomVisitResponse, StaffTask,
)
from world.person_history_payloads import (
    _person_activity_history_payload,
    _person_decision_history_payload, _person_event_history_payload,
    _person_meal_history_payload,
)
from world.run_schedule import run_schedule_for
from world.scenario_manifest import scenario_manifest_payload
from world.service_domains.person_knowledge_reads import (
    _current_evidence_for_people, _knowledge,
)
from world.service_domains.room_visit_projections import (
    _room_visit_occupant_payload, _room_visit_requester_payload,
)
from world.service_domains.staff_profile_projections import (
    _staff_profile_payload, _staff_schedule_projection,
)
from world.staff_work_payloads import _staff_task_payload, _staff_work_offer_payload
from world.time_format import clock_label

PERSON_HISTORY_PREVIEW_LIMIT = 50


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
                       .select_related("target", "meal_service_location", "owner", "offered_by", "offered_to")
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


def serialize_person(run, code, *, bounded_history=False):
    person = run.people.select_related("location", "supervisor").prefetch_related(
        Prefetch(
            "owned_staff_task",
            queryset=StaffTask.objects.select_related(
                "target", "meal_service_location", "owner", "offered_by", "offered_to",
            ),
        ),
    ).filter(code=code).first()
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
    ).select_related("target", "meal_service_location", "owner", "offered_by", "offered_to")
            .order_by("offer_expires_at", "code")]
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
    meal_history = [_person_meal_history_payload(request) for request in recent_meal_requests]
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
