from django.test import SimpleTestCase

from world.scenarios.catalog import SCENARIO_CATALOG, resolve_scenario
from world.scenario_contract import ScenarioName


class HistoricalScenarioCatalogTests(SimpleTestCase):
    def test_first_hotel_preset_is_product_setup_definition(self):
        preset = resolve_scenario("first_hotel")

        self.assertIsNotNone(preset)
        self.assertEqual(preset.label, "First hotel")
        self.assertEqual(preset.version, "19")
        self.assertEqual(preset.purpose, "product")
        self.assertIn("setup", preset.audiences)
        self.assertNotIn("tooling", preset.audiences)

    def test_persisted_scenario_codes_remain_resolvable_for_historical_reads(self):
        self.assertEqual({preset.code for preset in SCENARIO_CATALOG}, set(ScenarioName))
        self.assertEqual(len({preset.code for preset in SCENARIO_CATALOG}), len(SCENARIO_CATALOG))
        self.assertTrue(all(preset.version for preset in SCENARIO_CATALOG))
        self.assertEqual(resolve_scenario("storm_hotel").code, ScenarioName.STORM_HOTEL)
        self.assertEqual(
            resolve_scenario("management_coverage_control").purpose, "study",
        )
        self.assertIsNone(resolve_scenario("storm-hotel"))
        self.assertIsNone(resolve_scenario(None))
