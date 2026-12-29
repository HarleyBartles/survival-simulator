"""Small local MCP projections that avoid full Run/person payloads."""

from world.history.event_history import public_event_kind, public_run_events
from world.codex import IntentionName
from world.models import Run, V3ChoiceRequest
from world.time_format import clock_label
from world.v3.choices import next_choice_available


def mcp_run_summary(run: Run) -> dict:
    if run.execution_version != Run.ExecutionVersion.V3:
        raise ValueError("MCP Run summaries support v3 Runs only")
    people = list(run.people.select_related("location").order_by("code")[:20])
    events = list(public_run_events(run).select_related("location")
                  .order_by("-public_sequence")[:5])
    decisions = list(V3ChoiceRequest.objects.filter(
        run=run,
        source_revision=run.revision,
        status=V3ChoiceRequest.Status.FROZEN,
    ).select_related("person").order_by("id")[:11])
    pending_decisions_truncated = len(decisions) > 10
    decisions = decisions[:10]
    return {
        "id": run.pk,
        "execution_version": run.execution_version,
        "scenario": run.scenario,
        "status": run.status,
        "simulation_time": run.simulation_time,
        "clock": clock_label(run.simulation_time),
        "revision": run.revision,
        "decision_state_version": run.decision_state_version,
        "available_person_choice": next_choice_available(run),
        "pending_decisions": [{
            "person_code": choice.person.code,
            "options": [{"id": option.get("id"), "kind": option.get("kind"),
                         "label": option.get("label")}
                        for option in choice.packet.get("options", [])],
        } for choice in decisions],
        "pending_decisions_truncated": pending_decisions_truncated,
        "counts": {
            "people": run.people.count(),
            "events": public_run_events(run).count(),
            "activities": run.activities.count(),
            "evidence": run.evidence.count(),
        },
        "people_preview": [{
            "code": person.code,
            "role": person.role,
            "location": person.location.name,
            "intention": (None if person.intention == IntentionName.HANDLE_ROOM_VISIT.value
                          else person.intention or None),
        } for person in people],
        "recent_events": [{
            "sequence": event.public_sequence,
            "time": event.simulation_time,
            "kind": public_event_kind(event),
            "actors": event.actors,
        } for event in reversed(events)],
    }
