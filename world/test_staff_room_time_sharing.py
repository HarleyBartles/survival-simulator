from copy import deepcopy
from unittest.mock import patch

from django.db.models import Max
from django.test import TestCase

from world.codex import (ActivityKindName, ActivityStageName, DecisionPacket,
                         ReceptionQuestionName, ReceptionServiceEventName,
                         StaffJobName, StaffScheduleName, StaffWorkName)
from world.models import (Activity, Boundary, Connection, DecisionRequest, Evidence, Location, Person,
                          ReceptionInquiryNeed, ReceptionServiceRequest, Run,
                          StaffRoomAllocation, StaffRoomSleepingPlace,
                          StaffRoomTimeShareConsent, StaffRoomTimeShareRequest,
                          StaffRoomTimeShareReservation, StaffTask, WorldEvent)
from world.engine import advance_to_next_boundary
from world.decision import DecisionError
from world.services import (_apply_boundary, _queue_staff_room_time_share, _snapshot,
                            advance_run)
from world.scenario_contract import ScenarioName
from world.test_staff_fixtures import (LegacyJointChoiceServiceTests,
                                       freeze_legacy_decisions as freeze_decisions)


class StaffRoomTimeSharingLifecycleTests(LegacyJointChoiceServiceTests, TestCase):
    def setUp(self):
        super().setUp()
        self.start = 8 * 3_600
        self.run = Run.objects.create(
            seed=2026121402, simulation_time=self.start, provider="scripted",
            scenario=ScenarioName.MANAGEMENT_COVERAGE_CONTROL.value,
            staff_room_count=6, staff_room_time_sharing_enabled=True,
        )
        self.reception = Location.objects.create(
            run=self.run, code="reception", name="Reception", x=0, y=0,
            access_roles=[Person.Role.GUEST, Person.Role.STAFF],
            known_to_roles=[Person.Role.GUEST, Person.Role.STAFF],
        )
        self.room = Location.objects.create(
            run=self.run, code="staff-bedroom-01", name="Staff bedroom 01", x=10, y=0,
            activities=["sleep"], capacities={"sleep": 2}, setting="private",
            access_roles=[Person.Role.STAFF], known_to_roles=[Person.Role.STAFF],
            designated_staff_bedroom=True, occupant_capacity=2, sleeping_capacity=2,
        )
        self.manager = Person.objects.create(
            run=self.run, code="staff-manager", name="Manager", role=Person.Role.STAFF,
            job_code=StaffJobName.HOTEL_MANAGER.value,
            staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
            age=40, gender="female", location=self.reception,
        )
        self.receptionist = Person.objects.create(
            run=self.run, code="staff-receptionist", name="Receptionist", role=Person.Role.STAFF,
            job_code=StaffJobName.RECEPTIONIST.value,
            staff_schedule_code=StaffScheduleName.DAY_RECEPTIONIST.value,
            supervisor=self.manager, age=32, gender="male", location=self.reception,
        )
        self.holder = Person.objects.create(
            run=self.run, code="staff-holder", name="Current Holder", role=Person.Role.STAFF,
            job_code=StaffJobName.SECURITY_OFFICER.value,
            staff_schedule_code=StaffScheduleName.OVERNIGHT_SECURITY.value,
            supervisor=self.manager, age=35, gender="female", location=self.reception,
            known_location_codes=["reception", "staff-bedroom-01"],
        )
        self.second_holder = Person.objects.create(
            run=self.run, code="staff-holder-2", name="Second Current Holder", role=Person.Role.STAFF,
            job_code=StaffJobName.SECURITY_OFFICER.value,
            staff_schedule_code=StaffScheduleName.OVERNIGHT_SECURITY.value,
            supervisor=self.manager, age=37, gender="male", location=self.reception,
            known_location_codes=["reception", "staff-bedroom-01"],
        )
        self.requester = Person.objects.create(
            run=self.run, code="staff-requester", name="Requesting Staff", role=Person.Role.STAFF,
            job_code=StaffJobName.SECURITY_OFFICER.value,
            staff_schedule_code=StaffScheduleName.OVERNIGHT_SECURITY.value,
            supervisor=self.manager, age=30, gender="nonbinary", location=self.reception,
            known_location_codes=["reception"], fatigue=0.9,
            traits={"composure": 0.5, "risk_tolerance": 0.5, "patience": 0.6,
                    "social_preference": 0.5},
        )
        self.observer = Person.objects.create(
            run=self.run, code="staff-observer", name="Uninvolved Staff", role=Person.Role.STAFF,
            job_code=StaffJobName.SECURITY_OFFICER.value,
            staff_schedule_code=StaffScheduleName.OVERNIGHT_SECURITY.value,
            supervisor=self.manager, age=29, gender="female", location=self.reception,
            known_location_codes=["reception"], fatigue=0.9,
            traits={"composure": 0.5, "risk_tolerance": 0.5, "patience": 0.6,
                    "social_preference": 0.5},
        )
        self.slot = StaffRoomSleepingPlace.objects.create(
            run=self.run, room=self.room, ordinal=1,
        )
        self.second_slot = StaffRoomSleepingPlace.objects.create(
            run=self.run, room=self.room, ordinal=2,
        )
        self.allocation_event = self.event(
            "staff_room_offer_accepted", [self.holder.code], self.room,
            {"room_code": self.room.code, "outcome": "allocated"},
        )
        self.allocation = StaffRoomAllocation.objects.create(
            run=self.run, person=self.holder, room=self.room, sleeping_place=self.slot,
            allocated_at=self.start, causal_event=self.allocation_event,
        )
        self.second_allocation_event = self.event(
            "staff_room_offer_accepted", [self.second_holder.code], self.room,
            {"room_code": self.room.code, "outcome": "allocated"},
        )
        self.second_allocation = StaffRoomAllocation.objects.create(
            run=self.run, person=self.second_holder, room=self.room, sleeping_place=self.second_slot,
            allocated_at=self.start, causal_event=self.second_allocation_event,
        )
        policy_event = self.event("staff_accommodation_policy_provided", [self.requester.code], self.reception,
                                  {"service": "staff_accommodation"})
        Evidence.objects.create(
            run=self.run, owner=self.requester, event=policy_event,
            subject_kind="world", subject_code="hotel", predicate="staff_accommodation_policy",
            value={"location_code": "reception"}, kind="reported", source="staff_briefing",
            learned_at=self.start - 1, effective_at=self.start - 1,
        )
        observer_policy_event = self.event(
            "staff_accommodation_policy_provided", [self.observer.code], self.reception,
            {"service": "staff_accommodation"},
        )
        Evidence.objects.create(
            run=self.run, owner=self.observer, event=observer_policy_event,
            subject_kind="world", subject_code="hotel", predicate="staff_accommodation_policy",
            value={"location_code": "reception"}, kind="reported", source="staff_briefing",
            learned_at=self.start - 1, effective_at=self.start - 1,
        )

    def event(self, kind, actors, location, payload):
        sequence = self.run.events.aggregate(value=Max("sequence"))["value"] or 0
        return WorldEvent.objects.create(
            run=self.run, sequence=sequence + 1, simulation_time=self.start,
            kind=kind, actors=actors, location=location, payload=payload,
        )

    def create_in_service_request(self):
        trigger = self.event("reception_inquiry_created", [self.requester.code], self.reception,
                             {"question_code": ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value})
        inquiry = ReceptionInquiryNeed.objects.create(
            run=self.run, requester=self.requester, code="time-share-inquiry",
            question_code=ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value,
            trigger_event=trigger, created_at=self.start,
        )
        task = StaffTask.objects.create(
            run=self.run, code="reception-task-time-share",
            template_code=StaffWorkName.RECEPTION_SERVICE.value,
            status=StaffTask.Status.CLAIMED, target=self.reception,
            available_at=self.start, expires_at=self.start + 1_800,
            owner=self.receptionist, causal_event=trigger,
        )
        request = ReceptionServiceRequest.objects.create(
            run=self.run, inquiry=inquiry, code="time-share-service-request", sequence=1,
            queued_at=self.start - 60, deadline_at=self.start + 900,
            status=ReceptionServiceRequest.Status.IN_SERVICE, service_task=task,
            service_started_at=self.start, causal_event=trigger,
        )
        Activity.objects.create(
            run=self.run, person=self.receptionist, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=StaffWorkName.RECEPTION_SERVICE.value, staff_task=task,
            status=Activity.Status.RUNNING, origin=self.reception, target=self.reception,
            route=[], route_index=0, stage=ActivityStageName.SERVICE.value,
            created_sequence=1, started_at=self.start, due_at=self.start + 30,
            duration_seconds=30, remaining_seconds=30, open_token=self.receptionist.code,
        )
        return inquiry, request

    def create_delivered_proposal(self):
        inquiry, service_request = self.create_in_service_request()
        response_event = self.event(
            ReceptionServiceEventName.RESPONSE_DELIVERED.value,
            [self.requester.code, self.receptionist.code], self.reception,
            {"request_id": service_request.code, "response": {"result": "request_received"}},
        )
        service_request.status = ReceptionServiceRequest.Status.DELIVERED
        service_request.response_delivered_at = self.start
        service_request.closed_at = self.start
        service_request.response_event = response_event
        service_request.response = {"result": "request_received"}
        service_request.save(update_fields=["status", "response_delivered_at", "closed_at",
                                            "response_event", "response"])
        inquiry.status = ReceptionInquiryNeed.Status.ANSWERED
        inquiry.answered_at = self.start
        inquiry.resolved_by_request = service_request
        inquiry.save(update_fields=["status", "answered_at", "resolved_by_request"])
        proposal = StaffRoomTimeShareRequest.objects.create(
            run=self.run, code="staff-time-share:time-share-service-request",
            sleeping_place=self.slot, reception_request=service_request,
            requester=self.requester, holder=self.holder, requested_at=self.start,
            interval_end_at=self.start + 36_000,
            sleeping_place_generation=self.slot.generation,
            holder_allocation_event_sequence=self.allocation_event.sequence,
            status=StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
            reception_response_event=response_event,
        )
        StaffRoomTimeShareReservation.objects.create(sleeping_place=self.slot, request=proposal)
        consent = StaffRoomTimeShareConsent.objects.create(
            request=proposal, person=self.holder, role=StaffRoomTimeShareConsent.Role.HOLDER,
        )
        return proposal, consent

    def test_proposal_is_created_only_after_reception_delivery_is_persisted(self):
        _inquiry, service_request = self.create_in_service_request()

        self.assertFalse(StaffRoomTimeShareRequest.objects.exists())
        advance_run(self.run)

        service_request.refresh_from_db()
        proposals = StaffRoomTimeShareRequest.objects.filter(reception_request=service_request)
        self.assertEqual(proposals.count(), 1,
                         "persisted reception completion must create exactly one proposal")
        proposal = proposals.get()
        completion = self.run.events.get(
            kind=ReceptionServiceEventName.SERVICE_COMPLETED.value,
            payload__request_id=service_request.code,
        )
        self.assertEqual(service_request.status, ReceptionServiceRequest.Status.DELIVERED)
        self.assertIsNotNone(service_request.response_event_id)
        self.assertEqual(service_request.response_event.causal_event_sequence, completion.sequence)
        self.assertEqual(proposal.reception_response_event_id, service_request.response_event_id)
        self.assertEqual(proposal.reception_request_id, service_request.pk)
        self.assertEqual(proposal.requester_id, self.requester.pk)
        self.assertEqual(proposal.holder_id, self.holder.pk)
        self.assertEqual(proposal.sleeping_place_id, self.slot.pk)
        self.assertEqual(self.second_slot.ordinal, 2)
        self.assertEqual(self.second_allocation.sleeping_place_id, self.second_slot.pk)
        self.assertEqual(proposal.status, StaffRoomTimeShareRequest.Status.PENDING_HOLDER)
        self.assertTrue(StaffRoomTimeShareReservation.objects.filter(
            sleeping_place=self.slot, request=proposal,
        ).exists())
        self.assertTrue(StaffRoomTimeShareConsent.objects.filter(
            request=proposal, person=self.holder, role=StaffRoomTimeShareConsent.Role.HOLDER,
            status=StaffRoomTimeShareConsent.Status.PENDING,
        ).exists())

    def test_time_sharing_request_choice_persists_inquiry_and_travel_before_delivery(self):
        origin = Location.objects.create(
            run=self.run, code="staff-lobby", name="Staff lobby", x=5, y=0,
            access_roles=[Person.Role.STAFF], known_to_roles=[Person.Role.STAFF],
        )
        Connection.objects.create(
            run=self.run, origin=origin, destination=self.reception, travel_seconds=45,
        )
        self.requester.location = origin
        self.requester.save(update_fields=["location"])

        boundary = freeze_decisions(self.run, person_codes=[self.requester.code])
        decision = boundary.decisions.get(person=self.requester)
        option = next(item for item in decision.packet["options"]
                      if item.get("kind") == "staff_room_time_sharing_request")
        decision.answer = {"option_id": option["id"], "provider": "scripted",
                           "model": "time-share-request-test"}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        event_before = self.run.events.aggregate(value=Max("sequence"))["value"] or 0
        activity_before = self.run.activities.aggregate(value=Max("created_sequence"))["value"] or 0

        _apply_boundary(boundary.pk)

        inquiry = ReceptionInquiryNeed.objects.get(
            run=self.run, requester=self.requester,
            code=f"staff-time-share-inquiry:{self.requester.code}:{event_before + 1}",
        )
        event = inquiry.trigger_event
        self.assertEqual(inquiry.question_code, ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value)
        self.assertEqual(event.sequence, event_before + 1)
        self.assertEqual(event.kind, ReceptionServiceEventName.INQUIRY_CREATED.value)
        self.assertEqual(event.actors, [self.requester.code])
        self.assertEqual(event.location_id, origin.pk)
        self.assertEqual(event.causal_decision_id, decision.pk)
        self.assertEqual(event.payload, {
            "question_code": ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value,
            "source": "staff_choice", "target_location_id": self.reception.code,
        })
        activity = Activity.objects.get(run=self.run, person=self.requester, reception_inquiry=inquiry)
        self.assertEqual(activity.created_sequence, activity_before + 1)
        self.assertEqual(activity.causal_decision_id, decision.pk)
        self.assertEqual(activity.origin_id, origin.pk)
        self.assertEqual(activity.target_id, self.reception.pk)
        self.assertEqual(activity.route, [{"to": self.reception.code, "seconds": 45}])
        self.assertEqual(activity.stage, ActivityStageName.TRAVEL.value)
        self.assertEqual(activity.due_at, self.start + 45)
        self.assertFalse(StaffRoomTimeShareRequest.objects.exists())
        self.assertFalse(StaffRoomTimeShareConsent.objects.exists())
        self.assertFalse(StaffRoomTimeShareReservation.objects.exists())

    def test_reception_reports_not_completed_when_no_place_can_be_proposed(self):
        _inquiry, service_request = self.create_in_service_request()

        with patch("world.services._queue_staff_room_time_share", return_value=None):
            advance_run(self.run)

        service_request.refresh_from_db()
        self.assertEqual(service_request.status, ReceptionServiceRequest.Status.DELIVERED)
        self.assertEqual(service_request.response["result"], "not_completed")
        self.assertEqual(service_request.response_event.payload["response"]["result"], "not_completed")
        self.assertFalse(StaffRoomTimeShareRequest.objects.filter(
            reception_request=service_request,
        ).exists())

    def test_delivery_after_requester_shift_start_cannot_create_proposal(self):
        inquiry, service_request = self.create_in_service_request()
        interval_end = self.start + 12 * 3_600
        response_event = self.event(
            ReceptionServiceEventName.RESPONSE_DELIVERED.value,
            [self.requester.code, self.receptionist.code], self.reception,
            {"request_id": service_request.code, "response": {"result": "request_received"}},
        )
        response_event.simulation_time = interval_end
        response_event.save(update_fields=["simulation_time"])
        service_request.status = ReceptionServiceRequest.Status.DELIVERED
        service_request.response_delivered_at = interval_end
        service_request.closed_at = interval_end
        service_request.response_event = response_event
        service_request.response = {"result": "request_received"}
        service_request.save(update_fields=["status", "response_delivered_at", "closed_at",
                                            "response_event", "response"])
        inquiry.status = ReceptionInquiryNeed.Status.ANSWERED
        inquiry.answered_at = interval_end
        inquiry.resolved_by_request = service_request
        inquiry.save(update_fields=["status", "answered_at", "resolved_by_request"])
        self.run.simulation_time = interval_end
        self.run.save(update_fields=["simulation_time"])

        proposal = _queue_staff_room_time_share(self.run, self.requester, service_request)

        self.assertIsNone(proposal)
        self.assertFalse(StaffRoomTimeShareRequest.objects.filter(
            reception_request=service_request,
        ).exists())

    def test_competing_requests_use_the_unreserved_least_proposed_slot(self):
        first, _consent = self.create_delivered_proposal()
        self.assertEqual(first.sleeping_place_id, self.slot.pk)

        trigger = self.event(
            "reception_inquiry_created", [self.observer.code], self.reception,
            {"question_code": ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value},
        )
        inquiry = ReceptionInquiryNeed.objects.create(
            run=self.run, requester=self.observer, code="time-share-inquiry-second",
            question_code=ReceptionQuestionName.STAFF_ROOM_TIME_SHARING.value,
            trigger_event=trigger, created_at=self.start,
        )
        response_event = self.event(
            ReceptionServiceEventName.RESPONSE_DELIVERED.value,
            [self.observer.code, self.receptionist.code], self.reception,
            {"request_id": "time-share-service-request-second",
             "response": {"result": "request_received"}},
        )
        service_request = ReceptionServiceRequest.objects.create(
            run=self.run, inquiry=inquiry, code="time-share-service-request-second", sequence=2,
            queued_at=self.start - 60, deadline_at=self.start + 900,
            status=ReceptionServiceRequest.Status.DELIVERED, service_started_at=self.start - 30,
            response_delivered_at=self.start, closed_at=self.start,
            causal_event=trigger, response_event=response_event,
            response={"result": "request_received"},
        )
        inquiry.status = ReceptionInquiryNeed.Status.ANSWERED
        inquiry.answered_at = self.start
        inquiry.resolved_by_request = service_request
        inquiry.save(update_fields=["status", "answered_at", "resolved_by_request"])

        second = _queue_staff_room_time_share(self.run, self.observer, service_request)

        self.assertIsNotNone(second)
        self.assertEqual(second.sleeping_place_id, self.second_slot.pk)
        self.assertEqual(second.holder_id, self.second_holder.pk)
        self.assertFalse(StaffRoomTimeShareReservation.objects.filter(
            sleeping_place=self.slot, request=second,
        ).exists())
        self.assertTrue(StaffRoomTimeShareReservation.objects.filter(
            sleeping_place=self.second_slot, request=second,
        ).exists())

    def test_stale_allocation_generation_closes_request_before_packet_delivery(self):
        proposal, consent = self.create_delivered_proposal()
        self.slot.generation += 1
        self.slot.save(update_fields=["generation"])

        boundary = freeze_decisions(self.run, person_codes=[self.holder.code])

        proposal.refresh_from_db()
        consent.refresh_from_db()
        self.allocation.refresh_from_db()
        self.assertEqual(proposal.status, StaffRoomTimeShareRequest.Status.STALE)
        self.assertEqual(proposal.resolved_at, self.run.simulation_time)
        self.assertEqual(consent.status, StaffRoomTimeShareConsent.Status.CANCELLED)
        self.assertFalse(StaffRoomTimeShareReservation.objects.filter(request=proposal).exists())
        self.assertEqual(self.allocation.person_id, self.holder.pk)
        decision = boundary.decisions.get(person=self.holder)
        self.assertFalse(any(item["kind"] == "staff_room_time_sharing"
                             for item in decision.packet["options"]))

    def test_old_generation_packet_cannot_approve_a_released_slot(self):
        proposal, _consent = self.create_delivered_proposal()
        holder_boundary = freeze_decisions(self.run, person_codes=[self.holder.code])
        decision = holder_boundary.decisions.get(person=self.holder)
        accept = next(item for item in decision.packet["options"]
                      if item["kind"] == "staff_room_time_sharing" and item["action"] == "holder_accept")
        decision.answer = {"option_id": accept["id"], "provider": "scripted",
                           "model": "time-share-test"}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        self.slot.generation += 1
        self.slot.save(update_fields=["generation"])

        with self.assertRaisesMessage(DecisionError, "private time-sharing choice is stale"):
            _apply_boundary(holder_boundary.pk)

        proposal.refresh_from_db()
        self.allocation.refresh_from_db()
        self.assertEqual(proposal.status, StaffRoomTimeShareRequest.Status.PENDING_HOLDER)
        self.assertEqual(self.allocation.person_id, self.holder.pk)
        self.assertFalse(StaffRoomAllocation.objects.filter(run=self.run, person=self.requester).exists())

    def test_holder_decline_persists_private_decline_without_transferring_room(self):
        proposal, consent = self.create_delivered_proposal()
        boundary = freeze_decisions(self.run, person_codes=[self.holder.code])
        decision = boundary.decisions.get(person=self.holder)
        decline = next(item for item in decision.packet["options"]
                       if item["kind"] == "staff_room_time_sharing"
                       and item["action"] == "holder_decline")
        decision.answer = {"option_id": decline["id"], "provider": "scripted",
                           "model": "time-share-test"}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        proposal.refresh_from_db()
        consent.refresh_from_db()
        self.allocation.refresh_from_db()
        self.slot.refresh_from_db()
        self.assertEqual(consent.status, StaffRoomTimeShareConsent.Status.DECLINED)
        self.assertEqual(consent.response_event.kind, "decision_applied")
        self.assertEqual(proposal.status, StaffRoomTimeShareRequest.Status.DECLINED)
        self.assertFalse(StaffRoomTimeShareReservation.objects.filter(request=proposal).exists())
        self.assertEqual(self.allocation.person_id, self.holder.pk)
        self.assertFalse(StaffRoomAllocation.objects.filter(run=self.run, person=self.requester).exists())
        self.assertFalse(proposal.consents.filter(role=StaffRoomTimeShareConsent.Role.REQUESTER).exists())
        self.assertEqual(self.slot.generation, proposal.sleeping_place_generation)
        self.assertNotIn("request_id", consent.response_event.payload)
        self.assertNotIn("action", consent.response_event.payload)

    def test_frozen_packets_deliver_named_holder_context_without_requester_or_room_leak(self):
        inquiry, service_request = self.create_in_service_request()
        response_event = self.event(
            ReceptionServiceEventName.RESPONSE_DELIVERED.value,
            [self.requester.code, self.receptionist.code], self.reception,
            {"request_id": service_request.code, "response": {"result": "request_received"}},
        )
        service_request.status = ReceptionServiceRequest.Status.DELIVERED
        service_request.response_delivered_at = self.start
        service_request.closed_at = self.start
        service_request.response_event = response_event
        service_request.response = {"result": "request_received"}
        service_request.save(update_fields=["status", "response_delivered_at", "closed_at",
                                            "response_event", "response"])
        inquiry.status = ReceptionInquiryNeed.Status.ANSWERED
        inquiry.answered_at = self.start
        inquiry.resolved_by_request = service_request
        inquiry.save(update_fields=["status", "answered_at", "resolved_by_request"])
        proposal = StaffRoomTimeShareRequest.objects.create(
            run=self.run, code="staff-time-share:time-share-service-request",
            sleeping_place=self.slot, reception_request=service_request,
            requester=self.requester, holder=self.holder, requested_at=self.start,
            interval_end_at=self.start + 36_000,
            sleeping_place_generation=self.slot.generation,
            holder_allocation_event_sequence=self.allocation_event.sequence,
            status=StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
            reception_response_event=response_event,
        )
        StaffRoomTimeShareReservation.objects.create(sleeping_place=self.slot, request=proposal)
        StaffRoomTimeShareConsent.objects.create(
            request=proposal, person=self.holder, role=StaffRoomTimeShareConsent.Role.HOLDER,
        )
        Boundary.objects.filter(run=self.run).delete()

        boundary = freeze_decisions(
            self.run, person_codes=[self.holder.code, self.requester.code, self.observer.code],
        )

        packets = {
            item.person_id: DecisionPacket.model_validate(item.packet)
            for item in boundary.decisions.select_related("person")
        }
        holder_packet = packets[self.holder.pk]
        requester_packet = packets[self.requester.pk]
        observer_packet = packets[self.observer.pk]
        self.assertEqual(holder_packet.staff_room_time_sharing[0].phase, "holder_consent")
        self.assertEqual(holder_packet.staff_room_time_sharing[0].requester_name, self.requester.name)
        self.assertNotIn(self.room.code, str(holder_packet.staff_room_time_sharing))
        self.assertNotIn(self.holder.name, str(requester_packet.model_dump(mode="json")))
        self.assertNotIn(self.room.code, str(requester_packet.model_dump(mode="json")))
        self.assertEqual(observer_packet.staff_room_time_sharing, [])
        self.assertNotIn(self.requester.name, str(observer_packet.model_dump(mode="json")))
        self.assertNotIn(self.room.code, str(observer_packet.model_dump(mode="json")))
        self.assertEqual(requester_packet.staff_room_time_sharing[0].phase, "requester_waiting")
        consent = proposal.consents.get(role=StaffRoomTimeShareConsent.Role.HOLDER)
        self.assertEqual(consent.status, StaffRoomTimeShareConsent.Status.DELIVERED)
        self.assertEqual(consent.delivered_at, self.start)
        self.assertEqual(consent.response_deadline_at, self.start + 900)

    def test_unanimous_consent_requires_explicit_handover_and_successor_release(self):
        inquiry, service_request = self.create_in_service_request()
        response_event = self.event(
            ReceptionServiceEventName.RESPONSE_DELIVERED.value,
            [self.requester.code, self.receptionist.code], self.reception,
            {"request_id": service_request.code, "response": {"result": "request_received"}},
        )
        service_request.status = ReceptionServiceRequest.Status.DELIVERED
        service_request.response_delivered_at = self.start
        service_request.closed_at = self.start
        service_request.response_event = response_event
        service_request.response = {"result": "request_received"}
        service_request.save(update_fields=["status", "response_delivered_at", "closed_at",
                                            "response_event", "response"])
        inquiry.status = ReceptionInquiryNeed.Status.ANSWERED
        inquiry.answered_at = self.start
        inquiry.resolved_by_request = service_request
        inquiry.save(update_fields=["status", "answered_at", "resolved_by_request"])
        proposal = StaffRoomTimeShareRequest.objects.create(
            run=self.run, code="staff-time-share:time-share-service-request",
            sleeping_place=self.slot, reception_request=service_request,
            requester=self.requester, holder=self.holder, requested_at=self.start,
            interval_end_at=self.start + 36_000,
            sleeping_place_generation=self.slot.generation,
            holder_allocation_event_sequence=self.allocation_event.sequence,
            status=StaffRoomTimeShareRequest.Status.PENDING_HOLDER,
            reception_response_event=response_event,
        )
        StaffRoomTimeShareReservation.objects.create(sleeping_place=self.slot, request=proposal)
        StaffRoomTimeShareConsent.objects.create(
            request=proposal, person=self.holder, role=StaffRoomTimeShareConsent.Role.HOLDER,
        )

        holder_boundary = freeze_decisions(self.run, person_codes=[self.holder.code])
        holder_decision = holder_boundary.decisions.get(person=self.holder)
        self.assertEqual(
            [item["action"] for item in holder_decision.packet["options"]
             if item["kind"] == "staff_room_time_sharing"],
            ["holder_accept", "holder_decline", "cancel"],
        )
        holder_accept = next(item for item in holder_decision.packet["options"]
                             if item["kind"] == "staff_room_time_sharing"
                             and item["action"] == "holder_accept")
        holder_decision.answer = {"option_id": holder_accept["id"], "provider": "scripted",
                                  "model": "time-share-test"}
        holder_decision.status = DecisionRequest.Status.ANSWERED
        holder_decision.save(update_fields=["answer", "status"])
        _apply_boundary(holder_boundary.pk)

        proposal.refresh_from_db()
        self.allocation.refresh_from_db()
        self.assertEqual(proposal.status, StaffRoomTimeShareRequest.Status.PENDING_REQUESTER)
        self.assertEqual(self.allocation.person_id, self.holder.pk)
        self.assertFalse(StaffRoomAllocation.objects.filter(run=self.run, person=self.requester).exists())

        requester_boundary = freeze_decisions(self.run, person_codes=[self.requester.code])
        requester_decision = requester_boundary.decisions.get(person=self.requester)
        requester_packet = DecisionPacket.model_validate(requester_decision.packet)
        self.assertEqual(requester_packet.staff_room_time_sharing[0].phase, "requester_consent")
        self.assertNotIn(self.holder.name, str(requester_packet.model_dump(mode="json")))
        self.assertNotIn(self.room.code, str(requester_packet.model_dump(mode="json")))
        requester_accept = next(item for item in requester_decision.packet["options"]
                                if item["kind"] == "staff_room_time_sharing"
                                and item["action"] == "requester_accept")
        requester_decision.answer = {"option_id": requester_accept["id"], "provider": "scripted",
                                     "model": "time-share-test"}
        requester_decision.status = DecisionRequest.Status.ANSWERED
        requester_decision.save(update_fields=["answer", "status"])
        _apply_boundary(requester_boundary.pk)

        proposal.refresh_from_db()
        self.allocation.refresh_from_db()
        self.assertEqual(proposal.status, StaffRoomTimeShareRequest.Status.APPROVED)
        self.assertEqual(self.allocation.person_id, self.holder.pk)

        holder_boundary = freeze_decisions(self.run, person_codes=[self.holder.code])
        holder_decision = holder_boundary.decisions.get(person=self.holder)
        handover = next(item for item in holder_decision.packet["options"]
                        if item["kind"] == "staff_room_time_sharing"
                        and item["action"] == "handover")
        holder_decision.answer = {"option_id": handover["id"], "provider": "scripted",
                                  "model": "time-share-test"}
        holder_decision.status = DecisionRequest.Status.ANSWERED
        holder_decision.save(update_fields=["answer", "status"])
        _apply_boundary(holder_boundary.pk)

        proposal.refresh_from_db()
        self.slot.refresh_from_db()
        self.assertEqual(proposal.status, StaffRoomTimeShareRequest.Status.TRANSFERRED)
        successor_grant = StaffRoomAllocation.objects.get(run=self.run, person=self.requester)
        self.assertEqual(successor_grant.room_id, self.room.pk)
        self.assertEqual(successor_grant.sleeping_place_id, self.slot.pk)
        self.assertFalse(StaffRoomAllocation.objects.filter(run=self.run, person=self.holder).exists())
        transfer = proposal.transfer
        self.assertEqual(transfer.previous_holder_id, self.holder.pk)
        self.assertEqual(transfer.successor_id, self.requester.pk)
        self.assertEqual(transfer.source_allocation_event_id, self.allocation_event.pk)
        self.assertEqual(transfer.transfer_event.kind, "staff_room_allocation_transferred")
        self.assertEqual(transfer.transfer_event.causal_event_sequence, self.allocation_event.sequence)
        self.assertEqual(self.slot.generation, 1)

        release_boundary = freeze_decisions(self.run, person_codes=[self.requester.code])
        release_decision = release_boundary.decisions.get(person=self.requester)
        release = next(item for item in release_decision.packet["options"]
                       if item["kind"] == "staff_room_time_sharing" and item["action"] == "release")
        release_decision.answer = {"option_id": release["id"], "provider": "scripted",
                                   "model": "time-share-test"}
        release_decision.status = DecisionRequest.Status.ANSWERED
        release_decision.save(update_fields=["answer", "status"])
        _apply_boundary(release_boundary.pk)

        self.assertFalse(StaffRoomAllocation.objects.filter(run=self.run, person=self.requester).exists())
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.generation, 2)
        self.assertEqual(self.run.events.filter(
            kind="staff_room_released", actors=[self.requester.code],
        ).count(), 1)

    def test_delivered_consent_expires_at_exact_deadline_without_public_event(self):
        proposal, consent = self.create_delivered_proposal()
        boundary = freeze_decisions(self.run, person_codes=[self.holder.code])
        consent.refresh_from_db()
        deadline = consent.response_deadline_at
        boundary.decisions.update(status=DecisionRequest.Status.APPLIED)
        boundary.status = Boundary.Status.APPLIED
        boundary.save(update_fields=["status"])
        Activity.objects.filter(run=self.run).update(status=Activity.Status.CANCELLED, open_token=None)

        state = _snapshot(self.run)
        expiry = None
        for _ in range(80):
            state = advance_to_next_boundary(state)
            expiry = next((item for item in state["events"]
                           if item["kind"] == "staff_room_time_share_consent_expired"), None)
            if expiry is not None:
                break
            self.assertFalse(state.get("no_future_work"), "the delivered consent deadline remains engine work")

        self.assertIsNotNone(expiry)
        self.assertEqual(expiry["time"], deadline)
        self.assertTrue(expiry["_skip_persist"])
        self.assertEqual(next(item for item in state["staff_room_time_share_requests"]
                              if item["request_id"] == proposal.code)["status"], "expired")

        advanced = deepcopy(_snapshot(self.run))
        advanced["simulation_time"] = deadline
        advanced["events"] = [{**expiry, "time": deadline}]
        with patch("world.services.advance_to_next_boundary", return_value=advanced):
            advance_run(self.run)

        proposal.refresh_from_db()
        consent.refresh_from_db()
        self.assertEqual(proposal.status, StaffRoomTimeShareRequest.Status.EXPIRED)
        self.assertEqual(consent.status, StaffRoomTimeShareConsent.Status.EXPIRED)
        self.assertFalse(StaffRoomTimeShareReservation.objects.filter(request=proposal).exists())
        self.assertFalse(self.run.events.filter(kind="staff_room_time_share_consent_expired").exists())

    def test_exact_observation_cap_defers_consent_expiry_until_explicit_continuation(self):
        proposal, consent = self.create_delivered_proposal()
        boundary = freeze_decisions(self.run, person_codes=[self.holder.code])
        consent.refresh_from_db()
        deadline = consent.response_deadline_at
        boundary.decisions.update(status=DecisionRequest.Status.APPLIED)
        boundary.status = Boundary.Status.APPLIED
        boundary.save(update_fields=["status"])
        Activity.objects.filter(run=self.run).update(status=Activity.Status.CANCELLED, open_token=None)
        self.run.observation_end_seconds = deadline
        self.run.save(update_fields=["observation_end_seconds"])

        state = _snapshot(self.run)
        for _ in range(80):
            state = advance_to_next_boundary(state)
            if state.get("observation_window_ended"):
                break
            self.assertLessEqual(state["simulation_time"], deadline)
        self.assertTrue(state.get("observation_window_ended"))
        self.assertEqual(state["simulation_time"], deadline)
        self.assertFalse(any(item["kind"] == "staff_room_time_share_consent_expired"
                             for item in state["events"]))
        self.assertEqual(next(item for item in state["staff_room_time_share_consents"]
                              if item["request_id"] == proposal.code)["status"], "delivered")
        self.assertEqual(next(item for item in state["staff_room_time_share_requests"]
                              if item["request_id"] == proposal.code)["status"], "pending_holder")

        state["observation_end_seconds"] = None
        state["observation_boundary_pending_at"] = deadline
        continued = advance_to_next_boundary(state)
        expiries = [item for item in continued["events"]
                    if item["kind"] == "staff_room_time_share_consent_expired"]
        self.assertEqual(len(expiries), 1)
        self.assertEqual(expiries[0]["time"], deadline)
        self.assertEqual(next(item for item in continued["staff_room_time_share_requests"]
                              if item["request_id"] == proposal.code)["status"], "expired")

    def test_exact_observation_cap_defers_interval_expiry_and_then_persists_it(self):
        proposal, _consent = self.create_delivered_proposal()
        endpoint = self.start + 900
        proposal.interval_end_at = endpoint
        proposal.save(update_fields=["interval_end_at"])
        self.run.observation_end_seconds = endpoint
        self.run.save(update_fields=["observation_end_seconds"])
        Activity.objects.filter(run=self.run).update(status=Activity.Status.CANCELLED, open_token=None)

        state = _snapshot(self.run)
        for _ in range(80):
            state = advance_to_next_boundary(state)
            if state.get("observation_window_ended"):
                break
            self.assertLessEqual(state["simulation_time"], endpoint)
        self.assertTrue(state.get("observation_window_ended"))
        self.assertEqual(state["simulation_time"], endpoint)
        self.assertFalse(any(item["kind"] == "staff_room_time_share_interval_expired"
                             for item in state["events"]))
        self.assertEqual(next(item for item in state["staff_room_time_share_requests"]
                              if item["request_id"] == proposal.code)["status"], "pending_holder")

        state["observation_end_seconds"] = None
        state["observation_boundary_pending_at"] = endpoint
        continued = advance_to_next_boundary(state)
        expiries = [item for item in continued["events"]
                    if item["kind"] == "staff_room_time_share_interval_expired"]
        self.assertEqual(len(expiries), 1)
        self.assertEqual(expiries[0]["time"], endpoint)
        self.assertEqual(next(item for item in continued["staff_room_time_share_requests"]
                              if item["request_id"] == proposal.code)["status"], "expired")

        persisted = deepcopy(_snapshot(self.run))
        persisted["simulation_time"] = endpoint
        persisted["events"] = [{**expiries[0], "time": endpoint}]
        with patch("world.services.advance_to_next_boundary", return_value=persisted):
            advance_run(self.run)
        proposal.refresh_from_db()
        self.assertEqual(proposal.status, StaffRoomTimeShareRequest.Status.EXPIRED)
        self.assertFalse(StaffRoomTimeShareReservation.objects.filter(request=proposal).exists())
        self.assertFalse(self.run.events.filter(kind="staff_room_time_share_interval_expired").exists())

    def test_run_completion_closes_undelivered_request_without_grant_or_packet(self):
        proposal, consent = self.create_delivered_proposal()
        consent.status = StaffRoomTimeShareConsent.Status.PENDING
        consent.delivered_at = None
        consent.response_deadline_at = None
        consent.save(update_fields=["status", "delivered_at", "response_deadline_at"])
        result = _snapshot(self.run)
        result["events"] = []
        result["no_future_work"] = True

        with patch("world.services.advance_to_next_boundary", return_value=result):
            response = advance_run(self.run)

        proposal.refresh_from_db()
        self.assertTrue(response["no_future_work"])
        self.assertEqual(proposal.status, StaffRoomTimeShareRequest.Status.NOT_COMPLETED)
        self.assertFalse(StaffRoomTimeShareReservation.objects.filter(request=proposal).exists())
        self.assertFalse(StaffRoomAllocation.objects.filter(run=self.run, person=self.requester).exists())
        self.assertFalse(self.run.events.filter(kind="staff_room_time_share").exists())
