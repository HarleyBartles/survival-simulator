"""Typed local and Jev choice providers for frozen decision packets."""

import asyncio
import json
import math
import os
import time

from pydantic import ValidationError

from world.codex import (ChoiceAnswer, DecisionOption, DecisionPacket, DecisionPhaseName,
                         IntentionChoiceOption, MealSeatWaitOption,
                         MealOpportunityDeclineOption,
                         NoticeReadOption, TraitName,
                         PressureDeferralOption,
                         RoomVisitAccessOption,
                         RoomVisitResponseOption, ReceptionInquiryOption, GuestCheckInOption,
                         HousekeepingCleaningResponseActionName,
                         HousekeepingCleaningResponseOption,
                         StaffRoomOfferOption, StaffAccommodationRequestOption,
                         StaffRoomReleaseOption,
                         ReceptionServiceWaitActionName, ReceptionServiceWaitOption,
                         PartyMealCancellationOption, PartyMealProposalOption,
                         PartyMealResponseOption,
                         StaffTaskOfferOption, StaffWorkOption, V3StaffWorkOfferOption)
from world.provider_catalog import (DECISION_PROVIDER_CATALOG,
                                    DECISION_PROVIDER_CHAIN_DEADLINE_SECONDS,
                                    DecisionProviderCode, DecisionProviderEvidence,
                                    DecisionResolutionSource,
                                    ProviderAttempt, ProviderAttemptOutcome,
                                    ProviderUsage, ProviderWinner)
from world.provider_diagnostics import (
    note_provider_fallback_diagnostic_failure,
    schedule_provider_fallback_diagnostic,
)


ROUTES = {
    "typesafe": ("https://api.typesafe.ai/v1/systemone", "jev-latest"),
    "openrouter": ("https://openrouter.ai/api/alpha/decisions", "typesafe/jev-1.13"),
}
MAX_JEV_REQUEST_BYTES = 75_000
DECISION_INSTRUCTIONS = (
    "Given this person's profile, needs, knowledge, situation and current options, choose the one offered option "
    "that best fits them. Options may wait for or leave a reception queue, continue waiting for a meal seat, "
    "start an activity or work, handle a task offer or room-visit response or "
    "access choice, release a personal staff room, or defer one pressure until a scheduled review. "
    "Use each option's stated service window or staff-break context when one is provided; meal availability "
    "otherwise follows the offered choices and current hotel rules. "
    "A pressure deferral leaves the person's "
    "current activity and location unchanged; it does not satisfy the pressure, and the engine will reconsider "
    "it at the stated simulated time. Choose only an offered option ID. The engine has checked its eligibility "
    "and mechanics."
)


class DecisionError(Exception):
    def __init__(self, code, message, *, retryable=False, provider_evidence=None):
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.provider_evidence = provider_evidence


