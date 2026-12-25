"""Lifecycle control contracts that do not require starting local services."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from world.mcp.lifecycle import ApplicationLifecycle, LifecycleError


class ApplicationLifecycleLockTests(SimpleTestCase):
    def test_windows_style_file_lock_can_be_acquired_and_released(self):
        with TemporaryDirectory() as directory:
            lifecycle = ApplicationLifecycle.__new__(ApplicationLifecycle)
            lifecycle._lock_path = Path(directory) / "lifecycle.lock"

            with lifecycle._operation_lock():
                self.assertTrue(lifecycle._lock_path.exists())


class ApplicationLifecycleOwnershipTests(SimpleTestCase):
    def setUp(self):
        self.lifecycle = ApplicationLifecycle.__new__(ApplicationLifecycle)
        self.lifecycle.root = Path("Z:/owned/worktree")
        self.lifecycle.expected_database_name = "owned_database"

    def test_absent_saved_process_does_not_hide_new_unmanaged_service(self):
        process = SimpleNamespace(info={
            "pid": 4321,
            "cwd": str(self.lifecycle.root),
            "cmdline": ["python.exe", "manage.py", "runserver", "127.0.0.1:8000"],
        })
        with patch.object(self.lifecycle, "_process_tree_state", return_value="absent"):
            with patch("world.mcp.lifecycle.psutil.process_iter", return_value=[process]):
                with self.assertRaisesRegex(LifecycleError, "unmanaged_process_conflict"):
                    self.lifecycle._ensure_no_unmanaged_role("api", {
                        "api": {"role": "api", "pid": 1000, "members": []},
                    })

    def test_stop_refuses_a_changed_process_identity(self):
        with patch.object(self.lifecycle, "_process_tree_state", return_value="mismatch"):
            with self.assertRaisesRegex(LifecycleError, "process_ownership_conflict"):
                self.lifecycle._stop_process("api", {"pid": 1000})
