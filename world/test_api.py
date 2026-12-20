
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from world.codex import (ActivityEventName, ActivityKindName, ActivityName, ActivityStageName,
                         DecisionPhaseName, IntentionName,
                         ActivityWaitReasonName, MealRequestStatusName, MealServiceEventName, MealWindowName,
                         NoticeEventName, RoomVisitEventName, StaffWorkEventName, StaffWorkName,
                         StaffWorkOfferStatusName)
from world.models import (Activity, DecisionRequest, Evidence, MealRequest, Person,
                          ReceptionInquiryNeed, ReceptionServiceRequest,
                          RoomVisitRequest, RoomVisitResponse, Run, StaffTask, StaffWorkOffer, WorldEvent)
from world.knowledge import EvidencePredicate
from world.services import _snapshot
from world.services import (_apply_boundary, _notice_interpretations_for_people,
                            advance_run, create_room_visit_request, create_run as _create_run,
                            freeze_decisions,
                            resolve_decisions)
from world.scenario import (INJECTED_BREAKFAST_REPORT_SCENARIO, create_storm_hotel_run)
from world.test_staff_fixtures import add_kitchen_work_fixture
from world.scenario_contract import (ROOM_VISIT_RESPONSE_WINDOW_SECONDS)


def create_run(*args, **kwargs):
    """Use legacy Runs for direct-service fixtures in this API test module.

    HTTP-created Runs and provider-attempt tests cover the version-1 contract.
    These fixtures predate runtime ownership and exercise unrelated API/service
    behavior through direct calls.
    """
    run = _create_run(*args, **kwargs)
    Run.objects.filter(pk=run.pk).update(provider_attempt_contract_version=None)
    run.provider_attempt_contract_version = None
    return run


MINIMUM_MARKER_CLEARANCE = 2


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


class NoticeInterpretationProjectionTests(TestCase):
    def setUp(self):
        self.run = create_storm_hotel_run(person_count=20, seed=2300, provider="scripted")
        self.guests = list(self.run.people.filter(role=Person.Role.GUEST).order_by("id"))
        self.reception = self.run.locations.get(code="reception")
        self.board = WorldEvent.objects.create(
            run=self.run, sequence=self.run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=self.run.simulation_time, kind=NoticeEventName.POSTED.value,
            actors=["staff-manager"], location=self.reception,
            payload={"board_id": "reception-information-board", "audience": "guests",
                     "text": "Breakfast service is unavailable."},
        )
        self.next_sequence = self.board.sequence + 1

    def _read_with_evidence(self, person, *, sequence, learned_at, source="notice_read_interpretation",
                            text="Breakfast service is unavailable.", understood="Breakfast is unavailable.",
                            uncertainty=0.2, board_id="reception-information-board",
                            notice_sequence=None, kind=NoticeEventName.READ.value, actors=None,
                            reader_code=None, failure=None, event_run=None):
        payload = {"board_id": board_id,
                   "reader_code": reader_code if reader_code is not None else person.code,
                   "notice_event_sequence": (self.board.sequence if notice_sequence is None
                                             else notice_sequence)}
        if failure is not None:
            payload["failure"] = failure
        event = WorldEvent.objects.create(
            run=event_run or self.run, sequence=sequence, simulation_time=learned_at,
            kind=kind, actors=actors if actors is not None else [person.code], location=self.reception,
            payload=payload,
        )
        evidence = Evidence.objects.create(
            run=self.run, owner=person, subject_kind="event",
            subject_code=f"notice:{self.board.sequence if notice_sequence is None else notice_sequence}",
            predicate="notice_interpretation",
            value={"text": text, "best_understanding": understood, "uncertainty": uncertainty},
            kind="observed", source=source, learned_at=learned_at, effective_at=learned_at, event=event,
        )
        return event, evidence

    def test_invalid_newer_candidates_do_not_crowd_out_owner_beliefs_and_queries_batch_owners(self):
        selected = self.guests[:8]
        sequence = self.next_sequence
        for person in selected:
            self._read_with_evidence(person, sequence=sequence,
                                     learned_at=self.run.simulation_time + 1)
            sequence += 1
        for ordinal in range(30):
            for person in selected:
                self._read_with_evidence(
                    person, sequence=sequence, learned_at=self.run.simulation_time + 100 + ordinal,
                    source="untrusted_source",
                )
                sequence += 1

        with CaptureQueriesContext(connection) as two_owner_queries:
            two_owner = _notice_interpretations_for_people(
                self.run, selected[:2], self.run.simulation_time + 1_000,
            )
        with CaptureQueriesContext(connection) as eight_owner_queries:
            eight_owner = _notice_interpretations_for_people(
                self.run, selected, self.run.simulation_time + 1_000,
            )
        self.assertLessEqual(len(eight_owner_queries), len(two_owner_queries) + 2)

        for people, projection in ((selected[:2], two_owner), (selected, eight_owner)):
            for person in people:
                with self.subTest(person=person.code):
                    self.assertEqual(len(projection[person.code].beliefs), 1)
                    self.assertEqual(projection[person.code].beliefs[0].notice_event_sequence,
                                     self.board.sequence)
                    self.assertFalse(projection[person.code].has_older_interpretations)
        self.assertEqual(eight_owner[selected[0].code], two_owner[selected[0].code])

    def test_projection_caps_valid_beliefs_and_excludes_other_owners_and_staff(self):
        owner, other = self.guests[:2]
        sequence = self.next_sequence
        for ordinal in range(31):
            self._read_with_evidence(
                owner, sequence=sequence, learned_at=self.run.simulation_time + ordinal + 1,
            )
            sequence += 1
        projection = _notice_interpretations_for_people(
            self.run, [owner, other, self.run.people.get(code="staff-manager")],
            self.run.simulation_time + 100,
        )

        beliefs = projection[owner.code].beliefs
        self.assertEqual(len(beliefs), 30)
        self.assertEqual([belief.read_event_sequence for belief in beliefs],
                         sorted((belief.read_event_sequence for belief in beliefs), reverse=True))
        self.assertTrue(projection[owner.code].has_older_interpretations)
        self.assertEqual(projection[other.code].beliefs, [])
        self.assertFalse(projection[other.code].has_older_interpretations)
        self.assertEqual(projection["staff-manager"].beliefs, [])
        self.assertFalse(projection["staff-manager"].has_older_interpretations)

    def test_wrong_reader_source_failed_read_and_malformed_uncertainty_are_excluded(self):
        owner, other = self.guests[:2]
        sequence = self.next_sequence
        invalid = [
            {"actors": [other.code]},
            {"reader_code": other.code},
            {"source": "provider_diagnostics"},
            {"failure": "interpretation_failed"},
            {"uncertainty": True},
            {"board_id": "other-board"},
            {"notice_sequence": sequence + 100},
        ]
        for changes in invalid:
            self._read_with_evidence(owner, sequence=sequence, learned_at=self.run.simulation_time + 10,
                                     **changes)
            sequence += 1
        self._read_with_evidence(owner, sequence=sequence,
                                 learned_at=self.run.simulation_time + 1, source="notice_read_interpretation")

        projection = _notice_interpretations_for_people(
            self.run, [owner], self.run.simulation_time + 100,
        )[owner.code]
        self.assertEqual([belief.read_event_sequence for belief in projection.beliefs], [sequence])

    def test_read_text_must_match_the_source_post(self):
        owner = self.guests[0]
        self._read_with_evidence(owner, sequence=self.next_sequence,
                                 learned_at=self.run.simulation_time + 1)
        self.board.payload = {**self.board.payload, "text": "A different notice was posted."}
        self.board.save(update_fields=["payload"])

        projection = _notice_interpretations_for_people(
            self.run, [owner], self.run.simulation_time + 10,
        )[owner.code]

        self.assertEqual(projection.beliefs, [])

    def test_staff_freeze_receives_empty_notice_projection(self):
        run = create_storm_hotel_run(person_count=12, seed=2302, provider="scripted")
        staff = run.people.get(code="staff-manager")

        boundary = freeze_decisions(run, person_codes=[staff.code])

        packet = boundary.decisions.get(person=staff).packet
        self.assertEqual(packet["notice_interpretations"], {
            "beliefs": [], "has_older_interpretations": False,
        })


