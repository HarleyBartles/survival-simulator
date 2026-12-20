"""Run-wide API projections and their ORM query ownership."""

from collections import Counter

from django.db.models import Count, Prefetch

from world.activity_status import OPEN_ACTIVITY_STATUSES
from world.capacity_study import CAPACITY_STUDY_SCENARIO
from world.codex import (
    MealServiceEventName,
    SECONDS_PER_DAY,
    StaffWorkOfferStatusName,
)
from world.connection_projections import _connection_state_snapshot
from world.api.projections.meal_service import _meal_service_projection
from world.api.projections.pending_decisions import (
    _decision_input_signals as _decision_input_signals,
    _latest_applied_decisions as _latest_applied_decisions,
    _pending_decisions_projection,
)
from world.api.projections.run_people import _run_person_projection
from world.location_projections import _location_state
from world.map_layout import marker_grid_for
from world.models import (
    Activity,
    Boundary,
    Person,
    ReceptionServiceRequest,
    RoomVisitRequest,
    RoomVisitResponse,
    Run,
    StaffTask,
    WorldEvent,
)
from world.run_schedule import run_schedule_for
from world.scenario_manifest import scenario_manifest_payload
from world.staff_work_payloads import _staff_task_payload, _staff_work_offer_payload
from world.time_format import clock_label


def _event_payload(event):
    payload = event.payload
    if event.kind == MealServiceEventName.SEAT_QUEUE_JOINED.value:
        payload = {key: value for key, value in payload.items() if key != "people_ahead"}
    return {
        "sequence": event.sequence,
        "time": event.simulation_time,
        "clock": clock_label(event.simulation_time),
        "kind": event.kind,
        "actors": event.actors,
        "location": event.location.name if event.location else None,
        "causal_event_sequence": event.causal_event_sequence,
        "causal_decision_id": event.causal_decision_id,
        "payload": payload,
    }


def run_list_summaries():
    """Return the bounded, newest-first API summary rows for the run picker."""
    return [
        {
            "id": run.pk,
            "scenario": run.scenario,
            "status": run.status,
            "simulation_time": run.simulation_time,
            "clock": clock_label(run.simulation_time),
            "provider": run.provider,
            "seed": run.seed,
            "meal_slot_capacity": run.meal_slot_capacity,
            "meal_preparation_seconds": run.meal_preparation_seconds,
            "guest_room_cleaning_seconds": run.guest_room_cleaning_seconds,
            "schedule": run.schedule,
            "observation_end_seconds": run.observation_end_seconds,
            "staff_room_offer_response_seconds": run.staff_room_offer_response_seconds,
            "staff_room_count": run.staff_room_count,
            "staff_room_time_sharing_enabled": run.staff_room_time_sharing_enabled,
            "restaurant_table_capacities": list(
                run.restaurant_tables.order_by("code").values_list("seat_capacity", flat=True)
            ),
        }
        for run in Run.objects.order_by("-id")[:50]
    ]


def _run_event_history_page(*, run_id, limit, before_sequence):
    events = WorldEvent.objects.filter(run_id=run_id).select_related("location")
    if before_sequence is not None:
        events = events.filter(sequence__lt=before_sequence)
    page_plus_one = list(events.order_by("-sequence")[:limit + 1])
    has_older = len(page_plus_one) > limit
    page = page_plus_one[:limit]
    page.reverse()
    next_before_sequence = page[0].sequence if page and has_older else None
    return {
        "events": [_event_payload(event) for event in page],
        "has_older": has_older,
        "next_before_sequence": next_before_sequence,
        "limit": limit,
    }


