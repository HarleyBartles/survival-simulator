"""Run-wide API projections and their ORM query ownership."""

from django.db.models import Prefetch

from world.activity_status import OPEN_ACTIVITY_STATUSES
from world.history.event_history import public_event_payloads, public_run_events
from world.codex import (
    SECONDS_PER_DAY,
)
from world.connection_projections import _connection_state_snapshot
from world.runs.meal_service import _meal_service_projection
from world.runs.pending_decisions import (
    _decision_input_signals as _decision_input_signals,
    _latest_applied_decisions as _latest_applied_decisions,
    _pending_decisions_projection,
)
from world.runs.people_projection import _run_person_projection
from world.location_projections import _location_state
from world.map_layout import marker_grid_for
from world.models import (
    Activity,
    Boundary,
    Person,
    Run,
    StaffTask,
)
from world.housekeeping.visit_projections import room_visit_projections_for_run
from world.reception.projections import reception_service_projection
from world.run_schedule import run_schedule_for
from world.scenarios.manifest import scenario_manifest_payload
from world.scenarios.projections import scenario_run_summary
from world.staff_work.projections import (
    _staff_task_payload,
    staff_work_offers_by_recipient,
)
from world.time_format import clock_label




def run_list_summaries(*, limit=50, before_id=None, status=None,
                       execution_version=None, provider=None, scenario_prefix=None):
    """Return one bounded, newest-first page of Run summaries."""
    runs = Run.objects.order_by("-id")
    if before_id is not None:
        runs = runs.filter(pk__lt=before_id)
    if status is not None:
        runs = runs.filter(status=status)
    if execution_version is not None:
        runs = runs.filter(execution_version=execution_version)
    if provider is not None:
        runs = runs.filter(provider=provider)
    if scenario_prefix is not None:
        runs = runs.filter(scenario__startswith=scenario_prefix)
    page = list(runs[:limit + 1])
    has_older = len(page) > limit
    page = page[:limit]
    summaries = [
        {
            "id": run.pk,
            "execution_version": run.execution_version,
            "scenario": run.scenario,
            "status": run.status,
            "simulation_time": run.simulation_time,
            "revision": run.revision,
            "clock": clock_label(run.simulation_time),
            "provider": run.provider,
            "seed": run.seed,
            "meal_slot_capacity": run.meal_slot_capacity,
            "meal_preparation_seconds": run.meal_preparation_seconds,
            "meal_eating_seconds": run.meal_eating_seconds,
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
        for run in page
    ]
    return {
        "runs": summaries,
        "has_older": has_older,
        "next_before_id": summaries[-1]["id"] if has_older and summaries else None,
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
    offers_by_recipient = staff_work_offers_by_recipient(
        run, staff_tasks, as_of=run.simulation_time
    )
    room_visits_by_requester, room_responses_by_occupant = (
        room_visit_projections_for_run(run)
    )
    latest_boundary = run.boundaries.order_by("-sequence").first()
    pending = []
    decision_input_signals = []
    if latest_boundary and latest_boundary.status != Boundary.Status.APPLIED:
        pending, decision_input_signals = _pending_decisions_projection(latest_boundary)
    public_events = list(public_run_events(run).select_related("location")
                         .order_by("-public_sequence")[:150])[::-1]
    events = public_event_payloads(public_events)
    meal_service = _meal_service_projection(
        run=run,
        locations=locations,
        occupants_by_location=occupants_by_location,
    )
    scenario_summary = scenario_run_summary(run, people, locations)
    return {
        **scenario_summary,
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
        "meal_eating_seconds": run.meal_eating_seconds,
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
        "reception_service": reception_service_projection(run),
        "counts": {
            "people": len(people),
            "events": public_run_events(run).count(),
            "evidence": run.evidence.count(),
            "activities": run.activities.count(),
        },
    }