class HotelRunApiTests(TestCase):



























    def test_reception_projection_shows_capacity_and_delivered_answer_only_to_requester(self):
        run = create_run(person_count=12, seed=202612121, provider="scripted")
        simulation_start = run.simulation_time
        guest = run.people.get(code="guest-001")
        reception = run.locations.get(code="reception")
        trigger = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind="reception_inquiry_prompt_injected",
            actors=[guest.code], location=reception,
        )
        need = ReceptionInquiryNeed.objects.create(
            run=run, requester=guest, code="road-question-api", question_code="road_status",
            trigger_event=trigger, created_at=run.simulation_time,
        )
        receptionist = run.people.filter(role=Person.Role.STAFF).first()
        self.assertIsNotNone(receptionist)
        other_person = run.people.exclude(pk__in=[guest.pk, receptionist.pk]).first()
        self.assertIsNotNone(other_person)
        report_event = WorldEvent.objects.create(
            run=run, sequence=trigger.sequence + 1, simulation_time=run.simulation_time - 60,
            kind="road_report_received", actors=[receptionist.code], location=reception,
        )
        source_evidence = Evidence.objects.create(
            run=run, owner=receptionist, event=report_event,
            subject_kind="world", subject_code="road", predicate="status",
            value="closed", kind="reported", source="road_report",
            learned_at=report_event.simulation_time, effective_at=report_event.simulation_time,
        )
        response_event = WorldEvent.objects.create(
            run=run, sequence=trigger.sequence + 2, simulation_time=run.simulation_time + 300,
            kind="reception_response_delivered", actors=[guest.code, receptionist.code],
            location=reception,
            payload={"response": {"result": "reported_status", "status": "closed",
                                  "effective_at": run.simulation_time - 60, "source": "road_report"}},
        )
        request = ReceptionServiceRequest.objects.create(
            run=run, inquiry=need, code="reception-api-delivered", sequence=3,
            queued_at=simulation_start, deadline_at=simulation_start + 600,
            status=ReceptionServiceRequest.Status.DELIVERED,
            service_started_at=simulation_start + 30,
            response_delivered_at=response_event.simulation_time,
            closed_at=response_event.simulation_time,
            source_evidence=source_evidence,
            response_event=response_event,
            response=response_event.payload["response"], causal_event=trigger,
        )
        need.status = ReceptionInquiryNeed.Status.ANSWERED
        need.answered_at = response_event.simulation_time
        need.resolved_by_request = request
        need.save(update_fields=["status", "answered_at", "resolved_by_request"])
        run.simulation_time = response_event.simulation_time
        run.save(update_fields=["simulation_time"])
        Evidence.objects.create(
            run=run, owner=guest, event=response_event,
            subject_kind="event", subject_code=request.code,
            predicate="reception_service_response", value=request.response,
            kind="reported", source="reception_service_delivery",
            learned_at=response_event.simulation_time,
            effective_at=source_evidence.effective_at,
        )

        service_task = StaffTask.objects.create(
            run=run, code="fixture:reception-in-service-history",
            template_code=StaffWorkName.RECEPTION_SERVICE.value,
            status=StaffTask.Status.AVAILABLE, target=reception,
            available_at=simulation_start, expires_at=simulation_start + 3_600,
        )
        history_requests = []
        for offset, (status, sequence, code, started_at, closed_at, response_value) in enumerate((
                (ReceptionServiceRequest.Status.QUEUED, 1, "reception-api-queued", None, None,
                 {"hidden": "queued response"}),
                (ReceptionServiceRequest.Status.IN_SERVICE, 2, "reception-api-in-service",
                 simulation_start + 240, None, {"hidden": "in-service response"}),
                (ReceptionServiceRequest.Status.ABANDONED, 4, "reception-api-abandoned",
                 simulation_start + 60, simulation_start + 270, {"hidden": "abandoned response"}),
                (ReceptionServiceRequest.Status.TIMED_OUT, 5, "reception-api-timed-out",
                 None, response_event.simulation_time, {"hidden": "timed-out response"}),
        ), start=1):
            trigger_event = WorldEvent.objects.create(
                run=run, sequence=response_event.sequence + offset,
                simulation_time=simulation_start, kind="reception_inquiry_prompt_injected",
                actors=[guest.code], location=reception,
            )
            inquiry = ReceptionInquiryNeed.objects.create(
                run=run, requester=guest, code=f"road-question-{code}",
                question_code="road_status", trigger_event=trigger_event,
                created_at=simulation_start,
            )
            history_requests.append(ReceptionServiceRequest.objects.create(
                run=run, inquiry=inquiry, code=code, sequence=sequence,
                queued_at=simulation_start, deadline_at=simulation_start + 600,
                status=status,
                observed_busy=(status != ReceptionServiceRequest.Status.DELIVERED),
                observed_queue_ahead=offset,
                service_task=(service_task
                              if status == ReceptionServiceRequest.Status.IN_SERVICE else None),
                service_started_at=started_at,
                closed_at=closed_at,
                causal_event=trigger_event,
                response=response_value,
            ))

        run_detail = self.client.get(reverse("runs:detail", args=[run.pk])).json()
        guest_detail = self.client.get(reverse("people:detail", args=[run.pk, guest.code])).json()
        other_detail = self.client.get(reverse("people:detail", args=[run.pk, other_person.code])).json()

        self.assertEqual(run_detail["reception_service"]["capacity"], 1)
        self.assertEqual(run_detail["reception_service"]["requests"]["delivered"], 1)
        self.assertEqual(guest_detail["reception_service_history"], [
            {
                "id": history_requests[0].code,
                "question_code": "road_status",
                "status": ReceptionServiceRequest.Status.QUEUED,
                "queued_at": simulation_start,
                "deadline_at": simulation_start + 600,
                "remaining_seconds": 300,
                "observed_busy": True,
                "observed_queue_ahead": 1,
                "service_started_at": None,
                "response_delivered_at": None,
                "closed_at": None,
                "response": None,
                "source_event_sequence": None,
                "causal_event_sequence": history_requests[0].causal_event.sequence,
                "response_event_sequence": None,
            },
            {
                "id": history_requests[1].code,
                "question_code": "road_status",
                "status": ReceptionServiceRequest.Status.IN_SERVICE,
                "queued_at": simulation_start,
                "deadline_at": simulation_start + 600,
                "remaining_seconds": None,
                "observed_busy": True,
                "observed_queue_ahead": 2,
                "service_started_at": simulation_start + 240,
                "response_delivered_at": None,
                "closed_at": None,
                "response": None,
                "source_event_sequence": None,
                "causal_event_sequence": history_requests[1].causal_event.sequence,
                "response_event_sequence": None,
            },
            {
                "id": request.code,
                "question_code": "road_status",
                "status": ReceptionServiceRequest.Status.DELIVERED,
                "queued_at": simulation_start,
                "deadline_at": simulation_start + 600,
                "remaining_seconds": None,
                "observed_busy": False,
                "observed_queue_ahead": 0,
                "service_started_at": simulation_start + 30,
                "response_delivered_at": response_event.simulation_time,
                "closed_at": response_event.simulation_time,
                "response": request.response,
                "source_event_sequence": report_event.sequence,
                "causal_event_sequence": trigger.sequence,
                "response_event_sequence": response_event.sequence,
            },
            {
                "id": history_requests[2].code,
                "question_code": "road_status",
                "status": ReceptionServiceRequest.Status.ABANDONED,
                "queued_at": simulation_start,
                "deadline_at": simulation_start + 600,
                "remaining_seconds": None,
                "observed_busy": True,
                "observed_queue_ahead": 3,
                "service_started_at": simulation_start + 60,
                "response_delivered_at": None,
                "closed_at": simulation_start + 270,
                "response": None,
                "source_event_sequence": None,
                "causal_event_sequence": history_requests[2].causal_event.sequence,
                "response_event_sequence": None,
            },
            {
                "id": history_requests[3].code,
                "question_code": "road_status",
                "status": ReceptionServiceRequest.Status.TIMED_OUT,
                "queued_at": simulation_start,
                "deadline_at": simulation_start + 600,
                "remaining_seconds": None,
                "observed_busy": True,
                "observed_queue_ahead": 4,
                "service_started_at": None,
                "response_delivered_at": None,
                "closed_at": response_event.simulation_time,
                "response": None,
                "source_event_sequence": None,
                "causal_event_sequence": history_requests[3].causal_event.sequence,
                "response_event_sequence": None,
            },
        ])
        self.assertEqual(other_detail["reception_service_history"], [])
        self.assertTrue(any(item["predicate"] == "reception_service_response"
                            for item in guest_detail["known_evidence"]))
        self.assertFalse(any(item["predicate"] == "reception_service_response"
                             for item in other_detail["known_evidence"]))
        self.assertFalse(any(item["kind"] == "reception_response_delivered"
                             for item in other_detail["events"]))


    def test_meal_seat_observation_is_projected_only_for_its_owner(self):
        run = create_run(person_count=20, seed=202612440, provider="scripted")
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        other_guest = run.people.filter(role=Person.Role.GUEST).exclude(pk=person.pk).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        person.location = restaurant
        person.save(update_fields=["location"])
        requested_at = run.simulation_time - 100
        activity = Activity.objects.create(
            run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=999,
            started_at=requested_at, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.SEATING.value,
            resource_requested_at=requested_at,
        )
        event = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=requested_at, kind=MealServiceEventName.SEAT_QUEUE_JOINED.value,
            actors=[person.code], location=restaurant,
            payload={"activity_id": activity.pk, "people_ahead": 2, "requested_at": requested_at},
        )

        owner_detail = self.client.get(reverse("people:detail", args=[run.pk, person.code])).json()
        other_detail = self.client.get(reverse("people:detail", args=[run.pk, other_guest.code])).json()
        run_detail = self.client.get(reverse("runs:detail", args=[run.pk])).json()

        self.assertEqual(owner_detail["meal_seat_wait"]["activity_id"], str(activity.pk))
        self.assertEqual(owner_detail["meal_seat_wait"]["people_ahead"], 2)
        self.assertEqual(owner_detail["meal_seat_wait"]["requested_at"], requested_at)
        self.assertEqual(owner_detail["meal_seat_wait"]["source_event_sequence"], event.sequence)
        self.assertIsNone(other_detail["meal_seat_wait"])
        public_event = next(item for item in run_detail["events"] if item["sequence"] == event.sequence)
        self.assertNotIn("people_ahead", public_event["payload"])

    def test_continue_wait_choice_count_stays_out_of_run_events_but_in_owner_detail(self):
        run = create_storm_hotel_run(person_count=20, seed=202612445, provider="scripted")
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        person.location = restaurant
        person.intention = ""
        person.save(update_fields=["location", "intention"])
        requested_at = run.simulation_time
        activity = Activity.objects.create(
            run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=restaurant, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=999,
            started_at=requested_at, due_at=requested_at + 600,
            duration_seconds=600, remaining_seconds=600,
            service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.SEATING.value,
            resource_requested_at=requested_at, open_token=person.code,
        )
        WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=requested_at, kind=MealServiceEventName.SEAT_QUEUE_JOINED.value,
            actors=[person.code], location=restaurant,
            payload={"activity_id": activity.pk, "people_ahead": 2, "requested_at": requested_at},
        )
        initial_boundary = freeze_decisions(
            run, person_codes=[person.code], allow_open_activity_person_codes=[person.code],
            meal_seat_observations={str(activity.pk): {"people_ahead": 2}},
        )
        initial_decision = initial_boundary.decisions.get(person=person)
        self.assertEqual(initial_decision.packet["decision_envelope"]["phase"],
                         DecisionPhaseName.INTENTION.value)
        self.assertIsNone(initial_decision.packet["meal_seat_wait"])
        wait_intention = next(option for option in initial_decision.packet["options"]
                              if option.get("intention_code") == IntentionName.HANDLE_MEAL_WAIT.value)
        initial_decision.answer = {"option_id": wait_intention["id"]}
        initial_decision.status = DecisionRequest.Status.ANSWERED
        initial_decision.save(update_fields=["answer", "status"])
        self.assertTrue(resolve_decisions(run)["applied"])
        boundary = freeze_decisions(
            run, person_codes=[person.code], allow_open_activity_person_codes=[person.code],
            meal_seat_observations={str(activity.pk): {"people_ahead": 2}},
        )
        decision = boundary.decisions.get(person=person)
        self.assertEqual(decision.packet["decision_envelope"]["phase"],
                         DecisionPhaseName.ACTION.value)
        self.assertEqual(decision.packet["decision_envelope"]["active_intention"],
                         IntentionName.HANDLE_MEAL_WAIT.value)
        self.assertIsNotNone(decision.packet["meal_seat_wait"])
        option = next(item for item in decision.packet["options"]
                      if item["kind"] == "meal_seat_wait")
        decision.answer = {"option_id": option["id"]}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        applied = WorldEvent.objects.get(run=run, kind="decision_applied", causal_decision=decision)
        run_detail = self.client.get(reverse("runs:detail", args=[run.pk])).json()
        owner_detail = self.client.get(reverse("people:detail", args=[run.pk, person.code])).json()
        public_event = next(item for item in run_detail["events"] if item["sequence"] == applied.sequence)

        self.assertEqual(owner_detail["meal_seat_wait"]["people_ahead"], 2)
        self.assertEqual(public_event["payload"]["meal_seat_wait_action"], "continue_waiting")
        self.assertNotIn("people_ahead", public_event["payload"])
        self.assertNotIn("wait_deadline_at", public_event["payload"])
        self.assertNotIn("reason", public_event["payload"])
        self.assertNotIn("ahead", str(public_event["payload"]).lower())

    def test_run_and_person_meal_projections_show_seats_orders_and_private_history(self):
        run = create_run(person_count=20, seed=20261243, provider="scripted")
        person = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        other_guest = run.people.filter(role=Person.Role.GUEST).exclude(pk=person.pk).order_by("code").first()
        restaurant = run.locations.get(code="restaurant")
        person.location = restaurant
        person.save(update_fields=["location"])
        activity = Activity.objects.create(
            run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=person.location, target=restaurant, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=999,
            started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600, service_window_code=MealWindowName.DINNER.value,
            wait_reason=ActivityWaitReasonName.MEAL_PREPARATION.value,
        )
        event = WorldEvent.objects.create(
            run=run,
            sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time,
            kind=MealServiceEventName.ORDER_PLACED.value,
            actors=[person.code],
            location=restaurant,
            payload={"activity_id": str(activity.pk), "seat_claimed_at": run.simulation_time},
        )
        MealRequest.objects.create(
            run=run, person=person, activity=activity, service_location=restaurant,
            service_window=MealWindowName.DINNER.value, requested_at=run.simulation_time,
            sequence=1, status=MealRequestStatusName.PENDING.value, causal_event=event,
        )

        run_detail = self.client.get(reverse("runs:detail", args=[run.pk])).json()
        person_detail = self.client.get(reverse("people:detail", args=[run.pk, person.code])).json()
        other_detail = self.client.get(reverse("people:detail", args=[run.pk, other_guest.code])).json()

        self.assertEqual(run_detail["meal_service"]["orders"][MealRequestStatusName.PENDING.value], 1)
        restaurant_seats = next(item for item in run_detail["meal_service"]["seats"]
                                if item["location_code"] == restaurant.code)
        self.assertEqual(restaurant_seats["in_use"], 1)
        self.assertEqual(restaurant_seats["capacity"], restaurant.capacities[ActivityName.EAT.value])
        self.assertEqual(restaurant_seats["occupants"], 1)
        run_person = next(item for item in run_detail["people"] if item["id"] == person.code)
        self.assertEqual(run_person["activity"]["wait_reason"],
                         ActivityWaitReasonName.MEAL_PREPARATION.value)
        self.assertEqual(person_detail["meal_history"], [{
            "status": MealRequestStatusName.PENDING.value,
            "service_window": MealWindowName.DINNER.value,
            "service_location": restaurant.name,
            "requested_at": run.simulation_time,
            "ready_at": None,
            "served_at": None,
            "activity_status": Activity.Status.WAITING_RESOURCE.value,
            "causal_event_sequence": event.sequence,
            "causal_decision_id": None,
        }])
        self.assertEqual(other_detail["meal_history"], [])


    def test_room_visit_projection_exposes_only_each_participants_own_response(self):
        run = create_storm_hotel_run(person_count=20, seed=20261242, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code"))
        run.simulation_time = 12 * 3_600
        run.save(update_fields=["simulation_time"])
        task = StaffTask.objects.create(
            run=run, code="fixture:room-visit-projection",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.AVAILABLE,
            target=run.locations.filter(party_code__gt="").order_by("code").first(),
            available_at=run.simulation_time, expires_at=run.simulation_time + 3_600,
        )
        other_room = run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first()
        for guest in guests[2:]:
            guest.location = other_room
        guests[0].location = task.target
        guests[1].location = task.target
        Person.objects.bulk_update(guests, ["location"])
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=task.target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + ROOM_VISIT_RESPONSE_WINDOW_SECONDS,
            duration_seconds=600, remaining_seconds=600, open_token=housekeeper.code,
            staff_task=task,
        )
        arrival = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time,
            kind=RoomVisitEventName.ARRIVED.value, actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )
        allowed = visit.responses.get(person=guests[0])
        allowed.status = RoomVisitResponse.Status.ALLOWED
        allowed.responded_at = run.simulation_time
        allowed.save(update_fields=["status", "responded_at"])

        run_detail = self.client.get(reverse("runs:detail", args=[run.pk])).json()
        people = {person["id"]: person for person in run_detail["people"]}
        visitor_view = people[housekeeper.code]["room_visit"]
        first_guest_view = people[guests[0].code]["room_visit"]
        second_guest_view = people[guests[1].code]["room_visit"]

        self.assertEqual(visitor_view["role"], "requester")
        self.assertEqual(visitor_view["status"], RoomVisitRequest.Status.PENDING)
        self.assertNotIn("responses", visitor_view)
        self.assertNotIn(guests[0].name, str(visitor_view))
        self.assertEqual(first_guest_view["role"], "occupant")
        self.assertEqual(first_guest_view["response"], RoomVisitResponse.Status.ALLOWED)
        self.assertNotIn(guests[1].name, str(first_guest_view))
        self.assertEqual(second_guest_view["response"], RoomVisitResponse.Status.PENDING)
        self.assertNotIn(guests[0].name, str(second_guest_view))
        self.assertIsNone(people[guests[2].code]["room_visit"])

        first_person_detail = self.client.get(
            reverse("people:detail", args=[run.pk, guests[0].code]),
        ).json()
        self.assertEqual(len(first_person_detail["room_visits"]), 1)
        self.assertEqual(first_person_detail["room_visits"][0]["response"],
                         RoomVisitResponse.Status.ALLOWED)
        self.assertNotIn(guests[1].name, str(first_person_detail["room_visits"]))
        request_facts = [item for item in first_person_detail["known_evidence"]
                         if item["predicate"] == EvidencePredicate.ROOM_VISIT_REQUEST.value]
        self.assertEqual(len(request_facts), 1)
        self.assertEqual(request_facts[0]["subject_kind"], "event")
        self.assertEqual(request_facts[0]["subject_id"], visit.code)
        self.assertEqual(request_facts[0]["source_event_sequence"], visit.causal_event.sequence)
        bystander_detail = self.client.get(
            reverse("people:detail", args=[run.pk, guests[2].code]),
        ).json()
        self.assertFalse(any(item["predicate"] == EvidencePredicate.ROOM_VISIT_REQUEST.value
                             and item["subject_id"] == visit.code
                             for item in bystander_detail["known_evidence"]))


    def test_run_projection_shows_work_schedule_and_only_owners_task_in_person_detail(self):
        run = create_run(person_count=12, seed=20261224, provider="scripted")
        task = add_kitchen_work_fixture(run)
        cook = run.people.get(code="staff-cook-1")
        task.owner = cook
        task.status = StaffTask.Status.CLAIMED
        task.save(update_fields=["owner", "status"])
        Activity.objects.create(
            run=run,
            person=cook,
            kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code,
            status=Activity.Status.RUNNING,
            origin=cook.location,
            target=task.target,
            route=[],
            route_index=0,
            stage=ActivityStageName.SERVICE.value,
            created_sequence=1,
            started_at=run.simulation_time,
            due_at=run.simulation_time + 600,
            duration_seconds=600,
            remaining_seconds=600,
            staff_task=task,
        )

        detail = self.client.get(reverse("runs:detail", args=[run.pk])).json()
        people = {person["id"]: person for person in detail["people"]}

        self.assertEqual(detail["staff_tasks"][0]["id"], task.code)
        self.assertEqual(detail["staff_tasks"][0]["owner_id"], cook.code)
        self.assertEqual(people[cook.code]["staff_task"]["id"], task.code)
        self.assertIsNone(people["staff-cook-2"]["staff_task"])
        self.assertEqual(people[cook.code]["activity"]["staff_task_id"], task.code)
        cook_detail = self.client.get(reverse("people:detail", args=[run.pk, cook.code])).json()
        self.assertEqual(cook_detail["staff_task"]["id"], task.code)
        self.assertEqual(cook_detail["staff_task"]["meal_service_location_id"],
                         task.meal_service_location.code)

    def test_operator_schedule_projection_tracks_shift_boundaries_without_leaking_rota_to_guest_packet(self):
        run = create_storm_hotel_run(person_count=12, seed=20261244, provider="scripted")
        day_receptionist = run.people.get(code="staff-reception")
        night_receptionist = run.people.get(code="staff-reception-2")
        run.schedule = {
            **run.schedule,
            "staff_breaks": {
                **run.schedule["staff_breaks"],
                "overnight_cook_late": {"start_seconds": 22 * 3_600,
                                         "end_seconds": 23 * 3_600},
            },
        }
        run.save(update_fields=["schedule"])
        late_overnight_cook = run.people.get(code="staff-cook-4")
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        room = run.locations.get(party_code=guest.party_code)
        guest.location = room
        guest.fatigue = 0.9
        guest.save(update_fields=["location", "fatigue"])
        guest_decision = freeze_decisions(run, person_codes=[guest.code]).decisions.get(person=guest)
        self.assertIsNotNone(guest_decision)
        guest_packet = guest_decision.packet
        self.assertIsNone(guest_packet["person"]["staff_profile"])
        self.assertNotIn("staff_schedule", guest_packet)

        run.simulation_time = 22 * 3_600 + 30 * 60
        run.save(update_fields=["simulation_time"])
        custom_break_run_detail = self.client.get(reverse("runs:detail", args=[run.pk])).json()
        custom_break_person = next(
            item for item in custom_break_run_detail["people"]
            if item["id"] == late_overnight_cook.code
        )
        self.assertTrue(custom_break_person["staff_schedule"]["break_available"])
        self.assertEqual(custom_break_person["staff_schedule"]["next_break_start"], 22 * 3_600)
        self.assertEqual(custom_break_person["staff_schedule"]["next_break_end"], 23 * 3_600)

        expected = (
            (21_599, "off_shift", "day", False, 36_000),
            (21_600, "on_shift", "day", False, 36_000),
            (64_799, "on_shift", "day", False, 122_400),
            (64_800, "off_shift", "day", False, 122_400),
        )
        for simulation_time, duty_state, shift_code, break_available, next_break_start in expected:
            run.simulation_time = simulation_time
            run.save(update_fields=["simulation_time"])
            projected = self.client.get(reverse("runs:detail", args=[run.pk])).json()
            person = next(item for item in projected["people"] if item["id"] == day_receptionist.code)
            schedule = person["staff_schedule"]
            self.assertEqual(schedule["duty_state"], duty_state, f"at {simulation_time}")
            self.assertEqual(schedule["shift_code"], shift_code)
            self.assertEqual(schedule["break_available"], break_available)
            self.assertEqual(schedule["next_break_start"], next_break_start)
            self.assertEqual(schedule["next_break_end"], next_break_start + 3_600)

        run.simulation_time = 10 * 3_600
        run.save(update_fields=["simulation_time"])
        break_detail = self.client.get(reverse("people:detail", args=[run.pk, day_receptionist.code])).json()
        self.assertTrue(break_detail["staff_schedule"]["break_available"])
        self.assertEqual(break_detail["staff_schedule"]["next_break_start"], 10 * 3_600)
        self.assertEqual(break_detail["staff_schedule"]["next_break_end"], 11 * 3_600)

        for simulation_time, duty_state, remaining in (
            (21_599, "on_shift", 1), (21_600, "off_shift", 0),
            (64_799, "off_shift", 0), (64_800, "on_shift", 43_200),
        ):
            run.simulation_time = simulation_time
            run.save(update_fields=["simulation_time"])
            night = self.client.get(
                reverse("people:detail", args=[run.pk, night_receptionist.code]),
            ).json()["staff_schedule"]
            self.assertEqual(night["duty_state"], duty_state, f"at {simulation_time}")
            self.assertEqual(night["shift_code"], "overnight")
            self.assertEqual(night["remaining_shift_seconds"], remaining)
            if simulation_time == 21_599:
                self.assertEqual(night["next_break_start"], 86_400)
                self.assertEqual(night["next_break_end"], 90_000)

    def test_staff_offer_projection_is_visible_to_operators_and_only_its_recipient(self):
        run = create_storm_hotel_run(person_count=20, seed=20261243, provider="scripted")
        task = add_kitchen_work_fixture(run)
        freeze_decisions(run, person_codes=["staff-head-chef"])
        head_chef = run.people.get(job_code="head_chef")
        recipient = run.people.filter(job_code="cook", supervisor=head_chef).order_by("code").first()
        other_cook = run.people.filter(job_code="cook").exclude(pk=recipient.pk).first()
        expiry = run.simulation_time + 600
        due_event = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind=StaffWorkEventName.AVAILABLE.value,
            actors=[recipient.code], location=task.target, payload={"task_id": task.code},
        )
        task.causal_event = due_event
        task.save(update_fields=["causal_event"])
        offer_decision = run.boundaries.order_by("sequence").first().decisions.get(person=head_chef)
        event = WorldEvent.objects.create(
            run=run, sequence=due_event.sequence + 1,
            simulation_time=run.simulation_time,
            kind=StaffWorkEventName.OFFER_CREATED.value, actors=[head_chef.code, recipient.code],
            location=task.target, causal_event_sequence=due_event.sequence,
            causal_decision=offer_decision,
            payload={"task_id": task.code, "offered_to": recipient.code},
        )
        task.status = StaffTask.Status.OFFERED
        task.offered_by = head_chef
        task.offered_to = recipient
        task.offer_expires_at = expiry
        task.causal_event = event
        task.save(update_fields=["status", "offered_by", "offered_to", "offer_expires_at", "causal_event"])

        run_detail = self.client.get(reverse("runs:detail", args=[run.pk])).json()
        projected_people = {person["id"]: person for person in run_detail["people"]}
        offer = next(item for item in run_detail["staff_tasks"] if item["id"] == task.code)

        self.assertEqual(offer["status"], StaffTask.Status.OFFERED)
        self.assertEqual(offer["offered_by_id"], head_chef.code)
        self.assertEqual(offer["offered_by_name"], head_chef.name)
        self.assertEqual(offer["offered_to_id"], recipient.code)
        self.assertEqual(offer["offered_to_name"], recipient.name)
        self.assertEqual(offer["offer_expires_at"], expiry)
        self.assertEqual(projected_people[recipient.code]["staff_task_offers"][0]["id"], task.code)
        self.assertEqual(projected_people[other_cook.code]["staff_task_offers"], [])

        recipient_detail = self.client.get(
            reverse("people:detail", args=[run.pk, recipient.code]),
        ).json()
        other_detail = self.client.get(
            reverse("people:detail", args=[run.pk, other_cook.code]),
        ).json()
        self.assertEqual(recipient_detail["staff_task_offers"][0]["id"], task.code)
        offer_events = [item for item in recipient_detail["events"]
                        if item["kind"] == StaffWorkEventName.OFFER_CREATED.value]
        self.assertEqual(len(offer_events), 1)
        self.assertTrue(offer_events[0]["is_staff_task_offer_event"])
        self.assertEqual(offer_events[0]["causal_event_sequence"], event.causal_event_sequence)
        self.assertEqual(event.causal_decision_id, offer_decision.pk)
        self.assertEqual(offer_events[0]["causal_decision_id"], offer_decision.pk)
        self.assertFalse(any(item["kind"] in {
            StaffWorkEventName.OFFER_CREATED.value,
            StaffWorkEventName.OFFER_ACCEPTED.value,
            StaffWorkEventName.OFFER_DECLINED.value,
            StaffWorkEventName.OFFER_EXPIRED.value,
        } for item in other_detail["events"]))
        self.assertFalse(any(item["is_staff_task_offer_event"] for item in other_detail["events"]))
        self.assertEqual(other_detail["staff_task_offers"], [])

    def test_category_staff_work_offer_projection_preserves_payload_and_recipient_scope(self):
        run = create_storm_hotel_run(person_count=20, seed=20261243, provider="scripted")
        manager = run.people.get(code="staff-manager")
        recipient = run.people.get(code="staff-housekeeping")
        other_staff = run.people.get(code="staff-cook-1")
        rooms = list(run.locations.filter(party_code__gt="").order_by("code")[:2])
        tasks = [StaffTask.objects.create(
            run=run, code=f"room-cleaning:payload-{index}",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.AVAILABLE, target=room,
            available_at=run.simulation_time, expires_at=run.simulation_time + 3_600,
        ) for index, room in enumerate(rooms, start=1)]
        expiry = run.simulation_time + 600
        offer = StaffWorkOffer.objects.create(
            run=run, code="room-work:payload-fixture",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            offered_by=manager, offered_to=recipient,
            candidate_task_codes=[task.code for task in tasks],
            created_at=run.simulation_time, expires_at=expiry,
            status=StaffWorkOfferStatusName.PENDING.value,
            active_key="room-work:payload-fixture-active",
        )

        run_detail = self.client.get(reverse("runs:detail", args=[run.pk])).json()
        people = {person["id"]: person for person in run_detail["people"]}
        run_offer = next(item for item in people[recipient.code]["staff_task_offers"]
                         if item["id"] == offer.code)
        expected_offer = {
            "id": offer.code,
            "template_code": StaffWorkName.GUEST_ROOM_CLEANING.value,
            "meaning": "Clean this guest room.",
            "status": "offered",
            "target_id": None,
            "target": None,
            "category_offer": True,
            "candidate_count": 2,
            "offered_by_id": manager.code,
            "offered_by_name": manager.name,
            "offered_to_id": recipient.code,
            "offered_to_name": recipient.name,
            "offer_expires_at": expiry,
            "available_at": run.simulation_time,
            "expires_at": expiry,
        }
        self.assertEqual(run_offer, expected_offer)
        self.assertFalse(any(item["id"] == offer.code
                             for item in people[other_staff.code]["staff_task_offers"]))

        recipient_detail = self.client.get(
            reverse("people:detail", args=[run.pk, recipient.code]),
        ).json()
        other_detail = self.client.get(
            reverse("people:detail", args=[run.pk, other_staff.code]),
        ).json()
        self.assertIn(expected_offer, recipient_detail["staff_task_offers"])
        self.assertFalse(any(item["id"] == offer.code for item in other_detail["staff_task_offers"]))
