import tempfile
import unittest
import subprocess
from unittest.mock import patch
import tools.roadmap_dashboard as dashboard
from pathlib import Path
from tools.roadmap_dashboard import roadmap_records, session_cards


class RoadmapDashboardTests(unittest.TestCase):
    @staticmethod
    def _checkpoint(**overrides):
        values = {
            "Session status": "working", "Goal status": "active", "Goal": "Current goal",
            "Stage": "1", "Slice": "active", "Current work": "Serve guest requests",
            "Next action": "Review service queue", "Branch": "codex/session-work",
            "Worktree": "session-work", "PR": "none", "Blocker": "none",
            "Clears when": "none", "Verified at (UTC)": "2026-12-18T10:00:00Z",
            "Notes": "Verified owner checkpoint",
        }
        values.update(overrides)
        lines = ["# Session card", "## Current checkpoint (dashboard)"]
        lines.extend(f"- {name}: {value}" for name, value in values.items())
        return "\n".join(lines) + "\n"

    def _build_snapshot(self, root):
        builder = getattr(dashboard, "build_dashboard_snapshot", None)
        self.assertTrue(callable(builder), "structured dashboard snapshot builder is missing")
        return builder(root)

    def _dashboard_fixture(self, root, queue_headers=None):
        (root / "sessions").mkdir(parents=True, exist_ok=True)
        (root / "current-sessions.txt").write_text(
            "Session 2 | 2.md\nSession 1 | 1.md\n", encoding="utf-8")
        (root / "sessions" / "1.md").write_text("PRIVATE_CARD_MARKER", encoding="utf-8")
        (root / "sessions" / "2.md").write_text("PRIVATE_CARD_MARKER", encoding="utf-8")
        header = queue_headers or (
            "| ID | Status | Work item | Why it matters | Next action | Clears when | Verified at (UTC) |\n"
            "| --- | --- | --- | --- | --- | --- | --- |\n"
        )
        queue = (
            "## Manager queue\n" + header
            + "| active | active | Release | Enable delivery | Review | Checks pass | 2026-12-17T10:00Z |\n"
            + "| closed | done | Previous work | Complete | None | Merged | 2026-12-16T10:00Z |\n"
        )
        (root / "manager-queue.md").write_text(queue, encoding="utf-8")
        (root / "design-questions.md").write_text(
            "## Open questions\n"
            "| Details | Question | Consequence | Recommendation |\n"
            "| --- | --- | --- | --- |\n"
            "| Details cell | Question cell | Consequence cell | Recommendation cell |\n",
            encoding="utf-8")
        (root / "work-slices.md").write_text(
            "## Work slice register\n"
            "| Slice ID | Stage | Sub-slice | Slice status | Current goal | Goal status | Assigned session | Owner card | Evidence | Blocker / clears when | Verified at (UTC) |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
            "| active | 1 | First slice | active | Active goal | active | Session 2 | 2.md | Evidence | | 2026-12-17T10:00Z |\n"
            "| complete | 1 | Completed slice | merged | Finished goal | complete | Session 2 | 2.md | Merged | | 2026-12-16T10:00Z |\n"
            "| cross | Cross-stage | Shared slice | active | Shared goal | active | Session 1 | wrong-card.md | Evidence | | 2026-12-17T09:00Z |\n"
            "| unrostered | 2 | Unrostered slice | blocked | Unrostered goal | blocked | Session 9 | 9.md | Evidence | Waiting | 2026-12-17T08:00Z |\n",
            encoding="utf-8")
        (root / "resources.md").write_text("RESOURCE_LEDGER_SECRET", encoding="utf-8")

    def test_structured_snapshot_preserves_dashboard_groups_and_safe_fields(self):
        roadmap = """## Current sequence
| Stage | Purpose | Next outcome | Scope and dependencies | Status |
| --- | --- | --- | --- | --- |
| 1. First | First purpose. | none | First scope. | Active: evidence. |
| 2. Second | Second purpose. | none | Second scope. | Paused: evidence. |
"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._dashboard_fixture(root)
            with patch.object(dashboard, "canonical_roadmap",
                              return_value=(roadmap, "Fetched origin/main at " + "a" * 40)):
                original_read_text = Path.read_text
                def reject_resource_read(path, *args, **kwargs):
                    if path.name == "resources.md":
                        raise AssertionError("snapshot read the resource ledger")
                    return original_read_text(path, *args, **kwargs)
                with patch.object(Path, "read_text", reject_resource_read):
                    snapshot = self._build_snapshot(root)

        self.assertTrue(snapshot["roadmap"]["available"])
        self.assertIsNone(snapshot["roadmap"]["freshness"])
        self.assertEqual(snapshot["roadmap"]["revision"], "a" * 40)
        self.assertEqual([row["stage_id"] for row in snapshot["roadmap"]["stages"]], ["1", "2"])
        self.assertEqual(snapshot["roadmap"]["status_counts"]["active"], 1)
        self.assertEqual(snapshot["roadmap"]["status_counts"]["blocked"], 1)
        self.assertEqual(snapshot["work_slices"]["status_counts"]["merged"], 1)
        self.assertEqual(len(snapshot["work_slices"]["cross_stage_items"]), 1)
        self.assertEqual([row["session"] for row in snapshot["sessions"]["items"]],
                         ["Session 2", "Session 1"])
        self.assertEqual(snapshot["sessions"]["items"][0]["session_status"], "unknown")
        self.assertTrue(snapshot["sessions"]["items"][0]["legacy_card"])
        self.assertIsNone(snapshot["sessions"]["freshness"])
        self.assertNotIn("current_goal", snapshot["work_slices"]["items"][0])
        self.assertEqual(snapshot["manager_queue"]["items"][0]["next_action"], "Review")
        self.assertEqual(snapshot["manager_queue"]["completed"][0]["work_item"], "Previous work")
        self.assertEqual(snapshot["design_questions"]["items"][0], {
            "details": "Details cell", "question": "Question cell",
            "consequence": "Consequence cell", "recommendation": "Recommendation cell"})

    def test_structured_snapshot_supports_legacy_queue_and_never_serializes_private_sources(self):
        roadmap = "## Current sequence\n| Stage | Purpose | Next outcome | Scope and dependencies | Status |\n| --- | --- | --- | --- | --- |\n| 1. First | Purpose. | none | Scope. | Active: evidence. |\n"
        legacy_headers = (
            "| ID | Status | Work item | Why it matters | Next action / clears when | Verified at (UTC) |\n"
            "| --- | --- | --- | --- | --- | --- |\n"
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._dashboard_fixture(root, legacy_headers)
            queue = (root / "manager-queue.md").read_text(encoding="utf-8")
            (root / "manager-queue.md").write_text(queue.replace(
                "| active | active | Release | Enable delivery | Review | Checks pass | 2026-12-17T10:00Z |",
                "| active | active | Release | Enable delivery | Review after checks | 2026-12-17T10:00Z |"
            ).replace(
                "| closed | done | Previous work | Complete | None | Merged | 2026-12-16T10:00Z |",
                "| closed | done | Previous work | Complete | None | 2026-12-16T10:00Z |"
            ), encoding="utf-8")
            with patch.object(dashboard, "canonical_roadmap",
                              return_value=(roadmap, "Fetched origin/main at " + "b" * 40)):
                snapshot = self._build_snapshot(root)

        self.assertTrue(snapshot["manager_queue"]["available"])
        self.assertEqual(snapshot["manager_queue"]["items"][0]["clears_when"],
                         "Not separately recorded in this legacy row.")
        serialized = str(snapshot)
        for secret in ("PRIVATE_CARD_MARKER", "RESOURCE_LEDGER_SECRET", str(root),
                       "wrong-card.md", "2.md"):
            self.assertNotIn(secret, serialized)

    def test_structured_snapshot_excludes_malformed_rows_and_warns_on_missing_sources(self):
        roadmap = "## Current sequence\n| Stage | Purpose | Next outcome | Scope and dependencies | Status |\n| --- | --- | --- | --- | --- |\n| 1. First | Purpose. | none | Scope. | Active: evidence. |\n"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._dashboard_fixture(root)
            register_text = (root / "work-slices.md").read_text(encoding="utf-8")
            (root / "work-slices.md").write_text(register_text.replace(
                "| 2.md | Evidence | |", "| 2.md | Evidence at C:\\Users\\Private\\leak.md and /home/private/leak.md api_token=secret-value | |"),
                encoding="utf-8")
            with (root / "work-slices.md").open("a", encoding="utf-8") as register:
                register.write("| invalid | 1 | SECRET_MALFORMED_ROW | active | x | C:\\private\\raw-secret.md | Session 2 | 2.md | x | x | x | extra |\n")
            with (root / "manager-queue.md").open("a", encoding="utf-8") as queue:
                queue.write("| leak | invalid | SECRET_QUEUE_ROW | why | next | clear | 2026-12-17T10:00Z |\n")
            with patch.object(dashboard, "canonical_roadmap",
                              return_value=(roadmap, "Fetched origin/main at " + "c" * 40)):
                malformed = self._build_snapshot(root)
            (root / "manager-queue.md").unlink()
            (root / "design-questions.md").unlink()
            (root / "current-sessions.txt").unlink()
            (root / "work-slices.md").unlink()
            with patch.object(dashboard, "canonical_roadmap", return_value=(None, "private path SECRET")):
                missing = self._build_snapshot(root)
            with patch.object(dashboard, "canonical_roadmap",
                              return_value=(roadmap, "Fetched origin/main at " + "c" * 40)):
                missing_register = self._build_snapshot(root)

        self.assertTrue(any(warning["code"] == "invalid_row"
                            for warning in malformed["work_slices"]["warnings"]))
        for secret in ("SECRET_MALFORMED_ROW", "SECRET_QUEUE_ROW", "raw-secret.md",
                       "C:\\Users\\Private\\leak.md", "C:\\private\\",
                       "/home/private/leak.md", "secret-value"):
            self.assertNotIn(secret, str(malformed))
        self.assertIn("[local path omitted]", str(malformed))
        self.assertFalse(missing["roadmap"]["available"])
        self.assertFalse(missing["manager_queue"]["available"])
        self.assertFalse(missing["design_questions"]["available"])
        self.assertFalse(missing["sessions"]["available"])
        self.assertFalse(missing_register["work_slices"]["available"])
        self.assertIsNone(missing_register["work_slices"]["status_counts"])
        self.assertEqual(missing_register["roadmap"]["stages"][0]["stage_status"], "active")
        for secret in ("private path", "SECRET", str(root), "RESOURCE_LEDGER_SECRET"):
            self.assertNotIn(secret, str(missing))

    def test_structured_snapshot_forces_fetched_main_when_checkout_preview_is_enabled(self):
        roadmap = "## Current sequence\n| Stage | Purpose | Next outcome | Scope and dependencies | Status |\n| --- | --- | --- | --- | --- |\n| 1. First | Purpose. | none | Scope. | Active: evidence. |\n"
        calls = []
        def canonical(source=None):
            calls.append(source)
            if source == "main":
                return roadmap, "Fetched origin/main at " + "d" * 40
            return roadmap.replace("First", "Local preview"), "Local checkout preview"

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._dashboard_fixture(root)
            with patch.dict("os.environ", {"SURVIVAL_DASHBOARD_ROADMAP_SOURCE": "checkout"}), \
                    patch.object(dashboard, "canonical_roadmap", side_effect=canonical):
                snapshot = self._build_snapshot(root)

        self.assertEqual(calls, ["main"])
        self.assertEqual(snapshot["roadmap"]["revision"], "d" * 40)
        self.assertEqual(snapshot["roadmap"]["stages"][0]["stage"], "1. First")

    def test_status_comes_from_roadmap_not_unrelated_old_plan_number(self):
        roadmap = """## Current sequence
