from django.test import SimpleTestCase

from world.codex import (
    MealWindowName,
    PartyMealActionName,
    PartyMealCancellationOption,
    PartyMealProposalOption,
    PartyMealResponseOption,
)
from world.restaurant.decision_options import party_meal_decision_options


def proposal_context():
    return {
        "service_window": MealWindowName.DINNER,
        "opening_at": 75_600,
        "invitee_ids": ["guest-b"],
        "roster_evidence_id": 21,
        "schedule_evidence_id": 22,
    }


def invitation(*, code, status):
    return {
        "invitation_id": code,
        "initiator_name": "Alex Guest",
        "service_window": "dinner",
        "status": status,
    }


class PartyMealDecisionOptionTests(SimpleTestCase):
    def test_owner_gets_proposal_pending_response_and_cancellation_in_stable_order(self):
        options = party_meal_decision_options(
            is_guest=True,
            proposal_context=proposal_context(),
            invitations=[invitation(code="pending-1", status="pending"),
                         invitation(code="accepted-1", status="accepted")],
            cancellable_plans=[{"plan_id": "plan-1", "service_window": "breakfast"}],
        )

        self.assertEqual(
            [type(option) for option in options],
            [PartyMealProposalOption, PartyMealResponseOption, PartyMealResponseOption,
             PartyMealResponseOption, PartyMealCancellationOption],
        )
        self.assertEqual(options[0].id, "party-meal:propose:dinner:75600")
        self.assertEqual(options[0].invitee_ids, ["guest-b"])
        self.assertEqual(options[0].roster_evidence_id, 21)
        self.assertEqual(options[0].schedule_evidence_id, 22)
        self.assertEqual(
            [(item.invitation_id, item.action) for item in options[1:4]],
            [("pending-1", PartyMealActionName.ACCEPT),
             ("pending-1", PartyMealActionName.DECLINE),
             ("accepted-1", PartyMealActionName.WITHDRAW)],
        )
        self.assertEqual(options[-1].id, "party-meal:cancel:plan-1")

    def test_non_guest_gets_no_party_meal_choices(self):
        options = party_meal_decision_options(
            is_guest=False,
            proposal_context=proposal_context(),
            invitations=[invitation(code="pending-1", status="pending")],
            cancellable_plans=[{"plan_id": "plan-1", "service_window": "dinner"}],
        )

        self.assertEqual(options, ())

    def test_closed_invitation_statuses_do_not_create_response_choices(self):
        for status in ("declined", "withdrawn", "expired", "cancelled"):
            with self.subTest(status=status):
                options = party_meal_decision_options(
                    is_guest=True, proposal_context=None,
                    invitations=[invitation(code=f"invite-{status}", status=status)],
                    cancellable_plans=None,
                )

                self.assertEqual(options, ())

    def test_malformed_invitation_status_retains_enum_validation_failure(self):
        with self.assertRaises(ValueError):
            party_meal_decision_options(
                is_guest=True, proposal_context=None,
                invitations=[invitation(code="invite-unknown", status="unrecognized")],
                cancellable_plans=None,
            )
