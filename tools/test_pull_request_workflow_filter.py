"""Exercise the actual job conditions against GitHub pull_request payload shapes."""

from __future__ import annotations

import ast
import math
import re
import unittest
from pathlib import Path
from typing import Any


WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "pull-request-tests.yml"
JOBS = ("frontend-checks", "django-tests", "vitest", "tools-pytest")
REQUIRED_NAMES = {
    "frontend-checks": "Frontend checks",
    "django-tests": "Django tests",
    "vitest": "Vitest",
    "tools-pytest": "Tools pytest",
}
REQUIRED_COMMANDS = {
    "frontend-checks": ("npm ci", "npm run lint", "npm run build"),
    "django-tests": (
        "python -m pip install -r requirements.txt",
        "python manage.py test --parallel 4 --timing --durations=20",
    ),
    "vitest": ("npm ci", "npm test"),
    "tools-pytest": (
        "python -m pip install -r requirements-test.txt",
        "python -m pytest tools -q",
    ),
}
REQUIRED_TOOL_ASSET_SETUP = (
    "SYSTEM_ONE_TOKENIZER_PATH: ${{ runner.temp }}/systemone/d1-tokenizer.json",
    "https://huggingface.co/LiquidAI/d1-3B/resolve/da1fe36a861f24690f27f622dca1d8688503d113/tokenizer.json",
    "8096ecb9f54599d756c8de728a598a340bc1e43c0deb77ddd62456c38349fcee",
    'sha256sum --check',
)


def job_condition(workflow: str, job_name: str) -> str:
    lines = workflow.splitlines()
    marker = f"  {job_name}:"
    start = lines.index(marker) + 1
    condition_start = next(i for i in range(start, len(lines)) if lines[i] == "    if: >-")
    condition_lines: list[str] = []
    for line in lines[condition_start + 1 :]:
        if line and len(line) - len(line.lstrip()) < 6:
            break
        condition_lines.append(line.strip())
    return " ".join(condition_lines).replace("${{", "").replace("}}", "").strip()


def job_name(workflow: str, job_name: str) -> str:
    lines = workflow.splitlines()
    marker = f"  {job_name}:"
    start = lines.index(marker) + 1
    name_line = next(line for line in lines[start:] if line.startswith("    name: "))
    return name_line.removeprefix("    name: ").strip()


def job_block(workflow: str, job_id: str) -> str:
    lines = workflow.splitlines()
    start = lines.index(f"  {job_id}:")
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^  [\w-]+:$", lines[i])), len(lines))
    return "\n".join(lines[start:end])


def _lookup(context: dict[str, Any], path: str) -> Any:
    value: Any = context
    for part in path.split("."):
        if not isinstance(value, dict):
            return ""
        if part not in value:
            return ""
        value = value[part]
    return value


def _evaluate(expression: str, context: dict[str, Any]) -> Any:
    def substitute(match: re.Match[str]) -> str:
        value = _lookup(context, match.group(0).removeprefix("github."))
        return repr(value)

    python_expression = re.sub(r"github(?:\.[A-Za-z_][\w-]*)+", substitute, expression)
    python_expression = python_expression.replace("||", "or").replace("&&", "and")
    python_expression = re.sub(r"\bfalse\b", "False", python_expression, flags=re.IGNORECASE)
    python_expression = re.sub(r"\btrue\b", "True", python_expression, flags=re.IGNORECASE)
    tree = ast.parse(python_expression, mode="eval")

    def gha_equal(left: Any, right: Any) -> bool:
        if type(left) is type(right):
            if isinstance(left, str):
                return left.casefold() == right.casefold()
            return left == right

        def number(value: Any) -> float:
            if value is None:
                return 0
            if isinstance(value, bool):
                return int(value)
            if isinstance(value, (int, float)):
                return float(value)
            if isinstance(value, str):
                if value == "":
                    return 0
                try:
                    return float(value)
                except ValueError:
                    return math.nan
            return math.nan

        left_number, right_number = number(left), number(right)
        return not (math.isnan(left_number) or math.isnan(right_number)) and left_number == right_number

    def visit(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                result: Any = True
                for value in node.values:
                    result = visit(value)
                    if not result:
                        return result
                return result
            if isinstance(node.op, ast.Or):
                result = False
                for value in node.values:
                    result = visit(value)
                    if result:
                        return result
                return result
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            left, right = visit(node.left), visit(node.comparators[0])
            if isinstance(node.ops[0], ast.Eq):
                return gha_equal(left, right)
            if isinstance(node.ops[0], ast.NotEq):
                return not gha_equal(left, right)
        raise AssertionError(f"Unsupported expression node in workflow condition: {ast.dump(node)}")

    return visit(tree)


def _event(action: str, *, draft: bool = False, changes: dict[str, Any] | None = None, event_name: str = "pull_request", run_id: int = 1001) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "event_name": event_name,
        "ref": "refs/pull/42/merge",
        "run_id": run_id,
        "event": {"action": action},
    }
    if event_name == "pull_request":
        payload["event"]["pull_request"] = {"number": 42, "draft": draft, "head": {"sha": "head-sha"}, "base": {"ref": "main"}}
    if changes is not None:
        payload["event"]["changes"] = changes
    return payload


class PullRequestWorkflowFilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        pull_request_types = workflow.split("  pull_request:", 1)[1].split("    types:", 1)[1]
        pull_request_types = pull_request_types.split("  merge_group:", 1)[0]
        cls.pull_request_types = set(re.findall(r"^      - ([a-z_]+)$", pull_request_types, flags=re.MULTILINE))
        cls.conditions = {job: job_condition(workflow, job) for job in JOBS}
        cls.job_names = {job: job_name(workflow, job) for job in JOBS}
        cls.concurrency_group = re.search(r"^  group: (.+)$", workflow, flags=re.MULTILINE).group(1)

    def decisions(self, payload: dict[str, Any]) -> dict[str, bool]:
        return {job: bool(_evaluate(condition, payload)) for job, condition in self.conditions.items()}

    def concurrency_key(self, payload: dict[str, Any]) -> str:
        return re.sub(
            r"\$\{\{\s*(.*?)\s*\}\}",
            lambda match: str(_evaluate(match.group(1), payload)),
            self.concurrency_group,
        )

    def displayed_names(self, payload: dict[str, Any]) -> dict[str, str]:
        return {
            job: (
                name
                if "${{" not in name
                else str(_evaluate(name.replace("${{", "").replace("}}", "").strip(), payload))
            )
            for job, name in self.job_names.items()
        }

    def assert_all_jobs(self, payload: dict[str, Any], expected: bool) -> None:
        self.assertEqual(self.decisions(payload), {job: expected for job in JOBS})

    def test_title_and_body_only_edits_skip_both_heavy_jobs(self) -> None:
        self.assertIn("edited", self.pull_request_types)
        for changes in ({"title": {"from": "old"}}, {"body": {"from": "old"}}, {"title": {"from": "old"}, "body": {"from": "old"}}):
            with self.subTest(changes=changes):
                payload = _event("edited", changes=changes)
                self.assert_all_jobs(payload, False)
                self.assertEqual(self.displayed_names(payload), REQUIRED_NAMES)

    def test_base_retarget_to_main_runs_both_jobs(self) -> None:
        payload = _event("edited", changes={"base": {"ref": {"from": "release"}, "sha": {"from": "base-sha"}}})
        self.assert_all_jobs(payload, True)
        self.assertEqual(self.displayed_names(payload), REQUIRED_NAMES)

    def test_draft_pr_open_reopen_and_code_update_run_both_jobs(self) -> None:
        for action in ("opened", "reopened", "synchronize"):
            with self.subTest(action=action):
                self.assertIn(action, self.pull_request_types)
                for draft in (False, True):
                    with self.subTest(draft=draft):
                        payload = _event(action, draft=draft)
                        self.assert_all_jobs(payload, True)
                        self.assertEqual(self.displayed_names(payload), REQUIRED_NAMES)

    def test_ready_and_draft_conversion_do_not_start_duplicate_ci(self) -> None:
        self.assertNotIn("ready_for_review", self.pull_request_types)
        self.assertNotIn("converted_to_draft", self.pull_request_types)

    def test_draft_base_retarget_still_runs_required_jobs(self) -> None:
        payload = _event("edited", draft=True, changes={"base": {"ref": {"from": "release"}}})
        self.assert_all_jobs(payload, True)
        self.assertEqual(self.displayed_names(payload), REQUIRED_NAMES)

    def test_merge_group_runs_both_jobs(self) -> None:
        self.assertIn("  merge_group:", WORKFLOW.read_text(encoding="utf-8"))
        self.assert_all_jobs(_event("checks_requested", event_name="merge_group"), True)

    def test_metadata_job_name_guard_is_specific_to_pull_request_events(self) -> None:
        payload = _event("edited", event_name="workflow_dispatch")
        self.assertEqual(self.displayed_names(payload), REQUIRED_NAMES)

    def test_native_rerun_keeps_original_code_or_base_change_event(self) -> None:
        code_event = _event("synchronize")
        base_change_event = _event("edited", changes={"base": {"ref": {"from": "release"}}})
        self.assert_all_jobs(code_event, True)
        self.assert_all_jobs(base_change_event, True)

    def test_static_contexts_execute_the_complete_supported_suite_commands(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertEqual(self.job_names, REQUIRED_NAMES)
        for job_id, commands in REQUIRED_COMMANDS.items():
            with self.subTest(job=job_id):
                block = job_block(workflow, job_id)
                for command in commands:
                    with self.subTest(command=command):
                        self.assertIn(f"run: {command}", block)

    def test_tools_job_installs_only_the_pinned_tokenizer_asset_for_tests(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        block = job_block(workflow, "tools-pytest")
        for expected in REQUIRED_TOOL_ASSET_SETUP:
            with self.subTest(expected=expected):
                self.assertIn(expected, block)

    def test_metadata_edit_cannot_cancel_active_test_concurrency_group(self) -> None:
        normal = _event("synchronize", run_id=1001)
        metadata_edit = _event("edited", changes={"body": {"from": "old"}}, run_id=1002)
        base_retarget = _event("edited", changes={"base": {"ref": {"from": "release"}}}, run_id=1003)
        self.assertEqual(self.concurrency_key(normal), "pull-request-tests-42-tests")
        self.assertEqual(self.concurrency_key(base_retarget), self.concurrency_key(normal))
        self.assertEqual(self.concurrency_key(metadata_edit), "pull-request-tests-42-1002")
        self.assertNotEqual(self.concurrency_key(metadata_edit), self.concurrency_key(normal))


if __name__ == "__main__":
    unittest.main()