def build_decision_body(packet, model):
    """Build the unchanged typed packet and criteria shared by Jev and local System One."""
    packet = DecisionPacket.model_validate(packet)
    criteria = {}
    for option in packet.options:
        if isinstance(option, IntentionChoiceOption):
            definition = packet.intention_definitions[option.intention_code]
            description = [f"Goal: {definition.label}.", definition.meaning,
                           option.label, f"Eligible because: {option.reason}",
                           f"There are {len(option.feasible_action_ids)} currently feasible paths. "
                           "Choose the goal only; its concrete action choices follow in a fresh decision."]
        elif isinstance(option, MealOpportunityDeclineOption):
            window = packet.meal_service_windows.get(option.service_window)
            if window is None:
                raise DecisionError("unsupported_option_contract",
                                    "The meal opportunity pass has no matching service window")
            reason = option.reason.rstrip(".")
            meaning = window.meaning.rstrip(".")
            description = [f"Meal opportunity: pass on the current {window.label.lower()} window.",
                           option.label, f"Eligible because: {reason}.",
                           f"Service window: {window.label}. {meaning}.",
                           "Passing declines this offered opportunity; it does not order food "
                           "or change hunger or thirst."]
        elif isinstance(option, MealSeatWaitOption):
            wait = packet.meal_seat_wait
            patience_definition = packet.trait_definitions[TraitName.PATIENCE]
            patience = packet.person.traits[TraitName.PATIENCE.value]
            description = ["Purposeful wait: keep waiting for a meal seat for the current meal-seeking intention.",
                           option.label, f"Eligible because: {option.reason}",
                           (f"Patience is a stable 0-1 tolerance trait: 0 is {patience_definition.zero}; "
                            f"1 is {patience_definition.one}. This person's patience is {patience:.2f}. "
                            f"The bounded wait budget maps patience to {wait.policy.minimum_seconds:,} through "
                            f"{wait.policy.maximum_seconds:,} simulated seconds; this request's budget is "
                            f"{wait.deadline_at - wait.requested_at:,} seconds"),
                           f"This wait ends no later than simulated second {option.deadline_at}."]
        elif isinstance(option, NoticeReadOption):
            description = ["Communication: choose whether to check the reception information board.",
                           option.label, f"Eligible because: {option.reason}",
                           f"Estimated reading time: {option.estimated_duration_seconds} simulated seconds.",
                           "The wording and any notice content are not known until the reader reaches the board."]
        elif isinstance(option, StaffWorkOption):
            definition = packet.staff_work_definitions[option.task_code]
            description = [f"Work: {definition.meaning}", option.label,
                           f"Task action: {option.action.value}",
                           f"Eligible because: {option.reason}",
                           f"Estimated duration: {option.estimated_duration_seconds} simulated seconds"]
        elif isinstance(option, GuestCheckInOption):
            description = ["Guest reception: choose whether to request check-in or remain in the lobby.",
                           option.label, f"Eligible because: {option.reason}"]
            if option.action == "request":
                description.append(
                    "Requesting check-in starts a bounded wait. It does not assign or reveal a room; "
                    "an eligible Receptionist must separately accept and communicate the assignment."
                )
            else:
                description.append(
                    f"This leaves the guest in the lobby without requesting service until simulated "
                    f"second {option.review_at}, when they may reconsider."
                )
        elif isinstance(option, PressureDeferralOption):
            pressure = packet.pressure_definitions[option.pressure]
            description = [
                f"Pressure: {pressure.meaning}.",
                option.label,
                f"Eligible because: {option.reason}",
                f"This postpones this pressure only until simulated second {option.review_at}; "
                "the person stays where they are and their current activity is unchanged.",
            ]
        elif isinstance(option, StaffTaskOfferOption):
            definition = packet.staff_work_definitions[option.task_code]
            recipient = next((item for item in packet.direct_reports
                              if item.id == option.target_person_id), None)
            recipient_name = recipient.name if recipient else packet.person.name
            description = [f"Work: {definition.meaning}", option.label,
                           f"Task action: {option.action.value}",
                           f"Recipient: {recipient_name}",
                           f"Eligible because: {option.reason}",
                           f"Estimated duration: {option.estimated_duration_seconds} simulated seconds"]
            if option.target_location_name is not None:
                description.insert(3, f"Task location: {option.target_location_name} ({option.target_location_id})")
            supervisor = packet.person.staff_profile.reports_to if packet.person.staff_profile else None
            if option.offered_by_person_id and supervisor and supervisor.id == option.offered_by_person_id:
                description.append(f"Offered by: {supervisor.name}")
            if option.offer_expires_at is not None:
                description.append(f"Offer expires at simulated second {option.offer_expires_at}")
        elif isinstance(option, V3StaffWorkOfferOption):
            action = option.action.value.replace("_", " ")
            description = [f"Work offer: {action} {option.label}.",
                           f"Eligible because: {option.reason}",
                           f"Estimated duration: {option.estimated_duration_seconds} simulated seconds"]
            if option.target_person_name:
                description.append(f"Recipient: {option.target_person_name} ({option.target_job_code.value})")
            if option.offered_by_person_name:
                description.append(f"Offered by: {option.offered_by_person_name}")
            if option.target_location_name:
                description.append(f"Task location: {option.target_location_name} ({option.target_location_id})")
            if option.communicated_facts:
                details = "; ".join(
                    f"{name.replace('_', ' ')}: {value}"
                    for name, value in sorted(option.communicated_facts.items())
                )
                description.append(f"Facts communicated with this offer: {details}")
        elif isinstance(option, ReceptionInquiryOption):
            description = ["Reception inquiry: travel to reception to ask the offered question.",
                           option.label, f"Eligible because: {option.reason}",
                           "The request enters the reception queue only after physical arrival.",
                           "Do not infer or provide the answer before a receptionist delivers it."]
        elif isinstance(option, ReceptionServiceWaitOption):
            description = ["Reception queue: choose whether to keep waiting for this request or leave.",
                           option.label, f"Eligible because: {option.reason}",
                           "Leaving closes this queue attempt and preserves the unanswered question."]
        elif isinstance(option, StaffAccommodationRequestOption):
            description = ["Staff accommodation request: travel to staffed reception to ask about a personal room.",
                           option.label, f"Eligible because: {option.reason}",
                           "The engine will check availability after reception serves the request."]
        elif isinstance(option, StaffRoomOfferOption):
            action = ("Accept" if option.action.value == "accept" else "Decline")
            description = [f"Staff room offer: {action} the room {option.room_code} offered to you by reception.",
                           option.label, f"Eligible because: {option.reason}",
                           "Only acceptance grants your personal room permission, after an availability recheck."]
        elif isinstance(option, StaffRoomReleaseOption):
            description = ["Personal staff room: choose whether to release the exclusive room currently granted to you.",
                           option.label, f"Eligible because: {option.reason}",
                           "Release ends your personal room permission immediately. If you need a room later, "
                           "you must make a new eligible request through reception."]
        elif isinstance(option, RoomVisitResponseOption):
            description = ["A housekeeping request is waiting at this guest's room.",
                           option.label, f"Eligible because: {option.reason}",
                           "This response applies only to the person who received the request."]
        elif isinstance(option, HousekeepingCleaningResponseOption):
            if option.action == HousekeepingCleaningResponseActionName.ASK_TO_LEAVE:
                outcome = ("Ask the housekeeper to stop and leave. They remain in the room while taking the "
                           "exit route; the room stays unavailable until the exit boundary completes.")
            else:
                outcome = ("Let the housekeeper finish the current cleaning. The room stays unavailable "
                           "until the cleaning boundary completes.")
            description = ["A housekeeper is currently cleaning this guest's occupied room.",
                           option.label, f"Eligible because: {option.reason}", outcome]
        elif isinstance(option, RoomVisitAccessOption):
            description = ["A housekeeping access request reached its deadline without permission to enter.",
                           option.label, f"Eligible because: {option.reason}",
                           "This does not say whether any individual occupant responded.",
                           "Actual room occupancy remains unknown until the work key is used."]
        elif isinstance(option, PartyMealProposalOption):
            window = packet.meal_service_windows[option.service_window]
            description = ["Party meal proposal: invite eligible members of your known party to join a meal.",
                           option.label, f"Eligible because: {option.reason}",
                           f"Service window: {window.label}, opening at simulated second {option.opening_at}.",
                           f"Invitees: {len(option.invitee_ids)} party members.",
                           "Each invitee decides individually. This choice sends invitations only; it does not "
                           "reserve a table, create a meal order, or require anyone to eat."]
        elif isinstance(option, PartyMealResponseOption):
            invitation = next((item for item in packet.party_meal_invitations
                               if item.invitation_id == option.invitation_id), None)
            if invitation is None:
                raise DecisionError("unsupported_option_contract",
                                    "The party-meal response has no matching invitation context")
            response = {
                "accept": "Accept",
                "decline": "Decline",
                "withdraw": "Withdraw your acceptance of",
            }[option.action.value]
            window = packet.meal_service_windows[invitation.service_window]
            description = [f"Party meal invitation: {response} {invitation.initiator_name}'s invitation "
                           f"for {window.label.lower()}, opening at simulated second {invitation.opening_at}.",
                           option.label, f"Eligible because: {option.reason}",
                           "This changes only your invitation response. Your own later choice determines "
                           "whether you eat; this does not reserve a table or create a meal order."]
        elif isinstance(option, PartyMealCancellationOption):
            description = ["Party meal cancellation: cancel your shared plan and notify its invitees.",
                           option.label, f"Eligible because: {option.reason}",
                           "Pending invitations end. Invitees still choose individually whether to eat. "
                           "This action does not reserve a table or create a meal order."]
        elif isinstance(option, DecisionOption):
            setting = packet.setting_definitions.get(option.setting)
            intention = packet.intention_definitions[option.intention_code]
            description = [f"Purpose: {intention.label}. {intention.meaning}", option.label,
                           f"Eligible because: {option.reason}"]
            if setting is not None:
                description.append(f"Setting: {setting.meaning}")
            if option.service_window is not None:
                window = packet.meal_service_windows.get(option.service_window)
                if window is not None:
                    description.append(f"Meal service window: {window.label}. {window.meaning}")
                if option.service_location_code is not None:
                    description.append(f"Meal service location: {option.service_location_code}")
            description.append(f"Estimated duration: {option.estimated_duration_seconds} simulated seconds")
            if option.expected_wake_at is not None:
                description.append(
                    f"Predicted wake time: simulated second {option.expected_wake_at} "
                    f"({option.expected_wake_label}). This is a forecast, not an alarm or guarantee."
                )
                description.append(f"Travel to the assigned bedroom: {option.travel_seconds} simulated seconds.")
        else:
            raise DecisionError("unsupported_option_contract",
                                "This typed decision option has no provider criteria mapping")
        criteria[option.id] = ". ".join(description)
    instructions = DECISION_INSTRUCTIONS
    if packet.decision_envelope is not None:
        if packet.decision_envelope.phase == DecisionPhaseName.INTENTION:
            instructions = ("Choose one currently feasible goal for this person. These are distinct outcomes, "
                            "not concrete actions or destinations. Choose only an offered option ID; the engine "
                            "will freeze the selected goal's feasible actions in a fresh, causally linked decision.")
        elif packet.decision_envelope.phase == DecisionPhaseName.COMPETING:
            instructions = (
                "Choose the one offered action that best fits this person's current pressures and situation. "
                "The listed food, rest and deferral alternatives are all feasible; they are not forced. "
                "Choose only an offered option ID."
            )
        elif packet.decision_envelope.active_intention:
            active = packet.intention_definitions[
                next(key for key in packet.intention_definitions
                     if key.value == packet.decision_envelope.active_intention)
            ]
            instructions = (f"Choose one currently feasible action for the active goal {active.label}. "
                            "Choose only an offered action option ID. The engine has checked its eligibility and mechanics.")
    body = {
        "model": model,
        "state": packet.model_dump(mode="json", exclude={"options", "presentation"}),
        "questions": {packet.request_id: {
            "type": "choice",
            "instructions": instructions,
            "criteria": criteria,
        }},
    }
    if packet.presentation is not None:
        body["state"]["presentation"] = packet.presentation
    return body, criteria


