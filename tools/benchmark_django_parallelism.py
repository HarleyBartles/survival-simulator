"""Run one full-suite CI benchmark while retaining Django's normal DB lifecycle."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
import unittest
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

DATABASE_EVENT = re.compile(
    r"^(?P<kind>Creating|Cloning|Destroying) test database for alias ['\"](?P<alias>[^'\"]+)['\"]"
)
TEST_COUNT = re.compile(r"^Found (?P<count>\d+) test\(s\)\.")
DATABASE_SETUP_TIME = re.compile(r"^Total database setup took (?P<seconds>[\d.]+)s$")
TOTAL_RUN_TIME = re.compile(r"^Total run took (?P<seconds>[\d.]+)s$")
SUPPORTED_WORKERS = {"serial", "2", "4"}


@dataclass
class OutputSummary:
    test_count: int | None = None
    created_aliases: list[str] = field(default_factory=list)
    cloned_aliases: list[str] = field(default_factory=list)
    destroyed_aliases: list[str] = field(default_factory=list)
    django_database_setup_seconds: float | None = None
    django_total_run_seconds: float | None = None
    first_destroy_elapsed_seconds: float | None = None
    teardown_window_seconds: float | None = None

    def observe(self, line: str, elapsed: float) -> None:
        stripped = line.strip()
        count_match = TEST_COUNT.match(stripped)
        if count_match:
            self.test_count = int(count_match.group("count"))

        setup_match = DATABASE_SETUP_TIME.match(stripped)
        if setup_match:
            self.django_database_setup_seconds = float(setup_match.group("seconds"))

        total_run_match = TOTAL_RUN_TIME.match(stripped)
        if total_run_match:
            self.django_total_run_seconds = float(total_run_match.group("seconds"))

        event_match = DATABASE_EVENT.match(stripped)
        if event_match:
            kind = event_match.group("kind")
            alias = event_match.group("alias")
            if kind == "Creating":
                self.created_aliases.append(alias)
            elif kind == "Cloning":
                self.cloned_aliases.append(alias)
            else:
                self.destroyed_aliases.append(alias)
                if self.first_destroy_elapsed_seconds is None:
                    self.first_destroy_elapsed_seconds = elapsed

    def finish(self, elapsed: float) -> None:
        if self.first_destroy_elapsed_seconds is not None:
            self.teardown_window_seconds = round(
                max(0.0, elapsed - self.first_destroy_elapsed_seconds), 3
            )

    def to_dict(self) -> dict[str, object]:
        result = asdict(self)
        result["created_database_count"] = len(self.created_aliases)
        result["worker_database_clone_count"] = len(self.cloned_aliases)
        result["observed_create_clone_message_count"] = len(self.created_aliases) + len(
            self.cloned_aliases
        )
        result["database_setup_timing_source"] = (
            "Django --timing: Total database setup"
            if self.django_database_setup_seconds is not None
            else "unknown: Django database setup timing line missing"
        )
        result["teardown_timing_source"] = (
            "elapsed from first Django database-destroy message to process exit"
            if self.teardown_window_seconds is not None
            else "unknown: Django database-destroy message missing"
        )
        return result


def build_test_command(workers: str, test_labels: list[str] | None = None) -> list[str]:
    if workers not in SUPPORTED_WORKERS:
        raise ValueError(f"Unsupported worker setting: {workers}")
    command = [sys.executable, "manage.py", "test", "--timing", "--durations=20"]
    if workers != "serial":
        command.extend(["--parallel", workers])
    if test_labels:
        command.extend(test_labels)
    return command


def validate_partition(
    full_test_ids: list[str], shard_test_ids: list[list[str]]
) -> None:
    flattened = [test_id for shard in shard_test_ids for test_id in shard]
    if len(flattened) != len(set(flattened)):
        raise ValueError("shard test IDs are duplicated")
    if set(flattened) != set(full_test_ids) or len(flattened) != len(full_test_ids):
        raise ValueError("shard test IDs do not exactly cover the default suite")


def build_partition_manifest(
    source_sha: str,
    test_ids_by_class: dict[str, list[str]],
    balance_fraction: float = 0.10,
) -> dict[str, object]:
    if not source_sha:
        raise ValueError("source SHA is required")
    if not test_ids_by_class or any(
        not label or not ids for label, ids in test_ids_by_class.items()
    ):
        raise ValueError("every shard class must have a label and at least one test ID")

    all_ids = [test_id for ids in test_ids_by_class.values() for test_id in ids]
    if len(all_ids) != len(set(all_ids)):
        raise ValueError("default suite contains duplicate test IDs")

    classes = {"A": [], "B": []}
    ids_by_shard = {"A": [], "B": []}
    for class_label in sorted(test_ids_by_class):
        shard_name = "A" if len(ids_by_shard["A"]) <= len(ids_by_shard["B"]) else "B"
        classes[shard_name].append(class_label)
        ids_by_shard[shard_name].extend(test_ids_by_class[class_label])

    full_test_ids = sorted(all_ids)
    validate_partition(full_test_ids, [ids_by_shard["A"], ids_by_shard["B"]])
    counts = {name: len(ids_by_shard[name]) for name in ("A", "B")}
    if not all(counts.values()):
        raise ValueError("both shards must contain tests")
    if abs(counts["A"] - counts["B"]) > len(full_test_ids) * balance_fraction:
        raise ValueError("shard test counts exceed the configured balance threshold")

    manifest: dict[str, object] = {
        "source_sha": source_sha,
        "full_test_ids": full_test_ids,
        "shards": {
            name: {
                "class_labels": sorted(classes[name]),
                "test_ids": sorted(ids_by_shard[name]),
                "test_count": counts[name],
            }
            for name in ("A", "B")
        },
    }
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    manifest["manifest_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return manifest


def _suite_test_cases(suite: unittest.TestSuite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _suite_test_cases(item)
        else:
            yield item


def _ensure_repository_root_on_sys_path() -> None:
    repository_root = Path(__file__).resolve().parents[1]
    repository_root_text = str(repository_root)
    if repository_root_text not in sys.path:
        sys.path.insert(0, repository_root_text)


def _django_test_ids(test_labels: list[str] | None = None) -> list[unittest.TestCase]:
    # Invoking this file as `python tools/benchmark_django_parallelism.py` puts
    # tools/, rather than the repository root, on sys.path. Django settings and
    # installed app discovery need the same root import path as manage.py.
    _ensure_repository_root_on_sys_path()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from django.test.runner import DiscoverRunner

    runner = DiscoverRunner(verbosity=0, interactive=False, parallel=0)
    suite = runner.build_suite(test_labels=test_labels)
    return list(_suite_test_cases(suite))


def create_shard_manifest(source_sha: str) -> dict[str, object]:
    cases = _django_test_ids()
    test_ids_by_class: dict[str, list[str]] = {}
    for case in cases:
        class_type = type(case)
        class_label = f"{class_type.__module__}.{class_type.__qualname__}"
        test_ids_by_class.setdefault(class_label, []).append(case.id())
    manifest = build_partition_manifest(source_sha, test_ids_by_class)

    for shard in manifest["shards"].values():
        rebuilt_cases = _django_test_ids(shard["class_labels"])
        rebuilt_ids = sorted(case.id() for case in rebuilt_cases)
        if rebuilt_ids != shard["test_ids"]:
            raise ValueError("Django class-label reconstruction changed shard test IDs")
    return manifest


def write_shard_manifest(path: Path, expected_source_sha: str) -> dict[str, object]:
    actual_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], text=True
    ).strip()
    if actual_sha != expected_source_sha:
        raise RuntimeError(
            f"checked out source {actual_sha} does not match expected SHA {expected_source_sha}"
        )
    manifest = create_shard_manifest(actual_sha)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def load_verified_shard(
    path: Path, shard_name: str, expected_source_sha: str
) -> tuple[dict[str, object], list[str]]:
    if shard_name not in {"A", "B"}:
        raise ValueError(f"Unsupported shard: {shard_name}")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    expected_manifest = create_shard_manifest(expected_source_sha)
    if manifest != expected_manifest:
        raise ValueError("shard manifest does not match the current discovered suite")
    actual_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], text=True
    ).strip()
    if actual_sha != expected_source_sha:
        raise RuntimeError(
            f"checked out source {actual_sha} does not match expected SHA {expected_source_sha}"
        )
    return manifest, manifest["shards"][shard_name]["class_labels"]


def _timestamp_seconds(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def _job_metrics(
    job_name: str, jobs_by_name: dict[str, dict[str, object]]
) -> dict[str, float] | None:
    job = jobs_by_name.get(job_name)
    if not job or not job.get("started_at") or not job.get("completed_at"):
        return None
    started = _timestamp_seconds(str(job["started_at"]))
    completed = _timestamp_seconds(str(job["completed_at"]))
    return {
        "started": started,
        "completed": completed,
        "seconds": max(0.0, completed - started),
    }


def _sample_summaries(results_dir: Path) -> dict[str, dict[str, object]]:
    samples = {}
    for path in results_dir.rglob("summary.json"):
        summary = json.loads(path.read_text(encoding="utf-8"))
        sample_id = summary.get("sample_id")
        if sample_id:
            samples[str(sample_id)] = summary
    return samples


def _same_environment(
    summaries: list[dict[str, object]], expected_head: str, expected_base: str
) -> tuple[bool, str | None]:
    if not summaries:
        return False, "no benchmark summaries"
    fields = (
        "source_sha",
        "pr_head_sha",
        "pr_base_sha",
        "runner_label",
        "runner_os_image",
        "python_version",
        "mysql_version",
    )
    for field_name in fields:
        if len({summary.get(field_name) for summary in summaries}) != 1:
            return False, f"summaries disagree on {field_name}"
    if summaries[0].get("source_sha") != expected_head:
        return False, "source SHA differs from frozen PR head"
    if summaries[0].get("pr_head_sha") != expected_head:
        return False, "summary PR head differs from frozen head"
    if summaries[0].get("pr_base_sha") != expected_base:
        return False, "summary PR base differs from frozen base"
    return True, None


def _strategy_samples(
    samples: dict[str, dict[str, object]],
    sample_ids: list[str],
    strategy: str,
    jobs_by_name: dict[str, dict[str, object]],
    expected_head: str,
    expected_base: str,
    expected_workers: str,
    expected_count: int | None = None,
) -> tuple[list[dict[str, object]], str | None]:
    selected = [samples[sample_id] for sample_id in sample_ids if sample_id in samples]
    if len(selected) != len(sample_ids):
        return (
            selected,
            f"expected {len(sample_ids)} {strategy} samples, found {len(selected)}",
        )
    compatible, reason = _same_environment(selected, expected_head, expected_base)
    if not compatible:
        return selected, reason
    counts = {summary.get("test_count") for summary in selected}
    if len(counts) != 1 or None in counts or next(iter(counts)) <= 0:
        return selected, f"{strategy} test counts are missing or inconsistent"
    if expected_count is not None and counts != {expected_count}:
        return selected, f"{strategy} test count does not match the default suite"
    for summary in selected:
        if summary.get("workers_requested") != expected_workers:
            return (
                selected,
                f"{strategy} sample {summary.get('sample_id')} used the wrong worker setting",
            )
        if summary.get("exit_code") != 0:
            return selected, f"{strategy} sample {summary.get('sample_id')} failed"
        job_name = str(summary.get("job_name", ""))
        timing = _job_metrics(job_name, jobs_by_name)
        if timing is None:
            return (
                selected,
                f"missing GitHub job timestamps for {job_name or summary.get('sample_id')}",
            )
        summary["job_duration_seconds"] = round(timing["seconds"], 3)
        summary["job_started_at"] = timing["started"]
        summary["job_completed_at"] = timing["completed"]
    return selected, None


def _range(values: list[float]) -> dict[str, float]:
    return {"min": round(min(values), 3), "max": round(max(values), 3)}


def aggregate_study(
    results_dir: Path,
    jobs: list[dict[str, object]],
    expected_head: str,
    expected_base: str,
    selected_repeat_strategy: str | None = None,
) -> dict[str, object]:
    samples = _sample_summaries(results_dir)
    jobs_by_name = {str(job["name"]): job for job in jobs if job.get("name")}
    serial, serial_error = _strategy_samples(
        samples,
        [f"serial-{index}" for index in range(1, 4)],
        "serial",
        jobs_by_name,
        expected_head,
        expected_base,
        "serial",
    )
    four_worker, four_error = _strategy_samples(
        samples,
        [f"parallel4-{index}" for index in range(1, 4)],
        "parallel4",
        jobs_by_name,
        expected_head,
        expected_base,
        "4",
    )

    manifest_paths = list(results_dir.rglob("shard-manifest.json"))
    manifest = (
        json.loads(manifest_paths[0].read_text(encoding="utf-8"))
        if manifest_paths
        else None
    )
    full_count = len(manifest["full_test_ids"]) if manifest else None
    shard_summaries = [
        samples.get(f"shard-{index}-{name}")
        for index in range(1, 4)
        for name in ("A", "B")
    ]
    shard_error = None
    shard_pairs: list[dict[str, object]] = []
    if manifest is None:
        shard_error = "no shard manifest artifact"
    elif any(summary is None for summary in shard_summaries):
        shard_error = "one or more shard samples are missing"
    else:
        shard_summaries = [
            summary for summary in shard_summaries if summary is not None
        ]
        compatible, reason = _same_environment(
            shard_summaries, expected_head, expected_base
        )
        if not compatible:
            shard_error = reason
        else:
            for index in range(1, 4):
                pair = {
                    name: samples.get(f"shard-{index}-{name}") for name in ("A", "B")
                }
                if any(item is None for item in pair.values()):
                    shard_error = f"shard pair {index} is incomplete"
                    break
                pair = {name: item for name, item in pair.items() if item is not None}
                for name, item in pair.items():
                    expected_shard = manifest["shards"][name]
                    if (
                        item.get("exit_code") != 0
                        or item.get("workers_requested") != "2"
                        or item.get("test_count") != expected_shard["test_count"]
                        or item.get("shard_manifest_sha256")
                        != manifest["manifest_sha256"]
                        or item.get("shard_name") != name
                    ):
                        shard_error = (
                            f"shard {index}-{name} failed manifest/count validation"
                        )
                        break
                if shard_error:
                    break
                if sum(int(item["test_count"]) for item in pair.values()) != full_count:
                    shard_error = (
                        f"shard pair {index} does not sum to the full suite count"
                    )
                    break
                timings = {
                    name: _job_metrics(str(item.get("job_name", "")), jobs_by_name)
                    for name, item in pair.items()
                }
                if any(value is None for value in timings.values()):
                    shard_error = f"shard pair {index} is missing GitHub job timestamps"
                    break
                valid_timings = {
                    name: value for name, value in timings.items() if value
                }
                started = min(value["started"] for value in valid_timings.values())
                completed = max(value["completed"] for value in valid_timings.values())
                runner_seconds = sum(
                    value["seconds"] for value in valid_timings.values()
                )
                shard_pairs.append(
                    {
                        "repetition": index,
                        "pair_wall_seconds": round(completed - started, 3),
                        "runner_seconds": round(runner_seconds, 3),
                        "runner_minutes": round(runner_seconds / 60, 3),
                        "shards": {
                            name: {
                                "sample_id": item["sample_id"],
                                "test_count": item["test_count"],
                                "command_wall_seconds": item["wall_seconds"],
                                "django_database_setup_seconds": item.get(
                                    "django_database_setup_seconds"
                                ),
                                "teardown_window_seconds": item.get(
                                    "teardown_window_seconds"
                                ),
                                "job_seconds": valid_timings[name]["seconds"],
                            }
                            for name, item in pair.items()
                        },
                    }
                )

    core_error = serial_error or four_error
    if core_error is None and serial[0].get("test_count") != four_worker[0].get(
        "test_count"
    ):
        core_error = "serial and four-worker sample counts differ"
    refs_valid = os.environ.get("BENCHMARK_FINAL_REFS_VALID", "true").lower() == "true"
    if not refs_valid:
        core_error = core_error or "live PR head/base changed during the campaign"
    strategies: dict[str, object] = {}
    for name, rows, error in (
        ("serial", serial, serial_error),
        ("parallel4", four_worker, four_error),
    ):
        if rows and not error:
            elapsed = [float(item["job_duration_seconds"]) for item in rows]
            runner_minutes = [seconds / 60 for seconds in elapsed]
            commands = [float(item["wall_seconds"]) for item in rows]
            setup = [item.get("django_database_setup_seconds") for item in rows]
            teardown = [item.get("teardown_window_seconds") for item in rows]
            strategies[name] = {
                "status": "valid",
                "sample_ids": [item["sample_id"] for item in rows],
                "test_count": rows[0]["test_count"],
                "samples": [
                    {
                        "sample_id": item["sample_id"],
                        "command_wall_seconds": item["wall_seconds"],
                        "job_elapsed_seconds": item["job_duration_seconds"],
                        "django_database_setup_seconds": item.get(
                            "django_database_setup_seconds"
                        ),
                        "teardown_window_seconds": item.get("teardown_window_seconds"),
                        "created_database_count": item.get("created_database_count"),
                        "worker_database_clone_count": item.get(
                            "worker_database_clone_count"
                        ),
                    }
                    for item in rows
                ],
                "job_elapsed_median_seconds": round(median(elapsed), 3),
                "job_elapsed_range_seconds": _range(elapsed),
                "command_wall_median_seconds": round(median(commands), 3),
                "command_wall_range_seconds": _range(commands),
                "runner_minutes_total": round(sum(elapsed) / 60, 3),
                "runner_minutes_median": round(median(runner_minutes), 3),
                "runner_minutes_range": _range(runner_minutes),
                "environment": {
                    field: rows[0].get(field)
                    for field in (
                        "runner_label",
                        "runner_os_image",
                        "python_version",
                        "mysql_version",
                        "source_sha",
                        "pr_head_sha",
                        "pr_base_sha",
                    )
                },
                "database_setup_seconds": setup,
                "teardown_window_seconds": teardown,
            }
        else:
            strategies[name] = {
                "status": "inconclusive",
                "reason": error or "missing samples",
            }

    if shard_error is None and shard_pairs:
        pair_walls = [float(pair["pair_wall_seconds"]) for pair in shard_pairs]
        runner_minutes = [float(pair["runner_minutes"]) for pair in shard_pairs]
        strategies["sharded_parallel2"] = {
            "status": "valid",
            "manifest_sha256": manifest["manifest_sha256"],
            "full_test_count": full_count,
            "pairs": shard_pairs,
            "pair_wall_median_seconds": round(median(pair_walls), 3),
            "pair_wall_range_seconds": _range(pair_walls),
            "runner_minutes_total": round(sum(runner_minutes), 3),
            "runner_minutes_median": round(median(runner_minutes), 3),
            "runner_minutes_range": _range(runner_minutes),
            "runner_minutes_per_pair": runner_minutes,
            "environment": {
                field: shard_summaries[0].get(field)
                for field in (
                    "runner_label",
                    "runner_os_image",
                    "python_version",
                    "mysql_version",
                    "source_sha",
                    "pr_head_sha",
                    "pr_base_sha",
                )
            },
        }
    else:
        strategies["sharded_parallel2"] = {
            "status": "inconclusive",
            "reason": shard_error,
        }

    selected = None
    if core_error is None and refs_valid:
        candidates = []
        if strategies["parallel4"]["status"] == "valid":
            candidates.append(
                (strategies["parallel4"]["job_elapsed_median_seconds"], "parallel4")
            )
        if strategies["sharded_parallel2"]["status"] == "valid":
            candidates.append(
                (
                    strategies["sharded_parallel2"]["pair_wall_median_seconds"],
                    "sharded_parallel2",
                )
            )
        if candidates:
            selected = min(candidates)[1]

    repeat_rows = sorted(
        [
            item
            for item in samples.values()
            if str(item.get("sample_id", "")).startswith("repeat-")
        ],
        key=lambda item: str(item.get("sample_id")),
    )
    repeat_result: dict[str, object] | None = None
    if selected_repeat_strategy:
        repeat_result = {
            "selected_strategy": selected_repeat_strategy,
            "status": "inconclusive",
        }
        if selected_repeat_strategy != selected:
            repeat_result["reason"] = (
                "confirmatory repeat does not match the selected initial strategy"
            )
        elif not refs_valid:
            repeat_result["reason"] = "live PR head/base changed during the campaign"
        else:
            expected_repeat_ids = (
                ["repeat-parallel4"]
                if selected_repeat_strategy == "parallel4"
                else ["repeat-shard-A", "repeat-shard-B"]
            )
            if [
                str(item.get("sample_id")) for item in repeat_rows
            ] == expected_repeat_ids:
                repeated = repeat_rows
                initial_count = (
                    strategies["parallel4"].get("test_count")
                    if selected_repeat_strategy == "parallel4"
                    else full_count
                )
                compatible, repeat_reason = _same_environment(
                    repeated, expected_head, expected_base
                )
                expected_manifest_hash = (
                    manifest.get("manifest_sha256") if manifest else None
                )
                if selected_repeat_strategy == "sharded_parallel2" and any(
                    item.get("shard_manifest_sha256") != expected_manifest_hash
                    or item.get("workers_requested") != "2"
                    for item in repeated
                ):
                    compatible, repeat_reason = (
                        False,
                        "repeat shard worker setting or manifest differs",
                    )
                if selected_repeat_strategy == "parallel4" and any(
                    item.get("workers_requested") != "4" for item in repeated
                ):
                    compatible, repeat_reason = False, "repeat did not use four workers"
                if compatible and all(item.get("exit_code") == 0 for item in repeated):
                    if selected_repeat_strategy == "parallel4":
                        comparable = repeated[0].get("test_count") == initial_count
                    else:
                        by_shard = {item.get("shard_name"): item for item in repeated}
                        comparable = (
                            set(by_shard) == {"A", "B"}
                            and by_shard["A"].get("test_count")
                            == manifest["shards"]["A"]["test_count"]
                            and by_shard["B"].get("test_count")
                            == manifest["shards"]["B"]["test_count"]
                            and sum(int(item["test_count"]) for item in repeated)
                            == full_count
                        )
                    repeat_metrics = {
                        str(item.get("sample_id")): _job_metrics(
                            str(item.get("job_name", "")), jobs_by_name
                        )
                        for item in repeated
                    }
                    if any(value is None for value in repeat_metrics.values()):
                        comparable = False
                    repeat_details = [
                        {
                            "sample_id": item["sample_id"],
                            "shard": item.get("shard_name"),
                            "test_count": item["test_count"],
                            "command_wall_seconds": item.get("wall_seconds"),
                            "django_database_setup_seconds": item.get(
                                "django_database_setup_seconds"
                            ),
                            "teardown_window_seconds": item.get(
                                "teardown_window_seconds"
                            ),
                            "runner_seconds": repeat_metrics[str(item["sample_id"])][
                                "seconds"
                            ]
                            if repeat_metrics[str(item["sample_id"])] is not None
                            else None,
                        }
                        for item in repeated
                    ]
                    valid_repeat_metrics = [
                        value for value in repeat_metrics.values() if value
                    ]
                    pair_started = (
                        min(value["started"] for value in valid_repeat_metrics)
                        if valid_repeat_metrics
                        else None
                    )
                    pair_completed = (
                        max(value["completed"] for value in valid_repeat_metrics)
                        if valid_repeat_metrics
                        else None
                    )
                    repeat_result = {
                        "selected_strategy": selected_repeat_strategy,
                        "status": "valid" if comparable else "inconclusive",
                        "reason": None
                        if comparable
                        else "repeat count, environment or job timestamp mismatch",
                        "sample_ids": [item["sample_id"] for item in repeated],
                        "test_count": sum(int(item["test_count"]) for item in repeated)
                        if selected_repeat_strategy == "sharded_parallel2"
                        else repeated[0].get("test_count"),
                        "manifest_sha256": expected_manifest_hash
                        if selected_repeat_strategy == "sharded_parallel2"
                        else None,
                        "pair_wall_seconds": round(pair_completed - pair_started, 3)
                        if selected_repeat_strategy == "sharded_parallel2"
                        and pair_started is not None
                        else None,
                        "runner_minutes": round(
                            sum(value["seconds"] for value in valid_repeat_metrics)
                            / 60,
                            3,
                        ),
                        "environment": {
                            field: repeated[0].get(field)
                            for field in (
                                "runner_label",
                                "runner_os_image",
                                "python_version",
                                "mysql_version",
                                "source_sha",
                                "pr_head_sha",
                                "pr_base_sha",
                            )
                        },
                        "samples": repeat_details,
                        "jobs": repeat_metrics,
                    }
                else:
                    repeat_result = {
                        "selected_strategy": selected_repeat_strategy,
                        "status": "inconclusive",
                        "reason": repeat_reason or "repeat sample failed",
                    }

    campaign_valid = (
        core_error is None
        and shard_error is None
        and strategies["sharded_parallel2"]["status"] == "valid"
        and refs_valid
        and selected is not None
        and repeat_result is not None
        and repeat_result.get("status") == "valid"
    )
    return {
        "expected_head_sha": expected_head,
        "expected_base_sha": expected_base,
        "default_test_count": full_count,
        "campaign_status": "valid" if campaign_valid else "inconclusive",
        "live_pr_refs_unchanged": refs_valid,
        "comparison_status": "valid" if core_error is None else "inconclusive",
        "comparison_reason": core_error,
        "selected_repeat_strategy": selected,
        "strategies": strategies,
        "confirmatory_repeat": repeat_result,
    }


def mysql_version() -> str:
    import MySQLdb

    connection = MySQLdb.connect(
        host=os.environ.get("DB_HOST", "127.0.0.1"),
        port=int(os.environ.get("DB_PORT", "3306")),
        user=os.environ["DB_USER"],
        passwd=os.environ["DB_PASSWORD"],
        db=os.environ["DB_NAME"],
        connect_timeout=10,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT VERSION()")
            version = cursor.fetchone()[0]
    finally:
        connection.close()
    return str(version)


def operating_system() -> str:
    os_release = Path("/etc/os-release")
    if os_release.exists():
        values = {}
        for line in os_release.read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                values[key] = value.strip('"')
        return f"{values.get('PRETTY_NAME', platform.platform())}; image={os.environ.get('ImageOS', 'unknown')} {os.environ.get('ImageVersion', 'unknown')}"
    return platform.platform()


def comparison_results(
    results_dir: Path, current_environment: dict[str, object] | None = None
) -> list[dict[str, object]]:
    summaries = sorted(results_dir.rglob("summary.json"))
    if len(summaries) != 3:
        raise ValueError(f"expected three comparison summaries, found {len(summaries)}")
    results = [json.loads(path.read_text(encoding="utf-8")) for path in summaries]
    if {result.get("workers_requested") for result in results} != {"serial", "2", "4"}:
        raise ValueError(
            "comparison summaries must contain serial, 2-worker and 4-worker results"
        )
    if any(result.get("exit_code") != 0 for result in results):
        raise ValueError(
            "comparison contains a failed test run; do not choose a repeat setting"
        )
    if any(
        type(result.get("test_count")) is not int or result["test_count"] <= 0
        for result in results
    ):
        raise ValueError("comparison is missing a positive test count")

    for field_name in (
        "source_sha",
        "pr_head_sha",
        "pr_base_sha",
        "runner_label",
        "runner_os_image",
        "python_version",
        "mysql_version",
        "test_count",
    ):
        if len({result.get(field_name) for result in results}) != 1:
            raise ValueError(f"comparison summaries disagree on {field_name}")
    expected_sha = os.environ.get("BENCHMARK_SOURCE_SHA")
    if expected_sha and results[0]["source_sha"] != expected_sha:
        raise ValueError("comparison summaries do not match the current PR head SHA")
    if current_environment:
        for field_name, actual_value in current_environment.items():
            if results[0].get(field_name) != actual_value:
                raise ValueError(
                    f"repeat environment disagrees with comparison on {field_name}"
                )

    parallel = [
        result for result in results if result["workers_requested"] in {"2", "4"}
    ]
    return sorted(parallel, key=lambda result: float(result["wall_seconds"]))


def repeat_test_count_error(expected: object, actual: object) -> str | None:
    if type(expected) is not int or type(actual) is not int or expected != actual:
        return (
            f"repeat test count {actual!r} does not match comparison count {expected!r}"
        )
    return None


def run_benchmark(
    workers: str,
    phase: str,
    results_dir: Path,
    test_labels: list[str] | None = None,
    shard_name: str | None = None,
    shard_manifest_sha256: str | None = None,
) -> int:
    results_dir.mkdir(parents=True, exist_ok=True)
    repeat_selection = None
    actual_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], text=True
    ).strip()
    expected_sha = os.environ.get("BENCHMARK_SOURCE_SHA")
    if expected_sha and actual_sha != expected_sha:
        raise RuntimeError(
            f"checked out source {actual_sha} does not match PR head {expected_sha}"
        )

    version = mysql_version()
    if not version.startswith("8.4"):
        raise RuntimeError(f"expected MySQL 8.4, found {version}")
    runner_os_image = operating_system()
    python_version = platform.python_version()

    if workers == "auto":
        compare_dir = Path(os.environ["BENCHMARK_COMPARE_RESULTS_DIR"])
        current_head_sha = os.environ.get("BENCHMARK_CURRENT_PR_HEAD_SHA")
        current_base_sha = os.environ.get("BENCHMARK_CURRENT_PR_BASE_SHA")
        if current_head_sha != expected_sha:
            raise RuntimeError(
                "current PR head differs from the comparison event; rerun comparison"
            )
        if current_base_sha != os.environ.get("BENCHMARK_BASE_SHA"):
            raise RuntimeError(
                "current PR base differs from the comparison event; rerun comparison"
            )
        current_environment = {
            "source_sha": actual_sha,
            "pr_head_sha": current_head_sha,
            "pr_base_sha": current_base_sha,
            "runner_label": "ubuntu-26.04",
            "runner_os_image": runner_os_image,
            "python_version": python_version,
            "mysql_version": version,
        }
        selected = comparison_results(compare_dir, current_environment)[0]
        workers = str(selected["workers_requested"])
        repeat_selection = {
            "selected_workers": workers,
            "selected_wall_seconds": selected["wall_seconds"],
            "compared_source_sha": selected["source_sha"],
            "compared_test_count": selected["test_count"],
        }
    command = build_test_command(workers, test_labels)

    metadata = {
        "phase": phase,
        "sample_id": os.environ.get("BENCHMARK_SAMPLE_ID", phase),
        "job_name": os.environ.get("BENCHMARK_JOB_NAME"),
        "workers_requested": workers,
        "source_sha": actual_sha,
        "pr_head_sha": expected_sha,
        "pr_base_sha": os.environ.get("BENCHMARK_BASE_SHA"),
        "runner_label": "ubuntu-26.04",
        "runner_os_image": runner_os_image,
        "python_version": python_version,
        "mysql_version": version,
        "command": command,
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "repeat_selection": repeat_selection,
        "shard_name": shard_name,
        "shard_manifest_sha256": shard_manifest_sha256,
    }

    log_path = results_dir / "django-test-output.log"
    summary = OutputSummary()
    started = time.monotonic()
    with log_path.open("w", encoding="utf-8", newline="") as log_file:
        print(f"Benchmark metadata: {json.dumps(metadata, sort_keys=True)}", flush=True)
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        assert process.stdout is not None
        for line in process.stdout:
            elapsed = time.monotonic() - started
            log_file.write(line)
            log_file.flush()
            summary.observe(line, elapsed)
            sys.stdout.write(line)
            sys.stdout.flush()
        exit_code = process.wait()
    wall_seconds = round(time.monotonic() - started, 3)
    summary.finish(wall_seconds)

    repeat_error = None
    if repeat_selection:
        repeat_error = repeat_test_count_error(
            repeat_selection["compared_test_count"], summary.test_count
        )

    result = {
        **metadata,
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "wall_seconds": wall_seconds,
        "exit_code": exit_code,
        "passed_test_count": summary.test_count if exit_code == 0 else None,
        "repeat_comparable": None if repeat_selection is None else repeat_error is None,
        "repeat_comparison_error": repeat_error,
        **summary.to_dict(),
    }
    summary_path = results_dir / "summary.json"
    summary_path.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    write_step_summary(result)
    print(f"Benchmark summary: {json.dumps(result, sort_keys=True)}", flush=True)
    return 1 if repeat_error else exit_code


def write_step_summary(result: dict[str, object]) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    fields = [
        ("Phase", result["phase"]),
        ("Source SHA", result["source_sha"]),
        ("PR head/base", f"{result['pr_head_sha']} / {result['pr_base_sha']}"),
        ("Runner", result["runner_label"]),
        ("OS image", result["runner_os_image"]),
        ("MySQL", result["mysql_version"]),
        ("Python", result["python_version"]),
        ("Workers requested", result["workers_requested"]),
        ("Tests found", result["test_count"]),
        ("Created DBs", result["created_database_count"]),
        ("Worker DB clones", result["worker_database_clone_count"]),
        (
            "Observed create/clone messages",
            result["observed_create_clone_message_count"],
        ),
        ("Django DB setup seconds", result["django_database_setup_seconds"]),
        ("Django total run seconds", result["django_total_run_seconds"]),
        ("Teardown window seconds", result["teardown_window_seconds"]),
        ("DB setup timing source", result["database_setup_timing_source"]),
        ("Test command wall seconds", result["wall_seconds"]),
        ("Exit code", result["exit_code"]),
        ("Repeat comparable", result["repeat_comparable"]),
        ("Repeat comparison validation", result["repeat_comparison_error"]),
    ]
    lines = [
        "## Django parallelism benchmark",
        "",
        "| Measurement | Result |",
        "| --- | --- |",
    ]
    lines.extend(f"| {label} | {value} |" for label, value in fields)
    with Path(summary_path).open("a", encoding="utf-8") as output:
        output.write("\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", choices=[*sorted(SUPPORTED_WORKERS), "auto"])
    parser.add_argument("--phase")
    parser.add_argument("--results-dir", type=Path)
    parser.add_argument("--prepare-shards", action="store_true")
    parser.add_argument("--manifest-file", type=Path)
    parser.add_argument("--shard", choices=["A", "B"])
    parser.add_argument("--expected-source-sha")
    parser.add_argument("--aggregate-study", action="store_true")
    parser.add_argument("--job-times-file", type=Path)
    parser.add_argument("--aggregate-output", type=Path)
    parser.add_argument("--expected-base-sha")
    parser.add_argument("--selected-repeat-strategy")
    arguments = parser.parse_args()
    try:
        if arguments.prepare_shards:
            if not arguments.manifest_file or not arguments.expected_source_sha:
                parser.error(
                    "--prepare-shards requires --manifest-file and --expected-source-sha"
                )
            manifest = write_shard_manifest(
                arguments.manifest_file, arguments.expected_source_sha
            )
            print(json.dumps(manifest, indent=2, sort_keys=True))
            return 0

        if arguments.aggregate_study:
            required = (
                arguments.results_dir,
                arguments.job_times_file,
                arguments.aggregate_output,
                arguments.expected_source_sha,
                arguments.expected_base_sha,
            )
            if any(value is None for value in required):
                parser.error(
                    "--aggregate-study requires --results-dir, --job-times-file, "
                    "--aggregate-output, --expected-source-sha and --expected-base-sha"
                )
            jobs = json.loads(arguments.job_times_file.read_text(encoding="utf-8"))
            selected_repeat_strategy = arguments.selected_repeat_strategy
            if selected_repeat_strategy == "none":
                selected_repeat_strategy = None
            report = aggregate_study(
                arguments.results_dir,
                jobs,
                arguments.expected_source_sha,
                arguments.expected_base_sha,
                selected_repeat_strategy,
            )
            arguments.aggregate_output.parent.mkdir(parents=True, exist_ok=True)
            arguments.aggregate_output.write_text(
                json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            if selected_repeat_strategy is None:
                strategy = report["selected_repeat_strategy"]
                matrix = (
                    [
                        {
                            "sample_id": "repeat-parallel4",
                            "workers": "4",
                            "strategy": "parallel4",
                            "shard": "",
                        }
                    ]
                    if strategy == "parallel4"
                    else [
                        {
                            "sample_id": f"repeat-shard-{name}",
                            "workers": "2",
                            "strategy": "sharded_parallel2",
                            "shard": name,
                        }
                        for name in ("A", "B")
                    ]
                    if strategy == "sharded_parallel2"
                    else [
                        {
                            "sample_id": "skip",
                            "workers": "4",
                            "strategy": "none",
                            "shard": "",
                        }
                    ]
                )
                output_file = os.environ.get("GITHUB_OUTPUT")
                if output_file:
                    with Path(output_file).open("a", encoding="utf-8") as output:
                        output.write(f"strategy={strategy or 'none'}\n")
                        output.write(
                            "matrix=" + json.dumps(matrix, separators=(",", ":")) + "\n"
                        )
            print(json.dumps(report, indent=2, sort_keys=True))
            return 0

        test_labels = None
        shard_name = None
        shard_hash = None
        if arguments.shard:
            if not arguments.manifest_file or not arguments.expected_source_sha:
                parser.error(
                    "--shard requires --manifest-file and --expected-source-sha"
                )
            manifest, test_labels = load_verified_shard(
                arguments.manifest_file, arguments.shard, arguments.expected_source_sha
            )
            shard_name = arguments.shard
            shard_hash = manifest["manifest_sha256"]
        if not arguments.workers or not arguments.phase or not arguments.results_dir:
            parser.error(
                "benchmark execution requires --workers, --phase and --results-dir"
            )
        return run_benchmark(
            arguments.workers,
            arguments.phase,
            arguments.results_dir,
            test_labels=test_labels,
            shard_name=shard_name,
            shard_manifest_sha256=shard_hash,
        )
    except Exception as error:
        error_text = f"{type(error).__name__}: {error}\n"
        if arguments.results_dir is not None:
            arguments.results_dir.mkdir(parents=True, exist_ok=True)
            (arguments.results_dir / "benchmark-error.txt").write_text(
                error_text, encoding="utf-8"
            )
        sys.stderr.write(error_text)
        sys.stderr.flush()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
