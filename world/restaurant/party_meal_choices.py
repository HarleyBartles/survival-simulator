"""Persistence effects for party meal proposal and invitation decisions."""

import uuid
from dataclasses import dataclass

from world.codex import (PartyMealActionName, PartyMealCancellationOption, PartyMealEventName,
                         PartyMealInvitationStatusName, PartyMealProposalOption,
                         PartyMealResponseOption)
from world.decision import DecisionError
from world.knowledge import (EvidenceKind, EvidencePredicate, EvidenceSubjectKind)
from world.models import Evidence, PartyMealInvitation, PartyMealPlan, Person, WorldEvent


@dataclass(frozen=True)
class PartyMealChoiceResult:
    next_event_sequence: int
    event_kind: str
    option_payload: dict


def apply_party_meal_choice(*, run, boundary, person, request, packet, selected,
                            next_event_sequence, option_payload, proposal_context):
    """Apply one party meal choice inside the caller-owned boundary transaction."""
    if isinstance(selected, PartyMealProposalOption):
        same_boundary_plan = PartyMealPlan.objects.select_for_update().select_related(
            "initiator", "causal_event",
        ).filter(
            run=run, party_code=person.party_code,
            service_window=selected.service_window.value,
            opening_at=selected.opening_at,
            causal_event__causal_decision__boundary=boundary,
        ).first()
        if same_boundary_plan is not None:
            superseded_event = WorldEvent.objects.create(
                run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                kind=PartyMealEventName.PLAN_PROPOSAL_SUPERSEDED.value,
                actors=[person.code], location=person.location,
                causal_event_sequence=same_boundary_plan.causal_event.sequence,
                causal_decision=request,
                payload={"plan_id": same_boundary_plan.code,
                         "winning_initiator_id": same_boundary_plan.initiator.code,
                         "service_window": same_boundary_plan.service_window,
                         "opening_at": same_boundary_plan.opening_at,
                         "outcome": "same_boundary_proposal_already_created"},
            )
            next_event_sequence += 1
            event_kind = superseded_event.kind
            option_payload.update({"plan_id": same_boundary_plan.code,
                                   "service_window": same_boundary_plan.service_window,
                                   "opening_at": same_boundary_plan.opening_at,
                                   "outcome": "superseded_by_earlier_same_boundary_proposal"})
        else:
            current_proposal = proposal_context(run, person)
            if (current_proposal is None
                    or current_proposal["opening_at"] != selected.opening_at
                or current_proposal["service_window"] != selected.service_window
                or current_proposal["roster_evidence_id"] != selected.roster_evidence_id
                or current_proposal["schedule_evidence_id"] != selected.schedule_evidence_id
                    or current_proposal["invitee_ids"] != selected.invitee_ids):
                raise DecisionError("stale_party_meal_plan",
                                    "The sourced party roster or meal window changed")
            roster = Evidence.objects.select_for_update().get(
                pk=selected.roster_evidence_id, run=run, owner=person,
            )
            schedule = Evidence.objects.select_for_update().get(
                pk=selected.schedule_evidence_id, run=run, owner=person,
            )
            plan_code = f"meal-plan-{uuid.uuid4().hex}"
            plan_event = WorldEvent.objects.create(
                run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                kind=PartyMealEventName.PLAN_PROPOSED.value,
                actors=[person.code], location=person.location,
                causal_decision=request,
                payload={"plan_id": plan_code, "service_window": selected.service_window.value,
                         "opening_at": selected.opening_at,
                         "roster_evidence_id": roster.pk,
                         "schedule_evidence_id": schedule.pk},
            )
            next_event_sequence += 1
            plan = PartyMealPlan.objects.create(
                run=run, code=plan_code, party_code=person.party_code, initiator=person,
                service_window=selected.service_window.value, opening_at=selected.opening_at,
                roster_evidence=roster, schedule_evidence=schedule, causal_event=plan_event,
            )
            for invitee_code in selected.invitee_ids:
                invitee = Person.objects.select_for_update().get(
                    run=run, code=invitee_code, role=Person.Role.GUEST,
                    party_code=person.party_code,
                )
                invitation_code = f"meal-invite-{uuid.uuid4().hex}"
                invitation_event = WorldEvent.objects.create(
                    run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                    kind=PartyMealEventName.INVITATION_SENT.value,
                    actors=[person.code, invitee.code],
                    location=person.location, causal_event_sequence=plan_event.sequence,
                    causal_decision=request,
                    payload={"invitation_id": invitation_code, "plan_id": plan.code,
                             "service_window": plan.service_window,
                             "opening_at": plan.opening_at,
                             "initiator_id": person.code, "initiator_name": person.name},
                )
                next_event_sequence += 1
                invitation = PartyMealInvitation.objects.create(
                    run=run, plan=plan, recipient=invitee, code=invitation_code,
                    causal_event=invitation_event,
                )
                Evidence.objects.create(
                    run=run, owner=invitee, subject_kind=EvidenceSubjectKind.EVENT.value,
                    subject_code=invitation.code,
                    predicate=EvidencePredicate.PARTY_MEAL_INVITATION.value,
                    value={"plan_id": plan.code, "service_window": plan.service_window,
                           "opening_at": plan.opening_at, "initiator_id": person.code,
                           "initiator_name": person.name},
                    kind=EvidenceKind.REPORTED.value, source="direct_party_meal_invitation",
                    learned_at=run.simulation_time, effective_at=run.simulation_time,
                    event=invitation_event,
                )
            event_kind = PartyMealEventName.PLAN_PROPOSED.value
            option_payload.update({"plan_id": plan.code,
                                   "service_window": plan.service_window,
                                   "opening_at": plan.opening_at})
    elif isinstance(selected, PartyMealResponseOption):
        invitation = PartyMealInvitation.objects.select_for_update().select_related(
            "plan", "causal_event", "plan__causal_event", "plan__cancelled_event",
        ).filter(run=run, code=selected.invitation_id, recipient=person,
        ).first()
        packet_invitations = {item.invitation_id: item for item in packet.party_meal_invitations}
        context = packet_invitations.get(selected.invitation_id)
        if (invitation is None or context is None
                or context.plan_id != invitation.plan.code
                or context.source_event_sequence != invitation.causal_event.sequence):
            raise DecisionError("stale_party_meal_invitation",
                                "This invitation is no longer active for this person")
        superseded_by_cancellation = (
            invitation.plan.status == PartyMealPlan.Status.CANCELLED
            and invitation.plan.cancelled_event_id is not None
            and ((selected.action in (PartyMealActionName.ACCEPT, PartyMealActionName.DECLINE)
                  and context.status == PartyMealInvitationStatusName.PENDING
                  and invitation.status == PartyMealInvitation.Status.CANCELLED)
                 or (selected.action == PartyMealActionName.WITHDRAW
                     and context.status == PartyMealInvitationStatusName.ACCEPTED
                     and invitation.status == PartyMealInvitation.Status.ACCEPTED))
        )
        if superseded_by_cancellation:
            response_event = WorldEvent.objects.create(
                run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                kind=PartyMealEventName.INVITATION_RESPONSE_SUPERSEDED.value,
                actors=[person.code], location=person.location,
                causal_event_sequence=invitation.causal_event.sequence,
                causal_decision=request,
                payload={"invitation_id": invitation.code,
                         "plan_id": invitation.plan.code,
                         "requested_action": selected.action.value,
                         "superseded_by_event_sequence": invitation.plan.cancelled_event.sequence,
                         "outcome": "plan_cancelled_earlier_in_same_boundary"},
            )
            next_event_sequence += 1
            event_kind = response_event.kind
            option_payload.update({"invitation_id": invitation.code,
                                   "plan_id": invitation.plan.code,
                                   "requested_action": selected.action.value,
                                   "outcome": "superseded_by_same_boundary_cancellation"})
        elif (invitation.plan.status != PartyMealPlan.Status.PENDING
              or invitation.plan.opening_at <= run.simulation_time
              or invitation.status not in (PartyMealInvitation.Status.PENDING,
                                           PartyMealInvitation.Status.ACCEPTED)
              or context.status.value != invitation.status):
            raise DecisionError("stale_party_meal_invitation",
                                "This invitation is no longer active for this person")
        else:
            valid_statuses = {
                PartyMealActionName.ACCEPT: (PartyMealInvitation.Status.PENDING,
                                             PartyMealInvitation.Status.ACCEPTED),
                PartyMealActionName.DECLINE: (PartyMealInvitation.Status.PENDING,
                                              PartyMealInvitation.Status.DECLINED),
                PartyMealActionName.WITHDRAW: (PartyMealInvitation.Status.ACCEPTED,
                                               PartyMealInvitation.Status.WITHDRAWN),
            }
            expected_status, status = valid_statuses[selected.action]
            if invitation.status != expected_status:
                raise DecisionError("stale_party_meal_invitation",
                                    "The frozen invitation response no longer matches its status")
            response_event = WorldEvent.objects.create(
                run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                kind={PartyMealInvitation.Status.ACCEPTED: PartyMealEventName.INVITATION_ACCEPTED.value,
                      PartyMealInvitation.Status.DECLINED: PartyMealEventName.INVITATION_DECLINED.value,
                      PartyMealInvitation.Status.WITHDRAWN: PartyMealEventName.INVITATION_WITHDRAWN.value}[status],
                actors=[person.code], location=person.location,
                causal_event_sequence=invitation.causal_event.sequence,
                causal_decision=request,
                payload={"invitation_id": invitation.code, "plan_id": invitation.plan.code,
                         "response": status},
            )
            next_event_sequence += 1
            invitation.status = status
            invitation.responded_at = run.simulation_time
            invitation.response_event = response_event
            invitation.save(update_fields=["status", "responded_at", "response_event"])
            Evidence.objects.create(
                run=run, owner=person, subject_kind=EvidenceSubjectKind.EVENT.value,
                subject_code=invitation.code, predicate=EvidencePredicate.PARTY_MEAL_RESPONSE.value,
                value={"response": status, "plan_id": invitation.plan.code},
                kind=EvidenceKind.EXPERIENCED.value, source="own_party_meal_decision",
                learned_at=run.simulation_time, effective_at=run.simulation_time,
                event=response_event,
            )
            event_kind = response_event.kind
            option_payload.update({"invitation_id": invitation.code,
                                   "plan_id": invitation.plan.code, "response": status})
    elif isinstance(selected, PartyMealCancellationOption):
        plan = PartyMealPlan.objects.select_for_update().filter(
            run=run, code=selected.plan_id, initiator=person,
            status=PartyMealPlan.Status.PENDING, opening_at__gt=run.simulation_time,
        ).first()
        if plan is None:
            raise DecisionError("stale_party_meal_plan", "This plan can no longer be cancelled")
        cancellation_event = WorldEvent.objects.create(
            run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
            kind=PartyMealEventName.PLAN_CANCELLED.value,
            actors=[person.code], location=person.location,
            causal_event_sequence=plan.causal_event.sequence, causal_decision=request,
            payload={"plan_id": plan.code, "service_window": plan.service_window,
                     "opening_at": plan.opening_at},
        )
        next_event_sequence += 1
        plan.status = PartyMealPlan.Status.CANCELLED
        plan.cancelled_event = cancellation_event
        plan.save(update_fields=["status", "cancelled_event"])
        participants = list(plan.invitations.select_for_update().select_related(
            "recipient", "causal_event",
        ).filter(status__in=(PartyMealInvitation.Status.PENDING,
                             PartyMealInvitation.Status.ACCEPTED)).order_by("recipient__code"))
        for invitation in participants:
            if invitation.status == PartyMealInvitation.Status.PENDING:
                invitation.status = PartyMealInvitation.Status.CANCELLED
                invitation.save(update_fields=["status"])
            notice = WorldEvent.objects.create(
                run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
                kind=PartyMealEventName.CANCELLATION_DELIVERED.value,
                actors=[person.code, invitation.recipient.code], location=person.location,
                causal_event_sequence=cancellation_event.sequence, causal_decision=request,
                payload={"plan_id": plan.code, "recipient_id": invitation.recipient.code,
                         "initiator_id": person.code},
            )
            next_event_sequence += 1
            Evidence.objects.create(
                run=run, owner=invitation.recipient,
                subject_kind=EvidenceSubjectKind.EVENT.value, subject_code=plan.code,
                predicate=EvidencePredicate.PARTY_MEAL_PLAN_CANCELLATION.value,
                value={"plan_id": plan.code, "initiator_id": person.code},
                kind=EvidenceKind.REPORTED.value, source="direct_party_meal_cancellation",
                learned_at=run.simulation_time, effective_at=run.simulation_time, event=notice,
            )
        event_kind = cancellation_event.kind
        option_payload.update({"plan_id": plan.code, "service_window": plan.service_window})
    return PartyMealChoiceResult(
        next_event_sequence=next_event_sequence,
        event_kind=event_kind,
        option_payload=option_payload,
    )
