import tempfile
import unittest
import threading
import subprocess
from http.server import ThreadingHTTPServer
from urllib.request import urlopen
from unittest.mock import patch
import tools.roadmap_dashboard as dashboard
from pathlib import Path
from tools.roadmap_dashboard import percentage, roadmap_records, session_cards


class RoadmapDashboardTests(unittest.TestCase):
    def test_status_comes_from_roadmap_not_unrelated_old_plan_number(self):
        roadmap = """## Current sequence
| Stage | Scope | Status |
| --- | --- | --- |
| 1. Restaurant | Study tables. | Active: paused study. |
| 2. Staff | Complete accommodation. | Pending: coordinated work. |
"""
        rows = roadmap_records(roadmap)
        self.assertEqual([(row["stage_id"], row["status"]) for row in rows],
                         [("1", "active"), ("2", "pending")])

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

    def test_http_refresh_reads_shared_register_and_canonical_status(self):
        roadmap = """## Current sequence
| Stage | Scope | Status |
| --- | --- | --- |
| 1. Seating | Seating scope. | Paused: owner handoff. |
"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "sessions").mkdir()
            (root / "current-sessions.txt").write_text(
                "Session 3 | other-worktree.md\n", encoding="utf-8")
            card = root / "sessions" / "other-worktree.md"
            card.write_text("checkpoint one", encoding="utf-8")
            register = root / "work-slices.md"
            register.write_text(
                "## Work slice register\n"
                "| Slice ID | Stage | Sub-slice | Slice status | Current goal | Goal status | Assigned session | Owner card | Evidence | Blocker / clears when | Verified at (UTC) |\n"
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                "| test-slice | 1 | Seating | active | checkpoint one | active | Session 3 | other-worktree.md | checked | | 2026-12-16T12:00Z |\n",
                encoding="utf-8")
            with patch.object(dashboard, "COORDINATION", root), \
                    patch.object(dashboard, "canonical_roadmap", return_value=(roadmap, "main revision")):
                server = ThreadingHTTPServer(("127.0.0.1", 0), dashboard.DashboardHandler)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    url = f"http://127.0.0.1:{server.server_port}/"
                    with urlopen(url) as response:
                        first = response.read().decode("utf-8")
                    self.assertIn("checkpoint one", first)
                    self.assertIn("main revision", first)
                    self.assertIn("1 active", first)
                    register.write_text(register.read_text(encoding="utf-8").replace(
                        "checkpoint one", "checkpoint two"), encoding="utf-8")
                    with urlopen(url) as response:
                        second = response.read().decode("utf-8")
                    self.assertIn("checkpoint two", second)
                    self.assertNotIn("checkpoint one", second)
                    card.unlink()
                    (root / "sessions").rmdir()
                    with urlopen(url) as response:
                        missing = response.read().decode("utf-8")
                    self.assertIn("Session roster unavailable", missing)
                finally:
                    server.shutdown()
                    thread.join()
                    server.server_close()

    def test_incomplete_checklist_never_rounds_up_to_complete(self):
        self.assertEqual(percentage(284, 285), 99)
        self.assertEqual(percentage(285, 285), 100)

    def test_manager_queue_separates_next_action_from_clearing_condition(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "manager-queue.md").write_text(
                "## Manager queue\n"
                "| ID | Status | Work item | Why it matters | Next action | Clears when | Verified at (UTC) |\n"
                "| --- | --- | --- | --- | --- | --- | --- |\n"
                "| ci | active | Set test workers | Saves CI time | Update required workflow | Required check passes | 2026-12-16T11:30Z |\n",
                encoding="utf-8",
            )

            rows, _, errors = dashboard.manager_queue(root)

            self.assertEqual(errors, [])
            self.assertEqual(rows[0]["next action"], "Update required workflow")
            self.assertEqual(rows[0]["clears when"], "Required check passes")
            card = dashboard.manager_queue_card(rows, "queue", errors)
            self.assertIn("<strong>Next:</strong> Update required workflow", card)
            self.assertIn("<strong>Clears when:</strong> Required check passes", card)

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


if __name__ == "__main__":
    unittest.main()
