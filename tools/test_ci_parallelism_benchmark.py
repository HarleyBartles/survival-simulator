import unittest
import json
import tempfile
from pathlib import Path

from tools.benchmark_django_parallelism import (
    OutputSummary,
    build_test_command,
    comparison_results,
)


class BenchmarkOutputSummaryTests(unittest.TestCase):
    def test_counts_observed_database_create_and_clone_events(self):
        summary = OutputSummary()
        summary.observe("Found 695 test(s).\n", 0.1)
        summary.observe("Creating test database for alias 'default'...\n", 1.0)
        summary.observe("Cloning test database for alias 'default'...\n", 2.5)
        summary.observe("Cloning test database for alias 'default'...\n", 4.0)
        summary.observe("Total database setup took 12.765s\n", 13.0)
        summary.observe("Total run took 402.437s\n", 404.0)
        summary.observe("Destroying test database for alias 'default'...\n", 405.0)

        result = summary.to_dict()
        self.assertEqual(summary.test_count, 695)
        self.assertEqual(result["created_database_count"], 1)
        self.assertEqual(result["worker_database_clone_count"], 2)
        self.assertEqual(result["observed_create_clone_message_count"], 3)
        self.assertEqual(result["django_database_setup_seconds"], 12.765)
        self.assertEqual(result["django_total_run_seconds"], 402.437)
        self.assertEqual(result["destroyed_aliases"], ["default"])

    def test_missing_native_setup_timing_reports_unknown_instead_of_inventing_duration(
        self,
    ):
        summary = OutputSummary()
        summary.observe("Creating test database for alias 'default'...\n", 1.0)
        result = summary.to_dict()
        self.assertIsNone(result["django_database_setup_seconds"])
        self.assertIn("unknown", result["database_setup_timing_source"])


class BenchmarkCommandTests(unittest.TestCase):
    def test_serial_uses_default_test_database_lifecycle_without_parallel_flag(self):
        command = build_test_command("serial")
        self.assertEqual(
            command[1:], ["manage.py", "test", "--timing", "--durations=20"]
        )
        self.assertNotIn("--parallel", command)

    def test_parallel_command_uses_requested_worker_count_and_same_suite(self):
        command = build_test_command("4")
        self.assertEqual(
            command[1:],
            ["manage.py", "test", "--timing", "--durations=20", "--parallel", "4"],
        )

    def test_unsupported_worker_count_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsupported worker setting"):
            build_test_command("8")


class RepeatSelectionTests(unittest.TestCase):
    @staticmethod
    def result(
        workers, wall_seconds, source_sha="head-abc", exit_code=0, test_count=695
    ):
        return {
            "workers_requested": workers,
            "wall_seconds": wall_seconds,
            "source_sha": source_sha,
            "pr_head_sha": source_sha,
            "pr_base_sha": "base-123",
            "runner_label": "ubuntu-26.04",
            "mysql_version": "8.4.4",
            "test_count": test_count,
            "exit_code": exit_code,
        }

    def write_summaries(self, directory, results):
        for result in results:
            target = directory / result["workers_requested"] / "summary.json"
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps(result), encoding="utf-8")

    def test_repeat_selection_chooses_faster_parallel_run_after_validating_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.write_summaries(
                directory,
                [
                    self.result("serial", 400),
                    self.result("2", 280),
                    self.result("4", 300),
                ],
            )
            self.assertEqual(comparison_results(directory)[0]["workers_requested"], "2")

    def test_repeat_selection_rejects_source_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.write_summaries(
                directory,
                [
                    self.result("serial", 400),
                    self.result("2", 280),
                    self.result("4", 300, source_sha="other-head"),
                ],
            )
            with self.assertRaisesRegex(ValueError, "disagree on source_sha"):
                comparison_results(directory)

    def test_repeat_selection_rejects_failed_comparison(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.write_summaries(
                directory,
                [
                    self.result("serial", 400),
                    self.result("2", 280, exit_code=1),
                    self.result("4", 300),
                ],
            )
            with self.assertRaisesRegex(ValueError, "contains a failed test run"):
                comparison_results(directory)

    def test_repeat_selection_rejects_missing_test_counts(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.write_summaries(
                directory,
                [
                    self.result("serial", 400, test_count=None),
                    self.result("2", 280, test_count=None),
                    self.result("4", 300, test_count=None),
                ],
            )
            with self.assertRaisesRegex(ValueError, "missing a positive test count"):
                comparison_results(directory)


if __name__ == "__main__":
    unittest.main()
