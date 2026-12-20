"""Durable plan-opening and cohort-cutoff lifecycle for restaurant parties."""

from world.codex import ActivityName, MealServiceEventName, PartyMealEventName
from world.decision import DecisionError
from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceSubjectKind
from world.models import Activity, Evidence, PartyMealInvitation, PartyMealPlan


def apply_party_meal_lifecycle_events(
    *, run, result, event_rows, source_activity_arrivals, source_activity_snapshots,
    source_person_locations, pre_advance_simulation_time,
):
    """Apply ordered plan-opening and cohort-cutoff facts inside the Run transaction."""
    for item in result["events"]:
        if item["kind"] != PartyMealEventName.PLAN_OPENING.value:
            continue
        plan = PartyMealPlan.objects.select_for_update().filter(
            run=run, code=item.get("plan_code"),
            status=PartyMealPlan.Status.PENDING,
            opening_at=item["time"], service_window=item.get("service_window"),
        ).first()
        if plan is None:
            continue
        opening_row = next((event for event in event_rows
                            if event.kind == PartyMealEventName.PLAN_OPENING.value
                            and event.payload.get("plan_code") == plan.code), None)
        opening_event = (run.events.filter(sequence=opening_row.sequence).first()
                         if opening_row is not None else None)
        if opening_event is None or opening_event.simulation_time != plan.opening_at:
            raise DecisionError("party_meal_opening_event_missing",
                                "A meal plan must freeze at its recorded service opening")
        invitations = list(plan.invitations.select_for_update().filter(
            status__in=(PartyMealInvitation.Status.PENDING,
                        PartyMealInvitation.Status.ACCEPTED,
                        PartyMealInvitation.Status.DECLINED),
        ).select_related("recipient").order_by("recipient__code"))
        accepted = False
        for invitation in invitations:
            if invitation.status == PartyMealInvitation.Status.PENDING:
                invitation.status = PartyMealInvitation.Status.EXPIRED
                invitation.responded_at = plan.opening_at
                invitation.save(update_fields=["status", "responded_at"])
            if invitation.status == PartyMealInvitation.Status.ACCEPTED:
                accepted = True
            Evidence.objects.get_or_create(
                run=run, owner=invitation.recipient, event=opening_event,
                subject_kind=EvidenceSubjectKind.EVENT.value, subject_code=plan.code,
                predicate=EvidencePredicate.PARTY_MEAL_PLAN_OPENING.value,
                defaults={"value": {"plan_id": plan.code,
                                     "service_window": plan.service_window,
                                     "own_invitation_status": invitation.status},
                          "kind": EvidenceKind.EXPERIENCED.value,
                          "source": "hotel_meal_plan_opening",
                          "learned_at": plan.opening_at, "effective_at": plan.opening_at},
            )
        plan.status = PartyMealPlan.Status.FROZEN if accepted else PartyMealPlan.Status.EXPIRED
        plan.opened_event = opening_event
        plan.save(update_fields=["status", "opened_event"])

    for item in result["events"]:
        if item["kind"] != MealServiceEventName.COHORT_CUTOFF_SET.value:
            continue
        plan = PartyMealPlan.objects.select_for_update().filter(
            run=run, code=item.get("plan_code"),
            status__in=(PartyMealPlan.Status.PENDING, PartyMealPlan.Status.FROZEN),
            service_window=item.get("service_window"),
        ).select_related("initiator").first()
        cutoff = item.get("cutoff_at")
        arrival_at = item.get("arrival_at")
        source_person_code = item.get("source_person_id")
        try:
            source_activity_id = int(item.get("source_activity_id"))
        except (TypeError, ValueError):
            source_activity_id = None
        source_activity = (Activity.objects.select_for_update().select_related("person", "target").filter(
            run=run, pk=source_activity_id,
        ).first() if source_activity_id is not None else None)
        accepted_member_codes = ({plan.initiator.code} | set(plan.invitations.filter(
            status=PartyMealInvitation.Status.ACCEPTED,
        ).values_list("recipient__code", flat=True)) if plan is not None else set())
        expected_cutoff = None
        if plan is not None and type(arrival_at) is int:
            expected_cutoff = (plan.opening_at + 300 if arrival_at <= plan.opening_at
                               else arrival_at + 300)
        source_arrival_at = source_activity_arrivals.get(source_activity_id)
        if source_arrival_at is None and source_activity_id in source_activity_snapshots:
            source_snapshot = source_activity_snapshots[source_activity_id]
            route_arrival = next((event for event in result["events"]
                                  if event.get("kind") == "person_arrived"
                                  and str(event.get("activity_id")) == str(source_activity_id)
                                  and event.get("location_id") == source_snapshot["target_location_id"]),
                                 None)
            if route_arrival is not None:
                source_arrival_at = route_arrival["time"]
            elif (source_person_locations.get(source_snapshot["person_id"])
                  == source_snapshot["target_location_id"]
                  and source_snapshot["route_index"] >= len(source_snapshot["route"])):
                source_arrival_at = pre_advance_simulation_time
        if (plan is None or type(cutoff) is not int or cutoff < plan.opening_at
                or source_activity is None
                or source_activity.person.code != source_person_code
                or source_person_code not in accepted_member_codes
                or source_activity.activity_code != ActivityName.EAT.value
                or source_arrival_at is None
                or source_arrival_at != arrival_at
                or source_activity.target.code != "restaurant"
                or source_activity.service_window_code != plan.service_window
                or expected_cutoff != cutoff):
            raise DecisionError("invalid_party_meal_cutoff",
                                "A cohort cutoff must match an accepted member's meal arrival and plan opening")
        if plan.cohort_cutoff_at not in (None, cutoff):
            raise DecisionError("party_meal_cutoff_conflict",
                                "A frozen party meal cohort cannot change its recorded cutoff")
        if plan.cohort_cutoff_at is None:
            plan.cohort_cutoff_at = cutoff
            plan.save(update_fields=["cohort_cutoff_at"])
