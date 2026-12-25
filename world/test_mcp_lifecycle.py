"""Lifecycle control contracts that do not require starting local services."""

from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase

from world.mcp.lifecycle import ApplicationLifecycle


class ApplicationLifecycleLockTests(SimpleTestCase):
    def test_windows_style_file_lock_can_be_acquired_and_released(self):
        with TemporaryDirectory() as directory:
            lifecycle = ApplicationLifecycle.__new__(ApplicationLifecycle)
            lifecycle._lock_path = Path(directory) / "lifecycle.lock"

            with lifecycle._operation_lock():
                self.assertTrue(lifecycle._lock_path.exists())

            with lifecycle._operation_lock():
                self.assertTrue(lifecycle._lock_path.exists())
