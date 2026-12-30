"""Durable voluntary recreation activities for versioned first-hotel Runs."""

from decimal import Decimal

from world.codex import ActivityName, ACTIVITY_DEFINITIONS, PressureName
from world.models import Evidence, V3RecreationEpisode
from world.v3.events import append_event


ACTIVE_STATUSES = (
    V3RecreationEpisode.Status.TRAVELLING,
    V3RecreationEpisode.Status.WATCHING,
    V3RecreationEpisode.Status.READING,
)


def _activity_for_code(code):
    try:
        return ActivityName(code)
    except ValueError as error:
        raise ValueError(f"unsupported recreation activity {code!r}") from error


def begin_recreation_episode(run, person, choice, option):
    """Revalidate and persist a personal trip/activity at its saved deadline."""
    from world.decision import DecisionError
    from world.v3.routing import shortest_route
    from world.v3.recreation_pressure import effective_recreation

    activity = _activity_for_code(option.get("activity_code"))
    location = run.locations.filter(code=option.get("target_location_id")).first()
    assignment = getattr(person, "v3_room_assignment", None)
    if activity == ActivityName.WATCH_TV:
        available = (option.get("kind") == "recreation_tv"
                     and option.get("id") == "tv:assigned-room"
                     and location is not None and assignment is not None
                     and assignment.room_id == location.pk
                     and "watch_tv" in location.activities)
    elif activity == ActivityName.READ:
        from world.scenarios.manifest import run_supports_first_hotel_guest_reading
        from world.knowledge import EvidencePredicate

        room_is_own = assignment is not None and assignment.room_id == getattr(location, "pk", None)
        public_place = location is not None and location.code in {"lobby", "lounge"}
        known_public_place = Evidence.objects.filter(
            run=run, owner=person, subject_code=option.get("target_location_id"),
            predicate=EvidencePredicate.READING_PLACE_OFFERED.value,
            event__sequence=option.get("reading_place_event_sequence"),
            pk=option.get("reading_place_evidence_id"),
            value={"activity_code": "read", "place_code": option.get("target_location_id")},
        ).exists()
        room_known = room_is_own and (
            not run_supports_first_hotel_reading_checkin(run)
            or _known_room_assignment(run, person, location.code)
        )
        guest_available = (person.role == "guest"
                           and option.get("kind") == "recreation_reading"
                           and option.get("id") == f"reading:{option.get('target_location_id')}"
                           and run_supports_first_hotel_guest_reading(run)
                           and location is not None and "read" in location.activities
                           and (room_known or public_place and known_public_place))
        staff_available = False
        if person.role == "staff" and option.get("kind") == "recreation_reading":
            from world.scenarios.manifest import run_supports_first_hotel_staff_recreation
            from world.v3.staff_recreation import staff_reading_places

            if run_supports_first_hotel_staff_recreation(run):
                staff_available = any(
                    place.pk == getattr(location, "pk", None)
                    and fact.pk == option.get("reading_place_evidence_id")
                    and fact.event.sequence == option.get("reading_place_event_sequence")
                    for place, fact in staff_reading_places(run, person, run.simulation_time)
                )
        available = guest_available or staff_available
    else:
        available = False
    if (not available or location is None
            or (location.access_roles and person.role not in location.access_roles)
            or effective_recreation(person.recreation, person.recreation_growth_remainder)
            < Decimal("0.45")
            or person.location.code != option.get("origin_location_id")):
        raise DecisionError("recreation_unavailable", "The selected recreation place is no longer available")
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
        raise DecisionError("recreation_conflict", "Person already has a personal journey in progress")
    if activity == ActivityName.WATCH_TV:
        from world.v3.housekeeping import active_housekeeping_visit_for_occupant
        if active_housekeeping_visit_for_occupant(run, person) is not None:
            raise DecisionError("recreation_conflict", "Guest room is in an active housekeeping visit")
    elif activity == ActivityName.READ and location is not None and assignment is not None \
            and assignment.room_id == location.pk:
        from world.v3.housekeeping import active_housekeeping_visit_for_occupant
        if active_housekeeping_visit_for_occupant(run, person) is not None:
            raise DecisionError("recreation_conflict", "Guest room is in an active housekeeping visit")
    route, travel_seconds = shortest_route(run, person.location_id, location.pk)
    legs = option.get("travel_route", [])
    leg_origin = lambda leg: (leg.origin_location_id if hasattr(leg, "origin_location_id")
                              else leg["origin_location_id"])
    leg_destination = lambda leg: (leg.destination_location_id if hasattr(leg, "destination_location_id")
                                   else leg["destination_location_id"])
    saved_route = ([leg_origin(legs[0]), *(leg_destination(leg) for leg in legs)]
                   if legs else [location.code])
    if (route is None or route != saved_route
            or travel_seconds != option.get("route_duration_seconds")):
        raise DecisionError("recreation_route_changed", "The saved route is no longer feasible")
    duration = ACTIVITY_DEFINITIONS[activity].duration_seconds
    active_status = (V3RecreationEpisode.Status.WATCHING
                     if activity == ActivityName.WATCH_TV
                     else V3RecreationEpisode.Status.READING)
    episode = V3RecreationEpisode.objects.create(
        run=run, person=person, active_person=person, location=location,
        activity_code=activity.value, choice=choice,
        status=(V3RecreationEpisode.Status.TRAVELLING if travel_seconds else active_status),
        route=route, selected_at=run.simulation_time,
        arrival_due_at=(run.simulation_time + travel_seconds if travel_seconds else None),
        activity_started_at=(None if travel_seconds else run.simulation_time),
        activity_due_at=(None if travel_seconds else run.simulation_time + duration),
    )
    if not travel_seconds:
        _record_activity_started(run, episode, person, run.simulation_time)
    else:
        append_event(
            run, ("v3.guest.recreation_travel_started" if person.role == "guest"
                  else "v3.staff.recreation_travel_started"), at=run.simulation_time,
            person_id=person.pk, actors=(person.code,), location_id=person.location_id,
            payload={"episode_id": episode.pk, "choice_request_id": choice.pk,
                     "activity_code": activity.value, "location_code": location.code,
                     "arrival_due_at": episode.arrival_due_at, "route": route},
        )
    return episode

