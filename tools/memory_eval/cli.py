"""Offline-first command line interface for memory evaluation artifacts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .contracts import candidate_ids, validate_case
from .context_admission import write_score_context_admission
from .scoring import build_score_batches
from .selectors import select
from .token_costs import TokenCostOracle


def _read(path: str):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write(value, output: str | None):
    body = json.dumps(value, indent=2, ensure_ascii=False)
    if output:
        target = Path(output).resolve()
        repo = Path(__file__).resolve().parents[2]
        if target == repo or repo in target.parents:
            raise SystemExit("evaluation outputs must be outside the repository")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body + "\n", encoding="utf-8")
    else:
        print(body)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="memory-eval")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("validate", "score-plan"):
        sub = subparsers.add_parser(command)
        sub.add_argument("case")
        sub.add_argument("--output")
    selection = subparsers.add_parser("select")
    selection.add_argument("case")
    selection.add_argument("scores")
    selection.add_argument("policy", choices=("D-v1", "S-v1", "G-v1", "H-v1", "HR-v1"))
    selection.add_argument("--output")
    admission = subparsers.add_parser("score-admission")
    admission.add_argument("request_artifact")
    admission.add_argument("--approved-jit-sha256", required=True)
    admission.add_argument("--receipt-output", required=True)
    args = parser.parse_args(argv)
    if args.command == "score-admission":
        summary = write_score_context_admission(
            args.request_artifact, args.receipt_output,
            approved_jit_sha256=args.approved_jit_sha256)
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0 if summary["all_admitted"] else 2
    case = _read(args.case)
    errors = validate_case(case)
    if errors:
        raise SystemExit("invalid case: " + "; ".join(errors))
    if args.command == "validate":
        _write({"valid": True, "candidate_ids": candidate_ids(case)}, args.output)
    elif args.command == "score-plan":
        _write({"batches": build_score_batches(case)}, args.output)
    else:
        oracle = TokenCostOracle(case, args.policy)
        _write(select(case, args.policy, _read(args.scores), cost_oracle=oracle), args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
