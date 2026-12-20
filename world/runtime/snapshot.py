"""Read the authoritative Run rows into the detached SimPy engine snapshot."""

from django.db.models import Q

from world.activity_status import OPEN_ACTIVITY_STATUSES
from world.codex import (
    MealPreparationStatusName, NEED_MODEL_FIELDS, PartyMealEventName,
    StaffWorkOfferStatusName,
)
from world.connection_projections import _connection_state_snapshot
from world.location_projections import _location_state
from world.models import (
    Activity, MealPreparation, MealRequest, PartyMealInvitation, PartyMealPlan,
    ReceptionServiceRequest, RoomVisitRequest, StaffRoomAllocation,
    StaffRoomCoallocationRecipient, StaffRoomCoallocationRequest, StaffRoomOffer,
    StaffRoomTimeShareConsent, StaffRoomTimeShareRequest, StaffTask,
    StaffTaskResponse,
)
from world.run_schedule import run_schedule_for


def build_run_snapshot(run, *, scenario_event_schedule):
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
    scenario_events, restaurant_meal_service_unavailable_at = scenario_event_schedule(run)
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
