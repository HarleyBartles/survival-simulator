"""Prepare guest notice-reading interpretation payloads for an advance step."""


def prepare_completed_notice_interpretations(
        run, result, *, before_provider_call=None, provider_attempt_recorder=None,
        reception_notice_event, activity_event_name, activity_name, guest_role,
        decision_packet_cls, notice_read_option_cls, notice_board_post_model,
        notice_board_id, notice_audience, notice_event_name, notice_board_enum,
        evidence_model, activity_outcome_predicate, breakfast_reason_code,
        notice_generation_error_cls, interpret_notice, provider_task,
        bind_attempt_recorder):
    """Attach interpretation outcomes to completed reception reads in a detached step."""
    for event in result.get("events", []):
        if event.get("kind") != activity_event_name.COMPLETED.value:
            continue
        activity = run.activities.select_related("causal_decision", "person").filter(
            pk=event.get("activity_id"), activity_code=activity_name.READ.value,
            target__code="reception",
        ).first()
        if activity is None or activity.person.role != guest_role:
            continue
        request = activity.causal_decision
        if request is None:
            continue
        packet = decision_packet_cls.model_validate(request.packet)
        selected = next((option for option in packet.options
                         if option.id == (request.answer or {}).get("option_id")), None)
        if not isinstance(selected, notice_read_option_cls):
            continue
        notice = reception_notice_event(run, selected.posted_event_sequence)
        typed_post = (notice_board_post_model.objects.select_related("posted_event").filter(
            run=run, posted_event__sequence=selected.posted_event_sequence,
            board_id=notice_board_enum.RECEPTION.value, audience=notice_audience.PUBLIC.value,
        ).first() if notice is not None and notice.kind == notice_event_name.BOARD_POSTED.value else None)
        notice_text = (typed_post.text if typed_post is not None else
                       notice.payload.get("text") if notice is not None
                       and notice.kind == notice_event_name.POSTED.value else None)
        if notice is None or notice_text is None:
            event["notice_read_result"] = {
                "reader_code": activity.person.code,
                "notice_event_sequence": selected.posted_event_sequence,
                "text": None, "interpretation": None,
                "failure": {"code": "notice_source_missing"},
            }
            continue
        relevant = evidence_model.objects.filter(
            run=run, owner=activity.person, predicate=activity_outcome_predicate,
        ).order_by("-learned_at", "-id").values_list("value", flat=True)
        meal_windows = request.packet.get("meal_service_windows", {})
        breakfast = meal_windows.get("breakfast", {})
        reader_context = ([breakfast["meaning"]]
                          if selected.reason_code == breakfast_reason_code
                          and isinstance(breakfast, dict) and breakfast.get("meaning") else [])
        if any(
            isinstance(value, dict) and value.get("reason_code") == "meal_service_unavailable"
            for value in relevant
        ):
            reader_context.append("You tried to obtain a meal and service was unavailable.")
        try:
            if before_provider_call is not None:
                before_provider_call()
            with bind_attempt_recorder(provider_attempt_recorder, task=provider_task):
                interpretation = interpret_notice(notice_text, reader_context)
            value = {"reader_code": activity.person.code,
                     "notice_event_sequence": notice.sequence, "text": notice_text,
                     "interpretation": interpretation.as_payload(), "failure": None}
        except notice_generation_error_cls as error:
            if error.ambiguous:
                raise
            value = {"reader_code": activity.person.code,
                     "notice_event_sequence": notice.sequence, "text": notice_text,
                     "interpretation": None, "failure": error.as_payload()}
        event["notice_read_result"] = value