class ScriptedProvider:
    """Deterministic choice provider used for mechanics and replay checks."""

    name = "scripted"

    def choose(self, packet: DecisionPacket) -> tuple[ChoiceAnswer, dict]:
        pressure_values = packet.person.needs
        pressure_order = sorted(pressure_values.items(), key=lambda item: (-item[1], item[0]))
        rank = {name: index for index, (name, _) in enumerate(pressure_order)}
        if packet.decision_envelope and packet.decision_envelope.phase == DecisionPhaseName.INTENTION:
            candidates = [option for option in packet.options if isinstance(option, IntentionChoiceOption)]
            selected = max(
                candidates,
                key=lambda item: (
                    pressure_values.get(
                        (packet.intention_definitions[item.intention_code].pressure.value
                         if packet.intention_definitions[item.intention_code].pressure else ""), 0),
                    item.id,
                ),
            )
        else:
            activity_options = [option for option in packet.options if isinstance(option, DecisionOption)]
            if activity_options:
                selected = max(
                    activity_options,
                    key=lambda item: (
                        pressure_values.get(packet.intention_definitions[item.intention_code].pressure.value, 0),
                        -rank.get(packet.intention_definitions[item.intention_code].pressure.value, 100),
                        item.id,
                    ),
                )
            else:
                selected = min(packet.options, key=lambda item: (
                    0 if isinstance(item, ReceptionServiceWaitOption)
                    and item.action == ReceptionServiceWaitActionName.WAIT else
                    0 if isinstance(item, StaffWorkOption) else
                    0 if isinstance(item, RoomVisitResponseOption) and item.action.value == "allow" else
                    0 if isinstance(item, RoomVisitAccessOption) and item.action.value == "leave" else
                    2 if isinstance(item, StaffRoomReleaseOption) else 1,
                    item.id,
                ))
        evidence = {"provider": self.name, "model": "stable-pressure-policy", "attempts": 0,
                    "selected_option": selected.id}
        return ChoiceAnswer(request_id=packet.request_id, option_id=selected.id,
                            provider=self.name, model="stable-pressure-policy"), evidence


