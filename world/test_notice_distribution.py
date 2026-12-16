from django.db import IntegrityError
from django.db.models import Max
from django.test import TestCase
from unittest.mock import patch

from world.codex import (NoticeAudience, NoticeBoardId, NoticeDistributionMode,
                         NoticeEventName, NoticeDistributionOption,
                         NoticeReadOption, ActivityEventName, ActivityName,
                         DecisionPhaseName, IntentionName, ActivityStageName,
                         ScenarioEventName)
from world.communication import NoticeCompositionResult, NoticeInterpretationResult
from world.knowledge import EvidencePredicate
from world.models import (Activity, Boundary, DecisionRequest, Evidence,
                          NoticeBoardPost, Person, WorldEvent)
from world.scenario import (INJECTED_BREAKFAST_REPORT_SCENARIO,
                            create_storm_hotel_run)
from world.services import (_apply_boundary, _notice_observations_for_people,
                            _record_candidate_notice_observations,
                            _record_typed_notice_observations, advance_run,
                            _notice_interpretations_for_people, _snapshot,
                            freeze_decisions)


class ManagerNoticeDistributionTests(TestCase):
    claims = {
        "restaurant_meal_service_unavailable": True,
        "head_chef_reported_food_shortage": True,
        "reopening_time_unknown": True,
    }

    def _manager_report(self, run, manager):
        sequence = run.events.aggregate(value=Max("sequence"))["value"] + 1
        report = WorldEvent.objects.create(
            run=run, sequence=sequence, simulation_time=run.simulation_time,
            kind=ScenarioEventName.HEAD_CHEF_REPORTED_FOOD_STOCKOUT.value,
            actors=[manager.code], location=run.locations.get(code="restaurant"),
            payload={"reporter_code": "staff-head-chef", "recipient_code": manager.code,
                     "claims": self.claims},
        )
        Evidence.objects.create(
            run=run, owner=manager, event=report, subject_kind="world",
            subject_code="restaurant", predicate="restaurant_meal_service_report",
            value=self.claims, kind="reported", source=report.kind,
            learned_at=run.simulation_time, effective_at=run.simulation_time,
        )
        return report

    def _action_decision(self, run, person):
        boundary = freeze_decisions(run, person_codes=[person.code],
                                    decision_phase_enabled=True)
        decision = boundary.decisions.get(person=person)
        envelope = decision.packet.get("decision_envelope") or {}
        if envelope.get("phase") == DecisionPhaseName.INTENTION.value:
            intention = next((item for item in decision.packet["options"]
                              if item.get("kind") == "intention"
                              and item.get("intention_code") == IntentionName.HANDLE_NOTICE.value), None)
            if intention is None:
                raise AssertionError("notice work must be offered as a feasible intention")
            decision.answer = {"option_id": intention["id"]}
            decision.status = DecisionRequest.Status.ANSWERED
            decision.save(update_fields=["answer", "status"])
            _apply_boundary(boundary.pk)
            result = advance_run(run)
            if result.get("decision_phase") != DecisionPhaseName.ACTION.value:
                raise AssertionError("selected notice intention must open an action decision")
            boundary = run.boundaries.order_by("-sequence").first()
            decision = boundary.decisions.get(person=person)
        self.assertEqual(
            (decision.packet.get("decision_envelope") or {}).get("phase"),
            DecisionPhaseName.ACTION.value,
        )
        return boundary, decision

    def _choose_and_publish(self, run, manager, report, board_ids):
        boundary, decision = self._action_decision(run, manager)
        options = [NoticeDistributionOption.model_validate(item)
                   for item in decision.packet["options"]
                   if item.get("kind") == "notice_distribution"]
        selected = next(option for option in options
                        if option.mode == (NoticeDistributionMode.PER_BOARD if len(board_ids) > 1
                                           else NoticeDistributionMode.MIRROR)
                        and [item.board_id.value for item in option.board_assignments] == board_ids)
        decision.answer = {"option_id": selected.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.pk)

        def compose(_mode, assignments, *, board_audiences=None, **_kwargs):
            return {
                board_id: NoticeCompositionResult(
                    text=f"Approved notice for {board_id}.",
                    phrase_ids=("status.breakfast_unavailable",),
                    provider="fake", model="test", prompt="", fallback_reason="", attempts=(),
                ) for board_id, _claim_ids in assignments
            }

        with patch("world.services.generate_notice_distribution", side_effect=compose):
            advance_run(run)
        return list(NoticeBoardPost.objects.filter(run=run).order_by("board_id"))

    def test_manager_distribution_persists_exact_board_set_and_private_text(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49001, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        guest = run.people.get(code="guest-001")
        guest.location = run.locations.get(code="reception")
        guest.hunger = 0.9
        guest.save(update_fields=["location", "hunger"])
        report = self._manager_report(run, manager)

        posts = self._choose_and_publish(
            run, manager, report,
            [NoticeBoardId.RECEPTION.value, NoticeBoardId.STAFFROOM.value],
        )

        self.assertEqual({post.board_id for post in posts}, {
            NoticeBoardId.RECEPTION.value, NoticeBoardId.STAFFROOM.value,
        })
        for post in posts:
            with self.subTest(board=post.board_id):
                self.assertEqual(post.source_report_event_id, report.pk)
                self.assertEqual(post.audience, (
                    NoticeAudience.STAFF.value if post.board_id == NoticeBoardId.STAFFROOM.value
                    else NoticeAudience.PUBLIC.value
                ))
                self.assertEqual(post.posted_event.causal_event_sequence, report.sequence)
                self.assertNotIn("text", post.posted_event.payload)
                self.assertNotIn("phrase_ids", post.posted_event.payload)
                self.assertIn("Approved notice", post.text)

        reception_post = next(post for post in posts if post.board_id == NoticeBoardId.RECEPTION.value)
        observation = Evidence.objects.get(
            run=run, owner=guest, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(reception_post.pk),
        )
        projection = _notice_observations_for_people(run, [guest], run.simulation_time)[guest.code]
        self.assertEqual(len(projection.items), 1)
        self.assertEqual(projection.items[0].text, reception_post.text)
        self.assertEqual(projection.items[0].observation_kind, "reception_presence")
        self.assertNotIn("Approved notice", str(observation.value))
        self.assertFalse(Evidence.objects.filter(
            run=run, owner=guest, predicate="known_understanding",
        ).exists())

        current = run.boundaries.order_by("-sequence").first()
        if current is not None and current.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
            current.status = Boundary.Status.STALE
            current.save(update_fields=["status"])
        boundary, guest_decision = self._action_decision(run, guest)
        read_option = next(NoticeReadOption.model_validate(item)
                           for item in guest_decision.packet["options"]
                           if item.get("kind") == "notice_read")
        self.assertEqual(read_option.posted_event_sequence, reception_post.posted_event.sequence)
        self.assertNotIn(reception_post.text, str(read_option.model_dump(mode="json")))

    def test_manager_distribution_persists_when_advance_has_no_future_work(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49006, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        guest = run.people.get(code="guest-001")
        guest.location = run.locations.get(code="reception")
        guest.save(update_fields=["location"])
        report = self._manager_report(run, manager)

        boundary, decision = self._action_decision(run, manager)
        option = next(
            NoticeDistributionOption.model_validate(item)
            for item in decision.packet["options"]
            if item.get("kind") == "notice_distribution"
            and len(item.get("board_assignments", [])) == 1
            and item["board_assignments"][0]["board_id"] == NoticeBoardId.RECEPTION.value
        )
        decision.answer = {"option_id": option.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.pk)

        def compose(_mode, assignments, *, board_audiences=None, **_kwargs):
            return {
                board_id: NoticeCompositionResult(
                    text="Breakfast service is unavailable.",
                    phrase_ids=("status.breakfast_unavailable",),
                    provider="fake", model="test", prompt="", fallback_reason="", attempts=(),
                ) for board_id, _claim_ids in assignments
            }

        no_future_result = {
            "simulation_time": run.simulation_time,
            "events": [],
            "no_future_work": True,
        }
        with patch("world.services.advance_to_next_boundary", return_value=no_future_result), \
                patch("world.services.generate_notice_distribution", side_effect=compose):
            result = advance_run(run)

        run.refresh_from_db()
        post = NoticeBoardPost.objects.get(run=run, decision_request=decision,
                                           board_id=NoticeBoardId.RECEPTION.value)
        self.assertEqual(result["no_future_work"], True)
        self.assertEqual(run.status, run.Status.COMPLETE)
        self.assertEqual(post.source_report_event_id, report.pk)
        self.assertEqual(post.text, "Breakfast service is unavailable.")
        self.assertTrue(run.events.filter(
            pk=post.posted_event_id, kind=NoticeEventName.BOARD_POSTED.value,
        ).exists())
        observation = Evidence.objects.get(
            run=run, owner=guest, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        )
        self.assertEqual(observation.event.kind, NoticeEventName.OBSERVED.value)
        self.assertEqual(observation.event.causal_event_sequence, post.posted_event.sequence)

    def test_failed_restaurant_entrance_attempt_still_observes_current_post(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49004, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        guest = run.people.get(code="guest-001")
        report = self._manager_report(run, manager)
        posts = self._choose_and_publish(
            run, manager, report, [NoticeBoardId.RESTAURANT_ENTRANCE.value],
        )
        post = posts[0]
        first_sequence = run.events.aggregate(value=Max("sequence"))["value"] + 1
        attempt = WorldEvent.objects.create(
            run=run, sequence=first_sequence, simulation_time=run.simulation_time + 5,
            kind=NoticeEventName.PASSAGE_ATTEMPTED.value, actors=[guest.code], location=None,
            payload={"attempt_key": "activity-123:0:corridor-f0:restaurant",
                     "from_location_code": "corridor-f0", "to_location_code": "restaurant"},
        )
        failure = WorldEvent.objects.create(
            run=run, sequence=first_sequence + 1, simulation_time=run.simulation_time + 17,
            kind=ActivityEventName.FAILED.value, actors=[guest.code],
            location=run.locations.get(code="corridor-f0"),
            payload={"activity_id": "activity-123", "reason_code": "route_interrupted"},
        )

        _record_typed_notice_observations(
            run,
            {"events": [
                {"kind": NoticeEventName.PASSAGE_ATTEMPTED.value,
                 "time": attempt.simulation_time, "person_id": guest.code,
                 "attempt_key": attempt.payload["attempt_key"],
                 "from_location_code": "corridor-f0", "to_location_code": "restaurant"},
                {"kind": ActivityEventName.FAILED.value, "time": failure.simulation_time,
                 "person_id": guest.code, "activity_id": "activity-123"},
            ]},
            [attempt, failure],
            {NoticeBoardId.RESTAURANT_ENTRANCE: post},
            [],
        )

        self.assertFalse(run.events.filter(kind="person_arrived", actors__contains=[guest.code],
                                           location__code="restaurant").exists())
        observation = Evidence.objects.get(
            run=run, owner=guest, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        )
        projection = _notice_observations_for_people(run, [guest], failure.simulation_time)[guest.code]
        self.assertEqual(projection.items[0].observation_kind, "restaurant_passage_attempt")
        self.assertEqual(projection.items[0].text, post.text)
        self.assertEqual(observation.event.causal_event_sequence, attempt.sequence)
        self.assertLess(attempt.simulation_time, failure.simulation_time)

        replay_sequence = run.events.aggregate(value=Max("sequence"))["value"] + 1
        replay = WorldEvent.objects.create(
            run=run, sequence=replay_sequence, simulation_time=attempt.simulation_time,
            kind=NoticeEventName.PASSAGE_ATTEMPTED.value, actors=[guest.code], location=None,
            payload={**attempt.payload},
        )
        _record_typed_notice_observations(
            run,
            {"events": [{"kind": NoticeEventName.PASSAGE_ATTEMPTED.value,
                         "time": replay.simulation_time, "person_id": guest.code,
                         "attempt_key": replay.payload["attempt_key"]}]},
            [replay], {NoticeBoardId.RESTAURANT_ENTRANCE.value: post}, [],
        )
        self.assertEqual(Evidence.objects.filter(
            run=run, owner=guest, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        ).count(), 1)
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind=NoticeEventName.OBSERVED.value,
            payload__semantic_operation_key=observation.event.payload["semantic_operation_key"],
        ).count(), 1)

    def test_typed_guest_read_persists_owner_observation_without_generic_event_text(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49003, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        guest = run.people.get(code="guest-001")
        guest.location = run.locations.get(code="reception")
        guest.hunger = 0.9
        guest.save(update_fields=["location", "hunger"])
        report = self._manager_report(run, manager)
        posts = self._choose_and_publish(run, manager, report, [NoticeBoardId.RECEPTION.value])
        post = posts[0]
        current = run.boundaries.order_by("-sequence").first()
        if current is not None and current.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
            current.status = Boundary.Status.STALE
            current.save(update_fields=["status"])

        boundary, decision = self._action_decision(run, guest)
        option = next(NoticeReadOption.model_validate(item)
                      for item in decision.packet["options"]
                      if item.get("kind") == "notice_read")
        self.assertEqual(option.posted_event_sequence, post.posted_event.sequence)
        decision.answer = {"option_id": option.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.pk)
        activity = Activity.objects.get(run=run, person=guest, activity_code=ActivityName.READ.value,
                                        status=Activity.Status.RUNNING)

        completed_at = run.simulation_time + 60
        result = _snapshot(run)
        for person_state in result["people"]:
            if person_state["id"] == guest.code:
                person_state["location_id"] = "reception"
        activity_state = next(item for item in result["activities"] if item["id"] == activity.pk)
        activity_state.update({"status": Activity.Status.COMPLETE, "stage": "service",
                               "route_index": len(activity_state["route"]),
                               "remaining_seconds": 0, "due_at": completed_at})
        result.update({"simulation_time": completed_at,
                       "events": [{"kind": ActivityEventName.COMPLETED.value,
                                   "time": completed_at, "person_id": guest.code,
                                   "activity_id": activity.pk, "activity_code": ActivityName.READ.value,
                                   "location_id": "reception", "outcome": "read"}]})
        interpretation = NoticeInterpretationResult(
            best_understanding="The restaurant is not serving breakfast.", uncertainty=0.2,
            provider="fake", model="test", prompt="", fallback_reason="", attempts=(),
        )
        with patch("world.services.advance_to_next_boundary", return_value=result), \
                patch("world.services.interpret_notice", return_value=interpretation):
            advance_run(run)

        read_event = run.events.get(kind=NoticeEventName.READ.value, payload__reader_code=guest.code)
        self.assertEqual(read_event.payload["notice_event_sequence"], post.posted_event.sequence)
        self.assertFalse({"text", "interpretation", "failure"} & set(read_event.payload))
        observation_evidence = Evidence.objects.get(
            run=run, owner=guest, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk), event__causal_event_sequence=read_event.sequence,
        )
        projected = _notice_observations_for_people(run, [guest], completed_at)[guest.code]
        self.assertEqual(projected.items[0].observation_kind, "explicit_guest_read")
        self.assertEqual(projected.items[0].text, post.text)
        self.assertNotIn(post.text, str(observation_evidence.value))
        beliefs = _notice_interpretations_for_people(run, [guest], completed_at)[guest.code].beliefs
        self.assertEqual(beliefs[0].notice_event_sequence, post.posted_event.sequence)
        self.assertEqual(beliefs[0].best_understanding, "The restaurant is not serving breakfast.")

    def test_staff_check_is_one_private_option_and_disappears_after_arrival_sighting(self):
        run = create_storm_hotel_run(person_count=12, seed=49002, provider="scripted")
        manager = run.people.get(code="staff-manager")
        staff = run.people.exclude(pk=manager.pk).filter(role=Person.Role.STAFF).order_by("code").first()
        staff.location = run.locations.get(code="corridor-f0")
        staff.save(update_fields=["location"])
        report = self._manager_report(run, manager)
        posts = self._choose_and_publish(run, manager, report, [NoticeBoardId.STAFFROOM.value])
        staff_post = posts[0]

        current = run.boundaries.order_by("-sequence").first()
        if current is not None and current.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
            current.status = Boundary.Status.STALE
            current.save(update_fields=["status"])
        boundary, decision = self._action_decision(run, staff)
        packet = decision.packet
        self.assertEqual(packet["known_notice_board_locations"], [{
            "board_id": NoticeBoardId.STAFFROOM.value, "location_code": "staff-room",
        }])
        self.assertNotIn(staff_post.text, str(packet))
        checks = [item for item in packet["options"] if item.get("kind") == "staff_notice_check"]
        self.assertEqual(len(checks), 1)
        self.assertNotIn("post_id", checks[0])
        self.assertNotIn("text", checks[0])

        decision.answer = {"option_id": checks[0]["id"]}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.pk)
        activity = staff.activities.filter(status="running").order_by("-id").first()
        self.assertIsNotNone(activity)
        staff_room = run.locations.get(code="staff-room")
        arrival_sequence = run.events.aggregate(value=Max("sequence"))["value"] + 1
        arrival = WorldEvent.objects.create(
            run=run, sequence=arrival_sequence, simulation_time=run.simulation_time + 1,
            kind="person_arrived", actors=[staff.code], location=staff_room,
            payload={"activity_id": str(activity.pk)},
        )
        activity.status = Activity.Status.COMPLETE
        activity.stage = ActivityStageName.SERVICE.value
        activity.completed_at = arrival.simulation_time
        activity.remaining_seconds = 0
        activity.open_token = None
        activity.save(update_fields=["status", "stage", "completed_at", "remaining_seconds", "open_token"])
        staff.location = staff_room
        staff.save(update_fields=["location"])
        _record_typed_notice_observations(
            run,
            {"events": [{"kind": "person_arrived", "time": arrival.simulation_time,
                         "person_id": staff.code, "location_id": "staff-room",
                         "activity_id": str(activity.pk)}]},
            [arrival], {}, [],
        )

        self.assertTrue(Evidence.objects.filter(
            run=run, owner=staff, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(staff_post.pk),
        ).exists())
        # Leave the board after observing it. This keeps the check otherwise
        # reachable, so suppression must come from the owner's observation.
        staff.refresh_from_db()
        reception = run.locations.get(code="reception")
        staff.location = reception
        staff.intention = IntentionName.HANDLE_NOTICE.value
        staff.thirst = staff.hunger = staff.fatigue = staff.recreation = staff.perceived_danger = 0
        staff.save(update_fields=["location", "intention", "thirst", "hunger", "fatigue",
                                  "recreation", "perceived_danger"])
        next_boundary = run.boundaries.order_by("-sequence").first()
        if next_boundary.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
            next_boundary.status = Boundary.Status.STALE
            next_boundary.save(update_fields=["status"])
        next_boundary = freeze_decisions(run, person_codes=[staff.code],
                                         decision_phase_enabled=True)
        self.assertIsNone(next_boundary)
        staff.refresh_from_db()
        self.assertEqual(staff.intention, "")
        abandoned = run.events.get(kind="intention_abandoned", actors__contains=[staff.code])
        self.assertEqual(abandoned.payload, {
            "intention_code": IntentionName.HANDLE_NOTICE.value,
            "reason": "no_feasible_action",
        })


    def test_advance_consumes_candidate_source_event_inside_run_locked_path(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49007, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        guest = run.people.get(code="guest-001")
        guest.location = run.locations.get(code="corridor-f0")
        guest.save(update_fields=["location"])
        report = self._manager_report(run, manager)
        posts = self._choose_and_publish(run, manager, report, [NoticeBoardId.RECEPTION.value])
        post = posts[0]

        run.refresh_from_db()
        guest.refresh_from_db()
        reception = run.locations.get(code="reception")
        guest.location = reception
        guest.save(update_fields=["location"])
        trigger = WorldEvent.objects.create(
            run=run,
            sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time,
            kind="person_arrived",
            actors=[guest.code],
            location=reception,
            payload={"activity_id": "candidate-arrival-1"},
        )
        candidate = {
            "candidate_id": "stage4-candidate-1", "run_id": run.pk,
            "owner_id": guest.pk, "source_event_id": trigger.pk,
            "location_code": "reception", "simulation_time": trigger.simulation_time,
        }
        no_future_result = {
            "simulation_time": run.simulation_time,
            "events": [],
            "no_future_work": True,
        }
        boundary = run.boundaries.order_by("-sequence").first()
        if boundary is not None and boundary.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
            boundary.status = Boundary.Status.STALE
            boundary.save(update_fields=["status"])
        with patch("world.services.advance_to_next_boundary", return_value=no_future_result), \
                patch("world.services._physical_exposure_candidate_inputs_for_run",
                      return_value=[candidate, candidate]):
            advance_run(run)

        observed = Evidence.objects.get(
            run=run, owner=guest, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        )
        self.assertEqual(observed.event.kind, NoticeEventName.OBSERVED.value)
        self.assertEqual(observed.event.causal_event_sequence, trigger.sequence)
        self.assertEqual(observed.value["posted_event_sequence"], post.posted_event.sequence)
        self._advance_with_exposure_candidates(run, [candidate])
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind=NoticeEventName.OBSERVED.value,
            payload__semantic_operation_key=observed.event.payload["semantic_operation_key"],
        ).count(), 1)

    def test_candidate_observation_rolls_back_with_evidence_and_retries_once(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49013, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        guest = run.people.get(code="guest-001")
        guest.location = run.locations.get(code="corridor-f0")
        guest.save(update_fields=["location"])
        report = self._manager_report(run, manager)
        post = self._choose_and_publish(run, manager, report, [NoticeBoardId.RECEPTION.value])[0]
        run.refresh_from_db()
        guest.refresh_from_db()
        guest.location = run.locations.get(code="reception")
        guest.save(update_fields=["location"])
        trigger = self._arrival_trigger(run, guest, "reception", "rollback-arrival")
        candidate = self._candidate_input(run, guest, trigger, candidate_id="rollback-candidate")
        semantic_key = (
            f"notice-observation:{guest.pk}:{post.pk}:reception_presence:activity:rollback-arrival"
        )

        with patch("world.services.Evidence.objects.create",
                   side_effect=IntegrityError("injected observation evidence failure")):
            with self.assertRaises(IntegrityError):
                self._advance_with_exposure_candidates(run, [candidate])

        observations = WorldEvent.objects.filter(
            run=run, kind=NoticeEventName.OBSERVED.value,
            payload__semantic_operation_key=semantic_key,
        )
        evidence = Evidence.objects.filter(
            run=run, owner=guest, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk), event__causal_event_sequence=trigger.sequence,
        )
        self.assertFalse(observations.exists())
        self.assertFalse(evidence.exists())

        self._advance_with_exposure_candidates(run, [candidate])

        self.assertEqual(observations.count(), 1)
        self.assertEqual(evidence.count(), 1)

    def _advance_with_exposure_candidates(self, run, candidates):
        current = run.boundaries.order_by("-sequence").first()
        if current is not None and current.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
            current.status = Boundary.Status.STALE
            current.save(update_fields=["status"])
        no_future_result = {
            "simulation_time": run.simulation_time,
            "events": [],
            "no_future_work": True,
        }
        with patch("world.services.advance_to_next_boundary", return_value=no_future_result), \
                patch("world.services._physical_exposure_candidate_inputs_for_run",
                      return_value=candidates):
            return advance_run(run)

    def _arrival_trigger(self, run, person, location_code, activity_id):
        location = run.locations.get(code=location_code)
        return WorldEvent.objects.create(
            run=run,
            sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time,
            kind="person_arrived",
            actors=[person.code],
            location=location,
            payload={"activity_id": activity_id},
        )

    def _candidate_input(self, run, owner, trigger, *, candidate_id="candidate-1",
                         location_code=None, simulation_time=None):
        return {
            "candidate_id": candidate_id,
            "run_id": run.pk,
            "owner_id": owner.pk,
            "source_event_id": trigger.pk,
            "location_code": location_code or trigger.location.code,
            "simulation_time": (trigger.simulation_time if simulation_time is None
                                else simulation_time),
        }

    def test_candidate_rejects_wrong_owner_run_location_time_and_unmapped_source(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49008, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        guest = run.people.get(code="guest-001")
        report = self._manager_report(run, manager)
        post = self._choose_and_publish(run, manager, report, [NoticeBoardId.RECEPTION.value])[0]
        run.refresh_from_db()
        guest.refresh_from_db()
        trigger = self._arrival_trigger(run, guest, "reception", "arrival-validation")
        other_guest = run.people.exclude(pk=guest.pk).first()
        other_run = create_storm_hotel_run(person_count=12, seed=49009, provider="scripted")
        other_trigger = self._arrival_trigger(other_run, other_run.people.first(),
                                              "reception", "other-run-arrival")
        unsupported = WorldEvent.objects.create(
            run=run,
            sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time,
            kind="person_arrived",
            actors=[guest.code],
            location=run.locations.get(code="corridor-f0"),
            payload={"activity_id": "unsupported-arrival"},
        )
        staff = run.people.filter(role=Person.Role.STAFF).order_by("code").first()
        no_post_trigger = self._arrival_trigger(run, staff, "staff-room", "no-staff-post")
        unsupported_kind = WorldEvent.objects.create(
            run=run,
            sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time,
            kind="unrelated_event",
            actors=[guest.code],
            location=run.locations.get(code="reception"),
            payload={"activity_id": "unrelated-event"},
        )
        candidates = [
            self._candidate_input(run, guest, trigger, candidate_id="wrong-run") | {
                "run_id": run.pk + 1,
            },
            self._candidate_input(run, other_guest, trigger, candidate_id="wrong-owner"),
            self._candidate_input(run, guest, trigger, candidate_id="wrong-location",
                                  location_code="staff-room"),
            self._candidate_input(run, guest, trigger, candidate_id="wrong-time",
                                  simulation_time=trigger.simulation_time + 1),
            self._candidate_input(run, guest, other_trigger, candidate_id="cross-run-trigger"),
            self._candidate_input(run, guest, unsupported, candidate_id="unsupported-location"),
            self._candidate_input(run, staff, no_post_trigger, candidate_id="no-eligible-post"),
            self._candidate_input(run, guest, unsupported_kind, candidate_id="unsupported-kind"),
        ]

        _record_candidate_notice_observations(run, candidates)

        self.assertFalse(Evidence.objects.filter(
            run=run, owner=guest, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        ).exists())
        self.assertFalse(Evidence.objects.filter(
            run=run, owner=other_guest, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        ).exists())
        self.assertFalse(WorldEvent.objects.filter(
            run=run, kind=NoticeEventName.OBSERVED.value,
            actors=[guest.code], causal_event_sequence=trigger.sequence,
        ).exists())

    def test_staffroom_candidate_projects_only_to_staff_owner(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49010, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        staff = run.people.exclude(pk=manager.pk).filter(role=Person.Role.STAFF).order_by("code").first()
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        report = self._manager_report(run, manager)
        post = self._choose_and_publish(run, manager, report, [NoticeBoardId.STAFFROOM.value])[0]
        run.refresh_from_db()
        staff.refresh_from_db()
        staff_room = run.locations.get(code="staff-room")
        staff.location = staff_room
        staff.save(update_fields=["location"])
        guest.location = staff_room
        guest.save(update_fields=["location"])
        trigger = self._arrival_trigger(run, staff, "staff-room", "staff-arrival")
        guest_trigger = self._arrival_trigger(run, guest, "staff-room", "guest-arrival")

        self._advance_with_exposure_candidates(
            run,
            [self._candidate_input(run, staff, trigger),
             self._candidate_input(run, guest, guest_trigger, candidate_id="guest-candidate")],
        )

        self.assertEqual(Evidence.objects.filter(
            run=run, owner=staff, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        ).count(), 1)
        self.assertFalse(Evidence.objects.filter(
            run=run, owner=guest, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        ).exists())
        self.assertEqual(
            _notice_observations_for_people(run, [guest], run.simulation_time)[guest.code].items,
            [],
        )

    def test_post_publication_presence_candidate_and_direct_path_share_one_key(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49011, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        guest = run.people.get(code="guest-001")
        guest.location = run.locations.get(code="corridor-f0")
        guest.save(update_fields=["location"])
        report = self._manager_report(run, manager)
        post = self._choose_and_publish(run, manager, report, [NoticeBoardId.RECEPTION.value])[0]
        run.refresh_from_db()
        guest.refresh_from_db()
        reception = run.locations.get(code="reception")
        guest.location = reception
        guest.save(update_fields=["location"])
        self.assertNotIn(guest.code, post.posted_event.actors)
        candidate = {
            "candidate_id": "post-presence-candidate", "run_id": run.pk,
            "owner_id": guest.pk, "source_event_id": post.posted_event_id,
            "location_code": "reception", "simulation_time": post.posted_event.simulation_time,
        }

        self._advance_with_exposure_candidates(run, [candidate])
        _record_typed_notice_observations(run, {"events": []}, [], {}, [post])

        self.assertEqual(Evidence.objects.filter(
            run=run, owner=guest, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        ).count(), 1)
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind=NoticeEventName.OBSERVED.value,
            payload__semantic_operation_key=(
                f"notice-observation:{guest.pk}:{post.pk}:reception_presence:post:{post.pk}"
            ),
        ).count(), 1)

    def test_candidate_does_not_expose_a_post_created_after_its_trigger(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49012, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        guest = run.people.get(code="guest-001")
        guest.location = run.locations.get(code="corridor-f0")
        guest.save(update_fields=["location"])
        trigger = self._arrival_trigger(run, guest, "reception", "before-post-arrival")
        report = self._manager_report(run, manager)
        post = self._choose_and_publish(run, manager, report, [NoticeBoardId.RECEPTION.value])[0]
        self.assertGreater(post.posted_event.sequence, trigger.sequence)

        _record_candidate_notice_observations(
            run, [self._candidate_input(run, guest, trigger, candidate_id="future-post")],
        )

        self.assertFalse(WorldEvent.objects.filter(
            run=run, kind=NoticeEventName.OBSERVED.value,
            actors=[guest.code], causal_event_sequence=trigger.sequence,
        ).exists())
        self.assertFalse(Evidence.objects.filter(
            run=run, owner=guest, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk), event__causal_event_sequence=trigger.sequence,
        ).exists())