def serialize_run(run):
    run_schedule = run_schedule_for(run)
    people = list(
        run.people.select_related("location", "supervisor")
        .prefetch_related(
            Prefetch(
                "activities",
                queryset=Activity.objects.filter(
                    status__in=OPEN_ACTIVITY_STATUSES
                ).select_related("origin", "target"),
                to_attr="open_activities",
            )
        )
        .order_by("id")
    )
    occupants_by_location = {}
    for person in people:
        occupants_by_location[person.location.code] = (
            occupants_by_location.get(person.location.code, 0) + 1
        )
    locations = list(run.locations.order_by("floor", "y", "x"))
    staff_tasks = list(
        run.staff_tasks.filter(
            status__in=(
                StaffTask.Status.SCHEDULED,
                StaffTask.Status.AVAILABLE,
                StaffTask.Status.OFFERED,
                StaffTask.Status.CLAIMED,
                StaffTask.Status.PAUSED,
            )
        )
        .select_related(
            "target", "meal_service_location", "owner", "offered_by", "offered_to"
        )
        .order_by("available_at", "code")
    )
    owned_tasks = {task.owner_id: task for task in staff_tasks if task.owner_id}
    offers_by_recipient = {}
    for task in staff_tasks:
        if task.status == StaffTask.Status.OFFERED and task.offered_to_id:
            offers_by_recipient.setdefault(task.offered_to_id, []).append(
                _staff_task_payload(task)
            )
    for offer in (
        run.staff_work_offers.filter(
            status=StaffWorkOfferStatusName.PENDING.value,
            expires_at__gt=run.simulation_time,
        )
        .select_related("offered_by", "offered_to")
        .order_by("expires_at", "code")
    ):
        offers_by_recipient.setdefault(offer.offered_to_id, []).append(
            _staff_work_offer_payload(offer)
        )
    room_visits_by_requester = {}
    for visit in (
        run.room_visit_requests.filter(
            status__in=(
                RoomVisitRequest.Status.PENDING,
                RoomVisitRequest.Status.EXPIRED,
            ),
        )
        .select_related("requester", "target", "causal_event")
        .order_by("requested_at", "id")
    ):
        room_visits_by_requester[visit.requester_id] = visit
    room_responses_by_occupant = {}
    for response in (
        RoomVisitResponse.objects.filter(
            request__run=run,
            request__status=RoomVisitRequest.Status.PENDING,
        )
        .select_related("request", "request__target", "request__requester")
        .order_by("request__requested_at", "request_id")
    ):
        room_responses_by_occupant[response.person_id] = response
    latest_boundary = run.boundaries.order_by("-sequence").first()
    pending = []
    decision_input_signals = []
    if latest_boundary and latest_boundary.status != Boundary.Status.APPLIED:
        pending, decision_input_signals = _pending_decisions_projection(latest_boundary)
    events = [
        _event_payload(event)
        for event in run.events.select_related("location").order_by("-sequence")[:150]
    ][::-1]
    meal_service = _meal_service_projection(
        run=run,
        locations=locations,
        occupants_by_location=occupants_by_location,
    )
    reception_counts = {
        row["status"]: row["count"]
        for row in run.reception_service_requests.values("status").annotate(
            count=Count("pk")
        )
    }
    ratio_summary = {}
    if run.scenario == "ratio_staffed_hotel":
        staff_count = sum(person.role == Person.Role.STAFF for person in people)
        guest_people = [person for person in people if person.role == Person.Role.GUEST]
        bedrooms = [
            location for location in locations if location.sleeping_capacity is not None
        ]
        guest_bedrooms = [location for location in bedrooms if location.party_code]
        ratio_summary = {
            "person_count": len(people),
            "staff_count": staff_count,
            "guest_count": len(guest_people),
            "party_count": len(
                {person.party_code for person in guest_people if person.party_code}
            ),
            "guest_room_count": len(guest_bedrooms),
            "total_bedroom_count": len(bedrooms),
            "bedroom_floor_count": max(
                (location.floor for location in bedrooms), default=0
            ),
        }
    capacity_study_summary = {}
    if run.scenario == CAPACITY_STUDY_SCENARIO:
        staff = [person for person in people if person.role == Person.Role.STAFF]
        staff_counts = Counter(
            (person.job_code, person.staff_schedule_code) for person in staff
        )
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
        "id": run.pk,
        "scenario": run.scenario,
        "scenario_manifest": scenario_manifest_payload(run),
        "status": run.status,
        "simulation_time": run.simulation_time,
        "clock": clock_label(run.simulation_time),
        "seed": run.seed,
        "bootstrap_ruleset": run.bootstrap_ruleset,
        "schedule": run_schedule.model_dump(mode="json"),
        "observation_end_seconds": run.observation_end_seconds,
        "staff_room_offer_response_seconds": run.staff_room_offer_response_seconds,
        "staff_room_count": run.staff_room_count,
        "staff_room_time_sharing_enabled": run.staff_room_time_sharing_enabled,
        "staff_rooms_per_staff": (
            run.staff_room_count
            / sum(person.role == Person.Role.STAFF for person in people)
            if run.staff_room_count
            else 0
        ),
        "observation_window_ended": (
            run.observation_end_seconds is not None
            and run.simulation_time >= run.observation_end_seconds
        ),
        "day": run.simulation_time // SECONDS_PER_DAY + 1,
        "revision": run.revision,
        "provider": run.provider,
        "meal_slot_capacity": run.meal_slot_capacity,
        "meal_preparation_seconds": run.meal_preparation_seconds,
        "guest_room_cleaning_seconds": run.guest_room_cleaning_seconds,
        "restaurant_tables": [
            {"code": table.code, "seat_capacity": table.seat_capacity}
            for table in run.restaurant_tables.order_by("seat_capacity", "code")
        ],
        "people": [
            _run_person_projection(
                run=run,
                person=person,
                owned_task=owned_tasks.get(person.pk),
                staff_task_offers=offers_by_recipient.get(person.pk, []),
                room_visit_response=room_responses_by_occupant.get(person.pk),
                room_visit_request=room_visits_by_requester.get(person.pk),
            )
            for person in people
        ],
        "staff_tasks": [_staff_task_payload(task) for task in staff_tasks],
        "locations": [
            _location_state(location)
            | {
                "name": location.name,
                "map_geometry": location.map_geometry,
                "occupant_capacity": location.occupant_capacity,
                "marker_grid": marker_grid_for(
                    location.map_geometry, occupants_by_location.get(location.code, 0)
                ),
            }
            for location in locations
        ],
        "connections": _connection_state_snapshot(run),
        "pending_decisions": pending,
        "decision_input_signals": decision_input_signals,
        "latest_boundary": (
            {
                "sequence": latest_boundary.sequence,
                "status": latest_boundary.status,
                "simulation_time": latest_boundary.simulation_time,
            }
            if latest_boundary
            else None
        ),
        "events": events,
        "meal_service": meal_service,
        "reception_service": {
            "capacity": run.reception_service_capacity,
            "service_seconds": run.reception_service_seconds,
            "requests": {
                status.value: reception_counts.get(status.value, 0)
                for status in ReceptionServiceRequest.Status
            },
            "queued": reception_counts.get(
                ReceptionServiceRequest.Status.QUEUED.value, 0
            ),
            "in_service": reception_counts.get(
                ReceptionServiceRequest.Status.IN_SERVICE.value, 0
            ),
        },
        "counts": {
            "people": len(people),
            "events": run.events.count(),
            "evidence": run.evidence.count(),
            "activities": run.activities.count(),
        },
    }