class JevProvider:
    name = "jev"

    def __init__(self, route=None, model=None, api_key=None, timeout=30, transport=None):
        self.route = route or os.environ.get("JEV_ROUTE", "openrouter")
        if self.route not in ROUTES:
            raise DecisionError("invalid_configuration", "JEV_ROUTE must select typesafe or openrouter")
        self.endpoint, default_model = ROUTES[self.route]
        self.model = model or os.environ.get("JEV_MODEL") or default_model
        self.timeout = timeout
        self.transport = transport
        env_key = "TYPESAFE_API_KEY" if self.route == "typesafe" else "OPENROUTER_API_KEY"
        self.api_key = api_key or os.environ.get(env_key) or os.environ.get("JEV_API_KEY", "")
        if not self.api_key:
            raise DecisionError("authentication", f"{env_key} or JEV_API_KEY is not configured")

    async def choose(self, packet: DecisionPacket) -> tuple[ChoiceAnswer, dict]:
        import httpx

        packet = DecisionPacket.model_validate(packet)
        body, criteria = build_decision_body(packet, self.model)
        encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
        if len(encoded) > MAX_JEV_REQUEST_BYTES:
            raise DecisionError("context_limit", "Frozen decision packet exceeds 75 KB")
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        attempts = 0
        payload = None
        async with httpx.AsyncClient(transport=self.transport, follow_redirects=False) as client:
            for attempts in range(1, 4):
                submission_started = time.perf_counter()
                from world.provider_attempt_history import start_current_submission
                submission_id = await start_current_submission(provider=self.name, model=self.model)
                try:
                    response = await client.post(self.endpoint, json=body, headers=headers, timeout=self.timeout)
                except asyncio.CancelledError:
                    from world.provider_attempt_history import finish_current_submission_ambiguously_after_cancel
                    await finish_current_submission_ambiguously_after_cancel(
                        submission_id, provider=self.name,
                        elapsed_ms=int((time.perf_counter() - submission_started) * 1_000),
                    )
                    raise
                except httpx.HTTPError as error:
                    from world.provider_attempt_history import finish_current_submission
                    await finish_current_submission(
                        submission_id, provider=self.name,
                        status="ambiguous",
                        error_code="ambiguous_provider_outcome",
                        elapsed_ms=int((time.perf_counter() - submission_started) * 1_000),
                    )
                    raise DecisionError("ambiguous_provider_outcome",
                                        "Jev delivery is unknown; automatic retry is unsafe") from error
                if response.status_code == 200:
                    try:
                        payload = response.json()
                    except (ValueError, json.JSONDecodeError) as error:
                        from world.provider_attempt_history import finish_current_submission
                        await finish_current_submission(
                            submission_id, provider=self.name, status="invalid_response",
                            error_code="invalid_response",
                            elapsed_ms=int((time.perf_counter() - submission_started) * 1_000),
                        )
                        raise DecisionError("invalid_answer", "Jev returned unreadable JSON") from error
                    break
                from world.provider_attempt_history import finish_current_submission
                await finish_current_submission(
                    submission_id, provider=self.name, status="provider_error",
                    error_code="provider_unavailable" if response.status_code in (
                        429, 500, 502, 503, 504, 524, 529,
                    ) else "provider_error",
                    elapsed_ms=int((time.perf_counter() - submission_started) * 1_000),
                )
                if response.status_code in (429, 500, 502, 503, 504, 524, 529) and attempts < 3:
                    await asyncio.sleep(0.05 * 2 ** (attempts - 1))
                    continue
                if response.status_code in (401, 403):
                    raise DecisionError("authentication", f"Jev authentication failed (HTTP {response.status_code})")
                retryable = response.status_code in (429, 500, 502, 503, 504, 524, 529)
                raise DecisionError("provider_unavailable", f"Jev request failed (HTTP {response.status_code})",
                                    retryable=retryable)
        if payload is None:
            raise DecisionError("provider_unavailable", "Jev returned no response")
        submission_id = locals().get("submission_id")
        submission_started = locals().get("submission_started", time.perf_counter())
        try:
            model = payload["model"]
            usage = payload["usage"]
            answers = payload["answers"]
            answer = answers[packet.request_id]
            option_id = answer["choice"]
            probabilities = answer["probabilities"]
            if (not isinstance(model, str) or not model or not isinstance(usage, dict)
                    or set(answers) != {packet.request_id} or answer["type"] != "choice"
                    or option_id not in criteria or set(probabilities) != set(criteria)
                    or not all(isinstance(value, (float, int)) and not isinstance(value, bool)
                               and 0 <= value <= 1 for value in probabilities.values())
                    or abs(sum(probabilities.values()) - 1) > 0.01):
                raise ValueError("choice answer does not match the frozen options")
            typed = ChoiceAnswer(request_id=packet.request_id, option_id=option_id, provider=self.name,
                                 model=model, probabilities=probabilities, usage=usage)
        except (KeyError, TypeError, ValueError, ValidationError) as error:
            from world.provider_attempt_history import finish_current_submission
            await finish_current_submission(
                submission_id, provider=self.name, status="invalid_response",
                error_code="invalid_response",
                elapsed_ms=int((time.perf_counter() - submission_started) * 1_000),
            )
            raise DecisionError("invalid_answer", "Jev returned an invalid choice distribution") from error
        from world.provider_attempt_history import finish_current_submission
        await finish_current_submission(
            submission_id, provider=self.name, status="answered",
            elapsed_ms=int((time.perf_counter() - submission_started) * 1_000),
            input_tokens=usage.get("input_tokens") if isinstance(usage, dict) else None,
            output_tokens=usage.get("output_tokens") if isinstance(usage, dict) else None,
        )
        evidence = {"provider": self.name, "route": self.route, "model": model,
                    "attempts": attempts, "usage": usage, "response": payload,
                    "question": body["questions"]}
        return typed, evidence


