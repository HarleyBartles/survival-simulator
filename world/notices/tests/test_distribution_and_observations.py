from itertools import combinations, product
from django.db import IntegrityError
from django.db.models import Max
from django.test import TestCase
from unittest.mock import patch

from world.codex import (NoticeAudience, NoticeBoardId, NoticeDistributionMode,
                         NoticeEventName, NoticeDistributionOption,
                         NOTICE_BOARD_DEFINITIONS, NOTICE_CLAIM_BUNDLES,
                         NoticeReadOption, ActivityEventName, ActivityName, ActivityKindName,
                         DecisionPacket,
                         DecisionPhaseName, IntentionName, NoticeIntentName, ActivityStageName,
                         ScenarioEventName)
from world.notices.communication import NoticeCompositionResult, NoticeInterpretationResult
from world.decision import DecisionError
from world.knowledge import EvidencePredicate
from world.models import (Activity, Boundary, DecisionRequest, Evidence,
                          NoticeBoardPost, Person, PhysicalExposureCandidate, WorldEvent)
from world.scenario import (INJECTED_BREAKFAST_REPORT_SCENARIO,
                            create_storm_hotel_run)
from world.services import (_apply_boundary, _notice_observations_for_people,
                            _advance_has_notice_provider_work,
                            _record_candidate_notice_observations,
                            _physical_exposure_candidate_inputs_for_run,
                            _record_typed_notice_observations, advance_run,
                            PHYSICAL_EXPOSURE_RECIPIENTS_KEY,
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

    def test_max_manager_packet_roundtrips_all_64_distribution_configurations(self):
        # Exercise the largest supported population while keeping every manager
        # pressure option eligible, so the 64 choices coexist with ordinary options.
        run = create_storm_hotel_run(
            person_count=112, seed=49017, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        manager.location = run.locations.get(code="lounge")
        manager.hunger = 0.9
        manager.thirst = 0.9
        manager.fatigue = 0.9
        manager.recreation = 0.9
        manager.perceived_danger = 0.9
        manager.save(update_fields=["location", "hunger", "thirst", "fatigue", "recreation", "perceived_danger"])
        report = self._manager_report(run, manager)

        boundary = freeze_decisions(
            run, person_codes=[manager.code], decision_phase_enabled=False,
        )
        decision = boundary.decisions.get(person=manager)
        packet = DecisionPacket.model_validate(decision.packet)
        distributions = [option for option in packet.options
                         if option.kind == "notice_distribution"]

        meanings = {
            (option.mode.value,
             tuple((item.board_id.value, item.claim_bundle_id.value)
                   for item in option.board_assignments))
            for option in distributions
        }
        board_ids = [board.value for board in NoticeBoardId]
        claim_bundle_ids = [intent.value for intent in NoticeIntentName]
        expected_meanings = {(NoticeDistributionMode.NONE.value, ())}
        for size in range(1, len(board_ids) + 1):
            for selected in combinations(board_ids, size):
                expected_meanings.update(
                    (NoticeDistributionMode.MIRROR.value,
                     tuple((board_id, bundle_id) for board_id in selected))
                    for bundle_id in claim_bundle_ids
                )
                if size > 1:
                    expected_meanings.update(
                        (NoticeDistributionMode.PER_BOARD.value,
                         tuple(zip(selected, assignment, strict=True)))
                        for assignment in product(claim_bundle_ids, repeat=size)
                        if len(set(assignment)) > 1
                    )
        self.assertEqual(len(distributions), 64)
        self.assertEqual(len({option.id for option in distributions}), 64)
        self.assertEqual(len(meanings), 64)
        self.assertEqual(meanings, expected_meanings)
        self.assertEqual(
            {size: sum(len(option.board_assignments) == size for option in distributions)
             for size in range(4)},
            {0: 1, 1: 9, 2: 27, 3: 27},
        )
        self.assertTrue(all(option.source_report_event_sequence == report.sequence
                            for option in distributions))
        self.assertFalse(any(option.mode == NoticeDistributionMode.PER_BOARD
                             and len(option.board_assignments) == 1
                             for option in distributions))
        self.assertTrue(all(len({item.claim_bundle_id for item in option.board_assignments}) > 1
                            for option in distributions
                            if option.mode == NoticeDistributionMode.PER_BOARD))
        self.assertGreater(len(packet.options), len(distributions))
        self.assertLessEqual(len(packet.options), 255)
        round_tripped = DecisionPacket.model_validate(packet.model_dump(mode="json"))
        self.assertEqual(round_tripped, packet)

    def test_real_advance_persists_public_passage_and_projects_exact_post_to_its_owner(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49018, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        guest = run.people.get(code="guest-001")
        other_owner = run.people.exclude(pk__in=[manager.pk, guest.pk]).first()
        self.assertIsNotNone(other_owner)
        corridor = run.locations.get(code="corridor-f0")
        restaurant = run.locations.get(code="restaurant")
        other_owner.location = run.locations.get(code="lobby")
        other_owner.save(update_fields=["location"])
        guest.location = corridor
        guest.save(update_fields=["location"])
        report = self._manager_report(run, manager)
        post, = self._choose_and_publish(
            run, manager, report, [NoticeBoardId.RESTAURANT_ENTRANCE.value],
        )

        activity = Activity.objects.create(
            run=run, person=guest, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.READ.value, status=Activity.Status.RUNNING,
            origin=corridor, target=restaurant,
            route=[{"from": corridor.code, "to": restaurant.code, "seconds": 30}],
            route_index=0, stage=ActivityStageName.TRAVEL.value,
            created_sequence=(run.activities.aggregate(value=Max("created_sequence"))["value"] or 0) + 1,
            started_at=run.simulation_time, due_at=run.simulation_time + 30,
            duration_seconds=30, remaining_seconds=30,
        )

        current = run.boundaries.order_by("-sequence").first()
        if current is not None and current.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
            current.status = Boundary.Status.STALE
            current.save(update_fields=["status"])
        advance_run(run)
        run.refresh_from_db()
        attempt_key = f"{activity.pk}:0:{corridor.code}:{restaurant.code}"
        attempt = WorldEvent.objects.get(
            run=run, kind=NoticeEventName.PASSAGE_ATTEMPTED.value,
            payload__attempt_key=attempt_key,
        )
        arrival = WorldEvent.objects.get(
            run=run, kind="person_arrived", activity_pk=activity.pk,
        )
        self.assertLess(attempt.sequence, arrival.sequence)
        self.assertEqual((attempt.payload["from_location_code"],
                          attempt.payload["to_location_code"]),
                         (corridor.code, restaurant.code))

        observation = Evidence.objects.get(
            run=run, owner=guest, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        )
        self.assertEqual(observation.event.kind, NoticeEventName.OBSERVED.value)
        self.assertEqual(observation.event.causal_event_sequence, attempt.sequence)
        self.assertEqual(observation.event.payload["trigger_key"], attempt_key)
        self.assertEqual(Evidence.objects.filter(
            run=run, owner=guest, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        ).count(), 1)
        self.assertFalse(Evidence.objects.filter(
            run=run, owner=other_owner, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        ).exists())

        current = run.boundaries.order_by("-sequence").first()
        if current is not None and current.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
            current.status = Boundary.Status.STALE
            current.save(update_fields=["status"])
        projection_boundary = freeze_decisions(
            run, person_codes=[guest.code, other_owner.code], decision_phase_enabled=False,
        )
        guest_packet = DecisionPacket.model_validate(
            projection_boundary.decisions.get(person=guest).packet,
        )
        other_packet = DecisionPacket.model_validate(
            projection_boundary.decisions.get(person=other_owner).packet,
        )
        self.assertEqual(len(guest_packet.notice_observations.items), 1)
        self.assertEqual(guest_packet.notice_observations.items[0].posted_event_sequence,
                         post.posted_event.sequence)
        self.assertEqual(guest_packet.notice_observations.items[0].trigger_event_sequence,
                         attempt.sequence)
        self.assertEqual(guest_packet.notice_observations.items[0].text, post.text)
        self.assertEqual(other_packet.notice_observations.items, [])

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

    def test_manager_distribution_rejects_partial_existing_board_set(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49019, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        report = self._manager_report(run, manager)
        boundary, decision = self._action_decision(run, manager)
        expected_board_ids = [NoticeBoardId.RECEPTION.value, NoticeBoardId.STAFFROOM.value]
        option = next(
            NoticeDistributionOption.model_validate(item)
            for item in decision.packet["options"]
            if item.get("kind") == "notice_distribution"
            and item.get("mode") == NoticeDistributionMode.PER_BOARD.value
            and [assignment["board_id"] for assignment in item.get("board_assignments", [])]
            == expected_board_ids
        )
        decision.answer = {"option_id": option.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.pk)
        decision.refresh_from_db()

        first_assignment = option.board_assignments[0]
        first_board_id = NoticeBoardId(first_assignment.board_id.value)
        first_board = NOTICE_BOARD_DEFINITIONS[first_board_id]
        posted_event = WorldEvent.objects.create(
            run=run,
            sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time,
            kind=NoticeEventName.BOARD_POSTED.value,
            actors=[],
            location=(run.locations.get(code=first_board["location_code"])
                      if first_board.get("location_code") else None),
            causal_event_sequence=report.sequence,
            causal_decision=decision,
            payload={"board_id": first_board_id.value},
        )
        existing_post = NoticeBoardPost.objects.create(
            run=run, decision_request=decision, source_report_event=report,
            posted_event=posted_event, board_id=first_board_id.value,
            audience=first_board["audience"].value, mode=option.mode.value,
            claim_bundle_id=first_assignment.claim_bundle_id.value,
            claim_ids=[claim.value for claim in
                       NOTICE_CLAIM_BUNDLES[first_assignment.claim_bundle_id]],
            text="Existing partial post", phrase_ids=["status.breakfast_unavailable"],
            published_at=run.simulation_time,
        )
        distribution = {
            "request_id": decision.pk,
            "source_report_event_sequence": report.sequence,
            "simulation_time": run.simulation_time,
            "mode": option.mode.value,
            "assignments": [
                {
                    "board_id": assignment.board_id.value,
                    "claim_bundle_id": assignment.claim_bundle_id.value,
                    "claim_ids": [claim.value for claim in
                                  NOTICE_CLAIM_BUNDLES[assignment.claim_bundle_id]],
                    "text": f"Approved notice for {assignment.board_id.value}.",
                    "phrase_ids": ["status.breakfast_unavailable"],
                }
                for assignment in option.board_assignments
            ],
        }

        from world.services import _persist_manager_notice_distributions
        with self.assertRaises(DecisionError) as caught:
            _persist_manager_notice_distributions(
                run, [distribution], {location.code: location for location in run.locations.all()},
            )

        self.assertEqual(caught.exception.code, "notice_post_conflict")
        self.assertEqual(
            list(NoticeBoardPost.objects.filter(run=run, decision_request=decision)),
            [existing_post],
        )
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind=NoticeEventName.BOARD_POSTED.value,
            causal_decision=decision,
        ).count(), 1)

    def test_existing_complete_manager_distribution_is_not_pending_provider_work(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49020, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        report = self._manager_report(run, manager)

        posts = self._choose_and_publish(
            run, manager, report,
            [NoticeBoardId.RECEPTION.value, NoticeBoardId.STAFFROOM.value],
        )

        self.assertEqual(len(posts), 2)
        self.assertFalse(_advance_has_notice_provider_work(run, {"events": []}))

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


    def _candidate_arrival_fixture(self, seed, board_id=NoticeBoardId.RECEPTION.value):
        run = create_storm_hotel_run(
            person_count=20, seed=seed, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        traveler = run.people.get(code="guest-001")
        bystander = run.people.exclude(pk=traveler.pk).order_by("code").first()
        reception = run.locations.get(code="reception")
        lobby = run.locations.get(code="lobby")
        traveler.location = lobby
        traveler.save(update_fields=["location"])
        report = self._manager_report(run, manager)
        post = self._choose_and_publish(run, manager, report, [board_id])[0]
        run.refresh_from_db()
        traveler.refresh_from_db()
        bystander.refresh_from_db()
        current_boundary = run.boundaries.order_by("-sequence").first()
        if current_boundary is not None and current_boundary.status not in (
                Boundary.Status.APPLIED, Boundary.Status.STALE):
            current_boundary.status = Boundary.Status.STALE
            current_boundary.save(update_fields=["status"])
        bystander.location = reception
        bystander.save(update_fields=["location"])
        run.status = run.Status.RUNNING
        run.save(update_fields=["status"])
        return run, traveler, bystander, post

    def _advance_with_candidate_arrival(self, run, traveler, bystanders, location):
        current_boundary = run.boundaries.order_by("-sequence").first()
        if current_boundary is not None and current_boundary.status not in (
                Boundary.Status.APPLIED, Boundary.Status.STALE):
            current_boundary.status = Boundary.Status.STALE
            current_boundary.save(update_fields=["status"])
        result = _snapshot(run)
        arrival_time = run.simulation_time + 1
        result["simulation_time"] = arrival_time
        for person in result["people"]:
            if person["id"] == traveler.code:
                person["location_id"] = location.code
                break
        if not isinstance(bystanders, (list, tuple)):
            bystanders = [bystanders]
        result["events"] = [{
            "kind": "person_arrived", "time": arrival_time,
            "person_id": traveler.code, "actor_ids": [traveler.code],
            "location_id": location.code, "activity_id": "consumer-test-arrival",
        }]
        result[PHYSICAL_EXPOSURE_RECIPIENTS_KEY] = [{
            "event_index": 0,
            "recipient_codes": sorted(person.code for person in bystanders),
        }]
        with patch("world.services.advance_to_next_boundary", return_value=result):
            return advance_run(run)

    def test_advance_consumes_persisted_candidate_for_co_present_bystander(self):
        run, traveler, bystander, post = self._candidate_arrival_fixture(49007)

        self._advance_with_candidate_arrival(run, traveler, bystander,
                                             run.locations.get(code="reception"))

        arrival = run.events.get(kind="person_arrived", payload__activity_id="consumer-test-arrival")
        candidate = PhysicalExposureCandidate.objects.get(
            run=run, source_event=arrival, recipient=bystander,
        )
        self.assertEqual(candidate.recipient_id, bystander.pk)
        self.assertNotEqual(candidate.recipient_id, traveler.pk)
        evidence = Evidence.objects.get(
            run=run, owner=bystander, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        )
        self.assertEqual(evidence.event.causal_event_sequence, arrival.sequence)
        self.assertEqual(evidence.event.payload["trigger_key"], f"source-event:{arrival.pk}")
        self.assertEqual(evidence.event.payload["posted_event_sequence"], post.posted_event.sequence)
        self.assertEqual(WorldEvent.objects.filter(
            run=run, kind=NoticeEventName.OBSERVED.value,
            payload__semantic_operation_key=evidence.event.payload["semantic_operation_key"],
        ).count(), 1)

    def test_advance_consumes_staffroom_candidate_only_for_staff_bystander(self):
        run = create_storm_hotel_run(
            person_count=20, seed=49018, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        traveler = run.people.get(code="guest-001")
        staff_bystander = run.people.filter(role=Person.Role.STAFF).exclude(
            pk=manager.pk,
        ).order_by("code").first()
        guest_bystander = run.people.filter(role=Person.Role.GUEST).exclude(
            pk=traveler.pk,
        ).order_by("code").first()
        staff_room = run.locations.get(code="staff-room")
        traveler.location = run.locations.get(code="lobby")
        traveler.save(update_fields=["location"])
        report = self._manager_report(run, manager)
        post = self._choose_and_publish(
            run, manager, report, [NoticeBoardId.STAFFROOM.value],
        )[0]
        run.refresh_from_db()
        staff_bystander.refresh_from_db()
        guest_bystander.refresh_from_db()
        for person in (staff_bystander, guest_bystander):
            person.location = staff_room
            person.save(update_fields=["location"])
        run.status = run.Status.RUNNING
        run.save(update_fields=["status"])

        self._advance_with_candidate_arrival(
            run, traveler, [staff_bystander, guest_bystander], staff_room,
        )

        arrival = run.events.get(
            kind="person_arrived", payload__activity_id="consumer-test-arrival",
        )
        candidates = PhysicalExposureCandidate.objects.filter(
            run=run, source_event=arrival,
        )
        self.assertEqual(
            set(candidates.values_list("recipient_id", flat=True)),
            {staff_bystander.pk, guest_bystander.pk},
        )
        staff_evidence = Evidence.objects.get(
            run=run, owner=staff_bystander,
            predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        )
        self.assertEqual(staff_evidence.event.causal_event_sequence, arrival.sequence)
        self.assertEqual(staff_evidence.event.payload["trigger_key"],
                         f"source-event:{arrival.pk}")
        self.assertEqual(Evidence.objects.filter(
            run=run, owner=guest_bystander,
            predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        ).count(), 0)

    def test_candidate_observation_rolls_back_with_advance_and_retry_persists_once(self):
        run, traveler, bystander, post = self._candidate_arrival_fixture(49017)
        original_create = Evidence.objects.create

        def fail_observation_evidence(**kwargs):
            if kwargs.get("predicate") == EvidencePredicate.NOTICE_OBSERVATION.value:
                raise IntegrityError("injected observation evidence failure")
            return original_create(**kwargs)

        with patch("world.services.Evidence.objects.create",
                   side_effect=fail_observation_evidence):
            with self.assertRaises(IntegrityError):
                self._advance_with_candidate_arrival(
                    run, traveler, bystander, run.locations.get(code="reception"),
                )

        self.assertFalse(run.events.filter(
            kind="person_arrived", payload__activity_id="consumer-test-arrival",
        ).exists())
        self.assertFalse(PhysicalExposureCandidate.objects.filter(run=run).exists())
        self.assertFalse(Evidence.objects.filter(
            run=run, owner=bystander, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        ).exists())

        self._advance_with_candidate_arrival(
            run, traveler, bystander, run.locations.get(code="reception"),
        )

        arrival = run.events.get(kind="person_arrived", payload__activity_id="consumer-test-arrival")
        self.assertEqual(PhysicalExposureCandidate.objects.filter(
            run=run, source_event=arrival, recipient=bystander,
        ).count(), 1)
        self.assertEqual(Evidence.objects.filter(
            run=run, owner=bystander, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk), event__causal_event_sequence=arrival.sequence,
        ).count(), 1)

    def test_candidate_requires_distinct_owner_and_exact_persisted_source(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49008, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        guest = run.people.get(code="guest-001")
        other_guest = run.people.exclude(pk=guest.pk).order_by("code").first()
        report = self._manager_report(run, manager)
        post = self._choose_and_publish(run, manager, report, [NoticeBoardId.RECEPTION.value])[0]
        reception = run.locations.get(code="reception")
        sequence = run.events.aggregate(value=Max("sequence"))["value"] + 1
        trigger = WorldEvent.objects.create(
            run=run,
            sequence=sequence,
            simulation_time=run.simulation_time,
            kind="person_arrived",
            actors=[guest.code],
            person=guest, location=reception,
            payload={"activity_id": "candidate-validation"},
        )
        actor_candidate = PhysicalExposureCandidate.objects.create(
            run=run, source_event=trigger, recipient=guest, location=reception,
            candidate_at=trigger.simulation_time,
        )
        wrong_location = PhysicalExposureCandidate.objects.create(
            run=run, source_event=trigger, recipient=other_guest,
            location=run.locations.get(code="staff-room"), candidate_at=trigger.simulation_time,
        )

        _record_typed_notice_observations(run, {"events": []}, [trigger], {}, [])
        _record_candidate_notice_observations(run, [actor_candidate, wrong_location])

        self.assertFalse(Evidence.objects.filter(
            run=run, owner__in=[guest, other_guest],
            predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk), event__causal_event_sequence=trigger.sequence,
        ).exists())
        self.assertFalse(WorldEvent.objects.filter(
            run=run, kind=NoticeEventName.OBSERVED.value,
            causal_event_sequence=trigger.sequence,
        ).exists())

    def test_candidate_query_is_run_scoped_and_observes_staffroom_only_for_staff(self):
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
        sequence = run.events.aggregate(value=Max("sequence"))["value"] + 1
        trigger = WorldEvent.objects.create(
            run=run, sequence=sequence, simulation_time=run.simulation_time,
            kind="person_arrived", actors=[manager.code], person=manager,
            location=staff_room, payload={"activity_id": "staffroom-candidate"},
        )
        staff_candidate = PhysicalExposureCandidate.objects.create(
            run=run, source_event=trigger, recipient=staff, location=staff_room,
            candidate_at=trigger.simulation_time,
        )
        guest_candidate = PhysicalExposureCandidate.objects.create(
            run=run, source_event=trigger, recipient=guest, location=staff_room,
            candidate_at=trigger.simulation_time,
        )
        other_run = create_storm_hotel_run(person_count=12, seed=49014, provider="scripted")
        foreign_candidate = PhysicalExposureCandidate.objects.create(
            run=other_run, source_event=trigger, recipient=other_run.people.first(),
            location=staff_room, candidate_at=trigger.simulation_time,
        )

        candidates = _physical_exposure_candidate_inputs_for_run(run, [trigger])
        self.assertEqual(set(candidates.values_list("pk", flat=True)),
                         {staff_candidate.pk, guest_candidate.pk})
        self.assertNotIn(foreign_candidate.pk, candidates.values_list("pk", flat=True))
        _record_candidate_notice_observations(run, candidates)
        _record_candidate_notice_observations(run, candidates)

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

    def test_same_activity_id_distinct_source_events_have_distinct_observation_keys(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49015, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        traveler = run.people.get(code="guest-001")
        bystander = run.people.exclude(pk=traveler.pk).order_by("code").first()
        report = self._manager_report(run, manager)
        post = self._choose_and_publish(run, manager, report, [NoticeBoardId.RECEPTION.value])[0]
        reception = run.locations.get(code="reception")
        first_sequence = run.events.aggregate(value=Max("sequence"))["value"] + 1
        triggers = [
            WorldEvent.objects.create(
                run=run, sequence=first_sequence + index, simulation_time=run.simulation_time + index,
                kind="person_arrived", actors=[traveler.code], person=traveler,
                location=reception, payload={"activity_id": "reused-activity"},
            )
            for index in range(2)
        ]
        candidates = [
            PhysicalExposureCandidate.objects.create(
                run=run, source_event=trigger, recipient=bystander, location=reception,
                candidate_at=trigger.simulation_time,
            )
            for trigger in triggers
        ]

        _record_candidate_notice_observations(run, candidates)

        observations = WorldEvent.objects.filter(
            run=run, kind=NoticeEventName.OBSERVED.value,
            actors=[bystander.code], payload__post_id=post.pk,
        ).order_by("causal_event_sequence")
        self.assertEqual(observations.count(), 2)
        self.assertEqual(
            [event.payload["trigger_key"] for event in observations],
            [f"source-event:{event.pk}" for event in triggers],
        )

    def test_non_arrival_candidate_cannot_be_used_as_physical_trigger(self):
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
        candidate = PhysicalExposureCandidate.objects.create(
            run=run, source_event=post.posted_event, recipient=guest,
            location=reception, candidate_at=post.posted_event.simulation_time,
        )

        _record_candidate_notice_observations(run, [candidate])

        self.assertFalse(Evidence.objects.filter(
            run=run, owner=guest, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk),
        ).exists())

    def test_candidate_cannot_observe_a_post_created_after_its_arrival(self):
        run = create_storm_hotel_run(
            person_count=12, seed=49016, provider="scripted",
            scenario=INJECTED_BREAKFAST_REPORT_SCENARIO,
        )
        manager = run.people.get(code="staff-manager")
        traveler = run.people.get(code="guest-001")
        bystander = run.people.exclude(pk=traveler.pk).order_by("code").first()
        reception = run.locations.get(code="reception")
        trigger = WorldEvent.objects.create(
            run=run, sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time, kind="person_arrived",
            actors=[traveler.code], person=traveler, location=reception,
            payload={"activity_id": "post-after-trigger"},
        )
        candidate = PhysicalExposureCandidate.objects.create(
            run=run, source_event=trigger, recipient=bystander, location=reception,
            candidate_at=trigger.simulation_time,
        )
        report = self._manager_report(run, manager)
        post = self._choose_and_publish(run, manager, report, [NoticeBoardId.RECEPTION.value])[0]
        self.assertGreater(post.posted_event.sequence, trigger.sequence)

        _record_candidate_notice_observations(run, [candidate])

        self.assertFalse(Evidence.objects.filter(
            run=run, owner=bystander, predicate=EvidencePredicate.NOTICE_OBSERVATION.value,
            subject_code=str(post.pk), event__causal_event_sequence=trigger.sequence,
        ).exists())
