"""Persist applied manager notice distributions inside the caller transaction."""

from django.db.models import Max

from world.codex import (
    NOTICE_BOARD_DEFINITIONS,
    NOTICE_CLAIM_BUNDLES,
    NoticeBoardId,
    NoticeDistributionOption,
    NoticeEventName,
    ScenarioEventName,
)
from world.models import DecisionRequest, NoticeBoardPost, WorldEvent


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
