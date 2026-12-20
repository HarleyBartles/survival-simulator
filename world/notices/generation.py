"""Prepare provider-generated notice payloads before the Run boundary commit."""


def prepare_manager_notice_distributions(
        run, pending_requests, *, generate_distribution, claim_bundles, board_definitions):
    prepared = []
    for request, option, source in pending_requests:
        assignments = [
            (item.board_id.value,
             [claim.value for claim in claim_bundles[item.claim_bundle_id]])
            for item in option.board_assignments
        ]
        compositions = generate_distribution(
            option.mode.value, assignments,
            board_audiences={board_id.value: definition["audience"].value
                             for board_id, definition in board_definitions.items()},
        )
        prepared.append({
            "request_id": request.pk,
            "source_report_event_sequence": source.sequence,
            "simulation_time": run.simulation_time,
            "mode": option.mode.value,
            "assignments": [
                {"board_id": assignment.board_id.value,
                 "claim_bundle_id": assignment.claim_bundle_id.value,
                 "claim_ids": [claim.value for claim in claim_bundles[assignment.claim_bundle_id]],
                 "text": compositions[assignment.board_id.value].text,
                 "phrase_ids": list(compositions[assignment.board_id.value].phrase_ids)}
                for assignment in option.board_assignments
            ],
        })
    return prepared


def prepare_completed_notice_generation(
        run, result, *, before_provider_call=None, provider_attempt_recorder=None,
        generate_notice, prepare_distributions, evidence_model, decision_error_cls,
        notice_generation_error_cls, notice_intent_cls, notice_claim_bundles,
        notice_claim_text, staff_work_event_name, staff_work_name, notice_event_name,
        staff_work_status_name, activity_status_name, notice_board_id,
        stockout_event_name, provider_task, bind_attempt_recorder):
    """Generate guest notice text and attach it to this detached engine step."""
    for event in list(result.get("events", [])):
        if (event.get("kind") != staff_work_event_name.COMPLETED.value
                or event.get("task_code") != staff_work_name.GUEST_NOTICE_POSTING.value):
            continue
        task = run.staff_tasks.select_related("causal_event").get(code=event["task_id"])
        existing_posts = run.events.filter(
            kind=notice_event_name.POSTED.value, payload__task_id=task.code,
        ).order_by("sequence")
        existing_post = existing_posts.first()
        if existing_post is not None:
            if (existing_posts.count() != 1
                    or existing_post.payload.get("notice_id") != f"{task.code}:posted"
                    or existing_post.payload.get("board_id") != notice_board_id
                    or not run.events.filter(
                        kind=staff_work_event_name.COMPLETED.value,
                        payload__task_id=task.code,
                    ).exists()):
                raise decision_error_cls(
                    "notice_post_conflict",
                    "The task already has an inconsistent or duplicate posted notice",
                )
            event["_skip_persist"] = True
            event.pop("notice_result", None)
            continue
        person = run.people.get(code=event["person_id"])
        intent = notice_intent_cls(
            event.get("communication_intent")
            or (task.causal_event.payload.get("communication_intent")
                if task.causal_event_id else "")
        )
        source_evidence = evidence_model.objects.filter(
            run=run, owner=person, subject_kind="world", subject_code="restaurant",
            predicate="restaurant_meal_service_report",
            event__kind=stockout_event_name,
        ).order_by("-learned_at", "-id").first()
        if (source_evidence is None or not all(
                source_evidence.value.get(claim.value) is True
                for claim in notice_claim_bundles[intent])):
            raise decision_error_cls(
                "notice_source_evidence_missing",
                "The notice wording request is not grounded in the manager's report",
            )
        claims = [notice_claim_text[claim] for claim in notice_claim_bundles[intent]]
        try:
            if before_provider_call is not None:
                before_provider_call()
            with bind_attempt_recorder(provider_attempt_recorder, task=provider_task):
                generated = generate_notice(claims)
        except notice_generation_error_cls as error:
            if error.ambiguous:
                raise
            event["kind"] = staff_work_event_name.PAUSED.value
            event["outcome"] = "Notice wording failed; the manager retains the owned task."
            task_state = next(item for item in result["staff_tasks"] if item["id"] == task.code)
            task_state.update({"status": staff_work_status_name.PAUSED.value,
                               "owner_person_id": person.code, "completed_at": None,
                               "review_at": None, "review_decision_id": None})
            activity = next(item for item in result["activities"]
                            if str(item["id"]) == str(event["activity_id"]))
            activity.update({"status": activity_status_name.INTERRUPTED.value,
                             "remaining_seconds": activity["duration_seconds"],
                             "open_token": None})
            activity.pop("completed_at", None)
            result["events"].append({
                "kind": notice_event_name.GENERATION_FAILED.value,
                "time": event["time"], "person_id": person.code,
                "actor_ids": [person.code], "location_id": task.target.code,
                "causal_event_sequence": (
                    task.causal_event.sequence if task.causal_event_id else None
                ),
                "task_id": task.code, "intent": intent.value,
                "claim_ids": [claim.value for claim in notice_claim_bundles[intent]],
                "source_event_sequence": (
                    task.causal_event.payload.get("source_event_sequence")
                    if task.causal_event_id else source_evidence.event.sequence
                ),
                "failure": error.as_payload(),
            })
        else:
            event["notice_result"] = generated.as_payload()
    result["_manager_notice_distributions"] = prepare_distributions(run)