class SystemOneProvider:
    """Local Ollama d1 provider, admitted only for the exact measured serving profile."""

    name = DecisionProviderCode.SYSTEM_ONE.value

    def __init__(self, base_url=None, model=None, timeout=None, transport=None, tokenizer_path=None):
        from django.conf import settings

        self.base_url = (base_url or settings.SYSTEM_ONE_OLLAMA_BASE_URL).rstrip("/")
        self.model = model or settings.SYSTEM_ONE_MODEL
        definition = DECISION_PROVIDER_CATALOG[DecisionProviderCode.SYSTEM_ONE]
        self.timeout = float(timeout if timeout is not None else definition.per_attempt_timeout_seconds)
        self.transport = transport
        self.tokenizer_path = tokenizer_path
        self._profile_verified = False

    async def _json(self, client, method, path, *, json_body=None, track_inference=False):
        import httpx

        submission_started = time.perf_counter()
        submission_id = None
        if track_inference:
            from world.provider_attempt_history import start_current_submission
            submission_id = await start_current_submission(provider=self.name, model=self.model)
        try:
            response = await client.request(method, f"{self.base_url}{path}", json=json_body,
                                            timeout=self.timeout)
        except asyncio.CancelledError:
            if track_inference:
                from world.provider_attempt_history import finish_current_submission_ambiguously_after_cancel
                await finish_current_submission_ambiguously_after_cancel(
                    submission_id, provider=self.name,
                    elapsed_ms=int((time.perf_counter() - submission_started) * 1_000),
                )
            raise
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            if track_inference:
                from world.provider_attempt_history import finish_current_submission
                await finish_current_submission(
                    submission_id, provider=self.name,
                    status="cancelled_before_send", error_code="network",
                    elapsed_ms=int((time.perf_counter() - submission_started) * 1_000),
                )
                raise DecisionError("local_unavailable", "Local System One could not be reached",
                                    retryable=True) from error
            raise DecisionError("local_unavailable", "Local System One endpoint is unavailable",
                                retryable=True) from error
        except httpx.HTTPError as error:
            if track_inference:
                from world.provider_attempt_history import finish_current_submission
                await finish_current_submission(
                    submission_id, provider=self.name, status="ambiguous",
                    error_code="ambiguous_provider_outcome",
                    elapsed_ms=int((time.perf_counter() - submission_started) * 1_000),
                )
                raise DecisionError("ambiguous_provider_outcome",
                                    "Local decision delivery is unknown; automatic retry is unsafe") from error
            raise DecisionError("local_unavailable", "Local System One endpoint is unavailable",
                                retryable=True) from error
        try:
            payload = response.json()
        except (ValueError, json.JSONDecodeError) as error:
            if track_inference:
                from world.provider_attempt_history import finish_current_submission
                await finish_current_submission(
                    submission_id, provider=self.name, status="invalid_response",
                    error_code="invalid_response",
                    elapsed_ms=int((time.perf_counter() - submission_started) * 1_000),
                )
            raise DecisionError("local_invalid_response", "Ollama returned unreadable JSON") from error
        if response.status_code >= 400:
            if track_inference:
                from world.provider_attempt_history import finish_current_submission
                await finish_current_submission(
                    submission_id, provider=self.name, status="provider_error",
                    error_code="provider_unavailable" if response.status_code in (429, 500, 502, 503, 504)
                    else "provider_error",
                    elapsed_ms=int((time.perf_counter() - submission_started) * 1_000),
                )
            message = str(payload.get("error", "")) if isinstance(payload, dict) else ""
            lowered = message.casefold()
            if "exceeds the available context size" in lowered or "context length" in lowered:
                raise DecisionError("local_context_limit", "Local System One refused the admitted context")
            if response.status_code == 404 and "model" in lowered:
                raise DecisionError("local_model_missing", "The configured local System One model is missing")
            if response.status_code in (429, 500, 502, 503, 504):
                raise DecisionError("local_unavailable", f"Local System One request failed (HTTP {response.status_code})",
                                    retryable=True)
            raise DecisionError("local_provider_error", f"Local System One request failed (HTTP {response.status_code})")
        return (payload, submission_id, submission_started) if track_inference else payload

    async def _verify_profile(self, client):
        from world.systemone_context import verify_context_profile

        version_data = await self._json(client, "GET", "/api/version")
        tags_data = await self._json(client, "GET", "/api/tags")
        show_data = await self._json(client, "POST", "/api/show", json_body={"model": self.model})
        version = version_data.get("version") if isinstance(version_data, dict) else None
        tags = tags_data.get("models") if isinstance(tags_data, dict) else None
        if not isinstance(tags, list):
            raise DecisionError("local_context_unverified", "Ollama did not provide its installed model catalog")
        tag = next((item for item in tags
                    if isinstance(item, dict) and item.get("name") == self.model), None)
        if tag is None:
            raise DecisionError("local_model_missing", "The pinned System One model is not installed")
        model_info = show_data.get("model_info") if isinstance(show_data, dict) else None
        template = model_info.get("tokenizer.chat_template.systemone") if isinstance(model_info, dict) else None
        try:
            verify_context_profile(model=tag.get("name"), model_digest=tag.get("digest"),
                                   template=template,
                                   context_tokens=show_data.get("serving_context_length") if isinstance(show_data, dict) else None,
                                   version=version)
        except (AttributeError, TypeError) as error:
            raise DecisionError("local_context_unverified", "Ollama did not provide the verified model profile") from error
        if self.model != tag.get("name"):
            raise DecisionError("local_model_unsupported", "Configured System One model is outside the verified profile")

    async def choose(self, packet: DecisionPacket) -> tuple[ChoiceAnswer, dict]:
        import httpx

        from world.systemone_context import (OUTPUT_RESERVE_TOKENS, VERIFIED_CONTEXT_TOKENS,
                                             count_prompt_tokens)
        from django.conf import settings

        packet = DecisionPacket.model_validate(packet)
        definition = DECISION_PROVIDER_CATALOG[DecisionProviderCode.SYSTEM_ONE]
        if (settings.SYSTEM_ONE_EXPECTED_CONTEXT_TOKENS != VERIFIED_CONTEXT_TOKENS
                or settings.SYSTEM_ONE_OUTPUT_RESERVE_TOKENS != OUTPUT_RESERVE_TOKENS):
            raise DecisionError("local_context_unverified", "Configured local context policy is outside the verified profile")
        if not definition.minimum_choices <= len(packet.options) <= definition.maximum_choices:
            raise DecisionError("local_choice_limit", "Local System One supports 2 to 26 choices")
        if self.model != definition.model:
            raise DecisionError("local_model_unsupported", "Configured local model is outside the verified profile")
        body, criteria = build_decision_body(packet, self.model)
        try:
            prompt_tokens = count_prompt_tokens(body, path=self.tokenizer_path)
        except DecisionError:
            raise
        if prompt_tokens + OUTPUT_RESERVE_TOKENS > VERIFIED_CONTEXT_TOKENS:
            raise DecisionError("local_context_limit", "Frozen decision packet exceeds the verified local context")

        async with httpx.AsyncClient(transport=self.transport, follow_redirects=False) as client:
            if not self._profile_verified:
                await self._verify_profile(client)
                self._profile_verified = True
            payload, submission_id, submission_started = await self._json(
                client, "POST", "/v1/systemone", json_body=body, track_inference=True,
            )
        try:
            model = payload["model"]
            usage_data = payload["usage"]
            answers = payload["answers"]
            answer = answers[packet.request_id]
            option_id = answer["choice"]
            probabilities = answer["probabilities"]
            confidence = answer["confidence"]
            input_tokens = usage_data["input_tokens"]
            output_tokens = usage_data["output_tokens"]
            if (model != self.model or set(answers) != {packet.request_id}
                    or answer["type"] != "choice" or option_id not in criteria
                    or set(probabilities) != set(criteria)
                    or not all(isinstance(value, (float, int)) and not isinstance(value, bool)
                               and math.isfinite(value) and 0 <= value <= 1
                               for value in probabilities.values())
                    or abs(sum(probabilities.values()) - 1) > 0.01
                    or not isinstance(confidence, (int, float)) or isinstance(confidence, bool)
                    or not math.isfinite(confidence) or not 0 <= confidence <= 1
                    or not isinstance(input_tokens, int) or isinstance(input_tokens, bool) or input_tokens < 0
                    or not isinstance(output_tokens, int) or isinstance(output_tokens, bool) or output_tokens < 0
                    or input_tokens != prompt_tokens):
                raise ValueError("choice answer does not match the verified local request")
            usage = {"input_tokens": input_tokens, "output_tokens": output_tokens}
            typed = ChoiceAnswer(request_id=packet.request_id, option_id=option_id, provider=self.name,
                                 model=model, probabilities=probabilities, usage=usage)
        except (KeyError, TypeError, ValueError, ValidationError) as error:
            from world.provider_attempt_history import finish_current_submission
            await finish_current_submission(
                submission_id, provider=self.name, status="invalid_response",
                error_code="invalid_response",
                elapsed_ms=int((time.perf_counter() - submission_started) * 1_000),
            )
            raise DecisionError("invalid_answer", "Local System One returned an invalid choice distribution") from error
        from world.provider_attempt_history import finish_current_submission
        await finish_current_submission(
            submission_id, provider=self.name, status="answered",
            elapsed_ms=int((time.perf_counter() - submission_started) * 1_000),
            input_tokens=input_tokens, output_tokens=output_tokens,
        )
        evidence = {"provider": self.name, "model": model, "usage": usage,
                    "confidence": confidence, "prompt_tokens": prompt_tokens}
        return typed, evidence