| Stage | Purpose | Next outcome | Scope and dependencies | Status |
| --- | --- | --- | --- | --- |
| 1. Restaurant | Guest choice. | none | Study tables. | Active: paused study. |
| 2. Staff | Accommodation. | none | Complete accommodation. | Pending: coordinated work. |
| 3. Later | Future work. | none | Deferred scope. | Future; await dependency. |
"""
        rows = roadmap_records(roadmap)
        self.assertEqual([(row["stage_id"], row["status"]) for row in rows],
                         [("1", "active"), ("2", "pending"), ("3", "future")])

    def test_snapshot_separates_stage_purpose_next_outcome_and_unknown_status(self):
        roadmap = """## Current sequence
| Stage | Purpose | Next outcome | Scope and dependencies | Status |
| --- | --- | --- | --- | --- |
| 1. Restaurant | Preserve guest choice. | none | Shared dining and service. | Active: controlled evidence. |
| 2. Staff | Preserve voluntary work. | Publish roster contract. | Staff coverage and rooms. | uncertain: needs review. |
| 3. Later | Keep future work visible. | none | Deferred scope. | Future: waiting. |
"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._dashboard_fixture(root)
            with patch.object(dashboard, "canonical_roadmap",
                              return_value=(roadmap, "Fetched origin/main at " + "e" * 40)):
                snapshot = self._build_snapshot(root)

        self.assertTrue(snapshot["roadmap"]["available"])
        self.assertEqual(len(snapshot["roadmap"]["stages"]), 3)
        first, second, third = snapshot["roadmap"]["stages"]
        self.assertEqual((first["purpose"], first["next_outcome"], first["scope"]),
                         ("Preserve guest choice.", "none", "Shared dining and service."))
        self.assertEqual(first["status"], "active")
        self.assertEqual(second["purpose"], "Preserve voluntary work.")
        self.assertEqual(second["next_outcome"], "Publish roster contract.")
        self.assertEqual(second["status"], "unknown")
        self.assertEqual(second["stage_status"], "unknown")
        self.assertEqual(third["stage_status"], "future")
        self.assertEqual(snapshot["roadmap"]["status_counts"]["future"], 1)
        self.assertTrue(any(warning["code"] == "invalid_roadmap_status"
                            for warning in snapshot["roadmap"]["warnings"]))

    def test_shared_session_updates_are_read_each_time_and_missing_board_is_visible(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertIsNone(session_cards(root))
            (root / "sessions").mkdir()
            card = root / "sessions" / "owner.md"
            (root / "current-sessions.txt").write_text(
                "Session 1 | owner.md\n", encoding="utf-8")
            card.write_text("first handoff", encoding="utf-8")
            self.assertEqual(session_cards(root)[0]["body"], "first handoff")
            card.write_text("updated handoff", encoding="utf-8")
            self.assertEqual(session_cards(root)[0]["body"], "updated handoff")

    def test_unreadable_rostered_card_is_unknown_with_a_safe_warning_not_legacy(self):
        roadmap = "## Current sequence\n| Stage | Purpose | Next outcome | Scope and dependencies | Status |\n| --- | --- | --- | --- | --- |\n| 1. First | Purpose. | none | Scope. | Active: evidence. |\n"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._dashboard_fixture(root)
            (root / "sessions" / "1.md").write_bytes(b"\xff")
            with patch.object(dashboard, "canonical_roadmap",
                              return_value=(roadmap, "Fetched origin/main at " + "f" * 40)):
                snapshot = self._build_snapshot(root)

        owner = next(item for item in snapshot["sessions"]["items"] if item["session"] == "Session 1")
        self.assertEqual(owner["session_status"], "unknown")
        self.assertFalse(owner["legacy_card"])
        self.assertTrue(any(warning["code"] == "owner_card_unreadable"
                            for warning in snapshot["sessions"]["warnings"]))

    def test_canonical_roadmap_reads_fetched_main_not_checkout(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def git(*args):
                return subprocess.run(["git", *args], cwd=root, check=True,
                                      capture_output=True, text=True).stdout.strip()
            git("init")
            git("config", "user.name", "Dashboard test")
            git("config", "user.email", "dashboard@example.invalid")
            roadmap = root / ".agents" / "roadmaps" / "version-two" / "roadmap.md"
            roadmap.parent.mkdir(parents=True)
            roadmap.write_text("committed main first", encoding="utf-8")
            git("add", ".")
            git("commit", "-m", "first")
            first = git("rev-parse", "HEAD")
            git("update-ref", "refs/remotes/origin/main", first)
            roadmap.write_text("second main", encoding="utf-8")
            git("commit", "-am", "second")
            second = git("rev-parse", "HEAD")
            roadmap.write_text("local branch dirty", encoding="utf-8")
            with patch.object(dashboard, "ROOT", root):
                body, source = dashboard.canonical_roadmap()
                self.assertEqual(body, "committed main first")
                self.assertIn(first, source)
                git("update-ref", "refs/remotes/origin/main", second)
                body, source = dashboard.canonical_roadmap()
                self.assertEqual(body, "second main")
                self.assertIn(second, source)

    def test_manager_queue_keeps_reading_legacy_combined_column(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "manager-queue.md").write_text(
                "## Manager queue\n"
                "| ID | Status | Work item | Why it matters | Next action / clears when | Verified at (UTC) |\n"
                "| --- | --- | --- | --- | --- | --- |\n"
                "| ci | active | Set test workers | Saves CI time | Update workflow, clear after required check passes | 2026-12-16T11:30Z |\n",
                encoding="utf-8",
            )

            rows, _, errors = dashboard.manager_queue(root)

            self.assertEqual(errors, [])
            self.assertEqual(rows[0]["next action"], "Update workflow, clear after required check passes")
            self.assertEqual(rows[0]["clears when"], "Not separately recorded in this legacy row.")

    def test_manager_queue_reads_explicit_stage_and_pr_association_without_dropping_legacy_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "manager-queue.md").write_text(
                "## Manager queue\n"
                "| ID | Status | Work item | Why it matters | Next action | Clears when | Verified at (UTC) | Roadmap / PR association |\n"
                "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
                "| linked | active | Review PR | Handoff | Review | Checks pass | 2026-12-18T10:00Z | stage=6; pr=318 |\n"
                "| shared | queued | Cross-stage work | Coordinate | Plan | Owner assigned | 2026-12-18T10:00Z | stage=cross-stage; pr=none |\n"
                "| bad | queued | Unmapped work | Coordinate | Review | Reconciled | 2026-12-18T10:00Z | stage=unknown; pr=318 |\n",
                encoding="utf-8",
            )

            rows, _, errors = dashboard.manager_queue(root)

        self.assertEqual(len(rows), 3)
        self.assertEqual(errors, [])
        self.assertEqual((rows[0]["roadmap_stage_id"], rows[0]["pr_numbers"]), ("6", [318]))
        self.assertEqual((rows[1]["roadmap_stage_id"], rows[1]["pr_numbers"]), ("cross-stage", []))
        self.assertIsNone(rows[2]["roadmap_stage_id"])
        self.assertEqual(rows[2]["pr_numbers"], [])
        self.assertFalse(rows[2]["association_valid"])

    def test_new_work_slice_rows_preserve_lifecycle_fields_without_legacy_owner_status(self):
        rows, errors = dashboard.work_slice_records(
            "## Work slice register\n"
            "| Slice ID | Stage | Sub-slice | Slice status | Dependency / clears when | Evidence | Verified at (UTC) |\n"
            "| --- | --- | --- | --- | --- | --- | --- |\n"
            "| slice-a | 6 | Reception pilot | handed off | PR awaits integration | #318 green | 2026-12-18T10:00Z |\n",
            {"6"},
        )

        self.assertEqual(errors, [])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["slice status"], "handed off")
        self.assertEqual(rows[0]["dependency / clears when"], "PR awaits integration")
        self.assertNotIn("goal status", rows[0])
        self.assertNotIn("current goal", rows[0])

    def test_owner_checkpoint_overrides_register_status_and_legacy_card_stays_unknown(self):
        roadmap = """## Current sequence
| Stage | Purpose | Next outcome | Scope and dependencies | Status |
| --- | --- | --- | --- | --- |
| 1. First | Purpose | none | Scope | Active: evidence. |
| 2. Second | Purpose | none | Scope | Active: evidence. |
"""
        checkpoint = """# Session card
## Current checkpoint (dashboard)
- Session status: idle
- Goal status: none
- Goal: none
- Stage: none
- Slice: none
- Current work: No active work
- Next action: Wait for assignment
- Branch: codex/test
- Worktree: owner-test
- PR: none
- Blocker: none
- Clears when: none
- Verified at (UTC): 2026-12-18T10:00:00Z
- Notes: Verified idle state
"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._dashboard_fixture(root)
            (root / "sessions" / "2.md").write_text(checkpoint, encoding="utf-8")
            with patch.object(dashboard, "canonical_roadmap",
                              return_value=(roadmap, "Fetched origin/main at " + "f" * 40)):
                snapshot = self._build_snapshot(root)

        self.assertEqual(snapshot["sessions"]["items"][0]["session_status"], "idle")
        self.assertEqual(snapshot["sessions"]["items"][0]["goal_status"], "none")
        self.assertEqual(snapshot["sessions"]["items"][0]["next_action"], "Wait for assignment")
        self.assertEqual(snapshot["sessions"]["items"][1]["session_status"], "unknown")
        self.assertEqual(snapshot["sessions"]["items"][1]["legacy_card"], True)
        self.assertFalse(any(warning["code"] == "legacy_card_missing_checkpoint"
                             for warning in snapshot["sessions"]["warnings"]))

    def test_stages_group_owner_work_and_queue_pr_only_from_explicit_associations(self):
        roadmap = """## Current sequence
