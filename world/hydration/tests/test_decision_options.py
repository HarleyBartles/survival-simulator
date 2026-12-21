from django.test import SimpleTestCase

from world.codex import (
    ActivityInterruptionContext,
    ActivityName,
    ActivityStageName,
    ActivityStatusName,
    DecisionOption,
    IntentionName,
    PersonState,
    PressureDeferralState,
    PressureName,
)
from world.decision_composition import CandidateContext
from world.hydration.decision_options import (
    water_source_option_eligible,
    water_source_option_provider,
)


def owner(*, thirst=0.9, known=None):
    return PersonState(
        id="guest-1", name="Sam", role="guest", age=34, gender="nonbinary",
        party_code="party-a", location_id="lobby",
        known_location_codes=known or ["lobby", "lounge", "restaurant"],
        needs={"hunger": 0, "thirst": thirst, "fatigue": 0, "recreation": 0, "danger": 0},
        traits={"composure": 0.7, "risk_tolerance": 0.5, "social_preference": 0.5,
                "patience": 0.5},
    )


def context(*, person=None, visible=None, reachable=None, values=None):
    return CandidateContext(
        run_id="run-1", owner_id="guest-1", simulation_time=3600,
        base_revision=3, owner_state=person or owner(),
        visible_locations=tuple(visible or [
            {"id": "lobby", "name": "Lobby", "activities": [],
             "access_roles": ["guest", "staff"], "setting": "communal"},
            {"id": "lounge", "name": "Lounge", "activities": ["drink_water"],
             "access_roles": ["guest", "staff"], "setting": "communal"},
            {"id": "restaurant", "name": "Restaurant", "activities": ["drink_water"],
             "access_roles": ["guest", "staff"], "setting": "dining"},
        ]),
        reachable_location_codes=frozenset(reachable or {"lobby", "lounge", "restaurant"}),
        values=values or {},
    )


def offering(location, *, evidence=21, sequence=17, route=None):
    return {
        "location_id": location,
        "evidence_id": evidence,
        "event_sequence": sequence,
        "route": route or [{
            "origin_location_id": "lobby",
            "destination_location_id": location,
            "travel_seconds": 60,
        }],
    }


class WaterSourceDecisionOptionTests(SimpleTestCase):
    def test_owner_gets_known_reachable_sources_in_offering_order_with_source_identity(self):
        options = water_source_option_provider(
            context(), [offering("lounge"), offering("restaurant", evidence=22, sequence=18)],
        )

        self.assertEqual([option.id for option in options], [
            "travel-to-water:lounge:21", "travel-to-water:restaurant:22",
        ])
        self.assertEqual([option.water_source_event_sequence for option in options], [17, 18])
        self.assertEqual([option.estimated_duration_seconds for option in options], [60, 60])
        self.assertIn("Travel will not reduce thirst", options[0].reason)

    def test_no_source_or_low_thirst_yields_no_travel_choice(self):
        self.assertEqual(water_source_option_provider(context(), ()), ())
        self.assertEqual(
            water_source_option_provider(context(person=owner(thirst=0.01)), [offering("lounge")]),
            (),
        )

    def test_owner_knowledge_reachability_and_access_each_gate_the_source(self):
        source = offering("lounge")
        self.assertEqual(water_source_option_provider(
            context(person=owner(known=["lobby"])), [source]), ())
        self.assertEqual(water_source_option_provider(
            context(reachable={"lobby"}), [source]), ())
        no_guest_access = [{
            "id": "lobby", "name": "Lobby", "activities": [],
            "access_roles": ["guest", "staff"], "setting": "communal",
        }, {
            "id": "lounge", "name": "Staff lounge", "activities": ["drink_water"],
            "access_roles": ["staff"], "setting": "communal",
        }]
        self.assertEqual(water_source_option_provider(
            context(visible=no_guest_access), [source]), ())

    def test_foreign_party_source_is_not_projected_to_guest(self):
        visible = [
            {"id": "lobby", "name": "Lobby", "activities": [],
             "access_roles": ["guest", "staff"], "setting": "communal"},
            {"id": "lounge", "name": "Private lounge", "activities": ["drink_water"],
             "access_roles": ["guest", "staff"], "party_code": "party-b", "setting": "communal"},
        ]

        self.assertEqual(water_source_option_provider(
            context(visible=visible), [offering("lounge")]), ())

    def test_bad_route_and_current_location_are_not_travel_sources(self):
        self.assertEqual(water_source_option_provider(context(), [offering(
            "lounge", route=[{"origin_location_id": "other",
                              "destination_location_id": "lounge", "travel_seconds": 60}],
        )]), ())
        self.assertEqual(water_source_option_provider(context(), [offering(
            "lobby", route=[{"origin_location_id": "lobby",
                             "destination_location_id": "lobby", "travel_seconds": 60}],
        )]), ())

    def test_deferral_and_noninterruptible_activity_suppress_travel(self):
        deferred_owner = owner().model_copy(update={
            "pressure_deferrals": {PressureName.THIRST: PressureDeferralState(
                repeat_count=1, review_at=7200,
            )},
        })
        self.assertEqual(water_source_option_provider(
            context(person=deferred_owner), [offering("lounge")]), ())

        current = ActivityInterruptionContext(
            activity_id="activity-4", activity_code=ActivityName.EAT,
            status=ActivityStatusName.RUNNING, stage=ActivityStageName.SERVICE,
            remaining_seconds=300,
        )
        self.assertEqual(water_source_option_provider(context(values={
            "current_activity": current,
            "current_activity_interruptible": False,
        }), [offering("lounge")]), ())

    def test_frozen_option_requires_same_owner_evidence_sequence_target_and_route(self):
        projection_context = context()
        source = offering("lounge")
        option = water_source_option_provider(projection_context, [source])[0]

        self.assertTrue(water_source_option_eligible(option, projection_context, [source]))
        changed_sequence = offering("lounge", evidence=21, sequence=18)
        changed_route = offering("lounge", route=[{
            "origin_location_id": "lobby", "destination_location_id": "lounge",
            "travel_seconds": 61,
        }])
        self.assertFalse(water_source_option_eligible(option, projection_context, ()))
        self.assertFalse(water_source_option_eligible(
            option, projection_context, [changed_sequence]))
        self.assertFalse(water_source_option_eligible(option, projection_context, [changed_route]))

    def test_non_water_option_is_not_eligible_for_water_source(self):
        option = DecisionOption(
            id="drink:lounge", kind="drink_water", activity_code="drink_water",
            target_location_id=None, intention_code=IntentionName.QUENCH_THIRST,
            setting="communal", reason="The owner can drink here.",
            label="Drink water", estimated_duration_seconds=5,
        )

        self.assertFalse(water_source_option_eligible(option, context(), [offering("lounge")]))
