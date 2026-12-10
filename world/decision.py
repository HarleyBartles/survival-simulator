"""Typed local and Jev choice providers for frozen decision packets."""

import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import ValidationError

from world.codex import (ChoiceAnswer, DecisionOption, DecisionPacket, RoomVisitAccessOption,
                         RoomVisitResponseOption, StaffTaskOfferOption, StaffWorkOption)


ROUTES = {
    "typesafe": ("https://api.typesafe.ai/v1/systemone", "jev-latest"),
    "openrouter": ("https://openrouter.ai/api/alpha/decisions", "typesafe/jev-1.13"),
}
MAX_JEV_REQUEST_BYTES = 75_000


class DecisionError(Exception):
    def __init__(self, code, message, *, retryable=False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _http_post(endpoint, body, headers, timeout):
    request = Request(endpoint, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                      headers=headers, method="POST")
    try:
        with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        return error.code, None
    except (URLError, TimeoutError, OSError) as error:
        raise DecisionError("provider_unavailable", "Jev transport failed", retryable=True) from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise DecisionError("invalid_answer", "Jev returned unreadable JSON") from error


class ScriptedProvider:
    """Deterministic choice provider used for mechanics and replay checks."""

    name = "scripted"

    def choose(self, packet: DecisionPacket) -> tuple[ChoiceAnswer, dict]:
        pressure_values = packet.person.needs
        pressure_order = sorted(pressure_values.items(), key=lambda item: (-item[1], item[0]))
        rank = {name: index for index, (name, _) in enumerate(pressure_order)}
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
                0 if isinstance(item, StaffWorkOption) else
                0 if isinstance(item, RoomVisitResponseOption) and item.action.value == "allow" else
                0 if isinstance(item, RoomVisitAccessOption) and item.action.value == "leave" else 1,
                item.id,
            ))
        evidence = {"provider": self.name, "model": "stable-pressure-policy", "attempts": 0,
                    "selected_option": selected.id}
        return ChoiceAnswer(request_id=packet.request_id, option_id=selected.id,
                            provider=self.name, model="stable-pressure-policy"), evidence


class JevProvider:
    name = "jev"

    def __init__(self, route=None, model=None, api_key=None, timeout=30, transport=_http_post):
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

    def choose(self, packet: DecisionPacket) -> tuple[ChoiceAnswer, dict]:
        packet = DecisionPacket.model_validate(packet)
        criteria = {}
        for option in packet.options:
            if isinstance(option, StaffWorkOption):
                definition = packet.staff_work_definitions[option.task_code]
                description = [f"Work: {definition.meaning}", option.label,
                               f"Task action: {option.action.value}",
                               f"Eligible because: {option.reason}",
                               f"Estimated duration: {option.estimated_duration_seconds} simulated seconds"]
            elif isinstance(option, StaffTaskOfferOption):
                definition = packet.staff_work_definitions[option.task_code]
                recipient = next((item for item in packet.direct_reports
                                  if item.id == option.target_person_id), None)
                recipient_name = recipient.name if recipient else packet.person.name
                description = [f"Work: {definition.meaning}", option.label,
                               f"Task action: {option.action.value}",
                               f"Task location: {option.target_location_name} ({option.target_location_id})",
                               f"Recipient: {recipient_name}",
                               f"Eligible because: {option.reason}",
                               f"Estimated duration: {option.estimated_duration_seconds} simulated seconds"]
                supervisor = packet.person.staff_profile.reports_to if packet.person.staff_profile else None
                if option.offered_by_person_id and supervisor and supervisor.id == option.offered_by_person_id:
                    description.append(f"Offered by: {supervisor.name}")
                if option.offer_expires_at is not None:
                    description.append(f"Offer expires at simulated second {option.offer_expires_at}")
            elif isinstance(option, RoomVisitResponseOption):
                description = ["A housekeeping request is waiting at this guest's room.",
                               option.label, f"Eligible because: {option.reason}",
                               "This response applies only to the person who received the request."]
            elif isinstance(option, RoomVisitAccessOption):
                description = ["A housekeeping access request reached its deadline without permission to enter.",
                               option.label, f"Eligible because: {option.reason}",
                               "This does not say whether any individual occupant responded.",
                               "Actual room occupancy remains unknown until the work key is used."]
            else:
                setting = packet.setting_definitions.get(option.setting)
                intention = packet.intention_definitions[option.intention_code]
                description = [f"Purpose: {intention.label}. {intention.meaning}", option.label,
                               f"Eligible because: {option.reason}"]
                if setting is not None:
                    description.append(f"Setting: {setting.meaning}")
                description.append(
                    f"Estimated duration: {option.estimated_duration_seconds} simulated seconds"
                )
            criteria[option.id] = ". ".join(description)
        body = {
            "model": self.model,
            "state": packet.model_dump(mode="json", exclude={"options"}),
            "questions": {packet.request_id: {
                "type": "choice",
                "instructions": "Given this person's profile, needs, knowledge, situation and current options, choose the one feasible activity, work action, task-offer decision or room-visit response they take now. Choose only an offered option ID. The engine has checked its eligibility and mechanics.",
                "criteria": criteria,
            }},
        }
        encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
        if len(encoded) > MAX_JEV_REQUEST_BYTES:
            raise DecisionError("context_limit", "Frozen decision packet exceeds 75 KB")
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        attempts = 0
        payload = None
        for attempts in range(1, 4):
            try:
                status, payload = self.transport(self.endpoint, body, headers, self.timeout)
            except DecisionError as error:
                if error.retryable and attempts < 3:
                    time.sleep(0.05 * 2 ** (attempts - 1))
                    continue
                raise
            if status == 200:
                break
            if status in (429, 500, 502, 503, 504, 524, 529) and attempts < 3:
                time.sleep(0.05 * 2 ** (attempts - 1))
                continue
            if status in (401, 403):
                raise DecisionError("authentication", f"Jev authentication failed (HTTP {status})")
            raise DecisionError("provider_unavailable", f"Jev request failed (HTTP {status})",
                                retryable=status in (429, 500, 502, 503, 504, 524, 529))
        if payload is None:
            raise DecisionError("provider_unavailable", "Jev returned no response")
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
            raise DecisionError("invalid_answer", "Jev returned an invalid choice distribution") from error
        evidence = {"provider": self.name, "route": self.route, "model": model,
                    "attempts": attempts, "usage": usage, "response": payload,
                    "question": body["questions"]}
        return typed, evidence


def provider_for(name):
    if name == "scripted":
        return ScriptedProvider()
    if name == "jev":
        return JevProvider()
    raise DecisionError("invalid_provider", "Provider must be scripted or jev")
