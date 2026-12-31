from django.test import Client, TestCase
from django.urls import reverse

from world.models import Run
from world.scenarios import manifest as scenario_manifest
from world.scenarios.manifest import run_supports_first_hotel_hydration
from world.scenarios.manifest import run_supports_first_hotel_arrival_awareness
from world.scenarios.manifest import run_supports_v3_housekeeping_key_entry
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run


class ScenarioManifestApiTests(TestCase):
    def setUp(self):
        self.client = Client()

    def test_legacy_null_manifest_is_returned_as_unversioned(self):
        run = Run.objects.create(scenario="injected_breakfast_report", scenario_manifest=None,
                                 provider_attempt_contract_version=None)

        detail = self.client.get(reverse("runs:detail", args=[run.pk]))

        self.assertEqual(detail.status_code, 200)
        self.assertIsNone(detail.json()["scenario_manifest"])

    def test_existing_v3_run_without_manifest_remains_unversioned(self):
        run = create_run(
            HotelStart("first-hotel-legacy-42", 64_800, 1, 4, 1),
            HotelSettings(seed=42),
        )
        run.refresh_from_db()
        self.assertEqual(run.scenario, "first-hotel-legacy-42")
        self.assertIsNone(run.scenario_manifest)

        detail = self.client.get(reverse("runs:detail", args=[run.pk]))

        self.assertEqual(detail.status_code, 200, detail.json())
        self.assertEqual(detail.json()["scenario"], "first-hotel-legacy-42")
        self.assertIsNone(detail.json()["scenario_manifest"])

    def test_pinned_definition_version_is_not_reinferred_from_current_catalog(self):
        run = Run.objects.create(scenario="storm_hotel", provider_attempt_contract_version=None)
        pinned = {
            "schema_version": 1,
            "scenario_code": "storm_hotel",
            "definition_version": "2",
        }
        Run.objects.filter(pk=run.pk).update(scenario_manifest=pinned)

        detail = self.client.get(reverse("runs:detail", args=[run.pk]))

        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["scenario_manifest"], pinned)

    def test_scheduled_arrival_awareness_is_pinned_to_definition_nine_and_ruleset_seven(self):
        definition_nine = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v7",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "9",
            },
        )
        old_definition = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v6",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "8",
            },
        )
        wrong_ruleset = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v6",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "9",
            },
        )
        historical_v2 = Run.objects.create(
            execution_version=Run.ExecutionVersion.V2, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v7",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "9",
            },
        )

        self.assertTrue(run_supports_first_hotel_arrival_awareness(definition_nine))
        self.assertFalse(run_supports_first_hotel_arrival_awareness(old_definition))
        self.assertFalse(run_supports_first_hotel_arrival_awareness(wrong_ruleset))
        self.assertFalse(run_supports_first_hotel_arrival_awareness(historical_v2))

    def test_direct_reception_communication_is_pinned_to_definition_ten_and_ruleset_eight(self):
        from world.scenarios.manifest import run_supports_first_hotel_direct_reception_communication

        current = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v8",
            scenario_manifest={"schema_version": 1, "scenario_code": "first_hotel",
                               "definition_version": "10"},
        )
        older = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v7",
            scenario_manifest={"schema_version": 1, "scenario_code": "first_hotel",
                               "definition_version": "9"},
        )
        mismatched = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v7",
            scenario_manifest={"schema_version": 1, "scenario_code": "first_hotel",
                               "definition_version": "10"},
        )

        self.assertTrue(run_supports_first_hotel_direct_reception_communication(current))
        self.assertFalse(run_supports_first_hotel_direct_reception_communication(older))
        self.assertFalse(run_supports_first_hotel_direct_reception_communication(mismatched))

    def test_default_first_hotel_saves_provisional_arrival_attention_values_and_meal_opportunity_gate(self):
        run = create_run(
            HotelStart("first_hotel", 50_400, 4, 4, 1), HotelSettings(seed=91_009),
        )
        self.assertEqual(run.scenario_manifest["definition_version"], "23")
        self.assertEqual(run.bootstrap_ruleset, "v3.declared_hotel.v21")
        self.assertEqual(
            run.v3_configuration["effective_settings"]["guest_arrival_attention"],
            {"salience_basis_points": 8_000,
             "engaged_attention_basis_points": 5_000},
        )
        self.assertTrue(run_supports_first_hotel_arrival_awareness(run))
        self.assertTrue(scenario_manifest.run_supports_first_hotel_checkin(run))
        self.assertTrue(scenario_manifest.run_supports_first_hotel_hydration(run))
        self.assertTrue(scenario_manifest.run_supports_first_hotel_personal_thirst_profile(run))
        self.assertTrue(scenario_manifest.run_supports_first_hotel_meal_hydration(run))
        self.assertTrue(scenario_manifest.run_supports_first_hotel_meal_windows(run))
        self.assertTrue(scenario_manifest.run_supports_first_hotel_direct_reception_communication(run))
        self.assertTrue(scenario_manifest.run_supports_v3_housekeeping_key_entry(run))
        self.assertTrue(scenario_manifest.run_supports_first_hotel_guest_tv_recreation(run))
        self.assertTrue(scenario_manifest.run_supports_first_hotel_guest_recreation_growth(run))
        self.assertTrue(scenario_manifest.run_supports_off_duty_reception_volunteer(run))
        self.assertTrue(scenario_manifest.run_supports_off_duty_cook_volunteer(run))
        self.assertTrue(scenario_manifest.run_supports_manager_directed_work(run))
        self.assertTrue(scenario_manifest.run_supports_first_hotel_guest_meal_opportunities(run))
        self.assertTrue(scenario_manifest.run_supports_first_hotel_public_guest_meal_origins(run))
        self.assertTrue(scenario_manifest.run_supports_first_hotel_guest_reading(run))
        self.assertTrue(scenario_manifest.run_supports_first_hotel_staff_meal_opportunities(run))
        self.assertTrue(scenario_manifest.run_supports_first_hotel_staff_names(run))
        self.assertTrue(scenario_manifest.run_supports_first_hotel_staff_recreation(run))

    def test_staff_names_are_only_enabled_for_definition_nineteen_ruleset_seventeen(self):
        current = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v17",
            scenario_manifest={"schema_version": 1, "scenario_code": "first_hotel",
                               "definition_version": "19"},
        )
        historical = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v16",
            scenario_manifest={"schema_version": 1, "scenario_code": "first_hotel",
                               "definition_version": "18"},
        )
        mismatched = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v16",
            scenario_manifest={"schema_version": 1, "scenario_code": "first_hotel",
                               "definition_version": "19"},
        )

        self.assertTrue(scenario_manifest.run_supports_first_hotel_staff_names(current))
        self.assertFalse(scenario_manifest.run_supports_first_hotel_staff_names(historical))
        self.assertFalse(scenario_manifest.run_supports_first_hotel_staff_names(mismatched))

    def test_first_hotel_hydration_uses_only_saved_supported_definitions(self):
        version_four = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "4",
            },
        )
        version_three = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "3",
            },
        )
        version_two = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "2",
            },
        )
        version_one = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "1",
            },
        )
        unversioned = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            scenario_manifest=None,
        )
        other_scenario = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="storm_hotel",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "storm_hotel", "definition_version": "2",
            },
        )
        historical_v2 = Run.objects.create(
            execution_version=Run.ExecutionVersion.V2, scenario="first_hotel",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "2",
            },
        )

        self.assertTrue(run_supports_first_hotel_hydration(version_three))
        self.assertTrue(run_supports_first_hotel_hydration(version_four))
        self.assertTrue(run_supports_first_hotel_hydration(version_two))
        self.assertFalse(run_supports_first_hotel_hydration(version_one))
        self.assertFalse(run_supports_first_hotel_hydration(unversioned))
        self.assertFalse(run_supports_first_hotel_hydration(other_scenario))
        self.assertFalse(run_supports_first_hotel_hydration(historical_v2))

    def test_checkin_capability_requires_a_saved_v3_first_hotel_definition(self):
        helper = getattr(scenario_manifest, "run_supports_first_hotel_checkin", None)
        self.assertTrue(callable(helper))

        definition_three = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "3",
            },
        )
        definition_four = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "4",
            },
        )
        definition_two = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "2",
            },
        )
        unversioned = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            scenario_manifest=None,
        )
        historical_v2 = Run.objects.create(
            execution_version=Run.ExecutionVersion.V2, scenario="first_hotel",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "3",
            },
        )
        other_scenario = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="storm_hotel",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "storm_hotel", "definition_version": "3",
            },
        )

        self.assertTrue(helper(definition_three))
        self.assertTrue(helper(definition_four))
        self.assertTrue(helper(Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "6",
            },
        )))
        self.assertFalse(helper(definition_two))
        self.assertFalse(helper(unversioned))
        self.assertFalse(helper(historical_v2))
        self.assertFalse(helper(other_scenario))

    def test_off_duty_reception_volunteer_matches_the_pinned_ruleset(self):
        helper = getattr(scenario_manifest, "run_supports_off_duty_reception_volunteer", None)
        self.assertTrue(callable(helper))
        definition_six = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v4",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "6",
            },
        )
        definition_five = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v3",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "5",
            },
        )
        wrong_ruleset = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v3",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "6",
            },
        )
        definition_seven = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v5",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "7",
            },
        )

        self.assertTrue(helper(definition_six))
        self.assertTrue(helper(definition_seven))
        self.assertFalse(helper(definition_five))
        self.assertFalse(helper(wrong_ruleset))

    def test_key_entry_requires_definition_seven_and_ruleset_five(self):
        definition_seven = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v5",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "7",
            },
        )
        old_definition = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v4",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "6",
            },
        )
        wrong_ruleset = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v4",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "7",
            },
        )
        historical_v2 = Run.objects.create(
            execution_version=Run.ExecutionVersion.V2, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v5",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "7",
            },
        )

        self.assertTrue(run_supports_v3_housekeeping_key_entry(definition_seven))
        self.assertFalse(run_supports_v3_housekeeping_key_entry(old_definition))
        self.assertFalse(run_supports_v3_housekeeping_key_entry(wrong_ruleset))
        self.assertFalse(run_supports_v3_housekeeping_key_entry(historical_v2))

    def test_off_duty_cook_volunteer_supports_v2_and_v3_rulesets(self):
        helper = getattr(scenario_manifest, "run_supports_off_duty_cook_volunteer", None)
        self.assertTrue(callable(helper))
        old_ruleset = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v1",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "5",
            },
        )
        new_ruleset = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v2",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "5",
            },
        )
        current_ruleset = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v3",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "5",
            },
        )
        other_scenario = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="storm_hotel",
            bootstrap_ruleset="v3.declared_hotel.v2",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "storm_hotel", "definition_version": "2",
            },
        )

        self.assertFalse(helper(old_ruleset))
        self.assertTrue(helper(new_ruleset))
        self.assertTrue(helper(current_ruleset))
        version_four = Run.objects.create(
            execution_version=Run.ExecutionVersion.V3, scenario="first_hotel",
            bootstrap_ruleset="v3.declared_hotel.v4",
            scenario_manifest={
                "schema_version": 1, "scenario_code": "first_hotel", "definition_version": "6",
            },
        )
        self.assertTrue(helper(version_four))
        self.assertFalse(helper(other_scenario))

    def test_mismatched_manifest_fails_readback_instead_of_being_reinferred(self):
        run = Run.objects.create(scenario="injected_breakfast_report", provider_attempt_contract_version=None)
        Run.objects.filter(pk=run.pk).update(scenario_manifest={
            "schema_version": 1,
            "scenario_code": "storm_hotel",
            "definition_version": "1",
        })

        with self.assertRaisesRegex(ValueError, "must match Run.scenario"):
            self.client.get(reverse("runs:detail", args=[run.pk]))