def _usage_for_answer(answer):
    usage = answer.usage if isinstance(answer.usage, dict) else {}
    input_tokens = usage.get("input_tokens")
    output_tokens = usage.get("output_tokens", 0)
    if (not isinstance(input_tokens, int) or isinstance(input_tokens, bool) or input_tokens < 0
            or not isinstance(output_tokens, int) or isinstance(output_tokens, bool) or output_tokens < 0):
        return None
    return ProviderUsage(input_tokens=input_tokens, output_tokens=output_tokens)


def _attempt_outcome_for_error(error_code):
    if error_code in {"local_context_limit", "context_limit"}:
        return ProviderAttemptOutcome.CONTEXT_LIMIT
    if error_code in {"local_context_unverified"}:
        return ProviderAttemptOutcome.CONTEXT_UNVERIFIED
    if error_code in {"local_model_missing"}:
        return ProviderAttemptOutcome.MODEL_MISSING
    if error_code in {"local_version_unsupported"}:
        return ProviderAttemptOutcome.UNSUPPORTED_VERSION
    if error_code in {"local_model_unsupported", "local_template_unsupported"}:
        return ProviderAttemptOutcome.UNSUPPORTED_PROFILE
    if error_code in {"local_choice_limit"}:
        return ProviderAttemptOutcome.CHOICE_LIMIT
    if error_code in {"invalid_answer", "local_invalid_response"}:
        return ProviderAttemptOutcome.INVALID_ANSWER
    if error_code == "provider_deadline_exceeded":
        return ProviderAttemptOutcome.DEADLINE_EXCEEDED
    return ProviderAttemptOutcome.UNAVAILABLE


