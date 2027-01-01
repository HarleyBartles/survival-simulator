import asyncio
import json
from unittest.mock import AsyncMock, patch

import httpx
from django.test import SimpleTestCase, override_settings
from pydantic import ValidationError
from asgiref.sync import async_to_sync

from world.codex import (ACTIVITY_DEFINITIONS, CODEX, CONDITION_DEFINITIONS, CONTRACT_ID,
                         CONTRACT_VERSION,
                         DEFAULT_MEAL_PREPARATION_SECONDS, DEFAULT_MEAL_SLOT_CAPACITY,
                         MIN_SUPPORTED_CONTRACT_VERSION,
                         PREVIOUS_CONTRACT_VERSION, INTENTION_DEFINITIONS, MEAL_SERVICE_WINDOWS,
                         ActivityName, ActivityStageName, ActivityStatusName, ActivityWaitReasonName,
                         HousekeepingCleaningResponseActionName,
                         MealOpportunityDeclineOption, MealWindowName, PRESSURE_DEFINITIONS,
                         PressureDeferralOption,
                         PRESSURE_DEFERRAL_POLICY,
                         SETTING_DEFINITIONS, STAFF_WORK_DEFINITIONS, TRAIT_DEFINITIONS, DecisionOption,
                         ChoiceAnswer, DecisionPacket, IntentionName, PersonState,
                         PartyMealCancellationOption, PartyMealInvitationContext,
                         PartyMealProposalOption, PartyMealResponseOption,
                         RoomVisitAccessActionName,
                         StaffWorkName, StaffRoomReleaseOption)
from world.decision import (DecisionError, JevProvider, ScriptedProvider, SystemOneProvider,
                            SystemOneWithJevFallback, build_decision_body, provider_for)
from world.provider_catalog import DecisionProviderCode, ProviderAttemptOutcome
from world.systemone_context import verify_context_profile


def packet():
    return DecisionPacket(
        request_id="request-1",
        contract_id=CONTRACT_ID,
        contract_version=PREVIOUS_CONTRACT_VERSION,
        simulation_time=64_800,
        terms=CODEX,
        person=PersonState(id="p1", name="Alex", role="guest", age=37, gender="male", conditions={"wet": True},
                           location_id="room-1",
                           needs={"hunger": 0.7, "thirst": 0.2, "fatigue": 0.1, "recreation": 0.1,
                                  "danger": 0.0}, traits={"composure": 0.5}),
        pressure_definitions=PRESSURE_DEFINITIONS,
        pressure_deferral_policy=PRESSURE_DEFERRAL_POLICY,
        meal_service_windows=MEAL_SERVICE_WINDOWS,
        meal_slot_capacity=DEFAULT_MEAL_SLOT_CAPACITY,
        meal_preparation_seconds=DEFAULT_MEAL_PREPARATION_SECONDS,
        trait_definitions=TRAIT_DEFINITIONS,
        condition_definitions=CONDITION_DEFINITIONS,
        intention_definitions={IntentionName.OBTAIN_FOOD: INTENTION_DEFINITIONS[IntentionName.OBTAIN_FOOD],
                               IntentionName.QUENCH_THIRST: INTENTION_DEFINITIONS[IntentionName.QUENCH_THIRST]},
        activity_definitions=ACTIVITY_DEFINITIONS,
        setting_definitions=SETTING_DEFINITIONS,
        known_evidence=[{"subject_kind": "world", "subject_id": "road", "predicate": "status",
                         "value": "closed", "kind": "reported", "source": "reception",
                         "learned_at": 10, "effective_at": 10, "source_event_sequence": 1}],
        known_understanding=[{"subject_kind": "world", "subject_id": "road", "predicate": "status",
                              "effective_at": 10, "status": "consistent", "value": "closed",
                              "evidence": [{"value": "closed", "kind": "reported", "source": "reception",
                                            "learned_at": 10, "effective_at": 10,
                                            "source_event_sequence": 1,
                                            "corrects_event_sequence": None}]}],
        options=[
            DecisionOption(id="eat", kind="go_to_activity", target_location_id="restaurant",
                           service_window=MealWindowName.DINNER,
                           service_location_code="restaurant", activity_code="eat",
                           intention_code="obtain_food", setting="dining", reason="hungry",
                           label="Eat at the restaurant", estimated_duration_seconds=300),
            DecisionOption(id="drink_water", kind="drink_water", target_location_id=None,
                           activity_code="drink_water", intention_code="quench_thirst", setting="private",
                           reason="thirsty", label="Drink water here", estimated_duration_seconds=5),
        ],
    )


def task_packet(*, action="accept", status="available", owner=None):
    raw = packet().model_dump(mode="json")
    raw["intention_definitions"] = {}
    raw["activity_definitions"] = {}
    raw["staff_work_definitions"] = {
        StaffWorkName.KITCHEN_PREPARATION.value:
            STAFF_WORK_DEFINITIONS[StaffWorkName.KITCHEN_PREPARATION].model_dump(mode="json")
    }
    raw["person"]["role"] = "staff"
    raw["person"]["staff_profile"] = {
        "job_code": "cook", "title": "Cook", "department": "kitchen",
        "reports_to": {"id": "staff-head-chef", "name": "Taylor Chef", "job_code": "head_chef"},
        "schedule_code": "overnight_cook_early", "shift_code": "overnight",
        "duty_state": "on_shift", "remaining_shift_seconds": 43_200,
    }
    raw["options"] = [{
        "id": "task:kitchen-prep:day-1",
        "kind": "task",
        "action": action,
        "task_id": "kitchen-prep:day-1",
        "task_code": "kitchen_preparation",
        "task_status": status,
        "owner_person_id": owner,
        "commitment": "shift_duty" if action == "accept" else None,
        "remaining_shift_seconds": 43_200 if action == "accept" else None,
        "reason": "A kitchen-preparation task is available and this person's job is cook.",
        "label": "Prepare the kitchen meal",
        "estimated_duration_seconds": 1800,
    }]
    return DecisionPacket.model_validate(raw)


def staff_offer_acceptance_packet(contract_version, *, commitment="shift_duty"):
    raw = task_packet().model_dump(mode="json")
    raw["contract_version"] = contract_version
    option = {
        "id": "offer:kitchen-prep:day-1:p1", "kind": "staff_task_offer", "action": "accept",
        "task_id": "kitchen-prep:day-1", "task_code": "kitchen_preparation",
        "task_status": "offered", "owner_person_id": None, "target_person_id": "p1",
        "target_location_id": "kitchen", "target_location_name": "Kitchen",
        "offered_by_person_id": "staff-head-chef", "offer_expires_at": 65_000,
        "reason": "Your supervisor offered kitchen preparation work.",
        "label": "Accept kitchen preparation", "estimated_duration_seconds": 1800,
    }
    if commitment is not None:
        option["commitment"] = commitment
    raw["options"] = [option]
    if contract_version >= 40:
        intention = IntentionName.RESPOND_TO_TASK
        raw["intention_definitions"] = {
            intention.value: INTENTION_DEFINITIONS[intention].model_dump(mode="json"),
        }
        raw["decision_envelope"] = {
            "phase": "action", "active_intention": intention.value,
            "candidate_ids": [option["id"]],
            "candidate_intentions": {option["id"]: intention.value},
        }
    return raw


def singleton_pressure_packet():
    raw = packet().model_dump(mode="json")
    raw["options"] = [raw["options"][0], {
        "id": "pressure-deferral:hunger",
        "kind": "pressure_deferral",
        "pressure": "hunger",
        "review_at": 64_800 + 900,
        "review_interval_seconds": 900,
        "reason": "Hunger pressure makes eating available but does not require it.",
        "label": "Defer hunger and reconsider in 15 minutes",
        "estimated_duration_seconds": 0,
    }]
    return DecisionPacket.model_validate(raw)


def meal_seat_wait_packet():
    raw = packet().model_dump(mode="json")
    raw["person"]["traits"]["patience"] = 0.25
    raw["person"]["activity_id"] = "activity-1"
    raw["active_activity"] = {
        "activity_id": "activity-1", "activity_code": ActivityName.EAT.value,
        "status": ActivityStatusName.WAITING_RESOURCE.value,
        "stage": ActivityStageName.SERVICE.value, "remaining_seconds": 600,
        "wait_reason": ActivityWaitReasonName.SEATING.value,
    }
    raw["meal_seat_wait"] = {
        "activity_id": "activity-1", "people_ahead": 2,
        "requested_at": 64_700, "deadline_at": 65_375,
        "policy": {"minimum_seconds": 300, "maximum_seconds": 1_800},
    }
    raw["options"] = [{
        "id": "meal-seat-wait:activity-1:continue", "kind": "meal_seat_wait",
        "activity_id": "activity-1", "action": "continue_waiting", "people_ahead": 2,
        "deadline_at": 65_375, "reason": "Two people were ahead when you joined.",
        "label": "Continue waiting for a seat", "estimated_duration_seconds": 0,
    }]
    return DecisionPacket.model_validate(raw)


