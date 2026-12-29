from django.db import connection
from django.test import TestCase
from django.urls import reverse
from decimal import Decimal
from unittest.mock import patch

from world.knowledge import EvidenceKind, EvidencePredicate
from tools.openapi_contract import load_openapi_document, validate_response
from world.models import (
    Activity, Evidence, V3ChoiceRequest, V3GuestMealScheduleQuestion,
    V3GuestRoomAssignment, V3ScheduledGuestArrival,
)
from world.scenario_contract import LIVE_START
from world.v3.choices import _relevant_meal_schedule_evidence, apply_guest_checkin_choice
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run
from world.v3.reception_communication import (
    apply_meal_schedule_response, freeze_meal_schedule_response,
)
from world.v3.choices import freeze_arriving_guest_choice


class V3GuestReceptionMealScheduleCommunicationTests(TestCase):
    def setUp(self):
        self.run = create_run(
            HotelStart("first_hotel", LIVE_START, 4, 4, 1),
            HotelSettings(seed=881_004), scenario_definition_version="10",
        )
        self.guest = self.run.people.get(code="guest-003")
        V3GuestRoomAssignment.objects.filter(person=self.guest).delete()
        self.guest.location = self.run.locations.get(code="lobby")
        self.guest.save(update_fields=["location"])
        Evidence.objects.filter(
            run=self.run, owner=self.guest,
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
        ).delete()
        self.arrival = V3ScheduledGuestArrival.objects.create(
            run=self.run, person=self.guest, guest_code=self.guest.code,
            arrival_order=99, due_at=self.run.simulation_time,
            arrived_at=self.run.simulation_time,
            status=V3ScheduledGuestArrival.Status.ARRIVED, profile={},
        )
        self.receptionist = self.run.people.get(code="receptionist-001")

    def test_response_packet_projects_the_receptionists_own_pressure_profile(self):
        self.receptionist.hunger_tolerance = Decimal("0.417")
        self.receptionist.hunger_growth_per_hour = Decimal("0.06123")
        self.receptionist.fatigue_tolerance = Decimal("0.883")
        self.receptionist.fatigue_growth_per_hour = Decimal("0.05234")
        self.receptionist.thirst_tolerance = Decimal("0.297")
        self.receptionist.thirst_growth_per_hour = Decimal("0.03987")
        self.receptionist.save(update_fields=(
            "hunger_tolerance", "hunger_growth_per_hour", "fatigue_tolerance",
            "fatigue_growth_per_hour", "thirst_tolerance", "thirst_growth_per_hour",
        ))
        question = self._ask()

        response = freeze_meal_schedule_response(self.run.pk, question.pk)
        definitions = response.packet["pressure_definitions"]

        self.assertEqual(definitions["hunger"]["offers_at"], 0.417)
        self.assertEqual(definitions["hunger"]["growth_per_hour"], 0.06123)
        self.assertEqual(definitions["fatigue"]["offers_at"], 0.883)
        self.assertEqual(definitions["fatigue"]["growth_per_hour"], 0.05234)
        self.assertEqual(definitions["thirst"]["offers_at"], 0.297)
        self.assertEqual(definitions["thirst"]["growth_per_hour"], 0.03987)

    def _ask(self):
        choice = freeze_arriving_guest_choice(self.run.pk, self.guest.pk)
        option = next(option for option in choice.packet["options"]
                      if option.get("action") == "ask_meal_hours")
        choice.status = V3ChoiceRequest.Status.ANSWERED
        choice.answer = {"answer": {
            "request_id": choice.packet["request_id"],
            "option_id": option["id"], "provider": "scripted",
        }}
        choice.save(update_fields=["status", "answer"])
        apply_guest_checkin_choice(choice.pk)
        return V3GuestMealScheduleQuestion.objects.get(ask_choice=choice)

    def _respond(self, question, action):
        choice = freeze_meal_schedule_response(self.run.pk, question.pk)
        self.assertIsNotNone(choice)
        choice.status = V3ChoiceRequest.Status.ANSWERED
        option = next(item for item in choice.packet["options"] if item["action"] == action)
        choice.answer = {"answer": {
            "request_id": choice.packet["request_id"],
            "option_id": option["id"], "provider": "scripted",
        }}
        choice.save(update_fields=["status", "answer"])
        return apply_meal_schedule_response(choice.pk)

    def test_guest_can_ask_only_a_co_present_receptionist_and_answer_transfers_exact_owner_fact(self):
        choice = freeze_arriving_guest_choice(self.run.pk, self.guest.pk)
        asks = [option for option in choice.packet["options"]
                if option.get("action") == "ask_meal_hours"]
        self.assertTrue(asks)
        self.assertIn(self.receptionist.code,
                      {option["recipient_person_id"] for option in asks})
        self.assertNotIn("meal_service_schedule", {
            evidence["predicate"] for evidence in choice.packet["known_evidence"]
        })

        choice.delete()
        question = self._ask()
        response = freeze_meal_schedule_response(self.run.pk, question.pk)
        self.assertEqual(response, freeze_meal_schedule_response(self.run.pk, question.pk))
        schedule_context = next(
            evidence for evidence in response.packet["known_evidence"]
            if evidence["predicate"] == EvidencePredicate.MEAL_SERVICE_SCHEDULE.value
        )
        self.assertEqual(schedule_context["value"], question.source_evidence.value)
        response, evidence, _ = self._respond(question, "answer")

        question.refresh_from_db()
        source = question.source_evidence
        self.assertEqual(evidence.owner_id, self.guest.pk)
        self.assertEqual(evidence.value, self.run.v3_configuration["effective_settings"]["meal_service_windows"])
        self.assertEqual(evidence.value, source.value)
        self.assertEqual(evidence.kind, EvidenceKind.REPORTED.value)
        self.assertEqual(evidence.event_id, question.response_event_id)
        self.assertEqual(question.response_event.actors,
                         [self.receptionist.code, self.guest.code])
        self.assertEqual(question.response_event.causal_event_sequence,
                         question.request_event.sequence)
        from world.history.event_history import PERSON_SCOPED_EVENT_KINDS
        self.assertIn(question.request_event.kind, PERSON_SCOPED_EVENT_KINDS)
        self.assertIn(question.response_event.kind, PERSON_SCOPED_EVENT_KINDS)
        if connection.vendor == "mysql":
            from world.history.event_history import public_run_events
            from world.history.person_history import _person_event_scope
            self.assertFalse(public_run_events(self.run).filter(
                pk__in=(question.request_event_id, question.response_event_id),
            ).exists())
            self.assertTrue(_person_event_scope(
                run_id=self.run.pk, person_code=self.guest.code, person_id=self.guest.pk,
            ).filter(pk=question.response_event_id).exists())
        self.assertEqual(
            question.response_event.payload["meal_service_windows"], evidence.value,
        )
        self.assertEqual(
            _relevant_meal_schedule_evidence(
                self.run, self.guest,
                [type("MealOption", (), {"kind": "restaurant_meal_choice"})()],
            )[0].value,
            evidence.value,
        )
        self.assertFalse(Evidence.objects.filter(
            run=self.run, owner=self.run.people.get(code="guest-004"),
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
            event=question.response_event,
        ).exists())

    def test_decline_is_private_and_does_not_grant_schedule_evidence(self):
        question = self._ask()
        _, evidence, _ = self._respond(question, "decline")

        self.assertIsNone(evidence)
        question.refresh_from_db()
        self.assertEqual(question.status, V3GuestMealScheduleQuestion.Status.DECLINED)
        self.assertIsNone(question.response_event_id)
        self.assertFalse(Evidence.objects.filter(
            run=self.run, owner=self.guest,
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
        ).exists())
        detail = self.client.get(reverse("people:detail", args=[
            self.run.pk, self.guest.code,
        ]) + "?history=bounded").json()
        self.assertEqual(detail["meal_schedule_communications"], [])

    def test_answered_schedule_appears_only_in_recipients_personal_communication_history(self):
        question = self._ask()
        _, evidence, _ = self._respond(question, "answer")
        question.refresh_from_db()
        self.guest.refresh_from_db()
        self.receptionist.refresh_from_db()

        recipient_response = self.client.get(reverse("people:detail", args=[
            self.run.pk, self.guest.code,
        ]) + "?history=bounded")
        self.assertEqual(recipient_response.status_code, 200)
        recipient = recipient_response.json()
        validate_response(
            recipient,
            {"$ref": "#/components/schemas/PersonDetail"},
            load_openapi_document(),
        )

        self.assertEqual(recipient["meal_schedule_communications"], [{
            "sender_code": self.receptionist.code,
            "sender_name": self.receptionist.name,
            "recipient_code": self.guest.code,
            "communicated_at": question.response_event.simulation_time,
            "source_event_sequence": question.response_event.sequence,
            "meal_service_windows": evidence.value,
        }])
        sender = self.client.get(reverse("people:detail", args=[
            self.run.pk, self.receptionist.code,
        ]) + "?history=bounded").json()
        unrelated_guest = self.client.get(reverse("people:detail", args=[
            self.run.pk, "guest-004",
        ]) + "?history=bounded").json()
        self.assertEqual(sender["meal_schedule_communications"], [])
        self.assertEqual(unrelated_guest["meal_schedule_communications"], [])

        from world.history.event_history import public_run_events
        self.assertFalse(public_run_events(self.run).filter(
            pk=question.response_event_id,
        ).exists())

    def test_no_ask_option_without_a_co_present_receptionist_or_when_guest_already_knows(self):
        lobby_choice = freeze_arriving_guest_choice(self.run.pk, self.guest.pk)
        self.assertTrue(any(option.get("action") == "ask_meal_hours"
                            for option in lobby_choice.packet["options"]))
        lobby_choice.delete()

        lobby = self.run.locations.get(code="lobby")
        busy_activities = [Activity.objects.create(
            run=self.run, person=receptionist, kind="pursue_activity",
            activity_code="rest", status=Activity.Status.RUNNING,
            origin=lobby, target=lobby, created_sequence=index,
            started_at=self.run.simulation_time, due_at=self.run.simulation_time + 300,
        ) for index, receptionist in enumerate(
            self.run.people.filter(job_code=self.receptionist.job_code).order_by("code"), 1,
        )]
        busy_choice = freeze_arriving_guest_choice(self.run.pk, self.guest.pk)
        self.assertFalse(any(option.get("action") == "ask_meal_hours"
                             for option in busy_choice.packet["options"]))
        busy_choice.delete()
        Activity.objects.filter(pk__in=[activity.pk for activity in busy_activities]).delete()

        kitchen = self.run.locations.get(code="kitchen")
        self.run.people.filter(job_code=self.receptionist.job_code).update(location_id=kitchen.pk)
        self.assertFalse(self.run.people.filter(
            job_code=self.receptionist.job_code, location__code="lobby",
        ).exists())
        away_choice = freeze_arriving_guest_choice(self.run.pk, self.guest.pk)
        self.assertFalse(any(option.get("action") == "ask_meal_hours"
                             for option in away_choice.packet["options"]))
        away_choice.delete()
        self.run.people.filter(job_code=self.receptionist.job_code).update(
            location_id=self.run.locations.get(code="lobby").pk,
        )

        Evidence.objects.filter(
            run=self.run, owner__job_code=self.receptionist.job_code,
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
        ).delete()
        missing_fact_choice = freeze_arriving_guest_choice(self.run.pk, self.guest.pk)
        self.assertFalse(any(option.get("action") == "ask_meal_hours"
                             for option in missing_fact_choice.packet["options"]))
        missing_fact_choice.delete()

        receptionists = self.run.people.filter(job_code=self.receptionist.job_code)
        Evidence.objects.bulk_create([Evidence(
            run=self.run, owner=receptionist, subject_kind="world", subject_code="restaurant",
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
            value={"breakfast": {"start_seconds": -1}}, kind=EvidenceKind.GENERATED.value,
            source="test", learned_at=self.run.simulation_time,
            effective_at=self.run.simulation_time,
        ) for receptionist in receptionists])
        malformed_fact_choice = freeze_arriving_guest_choice(self.run.pk, self.guest.pk)
        self.assertFalse(any(option.get("action") == "ask_meal_hours"
                             for option in malformed_fact_choice.packet["options"]))
        malformed_fact_choice.delete()
        Evidence.objects.filter(
            run=self.run, owner__job_code=self.receptionist.job_code,
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
        ).delete()

        Evidence.objects.create(
            run=self.run, owner=self.guest, subject_kind="world", subject_code="restaurant",
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
            value=self.run.v3_configuration["effective_settings"]["meal_service_windows"],
            kind=EvidenceKind.REPORTED.value, source="test", learned_at=self.run.simulation_time,
            effective_at=self.run.simulation_time,
        )
        knows_choice = freeze_arriving_guest_choice(self.run.pk, self.guest.pk)
        self.assertFalse(any(option.get("action") == "ask_meal_hours"
                             for option in knows_choice.packet["options"]))

    def test_definition_nine_keeps_the_existing_no_question_packet(self):
        prior = create_run(
            HotelStart("first_hotel", LIVE_START, 4, 4, 1),
            HotelSettings(seed=881_009), scenario_definition_version="9",
        )
        guest = prior.people.get(code="guest-003")
        V3GuestRoomAssignment.objects.filter(person=guest).delete()
        guest.location = prior.locations.get(code="lobby")
        guest.save(update_fields=["location"])
        Evidence.objects.filter(
            run=prior, owner=guest,
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
        ).delete()
        V3ScheduledGuestArrival.objects.create(
            run=prior, person=guest, guest_code=guest.code, arrival_order=99,
            due_at=prior.simulation_time, arrived_at=prior.simulation_time,
            status=V3ScheduledGuestArrival.Status.ARRIVED, profile={},
        )

        choice = freeze_arriving_guest_choice(prior.pk, guest.pk)

        self.assertFalse(any(option.get("action") == "ask_meal_hours"
                             for option in choice.packet["options"]))

    def test_unavailable_receptionist_cannot_answer_a_frozen_question(self):
        question = self._ask()
        response = freeze_meal_schedule_response(self.run.pk, question.pk)
        response.status = V3ChoiceRequest.Status.ANSWERED
        answer = next(option for option in response.packet["options"]
                      if option["action"] == "answer")
        response.answer = {"answer": {
            "request_id": response.packet["request_id"],
            "option_id": answer["id"], "provider": "scripted",
        }}
        response.save(update_fields=["status", "answer"])
        self.receptionist.location = self.run.locations.get(code="kitchen")
        self.receptionist.save(update_fields=["location"])

        _, evidence, _ = apply_meal_schedule_response(response.pk)

        self.assertIsNone(evidence)
        question.refresh_from_db()
        self.assertEqual(question.status, V3GuestMealScheduleQuestion.Status.UNAVAILABLE)
        self.assertFalse(Evidence.objects.filter(
            run=self.run, owner=self.guest,
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
        ).exists())

    def test_run_worker_dispatches_the_named_receptionist_response_choice(self):
        question = self._ask()

        def scripted_answer(choice_id, **kwargs):
            choice = V3ChoiceRequest.objects.get(pk=choice_id)
            option = next(item for item in choice.packet["options"]
                          if item["action"] == "answer")
            choice.status = V3ChoiceRequest.Status.ANSWERED
            choice.answer = {"answer": {
                "request_id": choice.packet["request_id"],
                "option_id": option["id"], "provider": "scripted",
            }}
            choice.save(update_fields=["status", "answer"])
            return choice

        from world.v3 import worker
        with patch("world.v3.worker.resolve_frozen_choice", side_effect=scripted_answer), \
                patch("world.v3.worker.runtime_from_sql_snapshot", return_value=None):
            _, result = worker.resolve_receptionist_one(
                self.run, runtime=None, owner_id=None, fencing_generation=None,
                command_id=None,
            )

        question.refresh_from_db()
        self.assertEqual(question.status, V3GuestMealScheduleQuestion.Status.ANSWERED)
        self.assertEqual(question.response_choice.person_id, self.receptionist.pk)
        self.assertEqual(question.response_choice.packet["person"]["id"], self.receptionist.code)
        self.assertTrue(result["meal_schedule_communicated"])
        self.assertTrue(Evidence.objects.filter(
            run=self.run, owner=self.guest,
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
            event_id=question.response_event_id,
        ).exists())

    def test_answer_event_and_owner_evidence_roll_back_together_then_retry_once(self):
        question = self._ask()
        response = freeze_meal_schedule_response(self.run.pk, question.pk)
        answer = next(option for option in response.packet["options"]
                      if option["action"] == "answer")
        response.status = V3ChoiceRequest.Status.ANSWERED
        response.answer = {"answer": {
            "request_id": response.packet["request_id"],
            "option_id": answer["id"], "provider": "scripted",
        }}
        response.save(update_fields=["status", "answer"])

        with patch("world.v3.reception_communication.Evidence.objects.create",
                   side_effect=RuntimeError("injected Evidence write failure")):
            with self.assertRaisesRegex(RuntimeError, "Evidence write failure"):
                apply_meal_schedule_response(response.pk)

        question.refresh_from_db()
        self.assertEqual(question.status, V3GuestMealScheduleQuestion.Status.PENDING)
        self.assertIsNone(question.response_event_id)
        self.assertFalse(Evidence.objects.filter(
            run=self.run, owner=self.guest,
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
            event__kind="v3.guest.meal_schedule_communicated",
        ).exists())

        apply_meal_schedule_response(response.pk)
        question.refresh_from_db()
        self.assertEqual(question.status, V3GuestMealScheduleQuestion.Status.ANSWERED)
        self.assertEqual(Evidence.objects.filter(
            run=self.run, owner=self.guest,
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
            event__kind="v3.guest.meal_schedule_communicated",
        ).count(), 1)
