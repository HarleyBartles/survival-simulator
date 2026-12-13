"""Offline behavior tests for the decision-loop study analyzer."""

import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest

from tools.decision_loop_observability import (
    analyze_case,
    canonical_packet_fingerprint,
    compare_case_expectations,
    validate_case,
    validate_manifest,
)


ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "tools" / "decision_loop_study_cases.json"
THRESHOLDS = (2, 3, 5)
SITUATION_CYCLE_WINDOWS = (4, 10)


class DecisionLoopObservabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = validate_manifest(json.loads(MANIFEST_PATH.read_text(encoding="utf-8")))
        cls.cases = {case["id"]: case for case in cls.manifest["cases"]}

    def analyze(self, case):
        return analyze_case(case, thresholds=THRESHOLDS, situation_cycle_windows=SITUATION_CYCLE_WINDOWS)

    def test_frozen_constructed_case_expectations(self):
        for case_id, case in self.cases.items():
            with self.subTest(case=case_id):
                result = self.analyze(case)
                self.assertEqual(compare_case_expectations(case, result), [])
                by_id = {item["decision_id"]: item for item in result["decisions"]}
                for decision_id, expected in case["expected"].items():
                    if decision_id == "_totals":
                        for key, value in expected.items():
                            self.assertEqual(result[key], value)
                        continue
                    if decision_id == "_situation_cycle_pairs":
                        self.assertEqual(result["situation_cycle_candidates"], expected)
                        continue
                    actual = by_id[decision_id]
                    for key, value in expected.items():
                        self.assertEqual(actual[key], value, f"{case_id}:{decision_id}:{key}")

    def test_situation_cycle_does_not_require_repeated_choices(self):
        case = self.cases["constructed_same_owner_aba_cycle"]
        self.assertEqual(
            [item["selected_option_id"] for item in case["decisions"]],
            ["wait", "move", "read"],
        )
        result = self.analyze(case)
        self.assertEqual(
            result["situation_cycle_candidates"],
            [{
                "first_decision_id": "d1",
                "last_decision_id": "d3",
                "owner": "person-a",
                "windows": [4, 10],
            }],
        )

    def test_packet_fingerprint_ignores_only_top_level_generated_request_id(self):
        first = {"request_id": "one", "situation": {"z": 1, "a": 2},
                 "options": [{"id": "eat", "label": "Eat"}]}
        reordered = {"options": [{"label": "Eat", "id": "eat"}],
                     "request_id": "two", "situation": {"a": 2, "z": 1}}
        self.assertEqual(canonical_packet_fingerprint(first),
                         canonical_packet_fingerprint(reordered))
        nested_change = copy.deepcopy(first)
        nested_change["situation"]["request_id"] = "meaningful"
        self.assertNotEqual(canonical_packet_fingerprint(first),
                            canonical_packet_fingerprint(nested_change))
        order_change = copy.deepcopy(first)
        order_change["options"].append({"id": "drink", "label": "Drink"})
        self.assertNotEqual(canonical_packet_fingerprint(first),
                            canonical_packet_fingerprint(order_change))

    def test_incomplete_or_unregistered_projection_cannot_claim_no_progress(self):
        incomplete = copy.deepcopy(self.cases["constructed_incomplete_projection"])
        result = self.analyze(incomplete)
        self.assertEqual(result["decisions"][-1]["progress_classification"], "progress_unknown")

        unsupported = copy.deepcopy(self.cases["constructed_repeated_failure_closed_projection"])
        unsupported["decisions"][-1]["progress_projection"]["action_family"] = "runtime.staff_task_accept"
        result = self.analyze(unsupported)
        self.assertEqual(result["decisions"][-1]["progress_classification"], "progress_unknown")

        observed = copy.deepcopy(self.cases["constructed_repeated_failure_closed_projection"])
        observed["provenance"] = "observed"
        result = self.analyze(observed)
        self.assertEqual(result["decisions"][-1]["progress_classification"], "progress_unknown")

        non_applied = copy.deepcopy(self.cases["constructed_repeated_failure_closed_projection"])
        non_applied["decisions"][-1]["decision_state"] = "pending"
        result = self.analyze(non_applied)
        self.assertEqual(result["decisions"][-1]["progress_classification"], "progress_unknown")

        unsupported_failure = copy.deepcopy(self.cases["constructed_repeated_failure_closed_projection"])
        unsupported_failure["decisions"][-1]["outcome"]["kind"] = "unregistered-failure"
        result = self.analyze(unsupported_failure)
        self.assertEqual(result["decisions"][-1]["progress_classification"], "progress_unknown")

        boolean_version = copy.deepcopy(self.cases["constructed_repeated_failure_closed_projection"])
        boolean_version["decisions"][-1]["progress_projection"]["version"] = True
        result = self.analyze(boolean_version)
        self.assertEqual(result["decisions"][-1]["progress_classification"], "progress_unknown")

        untyped_failure = copy.deepcopy(self.cases["constructed_repeated_failure_closed_projection"])
        untyped_failure["decisions"][-1]["outcome"].pop("kind")
        with self.assertRaisesRegex(ValueError, "typed kind and status"):
            validate_case(untyped_failure)

    def test_missing_expected_rubric_cannot_be_reported_as_a_pass(self):
        case = copy.deepcopy(self.cases["constructed_repeated_failure_closed_projection"])
        case.pop("expected")
        with self.assertRaisesRegex(ValueError, "nonempty expected rubric"):
            validate_case(case)
        with self.assertRaisesRegex(ValueError, "nonempty expected rubric"):
            compare_case_expectations(case, self.analyze(self.cases["constructed_repeated_failure_closed_projection"]))

    def test_manifest_version_rejects_boolean_version(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["manifest_version"] = True
        with self.assertRaisesRegex(ValueError, "unsupported manifest version"):
            validate_manifest(manifest)

    def test_progress_markers_must_be_strings(self):
        case = copy.deepcopy(self.cases["constructed_repeated_presentation_with_progress"])
        case["decisions"][-1]["progress_markers"] = [[]]
        with self.assertRaisesRegex(ValueError, "progress markers must be allow-listed"):
            validate_case(case)

    def test_analysis_output_contains_no_raw_packet_or_request_id(self):
        case = self.cases["constructed_repeated_failure_closed_projection"]
        output = json.dumps(self.analyze(case), sort_keys=True)
        self.assertNotIn("constructed wait", output)
        self.assertNotIn('"request_id"', output)
        self.assertNotIn('"packet"', output)

    def test_fresh_process_reanalysis_is_byte_deterministic(self):
        commands = [
            [sys.executable, "-m", "tools.run_decision_loop_study", str(MANIFEST_PATH)],
            [sys.executable, "-m", "tools.run_decision_loop_study", str(MANIFEST_PATH)],
        ]
        outputs = [subprocess.check_output(command, cwd=ROOT) for command in commands]
        self.assertEqual(outputs[0], outputs[1])


if __name__ == "__main__":
    unittest.main()