| Stage | Purpose | Next outcome | Scope and dependencies | Status |
| --- | --- | --- | --- | --- |
| 1. First | Purpose | Next outcome | Scope | Active: evidence. |
| 2. Second | Purpose | none | Scope | Pending: later. |
"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._dashboard_fixture(root)
            (root / "sessions" / "2.md").write_text(self._checkpoint(
                PR="#318 base=" + "1" * 40 + " head=" + "2" * 40), encoding="utf-8")
            (root / "manager-queue.md").write_text(
                "## Manager queue\n"
                "| ID | Status | Work item | Why it matters | Next action | Clears when | Verified at (UTC) | Roadmap / PR association |\n"
                "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
                "| release | active | Review release | Handoff | Review PR | Checks pass | 2026-12-18T10:00Z | stage=1; pr=318 |\n",
                encoding="utf-8")
            with patch.object(dashboard, "canonical_roadmap",
                              return_value=(roadmap, "Fetched origin/main at " + "1" * 40)):
                snapshot = self._build_snapshot(root)

        first = snapshot["roadmap"]["stages"][0]
        self.assertEqual(snapshot["sessions"]["items"][0]["session_status"], "working")
        self.assertEqual(first["owner_work"][0]["current_work"], "Serve guest requests")
        self.assertEqual(first["manager_queue"][0]["pr_numbers"], [318])
        self.assertEqual(snapshot["manager_queue"]["items"][0]["stage_id"], "1")
        self.assertNotIn("Active goal", str(snapshot))

    def test_conflicting_queue_stage_associations_remain_visible_and_unassigned(self):
        roadmap = """## Current sequence
| Stage | Purpose | Next outcome | Scope and dependencies | Status |
| --- | --- | --- | --- | --- |
| 1. First | Purpose | none | Scope | Active: evidence. |
| 2. Second | Purpose | none | Scope | Pending: later. |
"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._dashboard_fixture(root)
            (root / "manager-queue.md").write_text(
                "## Manager queue\n"
                "| ID | Status | Work item | Why it matters | Next action | Clears when | Verified at (UTC) | Roadmap / PR association |\n"
                "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
                "| one | active | Work one | Reason | Next | Clear | 2026-12-18T10:00Z | stage=1; pr=318 |\n"
                "| two | queued | Work two | Reason | Next | Clear | 2026-12-18T10:00Z | stage=2; pr=318 |\n",
                encoding="utf-8")
            with patch.object(dashboard, "canonical_roadmap",
                              return_value=(roadmap, "Fetched origin/main at " + "2" * 40)):
                snapshot = self._build_snapshot(root)

        self.assertEqual(len(snapshot["manager_queue"]["items"]), 2)
        self.assertEqual(len(snapshot["roadmap"]["unassigned_queue"]), 2)
        self.assertTrue(all(item["stage_id"] is None for item in snapshot["manager_queue"]["items"]))
        self.assertEqual(sum(warning["code"] == "queue_pr_stage_conflict"
                             for warning in snapshot["manager_queue"]["warnings"]), 2)

    def test_invalid_explicit_queue_stage_stays_visible_and_unassigned(self):
        roadmap = """## Current sequence
