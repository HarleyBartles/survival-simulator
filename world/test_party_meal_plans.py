from django.test import TestCase
from django.db.models import Max

from world.codex import (ActivityKindName, ActivityName, ActivityStageName,
                         DecisionOption, DecisionPacket, MealRequestStatusName, MealServiceEventName,
                         MealWindowName, PartyMealProposalOption,
                         PartyMealResponseOption, PartyMealCancellationOption,
                         PartyMealActionName)
from world.models import (Activity, Boundary, DecisionRequest as DecisionRequestModel, Evidence, MealRequest,
                          PartyMealInvitation, PartyMealPlan, Person, RestaurantTable,
                          RestaurantTableClaim, WorldEvent)
from world.run_schedule import resolve_run_schedule
from world.scenario import create_storm_hotel_run
from world.scenario_contract import LIVE_START
from world.services import (_apply_boundary, _snapshot, advance_run, resolve_decisions)
from world.test_staff_fixtures import (LegacyJointChoiceServiceTests,
                                       freeze_legacy_decisions as freeze_decisions)


class PartyMealInvitationTests(LegacyJointChoiceServiceTests, TestCase):
    def setUp(self):
        super().setUp()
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

    def test_shifted_dinner_proposal_targets_same_day_from_live_handoff(self):
        schedule = resolve_run_schedule({
            "meal_windows": {"dinner": {"start_seconds": 20 * 3_600,
                                         "end_seconds": 22 * 3_600}},
            "staff_breaks": {
                "overnight_cook_early": {"start_seconds": 22 * 3_600,
                                         "end_seconds": 23 * 3_600},
                "overnight_cook_late": {"start_seconds": 23 * 3_600,
                                        "end_seconds": 24 * 3_600},
            },
        })
        self.run.schedule = schedule.model_dump(mode="json")
        self.run.save(update_fields=["schedule"])
        schedule_evidence = Evidence.objects.get(
            run=self.run, owner=self.initiator, subject_code="hotel",
            predicate="meal_service_schedule",
        )
        schedule_evidence.value["dinner"] = {
            "opens_at_seconds": 20 * 3_600, "closes_at_seconds": 22 * 3_600,
        }
        schedule_evidence.save(update_fields=["value"])

        _, option = self._propose()

        self.assertEqual(option.service_window, MealWindowName.DINNER)
        self.assertEqual(option.opening_at, 20 * 3_600)

    def test_engine_snapshot_keeps_accepted_party_membership_internal_and_carries_cutoff(self):
        self._propose()
        self._respond(PartyMealActionName.ACCEPT)
        plan = PartyMealPlan.objects.get(run=self.run, initiator=self.initiator)
        plan.cohort_cutoff_at = plan.opening_at + 300
        plan.save(update_fields=["cohort_cutoff_at"])

        snapshot = _snapshot(self.run)

        cohort = next(item for item in snapshot["party_meal_cohorts"] if item["plan_code"] == plan.code)
        self.assertCountEqual(cohort["member_ids"], [self.initiator.code, self.invitee.code])
        self.assertEqual(cohort["cutoff_at"], plan.opening_at + 300)

    def test_advance_persists_one_claim_per_physical_table_for_joined_party(self):
        party_members = list(self.run.people.filter(role=Person.Role.GUEST).order_by("code")[:3])
        initiator, *invitees = party_members
        party_code = "table-join-fixture-party"
        Person.objects.filter(pk__in=[person.pk for person in party_members]).update(party_code=party_code)
        roster = Evidence.objects.get(run=self.run, owner=initiator, predicate="party_roster")
        schedule = Evidence.objects.get(run=self.run, owner=initiator,
                                        predicate="meal_service_schedule")
        source = self.run.events.order_by("sequence").first()
        self.run.simulation_time = LIVE_START + 300
        self.run.save(update_fields=["simulation_time"])
        now = self.run.simulation_time
        opening_at = now - 300
        plan = PartyMealPlan.objects.create(
            run=self.run, code="table-join-plan", party_code=party_code,
            initiator=initiator, service_window=MealWindowName.DINNER.value,
            opening_at=opening_at, status=PartyMealPlan.Status.FROZEN,
            roster_evidence=roster, schedule_evidence=schedule,
            causal_event=source, opened_event=source,
        )
        for index, invitee in enumerate(invitees, 1):
            PartyMealInvitation.objects.create(
                run=self.run, plan=plan, code=f"table-join-invite-{index}",
                recipient=invitee, causal_event=source,
                status=PartyMealInvitation.Status.ACCEPTED,
                responded_at=now - 1, response_event=source,
            )
        RestaurantTable.objects.filter(run=self.run).delete()
        tables = [RestaurantTable.objects.create(
            run=self.run, code=f"two-{suffix}", seat_capacity=2,
        ) for suffix in ("a", "b")]
        restaurant = self.run.locations.get(code="restaurant")
        restaurant.capacities = {**restaurant.capacities, ActivityName.EAT.value: 4}
        restaurant.save(update_fields=["capacities"])
        Person.objects.filter(pk__in=[person.pk for person in party_members]).update(location=restaurant)
        sequence = self.run.activities.aggregate(value=Max("created_sequence"))["value"] or 0
        for index, person in enumerate(party_members, 1):
            Activity.objects.create(
                run=self.run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                activity_code=ActivityName.EAT.value, status=Activity.Status.RUNNING,
                origin=restaurant, target=restaurant, route=[], route_index=0,
                stage=ActivityStageName.SERVICE.value, created_sequence=sequence + index,
                started_at=opening_at, due_at=now + 600, duration_seconds=600, remaining_seconds=600,
                resource_requested_at=opening_at,
                service_window_code=MealWindowName.DINNER.value, open_token=person.code,
            )

        advance_run(self.run)

        plan.refresh_from_db()
        cutoff_event = self.run.events.get(kind=MealServiceEventName.COHORT_CUTOFF_SET.value)
        source_activity = Activity.objects.get(run=self.run, person=initiator,
                                              activity_code=ActivityName.EAT.value)
        self.assertEqual(plan.cohort_cutoff_at, now)
        self.assertEqual(cutoff_event.payload["source_person_id"], initiator.code)
        self.assertEqual(cutoff_event.payload["source_activity_id"], str(source_activity.pk))
        self.assertEqual(cutoff_event.payload["arrival_at"], opening_at)

        claims = list(RestaurantTableClaim.objects.filter(
            run=self.run, cohort_code=f"party-plan-{plan.code}",
        ).select_related("table").order_by("table__code"))
        requests = list(MealRequest.objects.filter(run=self.run, person__in=party_members)
                        .select_related("table_claim__table"))
        self.assertEqual([claim.table for claim in claims], tables)
        self.assertEqual(len(claims), 2)
        self.assertEqual(len(requests), 3)
        self.assertEqual({request.table_claim.cohort_code for request in requests},
                         {f"party-plan-{plan.code}"})

        MealRequest.objects.filter(pk__in=[request.pk for request in requests]).update(
            status=MealRequestStatusName.READY.value, ready_at=self.run.simulation_time,
        )
        Activity.objects.filter(pk__in=[request.activity_id for request in requests]).update(
            status=Activity.Status.RUNNING, wait_reason="", remaining_seconds=1,
            due_at=self.run.simulation_time + 1,
        )
        # The measured contract here is table-claim release at meal completion.
        # Clear unrelated goals so another owner's fresh action phase cannot pause
        # the engine before those seeded meal activities complete.
        self.run.people.update(intention="")
        pending = self.run.boundaries.order_by("-sequence").first()
        if pending is not None and pending.status not in (
                Boundary.Status.APPLIED, Boundary.Status.STALE):
            pending.status = Boundary.Status.STALE
            pending.save(update_fields=["status"])
        resolve_decisions(self.run)
        advance_run(self.run)

        self.run.refresh_from_db()
        for claim in claims:
            claim.refresh_from_db()
            self.assertEqual(claim.released_at, self.run.simulation_time)
            self.assertIsNone(claim.active_table_code)
        self.assertEqual(self.run.events.filter(
            kind=MealServiceEventName.TABLE_ALLOCATION_RELEASED.value,
            payload__cohort_code=f"party-plan-{plan.code}",
        ).count(), 1)

    def test_cutoff_rejects_arrival_time_not_matching_source_activity(self):
        self._propose()
        self._respond(PartyMealActionName.ACCEPT)
        plan = PartyMealPlan.objects.get(run=self.run, initiator=self.initiator)
        activity = Activity.objects.create(
            run=self.run, person=self.initiator, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code=ActivityName.EAT.value, status=Activity.Status.WAITING_RESOURCE,
            origin=self.run.locations.get(code="restaurant"),
            target=self.run.locations.get(code="restaurant"), route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value, created_sequence=900,
            started_at=plan.opening_at, due_at=plan.opening_at + 600,
            duration_seconds=600, remaining_seconds=600,
            resource_requested_at=plan.opening_at + 100,
            service_window_code=plan.service_window,
        )
        fabricated_arrival = plan.opening_at - 1
        invalid_cutoff_event = {
            "kind": MealServiceEventName.COHORT_CUTOFF_SET.value,
            "plan_code": plan.code, "service_window": plan.service_window,
            "cutoff_at": plan.opening_at + 300, "arrival_at": fabricated_arrival,
            "source_activity_id": str(activity.pk),
            "source_person_id": self.initiator.code,
        }

        from unittest.mock import patch
        from world import services
        from world.decision import DecisionError

        advance_engine = services.advance_to_next_boundary

        def inject_mismatched_cutoff(snapshot, **kwargs):
            result = advance_engine(snapshot, **kwargs)
            result["events"] = [item for item in result["events"]
                                if item["kind"] != MealServiceEventName.COHORT_CUTOFF_SET.value]
            result["events"].append({**invalid_cutoff_event, "time": result["simulation_time"]})
            return result

        with patch.object(services, "advance_to_next_boundary", side_effect=inject_mismatched_cutoff):
            with self.assertRaises(DecisionError) as error:
                advance_run(self.run)
        self.assertEqual(error.exception.code, "invalid_party_meal_cutoff")

        plan.refresh_from_db()
        self.assertIsNone(plan.cohort_cutoff_at)

    def test_cutoff_persists_for_party_routing_into_restaurant_during_same_advance(self):
        party_members = list(self.run.people.filter(role=Person.Role.GUEST).order_by("code")[:3])
        initiator, *invitees = party_members
        party_code = "route-arrival-table-party"
        Person.objects.filter(pk__in=[person.pk for person in party_members]).update(
            party_code=party_code,
        )
        roster = Evidence.objects.get(run=self.run, owner=initiator, predicate="party_roster")
        schedule = Evidence.objects.get(run=self.run, owner=initiator,
                                        predicate="meal_service_schedule")
        source = self.run.events.order_by("sequence").first()
        self.run.simulation_time = LIVE_START + 300
        self.run.save(update_fields=["simulation_time"])
        now = self.run.simulation_time
        opening_at = now - 300
        plan = PartyMealPlan.objects.create(
            run=self.run, code="route-arrival-plan", party_code=party_code,
            initiator=initiator, service_window=MealWindowName.DINNER.value,
            opening_at=opening_at, status=PartyMealPlan.Status.FROZEN,
            roster_evidence=roster, schedule_evidence=schedule,
            causal_event=source, opened_event=source,
        )
        for index, invitee in enumerate(invitees, 1):
            PartyMealInvitation.objects.create(
                run=self.run, plan=plan, code=f"route-arrival-invite-{index}",
                recipient=invitee, causal_event=source,
                status=PartyMealInvitation.Status.ACCEPTED,
                responded_at=now - 1, response_event=source,
            )
        RestaurantTable.objects.filter(run=self.run).delete()
        for suffix in ("a", "b"):
            RestaurantTable.objects.create(run=self.run, code=f"route-two-{suffix}", seat_capacity=2)
        restaurant = self.run.locations.get(code="restaurant")
        lobby = self.run.locations.get(code="lobby")
        restaurant.capacities = {**restaurant.capacities, ActivityName.EAT.value: 4}
        restaurant.save(update_fields=["capacities"])
        Person.objects.filter(pk__in=[person.pk for person in party_members]).update(location=lobby)
        sequence = self.run.activities.aggregate(value=Max("created_sequence"))["value"] or 0
        activities = []
        for index, person in enumerate(party_members, 1):
            activities.append(Activity.objects.create(
                run=self.run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                activity_code=ActivityName.EAT.value, status=Activity.Status.RUNNING,
                origin=lobby, target=restaurant,
                route=[{"from": lobby.code, "to": restaurant.code, "seconds": 10}],
                route_index=0, stage=ActivityStageName.TRAVEL.value,
                created_sequence=sequence + index, started_at=now, due_at=now + 610,
                duration_seconds=600, remaining_seconds=10, resource_requested_at=None,
                service_window_code=MealWindowName.DINNER.value, open_token=person.code,
            ))

        advance_run(self.run)

        plan.refresh_from_db()
        self.assertEqual(plan.cohort_cutoff_at, now + 310)
        cutoff_event = self.run.events.get(kind=MealServiceEventName.COHORT_CUTOFF_SET.value)
        source_activity_id = int(cutoff_event.payload["source_activity_id"])
        self.assertIn(source_activity_id, {activity.pk for activity in activities})
        self.assertEqual(cutoff_event.payload["arrival_at"], now + 10)
        self.assertTrue(self.run.events.filter(
            kind="person_arrived", payload__activity_id=source_activity_id,
            simulation_time=now + 10,
        ).exists())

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
        self.assertFalse(_snapshot(self.run)["party_meal_cohorts"])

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