def party_meal_packet(option, invitations=None):
    raw = packet().model_dump(mode="json")
    raw["person"]["party_code"] = "party-001"
    raw["options"] = [option]
    raw["party_meal_invitations"] = invitations or []
    return DecisionPacket.model_validate(raw)


def httpx_transport(handler):
    def send(request):
        status, payload = handler(str(request.url), json.loads(request.content), request.headers, 30)
        return httpx.Response(status, json=payload) if payload is not None else httpx.Response(status)

    return httpx.MockTransport(send)


class DecisionProviderTests(SimpleTestCase):
    def test_kitchen_configuration_is_required_outside_seated_wait_packets(self):
        for field in ("meal_slot_capacity", "meal_preparation_seconds"):
            for supplied_value in ("missing", None):
                with self.subTest(field=field, supplied_value=supplied_value):
                    raw = packet().model_dump(mode="json")
                    if supplied_value == "missing":
                        raw.pop(field)
                    else:
                        raw[field] = supplied_value

                    with self.assertRaises(ValidationError):
                        DecisionPacket.model_validate(raw)

    def test_cleaning_response_criteria_distinguish_stopping_from_finishing(self):
        raw = packet().model_dump(mode="json")
        raw["contract_version"] = CONTRACT_VERSION
        raw["person"]["location_id"] = "room-1"
        raw["intention_definitions"] = {
            IntentionName.HANDLE_ROOM_VISIT.value:
                INTENTION_DEFINITIONS[IntentionName.HANDLE_ROOM_VISIT].model_dump(mode="json"),
        }
        raw["active_housekeeping_cleaning"] = {
            "visit_id": 86,
            "room_code": "room-1",
            "housekeeper_code": "housekeeper-001",
            "cleaning_due_at": 65_460,
        }
        raw["options"] = [{
            "id": "housekeeping-stop:86",
            "kind": "housekeeping_cleaning_response",
            "visit_id": 86,
            "action": HousekeepingCleaningResponseActionName.ASK_TO_LEAVE.value,
            "reason": "Housekeeper 1 is cleaning your room.",
            "label": "Ask the housekeeper to leave",
        }, {
            "id": "housekeeping-continue:86",
            "kind": "housekeeping_cleaning_response",
            "visit_id": 86,
            "action": HousekeepingCleaningResponseActionName.LET_FINISH.value,
            "reason": "The housekeeper can finish the current room cleaning.",
            "label": "Let the housekeeper finish",
        }]
        raw["decision_envelope"] = {
            "phase": "action",
            "active_intention": IntentionName.HANDLE_ROOM_VISIT.value,
            "candidate_ids": ["housekeeping-stop:86", "housekeeping-continue:86"],
            "candidate_intentions": {
                "housekeeping-stop:86": IntentionName.HANDLE_ROOM_VISIT.value,
                "housekeeping-continue:86": IntentionName.HANDLE_ROOM_VISIT.value,
            },
        }
        typed = DecisionPacket.model_validate(raw)

        _body, criteria = build_decision_body(typed, "d1:3b-v2-32768")

        self.assertIn("remain in the room while taking the exit route",
                      criteria["housekeeping-stop:86"])
        self.assertIn("until the cleaning boundary completes",
                      criteria["housekeeping-continue:86"])
        self.assertEqual(set(criteria), {option.id for option in typed.options})

    def _staff_room_release_packet(self, *, contract_version=PREVIOUS_CONTRACT_VERSION, grant_sequence=17):
        raw = task_packet().model_dump(mode="json")
        raw["contract_version"] = contract_version
        raw["person"].update({
            "location_id": "lobby",
            "personal_room_code": "staff-bedroom",
            "personal_room_allocation_event_sequence": grant_sequence,
            "is_asleep": False,
            "needs": {"hunger": 0.1, "thirst": 0.1, "fatigue": 0.2, "recreation": 0.1, "danger": 0},
            "staff_profile": {
                "job_code": "cook", "title": "Cook", "department": "kitchen",
                "reports_to": {"id": "staff-head-chef", "name": "Taylor Chef", "job_code": "head_chef"},
                "schedule_code": "overnight_cook_early", "shift_code": "overnight",
                "duty_state": "off_shift", "remaining_shift_seconds": 0,
            },
        })
        raw["options"] = [{
            "id": "staff-room-release:staff-cook:64800", "kind": "staff_room_release",
            "room_code": "staff-bedroom", "allocation_event_sequence": 17,
            "reason": "You are rested and outside your personal room.",
            "label": "Release your staff room", "estimated_duration_seconds": 0,
        }]
        return raw

    def test_room_release_contract_requires_current_generation_and_minimum_version(self):
        for label, edits in (
            ("wrong generation", {"person_sequence": 18}),
            ("contract predating release option", {"contract_version": MIN_SUPPORTED_CONTRACT_VERSION}),
        ):
            with self.subTest(label=label):
                raw = self._staff_room_release_packet()
                if "person_sequence" in edits:
                    raw["person"]["personal_room_allocation_event_sequence"] = edits["person_sequence"]
                if "contract_version" in edits:
                    raw["contract_version"] = edits["contract_version"]

                with self.assertRaises(ValidationError):
                    DecisionPacket.model_validate(raw)

    def test_room_release_option_remains_valid_in_contract_37(self):
        raw = self._staff_room_release_packet(contract_version=37)

        packet = DecisionPacket.model_validate(raw)

        self.assertEqual(packet.contract_version, 37)
        self.assertIsInstance(packet.options[0], StaffRoomReleaseOption)

    def test_frozen_contract_37_sleep_option_keeps_its_identity_and_duration(self):
        raw = task_packet().model_dump(mode="json")
        raw["contract_version"] = 37
        raw["activity_definitions"][ActivityName.SLEEP.value] = (
            ACTIVITY_DEFINITIONS[ActivityName.SLEEP].model_dump(mode="json")
        )
        raw["intention_definitions"][IntentionName.REST.value] = (
            INTENTION_DEFINITIONS[IntentionName.REST].model_dump(mode="json")
        )
        raw["options"] = [{
            "id": "sleep:staff-bedroom:sampled-v37",
            "kind": "sleep",
            "activity_code": "sleep",
            "intention_code": "rest",
            "setting": "private",
            "reason": "The frozen historical sleep choice lasts 27,210 seconds.",
            "label": "Sleep here",
            "estimated_duration_seconds": 27_210,
        }]

        restored = DecisionPacket.model_validate(raw).model_dump(mode="json")

        self.assertEqual(restored["options"][0]["id"], "sleep:staff-bedroom:sampled-v37")
        self.assertEqual(restored["options"][0]["estimated_duration_seconds"], 27_210)

    def test_room_release_frozen_packet_round_trip_keeps_option_generation(self):
        original = DecisionPacket.model_validate(self._staff_room_release_packet())

        restored = DecisionPacket.model_validate(original.model_dump(mode="json"))

        self.assertIsNone(restored.person.personal_room_allocation_event_sequence)
        self.assertEqual(restored.options[0].allocation_event_sequence, 17)

    def test_room_release_packet_rejects_sleeping_inside_or_tired_owner(self):
        invalid_states = (
            ("asleep", {"is_asleep": True}),
            ("inside room", {"location_id": "staff-bedroom"}),
            ("fatigue at threshold", {"needs": {
                "hunger": 0.1, "thirst": 0.1, "fatigue": 0.45, "recreation": 0.1, "danger": 0,
            }}),
        )
        for label, changes in invalid_states:
            with self.subTest(label=label):
                raw = self._staff_room_release_packet()
                raw["person"].update(changes)

                with self.assertRaises(ValidationError):
                    DecisionPacket.model_validate(raw)

    def test_room_release_generation_is_internal_and_not_sent_to_provider(self):
        typed = DecisionPacket.model_validate(self._staff_room_release_packet())
        option = typed.options[0]

        body, criteria = build_decision_body(typed, "d1:3b")

        serialized_person = body["state"]["person"]
        self.assertNotIn("personal_room_allocation_event_sequence", serialized_person)
        self.assertNotIn("is_asleep", serialized_person)
        self.assertNotIn(str(option.allocation_event_sequence), criteria[option.id])
        self.assertIn("release the exclusive room", criteria[option.id])
        self.assertIn("release a personal staff room", body["questions"]["request-1"]["instructions"])

    def test_minimum_supported_contract_packets_remain_accepted_without_release_option(self):
        raw = task_packet().model_dump(mode="json")
        raw["contract_version"] = MIN_SUPPORTED_CONTRACT_VERSION

        typed = DecisionPacket.model_validate(raw)

        self.assertEqual(typed.contract_version, MIN_SUPPORTED_CONTRACT_VERSION)

    def test_saved_packet_without_notice_projection_defaults_to_empty(self):
        raw = task_packet().model_dump(mode="json")
        raw.pop("notice_interpretations")
        raw["contract_version"] = MIN_SUPPORTED_CONTRACT_VERSION

        typed = DecisionPacket.model_validate(raw)

        self.assertEqual(typed.notice_interpretations.beliefs, [])
        self.assertFalse(typed.notice_interpretations.has_older_interpretations)

    def test_meal_wait_criteria_explain_patience_scale_and_bounded_wait_policy(self):
        typed = meal_seat_wait_packet()

        _body, criteria = build_decision_body(typed, "d1:3b")

        context = criteria["meal-seat-wait:activity-1:continue"].lower()
        self.assertIn("0 is least tolerant", context)
        self.assertIn("1 is most tolerant", context)
        self.assertIn("300 through 1,800 simulated seconds", context)
        self.assertIn("675 seconds", context)

    def test_party_meal_proposal_is_serialized_without_activity_only_fields(self):
        option = PartyMealProposalOption(
            id="party-meal:propose:party-001:dinner:64800",
            kind="party_meal", action="propose", service_window="dinner", opening_at=64_800,
            invitee_ids=["p2", "p3"], roster_evidence_id=17, schedule_evidence_id=18,
            reason="The known party roster and dinner schedule support an opt-in plan.",
            label="Invite your party to dinner",
        )

        body, criteria = build_decision_body(party_meal_packet(option), "d1:3b")

        text = criteria[option.id].lower()
        self.assertIn("dinner", text)
        self.assertIn("individually", text)
        self.assertIn("sends invitations only", text)
        self.assertIn("does not reserve a table", text)
        self.assertIn("create a meal order", text)
        self.assertEqual(set(body["questions"]["request-1"]["criteria"]), {option.id})

    def test_party_meal_response_is_scoped_to_the_invitee(self):
        responses = (
            ("accept", "pending", "accept"),
            ("decline", "pending", "decline"),
            ("withdraw", "accepted", "withdraw your acceptance"),
        )
        for action, status, expected_action in responses:
            with self.subTest(action=action):
                context = PartyMealInvitationContext(
                    invitation_id="meal-invite-1", plan_id="meal-plan-1", initiator_id="p2",
                    initiator_name="Jordan Lee", service_window="dinner", opening_at=64_800,
                    source_event_sequence=25, status=status,
                )
                option = PartyMealResponseOption(
                    id=f"party-meal:meal-invite-1:{action}", kind="party_meal", action=action,
                    invitation_id=context.invitation_id, reason="You received this invitation.",
                    label=f"{action.title()} Jordan's dinner invitation",
                )

                _body, criteria = build_decision_body(party_meal_packet(option, [context]), "d1:3b")

                text = criteria[option.id].lower()
                self.assertIn("jordan lee", text)
                self.assertIn(expected_action, text)
                self.assertIn("opening at simulated second 64800", text)
                self.assertIn("your own later choice", text)

    def test_party_meal_cancellation_describes_cancellation_without_booking_a_meal(self):
        option = PartyMealCancellationOption(
            id="party-meal:plan-1:cancel", kind="party_meal", action="cancel", plan_id="meal-plan-1",
            reason="You initiated this plan and it is still pending.",
            label="Cancel your party meal plan",
        )

        _body, criteria = build_decision_body(party_meal_packet(option), "d1:3b")

        text = criteria[option.id].lower()
        self.assertIn("cancel", text)
        self.assertIn("invitees", text)
        self.assertIn("pending invitations end", text)
        self.assertIn("invitees still choose individually", text)
        self.assertIn("does not reserve a table", text)
        self.assertIn("create a meal order", text)

    def test_seat_wait_option_must_match_its_owner_activity_and_waiting_state(self):
        mutations = (
            ("person", lambda raw: raw["person"].update(activity_id="different-activity"),
             "active activity context"),
            ("activity", lambda raw: raw["options"][0].update(activity_id="different-activity"),
             "continue-waiting option"),
            ("status", lambda raw: raw["active_activity"].update(status=ActivityStatusName.RUNNING.value),
             "active activity context"),
        )
        for label, mutate, error in mutations:
            with self.subTest(label=label):
                raw = meal_seat_wait_packet().model_dump(mode="json")
                mutate(raw)
                with self.assertRaisesRegex(ValueError, error):
                    DecisionPacket.model_validate(raw)

    def test_local_system_one_can_choose_between_singleton_activity_and_purposeful_deferral(self):
        typed = singleton_pressure_packet()
        body, criteria = build_decision_body(typed, "d1:3b")
        hosted_calls = []

        class LocalProvider:
            name = "system_one"
            model = "d1:3b"

            async def choose(self, packet):
                self.packet = packet
                return (ChoiceAnswer(
                    request_id=packet.request_id,
                    option_id="pressure-deferral:hunger",
                    provider=self.name,
                    model=self.model,
                    probabilities={option.id: float(option.id == "pressure-deferral:hunger")
                                   for option in packet.options},
                    usage={"input_tokens": 120, "output_tokens": 4},
                ), {})

        class HostedProvider:
            name = "jev"

            async def choose(self, _packet):
                hosted_calls.append(True)
                raise AssertionError("a valid two-choice local response must not fall back")

        local = LocalProvider()
        chooser = SystemOneWithJevFallback(local_provider=local, hosted_provider=HostedProvider())

        answer, evidence = async_to_sync(chooser.choose)(typed)

        self.assertEqual(len(local.packet.options), 2)
        self.assertTrue(any(isinstance(option, PressureDeferralOption) for option in local.packet.options))
        instructions = body["questions"][typed.request_id]["instructions"]
        self.assertIn("defer", instructions.lower())
        self.assertIn("current activity", instructions.lower())
        self.assertIn("reconsider", criteria["pressure-deferral:hunger"].lower())
        self.assertEqual(answer.option_id, "pressure-deferral:hunger")
        self.assertEqual(evidence["winner"]["provider"], "system_one")
        self.assertEqual(hosted_calls, [])

    def test_pressure_deferral_packet_rejects_an_additional_unrelated_choice(self):
        raw = singleton_pressure_packet().model_dump(mode="json")
        raw["room_visit_requests"] = [{"request_id": "visit-1", "purpose": "guest_room_cleaning",
                                       "requested_at": 64_800, "deadline_at": 65_100}]
        raw["options"].append({"id": "room-visit:visit-1:allow", "kind": "room_visit_response",
                               "request_id": "visit-1", "action": "allow",
                               "reason": "A housekeeping request is waiting.",
                               "label": "Allow the housekeeping visit", "estimated_duration_seconds": 0})

        with self.assertRaisesRegex(ValidationError, "pressure deferral requires exactly two choices"):
            DecisionPacket.model_validate(raw)

    def test_room_visit_terms_sent_to_provider_preserve_guest_room_and_private_response_meanings(self):
        body, _ = build_decision_body(packet(), "d1:3b")
        terms = body["state"]["terms"]

        self.assertIn("guest room", terms["room_visit_request"])
        self.assertIn("requester and each actual occupant", terms["room_visit_request"])
        self.assertNotIn("this person's own room", terms["room_visit_request"])
        self.assertIn("allow, refuse, or ignore", terms["room_visit_response"])
        self.assertIn("silence or an unanswered timeout is not a response", terms["room_visit_response"])
        self.assertIn("other occupant", terms["room_visit_response"])

    def test_provider_for_system_one_returns_a_local_provider(self):
        provider = provider_for("system_one")

        self.assertEqual(provider.name, "system_one")

    def test_system_one_inference_uses_sixty_second_cold_start_timeout(self):
        typed = packet()
        timeouts = []

        def handler(request):
            if request.url.path != "/v1/systemone":
                return httpx.Response(404)
            timeouts.append(request.extensions["timeout"]["read"])
            option_ids = [option.id for option in typed.options]
            return httpx.Response(200, json={
                "model": "d1:3b-v2-32768",
                "usage": {"input_tokens": 4321, "output_tokens": 0},
                "answers": {typed.request_id: {
                    "type": "choice", "choice": option_ids[0],
                    "probabilities": {option_ids[0]: 0.7, option_ids[1]: 0.3},
                    "confidence": 0.7,
                }},
            })

        with patch("world.systemone_context.count_prompt_tokens", return_value=4321), \
                patch.object(SystemOneProvider, "_verify_profile", new=AsyncMock()):
            async_to_sync(SystemOneProvider(
                base_url="http://ollama.test", transport=httpx.MockTransport(handler),
            ).choose)(typed)

        self.assertEqual(timeouts, [60.0])

    def test_system_one_sends_the_frozen_state_and_exact_offered_choice_ids(self):
        typed = packet()
        expected_body, _ = build_decision_body(typed, "d1:3b-v2-32768")
        requests = []

        def handler(request):
            if request.url.path == "/api/version":
                return httpx.Response(200, json={"version": "0.40.21"})
            if request.url.path == "/api/tags":
                return httpx.Response(200, json={"models": [{
                    "name": "d1:3b-v2-32768", "digest": "b914d2c69dc5c8ab442dc7ebbdd53c3d0abaa2fdc8a1b8a4c4248be33c250ffa",
                }]})
            if request.url.path == "/api/show":
                return httpx.Response(200, json={"model_info": {
                    "tokenizer.chat_template.systemone": "template is checked by the profile validator",
                }})
            if request.url.path == "/api/ps":
                return httpx.Response(200, json={"models": [{"name": "d1:3b-v2-32768", "context_length": 32768}]})
            if request.url.path == "/v1/systemone":
                body = json.loads(request.content)
                requests.append(body)
                ids = list(body["questions"][typed.request_id]["criteria"])
                return httpx.Response(200, json={"model": "d1:3b-v2-32768", "usage": {
                    "input_tokens": 4321, "output_tokens": 0,
                }, "answers": {typed.request_id: {"type": "choice", "choice": ids[0],
                    "probabilities": {ids[0]: 0.7, ids[1]: 0.3}, "confidence": 0.7}}})
            return httpx.Response(404)

        with patch("world.systemone_context.count_prompt_tokens", return_value=4321), \
                patch("world.systemone_context.verify_context_profile"):
            answer, _ = async_to_sync(SystemOneProvider(
                base_url="http://ollama.test", transport=httpx.MockTransport(handler),
            ).choose)(typed)

        self.assertEqual(answer.option_id, typed.options[0].id)
        self.assertEqual(requests, [expected_body])
        self.assertEqual(requests[0]["state"],
                         typed.model_dump(mode="json", exclude={"options", "presentation"}))
        self.assertEqual(set(requests[0]["questions"]), {typed.request_id})
        self.assertEqual(set(requests[0]["questions"][typed.request_id]["criteria"]),
                         {option.id for option in typed.options})
        self.assertEqual(requests[0]["state"]["person"]["id"], typed.person.id)

    def test_system_one_submits_guest_meal_opportunity_and_pass_options(self):
        raw = packet().model_dump(mode="json")
        raw["contract_version"] = CONTRACT_VERSION
        raw["simulation_time"] = 25_200
        raw["meal_service_windows"]["breakfast"]["end_seconds"] = 32_400
        raw["meal_service_windows"]["breakfast"]["meaning"] = (
            "Guest meal service is open from 07:00 to 09:00."
        )
        raw["known_evidence"].append({
            "subject_kind": "world", "subject_id": "restaurant",
            "predicate": "meal_service_schedule", "value": "breakfast 07:00-09:00",
            "kind": "reported", "source": "reception",
            "learned_at": 21_600, "effective_at": 21_600,
            "source_event_sequence": 2,
        })
        raw["options"] = [
            {
                "id": "meal:standard", "kind": "go_to_activity",
                "target_location_id": "restaurant", "service_window": "breakfast",
                "service_location_code": "restaurant", "activity_code": "eat",
                "intention_code": "obtain_food", "setting": "dining",
                "reason": "Breakfast service is open and you may obtain a meal.",
                "label": "Go to the restaurant for the standard meal",
                "estimated_duration_seconds": 300,
            },
            MealOpportunityDeclineOption(
                id="meal:pass:breakfast", kind="meal_opportunity_decline",
                service_window=MealWindowName.BREAKFAST,
                reason="You can pass on this meal opportunity and continue with your other plans.",
                label="Skip this meal opportunity",
            ).model_dump(mode="json"),
        ]
        raw["decision_envelope"] = {
            "phase": "action", "active_intention": "obtain_food",
            "candidate_ids": ["meal:standard", "meal:pass:breakfast"],
            "candidate_intentions": {
                "meal:standard": "obtain_food",
                "meal:pass:breakfast": "obtain_food",
            },
        }
        typed = DecisionPacket.model_validate(raw)
        requests = []

        def handler(request):
            if request.url.path != "/v1/systemone":
                return httpx.Response(404)
            body = json.loads(request.content)
            requests.append(body)
            criteria = body["questions"][typed.request_id]["criteria"]
            option_ids = list(criteria)
            return httpx.Response(200, json={
                "model": "d1:3b-v2-32768",
                "usage": {"input_tokens": 4321, "output_tokens": 0},
                "answers": {typed.request_id: {
                    "type": "choice", "choice": "meal:pass:breakfast",
                    "probabilities": {option_ids[0]: 0.2, option_ids[1]: 0.8},
                    "confidence": 0.8,
                }},
            })

        with patch("world.systemone_context.count_prompt_tokens", return_value=4321), \
                patch.object(SystemOneProvider, "_verify_profile", new=AsyncMock()):
            answer, _ = async_to_sync(SystemOneProvider(
                base_url="http://ollama.test", transport=httpx.MockTransport(handler),
            ).choose)(typed)

        self.assertEqual(answer.option_id, "meal:pass:breakfast")
        self.assertEqual(len(requests), 1)
        criteria = requests[0]["questions"][typed.request_id]["criteria"]
        self.assertEqual(set(criteria), {"meal:standard", "meal:pass:breakfast"})
        self.assertIn("Breakfast", criteria["meal:pass:breakfast"])
        self.assertIn("07:00 to 09:00", criteria["meal:pass:breakfast"])
        self.assertIn("does not order food", criteria["meal:pass:breakfast"])
        self.assertIn("or change hunger or thirst", criteria["meal:pass:breakfast"])

    def test_system_one_refuses_context_at_the_limit_before_network_inference(self):
        calls = []
        transport = httpx.MockTransport(lambda request: calls.append(request) or httpx.Response(500))
        with patch("world.systemone_context.count_prompt_tokens", return_value=32768):
            with self.assertRaises(DecisionError) as error:
                async_to_sync(SystemOneProvider(transport=transport).choose)(packet())

        self.assertEqual(error.exception.code, "local_context_limit")
        self.assertEqual(calls, [])

    def test_system_one_admits_the_largest_verified_prompt_below_context(self):
        packet_value = packet()
        calls = []

        def handler(request):
            if request.url.path != "/v1/systemone":
                return httpx.Response(500)
            calls.append(request)
            ids = list(packet_value.model_dump(mode="json")["options"][0:2])
            option_ids = [item["id"] for item in ids]
            return httpx.Response(200, json={"model": "d1:3b-v2-32768", "usage": {
                "input_tokens": 32767, "output_tokens": 0,
            }, "answers": {packet_value.request_id: {"type": "choice", "choice": option_ids[0],
                "probabilities": {option_ids[0]: 0.6, option_ids[1]: 0.4}, "confidence": 0.6}}})

        with override_settings(
                SYSTEM_ONE_OLLAMA_BASE_URL="http://system-one.test",
                OLLAMA_BASE_URL="http://qwen.test",
        ), patch("world.systemone_context.count_prompt_tokens", return_value=32767), \
                patch.object(SystemOneProvider, "_verify_profile", new=AsyncMock()):
            answer, evidence = async_to_sync(SystemOneProvider(
                transport=httpx.MockTransport(handler),
            ).choose)(packet_value)

        self.assertEqual(len(calls), 1)
        self.assertEqual(str(calls[0].url), "http://system-one.test/v1/systemone")
        self.assertEqual(answer.option_id, "eat")
        self.assertEqual(evidence["prompt_tokens"], 32767)

    def test_system_one_rejects_probability_keys_that_do_not_match_the_packet(self):
        typed = packet()

        def handler(request):
            ids = [option.id for option in typed.options]
            return httpx.Response(200, json={"model": "d1:3b-v2-32768", "usage": {
                "input_tokens": 4321, "output_tokens": 0,
            }, "answers": {typed.request_id: {"type": "choice", "choice": ids[0],
                "probabilities": {ids[0]: 1.0, "unoffered": 0.0}, "confidence": 1.0}}})

        with patch("world.systemone_context.count_prompt_tokens", return_value=4321), \
                patch.object(SystemOneProvider, "_verify_profile", new=AsyncMock()):
            with self.assertRaises(DecisionError) as error:
                async_to_sync(SystemOneProvider(transport=httpx.MockTransport(handler)).choose)(typed)

        self.assertEqual(error.exception.code, "invalid_answer")

    def test_system_one_rejects_one_choice_without_calling_ollama(self):
        source = packet()
        invalid_packets = [source.model_copy(update={"options": [source.options[0]]})]
        too_many = [source.options[index % len(source.options)].model_copy(update={"id": f"choice-{index}"})
                    for index in range(27)]
        invalid_packets.append(source.model_copy(update={"options": too_many}))

        for typed in invalid_packets:
            with self.subTest(option_count=len(typed.options)):
                calls = []
                transport = httpx.MockTransport(lambda request: calls.append(request) or httpx.Response(500))
                with self.assertRaises(DecisionError) as error:
                    async_to_sync(SystemOneProvider(transport=transport).choose)(typed)
                self.assertEqual(error.exception.code, "local_choice_limit")
                self.assertEqual(calls, [])

    def test_system_one_rejects_an_unverified_model_digest(self):
        with self.assertRaises(DecisionError) as error:
            verify_context_profile(model="d1:3b", model_digest="different-model-digest",
                                   template="", context_tokens=16384, version="0.40.21")

        self.assertEqual(error.exception.code, "local_model_unsupported")

    def test_system_one_falls_back_to_jev_with_the_same_frozen_packet(self):
        typed = packet()
        calls = []

        class LocalProvider:
            name = "system_one"

            async def choose(self, received):
                calls.append(("local", json.dumps(received.model_dump(mode="json"), separators=(",", ":")),
                              [item.id for item in received.options]))
                raise DecisionError("local_context_limit", "Request is too large for the verified local context")

        class HostedProvider:
            name = "jev"

            async def choose(self, received):
                calls.append(("hosted", json.dumps(received.model_dump(mode="json"), separators=(",", ":")),
                              [item.id for item in received.options]))
                answer = ChoiceAnswer(request_id=received.request_id, option_id=received.options[0].id,
                                      provider="jev", model="jev-test")
                return answer, {"usage": {"input_tokens": 20, "output_tokens": 0}}

        with patch("world.decision.SystemOneProvider", return_value=LocalProvider()), \
                patch("world.decision.JevProvider", return_value=HostedProvider()):
            provider = provider_for(DecisionProviderCode.SYSTEM_ONE)
            try:
                answer, evidence = async_to_sync(provider.choose)(typed)
            except DecisionError:
                answer, evidence = None, None

        self.assertIsNotNone(answer, "system_one must route a context failure to hosted Jev")
        self.assertEqual(answer.provider, "jev")
        self.assertEqual([call[0] for call in calls], ["local", "hosted"])
        self.assertEqual(calls[0][1:], calls[1][1:])
        self.assertEqual(evidence["requested_provider"], "system_one")
        self.assertEqual([item["provider"] for item in evidence["attempts"]], ["system_one", "jev"])
        self.assertEqual(evidence["attempts"][0]["outcome"], ProviderAttemptOutcome.CONTEXT_LIMIT.value)
        self.assertEqual(evidence["winner"]["provider"], DecisionProviderCode.JEV.value)

    def test_transient_local_unavailability_retries_once_then_uses_jev(self):
        typed = packet()
        local_calls = []
        hosted_calls = []

        class LocalProvider:
            name = "system_one"
            model = "d1:3b"

            async def choose(self, _packet):
                local_calls.append(True)
                raise DecisionError("local_unavailable", "Local endpoint unavailable", retryable=True)

        class HostedProvider:
            name = "jev"
            model = "jev-test"

            async def choose(self, received):
                hosted_calls.append(received.request_id)
                return (ChoiceAnswer(request_id=received.request_id, option_id=received.options[0].id,
                                     provider=self.name, model=self.model), {})

        provider = SystemOneWithJevFallback(
            local_provider=LocalProvider(), hosted_provider=HostedProvider(), deadline_seconds=2,
        )
        answer, evidence = async_to_sync(provider.choose)(typed)

        self.assertEqual(answer.provider, "jev")
        self.assertEqual(local_calls, [True, True])
        self.assertEqual(hosted_calls, [typed.request_id])
        self.assertEqual([item["outcome"] for item in evidence["attempts"]], [
            ProviderAttemptOutcome.UNAVAILABLE.value,
            ProviderAttemptOutcome.UNAVAILABLE.value,
            ProviderAttemptOutcome.ANSWERED.value,
        ])

    def test_single_option_is_resolved_without_local_or_hosted_provider_calls(self):
        typed = packet()
        typed = typed.model_copy(update={"options": [typed.options[0]]})

        local_calls = []

        class LocalProvider:
            name = "system_one"
            model = "d1:3b"

            async def choose(self, _received):
                local_calls.append(True)
                raise AssertionError("a single option must not call System One")

        hosted_calls = []

        class HostedProvider:
            name = "jev"

            async def choose(self, received):
                hosted_calls.append(received.request_id)
                return (ChoiceAnswer(request_id=received.request_id, option_id=received.options[0].id,
                                     provider=self.name, model="jev-test"), {})

        provider = SystemOneWithJevFallback(
            local_provider=LocalProvider(),
            hosted_provider=HostedProvider(), deadline_seconds=2,
        )
        answer, evidence = async_to_sync(provider.choose)(typed)

        self.assertEqual(answer.option_id, typed.options[0].id)
        self.assertEqual(answer.provider, "system_one")
        self.assertEqual(answer.probabilities, {typed.options[0].id: 1.0})
        self.assertEqual(local_calls, [])
        self.assertEqual(hosted_calls, [])
        self.assertEqual(evidence["attempts"], [])
        self.assertEqual(evidence["resolution"], "engine_sole_option")
        self.assertEqual(evidence["winner"]["probabilities"], {typed.options[0].id: 1.0})

    def test_system_one_retries_one_invalid_answer_before_falling_back(self):
        typed = packet()
        local_calls = []
        hosted_calls = []

        class LocalProvider:
            name = "system_one"
            model = "d1:3b"

            async def choose(self, received):
                local_calls.append(received.request_id)
                if len(local_calls) == 1:
                    raise DecisionError("invalid_answer", "Malformed local choice")
                return (ChoiceAnswer(request_id=received.request_id, option_id=received.options[1].id,
                                     provider="system_one", model=self.model), {})

        class HostedProvider:
            name = "jev"

            async def choose(self, received):
                hosted_calls.append(received.request_id)
                raise AssertionError("hosted fallback should not run after local retry succeeds")

        provider = SystemOneWithJevFallback(
            local_provider=LocalProvider(), hosted_provider=HostedProvider(), deadline_seconds=2,
        )
        answer, evidence = async_to_sync(provider.choose)(typed)

        self.assertEqual(answer.option_id, typed.options[1].id)
        self.assertEqual(local_calls, [typed.request_id, typed.request_id])
        self.assertEqual(hosted_calls, [])
        self.assertEqual([item["outcome"] for item in evidence["attempts"]],
                         [ProviderAttemptOutcome.INVALID_ANSWER.value, ProviderAttemptOutcome.ANSWERED.value])

    def test_direct_jev_and_scripted_modes_do_not_select_local_fallback(self):
        with patch("world.decision.SystemOneProvider") as local_factory, \
                patch("world.decision.JevProvider", return_value=object()) as jev_factory:
            scripted = provider_for(DecisionProviderCode.SCRIPTED)
            hosted = provider_for(DecisionProviderCode.JEV)

        self.assertIsInstance(scripted, ScriptedProvider)
        self.assertIs(hosted, jev_factory.return_value)
        local_factory.assert_not_called()

    def test_provider_chain_deadline_cancels_local_request_and_skips_jev(self):
        cancelled = []
        hosted_factory_calls = []

        class SlowLocalProvider:
            name = "system_one"
            model = "d1:3b"

            async def choose(self, _packet):
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.append(True)

        provider = SystemOneWithJevFallback(
            local_provider=SlowLocalProvider(),
            hosted_factory=lambda: hosted_factory_calls.append(True),
            deadline_seconds=0.02,
        )
        with self.assertRaises(DecisionError) as error:
            async_to_sync(provider.choose)(packet())

        self.assertEqual(error.exception.code, "provider_deadline_exceeded")
        self.assertTrue(cancelled)
        self.assertEqual(hosted_factory_calls, [])
        self.assertEqual(error.exception.provider_evidence["attempts"][0]["outcome"],
                         ProviderAttemptOutcome.DEADLINE_EXCEEDED.value)

    def test_lost_system_one_response_stops_local_retry_and_hosted_fallback(self):
        inference_posts = []
        hosted_factory_calls = []

        def transport_handler(request):
            inference_posts.append(request.url.path)
            raise httpx.ReadTimeout("response lost after local inference POST")

        local = SystemOneProvider(
            transport=httpx.MockTransport(transport_handler),
        )
        provider = SystemOneWithJevFallback(
            local_provider=local,
            hosted_factory=lambda: hosted_factory_calls.append(True),
            deadline_seconds=2,
        )

        with patch("world.systemone_context.count_prompt_tokens", return_value=1), \
                patch.object(SystemOneProvider, "_verify_profile", new=AsyncMock()):
            with self.assertRaises(DecisionError) as error:
                async_to_sync(provider.choose)(packet())

        self.assertEqual(error.exception.code, "ambiguous_provider_outcome")
        self.assertEqual(inference_posts, ["/v1/systemone"])
        self.assertEqual(hosted_factory_calls, [])

    def test_lost_jev_response_does_not_repeat_its_post(self):
        calls = []

        def transport_handler(request):
            calls.append(request.url.path)
            raise httpx.ReadTimeout("response lost after hosted inference POST")

        provider = JevProvider(
            route="typesafe", api_key="test-key",
            transport=httpx.MockTransport(transport_handler),
        )

        with self.assertRaises(DecisionError) as error:
            async_to_sync(provider.choose)(packet())

        self.assertEqual(error.exception.code, "ambiguous_provider_outcome")
        self.assertEqual(calls, ["/v1/systemone"])

    def test_provider_chain_deadline_cancels_a_slow_jev_fallback(self):
        hosted_cancelled = []

        class LocalContextFailure:
            name = "system_one"

            async def choose(self, _packet):
                raise DecisionError("local_context_limit", "Outside local context")

        class SlowHostedProvider:
            name = "jev"
            model = "jev-test"

            async def choose(self, _packet):
                try:
                    await asyncio.Event().wait()
                finally:
                    hosted_cancelled.append(True)

        provider = SystemOneWithJevFallback(
            local_provider=LocalContextFailure(), hosted_provider=SlowHostedProvider(), deadline_seconds=0.02,
        )
        with self.assertRaises(DecisionError) as error:
            async_to_sync(provider.choose)(packet())

        self.assertEqual(error.exception.code, "provider_deadline_exceeded")
        self.assertTrue(hosted_cancelled)
        self.assertEqual([item["provider"] for item in error.exception.provider_evidence["attempts"]],
                         ["system_one", "jev"])
        self.assertEqual(error.exception.provider_evidence["attempts"][-1]["outcome"],
                         ProviderAttemptOutcome.DEADLINE_EXCEEDED.value)

    def test_jev_guard_blocks_oversized_fallback_without_sending_the_packet(self):
        original = packet()
        oversized = original.model_copy(update={
            "person": original.person.model_copy(update={"name": "X" * 80_000}),
        })
        hosted_requests = []

        class LocalContextFailure:
            name = "system_one"
            model = "d1:3b"

            async def choose(self, _packet):
                raise DecisionError("local_context_limit", "Outside local context")

        hosted = JevProvider(route="typesafe", api_key="test-key", transport=httpx.MockTransport(
            lambda request: hosted_requests.append(request) or httpx.Response(500),
        ))
        provider = SystemOneWithJevFallback(local_provider=LocalContextFailure(), hosted_provider=hosted)

        with self.assertRaises(DecisionError) as error:
            async_to_sync(provider.choose)(oversized)

        self.assertEqual(error.exception.code, "context_limit")
        self.assertEqual(hosted_requests, [])
        self.assertEqual([item["provider"] for item in error.exception.provider_evidence["attempts"]],
                         ["system_one", "jev"])
        self.assertNotIn("X" * 100, str(error.exception.provider_evidence))

    def test_packet_rejects_direct_report_context_without_a_matching_offer_choice(self):
        raw = packet().model_dump(mode="json")
        raw["direct_reports"] = [{"id": "staff-housekeeper", "name": "Mara Housekeeper",
                                  "job_code": "housekeeper"}]

        with self.assertRaisesRegex(ValidationError, "direct-report context must match task offer choices"):
            DecisionPacket.model_validate(raw)

    def test_supervisor_can_send_a_typed_task_offer_to_an_eligible_direct_report(self):
        raw = packet().model_dump(mode="json")
        raw["person"]["role"] = "staff"
        raw["person"]["staff_profile"] = {
            "job_code": "head_chef", "title": "Head Chef", "department": "kitchen",
            "reports_to": {"id": "staff-manager", "name": "Manager", "job_code": "hotel_manager"},
        }
        raw["direct_reports"] = [{"id": "staff-cook-1", "name": "Morgan Cook", "job_code": "cook"}]
        raw["staff_work_definitions"] = {
            StaffWorkName.KITCHEN_PREPARATION.value:
                STAFF_WORK_DEFINITIONS[StaffWorkName.KITCHEN_PREPARATION].model_dump(mode="json")
        }
        raw["options"] = [{
            "id": "offer:kitchen-prep:day-1:staff-cook-1",
            "kind": "staff_task_offer",
            "action": "offer",
            "task_id": "kitchen-preparation:day-1",
            "task_code": "kitchen_preparation",
            "task_status": "available",
            "owner_person_id": None,
            "target_person_id": "staff-cook-1",
            "target_location_id": "kitchen",
            "target_location_name": "Kitchen",
            "reason": "This available kitchen task is eligible for a direct-report cook.",
            "label": "Offer kitchen preparation to Morgan Cook",
            "estimated_duration_seconds": 1800,
        }]

        try:
            typed = DecisionPacket.model_validate(raw)
        except ValidationError as error:
            self.fail(f"A valid direct-report task offer was rejected: {error}")

        self.assertEqual(typed.options[0].kind, "staff_task_offer")
        self.assertEqual(typed.options[0].target_person_id, "staff-cook-1")

    def test_jev_describes_task_offer_choices_without_activity_only_fields(self):
        raw = packet().model_dump(mode="json")
        raw["person"]["role"] = "staff"
        raw["person"]["staff_profile"] = {
            "job_code": "hotel_manager", "title": "Hotel Manager", "department": "management",
            "reports_to": None,
        }
        raw["direct_reports"] = [{"id": "staff-housekeeper", "name": "Mara Housekeeper",
                                  "job_code": "housekeeper"}]
        raw["staff_work_definitions"] = {
            StaffWorkName.GUEST_ROOM_CLEANING.value:
                STAFF_WORK_DEFINITIONS[StaffWorkName.GUEST_ROOM_CLEANING].model_dump(mode="json")
        }
        raw["options"] = [{
            "id": "offer:room-cleaning:room-101:staff-housekeeper", "kind": "staff_task_offer",
            "action": "offer", "task_id": "room-cleaning:room-101",
            "task_code": "guest_room_cleaning", "task_status": "available",
            "owner_person_id": None, "target_person_id": "staff-housekeeper",
            "target_location_id": "room-101", "target_location_name": "Room 101",
            "reason": "This available guest-room cleaning task is eligible for the housekeeper.",
            "label": "Offer guest-room cleaning in Room 101 to Mara Housekeeper",
            "estimated_duration_seconds": 600,
        }, {
            "id": "offer:room-cleaning:room-102:staff-housekeeper", "kind": "staff_task_offer",
            "action": "offer", "task_id": "room-cleaning:room-102",
            "task_code": "guest_room_cleaning", "task_status": "available",
            "owner_person_id": None, "target_person_id": "staff-housekeeper",
            "target_location_id": "room-102", "target_location_name": "Room 102",
            "reason": "This available guest-room cleaning task is eligible for the housekeeper.",
            "label": "Offer guest-room cleaning in Room 102 to Mara Housekeeper",
            "estimated_duration_seconds": 600,
        }]
        typed = DecisionPacket.model_validate(raw)
        calls = []

        def transport(endpoint, body, headers, timeout):
            calls.append(body)
            option_id = typed.options[0].id
            return 200, {"model": "jev-prototype", "usage": {}, "answers": {
                typed.request_id: {"type": "choice", "choice": option_id,
                                  "probabilities": {option.id: 0.5 for option in typed.options}}
            }}

        answer, _ = async_to_sync(JevProvider(
            route="typesafe", api_key="test-key", transport=httpx_transport(transport),
        ).choose)(typed)

        self.assertEqual(answer.option_id, typed.options[0].id)
        criterion = calls[0]["questions"][typed.request_id]["criteria"][typed.options[0].id]
        self.assertIn("Task action: offer", criterion)
        self.assertIn("Mara Housekeeper", criterion)
        self.assertIn("Eligible because", criterion)
        second_criterion = calls[0]["questions"][typed.request_id]["criteria"][typed.options[1].id]
        self.assertIn("Room 101", criterion)
        self.assertIn("Room 102", second_criterion)
        self.assertNotEqual(criterion, second_criterion)

    def test_jev_explains_recipient_offer_response_target_location(self):
        raw = task_packet().model_dump(mode="json")
        raw["contract_version"] = 38
        raw["options"] = [{
            "id": "offer:kitchen-prep:day-1:accept", "kind": "staff_task_offer",
            "action": "accept", "task_id": "kitchen-prep:day-1",
            "task_code": "kitchen_preparation", "task_status": "offered",
            "owner_person_id": None, "target_person_id": "p1", "commitment": "shift_duty",
            "offered_by_person_id": "staff-head-chef", "offer_expires_at": 65_000,
            "target_location_id": "kitchen", "target_location_name": "Kitchen",
            "reason": "Your supervisor offered kitchen work at the kitchen.",
            "label": "Accept: kitchen preparation in Kitchen",
            "estimated_duration_seconds": 1800,
        }]
        # Commitment was added in contract 39; this recipient-offer packet is
        # a genuine v38 fixture and must omit the newer field.
        raw["options"][0].pop("commitment", None)
        typed = DecisionPacket.model_validate(raw)
        calls = []

        def transport(endpoint, body, headers, timeout):
            calls.append(body)
            option_id = typed.options[0].id
            return 200, {"model": "jev-prototype", "usage": {}, "answers": {
                typed.request_id: {"type": "choice", "choice": option_id,
                                  "probabilities": {option_id: 1.0}}
            }}

        async_to_sync(JevProvider(
            route="typesafe", api_key="test-key", transport=httpx_transport(transport),
        ).choose)(typed)

        criterion = calls[0]["questions"][typed.request_id]["criteria"][typed.options[0].id]
        self.assertIn("Kitchen", criterion)
        self.assertIn("Task action: accept", criterion)

    def test_staff_offer_commitment_contract_remains_at_v39(self):
        legacy = DecisionPacket.model_validate(staff_offer_acceptance_packet(
            38, commitment=None,
        ))
        self.assertIsNone(legacy.options[0].commitment)

        for version in (39, CONTRACT_VERSION):
            with self.subTest(version=version):
                frozen = DecisionPacket.model_validate(staff_offer_acceptance_packet(version))
                option = frozen.options[0]
                answer = ChoiceAnswer(
                    request_id=frozen.request_id, option_id=option.id, provider="scripted",
                )
                self.assertEqual(answer.option_id, option.id)
                self.assertEqual(option.commitment, "shift_duty")

                with self.assertRaisesRegex(ValidationError, "commitment must match current duty"):
                    DecisionPacket.model_validate(staff_offer_acceptance_packet(version, commitment=None))
                with self.assertRaisesRegex(ValidationError, "commitment must match current duty"):
                    DecisionPacket.model_validate(staff_offer_acceptance_packet(
                        version, commitment="voluntary",
                    ))

    def test_category_selection_candidate_rooms_are_not_sent_to_the_provider(self):
        raw = task_packet().model_dump(mode="json")
        raw["person"]["staff_profile"] = {
            "job_code": "housekeeper", "title": "Housekeeper", "department": "housekeeping",
            "reports_to": {"id": "staff-manager", "name": "Manager", "job_code": "hotel_manager"},
            "schedule_code": "day_housekeeper", "shift_code": "day", "duty_state": "on_shift",
            "remaining_shift_seconds": 25_200,
        }
        raw["staff_work_definitions"] = {
            StaffWorkName.GUEST_ROOM_CLEANING.value:
                STAFF_WORK_DEFINITIONS[StaffWorkName.GUEST_ROOM_CLEANING].model_dump(mode="json")
        }
        candidate_ids = [f"guest_room_cleaning:room-{index:03}:001" for index in range(1, 54)]
        raw["options"] = [{
            "id": "task-category:guest_room_cleaning:accept", "kind": "task", "action": "accept",
            "task_id": None, "candidate_task_ids": candidate_ids,
            "task_code": "guest_room_cleaning", "task_status": "available", "owner_person_id": None,
            "commitment": "shift_duty", "remaining_shift_seconds": 25_200,
            "reason": "53 room-cleaning tasks are eligible; the engine assigns a room after acceptance.",
            "label": "Accept room-cleaning work", "estimated_duration_seconds": 1_200,
        }]
        typed = DecisionPacket.model_validate(raw)

        body, criteria = build_decision_body(typed, "d1:3b")
        provider_payload = json.dumps(body)

        self.assertIn("engine assigns a room after acceptance", criteria[typed.options[0].id])
        self.assertNotIn(candidate_ids[0], provider_payload)
        self.assertNotIn(candidate_ids[-1], provider_payload)

    def test_supervisor_task_offer_requires_an_eligible_listed_direct_report(self):
        raw = packet().model_dump(mode="json")
        raw["person"]["role"] = "staff"
        raw["person"]["staff_profile"] = {
            "job_code": "head_chef", "title": "Head Chef", "department": "kitchen",
            "reports_to": {"id": "staff-manager", "name": "Manager", "job_code": "hotel_manager"},
        }
        raw["direct_reports"] = [{"id": "staff-cook-1", "name": "Morgan Cook", "job_code": "cook"}]
        raw["staff_work_definitions"] = {
            StaffWorkName.KITCHEN_PREPARATION.value:
                STAFF_WORK_DEFINITIONS[StaffWorkName.KITCHEN_PREPARATION].model_dump(mode="json")
        }
        raw["options"] = [{
            "id": "offer:kitchen-prep:day-1:staff-reception",
            "kind": "staff_task_offer",
            "action": "offer",
            "task_id": "kitchen-preparation:day-1",
            "task_code": "kitchen_preparation",
            "task_status": "available",
            "owner_person_id": None,
            "target_person_id": "staff-reception",
            "target_location_id": "kitchen",
            "target_location_name": "Kitchen",
            "reason": "The task is not eligible for the named recipient.",
            "label": "Offer kitchen preparation to reception",
            "estimated_duration_seconds": 1800,
        }]

        with self.assertRaisesRegex(ValidationError, "eligible direct report"):
            DecisionPacket.model_validate(raw)

    def test_offer_response_is_only_valid_for_the_packet_person(self):
        raw = task_packet().model_dump(mode="json")
        raw["options"] = [{
            "id": "offer:kitchen-prep:day-1:staff-cook-2",
            "kind": "staff_task_offer",
            "action": "accept",
            "task_id": "kitchen-prep:day-1",
            "task_code": "kitchen_preparation",
            "task_status": "offered",
            "owner_person_id": None,
            "target_person_id": "staff-cook-2",
            "target_location_id": "kitchen",
            "target_location_name": "Kitchen",
            "reason": "This offer is addressed to another cook.",
            "label": "Accept kitchen preparation",
            "estimated_duration_seconds": 1800,
        }]

        with self.assertRaisesRegex(ValidationError, "this person's pending offer"):
            DecisionPacket.model_validate(raw)

    def test_offer_response_requires_the_direct_supervisor_context(self):
        raw = task_packet().model_dump(mode="json")
        raw["person"]["staff_profile"]["reports_to"] = None
        raw["options"] = [{
            "id": "offer:kitchen-prep:day-1:staff-cook-1",
            "kind": "staff_task_offer",
            "action": "accept",
            "task_id": "kitchen-prep:day-1",
            "task_code": "kitchen_preparation",
            "task_status": "offered",
            "owner_person_id": None,
            "target_person_id": "staff-cook-1",
            "target_location_id": "kitchen",
            "target_location_name": "Kitchen",
            "offered_by_person_id": "staff-head-chef",
            "offer_expires_at": raw["simulation_time"] + 300,
            "reason": "A supervisor offered this work.",
            "label": "Accept kitchen preparation",
            "estimated_duration_seconds": 1800,
            "commitment": "shift_duty",
        }]

        with self.assertRaisesRegex(ValidationError, "this person's pending offer"):
            DecisionPacket.model_validate(raw)

    def test_frozen_catalog_explains_local_water_semantics(self):
        raw = packet().model_dump(mode="json")

        water = raw["activity_definitions"].get("drink_water")
        self.assertIsNotNone(water)
        self.assertEqual(water["local_only"], True)
        self.assertEqual(water["duration_seconds"], 5)
        self.assertEqual(water["effect"], {"thirst": -1.0})
        self.assertIn("quench_thirst", raw["intention_definitions"])
        self.assertNotIn("obtain_drink", raw["intention_definitions"])

    def test_room_access_choices_are_explained_to_both_decision_providers(self):
        raw = packet().model_dump(mode="json")
        raw["person"]["role"] = "staff"
        raw["person"]["staff_profile"] = {
            "job_code": "housekeeper", "title": "Housekeeper", "department": "housekeeping",
            "reports_to": {"id": "manager", "name": "Manager", "job_code": "hotel_manager"},
        }
        raw["room_visit_access"] = [{
            "request_id": "room-visit:clean-room-1:001", "task_id": "clean-room-1",
            "target_location_id": "room-1", "deadline_at": 65_100,
            "permission_granted": False,
        }]
        raw["options"] = [{
            "id": f"room-visit:room-visit:clean-room-1:001:{action.value}",
            "kind": "room_visit_access", "request_id": "room-visit:clean-room-1:001",
            "action": action.value, "reason": "No permission was granted; occupancy remains unknown.",
            "label": label, "estimated_duration_seconds": 0,
        } for action, label in ((RoomVisitAccessActionName.USE_KEY, "Use the work key"),
                                (RoomVisitAccessActionName.LEAVE, "Leave this room for now"))]
        typed = DecisionPacket.model_validate(raw)
        calls = []

        def transport(endpoint, body, headers, timeout):
            calls.append(body)
            return 200, {"model": "jev-prototype", "usage": {}, "answers": {
                "request-1": {"type": "choice", "choice": typed.options[0].id,
                              "probabilities": {option.id: 0.5 for option in typed.options}}
            }}

        scripted_answer, _ = ScriptedProvider().choose(typed)
        jev_answer, _ = async_to_sync(JevProvider(
            route="typesafe", api_key="test-key", transport=httpx_transport(transport),
        ).choose)(typed)

        self.assertIn(scripted_answer.option_id, {option.id for option in typed.options})
        self.assertEqual(jev_answer.option_id, typed.options[0].id)
        criteria = calls[0]["questions"]["request-1"]["criteria"]
        self.assertIn("Use the work key", criteria[typed.options[0].id])
        self.assertIn("without permission to enter", criteria[typed.options[0].id])
        self.assertIn("does not say whether any individual occupant responded", criteria[typed.options[0].id])
        self.assertEqual(calls[0]["state"]["room_visit_access"], [{
            "request_id": "room-visit:clean-room-1:001",
            "task_id": "clean-room-1",
            "target_location_id": "room-1",
            "deadline_at": 65_100,
            "permission_granted": False,
        }])

    def test_frozen_packet_rejects_an_intention_not_supported_by_activity_pressure(self):
        raw = packet().model_dump(mode="json")
        raw["options"][1]["intention_code"] = "obtain_food"

        with self.assertRaisesRegex(ValidationError, "activity pressure does not support its intention"):
            DecisionPacket.model_validate(raw)

    def test_person_needs_are_the_single_pressure_source_for_choice(self):
        typed = packet()
        answer, _ = ScriptedProvider().choose(typed)

        self.assertEqual(answer.option_id, "eat")

    def test_task_choice_is_valid_without_a_fake_activity_or_pressure_intention(self):
        typed = task_packet()

        self.assertEqual(typed.options[0].kind, "task")
        self.assertEqual(typed.options[0].task_id, "kitchen-prep:day-1")

    def test_task_only_scripted_choice_selects_the_available_work(self):
        answer, _ = ScriptedProvider().choose(task_packet())

        self.assertEqual(answer.option_id, "task:kitchen-prep:day-1")

    def test_task_only_jev_choice_explains_work_without_fabricating_a_purpose(self):
        calls = []

        def transport(endpoint, body, headers, timeout):
            calls.append(body)
            return 200, {"model": "jev-prototype", "usage": {}, "answers": {
                "request-1": {"type": "choice", "choice": "task:kitchen-prep:day-1",
                              "probabilities": {"task:kitchen-prep:day-1": 1.0}}
            }}

        answer, _ = async_to_sync(JevProvider(
            route="typesafe", api_key="test-key", transport=httpx_transport(transport),
        ).choose)(task_packet())

        self.assertEqual(answer.option_id, "task:kitchen-prep:day-1")
        criterion = calls[0]["questions"]["request-1"]["criteria"]["task:kitchen-prep:day-1"]
        self.assertIn("Task action: accept", criterion)
        self.assertIn("Eligible because: A kitchen-preparation task is available", criterion)
        self.assertNotIn("Purpose: None", criterion)

    def test_task_packet_rejects_guest_and_wrong_owner_choices(self):
        guest_raw = task_packet().model_dump(mode="json")
        guest_raw["person"]["role"] = "guest"
        guest_raw["person"]["staff_profile"] = None
        with self.assertRaisesRegex(ValidationError, "not eligible for this person's job"):
            DecisionPacket.model_validate(guest_raw)

        with self.assertRaisesRegex(ValidationError, "only valid for the owning person"):
            task_packet(action="resume", status="paused", owner="another-person")

        with self.assertRaisesRegex(ValidationError, "only unowned available work can be accepted"):
            task_packet(action="accept", status="paused", owner="p1")

    def test_scripted_choice_tracks_recreation_pressure_without_duplicate_values(self):
        original = packet()
        person = original.person.model_copy(update={
            "needs": {**original.person.needs, "hunger": 0.1, "recreation": 0.8},
        })
        watch_tv = DecisionOption(id="tv", kind="watch_tv", activity_code="watch_tv",
                                  intention_code="recreation", setting="communal",
                                  reason="recreation pressure", label="Watch TV", estimated_duration_seconds=1800)
        choices = original.model_copy(update={"person": person, "options": [original.options[0], watch_tv],
                                              "intention_definitions": {
                                                  **original.intention_definitions,
                                                  IntentionName.RECREATION:
                                                      INTENTION_DEFINITIONS[IntentionName.RECREATION],
                                              }})

        answer, _ = ScriptedProvider().choose(choices)

        self.assertEqual(answer.option_id, "tv")

    def test_packet_rejects_the_previous_contract_revision(self):
        raw = packet().model_dump(mode="json")
        raw["contract_version"] = MIN_SUPPORTED_CONTRACT_VERSION - 1

        with self.assertRaises(ValidationError):
            DecisionPacket.model_validate(raw)

    def test_frozen_packet_rejects_an_activity_outside_its_role_setting_eligibility(self):
        raw = packet().model_dump(mode="json")
        eat = next(option for option in raw["options"] if option["activity_code"] == "eat")
        eat["setting"] = "private"

        with self.assertRaisesRegex(ValidationError, "not eligible for this person's role and setting"):
            DecisionPacket.model_validate(raw)

    def test_frozen_packets_reject_invalid_shared_catalog_values(self):
        invalid_catalog_edits = [
            ("pressure threshold", "pressure_definitions", "hunger", ("offers_at",), 1.01),
            ("activity duration", "activity_definitions", "eat", ("duration_seconds",), 0),
            ("activity effect", "activity_definitions", "eat", ("effect", "hunger"), 1.1),
            ("setting scalar", "setting_definitions", "private", ("privacy",), -0.1),
            ("trait definition", "trait_definitions", "composure", ("meaning",), None),
        ]
        for label, collection, name, path, value in invalid_catalog_edits:
            with self.subTest(label=label):
                raw = packet().model_dump(mode="json")
                target = raw[collection][name]
                for field in path[:-1]:
                    target = target[field]
                if value is None:
                    target.pop(path[-1])
                else:
                    target[path[-1]] = value

                with self.assertRaises(ValidationError):
                    DecisionPacket.model_validate(raw)

    def test_scripted_provider_selects_the_option_for_the_greatest_pressure(self):
        answer, evidence = ScriptedProvider().choose(packet())

        self.assertEqual(answer.option_id, "eat")
        self.assertEqual(evidence["provider"], "scripted")

    def test_jev_provider_sends_the_frozen_packet_and_accepts_only_an_offered_id(self):
        for route, endpoint in (("typesafe", "https://api.typesafe.ai/v1/systemone"),
                                ("openrouter", "https://openrouter.ai/api/alpha/decisions")):
            with self.subTest(route=route):
                calls = []

                def transport(target, body, headers, timeout):
                    calls.append((target, body, headers, timeout))
                    return 200, {"model": "jev-prototype", "usage": {"input_tokens": 17}, "answers": {
                        "request-1": {"type": "choice", "choice": "drink_water",
                                      "probabilities": {"eat": 0.1, "drink_water": 0.9}}
                    }}

                answer, evidence = async_to_sync(JevProvider(
                    route=route, api_key="test-key", transport=httpx_transport(transport),
                ).choose)(packet())

                self.assertEqual(answer.option_id, "drink_water")
                self.assertEqual(calls[0][0], endpoint)
                body = calls[0][1]
                state = body["state"]
                criteria = body["questions"]["request-1"]["criteria"]
                self.assertIsInstance(state, dict)
                self.assertEqual(state["person"]["needs"]["hunger"], 0.7)
                self.assertIn("0 (no current pressure)", state["terms"]["pressure"])
                self.assertIn("1 (highest defined urgency)", state["terms"]["pressure"])
                self.assertIn("not probability", state["terms"]["pressure"])
                self.assertIn("simulated seconds since Day 1 00:00", state["terms"]["simulation_time"])
                self.assertIn("64,800 seconds is Day 1 18:00", state["terms"]["simulation_time"])
                self.assertEqual(state.get("known_evidence"), [{
                    "subject_kind": "world", "subject_id": "road", "predicate": "status",
                    "value": "closed", "kind": "reported", "source": "reception",
                    "learned_at": 10, "effective_at": 10, "source_event_sequence": 1,
                    "corrects_event_sequence": None,
                }])
                self.assertEqual(state.get("known_understanding"), [{
                    "subject_kind": "world", "subject_id": "road", "predicate": "status",
                    "effective_at": 10, "status": "consistent", "value": "closed",
                    "evidence": [{"value": "closed", "kind": "reported", "source": "reception",
                                  "learned_at": 10, "effective_at": 10, "source_event_sequence": 1,
                                  "corrects_event_sequence": None}],
                }])
                self.assertNotIn("known_facts", state)
                self.assertNotIn("owner_id", state["known_evidence"][0])
                self.assertNotIn("options", state)
                self.assertNotIn("pressures", state)
                self.assertIn("Eat at the restaurant", criteria["eat"])
                self.assertIn("hungry", criteria["eat"])
                self.assertIn("Shared dining space with ordinary interaction possible", criteria["eat"])
                self.assertIn("300 simulated seconds", criteria["eat"])
                self.assertIn("Drink water here", criteria["drink_water"])
                self.assertIn("Purpose: Get food", criteria["eat"])
                self.assertIn("Purpose: Quench thirst", criteria["drink_water"])
                self.assertIn("thirsty", criteria["drink_water"])
                self.assertEqual(evidence["usage"]["input_tokens"], 17)
                self.assertNotIn("test-key", str(evidence))

    def test_jev_provider_rejects_a_choice_that_was_not_in_the_frozen_packet(self):
        def transport(endpoint, body, headers, timeout):
            return 200, {"model": "jev-prototype", "usage": {}, "answers": {
                "request-1": {"type": "choice", "choice": "leave",
                              "probabilities": {"eat": 0.5, "drink_water": 0.5}}
            }}

        provider = JevProvider(route="typesafe", api_key="test-key", transport=httpx_transport(transport))
        with self.assertRaises(DecisionError) as error:
            async_to_sync(provider.choose)(packet())

        self.assertEqual(error.exception.code, "invalid_answer")

    def test_jev_http_retry_ceiling_remains_three_requests(self):
        calls = []
        typed = packet()

        def transport(_endpoint, _body, _headers, _timeout):
            calls.append(True)
            if len(calls) < 3:
                return 503, None
            return 200, {"model": "jev-prototype", "usage": {"input_tokens": 12}, "answers": {
                typed.request_id: {"type": "choice", "choice": typed.options[0].id,
                                  "probabilities": {option.id: 0.5 for option in typed.options}}
            }}

        answer, evidence = async_to_sync(JevProvider(
            route="typesafe", api_key="test-key", transport=httpx_transport(transport),
        ).choose)(typed)

        self.assertEqual(answer.option_id, typed.options[0].id)
        self.assertEqual(len(calls), 3)
        self.assertEqual(evidence["attempts"], 3)
