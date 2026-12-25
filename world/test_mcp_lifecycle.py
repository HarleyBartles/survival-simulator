"""Lifecycle control contracts that do not require starting local services."""

from pathlib import Path
import subprocess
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

    def test_foreign_process_listening_on_configured_api_port_is_unmanaged(self):
        listener = SimpleNamespace(
            laddr=SimpleNamespace(port=50989),
            status="LISTEN",
            pid=4321,
        )
        with patch.object(self.lifecycle, "_process_tree_state", return_value="absent"), \
             patch.object(self.lifecycle, "_read_environment", return_value={
                 "DB_NAME": "owned_database",
                 "DJANGO_PORT": "50989",
             }), \
             patch("world.mcp.lifecycle.psutil.process_iter", return_value=[]), \
             patch("world.mcp.lifecycle.psutil.net_connections", return_value=[listener]):
            with self.assertRaisesRegex(LifecycleError, "unmanaged_process_conflict"):
                self.lifecycle._ensure_no_unmanaged_role("api", {
                    "api": {"role": "api", "pid": 1000, "members": []},
                })

    def test_dispatcher_with_case_variant_worktree_path_is_unmanaged(self):
        process = SimpleNamespace(info={
            "pid": 4321,
            "cwd": "z:\\OWNED\\WORKTREE",
            "cmdline": ["python.exe", "manage.py", "run_runtime_worker"],
        })
        normalize_windows_path = lambda path: str(path).replace("\\", "/").casefold()
        with patch.object(self.lifecycle, "_process_tree_state", return_value="absent"), \
             patch.object(self.lifecycle, "_read_environment", return_value={
                 "DB_NAME": "owned_database",
                 "DJANGO_PORT": "50989",
             }), \
             patch("world.mcp.lifecycle.psutil.process_iter", return_value=[process]), \
             patch("world.mcp.lifecycle.os.path.normcase", side_effect=normalize_windows_path):
            with self.assertRaisesRegex(LifecycleError, "unmanaged_process_conflict"):
                self.lifecycle._ensure_no_unmanaged_role("dispatcher", {
                    "dispatcher": {"role": "dispatcher", "pid": 1000, "members": []},
                })

    def test_api_status_reports_stale_schema_before_blocked_identity_route(self):
        response = SimpleNamespace(
            status_code=503,
            json=lambda: {
                "status": "unavailable",
                "schema": "migrations_pending",
                "pending_migrations": ["world.0001_initial"],
            },
        )
        client_type = patch("world.mcp.lifecycle.httpx.Client")
        with client_type as client_class:
            client_class.return_value.__enter__.return_value.get.return_value = response
            with patch.object(self.lifecycle, "_read_environment", return_value={
                "DB_NAME": "owned_database",
                "DJANGO_PORT": "50989",
            }):
                status = self.lifecycle._api_status()

        self.assertEqual(status["schema"], "migrations_pending")
        self.assertEqual(status["error"], "schema_migrations_pending")
        self.assertFalse(status["ready"])
        self.assertEqual(status["state"], "running")
        client_class.return_value.__enter__.return_value.get.assert_called_once_with(
            "http://127.0.0.1:50989/api/health/"
        )


class ApplicationLifecycleControlTests(SimpleTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.lifecycle = ApplicationLifecycle.__new__(ApplicationLifecycle)
        self.lifecycle.root = Path(directory.name).resolve()
        self.lifecycle.expected_database_name = "owned_database"
        self.lifecycle._lock_path = self.lifecycle.root / ".local" / "lifecycle.lock"

    def _patch_environment(self):
        return patch.object(self.lifecycle, "_read_environment", return_value={
            "DB_NAME": "owned_database",
            "DJANGO_PORT": "50989",
            "COMPOSE_PROJECT_NAME": "owned-compose-project",
        })

    def test_start_is_idempotent_for_ready_managed_services(self):
        expected = {"worktree_root": str(self.lifecycle.root), "ready": True}
        processes = {
            "api": {"role": "api", "pid": 1000, "members": [{"pid": 1000}]},
            "dispatcher": {"role": "dispatcher", "pid": 1001, "members": [{"pid": 1001}]},
        }
        with self._patch_environment(), \
             patch("world.mcp.lifecycle.worktree_database_name", return_value="owned_database"), \
             patch.object(self.lifecycle, "_read_processes", return_value=processes), \
             patch.object(self.lifecycle, "_ensure_no_unmanaged_role"), \
             patch.object(self.lifecycle, "_process_tree_state", return_value="running"), \
             patch.object(self.lifecycle, "status", return_value=expected), \
             patch("world.mcp.lifecycle.setup_worktree") as setup:
            result = self.lifecycle.start()

        self.assertEqual(result, expected)
        setup.assert_not_called()

    def test_partial_process_tree_returns_recovery_without_restarting_services(self):
        expected = {"worktree_root": str(self.lifecycle.root), "ready": False}
        processes = {"api": {"role": "api", "pid": 1000, "members": []}}
        with self._patch_environment(), \
             patch("world.mcp.lifecycle.worktree_database_name", return_value="owned_database"), \
             patch.object(self.lifecycle, "_read_processes", return_value=processes), \
             patch.object(self.lifecycle, "_ensure_no_unmanaged_role"), \
             patch.object(self.lifecycle, "_matching_process", return_value=False), \
             patch.object(self.lifecycle, "_process_tree_state", return_value="partial"), \
             patch.object(self.lifecycle, "status", return_value=expected), \
             patch("world.mcp.lifecycle.setup_worktree") as setup:
            result = self.lifecycle.start()

        self.assertEqual(result["start_error"], "managed_process_tree_partial")
        self.assertEqual(result["recovery"], "stop_app_then_start_app")
        setup.assert_not_called()

    def test_stop_uses_only_compose_stop_db_and_preserves_the_database_volume(self):
        manifest = {
            "DB_NAME": "owned_database",
            "DJANGO_PORT": "50989",
            "COMPOSE_PROJECT_NAME": "owned-compose-project",
        }
        expected = {"worktree_root": str(self.lifecycle.root), "ready": False}
        with patch.object(self.lifecycle, "_read_environment", return_value=manifest), \
             patch.object(self.lifecycle, "_read_processes", return_value={}), \
             patch.object(self.lifecycle, "_ensure_no_unmanaged_role"), \
             patch.object(self.lifecycle, "status", return_value=expected), \
             patch("world.mcp.lifecycle.subprocess.run", return_value=subprocess.CompletedProcess(
                 args=[], returncode=0, stdout="", stderr=""
             )) as run:
            result = self.lifecycle.stop()

        command = run.call_args.args[0]
        self.assertEqual(result, expected)
        self.assertEqual(command[:4], ["docker", "compose", "--project-name", "owned-compose-project"])
        self.assertEqual(command[-2:], ["stop", "db"])
        self.assertNotIn("down", command)
        self.assertNotIn("-v", command)
