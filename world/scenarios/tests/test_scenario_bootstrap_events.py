from django.test import SimpleTestCase

from world import scenario_bootstrap_events, scenario_catalog, scenario_contract, scenario_rosters
from world.scenario import _ordered_event_specs
from world.scenarios import bootstrap_events, catalog, contracts, rosters


class ScenarioBootstrapEventOrderingTests(SimpleTestCase):
    def test_root_scenario_modules_reexport_canonical_package_bindings(self):
        self.assertIs(scenario_catalog.resolve_scenario, catalog.resolve_scenario)
        self.assertIs(scenario_contract.ScenarioName, contracts.ScenarioName)
        self.assertIs(scenario_rosters.STAFF_ROSTER, rosters.STAFF_ROSTER)
        self.assertIs(scenario_bootstrap_events._ordered_event_specs,
                      bootstrap_events._ordered_event_specs)
        self.assertIs(_ordered_event_specs, bootstrap_events._ordered_event_specs)

    def test_same_time_order_uses_priority_and_key_without_overtaking_cause(self):
        events = [
            {"key": "z-parent", "time": 10, "kind": "parent", "priority": 2},
            {"key": "a-child", "time": 10, "kind": "child", "priority": 0,
             "causal_key": "z-parent"},
            {"key": "beta", "time": 10, "kind": "root", "priority": 1},
            {"key": "alpha", "time": 10, "kind": "root", "priority": 1},
            {"key": "delta", "time": 10, "kind": "root", "priority": 3},
            {"key": "early", "time": 9, "kind": "root", "priority": 9},
        ]

        ordered = _ordered_event_specs(events)

        self.assertEqual(
            [event["key"] for event in ordered],
            ["early", "alpha", "beta", "z-parent", "a-child", "delta"],
        )

    def test_invalid_cause_graphs_fail_before_ordering(self):
        cases = (
            (
                "duplicate key",
                [
                    {"key": "same", "time": 10, "kind": "root"},
                    {"key": "same", "time": 10, "kind": "root"},
                ],
                "unique",
            ),
            (
                "unknown cause",
                [{"key": "child", "time": 10, "kind": "child", "causal_key": "missing"}],
                "unknown cause",
            ),
            (
                "cause after child",
                [
                    {"key": "parent", "time": 11, "kind": "parent"},
                    {"key": "child", "time": 10, "kind": "child", "causal_key": "parent"},
                ],
                "precedes its cause",
            ),
            (
                "same-time causal cycle",
                [
                    {"key": "first", "time": 10, "kind": "event", "causal_key": "second"},
                    {"key": "second", "time": 10, "kind": "event", "causal_key": "first"},
                ],
                "causal cycle",
            ),
        )

        for label, events, message in cases:
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, message):
                _ordered_event_specs(events)