def _known_room_assignment(run, person, room_code):
    from world.knowledge import EvidencePredicate
    return Evidence.objects.filter(
        run=run, owner=person, subject_code=room_code,
        predicate=EvidencePredicate.PERSONAL_ROOM_ASSIGNMENT.value,
        learned_at__lte=run.simulation_time,
    ).exists()


def run_supports_first_hotel_reading_checkin(run):
    from world.scenarios.manifest import run_supports_first_hotel_checkin
    return run_supports_first_hotel_checkin(run)


def _record_activity_started(run, episode, person, at):
    event = append_event(
        run, ("v3.guest.recreation_started" if person.role == "guest"
              else "v3.staff.recreation_started"), at=at,
        person_id=person.pk, actors=(person.code,), location_id=episode.location_id,
        payload={"episode_id": episode.pk, "choice_request_id": episode.choice_id,
                 "activity_code": episode.activity_code,
                 "location_code": episode.location.code,
                 "due_at": episode.activity_due_at},
    )
    if person.role == "guest" and episode.location.code in {"lobby", "lounge"}:
        from world.v3.awareness import record_shared_activity_observations
        record_shared_activity_observations(run, event)
    return event


def settle_recreation_episode(run, episode, at):
    """Settle one persisted arrival or activity deadline exactly once."""
    from world.decision import DecisionError

    activity = _activity_for_code(episode.activity_code)
    active_status = (V3RecreationEpisode.Status.WATCHING
                     if activity == ActivityName.WATCH_TV
                     else V3RecreationEpisode.Status.READING)
    if episode.status == V3RecreationEpisode.Status.TRAVELLING:
        if episode.arrival_due_at != at:
            raise DecisionError("recreation_not_due", "Activity arrival is not due")
        episode.person.location = episode.location
        episode.person.save(update_fields=["location"])
        episode.status = active_status
        episode.active_person = episode.person
        episode.arrival_due_at = None
        episode.activity_started_at = at
        episode.activity_due_at = at + ACTIVITY_DEFINITIONS[activity].duration_seconds
        episode.save(update_fields=["status", "active_person", "arrival_due_at",
                                    "activity_started_at", "activity_due_at"])
        _record_activity_started(run, episode, episode.person, at)
        return episode
    if episode.status != active_status or episode.activity_due_at != at:
        raise DecisionError("recreation_not_due", "Recreation activity is not due")
    effect = ACTIVITY_DEFINITIONS[activity].effect
    recreation_effect = Decimal(str(effect[PressureName.RECREATION]))
    episode.person.recreation = max(Decimal("0"), episode.person.recreation + recreation_effect)
    episode.person.save(update_fields=["recreation"])
    episode.status = V3RecreationEpisode.Status.COMPLETE
    episode.active_person = None
    episode.completed_at = at
    episode.save(update_fields=["status", "active_person", "completed_at"])
    event = append_event(
        run, ("v3.guest.recreation_completed" if episode.person.role == "guest"
              else "v3.staff.recreation_completed"), at=at, person_id=episode.person_id,
        actors=(episode.person.code,), location_id=episode.location_id,
        payload={"episode_id": episode.pk, "choice_request_id": episode.choice_id,
                 "activity_code": activity.value,
                 "effect": {"recreation": float(recreation_effect)},
                 "completed_at": at},
    )
    if episode.person.role == "guest" and episode.location.code in {"lobby", "lounge"}:
        from world.v3.awareness import record_shared_activity_observations
        record_shared_activity_observations(run, event)
    return episode


def interrupt_recreation_for_housekeeping(run, person_id, choice):
    """Interrupt an active assigned-room recreation activity for its occupant response."""
    from world.models import Person

    episode = V3RecreationEpisode.objects.select_for_update().filter(
        run=run, person_id=person_id,
        status__in=(V3RecreationEpisode.Status.WATCHING, V3RecreationEpisode.Status.READING),
    ).first()
    if episode is None:
        return None
    person = Person.objects.select_for_update().get(pk=person_id, run=run)
    assignment = getattr(person, "v3_room_assignment", None)
    if assignment is None or assignment.room_id != episode.location_id:
        return None
    episode.status = V3RecreationEpisode.Status.INTERRUPTED
    episode.active_person = None
    episode.save(update_fields=["status", "active_person"])
    append_event(
        run, "v3.guest.recreation_interrupted", at=run.simulation_time,
        person_id=person.pk, actors=(person.code,), location_id=episode.location_id,
        payload={"episode_id": episode.pk, "choice_request_id": choice.pk,
                 "activity_code": episode.activity_code,
                 "reason": "responded_to_housekeeping"},
    )
    return episode
