"""Pure D1 option projection for restaurant party-meal choices."""

from world.codex import (
    PartyMealActionName,
    PartyMealCancellationOption,
    PartyMealInvitationStatusName,
    PartyMealProposalContext,
    PartyMealProposalOption,
    PartyMealResponseOption,
)


def party_meal_decision_options(*, is_guest, proposal_context, invitations, cancellable_plans):
    """Map owner-scoped party-meal inputs to their frozen typed choices.

    Proposal eligibility and owner-scoped invitation/plan selection are resolved
    by the existing restaurant/service context path. This function performs no
    queries and preserves the proposal, response, cancellation composition order.
    """
    options = []
    if proposal_context is not None and is_guest:
        proposal = PartyMealProposalContext.model_validate(proposal_context)
        options.append(PartyMealProposalOption(
            id=f"party-meal:propose:{proposal.service_window.value}:{proposal.opening_at}",
            kind="party_meal", action=PartyMealActionName.PROPOSE,
            service_window=proposal.service_window, opening_at=proposal.opening_at,
            invitee_ids=proposal.invitee_ids, roster_evidence_id=proposal.roster_evidence_id,
            schedule_evidence_id=proposal.schedule_evidence_id,
            reason=(f"You intend to coordinate a meal for {proposal.service_window.value}; "
                    "each invited person will decide privately, and acceptance will not choose their meal."),
            label=f"Invite your party to plan {proposal.service_window.value}",
            estimated_duration_seconds=0,
        ))
    if is_guest:
        for invitation in invitations or []:
            invitation_status = PartyMealInvitationStatusName(invitation["status"])
            response_actions = (
                ((PartyMealActionName.ACCEPT, "Accept the meal invitation"),
                 (PartyMealActionName.DECLINE, "Decline the meal invitation"))
                if invitation_status == PartyMealInvitationStatusName.PENDING else
                ((PartyMealActionName.WITHDRAW, "Withdraw from the meal plan"),)
                if invitation_status == PartyMealInvitationStatusName.ACCEPTED else ()
            )
            options.extend(PartyMealResponseOption(
                id=f"party-meal:invitation:{invitation['invitation_id']}:{action.value}",
                kind="party_meal", action=action, invitation_id=invitation["invitation_id"],
                reason=(f"{invitation['initiator_name']} invited you to plan {invitation['service_window']}. "
                        "This records company and timing only; your meal remains your choice."),
                label=label, estimated_duration_seconds=0,
            ) for action, label in response_actions)
        for plan in cancellable_plans or []:
            options.append(PartyMealCancellationOption(
                id=f"party-meal:cancel:{plan['plan_id']}", kind="party_meal",
                action=PartyMealActionName.CANCEL, plan_id=plan["plan_id"],
                reason="Cancel your pending shared-meal plan before its service window opens.",
                label=f"Cancel your {plan['service_window']} meal plan",
                estimated_duration_seconds=0,
            ))
    return tuple(options)
