"""Pure D1 option projection for restaurant-owned meal choices."""

from world.codex import (
    ACTIVITY_DEFINITIONS,
    INTENTION_DEFINITIONS,
    INTENTION_FOR_PRESSURE,
    PRESSURE_DEFINITIONS,
    SETTING_DEFINITIONS,
    ActivityName,
    DecisionOption,
    MealSeatWaitOption,
    PartyMealActionName,
    PartyMealCancellationOption,
    PartyMealInvitationStatusName,
    PartyMealProposalContext,
    PartyMealProposalOption,
    PartyMealResponseOption,
    PreServiceMealWaitOption,
    meal_service_windows_for,
    meal_window_at,
    next_meal_opening_after,
)


def meal_seat_wait_option(seat_wait):
    """Project the current owner's seat-queue facts into its frozen D1 choice."""
    return MealSeatWaitOption(
        id=f"meal-seat-wait:{seat_wait.activity_id}:continue",
        kind="meal_seat_wait", activity_id=seat_wait.activity_id,
        action="continue_waiting", people_ahead=seat_wait.people_ahead,
        deadline_at=seat_wait.deadline_at,
        reason=(f"You are waiting for a meal seat. {seat_wait.people_ahead} people are ahead of you. "
                f"Your patience gives you until simulated second {seat_wait.deadline_at} to wait."),
        label="Keep waiting for a meal seat", estimated_duration_seconds=0,
    )


def guest_meal_choice_for_location(
    *, person, location, setting_name, activity_name, simulation_time, interruption,
    current_activity_interruptible, meal_windows, staff_break_windows,
    pre_service_meal_wait_lead_seconds, route_duration_estimates, duration_seconds,
):
    """Project one guest meal service activity at a commonly eligible location.

    The general D1 composer has already restricted the location to this person's
    known, reachable and role-accessible set. This projection owns guest meal
    window, lead-time, pressure and typed option construction without querying.
    """
    if person.role != "guest":
        return ()
    definition = ACTIVITY_DEFINITIONS[activity_name]
    meal_service = definition.meal_service
    if meal_service is None:
        return ()
    service_location_code = meal_service.guest_location_code
    if location["id"] != service_location_code:
        return ()
    if not any(eligibility.role == person.role and setting_name in eligibility.settings
               for eligibility in definition.eligible_contexts):
        return ()

    service_window = meal_window_at(simulation_time, meal_windows)
    pre_service_opening_at = None
    route_duration_estimate = None
    if service_window is None:
        next_opening = next_meal_opening_after(simulation_time, meal_windows)
        if (activity_name != ActivityName.EAT or next_opening is None
                or pre_service_meal_wait_lead_seconds == 0
                or next_opening[0] - simulation_time > pre_service_meal_wait_lead_seconds):
            return ()
        pre_service_opening_at, service_window = next_opening
        route_duration_estimate = route_duration_estimates.get(service_location_code)
        if route_duration_estimate is None:
            return ()

    pressure_name = definition.pressure
    deferral = person.pressure_deferrals.get(pressure_name)
    if deferral is not None and deferral.review_at is not None and deferral.review_at > simulation_time:
        return ()
    threshold = PRESSURE_DEFINITIONS[pressure_name].offers_at
    pressure = person.needs.get(pressure_name)
    if pressure is None or not threshold <= pressure <= 1:
        return ()
    intention_name = INTENTION_FOR_PRESSURE.get(pressure_name)
    if intention_name is None:
        raise ValueError(f"No intention is declared for pressure {pressure_name.value!r}")

    setting = setting_name.value
    if pre_service_opening_at is not None:
        return (PreServiceMealWaitOption(
            id=(f"pre-service-meal-wait:{service_window.value}:"
                f"{pre_service_opening_at}"),
            kind="pre_service_meal_wait", target_location_id=service_location_code,
            service_window=service_window, service_location_code=service_location_code,
            activity_code=ActivityName.PRE_SERVICE_MEAL_WAIT.value,
            interrupts_activity=interruption, intention_code=intention_name,
            setting=setting,
            reason=(f"{pressure_name.value} pressure is {pressure:.2f}, meeting threshold "
                    f"{threshold:.2f}; the check-in meal schedule shows {service_window.value} "
                    f"opening at simulated second {pre_service_opening_at}, within the configured "
                    f"{pre_service_meal_wait_lead_seconds}-second look-ahead. The restaurant route "
                    f"estimate is {route_duration_estimate} seconds. Choosing this travels and waits "
                    "until opening; it does not place an order or reserve a seat."),
            label=f"Travel to the restaurant and wait for {service_window.value} service to open",
            estimated_duration_seconds=0,
            opening_at=pre_service_opening_at,
            route_duration_estimate_seconds=route_duration_estimate,
        ),)

    same_location = location["id"] == person.location_id
    if definition.local_only and not same_location:
        return ()
    if same_location:
        label = definition.local_label
        option_kind = activity_name.value
        target = None
    else:
        label = definition.remote_label.format(location=location["name"])
        option_kind = "go_to_activity"
        target = location["id"]
    setting_definition = SETTING_DEFINITIONS[setting_name]
    label = f"{label} ({setting_definition.meaning})"
    continuing = (interruption is not None and current_activity_interruptible
                  and interruption.activity_code == activity_name and same_location)
    if continuing:
        option_kind = "continue"
    interrupts_activity = interruption if interruption is not None and not continuing else None
    interruption_reason = (
        f" Selecting this interrupts your current {interruption.activity_code.value} activity and preserves "
        f"{interruption.remaining_seconds} seconds remaining."
        if interrupts_activity is not None else ""
    )
    window = meal_service_windows_for(person, meal_windows, staff_break_windows).get(service_window)
    if window is None:
        raise ValueError(f"No meal service window is defined for {service_window.value!r}")
    meal_reason = (f"; the {window.label.lower()} window is open until "
                   f"{window.end_seconds // 3600:02}:"
                   f"{window.end_seconds % 3600 // 60:02}")
    intention = INTENTION_DEFINITIONS[intention_name]
    option_id = f"continue:{interruption.activity_id}" if continuing else (
        f"{activity_name.value}:{target or location['id']}"
    )
    return (DecisionOption(
        id=option_id, kind=option_kind, target_location_id=target,
        service_window=service_window, service_location_code=service_location_code,
        activity_code=activity_name.value, interrupts_activity=interrupts_activity,
        intention_code=intention_name, setting=setting,
        reason=(f"{pressure_name.value} pressure is {pressure:.2f}, meeting threshold {threshold:.2f}; "
                f"{activity_name.value} is offered in the {setting} setting at {location['name']}, "
                "which this person knows and can reach and access; it pursues "
                f"{intention.label.lower()}" + meal_reason + interruption_reason),
        label=label, estimated_duration_seconds=duration_seconds,
    ),)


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
