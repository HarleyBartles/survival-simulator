"""Persist applied manager notice distributions inside the caller transaction."""

from django.db.models import Max

from world.codex import (
    NOTICE_BOARD_DEFINITIONS,
    NOTICE_CLAIM_BUNDLES,
    DecisionEventName,
    NoticeBoardId,
    NoticeDistributionMode,
    NoticeDistributionOption,
    NoticeEventName,
    ScenarioEventName,
    StaffJobName,
)
from world.knowledge import EvidenceSubjectKind
from world.models import DecisionRequest, Evidence, NoticeBoardPost, WorldEvent


def pending_manager_notice_distribution_requests(
        run, *, decision_packet_cls, decision_error_cls,
        decision_request_model=DecisionRequest, notice_post_model=NoticeBoardPost,
        world_event_model=WorldEvent, evidence_model=Evidence,
        distribution_option_cls=NoticeDistributionOption,
        distribution_mode_cls=NoticeDistributionMode, claim_bundles=NOTICE_CLAIM_BUNDLES,
        staff_job_name=StaffJobName, decision_event_name=DecisionEventName,
        scenario_event_name=ScenarioEventName, evidence_subject_kind=EvidenceSubjectKind):
    """Return applied, source-verified distributions that still need publication."""
    pending = []
    requests = decision_request_model.objects.filter(
        boundary__run=run, status=decision_request_model.Status.APPLIED,
    ).select_related("person", "boundary").order_by("boundary__sequence", "id")
    for request in requests:
        packet = decision_packet_cls.model_validate(request.packet)
        selected = next((option for option in packet.options
                         if option.id == (request.answer or {}).get("option_id")), None)
        if not isinstance(selected, distribution_option_cls):
            continue
        if selected.mode == distribution_mode_cls.NONE:
            continue
        expected = {item.board_id.value: item for item in selected.board_assignments}
        existing = list(notice_post_model.objects.filter(
            run=run, decision_request=request,
        ).select_related("source_report_event", "posted_event").order_by("board_id"))
        if existing:
            if ({item.board_id for item in existing} != set(expected)
                    or any(item.source_report_event.sequence != selected.source_report_event_sequence
                           or item.mode != selected.mode.value
                           or item.claim_bundle_id != expected[item.board_id].claim_bundle_id.value
                           or item.claim_ids != [claim.value for claim in
                                                 claim_bundles[expected[item.board_id].claim_bundle_id]]
                           for item in existing)):
                raise decision_error_cls(
                    "notice_post_conflict",
                    "A prior notice distribution is incomplete or conflicts with its frozen choice",
                )
            continue
        applied_event = world_event_model.objects.filter(
            run=run, causal_decision=request, kind=decision_event_name.APPLIED.value,
        ).order_by("sequence").first()
        saved = (applied_event.payload.get("notice_distribution") if applied_event else None)
        expected_payload = {
            "source_report_event_sequence": selected.source_report_event_sequence,
            "mode": selected.mode.value,
            "board_assignments": [
                {"board_id": item.board_id.value,
                 "claim_bundle_id": item.claim_bundle_id.value,
                 "claim_ids": [claim.value for claim in claim_bundles[item.claim_bundle_id]]}
                for item in selected.board_assignments
            ],
        }
        if (request.person.job_code != staff_job_name.HOTEL_MANAGER.value
                or saved != expected_payload):
            raise decision_error_cls(
                "notice_distribution_conflict",
                "The applied manager distribution does not match its frozen option",
            )
        source = world_event_model.objects.filter(
            run=run, sequence=selected.source_report_event_sequence,
            kind=scenario_event_name.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
        ).first()
        report_evidence = evidence_model.objects.filter(
            run=run, owner=request.person, event=source,
            subject_kind=evidence_subject_kind.WORLD.value, subject_code="restaurant",
            predicate="restaurant_meal_service_report",
        ).first() if source else None
        if (source is None or request.person.code not in source.actors or report_evidence is None
                or report_evidence.value != source.payload.get("claims")):
            raise decision_error_cls(
                "notice_source_evidence_missing",
                "The accepted notice distribution lost its exact report source",
            )
        pending.append((request, selected, source))
    return pending


