from world.codex import PressureDeferralEventName, StaffWorkEventName
from world.history.event_history import _history_event_payload


STAFF_TASK_OFFER_EVENT_NAMES = frozenset({
    StaffWorkEventName.OFFER_CREATED.value,
    StaffWorkEventName.OFFER_ACCEPTED.value,
    StaffWorkEventName.OFFER_DECLINED.value,
    StaffWorkEventName.OFFER_EXPIRED.value,
})


def _person_meal_history_payload(item):
    return {
        "status": item.status,
        "service_window": item.service_window,
        "service_location": item.service_location.name,
        "requested_at": item.requested_at,
        "ready_at": item.ready_at,
        "served_at": item.served_at,
        "activity_status": item.activity.status,
        "causal_event_sequence": item.causal_event.sequence,
        "causal_decision_id": item.causal_decision_id,
    }


def _person_decision_history_payload(item, *, include_id=False):
    payload = {
        "time": item.boundary.simulation_time,
        "status": item.status,
        "reasons": item.reasons,
        "answer": item.answer,
        "selected_option": next((option for option in item.packet.get("options", [])
                                  if item.answer and option.get("id") ==
                                  item.answer.get("option_id")), None),
        "provider_evidence": item.provider_evidence,
    }
    if include_id:
        payload["id"] = item.pk
    return payload


def _person_activity_history_payload(item, *, include_id=False):
    payload = {
        "kind": item.kind,
        "activity_code": item.activity_code,
        "status": item.status,
        "started_at": item.started_at,
        "completed_at": item.completed_at,
        "causal_decision_id": item.causal_decision_id,
    }
    if include_id:
        payload["id"] = item.pk
    return payload


def _person_event_history_payload(event, *, include_payload=True, sequence=None,
                                  causal_event_sequence=None):
    payload = {
        "sequence": event.sequence if sequence is None else sequence,
        "time": event.simulation_time,
        "kind": event.kind,
        "causal_event_sequence": causal_event_sequence,
        "causal_decision_id": event.causal_decision_id,
        "is_staff_task_offer_event": event.kind in STAFF_TASK_OFFER_EVENT_NAMES,
        "is_pressure_deferral_event": event.kind in {
            PressureDeferralEventName.REVIEW_DUE.value,
            PressureDeferralEventName.CLEARED.value,
        },
    }
    if include_payload:
        payload["payload"] = _history_event_payload(event)
    return payload