| Stage | Purpose | Next outcome | Scope and dependencies | Status |
| --- | --- | --- | --- | --- |
| 1. First | Purpose | none | Scope | Active: evidence. |
"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._dashboard_fixture(root)
            (root / "manager-queue.md").write_text(
                "## Manager queue\n"
                "| ID | Status | Work item | Why it matters | Next action | Clears when | Verified at (UTC) | Roadmap / PR association |\n"
                "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
                "| invalid | active | Keep visible | Do not guess | Reconcile | Correct stage | 2026-12-18T10:00Z | stage=9; pr=318 |\n",
                encoding="utf-8")
            with patch.object(dashboard, "canonical_roadmap",
                              return_value=(roadmap, "Fetched origin/main at " + "3" * 40)):
                snapshot = self._build_snapshot(root)

        self.assertEqual(len(snapshot["manager_queue"]["items"]), 1)
        self.assertEqual(snapshot["manager_queue"]["unassigned"][0]["work_item"], "Keep visible")
        self.assertEqual(snapshot["manager_queue"]["items"][0]["association_state"], "invalid")
        self.assertTrue(any(warning["code"] == "invalid_queue_association"
                            for warning in snapshot["manager_queue"]["warnings"]))

    def test_malformed_checkpoint_is_unknown_and_warned(self):
        roadmap = "## Current sequence\n| Stage | Purpose | Next outcome | Scope and dependencies | Status |\n| --- | --- | --- | --- | --- |\n| 1. First | Purpose | none | Scope | Active: evidence. |\n"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._dashboard_fixture(root)
            (root / "sessions" / "2.md").write_text(
                self._checkpoint(**{"Session status": "active"}), encoding="utf-8")
            with patch.object(dashboard, "canonical_roadmap",
                              return_value=(roadmap, "Fetched origin/main at " + "4" * 40)):
                snapshot = self._build_snapshot(root)

        self.assertEqual(snapshot["sessions"]["items"][0]["session_status"], "unknown")
        self.assertTrue(any(warning["code"] == "owner_card_malformed"
                            for warning in snapshot["sessions"]["warnings"]))


if __name__ == "__main__":
    unittest.main()