def apply_manager_notice_distribution_choice(
        *, run, person, selected, option_payload,
        world_event_model, evidence_model, staff_role, manager_job_code,
        source_report_event_kind, decision_error_cls, board_definitions, claim_bundles):
    """Validate the manager's exact report-backed distribution choice."""
    source_report = world_event_model.objects.select_for_update().filter(
        run=run, sequence=selected.source_report_event_sequence,
        kind=source_report_event_kind,
    ).first()
    source_evidence = evidence_model.objects.filter(
        run=run, owner=person, event=source_report,
        subject_kind="world", subject_code="restaurant",
        predicate="restaurant_meal_service_report",
    ).first() if source_report is not None else None
    if (person.role != staff_role
            or person.job_code != manager_job_code
            or source_report is None or person.code not in source_report.actors
            or source_report.payload.get("recipient_code") != person.code
            or source_evidence is None
            or source_evidence.value != source_report.payload.get("claims")):
        raise decision_error_cls(
            "stale_notice_distribution",
            "The manager's source report is no longer valid",
        )
    for assignment in selected.board_assignments:
        if assignment.board_id not in board_definitions:
            raise decision_error_cls(
                "invalid_notice_board", "The selected notice board is not configured",
            )
        claim_names = claim_bundles[assignment.claim_bundle_id]
        if not all(source_evidence.value.get(claim.value) is True for claim in claim_names):
            raise decision_error_cls(
                "unsupported_notice_claim",
                "The selected notice claims exceed the manager's report",
            )
    option_payload["notice_distribution"] = {
        "source_report_event_sequence": source_report.sequence,
        "mode": selected.mode.value,
        "board_assignments": [
            {"board_id": item.board_id.value,
             "claim_bundle_id": item.claim_bundle_id.value,
             "claim_ids": [claim.value for claim in claim_bundles[item.claim_bundle_id]]}
            for item in selected.board_assignments
        ],
    }
    return option_payload


def persist_manager_notice_distributions(
        run, distributions, locations_by_code, *,
        decision_packet_cls,
        decision_error_cls,
        decision_request_model=DecisionRequest,
        world_event_model=WorldEvent,
        notice_post_model=NoticeBoardPost,
        board_id_cls=NoticeBoardId,
        distribution_option_cls=NoticeDistributionOption,
        scenario_event_name=ScenarioEventName,
        notice_event_name=NoticeEventName,
        board_definitions=NOTICE_BOARD_DEFINITIONS,
        claim_bundles=NOTICE_CLAIM_BUNDLES):
    created_posts = []
    for distribution in distributions:
        request = decision_request_model.objects.select_for_update().select_related(
            "person", "boundary",
        ).get(pk=distribution["request_id"], boundary__run=run,
              status=decision_request_model.Status.APPLIED)
        packet = decision_packet_cls.model_validate(request.packet)
        option = next((item for item in packet.options
                       if item.id == (request.answer or {}).get("option_id")), None)
        if not isinstance(option, distribution_option_cls):
            raise decision_error_cls(
                "notice_distribution_conflict", "Prepared request no longer selects distribution",
            )
        source = world_event_model.objects.select_for_update().filter(
            run=run, sequence=distribution["source_report_event_sequence"],
            kind=scenario_event_name.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
        ).first()
        if (source is None or source.sequence != option.source_report_event_sequence
                or request.person.code not in source.actors):
            raise decision_error_cls(
                "notice_source_evidence_missing", "The frozen report source changed before posting",
            )
        expected_boards = {item.board_id.value for item in option.board_assignments}
        existing = list(notice_post_model.objects.select_for_update().filter(
            run=run, decision_request=request,
        ).order_by("board_id"))
        if existing:
            expected_by_board = {item.board_id.value: item for item in option.board_assignments}
            if ({item.board_id for item in existing} != expected_boards
                    or any(item.source_report_event_id != source.pk
                           or item.mode != option.mode.value
                           or item.claim_bundle_id != expected_by_board[item.board_id].claim_bundle_id.value
                           or item.claim_ids != [claim.value for claim in
                                                 claim_bundles[
                                                     expected_by_board[item.board_id].claim_bundle_id]]
                           for item in existing)):
                raise decision_error_cls(
                    "notice_post_conflict", "A duplicate or partial manager distribution exists",
                )
            continue
        if {item["board_id"] for item in distribution["assignments"]} != expected_boards:
            raise decision_error_cls(
                "notice_distribution_conflict", "Generated board set differs from frozen choice",
            )
        for assignment in distribution["assignments"]:
            board_id = board_id_cls(assignment["board_id"])
            board = board_definitions[board_id]
            board_location = (locations_by_code.get(board.get("location_code"))
                              if board.get("location_code") else None)
            sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
            post_event = world_event_model.objects.create(
                run=run, sequence=sequence, simulation_time=distribution["simulation_time"],
                kind=notice_event_name.BOARD_POSTED.value, actors=[], location=board_location,
                causal_event_sequence=source.sequence, causal_decision=request,
                payload={
                    "semantic_operation_key": f"notice-post:{request.pk}:{board_id.value}",
                    "decision_request_id": request.pk,
                    "source_report_event_sequence": source.sequence,
                    "board_id": board_id.value,
                    "audience": board["audience"].value,
                    "mode": distribution["mode"],
                    "claim_bundle_id": assignment["claim_bundle_id"],
                    "claim_ids": assignment["claim_ids"],
                },
            )
            created_posts.append(notice_post_model.objects.create(
                run=run, decision_request=request, source_report_event=source,
                posted_event=post_event, board_id=board_id.value,
                audience=board["audience"].value, mode=distribution["mode"],
                claim_bundle_id=assignment["claim_bundle_id"],
                claim_ids=assignment["claim_ids"], text=assignment["text"],
                phrase_ids=assignment["phrase_ids"],
                published_at=distribution["simulation_time"],
            ))
    return created_posts