class SystemOneWithJevFallback:
    """Run local d1 first, then hosted Jev on the same frozen packet within one deadline."""

    name = DecisionProviderCode.SYSTEM_ONE.value

    def __init__(self, local_provider=None, hosted_provider=None, hosted_factory=None, deadline_seconds=None):
        definition = DECISION_PROVIDER_CATALOG[DecisionProviderCode.SYSTEM_ONE]
        self.local_provider = local_provider or SystemOneProvider()
        self.hosted_provider = hosted_provider
        self.hosted_factory = hosted_factory or JevProvider
        self.deadline_seconds = (deadline_seconds if deadline_seconds is not None
                                 else DECISION_PROVIDER_CHAIN_DEADLINE_SECONDS)
        self.local_attempt_limit = definition.maximum_attempts

    def _failure(self, error, attempts):
        evidence = DecisionProviderEvidence(
            requested_provider=DecisionProviderCode.SYSTEM_ONE,
            attempts=attempts,
            winner=None,
        ).model_dump(mode="json")
        return DecisionError(error.code, str(error), retryable=error.retryable,
                             provider_evidence=evidence)

    def _record_failure(self, attempts, provider, started, error):
        usage = None
        attempts.append(ProviderAttempt(
            provider=provider,
            model=getattr(self.local_provider if provider == DecisionProviderCode.SYSTEM_ONE
                          else self.hosted_provider, "model", None),
            outcome=_attempt_outcome_for_error(error.code),
            elapsed_ms=max(0, int((time.perf_counter() - started) * 1_000)),
            error_code=error.code,
            usage=usage,
        ))

    def _record_success(self, attempts, provider, answer, started):
        usage = _usage_for_answer(answer)
        attempt = ProviderAttempt(
            provider=provider,
            model=answer.model,
            outcome=ProviderAttemptOutcome.ANSWERED,
            elapsed_ms=max(0, int((time.perf_counter() - started) * 1_000)),
            usage=usage,
            probabilities=answer.probabilities,
        )
        attempts.append(attempt)
        return usage

    async def choose(self, packet: DecisionPacket) -> tuple[ChoiceAnswer, dict]:
        packet = DecisionPacket.model_validate(packet)
        try:
            result = await self._choose_with_deadline(packet)
        except DecisionError as error:
            self._schedule_fallback_diagnostic(packet, error.provider_evidence, None)
            raise
        answer, evidence = result
        self._schedule_fallback_diagnostic(packet, evidence, answer)
        return result

    def _schedule_fallback_diagnostic(self, packet, evidence, answer):
        if not isinstance(evidence, dict):
            return
        attempts = evidence.get("attempts")
        if not isinstance(attempts, list) or not any(
                isinstance(item, dict) and item.get("provider") == DecisionProviderCode.JEV.value
                for item in attempts):
            return
        try:
            schedule_provider_fallback_diagnostic(packet, evidence, answer)
        except Exception:
            note_provider_fallback_diagnostic_failure()

    async def _choose_with_deadline(self, packet: DecisionPacket) -> tuple[ChoiceAnswer, dict]:
        if len(packet.options) == 1:
            option = packet.options[0]
            probabilities = {option.id: 1.0}
            model = getattr(self.local_provider, "model", None)
            answer = ChoiceAnswer(
                request_id=packet.request_id, option_id=option.id,
                provider=DecisionProviderCode.SYSTEM_ONE.value, model=model,
                probabilities=probabilities,
            )
            evidence = DecisionProviderEvidence(
                requested_provider=DecisionProviderCode.SYSTEM_ONE,
                attempts=[],
                winner=ProviderWinner(provider=DecisionProviderCode.SYSTEM_ONE,
                                      model=model, probabilities=probabilities),
                resolution=DecisionResolutionSource.ENGINE_SOLE_OPTION,
            )
            return answer, evidence.model_dump(mode="json")
        attempts = []
        active_provider = None
        active_started = None
        active_model = None
        last_error = None
        try:
            async with asyncio.timeout(self.deadline_seconds):
                for attempt_number in range(1, self.local_attempt_limit + 1):
                    active_provider = DecisionProviderCode.SYSTEM_ONE
                    active_started = time.perf_counter()
                    active_model = getattr(self.local_provider, "model", None)
                    try:
                        answer, _ = await self.local_provider.choose(packet)
                    except DecisionError as error:
                        last_error = error
                        self._record_failure(attempts, DecisionProviderCode.SYSTEM_ONE,
                                             active_started, error)
                        active_started = None
                        if error.code == "ambiguous_provider_outcome":
                            raise self._failure(error, attempts) from error
                        if attempt_number < self.local_attempt_limit and (
                                error.retryable or error.code in {"invalid_answer", "local_invalid_response"}):
                            continue
                        break
                    else:
                        usage = self._record_success(attempts, DecisionProviderCode.SYSTEM_ONE,
                                                     answer, active_started)
                        winner = ProviderWinner(provider=DecisionProviderCode.SYSTEM_ONE,
                                                model=answer.model, usage=usage,
                                                probabilities=answer.probabilities)
                        evidence = DecisionProviderEvidence(
                            requested_provider=DecisionProviderCode.SYSTEM_ONE,
                            attempts=attempts, winner=winner,
                        )
                        return answer, evidence.model_dump(mode="json")

                try:
                    hosted_provider = self.hosted_provider or self.hosted_factory()
                    self.hosted_provider = hosted_provider
                except DecisionError as error:
                    self._record_failure(attempts, DecisionProviderCode.JEV, time.perf_counter(), error)
                    raise self._failure(error, attempts) from error

                active_provider = DecisionProviderCode.JEV
                active_started = time.perf_counter()
                active_model = getattr(hosted_provider, "model", None)
                try:
                    answer, _ = await hosted_provider.choose(packet)
                except DecisionError as error:
                    last_error = error
                    self._record_failure(attempts, DecisionProviderCode.JEV, active_started, error)
                    active_started = None
                    raise self._failure(error, attempts) from error
                usage = self._record_success(attempts, DecisionProviderCode.JEV, answer, active_started)
                winner = ProviderWinner(provider=DecisionProviderCode.JEV,
                                        model=answer.model, usage=usage,
                                        probabilities=answer.probabilities)
                evidence = DecisionProviderEvidence(
                    requested_provider=DecisionProviderCode.SYSTEM_ONE,
                    attempts=attempts, winner=winner,
                )
                return answer, evidence.model_dump(mode="json")
        except TimeoutError as error:
            if active_started is not None and active_provider is not None:
                attempts.append(ProviderAttempt(
                    provider=active_provider,
                    model=active_model,
                    outcome=ProviderAttemptOutcome.DEADLINE_EXCEEDED,
                    elapsed_ms=max(0, int((time.perf_counter() - active_started) * 1_000)),
                    error_code="provider_deadline_exceeded",
                ))
            deadline_error = DecisionError(
                "provider_deadline_exceeded", "The local and hosted provider chain exceeded its deadline",
            )
            raise self._failure(deadline_error, attempts) from error
        if last_error is not None:
            raise self._failure(last_error, attempts)
        raise DecisionError("provider_unavailable", "No decision provider completed the request",
                            provider_evidence=DecisionProviderEvidence(
                                requested_provider=DecisionProviderCode.SYSTEM_ONE,
                                attempts=attempts, winner=None,
                            ).model_dump(mode="json"))


def provider_for(name):
    if name == DecisionProviderCode.SCRIPTED:
        return ScriptedProvider()
    if name == DecisionProviderCode.SYSTEM_ONE:
        return SystemOneWithJevFallback(local_provider=SystemOneProvider())
    if name == DecisionProviderCode.JEV:
        return JevProvider()
    raise DecisionError("invalid_provider", "Provider must be selected from the decision provider catalog")
