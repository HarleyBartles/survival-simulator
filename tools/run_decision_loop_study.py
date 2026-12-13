"""Run the constructed decision-loop study without importing Django."""

import argparse
import copy
import hashlib
import json
import platform
from pathlib import Path
import sys
import time
import tracemalloc

from tools.decision_loop_observability import (
    analyze_case,
    analyze_manifest,
    compare_case_expectations,
    validate_manifest,
)


def _positive_values(raw):
    try:
        values = tuple(int(item) for item in raw.split(","))
    except ValueError as error:
        raise argparse.ArgumentTypeError("values must be comma-separated integers") from error
    if not values or any(value < 2 for value in values) or tuple(sorted(set(values))) != values:
        raise argparse.ArgumentTypeError("values must be unique, ascending integers of at least two")
    return values


def _benchmark(case, sizes):
    rows = []
    template = case["decisions"][0]
    for size in sizes:
        decisions = []
        for index in range(size):
            item = copy.deepcopy(template)
            item["decision_id"] = f"benchmark-{index}"
            item["sequence"] = index
            item["owner"] = "constructed-benchmark-person"
            item["logical_time"] = 1
            item["packet"]["request_id"] = f"benchmark-request-{index}"
            item["outcome"] = None
            item["progress_markers"] = []
            item.pop("progress_projection", None)
            item["provider_attempts"] = []
            item["claim_reclaim_count"] = 0
            decisions.append(item)
        benchmark_case = {
            "id": f"constructed-benchmark-{size}",
            "provenance": "constructed",
            "expected": {"_totals": {"decision_count": size}},
            "decisions": decisions,
        }
        tracemalloc.start()
        started = time.perf_counter()
        analyze_case(benchmark_case)
        elapsed = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        rows.append({"decision_rows": size, "elapsed_seconds": round(elapsed, 6),
                     "peak_python_bytes": peak})
    return rows


def _markdown(result, manifest_sha256, benchmark):
    cycle_headers = " / ".join(str(window) for window in result["situation_cycle_windows"])
    lines = [
        "# Constructed decision-loop study",
        "",
        f"Manifest SHA256: `{manifest_sha256}`",
        "",
        "All executable cases are constructed. `PASS` means output matched the case's predeclared rubric, not that the signal is empirically accurate. Real runtime actions remain unclassified for progress; these cases do not estimate hotel false-alarm rates.",
        "Threshold columns count decision positions at or above each occurrence count (2 / 3 / 5); situation-cycle columns count situation pairs, not unique alerts. Both are candidate counts, not alert totals. Situation-cycle candidates require matching canonical `packet.situation` values across a distinct intermediate situation, visible in the configured windows. Selected choices are not part of this signal. Progress-class counts are decision-level totals within each case, not case counts. Candidate signals are review prompts, not proof of a situation cycle or lack of progress.",
        "The legitimate-reconsideration fixture still raises a typed-failure candidate at threshold 2 despite changed presentation. This is a useful false signal in the constructed matrix and shows why repeat candidates need human/context review.",
        "",
        f"| Case | Rubric | Decisions | Provider attempts | Exact-repeat candidates (2/3/5) | Typed-failure candidates (2/3/5) | Situation-cycle pairs ({cycle_headers}) | Progress classes (observed / no-progress / unknown) |",
        "| --- | --- | ---: | ---: | --- | --- | --- | --- |",
    ]
    for case in result["cases"]:
        decisions = case["decisions"]
        exact = [str(sum(item["repeat_thresholds"][str(threshold)] for item in decisions))
                 for threshold in result["thresholds"]]
        failures = [str(sum(item["typed_failure_repeat_thresholds"][str(threshold)]
                            for item in decisions)) for threshold in result["thresholds"]]
        situation_cycles = [str(sum(window in candidate["windows"]
                                    for candidate in case["situation_cycle_candidates"]))
                            for window in result["situation_cycle_windows"]]
        progress_classes = [
            str(sum(item["progress_classification"] == classification for item in decisions))
            for classification in ("mechanical_progress_observed", "no_progress_supported", "progress_unknown")
        ]
        lines.append(
            f"| {case['case_id']} | {'PASS' if case['expected_matches'] else 'FAIL'} "
            f"| {case['decision_count']} | {case['provider_attempt_count']} "
            f"| {' / '.join(exact)} | {' / '.join(failures)} | {' / '.join(situation_cycles)} | {' / '.join(progress_classes)} |"
        )
    if benchmark:
        lines.extend(["", "## Local synthetic benchmark", "",
                      f"One measurement per size with `tracemalloc` enabled; Python {platform.python_version()} on `{platform.platform()}`. These are local constructed-fixture measurements, not production estimates.", "",
                      "| Decision rows | Elapsed seconds | Peak Python bytes |",
                      "| ---: | ---: | ---: |"])
        lines.extend(f"| {item['decision_rows']} | {item['elapsed_seconds']} | {item['peak_python_bytes']} |"
                     for item in benchmark)
    lines.append("")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="explicit constructed-case manifest to analyze")
    parser.add_argument("--format", choices=("json", "markdown"), default="json")
    parser.add_argument("--thresholds", type=_positive_values, default=(2, 3, 5))
    parser.add_argument("--situation-cycle-windows", type=_positive_values, default=(4, 10))
    parser.add_argument("--benchmark", action="store_true",
                        help="measure generated constructed traces at 1k and 10k decisions")
    args = parser.parse_args(argv)

    raw = args.manifest.read_bytes()
    manifest = validate_manifest(json.loads(raw.decode("utf-8")))
    result = analyze_manifest(manifest, thresholds=args.thresholds,
                              situation_cycle_windows=args.situation_cycle_windows)
    result["manifest_sha256"] = hashlib.sha256(raw).hexdigest()
    for case, case_result in zip(manifest["cases"], result["cases"]):
        mismatches = compare_case_expectations(case, case_result)
        case_result["expected_matches"] = not mismatches
        case_result["mismatches"] = mismatches
    benchmark = _benchmark(manifest["cases"][0], (1000, 10000)) if args.benchmark else []
    if args.format == "markdown":
        print(_markdown(result, result["manifest_sha256"], benchmark), end="")
    else:
        if benchmark:
            result["synthetic_benchmark"] = benchmark
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
