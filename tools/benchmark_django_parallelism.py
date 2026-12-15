"""Run one full-suite CI benchmark while retaining Django's normal DB lifecycle."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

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
        return result


def build_test_command(workers: str) -> list[str]:
    if workers not in SUPPORTED_WORKERS:
        raise ValueError(f"Unsupported worker setting: {workers}")
    command = [sys.executable, "manage.py", "test", "--timing", "--durations=20"]
    if workers != "serial":
        command.extend(["--parallel", workers])
    return command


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


def run_benchmark(workers: str, phase: str, results_dir: Path) -> int:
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
    command = build_test_command(workers)

    metadata = {
        "phase": phase,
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
    parser.add_argument(
        "--workers", choices=[*sorted(SUPPORTED_WORKERS), "auto"], required=True
    )
    parser.add_argument("--phase", required=True)
    parser.add_argument("--results-dir", type=Path, required=True)
    arguments = parser.parse_args()
    try:
        return run_benchmark(arguments.workers, arguments.phase, arguments.results_dir)
    except Exception as error:
        arguments.results_dir.mkdir(parents=True, exist_ok=True)
        error_text = f"{type(error).__name__}: {error}\n"
        (arguments.results_dir / "benchmark-error.txt").write_text(
            error_text, encoding="utf-8"
        )
        print(error_text, file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
