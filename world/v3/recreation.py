"""Durable voluntary guest TV recreation for versioned first-hotel Runs."""

from decimal import Decimal

from world.codex import ActivityName, ACTIVITY_DEFINITIONS, PressureName
from world.models import V3RecreationEpisode
from world.v3.events import append_event
from world.v3.recreation_pressure import effective_recreation


def begin_tv_episode(run, person, choice, option):
    """Revalidate and persist a personal trip to the guest's own room TV."""
    from world.decision import DecisionError
    from world.v3.restaurant import _shortest_route

    assignment = getattr(person, "v3_room_assignment", None)
    room = assignment.room if assignment is not None else None
    if (person.role != "guest" or room is None or "guest" not in room.access_roles
            or "watch_tv" not in room.activities
            or effective_recreation(
                person.recreation, person.recreation_growth_remainder,
            ) < Decimal("0.45")
            or person.location.code != option.get("origin_location_id")):
        raise DecisionError("recreation_unavailable", "Guest room TV is no longer available")
    if (run.v3_restaurant_orders.filter(
            person=person, status__in=("travelling", "returning", "wait_choice", "waiting",
                                       "seated", "preparing", "ready", "eating"),
    ).exists() or run.v3_water_journeys.filter(
            person=person, status__in=("travelling", "drinking"),
    ).exists() or run.v3_sleep_episodes.filter(
            person=person, status__in=("travelling", "sleeping"),
    ).exists() or run.v3_meal_service_waits.filter(
            person=person, status__in=("travelling", "waiting"),
    ).exists()):
        raise DecisionError("recreation_conflict", "Guest already has a personal journey in progress")
    from world.v3.housekeeping import active_housekeeping_visit_for_occupant
    if active_housekeeping_visit_for_occupant(run, person) is not None:
        raise DecisionError("recreation_conflict", "Guest room is in an active housekeeping visit")
    route, travel_seconds = _shortest_route(run, person.location_id, room.pk)
    legs = option.get("travel_route", [])
    leg_origin = lambda leg: (leg.origin_location_id if hasattr(leg, "origin_location_id")
                              else leg["origin_location_id"])
    leg_destination = lambda leg: (leg.destination_location_id if hasattr(leg, "destination_location_id")
                                   else leg["destination_location_id"])
    saved_route = ([leg_origin(legs[0]), *(leg_destination(leg) for leg in legs)]
                   if legs else [room.code])
    if (route is None or route != saved_route
            or travel_seconds != option.get("route_duration_seconds")):
        raise DecisionError("recreation_route_changed", "The saved route to your room is no longer feasible")
    duration = ACTIVITY_DEFINITIONS[ActivityName.WATCH_TV].duration_seconds
    episode = V3RecreationEpisode.objects.create(
        run=run, person=person, active_person=person, room=room, choice=choice,
        status=(V3RecreationEpisode.Status.TRAVELLING if travel_seconds
                else V3RecreationEpisode.Status.WATCHING),
        route=route, selected_at=run.simulation_time,
        arrival_due_at=(run.simulation_time + travel_seconds if travel_seconds else None),
        watch_started_at=(None if travel_seconds else run.simulation_time),
        watch_due_at=(None if travel_seconds else run.simulation_time + duration),
    )
    if travel_seconds == 0:
        append_event(
            run, "v3.guest.recreation_started", at=run.simulation_time,
            person_id=person.pk, actors=(person.code,), location_id=room.pk,
            payload={"episode_id": episode.pk, "choice_request_id": choice.pk,
                     "activity_code": ActivityName.WATCH_TV.value,
                     "due_at": episode.watch_due_at},
        )
    else:
        append_event(
            run, "v3.guest.recreation_travel_started", at=run.simulation_time,
            person_id=person.pk, actors=(person.code,), location_id=person.location_id,
            payload={"episode_id": episode.pk, "choice_request_id": choice.pk,
                     "room_code": room.code, "arrival_due_at": episode.arrival_due_at,
                     "route": route},
        )
    return episode


def settle_recreation_episode(run, episode, at):
    """Settle one persisted arrival or TV deadline exactly once."""
    from world.decision import DecisionError

    if episode.status == V3RecreationEpisode.Status.TRAVELLING:
        if episode.arrival_due_at != at:
            raise DecisionError("recreation_not_due", "Guest room arrival is not due")
        episode.person.location = episode.room
        episode.person.save(update_fields=["location"])
        duration = ACTIVITY_DEFINITIONS[ActivityName.WATCH_TV].duration_seconds
        episode.status = V3RecreationEpisode.Status.WATCHING
        episode.active_person = episode.person
        episode.arrival_due_at = None
        episode.watch_started_at = at
        episode.watch_due_at = at + duration
        episode.save(update_fields=["status", "active_person", "arrival_due_at",
                                    "watch_started_at", "watch_due_at"])
        append_event(
            run, "v3.guest.recreation_started", at=at, person_id=episode.person_id,
            actors=(episode.person.code,), location_id=episode.room_id,
            payload={"episode_id": episode.pk, "choice_request_id": episode.choice_id,
                     "activity_code": ActivityName.WATCH_TV.value,
                     "due_at": episode.watch_due_at},
        )
        return episode
    if (episode.status != V3RecreationEpisode.Status.WATCHING
            or episode.watch_due_at != at):
        raise DecisionError("recreation_not_due", "TV activity is not due")
    effect = ACTIVITY_DEFINITIONS[ActivityName.WATCH_TV].effect
    recreation_effect = Decimal(str(effect[PressureName.RECREATION]))
    episode.person.recreation = max(Decimal("0"), episode.person.recreation + recreation_effect)
    episode.person.save(update_fields=["recreation"])
    episode.status = V3RecreationEpisode.Status.COMPLETE
    episode.active_person = None
    episode.completed_at = at
    episode.save(update_fields=["status", "active_person", "completed_at"])
    append_event(
        run, "v3.guest.recreation_completed", at=at, person_id=episode.person_id,
        actors=(episode.person.code,), location_id=episode.room_id,
        payload={"episode_id": episode.pk, "choice_request_id": episode.choice_id,
                 "activity_code": ActivityName.WATCH_TV.value,
                 "effect": {"recreation": float(recreation_effect)},
                 "completed_at": at},
    )
    return episode


def interrupt_tv_episode_for_housekeeping(run, person_id, choice):
    """End an awake guest's TV episode when they answer an in-room work-key request."""
    from world.models import Person

    episode = V3RecreationEpisode.objects.select_for_update().filter(
        run=run, person_id=person_id, status=V3RecreationEpisode.Status.WATCHING,
    ).first()
    if episode is None:
        return None
    person = Person.objects.select_for_update().get(pk=person_id, run=run)
    episode.status = V3RecreationEpisode.Status.INTERRUPTED
    episode.active_person = None
    episode.save(update_fields=["status", "active_person"])
    append_event(
        run, "v3.guest.recreation_interrupted", at=run.simulation_time,
        person_id=person.pk, actors=(person.code,), location_id=episode.room_id,
        payload={"episode_id": episode.pk, "choice_request_id": choice.pk,
                 "activity_code": ActivityName.WATCH_TV.value,
                 "reason": "responded_to_housekeeping"},
    )
    return episode
