import unittest
import json
import tempfile
import importlib.machinery
import io
import sys
from contextlib import redirect_stderr
from unittest.mock import patch
from pathlib import Path

from tools.benchmark_django_parallelism import (
    OutputSummary,
    _strategy_samples,
    build_partition_manifest,
    build_test_command,
    comparison_results,
    create_shard_manifest,
    aggregate_study,
    main,
    repeat_test_count_error,
    _ensure_repository_root_on_sys_path,
    validate_partition,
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
        summary.observe("Destroying test database for alias 'worker_1'...\n", 407.0)
        summary.finish(410.25)

        result = summary.to_dict()
        self.assertEqual(summary.test_count, 695)
        self.assertEqual(result["created_database_count"], 1)
        self.assertEqual(result["worker_database_clone_count"], 2)
        self.assertEqual(result["observed_create_clone_message_count"], 3)
        self.assertEqual(result["django_database_setup_seconds"], 12.765)
        self.assertEqual(result["django_total_run_seconds"], 402.437)
        self.assertEqual(result["destroyed_aliases"], ["default", "worker_1"])
        self.assertEqual(result["teardown_window_seconds"], 5.25)

    def test_missing_native_setup_timing_reports_unknown_instead_of_inventing_duration(
        self,
    ):
        summary = OutputSummary()
        summary.observe("Creating test database for alias 'default'...\n", 1.0)
        result = summary.to_dict()
        self.assertIsNone(result["django_database_setup_seconds"])
        self.assertIn("unknown", result["database_setup_timing_source"])
        self.assertIsNone(result["teardown_window_seconds"])
        self.assertIn("unknown", result["teardown_timing_source"])


class BenchmarkCommandTests(unittest.TestCase):
    def test_django_discovery_adds_repository_root_for_script_invocation(self):
        from unittest.mock import patch

        repository_root = Path(__file__).resolve().parents[1]
        root_text = str(repository_root)
        filtered_path = [
            entry
            for entry in sys.path
            if entry and Path(entry).resolve() != repository_root
        ]
        with patch.object(sys, "path", filtered_path):
            _ensure_repository_root_on_sys_path()
            self.assertIsNotNone(
                importlib.machinery.PathFinder.find_spec("config", sys.path)
            )
            self.assertEqual(sys.path[0], root_text)

    def test_preflight_error_without_results_dir_preserves_original_error(self):
        stderr = io.StringIO()
        arguments = [
            "benchmark_django_parallelism.py",
            "--prepare-shards",
            "--manifest-file",
            "unused.json",
            "--expected-source-sha",
            "head-sha",
        ]
        with (
            patch.object(sys, "argv", arguments),
            patch(
                "tools.benchmark_django_parallelism.write_shard_manifest",
                side_effect=RuntimeError("discovery failed"),
            ),
            redirect_stderr(stderr),
        ):
            self.assertEqual(main(), 1)
        self.assertEqual(stderr.getvalue(), "RuntimeError: discovery failed\n")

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

    def test_shard_command_runs_exact_class_labels_with_django_parallel_workers(self):
        command = build_test_command(
            "2", ["world.tests.AlphaTests", "world.tests.BetaTests"]
        )
        self.assertEqual(
            command[1:],
            [
                "manage.py",
                "test",
                "--timing",
                "--durations=20",
                "--parallel",
                "2",
                "world.tests.AlphaTests",
                "world.tests.BetaTests",
            ],
        )

    def test_unsupported_worker_count_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsupported worker setting"):
            build_test_command("8")


@patch.dict("os.environ", {"BENCHMARK_SOURCE_SHA": ""})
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
            "runner_os_image": "Ubuntu 26.04; image=ubuntu26; version=20261201.1",
            "python_version": "3.13.11",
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

    def test_repeat_selection_rejects_base_and_runtime_metadata_mismatches(self):
        for field_name in ("pr_base_sha", "runner_os_image", "python_version"):
            with (
                self.subTest(field=field_name),
                tempfile.TemporaryDirectory() as temporary,
            ):
                directory = Path(temporary)
                results = [
                    self.result("serial", 400),
                    self.result("2", 280),
                    self.result("4", 300),
                ]
                results[2][field_name] = "different-value"
                self.write_summaries(directory, results)
                with self.assertRaisesRegex(ValueError, f"disagree on {field_name}"):
                    comparison_results(directory)

    def test_repeat_selection_rejects_current_environment_mismatches(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            baseline = self.result("4", 300)
            self.write_summaries(
                directory,
                [
                    self.result("serial", 400),
                    self.result("2", 280),
                    baseline,
                ],
            )
            for field_name in (
                "source_sha",
                "pr_head_sha",
                "pr_base_sha",
                "runner_label",
                "runner_os_image",
                "python_version",
                "mysql_version",
            ):
                with self.subTest(field=field_name):
                    actual_value = "different-value"
                    if field_name in {"source_sha", "pr_head_sha"}:
                        actual_value = "head-xyz"
                    with self.assertRaisesRegex(
                        ValueError,
                        f"repeat environment disagrees with comparison on {field_name}",
                    ):
                        comparison_results(directory, {field_name: actual_value})

    def test_repeat_test_count_mismatch_is_not_comparable(self):
        self.assertEqual(
            repeat_test_count_error(695, 694),
            "repeat test count 694 does not match comparison count 695",
        )
        self.assertIsNone(repeat_test_count_error(695, 695))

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


class SyntheticAlpha:
    def __init__(self, name):
        self.name = name

    def id(self):
        return f"tools.test_ci_parallelism_benchmark.SyntheticAlpha.{self.name}"


class SyntheticBeta:
    def __init__(self, name):
        self.name = name

    def id(self):
        return f"tools.test_ci_parallelism_benchmark.SyntheticBeta.{self.name}"


class ShardManifestTests(unittest.TestCase):
    def test_partition_manifest_is_deterministic_exhaustive_and_disjoint(self):
        classes = {
            "suite.AlphaTests": ["suite.AlphaTests.a", "suite.AlphaTests.b"],
            "suite.BetaTests": ["suite.BetaTests.a", "suite.BetaTests.b"],
            "suite.GammaTests": ["suite.GammaTests.a", "suite.GammaTests.b"],
            "suite.ZetaTests": ["suite.ZetaTests.a", "suite.ZetaTests.b"],
        }
        first = build_partition_manifest("source-sha", classes)
        second = build_partition_manifest(
            "source-sha", dict(reversed(list(classes.items())))
        )

        self.assertEqual(first, second)
        self.assertEqual(
            first["shards"]["A"]["class_labels"],
            ["suite.AlphaTests", "suite.GammaTests"],
        )
        self.assertEqual(
            first["shards"]["B"]["class_labels"], ["suite.BetaTests", "suite.ZetaTests"]
        )
        validate_partition(
            first["full_test_ids"],
            [first["shards"]["A"]["test_ids"], first["shards"]["B"]["test_ids"]],
        )

    def test_partition_rejects_missing_or_duplicate_test_ids(self):
        with self.assertRaisesRegex(ValueError, "exactly cover"):
            validate_partition(["a", "b"], [["a"], []])
        with self.assertRaisesRegex(ValueError, "duplicated"):
            validate_partition(["a", "b"], [["a", "b"], ["b"]])

    def test_partition_fails_closed_when_indivisible_classes_exceed_balance_threshold(
        self,
    ):
        classes = {
            "suite.AlphaTests": [f"suite.AlphaTests.test_{i}" for i in range(9)],
            "suite.BetaTests": ["suite.BetaTests.test_only"],
        }
        with self.assertRaisesRegex(ValueError, "balance threshold"):
            build_partition_manifest("source-sha", classes)

    def test_class_label_rebuild_must_reproduce_the_exact_test_ids(self):
        alpha = [SyntheticAlpha("test_a")]
        beta = [SyntheticBeta("test_b")]
        with patch(
            "tools.benchmark_django_parallelism._django_test_ids",
            side_effect=[alpha + beta, alpha, beta],
        ) as discover:
            manifest = create_shard_manifest("source-sha")
        self.assertEqual(discover.call_count, 3)
        self.assertEqual(manifest["shards"]["A"]["test_ids"], [alpha[0].id()])
        self.assertEqual(manifest["shards"]["B"]["test_ids"], [beta[0].id()])

    def test_class_label_rebuild_rejects_an_omitted_test_id(self):
        alpha = [SyntheticAlpha("test_a")]
        beta = [SyntheticBeta("test_b")]
        with (
            patch(
                "tools.benchmark_django_parallelism._django_test_ids",
                side_effect=[alpha + beta, [], beta],
            ),
            self.assertRaisesRegex(ValueError, "reconstruction changed shard test IDs"),
        ):
            create_shard_manifest("source-sha")


class StudyAggregationTests(unittest.TestCase):
    @staticmethod
    def _add_job(jobs, job_name, start_seconds, duration_seconds):
        from datetime import datetime, timedelta, timezone

        start = datetime(2026, 12, 16, tzinfo=timezone.utc) + timedelta(
            seconds=start_seconds
        )
        end = start + timedelta(seconds=duration_seconds)
        jobs.append(
            {
                "name": job_name,
                "started_at": start.isoformat().replace("+00:00", "Z"),
                "completed_at": end.isoformat().replace("+00:00", "Z"),
            }
        )

    @staticmethod
    def _summary(sample_id, job_name, test_count, duration, **extra):
        workers_requested = (
            "serial"
            if sample_id.startswith("serial-")
            else "4"
            if "parallel4" in sample_id
            else "2"
        )
        return {
            "sample_id": sample_id,
            "job_name": job_name,
            "source_sha": "head-sha",
            "pr_head_sha": "head-sha",
            "pr_base_sha": "base-sha",
            "runner_label": "ubuntu-26.04",
            "runner_os_image": "Ubuntu 26.04; image=ubuntu26; version=20261201.1",
            "python_version": "3.13.11",
            "mysql_version": "8.4.4",
            "workers_requested": workers_requested,
            "exit_code": 0,
            "test_count": test_count,
            "wall_seconds": duration,
            "django_database_setup_seconds": 12.0,
            "teardown_window_seconds": 2.0,
            **extra,
        }

    def test_summary_is_rejected_when_worker_setting_does_not_match_its_arm(self):
        summary = self._summary(
            "serial-1",
            "Django study serial-1",
            5,
            20,
            workers_requested="4",
        )
        _, error = _strategy_samples(
            {"serial-1": summary},
            ["serial-1"],
            "serial",
            {},
            "head-sha",
            "base-sha",
            "serial",
        )
        self.assertEqual(
            error,
            "serial sample serial-1 used the wrong worker setting",
        )

    def test_selects_shards_by_pair_wall_time_and_accounts_for_two_runners(self):
        with tempfile.TemporaryDirectory() as temporary:
            results_dir = Path(temporary)
            manifest = build_partition_manifest(
                "head-sha",
                {
                    "suite.AlphaTests": ["suite.AlphaTests.a", "suite.AlphaTests.b"],
                    "suite.BetaTests": ["suite.BetaTests.a", "suite.BetaTests.b"],
                },
            )
            manifest_path = results_dir / "manifest" / "shard-manifest.json"
            manifest_path.parent.mkdir()
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            jobs = []
            for index in range(1, 4):
                for strategy, duration in (
                    ("serial", 600),
                    ("parallel4", 350 + index * 10),
                ):
                    sample_id = f"{strategy}-{index}"
                    job_name = f"Django study {sample_id}"
                    target = results_dir / "initial" / sample_id / "summary.json"
                    target.parent.mkdir(parents=True)
                    target.write_text(
                        json.dumps(self._summary(sample_id, job_name, 4, duration)),
                        encoding="utf-8",
                    )
                    self._add_job(jobs, job_name, index * 1000, duration)
                for name in ("A", "B"):
                    sample_id = f"shard-{index}-{name}"
                    job_name = f"Django study {sample_id}"
                    shard = manifest["shards"][name]
                    target = results_dir / "shards" / sample_id / "summary.json"
                    target.parent.mkdir(parents=True)
                    target.write_text(
                        json.dumps(
                            self._summary(
                                sample_id,
                                job_name,
                                shard["test_count"],
                                200,
                                shard_name=name,
                                shard_manifest_sha256=manifest["manifest_sha256"],
                            )
                        ),
                        encoding="utf-8",
                    )
                    self._add_job(jobs, job_name, index * 1000, 200 + index * 10)

            for name in ("A", "B"):
                sample_id = f"repeat-shard-{name}"
                job_name = f"Django study {sample_id}"
                shard = manifest["shards"][name]
                target = results_dir / "repeat" / name / "summary.json"
                target.parent.mkdir(parents=True)
                target.write_text(
                    json.dumps(
                        self._summary(
                            sample_id,
                            job_name,
                            shard["test_count"],
                            180,
                            shard_name=name,
                            shard_manifest_sha256=manifest["manifest_sha256"],
                        )
                    ),
                    encoding="utf-8",
                )
                self._add_job(jobs, job_name, 4000, 190)

            report = aggregate_study(
                results_dir,
                jobs,
                "head-sha",
                "base-sha",
                "sharded_parallel2",
            )
            with patch.dict("os.environ", {"BENCHMARK_FINAL_REFS_VALID": "false"}):
                drifted_report = aggregate_study(
                    results_dir,
                    jobs,
                    "head-sha",
                    "base-sha",
                    "sharded_parallel2",
                )

        self.assertEqual(report["comparison_status"], "valid")
        self.assertEqual(report["selected_repeat_strategy"], "sharded_parallel2")
        self.assertEqual(
            report["strategies"]["sharded_parallel2"]["pair_wall_median_seconds"], 220.0
        )
        self.assertEqual(
            report["strategies"]["sharded_parallel2"]["runner_minutes_total"], 22.0
        )
        self.assertEqual(report["confirmatory_repeat"]["status"], "valid")
        self.assertEqual(report["campaign_status"], "valid")
        self.assertEqual(report["confirmatory_repeat"]["test_count"], 4)
        self.assertEqual(report["confirmatory_repeat"]["pair_wall_seconds"], 190.0)
        self.assertEqual(report["confirmatory_repeat"]["runner_minutes"], 6.333)
        self.assertEqual(
            report["strategies"]["sharded_parallel2"]["runner_minutes_range"],
            {"min": 7.0, "max": 7.667},
        )
        first_serial = report["strategies"]["serial"]["samples"][0]
        self.assertEqual(first_serial["sample_id"], "serial-1")
        self.assertEqual(first_serial["command_wall_seconds"], 600)
        self.assertEqual(first_serial["job_elapsed_seconds"], 600.0)
        self.assertEqual(first_serial["django_database_setup_seconds"], 12.0)
        self.assertEqual(first_serial["teardown_window_seconds"], 2.0)
        self.assertFalse(drifted_report["live_pr_refs_unchanged"])
        self.assertEqual(drifted_report["campaign_status"], "inconclusive")
        self.assertEqual(
            drifted_report["confirmatory_repeat"]["status"], "inconclusive"
        )

    def test_comparison_is_inconclusive_when_a_required_serial_sample_is_missing(self):
        with tempfile.TemporaryDirectory() as temporary:
            results_dir = Path(temporary)
            jobs = []
            for index in range(1, 4):
                if index > 1:
                    sample_id = f"serial-{index}"
                    job_name = f"Django study {sample_id}"
                    target = results_dir / sample_id / "summary.json"
                    target.parent.mkdir()
                    target.write_text(
                        json.dumps(self._summary(sample_id, job_name, 1, 100)),
                        encoding="utf-8",
                    )
                    self._add_job(jobs, job_name, index * 10, 100)
                sample_id = f"parallel4-{index}"
                job_name = f"Django study {sample_id}"
                target = results_dir / sample_id / "summary.json"
                target.parent.mkdir()
                target.write_text(
                    json.dumps(self._summary(sample_id, job_name, 1, 90)),
                    encoding="utf-8",
                )
                self._add_job(jobs, job_name, index * 10, 90)

            report = aggregate_study(results_dir, jobs, "head-sha", "base-sha")

        self.assertEqual(report["comparison_status"], "inconclusive")
        self.assertIsNone(report["selected_repeat_strategy"])


if __name__ == "__main__":
    unittest.main()
