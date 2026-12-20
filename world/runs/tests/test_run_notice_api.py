from django.test import TestCase
from django.utils import timezone
from unittest.mock import patch
from uuid import uuid4
from world.codex import ActivityEventName, ActivityKindName, ActivityName, ActivityStageName, DecisionPhaseName, IntentionName, MealServiceEventName, MealWindowName, NoticeEventName, ScenarioEventName, StaffWorkEventName, StaffWorkName, NoticeIntentName
from world.communication import NOTICE_CLAIM_PHRASES, NoticeCompositionResult, NoticeGenerationAttempt, NoticeGenerationError, NoticeGenerationResult, NoticeInterpretationResult
from world.decision import DecisionError
from world.engine import advance_to_next_boundary
from world.knowledge import EvidenceKind, EvidencePredicate
from world.models import Activity, AdvanceProviderWork, Boundary, DecisionRequest, Evidence, MealRequest, ProviderInvocation, ProviderSubmission, Run, StaffTask, WorldEvent
from world.run_runtime_commands import acquire_run_lease
from world.scenario import INJECTED_BREAKFAST_REPORT_SCENARIO, create_storm_hotel_run
from world.scenario_contract import INJECTED_BREAKFAST_REPORT_AT, INJECTED_BREAKFAST_STOCKOUT_AT
from world.services import _apply_boundary, _prepare_completed_notice_generation, _prepare_completed_notice_interpretations, _advance_has_notice_provider_work, advance_run, freeze_decisions, resolve_decisions
from world.services import _snapshot
import json


def guest_notice_read_fixture(*, seed, notice_text):
    run = create_storm_hotel_run(person_count=12, seed=seed, provider="scripted",
                                 scenario=INJECTED_BREAKFAST_REPORT_SCENARIO)
    guest = run.people.get(code="guest-001")
    guest.hunger = 0.9
    guest.location = run.locations.get(code="reception")
    guest.intention = ""
    guest.save(update_fields=["hunger", "location", "intention"])
    notice = None
    if notice_text is not None:
        notice = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind=NoticeEventName.POSTED.value,
            actors=["staff-manager"], location=run.locations.get(code="reception"),
            payload={"board_id": "reception-information-board", "audience": "guests",
                     "notice_id": "test-notice", "text": notice_text},
        )
    boundary = freeze_decisions(run, person_codes=[guest.code])
    decision = boundary.decisions.get(person=guest)
    if notice is None:
        return run, guest, None, decision, None, _snapshot(run), run.simulation_time
    envelope = decision.packet.get("decision_envelope") or {}
    if envelope.get("phase") != DecisionPhaseName.INTENTION.value:
        raise AssertionError("notice fixture must start with an intention decision")
    intention_option = next(
        option for option in decision.packet["options"]
        if option["kind"] == "intention"
        and option["intention_code"] == IntentionName.HANDLE_NOTICE.value
    )
    decision.answer = {"option_id": intention_option["id"]}
    decision.status = DecisionRequest.Status.ANSWERED
    decision.save(update_fields=["answer", "status"])
    _apply_boundary(boundary.pk)
    result = advance_run(run)
    if result.get("decision_phase") != DecisionPhaseName.ACTION.value:
        raise AssertionError("selected notice intention must open its action phase")
    boundary = run.boundaries.order_by("-sequence").first()
    decision = boundary.decisions.get(person=guest)
    read_option = next(option for option in decision.packet["options"]
                       if option["kind"] == "notice_read")
    decision.answer = {"option_id": read_option["id"]}
    decision.status = DecisionRequest.Status.ANSWERED
    decision.save(update_fields=["answer", "status"])
    _apply_boundary(boundary.pk)
    activity = Activity.objects.get(run=run, person=guest, activity_code=ActivityName.READ.value)
    result = _snapshot(run)
    completed_at = run.simulation_time + 60
    guest_state = next(item for item in result["people"] if item["id"] == guest.code)
    guest_state["location_id"] = "reception"
    activity_state = next(item for item in result["activities"] if item["id"] == activity.pk)
    activity_state.update({"status": Activity.Status.COMPLETE, "stage": "service",
                           "route_index": len(activity_state["route"]),
                           "remaining_seconds": 0, "due_at": completed_at})
    result.update({"simulation_time": completed_at,
                   "events": [{"kind": ActivityEventName.COMPLETED.value,
                               "time": completed_at, "person_id": guest.code,
                               "activity_id": activity.pk, "activity_code": ActivityName.READ.value,
                               "location_id": "reception", "outcome": "read"}]})
    return run, guest, notice, decision, activity, result, completed_at

def action_decision_for_intention(run, person, intention_code):
    boundary = freeze_decisions(run, person_codes=[person.code])
    decision = boundary.decisions.get(person=person)
    envelope = decision.packet.get("decision_envelope") or {}
    if envelope.get("phase") == DecisionPhaseName.INTENTION.value:
        option = next((option for option in decision.packet["options"]
                       if option["kind"] == "intention"
                       and option["intention_code"] == intention_code), None)
        if option is None:
            raise AssertionError(
                f"expected intention {intention_code}; candidates="
                f"{[item.get('intention_code') for item in decision.packet['options']]}"
            )
        decision.answer = {"option_id": option["id"]}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        resolved = resolve_decisions(run)
        if not resolved["applied"]:
            raise AssertionError("selected intention boundary must apply")
        result = advance_run(run)
        if result.get("decision_phase") != DecisionPhaseName.ACTION.value:
            raise AssertionError("selected intention must open its action phase")
        boundary = run.boundaries.order_by("-sequence").first()
        decision = boundary.decisions.get(person=person)
    elif (envelope.get("phase") == DecisionPhaseName.ACTION.value
          and envelope.get("active_intention") != intention_code):
        raise AssertionError(
            f"expected active intention {intention_code}; got {envelope.get('active_intention')}"
        )
    return boundary, decision


