"""Detect whether an advance boundary needs notice-related provider work."""


def has_notice_provider_work(
        run, result, *, pending_distribution_requests, staff_work_event_name,
        staff_work_name, activity_event_name, activity_name, guest_role,
        decision_packet_cls, notice_read_option_cls):
    if pending_distribution_requests(run):
        return True
    for item in result.get("events", []):
        if (item.get("kind") == staff_work_event_name.COMPLETED.value
                and item.get("task_code") == staff_work_name.GUEST_NOTICE_POSTING.value):
            return True
        if item.get("kind") != activity_event_name.COMPLETED.value:
            continue
        activity = run.activities.select_related("causal_decision", "person").filter(
            pk=item.get("activity_id"), activity_code=activity_name.READ.value,
            target__code="reception", person__role=guest_role,
        ).first()
        if activity is None or activity.causal_decision_id is None:
            continue
        packet = decision_packet_cls.model_validate(activity.causal_decision.packet)
        selected_id = (activity.causal_decision.answer or {}).get("option_id")
        selected = next((option for option in packet.options if option.id == selected_id), None)
        if isinstance(selected, notice_read_option_cls):
            return True
    return False
