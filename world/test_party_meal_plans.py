from django.test import TestCase

from world.codex import (DecisionOption, DecisionPacket, PartyMealProposalOption,
                         PartyMealResponseOption, PartyMealCancellationOption,
                         PartyMealActionName)
from world.models import (DecisionRequest as DecisionRequestModel, Evidence, MealRequest,
                          PartyMealInvitation, PartyMealPlan, Person, WorldEvent)
from world.scenario import create_storm_hotel_run
from world.services import _apply_boundary, advance_run, freeze_decisions


class PartyMealInvitationTests(TestCase):
    def setUp(self):
        self.run = create_storm_hotel_run(person_count=24, seed=202612122, provider="scripted")
        parties = {}
        for guest in self.run.people.filter(role=Person.Role.GUEST).order_by("code"):
            parties.setdefault(guest.party_code, []).append(guest)
        self.party = next(members for members in parties.values() if len(members) == 2)
        self.initiator, self.invitee = self.party
        self.initiator.intention = "obtain_food"
        self.initiator.save(update_fields=["intention"])

    def _propose(self):
        boundary = freeze_decisions(self.run, person_codes=[self.initiator.code])
        request = boundary.decisions.get(person=self.initiator)
        packet = DecisionPacket.model_validate(request.packet)
        option = next(item for item in packet.options if isinstance(item, PartyMealProposalOption))
        request.answer = {"option_id": option.id}
        request.status = DecisionRequestModel.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.pk)
        return request, option

    def _respond(self, action):
        boundary = freeze_decisions(self.run, person_codes=[self.invitee.code])
        request = boundary.decisions.get(person=self.invitee)
        packet = DecisionPacket.model_validate(request.packet)
        option = next(item for item in packet.options
                      if isinstance(item, PartyMealResponseOption) and item.action == action)
        request.answer = {"option_id": option.id}
        request.status = DecisionRequestModel.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.pk)

    def test_checkin_records_owner_scoped_party_roster_and_meal_schedule_facts(self):
        roster = Evidence.objects.get(
            run=self.run, owner=self.initiator, subject_code=self.initiator.party_code,
            predicate="party_roster",
        )
        schedule = Evidence.objects.get(
            run=self.run, owner=self.initiator, subject_code="hotel",
            predicate="meal_service_schedule",
        )

        self.assertEqual(roster.event.kind, "guest_checkin_information_provided")
        self.assertCountEqual(roster.value["member_codes"], [member.code for member in self.party])
        self.assertEqual(schedule.source, "hotel_checkin_information")
        self.assertIn("breakfast", schedule.value)

    def test_proposal_creates_private_pending_invitation_without_waking_or_ordering_invitee(self):
        _, option = self._propose()

        plan = PartyMealPlan.objects.get(run=self.run, initiator=self.initiator)
        invitation = PartyMealInvitation.objects.get(plan=plan, recipient=self.invitee)
        self.assertEqual(plan.opening_at, option.opening_at)
        self.assertEqual(plan.status, PartyMealPlan.Status.PENDING)
        self.assertEqual(invitation.status, PartyMealInvitation.Status.PENDING)
        self.assertEqual(invitation.causal_event.kind, "party_meal_invitation_sent")
        self.assertTrue(Evidence.objects.filter(
            run=self.run, owner=self.invitee, event=invitation.causal_event,
            predicate="party_meal_invitation", subject_code=invitation.code,
        ).exists())
        self.assertFalse(self.run.boundaries.filter(decisions__person=self.invitee).exists())
        self.assertFalse(MealRequest.objects.filter(run=self.run, person=self.invitee).exists())

        unrelated = self.run.people.filter(
            role=Person.Role.GUEST,
        ).exclude(party_code=self.initiator.party_code).order_by("code").first()
        unrelated_boundary = freeze_decisions(self.run, person_codes=[unrelated.code])
        unrelated_request = unrelated_boundary.decisions.get(person=unrelated)
        unrelated_packet = DecisionPacket.model_validate(unrelated_request.packet)
        self.assertFalse(any(isinstance(item, PartyMealResponseOption)
                             for item in unrelated_packet.options))
        ordinary_choice = next(item for item in unrelated_packet.options
                               if isinstance(item, DecisionOption))
        unrelated_request.answer = {"option_id": ordinary_choice.id}
        unrelated_request.status = DecisionRequestModel.Status.ANSWERED
        unrelated_request.save(update_fields=["answer", "status"])
        _apply_boundary(unrelated_boundary.pk)

        invitee_boundary = freeze_decisions(self.run, person_codes=[self.invitee.code])
        invitee_request = invitee_boundary.decisions.get(person=self.invitee)
        invitee_packet = DecisionPacket.model_validate(invitee_request.packet)
        responses = [item for item in invitee_packet.options
                     if isinstance(item, PartyMealResponseOption)]
        self.assertEqual({item.action for item in responses}, {
            PartyMealActionName.ACCEPT, PartyMealActionName.DECLINE,
        })
        self.assertEqual(invitee_packet.party_meal_invitations[0].invitation_id, invitation.code)
        self.assertEqual(invitee_packet.party_meal_invitations[0].source_event_sequence,
                         invitation.causal_event.sequence)

        accept = next(item for item in responses if item.action == PartyMealActionName.ACCEPT)
        invitee_request.answer = {"option_id": accept.id}
        invitee_request.status = DecisionRequestModel.Status.ANSWERED
        invitee_request.save(update_fields=["answer", "status"])
        _apply_boundary(invitee_boundary.pk)

        invitation.refresh_from_db()
        self.assertEqual(invitation.status, PartyMealInvitation.Status.ACCEPTED)
        self.assertEqual(plan.status, PartyMealPlan.Status.PENDING)
        self.assertFalse(MealRequest.objects.filter(run=self.run).exists())

        withdrawal_boundary = freeze_decisions(self.run, person_codes=[self.invitee.code])
        withdrawal_request = withdrawal_boundary.decisions.get(person=self.invitee)
        withdrawal_packet = DecisionPacket.model_validate(withdrawal_request.packet)
        withdrawal = next(item for item in withdrawal_packet.options
                          if isinstance(item, PartyMealResponseOption)
                          and item.action == PartyMealActionName.WITHDRAW)
        withdrawal_request.answer = {"option_id": withdrawal.id}
        withdrawal_request.status = DecisionRequestModel.Status.ANSWERED
        withdrawal_request.save(update_fields=["answer", "status"])
        _apply_boundary(withdrawal_boundary.pk)

        invitation.refresh_from_db()
        self.assertEqual(invitation.status, PartyMealInvitation.Status.WITHDRAWN)
        self.assertFalse(MealRequest.objects.filter(run=self.run).exists())

    def test_unanswered_invitation_expires_at_opening_without_a_recipient_decision(self):
        self._propose()
        plan = PartyMealPlan.objects.get(run=self.run, initiator=self.initiator)
        invitation = PartyMealInvitation.objects.get(plan=plan, recipient=self.invitee)
        restaurant = self.run.locations.get(code="restaurant")
        self.invitee.location = restaurant
        self.invitee.hunger = 0.99
        self.invitee.save(update_fields=["location", "hunger"])
        self.run.refresh_from_db()
        self.run.simulation_time = plan.opening_at - 1
        self.run.save(update_fields=["simulation_time"])

        result = advance_run(self.run)

        plan.refresh_from_db()
        invitation.refresh_from_db()
        self.assertEqual(result["simulation_time"], plan.opening_at)
        self.assertEqual(plan.status, PartyMealPlan.Status.EXPIRED)
        self.assertEqual(plan.opened_event.simulation_time, plan.opening_at)
        self.assertEqual(invitation.status, PartyMealInvitation.Status.EXPIRED)
        self.assertEqual(invitation.responded_at, plan.opening_at)
        self.assertFalse(self.run.boundaries.filter(decisions__person=self.invitee).exists())
        self.assertFalse(MealRequest.objects.filter(run=self.run).exists())

    def test_decline_closes_only_invitees_invitation(self):
        self._propose()
        plan = PartyMealPlan.objects.get(run=self.run, initiator=self.initiator)
        invitation = PartyMealInvitation.objects.get(plan=plan, recipient=self.invitee)

        self._respond(PartyMealActionName.DECLINE)

        invitation.refresh_from_db()
        plan.refresh_from_db()
        self.assertEqual(invitation.status, PartyMealInvitation.Status.DECLINED)
        self.assertEqual(plan.status, PartyMealPlan.Status.PENDING)
        self.assertFalse(MealRequest.objects.filter(run=self.run).exists())

    def test_initiator_cancellation_closes_plan_and_delivers_owner_scoped_notice(self):
        self._propose()
        plan = PartyMealPlan.objects.get(run=self.run, initiator=self.initiator)
        invitation = PartyMealInvitation.objects.get(plan=plan, recipient=self.invitee)
        self._respond(PartyMealActionName.ACCEPT)
        self.initiator.refresh_from_db()
        boundary = freeze_decisions(self.run, person_codes=[self.initiator.code])
        request = boundary.decisions.get(person=self.initiator)
        packet = DecisionPacket.model_validate(request.packet)
        cancellation = next(item for item in packet.options
                            if isinstance(item, PartyMealCancellationOption)
                            and item.plan_id == plan.code)
        request.answer = {"option_id": cancellation.id}
        request.status = DecisionRequestModel.Status.ANSWERED
        request.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.pk)

        plan.refresh_from_db()
        invitation.refresh_from_db()
        self.assertEqual(plan.status, PartyMealPlan.Status.CANCELLED)
        self.assertEqual(invitation.status, PartyMealInvitation.Status.ACCEPTED)
        notice = Evidence.objects.get(
            run=self.run, owner=self.invitee, predicate="party_meal_plan_cancellation",
            subject_code=plan.code,
        )
        self.assertEqual(notice.event.kind, "party_meal_plan_cancellation_delivered")
        self.assertFalse(MealRequest.objects.filter(run=self.run).exists())

    def test_same_boundary_cancellation_supersedes_frozen_invitee_response(self):
        self._propose()
        plan = PartyMealPlan.objects.get(run=self.run, initiator=self.initiator)
        invitation = PartyMealInvitation.objects.get(plan=plan, recipient=self.invitee)
        self.assertLess(self.initiator.pk, self.invitee.pk)

        boundary = freeze_decisions(
            self.run, person_codes=[self.initiator.code, self.invitee.code],
        )
        initiator_request = boundary.decisions.get(person=self.initiator)
        initiator_packet = DecisionPacket.model_validate(initiator_request.packet)
        cancellation = next(item for item in initiator_packet.options
                            if isinstance(item, PartyMealCancellationOption)
                            and item.plan_id == plan.code)
        invitee_request = boundary.decisions.get(person=self.invitee)
        invitee_packet = DecisionPacket.model_validate(invitee_request.packet)
        accept = next(item for item in invitee_packet.options
                      if isinstance(item, PartyMealResponseOption)
                      and item.invitation_id == invitation.code
                      and item.action == PartyMealActionName.ACCEPT)
        initiator_request.answer = {"option_id": cancellation.id}
        initiator_request.status = DecisionRequestModel.Status.ANSWERED
        initiator_request.save(update_fields=["answer", "status"])
        invitee_request.answer = {"option_id": accept.id}
        invitee_request.status = DecisionRequestModel.Status.ANSWERED
        invitee_request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        boundary.refresh_from_db()
        plan.refresh_from_db()
        invitation.refresh_from_db()
        initiator_request.refresh_from_db()
        invitee_request.refresh_from_db()
        self.assertEqual(boundary.status, "applied")
        self.assertEqual(plan.status, PartyMealPlan.Status.CANCELLED)
        self.assertEqual(invitation.status, PartyMealInvitation.Status.CANCELLED)
        self.assertEqual(initiator_request.status, DecisionRequestModel.Status.APPLIED)
        self.assertEqual(invitee_request.status, DecisionRequestModel.Status.APPLIED)
        self.assertFalse(invitation.response_event_id)
        cancellation_notice = Evidence.objects.get(
            run=self.run, owner=self.invitee,
            predicate="party_meal_plan_cancellation", subject_code=plan.code,
        )
        self.assertEqual(cancellation_notice.event.kind, "party_meal_plan_cancellation_delivered")
        self.assertTrue(WorldEvent.objects.filter(
            run=self.run, causal_decision=invitee_request,
            kind="party_meal_invitation_response_superseded",
        ).exists())

    def test_same_boundary_party_proposals_deterministically_create_one_plan(self):
        self.invitee.intention = "obtain_food"
        self.invitee.save(update_fields=["intention"])
        members = [self.initiator, self.invitee]
        boundary = freeze_decisions(self.run, person_codes=[item.code for item in members])
        requests = list(boundary.decisions.select_related("person").order_by("person_id"))
        self.assertEqual(len(requests), 2)
        for request in requests:
            packet = DecisionPacket.model_validate(request.packet)
            option = next(item for item in packet.options
                          if isinstance(item, PartyMealProposalOption))
            request.answer = {"option_id": option.id}
            request.status = DecisionRequestModel.Status.ANSWERED
            request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        boundary.refresh_from_db()
        self.assertEqual(boundary.status, "applied")
        self.assertEqual(PartyMealPlan.objects.filter(
            run=self.run, party_code=self.initiator.party_code,
        ).count(), 1)
        self.assertEqual(boundary.decisions.filter(
            status=DecisionRequestModel.Status.APPLIED,
        ).count(), 2)
        self.assertEqual(WorldEvent.objects.filter(
            run=self.run, kind="party_meal_proposal_superseded",
        ).count(), 1)