class RunNoticeApiTests(TestCase):
    def test_ordinary_hotel_does_not_inject_shortage_or_create_notice_task(self):
        run = create_storm_hotel_run(person_count=12, seed=2206, provider="scripted")
        run.simulation_time = INJECTED_BREAKFAST_REPORT_AT
        run.save(update_fields=["simulation_time"])

        advance_run(run)

        self.assertFalse(run.events.filter(
            kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
        ).exists())
        self.assertFalse(run.staff_tasks.filter(
            template_code=StaffWorkName.GUEST_NOTICE_POSTING.value,
        ).exists())

    def test_ordinary_hotel_does_not_offer_breakfast_notice_reading(self):
        run = create_storm_hotel_run(person_count=12, seed=2207, provider="scripted")
        guest = run.people.get(code="guest-001")
        guest.location = run.locations.get(code="reception")
        guest.hunger = 0.9
        guest.save(update_fields=["location", "hunger"])

        boundary = freeze_decisions(run, person_codes=[guest.code])

        options = boundary.decisions.get(person=guest).packet["options"]
        self.assertFalse(any(option["kind"] == "notice_read" for option in options))
        self.assertNotIn("read", run.locations.get(code="reception").activities)

    def test_successful_notice_read_reaches_owner_typed_packet_projection(self):
        run, guest, notice, _, _, result, completed_at = guest_notice_read_fixture(
            seed=2301, notice_text="Breakfast is unavailable until further notice.",
        )
        interpreted = NoticeInterpretationResult(
            best_understanding="Breakfast is not currently available.", uncertainty=0.15,
            provider="ollama", model="qwen3.5:4b", prompt="wording only", fallback_reason="",
            attempts=(NoticeGenerationAttempt(provider="ollama", model="qwen3.5:4b",
                                              status="success", text='{"best_understanding":"..."}'),),
        )
        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.interpret_notice", return_value=interpreted):
            advance_run(run)

        read_event = WorldEvent.objects.get(run=run, kind=NoticeEventName.READ.value,
                                            payload__reader_code=guest.code)
        packet = run.boundaries.order_by("-sequence").first().decisions.get(person=guest).packet
        self.assertEqual(packet.get("notice_interpretations"), {
            "beliefs": [{
                "notice_event_sequence": notice.sequence,
                "read_event_sequence": read_event.sequence,
                "best_understanding": "Breakfast is not currently available.",
                "uncertainty": 0.15,
                "learned_at": completed_at,
                "effective_at": completed_at,
            }],
            "has_older_interpretations": False,
        })

    def test_guest_reads_board_and_learns_only_interpreted_posted_wording(self):
        run, guest, notice, decision, activity, result, completed_at = guest_notice_read_fixture(
            seed=2281, notice_text="Breakfast is unavailable until further notice.",
        )
        self.assertNotIn("Breakfast is unavailable", json.dumps(decision.packet))
        interpreted = NoticeInterpretationResult(
            best_understanding="Breakfast is not currently available.", uncertainty=0.15,
            provider="ollama", model="qwen3.5:4b", prompt="wording only", fallback_reason="",
            attempts=(NoticeGenerationAttempt(provider="ollama", model="qwen3.5:4b",
                                              status="success", text='{"best_understanding":"..."}'),),
        )
        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.interpret_notice", return_value=interpreted) as interpret:
            advance_run(run)

        interpret.assert_called_once_with(
            notice.payload["text"],
            [decision.packet["meal_service_windows"]["breakfast"]["meaning"]],
        )
        read_event = run.events.get(kind=NoticeEventName.READ.value)
        self.assertEqual(read_event.payload["notice_event_sequence"], notice.sequence)
        self.assertNotIn("text", read_event.payload)
        self.assertNotIn("interpretation", read_event.payload)
        self.assertNotIn("failure", read_event.payload)
        self.assertEqual(read_event.causal_event_sequence,
                         run.events.get(kind=ActivityEventName.COMPLETED.value,
                                        payload__activity_id=activity.pk).sequence)
        evidence = Evidence.objects.get(run=run, owner=guest, event=read_event,
                                        predicate="notice_interpretation")
        self.assertEqual(evidence.value["best_understanding"],
                         "Breakfast is not currently available.")
        self.assertEqual(evidence.value["uncertainty"], 0.15)
        self.assertEqual(Evidence.objects.filter(run=run, owner=guest,
                                                 predicate="notice_interpretation").count(), 1)
        current_boundary = run.boundaries.order_by("-sequence").first()
        self.assertFalse(any(option["kind"] == "notice_read"
                             for option in current_boundary.decisions.get(person=guest).packet["options"]))

    def test_overlapping_advance_reuses_claimed_notice_interpretation(self):
        run, guest, notice, decision, activity, result, _ = guest_notice_read_fixture(
            seed=2289, notice_text="Breakfast is unavailable until further notice.",
        )
        nested_errors = []
        advance_errors = []
        nested_advance_attempted = False
        interpretation = NoticeInterpretationResult(
            best_understanding="Breakfast is not currently available.", uncertainty=0.15,
            provider="ollama", model="qwen3.5:4b", prompt="wording only", fallback_reason="",
            attempts=(NoticeGenerationAttempt(provider="ollama", model="qwen3.5:4b",
                                              status="success", text='{"best_understanding":"..."}'),),
        )

        def provider_response(*_args):
            nonlocal nested_advance_attempted
            if not nested_advance_attempted:
                nested_advance_attempted = True
                try:
                    advance_run(run)
                except DecisionError as error:
                    nested_errors.append(error.code)
            return interpretation

        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.interpret_notice", side_effect=provider_response) as interpret:
            try:
                advance_run(run)
            except DecisionError as error:
                advance_errors.append(error.code)

        interpret.assert_called_once()
        self.assertEqual(advance_errors, [])
        self.assertEqual(nested_errors, ["advance_provider_work_in_progress"])
        work = AdvanceProviderWork.objects.get(run=run)
        self.assertEqual(work.status, AdvanceProviderWork.Status.COMPLETED)
        self.assertEqual(run.events.filter(kind=NoticeEventName.READ.value,
                                           payload__reader_code=guest.code).count(), 1)
        self.assertEqual(Evidence.objects.filter(run=run, owner=guest,
                                                 predicate="notice_interpretation").count(), 1)

    def test_completed_provider_work_is_reused_after_restart_before_apply(self):
        run, guest, notice, decision, _, result, _ = guest_notice_read_fixture(
            seed=2290, notice_text="Breakfast is unavailable until further notice.",
        )
        run.refresh_from_db()
        cached_result = json.loads(json.dumps(result))
        cached_result["events"][0]["notice_read_result"] = {
            "reader_code": guest.code,
            "notice_event_sequence": notice.sequence,
            "text": notice.payload["text"],
            "interpretation": {
                "best_understanding": "Breakfast is not currently available.",
                "uncertainty": 0.15, "provider": "ollama", "model": "qwen3.5:4b",
                "prompt": "wording only", "fallback_reason": "", "attempts": [],
            },
            "failure": None,
        }
        AdvanceProviderWork.objects.create(
            run=run, source_revision=run.revision,
            status=AdvanceProviderWork.Status.COMPLETED, result=cached_result,
        )

        run.provider_attempt_contract_version = 1
        run.save(update_fields=["provider_attempt_contract_version"])
        owner_id = uuid4()
        generation = acquire_run_lease(run.pk, owner_id, lease_seconds=300)
        work = AdvanceProviderWork.objects.get(run=run, source_revision=run.revision)
        invocation = ProviderInvocation.objects.create(
            run=run, advance_provider_work=work, source_revision=run.revision,
            ordinal=1, owner_generation=generation, claim_token=str(uuid4()),
            requested_provider="language", status=ProviderInvocation.Status.COMPLETED,
            result_persisted=True, resolution_code="provider_submissions_recorded",
            completed_at=timezone.now(),
        )
        ProviderSubmission.objects.create(
            invocation=invocation, ordinal=1, task=ProviderSubmission.Task.NOTICE_INTERPRETATION,
            provider=ProviderSubmission.Provider.OLLAMA, model_code="notice_local_qwen3_v1",
            status=ProviderSubmission.Status.ANSWERED, completed_at=timezone.now(),
        )

        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.interpret_notice") as interpret:
            advance_run(run, owner_id=owner_id, fencing_generation=generation)

        interpret.assert_not_called()
        self.assertEqual(run.events.filter(kind=NoticeEventName.READ.value,
                                           payload__reader_code=guest.code).count(), 1)
        evidence = Evidence.objects.get(run=run, owner=guest, predicate="notice_interpretation")
        self.assertEqual(evidence.value["best_understanding"],
                         "Breakfast is not currently available.")

    def test_empty_board_has_no_read_option_or_read_event(self):
        run, guest, notice, _, _, result, _ = guest_notice_read_fixture(seed=2282, notice_text=None)
        self.assertIsNone(notice)

        boundary = run.boundaries.order_by("-sequence").first()
        self.assertFalse(any(option["kind"] == "notice_read"
                             for option in boundary.decisions.get(person=guest).packet["options"]))
        self.assertFalse(run.events.filter(kind=NoticeEventName.READ.value,
                                           payload__reader_code=guest.code).exists())
        self.assertFalse(Evidence.objects.filter(run=run, owner=guest,
                                                 predicate="notice_interpretation").exists())

    def test_read_at_same_boundary_as_post_sees_pre_boundary_board_state(self):
        run, guest, notice, decision, _, result, _ = guest_notice_read_fixture(
            seed=2284, notice_text="The frozen notice remains the selected source.",
        )
        later_notice = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time,
            kind=NoticeEventName.POSTED.value, actors=["staff-manager"],
            location=run.locations.get(code="reception"),
            payload={"board_id": "reception-information-board", "audience": "guests",
                     "notice_id": "later-notice", "text": "A newer notice."},
        )
        result["events"].append({
            "kind": StaffWorkEventName.COMPLETED.value,
            "time": result["simulation_time"], "person_id": "staff-manager",
            "task_id": "notice:simultaneous-post", "notice_result": {"text": "Breakfast is closed."},
        })

        with patch("world.services.interpret_notice", return_value=NoticeInterpretationResult(
                best_understanding="The frozen notice remains the selected source.", uncertainty=0.1,
                provider="fake", model="test", prompt="", fallback_reason="", attempts=())) as interpret:
            _prepare_completed_notice_interpretations(run, result)

        breakfast_meaning = decision.packet["meal_service_windows"]["breakfast"]["meaning"]
        interpret.assert_called_once_with(
            "The frozen notice remains the selected source.", [breakfast_meaning],
        )
        read = result["events"][0]["notice_read_result"]
        self.assertEqual(read["notice_event_sequence"], notice.sequence)
        self.assertEqual(read["text"], "The frozen notice remains the selected source.")
        self.assertGreater(later_notice.sequence, notice.sequence)

    def test_reception_notice_read_activity_completes_in_the_real_engine(self):
        run, guest, _, _, activity, _, _ = guest_notice_read_fixture(
            seed=2285, notice_text="Breakfast is unavailable.",
        )
        state = _snapshot(run)
        for _ in range(10):
            state = advance_to_next_boundary(state)
            activity_state = next(item for item in state["activities"] if item["id"] == activity.pk)
            if activity_state["status"] in (Activity.Status.COMPLETE, Activity.Status.FAILED):
                break

        self.assertEqual(activity_state["status"], Activity.Status.COMPLETE)
        self.assertTrue(any(event.get("activity_id") == activity.pk
                            and event["kind"] == ActivityEventName.COMPLETED.value
                            for event in state["events"]))

    def test_guest_with_owner_scoped_failed_meal_experience_can_choose_board_read(self):
        run = create_storm_hotel_run(person_count=12, seed=2286, provider="scripted",
                                     scenario=INJECTED_BREAKFAST_REPORT_SCENARIO)
        guest = run.people.get(code="guest-001")
        guest.location = run.locations.get(code="reception")
        guest.hunger = 0.0
        guest.intention = ""
        guest.save(update_fields=["location", "hunger", "intention"])
        failed_attempt = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind=ActivityEventName.FAILED.value,
            actors=[guest.code], location=run.locations.get(code="restaurant"),
            payload={"activity_code": ActivityName.EAT.value,
                     "reason_code": "meal_service_unavailable"},
        )
        Evidence.objects.create(
            run=run, owner=guest, event=failed_attempt, subject_kind="event",
            subject_code=f"activity:{failed_attempt.sequence}",
            predicate=EvidencePredicate.ACTIVITY_OUTCOME.value,
            value={"activity_code": ActivityName.EAT.value, "outcome": "failed",
                   "reason_code": "meal_service_unavailable"},
            kind=EvidenceKind.OBSERVED.value, source="test_guest_experience",
            learned_at=run.simulation_time, effective_at=run.simulation_time,
        )
        posted_notice = WorldEvent.objects.create(
            run=run, sequence=failed_attempt.sequence + 1,
            simulation_time=run.simulation_time, kind=NoticeEventName.POSTED.value,
            actors=["staff-manager"], location=run.locations.get(code="reception"),
            payload={"board_id": "reception-information-board", "audience": "guests",
                     "notice_id": "meal-service-status", "text": "Breakfast service is unavailable."},
        )

        _, guest_decision = action_decision_for_intention(
            run, guest, IntentionName.HANDLE_NOTICE.value,
        )
        guest_options = guest_decision.packet["options"]

        reads = [option for option in guest_options if option["kind"] == "notice_read"]
        self.assertEqual(len(reads), 1)
        self.assertEqual(reads[0]["posted_event_sequence"], posted_notice.sequence)
        self.assertEqual(reads[0]["reason_code"], "service_cause_or_reopening_uncertain")

    def test_guest_without_reception_board_knowledge_cannot_choose_to_read_it(self):
        run = create_storm_hotel_run(person_count=12, seed=2288, provider="scripted")
        guest = run.people.get(code="guest-001")
        guest.hunger = 0.9
        guest.known_location_codes = [code for code in guest.known_location_codes
                                      if code != "reception"]
        guest.save(update_fields=["hunger", "known_location_codes"])
        WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind=NoticeEventName.POSTED.value,
            actors=["staff-manager"], location=run.locations.get(code="reception"),
            payload={"board_id": "reception-information-board", "audience": "guests",
                     "notice_id": "known-board-only", "text": "Breakfast is unavailable."},
        )

        boundary = freeze_decisions(run, person_codes=[guest.code])

        self.assertFalse(any(option["kind"] == "notice_read"
                             for option in boundary.decisions.get(person=guest).packet["options"]))

    def test_manager_can_meet_grounded_need_then_reconsider_available_notice_task(self):
        run = create_storm_hotel_run(person_count=12, seed=2287, provider="scripted",
                                     scenario=INJECTED_BREAKFAST_REPORT_SCENARIO)
        run.simulation_time = INJECTED_BREAKFAST_REPORT_AT
        run.save(update_fields=["simulation_time"])
        manager = run.people.get(code="staff-manager")
        manager.location = run.locations.get(code="lounge")
        manager.thirst = 0.9
        manager.intention = ""
        manager.save(update_fields=["location", "thirst", "intention"])
        restaurant = run.locations.get(code="restaurant")
        closure = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=INJECTED_BREAKFAST_STOCKOUT_AT,
            kind=ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
            location=restaurant, payload={"effective_at": INJECTED_BREAKFAST_STOCKOUT_AT},
        )
        report = WorldEvent.objects.create(
            run=run, sequence=closure.sequence + 1, simulation_time=INJECTED_BREAKFAST_REPORT_AT,
            kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
            actors=["staff-head-chef", manager.code], location=run.locations.get(code="manager-office"),
            causal_event_sequence=closure.sequence,
            payload={"claims": {"restaurant_meal_service_unavailable": True,
                                "head_chef_reported_food_shortage": True,
                                "reopening_time_unknown": True}},
        )
        Evidence.objects.create(
            run=run, owner=manager, event=report, subject_kind="world", subject_code="restaurant",
            predicate="restaurant_meal_service_report",
            value=report.payload["claims"], kind=EvidenceKind.REPORTED.value,
            source="head_chef_report", learned_at=INJECTED_BREAKFAST_REPORT_AT,
            effective_at=INJECTED_BREAKFAST_STOCKOUT_AT,
        )
        task = StaffTask.objects.create(
            run=run, code="notice:defer-for-water", template_code=StaffWorkName.GUEST_NOTICE_POSTING.value,
            status=StaffTask.Status.AVAILABLE, target=run.locations.get(code="reception"),
            available_at=INJECTED_BREAKFAST_REPORT_AT,
            expires_at=INJECTED_BREAKFAST_REPORT_AT + 3_600, causal_event=report,
        )

        first_boundary, first_decision = action_decision_for_intention(
            run, manager, IntentionName.GET_WATER.value,
        )
        water = next(option for option in first_decision.packet["options"]
                     if option.get("activity_code") == ActivityName.DRINK_WATER.value)
        first_decision.answer = {"option_id": water["id"]}
        first_decision.status = DecisionRequest.Status.ANSWERED
        first_decision.save(update_fields=["answer", "status"])
        self.assertTrue(resolve_decisions(run)["applied"])

        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        advance_run(run)
        resumed_boundary, resumed_decision = action_decision_for_intention(
            run, manager, IntentionName.DO_WORK.value,
        )
        resumed_options = resumed_decision.packet["options"]

        self.assertTrue(any(option.get("task_id") == task.code
                            and option.get("action") == "accept"
                            and option.get("kind") == "task"
                            for option in resumed_options),
                        msg=f"expected task action for {task.code}; options={resumed_options}")
        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)

    def test_failed_notice_interpretation_preserves_read_without_guessing_knowledge(self):
        run, guest, notice, _, _, result, _ = guest_notice_read_fixture(
            seed=2283, notice_text="Breakfast service is unavailable.",
        )
        failure = NoticeGenerationError(
            prompt="raw wording plus reader facts", fallback_reason="local_invalid_json",
            attempts=(NoticeGenerationAttempt(provider="ollama", model="qwen3.5:4b",
                                              status="invalid", error_code="invalid_interpretation_json"),
                      NoticeGenerationAttempt(provider="openrouter", model="qwen/qwen3.5-9b",
                                              status="failed", error_code="provider_error")),
        )

        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.interpret_notice", side_effect=failure):
            advance_run(run)

        read_event = run.events.get(kind=NoticeEventName.READ.value)
        self.assertEqual(read_event.payload["notice_event_sequence"], notice.sequence)
        self.assertNotIn("text", read_event.payload)
        self.assertNotIn("interpretation", read_event.payload)
        self.assertNotIn("failure", read_event.payload)
        self.assertFalse(Evidence.objects.filter(run=run, owner=guest,
                                                 predicate="notice_interpretation").exists())

    def test_ambiguous_notice_interpretation_fails_boundary_work_for_operator_recovery(self):
        run, _guest, _notice, _, _, result, _ = guest_notice_read_fixture(
            seed=2284, notice_text="Breakfast service is unavailable.",
        )
        failure = NoticeGenerationError(
            prompt="reader text and context", fallback_reason="hosted_ambiguous_delivery",
            attempts=(NoticeGenerationAttempt(provider="openrouter", model="qwen/qwen3.5-9b",
                                              status="failed", error_code="provider_error"),),
            ambiguous=True,
        )
        activity = Activity.objects.get(run=run, activity_code=ActivityName.READ.value)
        result["events"] = [{
            "kind": ActivityEventName.COMPLETED.value,
            "activity_id": activity.pk,
            "person_id": activity.person.code,
            "time": run.simulation_time + 60,
        }]
        self.assertTrue(_advance_has_notice_provider_work(run, result))
        run.refresh_from_db()
        source_revision = run.revision

        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.interpret_notice", side_effect=failure), \
                patch("world.services._selected_intentions_requiring_action", return_value={}):
            with self.assertRaises(NoticeGenerationError):
                advance_run(run)

        work = AdvanceProviderWork.objects.get(run=run, source_revision=source_revision)
        self.assertEqual(work.status, AdvanceProviderWork.Status.FAILED)
        self.assertEqual(Run.objects.get(pk=run.pk).revision, source_revision)

    def test_hidden_breakfast_outage_does_not_change_guest_options_or_knowledge(self):
        ordinary = create_storm_hotel_run(
            person_count=12, seed=2203, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        outage = create_storm_hotel_run(
            person_count=12, seed=2203, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        simulation_time = INJECTED_BREAKFAST_STOCKOUT_AT + 5 * 60
        ordinary.simulation_time = simulation_time
        outage.simulation_time = simulation_time
        ordinary.save(update_fields=["simulation_time"])
        outage.save(update_fields=["simulation_time"])
        outage.events.create(
            sequence=outage.events.order_by("-sequence").first().sequence + 1,
            simulation_time=INJECTED_BREAKFAST_STOCKOUT_AT,
            kind=ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
            actors=[], location=outage.locations.get(code="restaurant"),
            payload={"service_code": "restaurant_guest_meals", "effective_at": INJECTED_BREAKFAST_STOCKOUT_AT},
        )
        ordinary_guest = ordinary.people.get(code="guest-001")
        outage_guest = outage.people.get(code="guest-001")
        ordinary_guest.hunger = outage_guest.hunger = 0.9
        ordinary_guest.save(update_fields=["hunger"])
        outage_guest.save(update_fields=["hunger"])

        ordinary_decision = freeze_decisions(ordinary, person_codes=[ordinary_guest.code]).decisions.get(
            person=ordinary_guest)
        outage_decision = freeze_decisions(outage, person_codes=[outage_guest.code]).decisions.get(
            person=outage_guest)

        self.assertEqual(ordinary_decision.packet["options"], outage_decision.packet["options"])
        self.assertEqual(ordinary_decision.packet["known_evidence"], outage_decision.packet["known_evidence"])
        self.assertTrue(any(option.get("kind") == "intention"
                            and option.get("intention_code") == IntentionName.OBTAIN_FOOD.value
                            for option in outage_decision.packet["options"]))
        self.assertNotIn(ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
                         json.dumps(outage_decision.packet))

    def test_actual_guest_outage_attempt_fails_without_order_and_teaches_only_that_guest(self):
        run = create_storm_hotel_run(
            person_count=13, seed=2204, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        run.simulation_time = INJECTED_BREAKFAST_STOCKOUT_AT + 5 * 60
        run.save(update_fields=["simulation_time"])
        guest = run.people.get(code="guest-001")
        other_guest = run.people.get(code="guest-002")
        restaurant = run.locations.get(code="restaurant")
        guest.location = restaurant
        guest.save(update_fields=["location"])
        activity = Activity.objects.create(
            run=run, person=guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.RUNNING,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value,
            created_sequence=run.activities.count() + 1,
            started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600,
            service_window_code=MealWindowName.BREAKFAST.value, open_token=guest.code,
        )
        WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=INJECTED_BREAKFAST_STOCKOUT_AT,
            kind=ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
            location=restaurant,
            payload={"service_code": "restaurant_guest_meals", "effective_at": INJECTED_BREAKFAST_STOCKOUT_AT},
        )

        advance_run(run)

        failed = WorldEvent.objects.get(run=run, kind=ActivityEventName.FAILED.value,
                                        payload__activity_id=activity.pk)
        owner_evidence = Evidence.objects.get(run=run, owner=guest, event=failed,
                                              predicate=EvidencePredicate.ACTIVITY_OUTCOME.value)
        self.assertEqual(owner_evidence.value["reason_code"], "meal_service_unavailable")
        self.assertNotIn("food", json.dumps(owner_evidence.value).casefold())
        self.assertNotIn("reopen", json.dumps(owner_evidence.value).casefold())
        self.assertFalse(Evidence.objects.filter(run=run, owner=other_guest, event=failed).exists())
        self.assertFalse(MealRequest.objects.filter(activity=activity).exists())
        self.assertFalse(run.events.filter(kind=MealServiceEventName.ORDER_PLACED.value,
                                           payload__activity_id=activity.pk).exists())

    def test_report_offers_current_notice_distribution_and_legacy_task_path_remains_usable(self):
        run = create_storm_hotel_run(
            person_count=12, seed=2205, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        # This test covers the injected outage-to-report path, not every
        # activity in the preceding day. Start just before the real scheduled
        # closure so the engine still persists the closure, linked chef report,
        # manager evidence, and claim offer in their natural order.
        run.simulation_time = INJECTED_BREAKFAST_STOCKOUT_AT - 60
        run.save(update_fields=["simulation_time"])
        freeze_decisions(run)

        # Advancing through the scenario can complete unrelated notice work
        # before the report boundary. Keep this test independent of local
        # models and hosted credentials; the targeted generation behavior is
        # asserted explicitly below.
        fixture_notice = NoticeGenerationResult(
            text="A deterministic fixture notice.", provider="fixture", model="fixture",
            prompt="fixture", fallback_reason="", attempts=(),
        )
        generation_patch = patch("world.services.generate_notice", return_value=fixture_notice)
        generation_patch.start()
        self.addCleanup(generation_patch.stop)
        distribution_patch = patch(
            "world.services.generate_notice_distribution",
            side_effect=lambda mode, assignments, **kwargs: {
                board_id: NoticeCompositionResult(
                    text=" ".join(
                        NOTICE_CLAIM_PHRASES[claim_id][next(iter(NOTICE_CLAIM_PHRASES[claim_id]))]
                        for claim_id in claim_ids
                    ),
                    phrase_ids=tuple(
                        next(iter(NOTICE_CLAIM_PHRASES[claim_id]))
                        for claim_id in claim_ids
                    ),
                    provider="fixture", model="fixture", prompt="fixture",
                    fallback_reason="", attempts=(),
                )
                for board_id, claim_ids in assignments
            },
        )
        distribution_patch.start()
        self.addCleanup(distribution_patch.stop)

        last_resolution_time = None
        same_time_resolution_count = 0
        for _ in range(500):
            run.refresh_from_db()
            if run.simulation_time >= INJECTED_BREAKFAST_REPORT_AT:
                break
            boundary = run.boundaries.order_by("-sequence").first()
            if boundary is not None and boundary.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
                if run.simulation_time == last_resolution_time:
                    same_time_resolution_count += 1
                else:
                    last_resolution_time = run.simulation_time
                    same_time_resolution_count = 1
                if same_time_resolution_count > 25:
                    latest = run.boundaries.order_by("-sequence").first()
                    pending_context = {
                        "boundary": latest.sequence,
                        "status": latest.status,
                        "requests": list(latest.decisions.values("person__code", "status", "answer")),
                    }
                    self.fail(f"Report-path boundary did not advance after 25 resolutions: {pending_context}")
                resolved = resolve_decisions(run)
                self.assertTrue(resolved["applied"])
                run.refresh_from_db()
                boundary = run.boundaries.order_by("-sequence").first()
                if boundary is not None and boundary.status not in (Boundary.Status.APPLIED,
                                                                       Boundary.Status.STALE):
                    continue
            try:
                advance_run(run)
            except DecisionError as exc:
                latest = run.boundaries.order_by("-sequence").first()
                self.fail(
                    f"Report-path advance rejected at t={run.simulation_time}: {exc.code}; "
                    f"latest_boundary={None if latest is None else (latest.sequence, latest.status)}"
                )
            last_resolution_time = None
            same_time_resolution_count = 0
        else:
            self.fail("The real engine did not reach the injected next-day report boundary")

        self.assertEqual(run.simulation_time, INJECTED_BREAKFAST_REPORT_AT)
        shift_start = next(event for event in run.events.filter(kind="staff_shift_started")
                           if "staff-manager" in event.actors)
        report_event = run.events.get(kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value)
        self.assertLess(shift_start.simulation_time, report_event.simulation_time)
        self.assertEqual(report_event.causal_event_sequence,
                         run.events.get(kind=ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value).sequence)
        manager = run.people.get(code="staff-manager")
        evidence = Evidence.objects.get(
            run=run, owner=manager, event=report_event,
            predicate="restaurant_meal_service_report",
        )
        self.assertEqual(evidence.kind, EvidenceKind.REPORTED.value)
        self.assertEqual(evidence.source, "head_chef_report")
        self.assertEqual(evidence.learned_at, INJECTED_BREAKFAST_REPORT_AT)
        self.assertEqual(evidence.effective_at, INJECTED_BREAKFAST_STOCKOUT_AT)
        self.assertEqual(evidence.value, report_event.payload["claims"])
        self.assertEqual(Evidence.objects.filter(event=report_event).count(), 1)

        report_boundary, manager_decision = action_decision_for_intention(
            run, manager, IntentionName.HANDLE_NOTICE.value,
        )
        self.assertIsNotNone(manager_decision,
                             "the report recipient should receive a notice-distribution decision")
        distribution_options = [option for option in manager_decision.packet["options"]
                                if option.get("kind") == "notice_distribution"]
        self.assertTrue(distribution_options)
        self.assertTrue(all(option["source_report_event_sequence"] == report_event.sequence
                            for option in distribution_options))
        self.assertTrue(any(
            any(assignment["board_id"] == "reception-information-board"
                for assignment in option["board_assignments"])
            for option in distribution_options
        ))
        self.assertFalse(any(
            option.get("kind") == "notice_distribution"
            for decision in report_boundary.decisions.exclude(person=manager)
            for option in decision.packet["options"]
        ))

        # The former report test assumed a demand-driven legacy StaffTask was
        # created automatically. Current code uses typed notice distributions;
        # seed a legacy task explicitly here to retain its separate lifecycle
        # and provider-failure coverage without asserting obsolete creation.
        report_boundary.status = Boundary.Status.STALE
        report_boundary.save(update_fields=["status"])
        task = StaffTask.objects.create(
            run=run, code="notice:legacy-compatibility", template_code=StaffWorkName.GUEST_NOTICE_POSTING.value,
            status=StaffTask.Status.AVAILABLE, target=run.locations.get(code="reception"),
            available_at=run.simulation_time, expires_at=run.simulation_time + 3_600,
            causal_event=report_event,
        )
        legacy_boundary = freeze_decisions(
            run, person_codes=[manager.code], decision_phase_enabled=False,
        )
        manager_decision = legacy_boundary.decisions.get(person=manager)
        notice_options = [option for option in manager_decision.packet["options"]
                          if option.get("task_code") == StaffWorkName.GUEST_NOTICE_POSTING.value
                          and option.get("action") == "accept"]
        self.assertEqual({option["communication_intent"] for option in notice_options},
                         {item.value for item in NoticeIntentName})
        self.assertEqual({option["task_id"] for option in notice_options}, {task.code})
        self.assertIn("restaurant_meal_service_report",
                      json.dumps(manager_decision.packet["known_evidence"]))

        chosen = next(option for option in notice_options
                      if option["communication_intent"] == NoticeIntentName.STATUS_AND_SOURCE.value)
        manager_decision.answer = {"option_id": chosen["id"]}
        manager_decision.status = DecisionRequest.Status.ANSWERED
        manager_decision.save(update_fields=["answer", "status"])
        _apply_boundary(manager_decision.boundary_id)

        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, manager.pk)
        self.assertEqual(task.causal_event.payload["communication_intent"],
                         NoticeIntentName.STATUS_AND_SOURCE.value)
        self.assertEqual(task.causal_event.payload["claim_ids"], [
            "restaurant_meal_service_unavailable", "head_chef_reported_food_shortage",
        ])
        self.assertEqual(task.causal_event.causal_event_sequence, report_event.sequence)

        activity = task.activities.get(status=Activity.Status.RUNNING)
        base_result = {
            "simulation_time": run.simulation_time + 900,
            "staff_tasks": [{"id": task.code, "status": "complete", "owner_person_id": None,
                             "completed_at": run.simulation_time + 900}],
            "activities": [{"id": activity.pk, "status": "complete", "stage": "service",
                            "duration_seconds": activity.duration_seconds,
                            "remaining_seconds": 0, "open_token": None,
                            "completed_at": run.simulation_time + 900}],
            "events": [{"kind": StaffWorkEventName.COMPLETED.value,
                         "time": run.simulation_time + 900, "person_id": manager.code,
                         "activity_id": activity.pk, "task_id": task.code,
                         "task_code": StaffWorkName.GUEST_NOTICE_POSTING.value,
                         "communication_intent": chosen["communication_intent"],
                         "outcome": "notice complete", "location_id": "reception"}],
        }
        before_generation_time = run.simulation_time
        generation = NoticeGenerationResult(
            text="Breakfast is unavailable. The Head Chef reports a shortage.",
            provider="ollama", model="qwen3.5:4b", prompt="selected claims only",
            fallback_reason="",
            attempts=(NoticeGenerationAttempt(provider="ollama", model="qwen3.5:4b",
                                              status="success", text="Breakfast is unavailable."),),
        )
        with patch("world.services.generate_notice", return_value=generation) as generate:
            generated_result = json.loads(json.dumps(base_result))
            _prepare_completed_notice_generation(run, generated_result)
        self.assertEqual(run.simulation_time, before_generation_time)
        self.assertEqual(generate.call_args.args[0], [
            "The restaurant cannot serve breakfast.",
            "The kitchen has run out of food.",
        ])
        self.assertEqual(generated_result["events"][0]["notice_result"]["model"], "qwen3.5:4b")

        failure = NoticeGenerationError(
            prompt="selected claims only", fallback_reason="local_provider_error;hosted_provider_error",
            attempts=(NoticeGenerationAttempt(provider="ollama", model="qwen3.5:4b",
                                              status="failed", error_code="provider_error"),),
        )
        failed_result = json.loads(json.dumps(base_result))
        with patch("world.services.generate_notice", side_effect=failure):
            _prepare_completed_notice_generation(run, failed_result)
        self.assertEqual(failed_result["staff_tasks"][0]["status"], "paused")
        self.assertEqual(failed_result["staff_tasks"][0]["owner_person_id"], manager.code)
        self.assertEqual(failed_result["activities"][0]["status"], Activity.Status.INTERRUPTED)
        self.assertEqual(failed_result["events"][0]["kind"], StaffWorkEventName.PAUSED.value)
        self.assertEqual(failed_result["events"][1]["kind"], NoticeEventName.GENERATION_FAILED.value)

        ambiguous_failure = NoticeGenerationError(
            prompt="selected claims only", fallback_reason="local_ambiguous_delivery",
            attempts=(NoticeGenerationAttempt(provider="ollama", model="qwen3.5:4b",
                                              status="failed", error_code="provider_error"),),
            ambiguous=True,
        )
        ambiguous_result = json.loads(json.dumps(base_result))
        with patch("world.services.generate_notice", side_effect=ambiguous_failure):
            with self.assertRaises(NoticeGenerationError):
                _prepare_completed_notice_generation(run, ambiguous_result)
        self.assertEqual(ambiguous_result["events"][0]["kind"], StaffWorkEventName.COMPLETED.value)

        engine_result = json.loads(json.dumps(_snapshot(run)))
        completed_at = run.simulation_time + 900
        manager_state = next(item for item in engine_result["people"] if item["id"] == manager.code)
        manager_state["location_id"] = "reception"
        task_state = next(item for item in engine_result["staff_tasks"] if item["id"] == task.code)
        task_state.update({"status": "complete", "owner_person_id": None,
                           "completed_at": completed_at, "review_at": None,
                           "review_decision_id": None})
        activity_state = next(item for item in engine_result["activities"]
                              if item["id"] == activity.pk)
        activity_state.update({"status": Activity.Status.COMPLETE, "stage": "service",
                               "route_index": len(activity_state["route"]),
                               "remaining_seconds": 0, "due_at": completed_at})
        engine_result.update({"simulation_time": completed_at,
                              "events": [{"kind": StaffWorkEventName.COMPLETED.value,
                                          "time": completed_at, "person_id": manager.code,
                                          "activity_id": activity.pk, "task_id": task.code,
                                          "task_code": StaffWorkName.GUEST_NOTICE_POSTING.value,
                                          "communication_intent": chosen["communication_intent"],
                                          "outcome": "The manager's guest notice was posted at reception.",
                                          "location_id": "reception"}]})

        failed_engine_result = json.loads(json.dumps(engine_result))
        with patch("world.services.advance_to_next_boundary", return_value=failed_engine_result), \
                patch("world.services.generate_notice", side_effect=failure):
            advance_run(run)

        run.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.PAUSED)
        self.assertEqual(task.owner_id, manager.pk)
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        self.assertFalse(run.events.filter(kind=NoticeEventName.POSTED.value).exists())
        self.assertTrue(run.events.filter(kind=NoticeEventName.GENERATION_FAILED.value,
                                          payload__task_id=task.code).exists())

        retry_boundary = run.boundaries.order_by("-sequence").first()
        retry_boundary.status = Boundary.Status.STALE
        retry_boundary.save(update_fields=["status"])
        # This part retains coverage of the legacy task-resume adapter.
        retry_boundary = freeze_decisions(run, decision_phase_enabled=False)
        retry_decisions = list(retry_boundary.decisions.select_related("person"))
        retry_manager_decision = next(item for item in retry_decisions if item.person_id == manager.pk)
        resume = next(option for option in retry_manager_decision.packet["options"]
                      if option.get("task_id") == task.code and option.get("action") == "resume")
        for decision in retry_decisions:
            option = (resume if decision.person_id == manager.pk else decision.packet["options"][0])
            decision.answer = {"option_id": option["id"]}
            decision.status = DecisionRequest.Status.ANSWERED
            decision.save(update_fields=["answer", "status"])
        self.assertEqual(_apply_boundary(retry_boundary.pk), 1)
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, manager.pk)
        self.assertEqual(activity.status, Activity.Status.RUNNING)

        engine_result = json.loads(json.dumps(_snapshot(run)))
        completed_at = run.simulation_time + 900
        manager_state = next(item for item in engine_result["people"] if item["id"] == manager.code)
        manager_state["location_id"] = "reception"
        task_state = next(item for item in engine_result["staff_tasks"] if item["id"] == task.code)
        task_state.update({"status": "complete", "owner_person_id": None,
                           "completed_at": completed_at, "review_at": None,
                           "review_decision_id": None})
        activity_state = next(item for item in engine_result["activities"]
                              if item["id"] == activity.pk)
        activity_state.update({"status": Activity.Status.COMPLETE, "stage": "service",
                               "route_index": len(activity_state["route"]),
                               "remaining_seconds": 0, "due_at": completed_at})
        engine_result.update({"simulation_time": completed_at,
                              "events": [{"kind": StaffWorkEventName.COMPLETED.value,
                                          "time": completed_at, "person_id": manager.code,
                                          "activity_id": activity.pk, "task_id": task.code,
                                          "task_code": StaffWorkName.GUEST_NOTICE_POSTING.value,
                                          "communication_intent": chosen["communication_intent"],
                                          "outcome": "The manager's guest notice was posted at reception.",
                                          "location_id": "reception"}]})
        before_generation_time = run.simulation_time
        with patch("world.services.advance_to_next_boundary", return_value=engine_result), \
                patch("world.services.generate_notice", return_value=generation) as generate:
            advance_run(run)

        self.assertEqual(generate.call_count, 1)
        run.refresh_from_db()
        self.assertEqual(run.simulation_time, completed_at)
        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.COMPLETE)
        posted = run.events.get(kind=NoticeEventName.POSTED.value)
        completion = run.events.get(kind=StaffWorkEventName.COMPLETED.value,
                                     payload__task_id=task.code)
        self.assertEqual(posted.payload["text"], generation.text)
        self.assertEqual(posted.payload["claim_ids"], task.causal_event.payload["claim_ids"])
        self.assertEqual(posted.payload["source_event_sequence"], report_event.sequence)
        self.assertEqual(posted.location.code, "reception")
        self.assertEqual(posted.causal_event_sequence, completion.sequence)

        pending_boundary = run.boundaries.order_by("-sequence").first()
        if pending_boundary.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
            resolve_decisions(run)
        advance_run(run)
        run.refresh_from_db()
        self.assertGreater(run.simulation_time, completed_at)
        manager.refresh_from_db()
        activity.refresh_from_db()
        newer_state = {
            "simulation_time": run.simulation_time,
            "revision": run.revision,
            "manager_location": manager.location_id,
            "manager_hunger": manager.hunger,
            "activity_status": activity.status,
            "activity_remaining": activity.remaining_seconds,
            "task_status": task.status,
        }
        with patch("world.services.advance_to_next_boundary", return_value=engine_result), \
                patch("world.services.generate_notice") as replay_generate:
            replay_result = advance_run(run)

        replay_generate.assert_not_called()
        run.refresh_from_db()
        manager.refresh_from_db()
        activity.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual({
            "simulation_time": run.simulation_time,
            "revision": run.revision,
            "manager_location": manager.location_id,
            "manager_hunger": manager.hunger,
            "activity_status": activity.status,
            "activity_remaining": activity.remaining_seconds,
            "task_status": task.status,
        }, newer_state)
        self.assertTrue(replay_result["replayed"])
        self.assertEqual(replay_result["event_count"], 0)
        self.assertEqual(run.events.filter(kind=NoticeEventName.POSTED.value,
                                           payload__task_id=task.code).count(), 1)
        self.assertEqual(run.events.filter(kind=StaffWorkEventName.COMPLETED.value,
                                           payload__task_id=task.code).count(), 1)
