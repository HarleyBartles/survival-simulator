"""Read projections for v3 Runs through the existing simulation shell."""

from django.utils import timezone

from world.codex import INTENTION_DEFINITIONS, IntentionName, NEED_MODEL_FIELDS, STAFF_JOB_DEFINITIONS
from world.history.event_history import public_event_payloads, public_run_events
from world.map_layout import marker_grid_for
from world.models import (
    V3HousekeepingVisit,
    V3RestaurantOrder,
    V3WaterJourney,
    V3RecreationEpisode,
    V3CookReturnJourney,
    V3ReceptionistReturnJourney,
    RunRuntimeLease,
)
from world.scenarios.manifest import (
    run_supports_first_hotel_checkin, scenario_manifest_payload,
)
from world.time_format import clock_label
from world.v3.choices import next_choice_available
from world.reception.projections import reception_service_projection


def _shared_room_visit_status(status):
    if status == V3HousekeepingVisit.Status.DND_EXITING:
        return V3HousekeepingVisit.Status.EXITING
    return status


def serialize_run(run):
    people = list(run.people.select_related("location").order_by("id"))
    active_visits = {
        visit.housekeeper_id: visit
        for visit in V3HousekeepingVisit.objects.filter(
            run=run, status__in=(V3HousekeepingVisit.Status.TRAVELLING,
                                 V3HousekeepingVisit.Status.ACCESS_PENDING,
                                 V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
                                 V3HousekeepingVisit.Status.CLEANING,
                                 V3HousekeepingVisit.Status.EXITING,
                                 V3HousekeepingVisit.Status.DND_EXITING),
        ).select_related("obligation__room", "housekeeper")
    }
    guest_cleaning_visits = {}
    for visit in run.v3_housekeeping_visits.filter(
            status__in=(V3HousekeepingVisit.Status.ACCESS_PENDING,
                        V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
                        V3HousekeepingVisit.Status.CLEANING,
                        V3HousekeepingVisit.Status.EXITING,
                        V3HousekeepingVisit.Status.DND_EXITING),
    ).select_related("obligation__room", "housekeeper"):
        for guest in people:
            if guest.role == "guest" and guest.location_id == visit.obligation.room_id:
                guest_cleaning_visits[guest.pk] = visit
    active_water = {
        journey.person_id: journey
        for journey in run.v3_water_journeys.filter(
            status__in=(V3WaterJourney.Status.TRAVELLING, V3WaterJourney.Status.DRINKING),
        ).select_related("source_location")
    }
    active_recreation = {
        episode.person_id: episode
        for episode in run.v3_recreation_episodes.filter(
            status__in=(V3RecreationEpisode.Status.TRAVELLING,
                        V3RecreationEpisode.Status.WATCHING,
                        V3RecreationEpisode.Status.READING),
        ).select_related("location")
    }
    active_cook_returns = {
        journey.cook_id: journey
        for journey in V3CookReturnJourney.objects.filter(
            run=run, status=V3CookReturnJourney.Status.TRAVELLING,
        ).select_related("order__person")
    }
    active_receptionist_returns = {
        journey.receptionist_id: journey
        for journey in V3ReceptionistReturnJourney.objects.filter(
            run=run, status=V3ReceptionistReturnJourney.Status.TRAVELLING,
        ).select_related("checkin__guest")
    }
    latest_recreation = {}
    for episode in run.v3_recreation_episodes.filter(
            status=V3RecreationEpisode.Status.COMPLETE,
    ).select_related("location").order_by("person_id", "-completed_at", "-pk"):
        latest_recreation.setdefault(episode.person_id, episode)
    latest_water_outcomes = {}
    for journey in run.v3_water_journeys.filter(
            status__in=(V3WaterJourney.Status.ARRIVED,
                        V3WaterJourney.Status.COMPLETE,
                        V3WaterJourney.Status.INTERRUPTED,
                        V3WaterJourney.Status.FAILED),
    ).select_related("source_location").order_by("person_id", "-completed_at", "-pk"):
        latest_water_outcomes.setdefault(journey.person_id, journey)
    locations = list(run.locations.order_by("floor", "y", "x", "code"))
    occupants = {}
    for person in people:
        occupants[person.location_id] = occupants.get(person.location_id, 0) + 1

    projected_locations = []
    geometries = {}
    for index, location in enumerate(locations):
        geometry = location.map_geometry or {
            "x": float(location.x), "y": float(location.y), "width": 80, "height": 55,
        }
        geometries[location.code] = geometry
        projected_locations.append({
            "id": location.code,
            "name": location.name,
            "floor": location.floor,
            "x": float(location.x),
            "y": float(location.y),
            "occupant_capacity": location.occupant_capacity,
            "activities": location.activities,
            "map_geometry": geometry,
            "marker_grid": marker_grid_for(geometry, occupants.get(location.code, 0)),
        })

    connections = []
    for edge in run.connections.select_related("origin", "destination").order_by("id"):
        origin = geometries[edge.origin.code]
        destination = geometries[edge.destination.code]
        horizontal = abs(float(destination["x"]) - float(origin["x"])) >= abs(
            float(destination["y"]) - float(origin["y"])
        )
        connections.append({
            "origin": edge.origin.code,
            "destination": edge.destination.code,
            "travel_seconds": edge.travel_seconds,
            "is_locked": edge.is_locked,
            "door": {
                "axis": "vertical" if horizontal else "horizontal",
                "x": (float(origin["x"]) + float(destination["x"])) / 2,
                "y": (float(origin["y"]) + float(destination["y"])) / 2,
            },
        })

    projected_people = []
    for person in people:
        item = {
            "id": person.code,
            "code": person.code,
            "name": person.name,
            "role": person.role,
            "age": person.age,
            "floor": person.location.floor,
            "location_id": person.location.code,
            "location_name": person.location.name,
            "needs": {pressure: float(getattr(person, field))
                      for field, pressure in NEED_MODEL_FIELDS.items()},
            "conditions": person.conditions,
            "party_code": person.party_code or None,
            "intention_label": (INTENTION_DEFINITIONS[person.intention].label
                                if person.intention != IntentionName.HANDLE_ROOM_VISIT.value
                                and person.intention in INTENTION_DEFINITIONS else None),
        }
        if person.job_code:
            definition = STAFF_JOB_DEFINITIONS[person.job_code]
            item["staff_profile"] = {
                "title": definition.title,
                "department": definition.department.value,
            }
        assignment = getattr(person, "v3_room_assignment", None)
        if assignment is not None and not run_supports_first_hotel_checkin(run):
            item["personal_room_code"] = assignment.room.code
        water_journey = active_water.get(person.pk)
        if water_journey is not None:
            deadline = water_journey.arrival_due_at or water_journey.drink_due_at
            item["water_journey"] = {
                "id": water_journey.pk,
                "status": water_journey.status,
                "source_location_code": water_journey.source_location.code,
                "started_at": water_journey.started_at,
                "deadline_at": deadline,
                "remaining_seconds": (max(0, deadline - run.simulation_time)
                                      if deadline is not None else 0),
            }
        latest_water = latest_water_outcomes.get(person.pk)
        if latest_water is not None:
            item["latest_water_outcome"] = {
                "journey_id": latest_water.pk,
                "status": latest_water.status,
                "source_location_code": latest_water.source_location.code,
                "completed_at": latest_water.completed_at,
            }
        recreation = active_recreation.get(person.pk)
        if recreation is not None:
            deadline = recreation.arrival_due_at or recreation.activity_due_at
            item["recreation_episode"] = {
                "id": recreation.pk, "status": recreation.status,
                "activity_code": recreation.activity_code,
                **({"room_code": recreation.location.code}
                   if recreation.location.code.startswith("room-") else
                   {"location_code": recreation.location.code}),
                "deadline_at": deadline,
                "remaining_seconds": (max(0, deadline - run.simulation_time)
                                      if deadline is not None else 0),
            }
        cook_return = active_cook_returns.get(person.pk)
        if cook_return is not None:
            item["work_journey"] = {
                "id": cook_return.pk,
                "task_code": "kitchen_preparation",
                "task_id": f"v3-order:{cook_return.order_id}",
                "status": cook_return.status,
                "target_location_code": "kitchen",
                "route": cook_return.route,
                "started_at": cook_return.started_at,
                "deadline_at": cook_return.arrival_due_at,
                "remaining_seconds": max(0, cook_return.arrival_due_at - run.simulation_time),
                "commitment": cook_return.commitment,
            }
        receptionist_return = active_receptionist_returns.get(person.pk)
        if receptionist_return is not None:
            item["work_journey"] = {
                "id": receptionist_return.pk,
                "task_id": f"v3-checkin:{receptionist_return.checkin_id}",
                "status": receptionist_return.status,
                "task_label": f"Return to reception for {receptionist_return.checkin.guest.name}",
                "route": receptionist_return.route,
                "started_at": receptionist_return.started_at,
                "deadline_at": receptionist_return.arrival_due_at,
                "remaining_seconds": max(0, receptionist_return.arrival_due_at - run.simulation_time),
                "commitment": receptionist_return.commitment,
            }
        latest_episode = latest_recreation.get(person.pk)
        if latest_episode is not None:
            item["latest_recreation_outcome"] = {
                "episode_id": latest_episode.pk,
                "activity_code": latest_episode.activity_code,
                **({"room_code": latest_episode.location.code}
                   if latest_episode.location.code.startswith("room-") else
                   {"location_code": latest_episode.location.code}),
                "completed_at": latest_episode.completed_at,
            }
        visit = active_visits.get(person.pk)
        occupant_visit = guest_cleaning_visits.get(person.pk)
        if visit is not None:
            deadline = (visit.entry_response_deadline_at
                        if visit.entry_response_deadline_at is not None
                        else visit.access_deadline_at if visit.access_deadline_at is not None
                        else visit.cleaning_due_at if visit.cleaning_due_at is not None
                        else visit.arrived_at)
            item["room_visit"] = {
                "id": str(visit.pk), "visit_id": visit.pk,
                "person_id": person.pk, "role": "requester",
                "room_id": visit.obligation.room.code,
                "room": visit.obligation.room.name,
                "status": _shared_room_visit_status(visit.status),
                "requested_at": visit.started_at, "deadline_at": deadline,
            }
        elif occupant_visit is not None:
            deadline = {
                V3HousekeepingVisit.Status.ACCESS_PENDING: occupant_visit.access_deadline_at,
                V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING:
                    occupant_visit.entry_response_deadline_at,
                V3HousekeepingVisit.Status.CLEANING: occupant_visit.cleaning_due_at,
                V3HousekeepingVisit.Status.EXITING: occupant_visit.exit_due_at,
                V3HousekeepingVisit.Status.DND_EXITING: occupant_visit.exit_due_at,
            }.get(occupant_visit.status)
            item["room_visit"] = {
                "id": str(occupant_visit.pk), "visit_id": occupant_visit.pk,
                "person_id": person.pk, "role": "occupant",
                "room_id": occupant_visit.obligation.room.code,
                "room": occupant_visit.obligation.room.name,
                "status": _shared_room_visit_status(occupant_visit.status),
                "requested_at": occupant_visit.arrived_at,
                "deadline_at": deadline,
                "requester_name": occupant_visit.housekeeper.name,
            }
        projected_people.append(item)

    orders = list(run.v3_restaurant_orders.select_related("person", "table", "cook"))
    active = [order for order in orders if order.status in (
        V3RestaurantOrder.Status.PREPARING, V3RestaurantOrder.Status.READY,
        V3RestaurantOrder.Status.EATING,
    )]
    slot_numbers = {}
    cook_slot_counts = {}
    for order in sorted(
            (item for item in orders if item.status == V3RestaurantOrder.Status.PREPARING),
            key=lambda item: (item.cook_id or 0, item.ordered_at or 0,
                              item.arrival_order, item.pk)):
        if order.cook_id is None:
            continue
        cook_slot_counts[order.cook_id] = cook_slot_counts.get(order.cook_id, 0) + 1
        slot_numbers[order.pk] = cook_slot_counts[order.cook_id]
    seats = []
    for table in run.restaurant_tables.order_by("code"):
        diners = [order.person.name for order in orders
                  if order.table_id == table.pk and order.status in (
                      V3RestaurantOrder.Status.SEATED, V3RestaurantOrder.Status.PREPARING,
                      V3RestaurantOrder.Status.READY, V3RestaurantOrder.Status.EATING,
                  )]
        seats.append({
            "location_code": "restaurant",
            "location_name": run.locations.get(code="restaurant").name,
            "occupants": diners,
            "in_use": len(diners),
            "capacity": table.seat_capacity,
        })
    public_events = list(public_run_events(run).select_related("location")
                         .order_by("-public_sequence")[:150])[::-1]
    events = public_event_payloads(public_events)
    lease = RunRuntimeLease.objects.filter(run=run).first()
    now = timezone.now()
    lease_status = (
        "unclaimed" if lease is None or lease.owner_id is None else
        "active" if lease.lease_expires_at is not None and lease.lease_expires_at > now else
        "expired"
    )
    return {
        "id": run.pk,
        "execution_version": run.execution_version,
        "scenario": run.scenario,
        "scenario_manifest": scenario_manifest_payload(run),
        "status": run.status,
        "observation_end_seconds": run.observation_end_seconds,
        "observation_window_ended": (
            run.observation_end_seconds is not None
            and run.simulation_time >= run.observation_end_seconds
        ),
        "worker_lease": {
            "status": lease_status,
            "heartbeat_at": lease.heartbeat_at.isoformat() if lease and lease.heartbeat_at else None,
            "expires_at": lease.lease_expires_at.isoformat() if lease and lease.lease_expires_at else None,
        },
        "seed": run.seed,
        "bootstrap_ruleset": run.bootstrap_ruleset,
        "provider": run.provider,
        "meal_slot_capacity": run.meal_slot_capacity,
        "meal_preparation_seconds": run.meal_preparation_seconds,
        "meal_eating_seconds": run.meal_eating_seconds,
        "guest_room_cleaning_seconds": run.guest_room_cleaning_seconds,
        "clock": clock_label(run.simulation_time),
        "day": run.simulation_time // 86_400 + 1,
        "simulation_time": run.simulation_time,
        "revision": run.revision,
        "counts": {
            "people": len(people), "events": public_run_events(run).count(),
            "activities": run.activities.count(), "evidence": run.evidence.count(),
        },
        "pending_decisions": [],
        "available_person_choice": next_choice_available(run),
        "people": projected_people,
        "guest_counts": {
            "expected": run.v3_configuration.get("start", {}).get("guest_count", len(
                [person for person in people if person.role == "guest"]
            )),
            "present": sum(person.role == "guest" for person in people),
            "pending_arrivals": run.v3_scheduled_guest_arrivals.filter(status="pending").count(),
        },
        "reception_service": reception_service_projection(run),
        "locations": projected_locations,
        "connections": connections,
        "events": events,
        "staff_tasks": [],
        "decision_input_signals": [],
        "meal_service": {
            "unresolved_orders": sum(order.status in (
                V3RestaurantOrder.Status.WAIT_CHOICE,
                V3RestaurantOrder.Status.WAITING, V3RestaurantOrder.Status.SEATED,
                V3RestaurantOrder.Status.PREPARING, V3RestaurantOrder.Status.READY,
                V3RestaurantOrder.Status.EATING,
                V3RestaurantOrder.Status.RETURNING,
            ) for order in orders),
            "orders": {
                "served": sum(order.status == V3RestaurantOrder.Status.SERVED for order in orders),
                "cancelled": sum(order.status in (V3RestaurantOrder.Status.LEFT,
                                                  V3RestaurantOrder.Status.BURNED,
                                                  V3RestaurantOrder.Status.DISCARDED)
                                 for order in orders),
            },
            "preparations": {"preparing": sum(
                order.status == V3RestaurantOrder.Status.PREPARING for order in orders
            )},
            "seats": seats,
            "active_preparations": [{
                "code": f"v3-order-{order.pk}", "location": "kitchen",
                "cook_name": order.cook.name if order.cook_id else "",
                "slot_number": slot_numbers.get(order.pk),
                "remaining_seconds": max(0, (order.preparation_due_at or run.simulation_time)
                                          - run.simulation_time),
                "status": order.status,
            } for order in active if order.status == V3RestaurantOrder.Status.PREPARING],
            "active_eating": [{
                "code": f"v3-order-{order.pk}",
                "person_name": order.person.name,
                "remaining_seconds": max(0, (order.eating_due_at or run.simulation_time)
                                          - run.simulation_time),
            } for order in active if order.status == V3RestaurantOrder.Status.EATING],
            "seated_wait_reviews": [{
                "code": f"v3-order-{order.pk}",
                "person_name": order.person.name,
                "elapsed_seconds": max(0, run.simulation_time - order.seated_at),
                "review_in_seconds": max(0, order.seated_wait_review_at
                                           - run.simulation_time),
            } for order in orders if order.seated_wait_review_at is not None
                and order.status in (V3RestaurantOrder.Status.SEATED,
                                     V3RestaurantOrder.Status.PREPARING)],
        },
    }
