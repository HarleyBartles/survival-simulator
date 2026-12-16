from unittest.mock import patch

from django.db.models import Max
from django.test import TestCase

from world.codex import DecisionPacket, StaffRoomCoallocationOption
from world.models import (
    Activity,
    Boundary,
    DecisionRequest,
    Location,
    Person,
    Run,
    StaffRoomAllocation,
    StaffRoomCoallocationRecipient,
    StaffRoomCoallocationRequest,
    StaffRoomCoallocationUpdate,
    WorldEvent,
)
from world.engine import advance_to_next_boundary
from world.services import _apply_boundary, _snapshot, advance_run
from world.scenario import (MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                            RATIO_STAFFED_HOTEL_SCENARIO, create_storm_hotel_run)
from world.test_staff_roster_coverage import roster_fixture
from world.test_staff_fixtures import (LegacyJointChoiceServiceTests,
                                       freeze_legacy_decisions as freeze_decisions)


class StaffRoomCoallocationPacketTests(LegacyJointChoiceServiceTests, TestCase):
    def setUp(self):
        super().setUp()
        self.run = create_storm_hotel_run(
            person_count=112, seed=202612140, provider="scripted",
            scenario=MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
        )
        self.run.staff_room_count = 6
        self.run.save(update_fields=["staff_room_count"])
        Boundary.objects.filter(run=self.run).delete()
        Activity.objects.filter(run=self.run).update(status=Activity.Status.CANCELLED, open_token=None)

        self.holder = self.run.people.get(code="staff-cook-3")
        self.requester = self.run.people.get(code="staff-cook-4")
        self.bystander = self.run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        self.room = self.run.locations.filter(sleeping_capacity__isnull=False).order_by("code").first()
        self.room.designated_staff_bedroom = True
        self.room.sleeping_capacity = 2
        self.room.access_roles = [Person.Role.STAFF.value]
        self.room.save(update_fields=["designated_staff_bedroom", "sleeping_capacity", "access_roles"])

        sequence = self.run.events.aggregate(value=Max("sequence"))["value"] + 1
        grant_event = WorldEvent.objects.create(
            run=self.run,
            sequence=sequence,
            simulation_time=self.run.simulation_time,
            kind="staff_room_accepted",
            actors=[self.holder.code],
            location=self.holder.location,
            payload={"room_code": self.room.code, "outcome": "allocated"},
        )
        StaffRoomAllocation.objects.create(
            run=self.run, person=self.holder, room=self.room,
            allocated_at=self.run.simulation_time, causal_event=grant_event,
        )
        self.request = StaffRoomCoallocationRequest.objects.create(
            run=self.run,
            code="room-share:test-request",
            requester=self.requester,
            room=self.room,
            requested_at=self.run.simulation_time,
            source_event_sequence=grant_event.sequence,
        )
        self.recipient = StaffRoomCoallocationRecipient.objects.create(
            run=self.run,
            request=self.request,
            holder=self.holder,
            allocation_event_sequence=grant_event.sequence,
        )
        StaffRoomCoallocationUpdate.objects.create(
            run=self.run,
            request=self.request,
            owner=self.requester,
            audience=StaffRoomCoallocationUpdate.Audience.REQUESTER,
            status=StaffRoomCoallocationUpdate.Status.PENDING,
            changed_at=self.run.simulation_time,
        )

    def test_real_packets_deliver_only_recipient_proposal_and_requester_aggregate(self):
        boundary = freeze_decisions(
            self.run,
            person_codes=[self.holder.code, self.requester.code, self.bystander.code],
        )
        packets = {
            request.person_id: DecisionPacket.model_validate(request.packet)
            for request in boundary.decisions.select_related("person")
        }
        holder_packet = packets[self.holder.pk]
        requester_packet = packets[self.requester.pk]
        bystander_packet = packets[self.bystander.pk]

        self.assertEqual(
            [(option.action, option.request_id) for option in holder_packet.options
             if isinstance(option, StaffRoomCoallocationOption)],
            [("accept", self.request.code), ("decline", self.request.code)],
        )
        self.assertEqual(holder_packet.staff_room_coallocation.requester_name, self.requester.name)
        self.assertEqual(holder_packet.staff_room_coallocation.owner_id, self.holder.code)
        self.assertEqual(holder_packet.staff_room_coallocation.response_deadline_at,
                         self.run.simulation_time + self.run.staff_room_offer_response_seconds)
        self.assertIsNone(requester_packet.staff_room_coallocation)
        self.assertEqual(
            [(item.status, item.room_code, item.sleeping_entitlements)
             for item in requester_packet.staff_room_coallocation_outcomes],
            [("pending", None, None)],
        )
        self.assertEqual(bystander_packet.staff_room_coallocation_outcomes, [])
        self.assertIsNone(bystander_packet.staff_room_coallocation)

        recipient = StaffRoomCoallocationRecipient.objects.get(pk=self.recipient.pk)
        self.assertEqual(recipient.status, StaffRoomCoallocationRecipient.Status.DELIVERED)
        self.assertEqual(recipient.delivered_at, self.run.simulation_time)
        self.assertEqual(recipient.response_deadline_at,
                         self.run.simulation_time + self.run.staff_room_offer_response_seconds)
        self.assertEqual(self.request.status, StaffRoomCoallocationRequest.Status.PENDING)

    def test_decline_is_private_and_aggregate_reaches_requester_only_at_later_boundary(self):
        boundary = freeze_decisions(self.run, person_codes=[self.holder.code])
        decision = boundary.decisions.get(person=self.holder)
        packet = DecisionPacket.model_validate(decision.packet)
        decline = next(option for option in packet.options
                       if isinstance(option, StaffRoomCoallocationOption)
                       and option.action == "decline")
        decision.answer = {"option_id": decline.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        self.request.refresh_from_db()
        self.recipient.refresh_from_db()
        self.assertEqual(self.request.status, StaffRoomCoallocationRequest.Status.NOT_APPROVED)
        self.assertEqual(self.recipient.status, StaffRoomCoallocationRecipient.Status.DECLINED)
        self.assertFalse(StaffRoomAllocation.objects.filter(
            run=self.run, person=self.requester,
        ).exists())
        self.assertEqual(
            self.run.events.filter(kind="decision_applied", actors=[self.holder.code]).count(), 1,
        )

        outcome = StaffRoomCoallocationUpdate.objects.get(
            request=self.request,
            owner=self.requester,
            audience=StaffRoomCoallocationUpdate.Audience.REQUESTER,
            status=StaffRoomCoallocationUpdate.Status.NOT_APPROVED,
        )
        self.assertIsNone(outcome.packet_delivered_at)
        self.run.refresh_from_db()
        self.run.simulation_time += 1
        self.run.revision += 1
        self.run.save(update_fields=["simulation_time", "revision"])
        later = freeze_decisions(self.run, person_codes=[self.requester.code, self.bystander.code])
        later_packets = {
            request.person_id: DecisionPacket.model_validate(request.packet)
            for request in later.decisions.select_related("person")
        }
        requester_outcomes = later_packets[self.requester.pk].staff_room_coallocation_outcomes
        self.assertEqual([(item.status, item.room_code, item.sleeping_entitlements)
                          for item in requester_outcomes], [("not_approved", None, None)])
        self.assertEqual(later_packets[self.bystander.pk].staff_room_coallocation_outcomes, [])
        outcome.refresh_from_db()
        self.assertEqual(outcome.packet_delivered_at, self.run.simulation_time)

    def test_unanimous_single_holder_approval_grants_one_entitlement_then_discloses_room(self):
        boundary = freeze_decisions(self.run, person_codes=[self.holder.code])
        decision = boundary.decisions.get(person=self.holder)
        packet = DecisionPacket.model_validate(decision.packet)
        accept = next(option for option in packet.options
                      if isinstance(option, StaffRoomCoallocationOption)
                      and option.action == "accept")
        decision.answer = {"option_id": accept.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        self.request.refresh_from_db()
        self.recipient.refresh_from_db()
        self.assertEqual(self.request.status, StaffRoomCoallocationRequest.Status.APPROVED)
        self.assertEqual(self.recipient.status, StaffRoomCoallocationRecipient.Status.ACCEPTED)
        newcomer_grant = StaffRoomAllocation.objects.get(run=self.run, person=self.requester)
        self.assertEqual(newcomer_grant.room_id, self.room.pk)
        self.assertEqual(StaffRoomAllocation.objects.filter(run=self.run, room=self.room).count(), 2)

        applied = self.run.events.get(kind="decision_applied", actors=[self.holder.code])
        self.assertNotIn(self.request.code, str(applied.payload))
        self.assertNotIn("accept", str(applied.payload).lower())
        self.assertNotIn(self.room.code, str(applied.payload))

        self.run.refresh_from_db()
        self.run.simulation_time += 1
        self.run.revision += 1
        self.run.save(update_fields=["simulation_time", "revision"])
        later = freeze_decisions(
            self.run,
            person_codes=[self.requester.code, self.holder.code, self.bystander.code],
        )
        packets = {
            request.person_id: DecisionPacket.model_validate(request.packet)
            for request in later.decisions.select_related("person")
        }
        requester_updates = packets[self.requester.pk].staff_room_coallocation_outcomes
        self.assertEqual(
            [(item.status, item.room_code, item.sleeping_entitlements) for item in requester_updates],
            [("approved", self.room.code, 1)],
        )
        holder_updates = packets[self.holder.pk].staff_room_coallocation_outcomes
        self.assertEqual(
            [(item.status, item.room_code, item.sleeping_entitlements) for item in holder_updates],
            [("approved", None, None)],
        )
        self.assertEqual(packets[self.bystander.pk].staff_room_coallocation_outcomes, [])

    def test_delivered_response_deadline_becomes_one_exact_engine_expiry(self):
        freeze_decisions(self.run, person_codes=[self.holder.code])
        self.recipient.refresh_from_db()
        deadline = self.recipient.response_deadline_at
        state = _snapshot(self.run)
        observed_expiry = None

        for _ in range(40):
            result = advance_to_next_boundary(state)
            self.assertLessEqual(result["simulation_time"], deadline)
            expiries = [item for item in result["events"]
                        if item["kind"] == "staff_room_coallocation_expired"]
            if expiries:
                observed_expiry = expiries
                state = result
                break
            self.assertFalse(result.get("no_future_work"), "the persisted response deadline must remain due")
            state = result

        self.assertEqual(len(observed_expiry or []), 1)
        self.assertEqual(observed_expiry[0]["time"], deadline)
        self.assertEqual(observed_expiry[0]["recipient_id"], self.recipient.pk)
        self.assertEqual(state["simulation_time"], deadline)
        self.assertEqual(
            [item["status"] for item in state["staff_room_coallocation_recipients"]],
            [StaffRoomCoallocationRecipient.Status.EXPIRED],
        )

    def test_engine_expiry_persists_without_global_event_or_forced_packet(self):
        boundary = freeze_decisions(self.run, person_codes=[self.holder.code])
        self.recipient.refresh_from_db()
        deadline = self.recipient.response_deadline_at
        boundary.status = Boundary.Status.APPLIED
        boundary.save(update_fields=["status"])
        boundary.decisions.update(status=DecisionRequest.Status.APPLIED)

        for _ in range(40):
            advance_run(self.run)
            self.recipient.refresh_from_db()
            self.run.refresh_from_db()
            if self.recipient.status == StaffRoomCoallocationRecipient.Status.EXPIRED:
                break
            current = self.run.boundaries.order_by("-sequence").first()
            if current is not None and current.status not in (
                    Boundary.Status.APPLIED, Boundary.Status.STALE):
                current.decisions.update(status=DecisionRequest.Status.APPLIED)
                current.status = Boundary.Status.APPLIED
                current.save(update_fields=["status"])

        self.assertEqual(self.run.simulation_time, deadline)
        self.assertEqual(self.recipient.status, StaffRoomCoallocationRecipient.Status.EXPIRED)
        self.request.refresh_from_db()
        self.assertEqual(self.request.status, StaffRoomCoallocationRequest.Status.NOT_APPROVED)
        self.assertFalse(self.run.events.filter(kind="staff_room_coallocation_expired").exists())
        holder_outcome = StaffRoomCoallocationUpdate.objects.get(
            request=self.request,
            owner=self.holder,
            audience=StaffRoomCoallocationUpdate.Audience.HOLDER,
            status=StaffRoomCoallocationUpdate.Status.NOT_APPROVED,
        )
        self.assertIsNone(holder_outcome.packet_delivered_at)

    def test_deadline_tied_to_exclusive_observation_cap_waits_for_explicit_resume(self):
        freeze_decisions(self.run, person_codes=[self.holder.code])
        self.recipient.refresh_from_db()
        deadline = self.recipient.response_deadline_at
        self.run.observation_end_seconds = deadline
        self.run.save(update_fields=["observation_end_seconds"])

        capped = _snapshot(self.run)
        for _ in range(100):
            capped = advance_to_next_boundary(capped)
            self.assertLessEqual(capped["simulation_time"], deadline)
            self.assertFalse(any(item["kind"] == "staff_room_coallocation_expired"
                                 for item in capped["events"]))
            if capped.get("observation_window_ended"):
                break

        self.assertEqual(capped["simulation_time"], deadline)
        self.assertTrue(capped["observation_window_ended"])
        self.assertFalse(any(item["kind"] == "staff_room_coallocation_expired"
                             for item in capped["events"]))
        self.assertEqual(capped["staff_room_coallocation_recipients"][0]["status"], "delivered")

        capped["observation_end_seconds"] = None
        capped["observation_boundary_pending_at"] = deadline
        resumed = advance_to_next_boundary(capped)

        expiries = [item for item in resumed["events"]
                    if item["kind"] == "staff_room_coallocation_expired"]
        self.assertEqual(len(expiries), 1)
        self.assertEqual(expiries[0]["time"], deadline)
        self.assertEqual(resumed["simulation_time"], deadline)
        self.assertEqual(resumed["staff_room_coallocation_recipients"][0]["status"], "expired")

    def test_changed_holder_generation_after_delivery_cancels_frozen_acceptance(self):
        boundary = freeze_decisions(self.run, person_codes=[self.holder.code])
        decision = boundary.decisions.get(person=self.holder)
        packet = DecisionPacket.model_validate(decision.packet)
        accept = next(option for option in packet.options
                      if isinstance(option, StaffRoomCoallocationOption)
                      and option.action == "accept")
        replacement = WorldEvent.objects.create(
            run=self.run,
            sequence=self.run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=self.run.simulation_time,
            kind="staff_room_accepted",
            actors=[self.holder.code],
            location=self.holder.location,
            payload={"room_code": self.room.code, "outcome": "reallocated"},
        )
        grant = StaffRoomAllocation.objects.get(run=self.run, person=self.holder)
        grant.causal_event = replacement
        grant.save(update_fields=["causal_event"])
        decision.answer = {"option_id": accept.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        self.request.refresh_from_db()
        self.recipient.refresh_from_db()
        self.assertEqual(self.request.status, StaffRoomCoallocationRequest.Status.CANCELLED)
        self.assertEqual(self.recipient.status, StaffRoomCoallocationRecipient.Status.STALE)
        self.assertFalse(StaffRoomAllocation.objects.filter(
            run=self.run, person=self.requester,
        ).exists())

    def test_changed_holder_generation_before_delivery_suppresses_proposal(self):
        replacement = WorldEvent.objects.create(
            run=self.run,
            sequence=self.run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=self.run.simulation_time,
            kind="staff_room_accepted",
            actors=[self.holder.code],
            location=self.holder.location,
            payload={"room_code": self.room.code, "outcome": "reallocated"},
        )
        grant = StaffRoomAllocation.objects.get(run=self.run, person=self.holder)
        grant.causal_event = replacement
        grant.save(update_fields=["causal_event"])

        boundary = freeze_decisions(
            self.run, person_codes=[self.holder.code, self.requester.code],
        )
        packets = {
            request.person_id: DecisionPacket.model_validate(request.packet)
            for request in boundary.decisions.select_related("person")
        }

        self.request.refresh_from_db()
        self.recipient.refresh_from_db()
        self.assertEqual(self.request.status, StaffRoomCoallocationRequest.Status.CANCELLED)
        self.assertEqual(self.recipient.status, StaffRoomCoallocationRecipient.Status.STALE)
        self.assertIsNone(packets[self.holder.pk].staff_room_coallocation)
        self.assertFalse(any(isinstance(option, StaffRoomCoallocationOption)
                             for option in packets[self.holder.pk].options))
        self.assertEqual(
            [item.status for item in packets[self.requester.pk].staff_room_coallocation_outcomes],
            ["cancelled"],
        )

    def test_equal_sequence_from_another_run_is_not_the_captured_generation(self):
        other_run = Run.objects.create(seed=202612142)
        foreign_event = WorldEvent.objects.create(
            run=other_run,
            sequence=self.recipient.allocation_event_sequence,
            simulation_time=self.run.simulation_time,
            kind="staff_room_accepted",
            actors=[self.holder.code],
            payload={"room_code": self.room.code, "outcome": "allocated"},
        )
        grant = StaffRoomAllocation.objects.get(run=self.run, person=self.holder)
        grant.causal_event = foreign_event
        grant.save(update_fields=["causal_event"])

        boundary = freeze_decisions(
            self.run, person_codes=[self.holder.code, self.requester.code],
        )
        holder_decision = boundary.decisions.get(person=self.holder)
        holder_packet = DecisionPacket.model_validate(holder_decision.packet)
        self.request.refresh_from_db()
        self.recipient.refresh_from_db()

        self.assertEqual(self.request.status, StaffRoomCoallocationRequest.Status.CANCELLED)
        self.assertEqual(self.recipient.status, StaffRoomCoallocationRecipient.Status.STALE)
        self.assertIsNone(holder_packet.staff_room_coallocation)
        self.assertFalse(any(isinstance(option, StaffRoomCoallocationOption)
                             for option in holder_packet.options))


class RatioStaffedHotelCoallocationBoundaryTests(TestCase):
    def test_ratio_run_does_not_deliver_pending_coallocation_even_with_six_staff_rooms(self):
        run = create_storm_hotel_run(
            person_count=None, seed=20261219, provider="scripted",
            scenario=RATIO_STAFFED_HOTEL_SCENARIO,
            staff_roster=roster_fixture(), staff_room_count=6,
        )
        Boundary.objects.filter(run=run).delete()
        Activity.objects.filter(run=run).update(status=Activity.Status.CANCELLED, open_token=None)
        holder = run.people.get(code="cook-day-early")
        requester = run.people.get(code="cook-day-late")
        room = run.locations.filter(designated_staff_bedroom=True).order_by("code").first()
        sequence = run.events.aggregate(value=Max("sequence"))["value"] + 1
        grant_event = WorldEvent.objects.create(
            run=run, sequence=sequence, simulation_time=run.simulation_time,
            kind="staff_room_accepted", actors=[holder.code], location=holder.location,
            payload={"room_code": room.code, "outcome": "allocated"},
        )
        StaffRoomAllocation.objects.create(
            run=run, person=holder, room=room, allocated_at=run.simulation_time,
            causal_event=grant_event,
        )
        request = StaffRoomCoallocationRequest.objects.create(
            run=run, code="room-share:ratio-boundary", requester=requester, room=room,
            requested_at=run.simulation_time, source_event_sequence=grant_event.sequence,
        )
        recipient = StaffRoomCoallocationRecipient.objects.create(
            run=run, request=request, holder=holder,
            allocation_event_sequence=grant_event.sequence,
        )
        requester_update = StaffRoomCoallocationUpdate.objects.create(
            run=run, request=request, owner=requester,
            audience=StaffRoomCoallocationUpdate.Audience.REQUESTER,
            status=StaffRoomCoallocationUpdate.Status.PENDING, changed_at=run.simulation_time,
        )

        boundary = freeze_decisions(run, person_codes=[holder.code, requester.code])

        packets = {
            decision.person_id: DecisionPacket.model_validate(decision.packet)
            for decision in boundary.decisions.select_related("person")
        }
        holder_packet = packets[holder.pk]
        requester_packet = packets[requester.pk]
        self.assertIsNone(holder_packet.staff_room_coallocation)
        self.assertFalse(any(isinstance(option, StaffRoomCoallocationOption)
                             for option in holder_packet.options))
        self.assertEqual(requester_packet.staff_room_coallocation_outcomes, [])
        recipient.refresh_from_db()
        requester_update.refresh_from_db()
        self.assertEqual(recipient.status, StaffRoomCoallocationRecipient.Status.PENDING)
        self.assertIsNone(recipient.delivered_at)
        self.assertIsNone(requester_update.packet_delivered_at)


class StaffRoomCoallocationRunCompletionTests(TestCase):
    @patch("world.services.advance_to_next_boundary")
    def test_run_completion_closes_undelivered_request_without_holder_packet_or_grant(
            self, advance_boundary):
        run = Run.objects.create(
            seed=202612143, provider="scripted", simulation_time=20 * 3_600,
            staff_room_count=6,
        )
        room = Location.objects.create(
            run=run, code="staff-bedroom-01", name="Staff bedroom 1", x=0, y=0,
            designated_staff_bedroom=True, sleeping_capacity=2,
            access_roles=[Person.Role.STAFF.value],
        )
        manager = Person.objects.create(
            run=run, code="manager", name="Manager", role=Person.Role.STAFF,
            job_code="hotel_manager", staff_schedule_code="day_manager",
            age=45, gender="female", location=room,
        )
        requester = Person.objects.create(
            run=run, code="requester", name="Requester", role=Person.Role.STAFF,
            job_code="security_officer", staff_schedule_code="overnight_security",
            supervisor=manager,
            age=35, gender="female", location=room,
        )
        holder = Person.objects.create(
            run=run, code="holder", name="Holder", role=Person.Role.STAFF,
            job_code="security_officer", staff_schedule_code="overnight_security",
            supervisor=manager,
            age=40, gender="male", location=room,
        )
        source = WorldEvent.objects.create(
            run=run, sequence=1, simulation_time=run.simulation_time,
            kind="reception_response_delivered", actors=[requester.code], location=room,
        )
        proposal = StaffRoomCoallocationRequest.objects.create(
            run=run, code="room-share:undelivered", requester=requester, room=room,
            requested_at=run.simulation_time, source_event_sequence=source.sequence,
        )
        recipient = StaffRoomCoallocationRecipient.objects.create(
            run=run, request=proposal, holder=holder,
            allocation_event_sequence=source.sequence,
        )
        pending = StaffRoomCoallocationUpdate.objects.create(
            run=run, request=proposal, owner=requester,
            audience=StaffRoomCoallocationUpdate.Audience.REQUESTER,
            status=StaffRoomCoallocationUpdate.Status.PENDING,
            changed_at=run.simulation_time,
        )
        terminal_state = _snapshot(run)
        terminal_state["no_future_work"] = True
        advance_boundary.return_value = terminal_state

        result = advance_run(run)

        run.refresh_from_db()
        proposal.refresh_from_db()
        recipient.refresh_from_db()
        pending.refresh_from_db()
        self.assertTrue(result["no_future_work"])
        advance_boundary.assert_called_once()
        self.assertEqual(run.status, Run.Status.COMPLETE)
        self.assertEqual(proposal.status, StaffRoomCoallocationRequest.Status.NOT_COMPLETED)
        self.assertEqual(recipient.status, StaffRoomCoallocationRecipient.Status.CANCELLED)
        self.assertIsNone(recipient.delivered_at)
        self.assertIsNone(recipient.response_deadline_at)
        self.assertIsNone(pending.packet_delivered_at)
        self.assertTrue(StaffRoomCoallocationUpdate.objects.filter(
            request=proposal, owner=requester,
            status=StaffRoomCoallocationUpdate.Status.NOT_COMPLETED,
            packet_delivered_at__isnull=True,
        ).exists())
        self.assertFalse(StaffRoomCoallocationUpdate.objects.filter(
            request=proposal, audience=StaffRoomCoallocationUpdate.Audience.HOLDER,
        ).exists())
        self.assertFalse(DecisionRequest.objects.filter(person=holder).exists())
        self.assertFalse(StaffRoomAllocation.objects.filter(run=run).exists())
