"""Read-only as-of person-state projection over typed history events."""

from world.api.projections.person_state import reduce_person_state_events
from world.models import WorldEvent


def _project_person_state_at(*, run, person, person_code, at_time, through_sequence):
    """Return the existing API projection, or None for an invalid event cursor."""
    coverage = {
        "contract_version": run.history_contract_version,
        "from": run.history_coverage_from,
        "through": run.history_coverage_through,
        "through_sequence": run.history_coverage_through_sequence,
    }

    def unknown(reason):
        return {"person": person_code, "at": at_time,
                "location": {"state": "unknown", "value": None},
                "activity": {"state": "unknown", "value": None},
                "known": False, "reason": reason, "coverage": coverage}

    if run.history_contract_version != 1 or any(value is None for value in coverage.values()):
        return unknown("legacy_or_unsupported_contract")
    if at_time < run.history_coverage_from or at_time > run.history_coverage_through:
        return unknown("outside_declared_coverage")
    if through_sequence is not None:
        cursor_event = WorldEvent.objects.filter(run=run, sequence=through_sequence).only(
            "simulation_time",
        ).first()
        if cursor_event is None or cursor_event.simulation_time != at_time:
            return None
        if (at_time == run.history_coverage_through
                and through_sequence > run.history_coverage_through_sequence):
            return unknown("cursor_beyond_declared_coverage")
    else:
        through_sequence = (run.history_coverage_through_sequence
                            if at_time == run.history_coverage_through else None)

    events = list(WorldEvent.objects.filter(
        run=run, person_id=person.pk,
        simulation_time__gte=run.history_coverage_from,
        simulation_time__lte=at_time,
    ).select_related("location").order_by("simulation_time", "sequence"))
    if through_sequence is not None:
        events = [event for event in events
                  if event.simulation_time < at_time or event.sequence <= through_sequence]
    location, activity, error = reduce_person_state_events(events)
    if error:
        return unknown(error)
    return {"person": person_code, "at": at_time,
            "location": location, "activity": activity,
            "known": True, "reason": None, "coverage": coverage}
