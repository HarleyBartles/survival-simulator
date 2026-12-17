from dataclasses import dataclass

from django.test import SimpleTestCase

import world.codex as codex
from world.codex import (
    ActivityName, DecisionOption, IntentionName, PersonState,
    PressureDeferralState, PressureName, StaffDutyStateName, StaffJobName, StaffProfile,
)
from world.decision_composition import (
    ActionAdapter,
    ActionDefinition,
    CandidateContext,
    DomainCatalog,
    IntentionDefinition,
    LocationServiceDefinition,
    LocationServiceOffering,
    NeedDefinition,
    ThingDefinition,
    location_activity_offerings,
    local_activity_option_provider,
)
from world.rules import DOMAIN_CATALOG


@dataclass(frozen=True)
class SyntheticOption:
    id: str
    action_code: str
    intention_code: str


class DomainCatalogCompositionTests(SimpleTestCase):
    def test_location_activity_service_projects_only_visible_typed_capabilities(self):
        service = LocationServiceDefinition(
            "drinking_water", ("water",),
            ("activity:drink_water", "activity:travel_to_water_source"),
            "Location.activities",
        )
        context = CandidateContext(
            "run", "owner", 12, 3,
            type("Owner", (), {"location_id": "lounge"})(),
            visible_locations=(
                {"id": "lounge", "activities": ["drink_water"],
                 "setting": "public", "access_roles": ["guest"]},
                {"id": "remote", "activities": ["drink_water", "sleep"],
                 "setting": "private", "access_roles": ["staff"]},
            ),
        )

        offerings = location_activity_offerings(context, service)

        self.assertEqual(offerings, (
            LocationServiceOffering("drinking_water", "lounge",
                                    ("activity:drink_water",), "public", ("guest",)),
            LocationServiceOffering("drinking_water", "remote",
                                    ("activity:drink_water",), "private", ("staff",)),
        ))

    def test_generic_local_activity_provider_cannot_offer_remote_capability(self):
        emitted = []
        provider = local_activity_option_provider(
            "activity:drink_water",
            lambda context, offering: emitted.append(offering.location_code) or
            SyntheticOption("drink-here", "activity:drink_water", "get_water"),
        )
        context = CandidateContext(
            "run", "owner", 12, 3,
            type("Owner", (), {"location_id": "lounge"})(),
        )
        offerings = (
            LocationServiceOffering("drinking_water", "lounge",
                                    ("activity:drink_water",), "public", ("guest",)),
            LocationServiceOffering("drinking_water", "remote",
                                    ("activity:drink_water",), "public", ("guest",)),
            LocationServiceOffering("reading", "lounge",
                                    ("activity:read",), "public", ("guest",)),
        )

        options = provider(context, offerings)

        self.assertEqual([item.id for item in options], ["drink-here"])
        self.assertEqual(emitted, ["lounge"])

    def test_catalog_derives_and_routes_visible_local_capability_to_action_provider(self):
        catalog = DomainCatalog()
        catalog.register_need(NeedDefinition("thirst", ("get_water",), "needs.thirst", 0.6))
        catalog.register_thing(ThingDefinition("water", "Drinking water"))
        catalog.register_intention(IntentionDefinition(
            "get_water", "Get water", "Quench thirst", ("thirst",),
            ("activity:drink_water",), "retain_until_satisfied",
        ))
        catalog.register_service(LocationServiceDefinition(
            "drinking_water", ("water",), ("activity:drink_water",),
            "Location.activities",
        ))
        catalog.register_action(ActionDefinition(
            "activity:drink_water", ("get_water",), "SyntheticOption", "eligible",
            "apply", "complete", service_codes=("drinking_water",),
            option_provider_key="local_drink_options",
        ))
        catalog.register_handler("local_drink_options", local_activity_option_provider(
            "activity:drink_water",
            lambda _context, offering: SyntheticOption(
                f"drink:{offering.location_code}", "activity:drink_water", "get_water",
            ),
        ))
        catalog.register_handler("eligible", lambda _payload, _context, _offerings: True)
        catalog.register_handler("apply", lambda _payload, _context: None)
        catalog.register_handler("complete", lambda _context: True)
        catalog.register_handler("retain_until_satisfied", lambda _context: False)
        owner = type("Owner", (), {"location_id": "lounge"})()
        context = CandidateContext(
            "run", "owner", 12, 3, owner,
            visible_locations=(
                {"id": "lounge", "activities": ["drink_water"],
                 "setting": "public", "access_roles": ["guest"]},
                {"id": "remote", "activities": ["drink_water"],
                 "setting": "public", "access_roles": ["guest"]},
            ),
        )

        catalog.validate(require_handlers=True)
        composition = catalog.derive(context, active_intention="get_water")

        self.assertEqual(composition.phase, "action")
        self.assertEqual([item.payload.id for item in composition.actions], ["drink:lounge"])

    def test_explicit_owner_evidence_provider_overrides_location_activity_projection(self):
        catalog = DomainCatalog()
        catalog.register_thing(ThingDefinition("water", "Water"))
        catalog.register_intention(IntentionDefinition(
            "get_water", "Get water", "Obtain water", (), ("travel",), "retain",
        ))
        catalog.register_service(LocationServiceDefinition(
            "known_water_source", ("water",), ("travel",),
            "Location.activities", "owner_water_evidence",
        ))
        catalog.register_action(ActionDefinition(
            "travel", ("get_water",), "SyntheticOption", "eligible", "apply",
            "complete", service_codes=("known_water_source",),
            option_provider_key="travel_options",
        ))
        seen_offerings = []
        catalog.register_handler("owner_water_evidence", lambda _context: ("owner-source",))
        catalog.register_handler("travel_options", lambda _context, offerings:
                                 (seen_offerings.extend(offerings) or ()))
        catalog.register_handler("eligible", lambda _payload, _context, _offerings: True)
        catalog.register_handler("apply", lambda _payload, _context: None)
        catalog.register_handler("complete", lambda _context: True)
        catalog.register_handler("retain", lambda _context: False)
        context = CandidateContext(
            "run", "owner", 12, 3,
            type("Owner", (), {"location_id": "reception"})(),
            visible_locations=({"id": "reception", "activities": ["drink_water"],
                                "setting": "public", "access_roles": ["guest"]},),
        )

        catalog.derive(context, active_intention="get_water")

        self.assertEqual(seen_offerings, ["owner-source"])

    def test_real_catalog_offers_registered_local_drink_from_current_capability(self):
        owner = PersonState(
            id="guest-1", name="Sam", role="guest", age=34, gender="nonbinary",
            party_code="party-1", location_id="lounge", known_location_codes=["lounge"],
            needs={"hunger": 0.1, "thirst": 0.8, "fatigue": 0.1,
                   "recreation": 0.1, "danger": 0.0},
            traits={"composure": 0.7, "risk_tolerance": 0.5,
                    "social_preference": 0.5, "patience": 0.5},
        )
        context = CandidateContext(
            "run-1", owner.id, 64_800, 4, owner,
            visible_locations=({
                "id": "lounge", "name": "Lounge", "activities": ["drink_water"],
                "access_roles": ["guest", "staff"], "party_code": None,
                "setting": "communal", "sleeping_capacity": None,
            },),
            reachable_location_codes=frozenset({"lounge"}),
            values={"current_activity": None, "current_activity_interruptible": False,
                    "active_role_work_obligation": False},
        )

        composition = DOMAIN_CATALOG.derive(context, active_intention="get_water")

        self.assertEqual(composition.phase, "action")
        self.assertEqual(len(composition.actions), 1)
        option = composition.actions[0].payload
        self.assertEqual(composition.actions[0].action_code, "activity:drink_water")
        self.assertEqual(option.id, "drink_water:lounge")
        self.assertEqual(option.activity_code, "drink_water")
        self.assertIsNone(option.target_location_id)

    def test_registered_local_drink_provider_keeps_pressure_access_and_activity_gates(self):
        def derive(*, thirst=0.8, deferral=None, activities=("drink_water",),
                   access_roles=("guest", "staff"), current_activity=None,
                   current_activity_interruptible=False,
                   active_intention=IntentionName.GET_WATER.value):
            owner = PersonState(
                id="guest-1", name="Sam", role="guest", age=34, gender="nonbinary",
                party_code="party-1", location_id="lounge", known_location_codes=["lounge"],
                needs={"hunger": 0.1, "thirst": thirst, "fatigue": 0.1,
                       "recreation": 0.1, "danger": 0.0},
                traits={"composure": 0.7, "risk_tolerance": 0.5,
                        "social_preference": 0.5, "patience": 0.5},
                pressure_deferrals=({PressureName.THIRST: deferral} if deferral else {}),
            )
            location = {
                "id": "lounge", "name": "Lounge", "activities": list(activities),
                "access_roles": list(access_roles), "party_code": None,
                "setting": "communal", "sleeping_capacity": None,
            }
            context = CandidateContext(
                "run-1", owner.id, 64_800, 4, owner,
                visible_locations=(location,), reachable_location_codes=frozenset({"lounge"}),
                values={"current_activity": current_activity,
                        "current_activity_interruptible": current_activity_interruptible,
                        "active_role_work_obligation": False},
            )
            composition = DOMAIN_CATALOG.derive(context, active_intention=active_intention)
            return composition.actions if active_intention else composition.intentions

        self.assertEqual(derive(thirst=0.1), ())
        self.assertEqual(derive(deferral=PressureDeferralState(review_at=64_900)), ())
        for due_review_at in (64_800, 64_799):
            eligible_intentions = derive(
                deferral=PressureDeferralState(review_at=due_review_at), active_intention=None,
            )
            self.assertEqual([item.code for item in eligible_intentions],
                             [IntentionName.GET_WATER.value])
            self.assertIn("drink_water:lounge", eligible_intentions[0].action_ids)
        self.assertEqual(derive(activities=()), ())
        self.assertEqual(derive(access_roles=("staff",)), ())
        self.assertEqual(derive(
            current_activity={
                "activity_id": "sleep-1", "activity_code": ActivityName.SLEEP.value,
                "status": "running", "stage": "service", "remaining_seconds": 60,
            },
            current_activity_interruptible=False,
        ), ())

    def test_local_drink_remains_allowed_by_explicit_due_work_exception(self):
        owner = PersonState.model_construct(
            id="staff-1", name="Taylor", role="staff",
            staff_profile=StaffProfile.model_construct(
                job_code=StaffJobName.COOK, duty_state=StaffDutyStateName.ON_SHIFT,
            ),
            age=34, gender="nonbinary", party_code=None, location_id="lounge",
            known_location_codes=["lounge"], personal_room_code=None,
            needs={"hunger": 0.1, "thirst": 0.8, "fatigue": 0.1,
                   "recreation": 0.1, "danger": 0.0},
            traits={"composure": 0.7, "risk_tolerance": 0.5,
                    "social_preference": 0.5, "patience": 0.5},
            intention=IntentionName.GET_WATER, activity_id=None, pressure_deferrals={},
        )
        context = CandidateContext(
            "run-1", owner.id, 64_800, 4, owner,
            visible_locations=({
                "id": "lounge", "name": "Lounge", "activities": ["drink_water"],
                "access_roles": ["staff"], "party_code": None,
                "setting": "communal", "sleeping_capacity": None,
            },),
            reachable_location_codes=frozenset({"lounge"}),
            values={"active_role_work_obligation": True},
        )

        composition = DOMAIN_CATALOG.derive(
            context, active_intention=IntentionName.GET_WATER.value,
        )

        self.assertEqual([item.payload.id for item in composition.actions], ["drink_water:lounge"])

    def test_registered_provider_payload_wins_same_id_compatibility_collision(self):
        catalog = DomainCatalog()
        catalog.register_intention(IntentionDefinition(
            "get_water", "Get water", "Obtain water", (), ("drink",), "continue",
        ))
        catalog.register_service(LocationServiceDefinition(
            "water", (), ("drink",), "owner_water", "water_offerings",
        ))
        catalog.register_action(ActionDefinition(
            "drink", ("get_water",), "SyntheticOption", "eligible", "apply", "complete",
            service_codes=("water",), option_provider_key="drink_options",
        ))
        catalog.register_adapter(ActionAdapter(
            SyntheticOption, lambda _payload, _context: "drink",
            lambda _payload, _context: "get_water",
        ))
        provider_payload = SyntheticOption("same-id", "drink", "get_water")
        compatibility_payload = SyntheticOption("same-id", "drink", "get_water")
        catalog.register_handler("water_offerings", lambda _context: ("local-water",))
        catalog.register_handler("drink_options", lambda _context, _offerings: (provider_payload,))
        catalog.register_handler("eligible", lambda _payload, _context, _offerings: True)
        catalog.register_handler("apply", lambda _payload, _context: None)
        catalog.register_handler("complete", lambda _context: False)
        catalog.register_handler("continue", lambda _context: False)
        context = CandidateContext("run", "owner", 1, 1, object())

        composition = catalog.derive(
            context, compatibility_options=(compatibility_payload,), active_intention="get_water",
        )

        self.assertEqual(len(composition.actions), 1)
        self.assertIs(composition.actions[0].payload, provider_payload)

    def test_single_feasible_intention_remains_an_intent_phase(self):
        option = DecisionOption.model_construct(
            id="eat:restaurant", activity_code="eat", intention_code=IntentionName.OBTAIN_FOOD,
        )

        composition = DOMAIN_CATALOG.compose([option])

        self.assertEqual(composition.phase, "intention")
        self.assertEqual([item.code for item in composition.intentions], ["obtain_food"])
        self.assertEqual(composition.intentions[0].action_ids, (option.id,))

    def test_infeasible_active_intention_does_not_fall_through_to_other_goal(self):
        option = DecisionOption.model_construct(
            id="eat:restaurant", activity_code="eat", intention_code=IntentionName.OBTAIN_FOOD,
        )

        composition = DOMAIN_CATALOG.compose(
            [option], active_intention=IntentionName.GET_WATER.value,
        )

        self.assertEqual(composition.phase, "action")
        self.assertEqual(composition.active_intention, IntentionName.GET_WATER.value)
        self.assertEqual(composition.actions, ())

    def test_all_typed_compatibility_families_survive_mixed_phase_composition(self):
        catalog = DOMAIN_CATALOG
        expected_compatibility_payload_types = {
            codex.PressureDeferralOption,
            codex.MealSeatWaitOption,
            codex.PreServiceMealWaitOption,
            codex.NoticeReadOption,
            codex.RestaurantEntranceSignReadOption,
            codex.NoticeDistributionOption,
            codex.StaffNoticeCheckOption,
            codex.StaffWorkOption,
            codex.StaffTaskOfferOption,
            codex.RoomVisitResponseOption,
            codex.RoomVisitAccessOption,
            codex.PartyMealProposalOption,
            codex.PartyMealResponseOption,
            codex.PartyMealCancellationOption,
            codex.ReceptionInquiryOption,
            codex.ReceptionServiceWaitOption,
            codex.StaffRoomOfferOption,
            codex.StaffRoomReleaseOption,
            codex.StaffRoomCoallocationOption,
            codex.StaffAccommodationRequestOption,
            codex.StaffRoomTimeSharingOption,
            codex.StaffRoomTimeSharingRequestOption,
        }
        self.assertEqual(set(catalog.adapters) - {DecisionOption}, expected_compatibility_payload_types)
        self.assertIn(DecisionOption, catalog.adapters)
        option_types = sorted(expected_compatibility_payload_types, key=lambda item: item.__name__)
        payloads = [payload_type.model_construct(
            id=f"compatibility:{index}",
            **({"activity_code": "pre_service_meal_wait",
               "intention_code": IntentionName.OBTAIN_FOOD}
               if payload_type is codex.PreServiceMealWaitOption else {}),
        ) for index, payload_type in enumerate(option_types)]
        ordinary = DecisionOption.model_construct(
            id="ordinary:eat", activity_code="eat", intention_code=IntentionName.OBTAIN_FOOD,
        )
        payloads.append(ordinary)

        intent_phase = catalog.compose(payloads)

        self.assertEqual(intent_phase.phase, "intention")
        represented_ids = {action_id for candidate in intent_phase.intentions
                           for action_id in candidate.action_ids}
        self.assertEqual(represented_ids, {payload.id for payload in payloads})
        for candidate in intent_phase.intentions:
            with self.subTest(intention=candidate.code):
                action_phase = catalog.compose(payloads, active_intention=candidate.code)
                expected = {payload.id for payload in payloads
                            if catalog.adapters[type(payload)].intention_code(payload, None)
                            == candidate.code}
                actual = {action.payload.id for action in action_phase.actions}
                self.assertEqual(action_phase.phase, "action")
                self.assertEqual(actual, expected)
                self.assertEqual({type(action.payload) for action in action_phase.actions},
                                 {type(payload) for payload in payloads
                                  if payload.id in expected})

    def test_registered_providers_derive_phases_without_legacy_candidates(self):
        catalog = DomainCatalog()
        catalog.register_need(NeedDefinition(
            "thirst", ("get_water",), "needs.thirst", 0.6, "thirst_candidates",
        ))
        catalog.register_need(NeedDefinition(
            "fatigue", ("get_sleep",), "needs.fatigue", 0.7, "fatigue_candidates",
        ))
        catalog.register_thing(ThingDefinition("water", "Typed water offering"))
        catalog.register_thing(ThingDefinition("bed", "Permitted bed"))
        catalog.register_intention(IntentionDefinition(
            "get_water", "Get water", "Obtain water", ("thirst",),
            ("travel",), "retain_until_satisfied",
        ))
        catalog.register_intention(IntentionDefinition(
            "get_sleep", "Get sleep", "Recover fatigue", ("fatigue",),
            ("sleep",), "retain_until_satisfied",
        ))
        catalog.register_service(LocationServiceDefinition(
            "water_service", ("water",), ("travel",), "Location.activities", "water_offerings",
        ))
        catalog.register_service(LocationServiceDefinition(
            "bed_service", ("bed",), ("sleep",), "Location.activities", "bed_offerings",
        ))
        catalog.register_action(ActionDefinition(
            "travel", ("get_water",), "SyntheticOption", "water_eligible", "water_apply",
            "water_complete", service_codes=("water_service",), option_provider_key="water_actions",
        ))
        catalog.register_action(ActionDefinition(
            "sleep", ("get_sleep",), "SyntheticOption", "sleep_eligible", "sleep_apply",
            "sleep_complete", service_codes=("bed_service",), option_provider_key="sleep_actions",
        ))
        context = CandidateContext(
            run_id="run-1", owner_id="owner-1", simulation_time=100, base_revision=7,
            owner_state={"needs": {"thirst": 0.8, "fatigue": 0.9}},
        )
        calls = []
        catalog.register_handler("thirst_candidates", lambda item: (calls.append("thirst") or
                                                                      ("get_water",)))
        catalog.register_handler("fatigue_candidates", lambda item: (calls.append("fatigue") or
                                                                       ("get_sleep",)))
        catalog.register_handler("water_offerings", lambda item: ("source-a",))
        catalog.register_handler("bed_offerings", lambda item: ("room-a",))
        catalog.register_handler("water_actions", lambda item, offerings: (
            SyntheticOption("travel-water", "travel", "get_water"),
        ) if "source-a" in offerings and item.owner_id == "owner-1" else ())
        catalog.register_handler("sleep_actions", lambda item, offerings: (
            SyntheticOption("sleep-room", "sleep", "get_sleep"),
        ) if "room-a" in offerings else ())
        catalog.register_handler("water_eligible", lambda payload, item, offerings:
                                 payload.id == "travel-water" and "source-a" in offerings)
        catalog.register_handler("sleep_eligible", lambda payload, item, offerings:
                                 payload.id == "sleep-room" and "room-a" in offerings)
        applied = []
        catalog.register_handler("water_apply", lambda payload, item: applied.append(payload.id))
        catalog.register_handler("sleep_apply", lambda payload, item: None)
        catalog.register_handler("water_complete", lambda payload, item: False)
        catalog.register_handler("sleep_complete", lambda payload, item: False)
        catalog.register_handler("retain_until_satisfied", lambda item: False)
        catalog.validate(require_handlers=True)

        intent_phase = catalog.derive(context, compatibility_options=())
        self.assertEqual(intent_phase.phase, "intention")
        self.assertEqual({item.code for item in intent_phase.intentions}, {"get_water", "get_sleep"})
        self.assertEqual(set(calls), {"thirst", "fatigue"})

        water_actions = catalog.derive(
            context, compatibility_options=(), active_intention="get_water",
        )
        self.assertEqual(water_actions.phase, "action")
        self.assertEqual([item.payload.id for item in water_actions.actions], ["travel-water"])
        catalog.apply("travel", water_actions.actions[0].payload, context)
        self.assertEqual(applied, ["travel-water"])

    def test_registered_provider_requires_declared_need_intention(self):
        catalog = DomainCatalog()
        catalog.register_need(NeedDefinition(
            "thirst", ("get_water",), "needs.thirst", 0.6, "thirst_candidates",
        ))
        catalog.register_intention(IntentionDefinition(
            "get_water", "Get water", "Obtain water", ("thirst",), ("travel",), "retain",
        ))
        catalog.register_thing(ThingDefinition("water", "Typed water offering"))
        catalog.register_service(LocationServiceDefinition(
            "water_service", ("water",), ("travel",), "Location.activities", "water_offerings",
        ))
        catalog.register_action(ActionDefinition(
            "travel", ("get_water",), "SyntheticOption", "eligible", "apply", "complete",
            service_codes=("water_service",), option_provider_key="water_actions",
        ))
        catalog.register_handler("thirst_candidates", lambda context: ("unknown_intention",))
        catalog.register_handler("water_offerings", lambda context: ("source-a",))
        catalog.register_handler("water_actions", lambda context, offerings: (
            SyntheticOption("travel", "travel", "get_water"),
        ))
        for key in ("eligible", "apply", "complete"):
            catalog.register_handler(key, lambda *args: True)

        context = CandidateContext("run", "owner", 0, 0, {"needs": {"thirst": 1.0}})
        with self.assertRaisesRegex(ValueError, "undeclared intention"):
            catalog.derive(context)

    def test_registered_execution_mode_rejects_missing_callable_handler(self):
        catalog = DomainCatalog()
        catalog.register_intention(IntentionDefinition(
            "get_water", "Get water", "Obtain water", (), ("drink",), "retain",
        ))
        catalog.register_action(ActionDefinition(
            "drink", ("get_water",), "SyntheticOption", "water_available",
            "water_action", "water_satisfied",
        ))
        catalog.register_handler("retain", lambda context: True)
        catalog.register_handler("water_satisfied", lambda context: True)

        with self.assertRaisesRegex(ValueError, "unregistered apply handler"):
            catalog.validate(require_handlers=True)

    def test_registered_extension_composes_goal_once_and_dispatches_selected_action(self):
        catalog = DomainCatalog()
        catalog.register_need(NeedDefinition("thirst", ("get_water",), "needs.thirst", 0.6))
        catalog.register_thing(ThingDefinition("water", "A typed water offering."))
        catalog.register_need(NeedDefinition("fatigue", ("get_sleep",), "needs.fatigue", 0.7))
        catalog.register_thing(ThingDefinition("bed", "A permitted sleeping place."))
        catalog.register_intention(IntentionDefinition(
            "get_water", "Get water", "Obtain water", ("thirst",),
            ("travel_to_source", "drink_here"), "retain_until_satisfied",
        ))
        catalog.register_intention(IntentionDefinition(
            "get_sleep", "Get sleep", "Recover through sleep", ("fatigue",),
            ("sleep_here",), "retain_until_satisfied",
        ))
        for action_code in ("travel_to_source", "drink_here"):
            catalog.register_action(ActionDefinition(
                action_code, ("get_water",), "SyntheticOption", "water_available",
                "water_action", "water_satisfied", thing_codes=("water",),
            ))
        catalog.register_action(ActionDefinition(
            "sleep_here", ("get_sleep",), "SyntheticOption", "bed_available",
            "sleep_action", "sleep_satisfied", thing_codes=("bed",),
        ))
        catalog.register_adapter(ActionAdapter(
            SyntheticOption, lambda item, _context: item.action_code,
            lambda item, _context: item.intention_code,
        ))
        applied = []
        catalog.register_handler("water_action", lambda payload, context: applied.append((payload.id, context)))
        catalog.register_handler("sleep_action", lambda payload, context: None)
        catalog.validate()

        choices = [
            SyntheticOption("travel-room-a", "travel_to_source", "get_water"),
            SyntheticOption("drink-room-a", "drink_here", "get_water"),
        ]
        choices.append(SyntheticOption("sleep-room-a", "sleep_here", "get_sleep"))
        first = catalog.compose(choices)
        self.assertEqual(first.phase, "intention")
        self.assertEqual({item.code for item in first.intentions}, {"get_water", "get_sleep"})

        action_phase = catalog.compose(choices, active_intention="get_water")
        self.assertEqual(action_phase.phase, "action")
        self.assertEqual(action_phase.active_intention, "get_water")
        self.assertEqual({item.payload.id for item in action_phase.actions},
                         {"travel-room-a", "drink-room-a"})
        catalog.apply("travel_to_source", choices[0], context="frozen-request")
        self.assertEqual(applied, [("travel-room-a", "frozen-request")])

    def test_intention_candidates_are_deduplicated_across_targets(self):
        catalog = DomainCatalog()
        catalog.register_intention(IntentionDefinition(
            "get_water", "Get water", "Obtain water", (), ("travel",), "retain",
        ))
        catalog.register_intention(IntentionDefinition(
            "get_food", "Get food", "Obtain food", (), ("eat",), "retain",
        ))
        catalog.register_action(ActionDefinition(
            "travel", ("get_water",), "SyntheticOption", "water_available", "travel", "arrived",
        ))
        catalog.register_action(ActionDefinition(
            "eat", ("get_food",), "SyntheticOption", "food_available", "eat", "fed",
        ))
        catalog.register_adapter(ActionAdapter(
            SyntheticOption, lambda item, _context: item.action_code,
            lambda item, _context: item.intention_code,
        ))
        catalog.register_handler("travel", lambda payload, context: None)
        catalog.register_handler("eat", lambda payload, context: None)
        catalog.register_need(NeedDefinition("thirst", ("get_water",), "needs.thirst", 0.6))
        catalog.register_need(NeedDefinition("hunger", ("get_food",), "needs.hunger", 0.6))
        catalog.validate()

        result = catalog.compose([
            SyntheticOption("water-a", "travel", "get_water"),
            SyntheticOption("water-b", "travel", "get_water"),
            SyntheticOption("food", "eat", "get_food"),
        ])
        self.assertEqual(result.phase, "intention")
        self.assertEqual({item.code for item in result.intentions}, {"get_water", "get_food"})
        self.assertEqual(next(item for item in result.intentions if item.code == "get_water").action_ids,
                         ("water-a", "water-b"))
