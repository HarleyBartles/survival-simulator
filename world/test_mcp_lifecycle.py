"""Lifecycle control contracts that do not require starting local services."""

from pathlib import Path
import json
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import nullcontext

from django.test import SimpleTestCase

from world.mcp.lifecycle import ApplicationLifecycle, LifecycleError


class ApplicationLifecycleLockTests(SimpleTestCase):
    def test_windows_style_file_lock_can_be_acquired_and_released(self):
        with TemporaryDirectory() as directory:
            lifecycle = ApplicationLifecycle.__new__(ApplicationLifecycle)
            lifecycle._lock_path = Path(directory) / "lifecycle.lock"

            with lifecycle._operation_lock():
                self.assertTrue(lifecycle._lock_path.exists())


class ApplicationLifecyclePrimaryCheckoutTests(SimpleTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.lifecycle = ApplicationLifecycle.__new__(ApplicationLifecycle)
        self.lifecycle.root = Path("Z:/survival-simulator")
        self.lifecycle.expected_database_name = "survival_simulator_local"
        self.lifecycle.api_base_url = "http://127.0.0.1:8011"
        self.lifecycle._primary_checkout = True
        self.lifecycle._primary_django_port = 8011
        self.lifecycle._lock_path = Path(directory.name) / "lifecycle.lock"

    def test_primary_checkout_constructor_uses_root_environment_without_derived_worktree_identity(self):
        with patch("world.mcp.lifecycle.is_primary_checkout_root", return_value=True), \
             patch("world.mcp.lifecycle.verified_primary_checkout_environment", return_value={
                 "DB_NAME": "survival_simulator_local",
                 "DB_PORT": "33337",
                 "DJANGO_PORT": "8011",
                 "COMPOSE_PROJECT_NAME": "survival-simulator",
             }) as verify, \
             patch("world.mcp.lifecycle.worktree_database_name",
                   side_effect=AssertionError("root target must not use a generated identity")):
            lifecycle = ApplicationLifecycle(
                Path("Z:/survival-simulator"), "survival_simulator_local",
                "http://127.0.0.1:8011",
            )

        self.assertTrue(lifecycle._primary_checkout)
        self.assertEqual(lifecycle._primary_django_port, 8011)
        verify.assert_called_once_with(
            Path("Z:/survival-simulator").resolve(),
            expected_database_name="survival_simulator_local", django_port=8011,
        )

    def test_primary_checkout_container_mismatch_is_reported_before_database_state(self):
        values = {
            "DB_NAME": "survival_simulator_local", "DB_PORT": "33337",
            "DJANGO_PORT": "8011", "COMPOSE_PROJECT_NAME": "survival-simulator",
        }
        for field, wrong in (
            ("com.docker.compose.project", "another-project"),
            ("com.docker.compose.service", "web"),
            ("com.docker.compose.project.config_files", "Z:\\other\\compose.yaml"),
            ("com.docker.compose.project.working_dir", "Z:\\other"),
        ):
            with self.subTest(field=field):
                labels = {
                    "com.docker.compose.project": "survival-simulator",
                    "com.docker.compose.service": "db",
                    "com.docker.compose.project.config_files": "Z:\\survival-simulator\\compose.yaml",
                    "com.docker.compose.project.working_dir": "Z:\\survival-simulator",
                }
                labels[field] = wrong
                inspection = SimpleNamespace(
                    returncode=0,
                    stdout=f'{json.dumps(labels)}|{{"3306/tcp": [{{"HostIp": "127.0.0.1", "HostPort": "33337"}}]}}',
                )
                with patch.object(self.lifecycle, "_compose", return_value=subprocess.CompletedProcess(
                        args=[], returncode=0, stdout="container-id\n", stderr="")), \
                     patch("world.mcp.lifecycle.subprocess.run", return_value=inspection) as run:
                    status = self.lifecycle._database_status(values)

                self.assertEqual(status, {
                    "state": "identity_mismatch", "error": "compose_container_identity_mismatch",
                })
                run.assert_called_once()

        correct_labels = {
            "com.docker.compose.project": "survival-simulator",
            "com.docker.compose.service": "db",
            "com.docker.compose.project.config_files": "Z:\\survival-simulator\\compose.yaml",
            "com.docker.compose.project.working_dir": "Z:\\survival-simulator",
        }
        wrong_port = SimpleNamespace(
            returncode=0,
            stdout=f'{json.dumps(correct_labels)}|'
                   f'{json.dumps({"3306/tcp": [{"HostIp": "127.0.0.1", "HostPort": "33336"}]})}',
        )
        with patch.object(self.lifecycle, "_compose", return_value=subprocess.CompletedProcess(
                args=[], returncode=0, stdout="container-id\n", stderr="")), \
             patch("world.mcp.lifecycle.subprocess.run", return_value=wrong_port):
            status = self.lifecycle._database_status(values)
        self.assertEqual(status["state"], "identity_mismatch")

    def test_root_database_identity_requires_select_database_to_match(self):
        result = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="other_database\n", stderr="",
        )
        with patch("world.mcp.lifecycle.worktree_python_environment", return_value={}), \
             patch("world.mcp.lifecycle.subprocess.run", return_value=result) as run:
            with self.assertRaisesRegex(LifecycleError, "root .env connection does not match"):
                self.lifecycle._verify_primary_database_connection()

        command = run.call_args.args[0]
        self.assertIn("SELECT DATABASE()", command[-1])

    def test_root_api_claim_rejects_database_override_without_exposing_secret(self):
        private_override = "never-print-this-password"
        process = SimpleNamespace(
            pid=1000,
            info={"cwd": str(self.lifecycle.root), "cmdline": [
                "Z:/survival-simulator/.venv/Scripts/python.exe", "manage.py", "runserver",
                "127.0.0.1:8011",
            ]},
            parents=lambda: [],
            children=lambda recursive=True: [],
            oneshot=nullcontext,
            environ=lambda: {"DB_PASSWORD": private_override},
            create_time=lambda: 100.0,
            exe=lambda: "Z:/survival-simulator/.venv/Scripts/python.exe",
            cwd=lambda: str(self.lifecycle.root),
            cmdline=lambda: [
                "Z:/survival-simulator/.venv/Scripts/python.exe", "manage.py", "runserver",
                "127.0.0.1:8011",
            ],
        )
        with patch.object(self.lifecycle, "_expected_command", return_value=[
                 "Z:/survival-simulator/.venv/Scripts/python.exe", "manage.py", "runserver",
                 "127.0.0.1:8011", "--noreload",
             ]), \
             patch("world.mcp.lifecycle.psutil.process_iter", return_value=[process]), \
             patch("world.mcp.lifecycle.primary_database_process_overrides_match",
                   return_value=False):
            with self.assertRaisesRegex(LifecycleError, "conflicting database overrides") as raised:
                self.lifecycle._claim_primary_api_process({"DJANGO_PORT": "8011"})

        self.assertNotIn(private_override, str(raised.exception))

    def test_root_api_claim_records_exact_legacy_listener_process_identity(self):
        command = [
            "Z:/survival-simulator/.venv/Scripts/python.exe", "manage.py", "runserver",
            "127.0.0.1:8011",
        ]
        process = SimpleNamespace(
            pid=1000,
            info={"cwd": str(self.lifecycle.root), "cmdline": command},
            parents=lambda: [],
            children=lambda recursive=True: [],
            oneshot=nullcontext,
            environ=lambda: {},
            create_time=lambda: 100.0,
            exe=lambda: command[0],
            cwd=lambda: str(self.lifecycle.root),
            cmdline=lambda: command,
        )
        listener = SimpleNamespace(
            pid=1000, laddr=SimpleNamespace(ip="127.0.0.1", port=8011),
            status="LISTEN",
        )
        with patch.object(self.lifecycle, "_expected_command", return_value=[*command, "--noreload"]), \
             patch.object(self.lifecycle, "_process_tree_state", return_value="running"), \
             patch("world.mcp.lifecycle.psutil.process_iter", return_value=[process]), \
             patch("world.mcp.lifecycle.psutil.net_connections", return_value=[listener]), \
             patch("world.mcp.lifecycle.primary_database_process_overrides_match",
                   return_value=True):
            identity = self.lifecycle._claim_primary_api_process({"DJANGO_PORT": "8011"})

        self.assertEqual(identity["pid"], 1000)
        self.assertEqual(identity["members"][0]["command_line"], command)
        self.assertEqual(identity["members"][0]["create_time"], 100.0)

    def test_root_api_claim_rejects_matching_descendant_from_another_interpreter(self):
        command = [
            "Z:/survival-simulator/.venv/Scripts/python.exe", "manage.py", "runserver",
            "127.0.0.1:8011",
        ]
        leader = SimpleNamespace(
            pid=1000,
            info={"cwd": str(self.lifecycle.root), "cmdline": command},
            parents=lambda: [],
            children=lambda recursive=True: [child],
            oneshot=nullcontext,
            environ=lambda: {},
            create_time=lambda: 100.0,
            exe=lambda: command[0],
            cwd=lambda: str(self.lifecycle.root),
            cmdline=lambda: command,
        )
        child = SimpleNamespace(
            pid=1001,
            name=lambda: "python.exe",
            oneshot=nullcontext,
            cwd=lambda: str(self.lifecycle.root),
            cmdline=lambda: ["C:/Unrelated/python.exe", *command[1:]],
            exe=lambda: "C:/Unrelated/python.exe",
        )
        with patch.object(self.lifecycle, "_expected_command", return_value=[*command, "--noreload"]), \
             patch("world.mcp.lifecycle.psutil.process_iter", return_value=[leader]), \
             patch("world.mcp.lifecycle.primary_database_process_overrides_match", return_value=True):
            with self.assertRaisesRegex(LifecycleError, "uses another interpreter"):
                self.lifecycle._claim_primary_api_process({"DJANGO_PORT": "8011"})

    def test_root_api_claim_accepts_exact_base_interpreter_for_autoreloader_descendant(self):
        base_executable = "C:/Python312/python.exe"
        command = [
            "Z:/survival-simulator/.venv/Scripts/python.exe", "manage.py", "runserver",
            "127.0.0.1:8011",
        ]
        leader = SimpleNamespace(
            pid=1000, info={"cwd": str(self.lifecycle.root), "cmdline": command},
            parents=lambda: [], children=lambda recursive=True: [child],
            oneshot=nullcontext, environ=lambda: {}, create_time=lambda: 100.0,
            exe=lambda: command[0], cwd=lambda: str(self.lifecycle.root), cmdline=lambda: command,
        )
        child = SimpleNamespace(
            pid=1001, name=lambda: "python.exe", oneshot=nullcontext,
            cwd=lambda: str(self.lifecycle.root),
            cmdline=lambda: [base_executable, *command[1:]],
            exe=lambda: base_executable, environ=lambda: {},
            create_time=lambda: 101.0,
        )
        listener = SimpleNamespace(
            pid=1001, laddr=SimpleNamespace(ip="127.0.0.1", port=8011), status="LISTEN",
        )
        with patch.object(self.lifecycle, "_expected_command", return_value=[*command, "--noreload"]), \
             patch.object(self.lifecycle, "_process_tree_state", return_value="running"), \
             patch.object(self.lifecycle, "_verified_primary_base_executable",
                          return_value=base_executable), \
             patch("world.mcp.lifecycle.psutil.process_iter", return_value=[leader]), \
             patch("world.mcp.lifecycle.psutil.net_connections", return_value=[listener]), \
             patch("world.mcp.lifecycle.primary_database_process_overrides_match", return_value=True):
            identity = self.lifecycle._claim_primary_api_process({"DJANGO_PORT": "8011"})

        self.assertEqual([member["pid"] for member in identity["members"]], [1000, 1001])

    def test_primary_dispatcher_process_identity_accepts_venv_base_interpreter_child(self):
        with patch.object(self.lifecycle, "_verified_primary_base_executable",
                          return_value="C:/Python312/python.exe"):
            self.assertTrue(self.lifecycle._process_executable_matches(
                "C:/Python312/python.exe", "Z:/survival-simulator/.venv/Scripts/python.exe",
                role="dispatcher", leader=False,
            ))
        self.assertFalse(self.lifecycle._process_executable_matches(
            "C:/Unrelated/python.exe", "Z:/survival-simulator/.venv/Scripts/python.exe",
            role="dispatcher", leader=False,
        ))

    def test_verified_primary_base_interpreter_requires_matching_venv_runtime(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            venv = root / ".venv"
            venv.mkdir()
            (venv / "pyvenv.cfg").write_text(
                "executable = C:/Python312/python.exe\n", encoding="utf-8",
            )
            self.lifecycle.root = root
            expected = str(venv / "Scripts" / "python.exe")
            with patch("world.mcp.lifecycle.sys.executable", expected), \
                 patch("world.mcp.lifecycle.sys._base_executable", "C:/Python312/python.exe"):
                self.assertEqual(
                    self.lifecycle._verified_primary_base_executable(expected),
                    "C:/Python312/python.exe",
                )
                self.assertIsNone(self.lifecycle._verified_primary_base_executable(
                    str(venv / "Other" / "python.exe"),
                ))
            with patch("world.mcp.lifecycle.sys.executable", expected), \
                 patch("world.mcp.lifecycle.sys._base_executable", "C:/Different/python.exe"):
                self.assertIsNone(self.lifecycle._verified_primary_base_executable(expected))

    def test_root_start_stops_stale_api_before_migrating_and_launching_services(self):
        legacy_api = {
            "role": "api", "pid": 1000,
            "command_line": ["Z:/survival-simulator/.venv/Scripts/python.exe",
                             "manage.py", "runserver", "127.0.0.1:8011"],
            "members": [{"pid": 1000}],
        }
        registry = {"api": legacy_api}
        events = []
        statuses = iter((
            {"worktree_root": str(self.lifecycle.root), "database": {"state": "running"},
             "api": {"state": "running", "ready": False,
                     "schema": "migrations_pending"},
             "dispatcher": {"state": "stopped"}, "ready": False},
            {"worktree_root": str(self.lifecycle.root), "database": {"state": "running"},
             "api": {"state": "running", "ready": True, "schema": "current"},
             "dispatcher": {"state": "running"}, "ready": True},
        ))

        def read_processes():
            return dict(registry)

        def write_processes(processes):
            registry.clear()
            registry.update(processes)

        def launch(role, command):
            events.append(f"launch:{role}")
            registry[role] = {
                "role": role, "pid": 1000 if role == "api" else 1001,
                "command_line": command, "members": [{"pid": 1000 if role == "api" else 1001}],
            }

        values = {
            "DB_NAME": "survival_simulator_local", "DB_PORT": "33337",
            "DJANGO_PORT": "8011", "COMPOSE_PROJECT_NAME": "survival-simulator",
        }
        with patch.object(self.lifecycle, "_read_environment", return_value=values), \
             patch.object(self.lifecycle, "_read_processes", side_effect=read_processes), \
             patch.object(self.lifecycle, "_write_processes", side_effect=write_processes), \
             patch.object(self.lifecycle, "_database_status", return_value={"state": "running"}), \
             patch.object(self.lifecycle, "_ensure_no_unmanaged_role"), \
             patch.object(self.lifecycle, "_process_tree_state",
                          side_effect=lambda _role, identity: "running" if identity else "absent"), \
             patch.object(self.lifecycle, "_stop_process",
                          side_effect=lambda role, _identity: events.append(f"stop:{role}")), \
             patch.object(self.lifecycle, "_setup_primary_checkout",
                          side_effect=lambda _values: events.append("migrate")), \
             patch.object(self.lifecycle, "_launch_process", side_effect=launch), \
             patch.object(self.lifecycle, "_wait_for_api"), \
             patch.object(self.lifecycle, "_process_status",
                          return_value={"state": "running", "pid": 1001}), \
             patch.object(self.lifecycle, "status", side_effect=lambda: next(statuses)), \
             patch("world.mcp.lifecycle.time.sleep"):
            result = self.lifecycle.start()

        self.assertTrue(result["ready"])
        self.assertEqual(events, ["stop:api", "migrate", "launch:api", "launch:dispatcher"])


class ApplicationLifecycleOwnershipTests(SimpleTestCase):
    def setUp(self):
        self.lifecycle = ApplicationLifecycle.__new__(ApplicationLifecycle)
        self.lifecycle.root = Path("Z:/owned/worktree")
        self.lifecycle.expected_database_name = "owned_database"
        self.lifecycle._primary_checkout = False
        self.lifecycle._primary_django_port = None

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
        self.lifecycle._primary_checkout = False
        self.lifecycle._primary_django_port = None
        self.lifecycle._lock_path = self.lifecycle.root / ".local" / "lifecycle.lock"

    def _patch_environment(self):
        return patch.object(self.lifecycle, "_read_environment", return_value={
            "DB_NAME": "owned_database",
            "DJANGO_PORT": "50989",
            "COMPOSE_PROJECT_NAME": "owned-compose-project",
        })

    def test_api_and_dispatcher_receive_child_only_provider_environment_without_identity_changes(self):
        class FakeChild:
            pid = 3210

            def terminate(self):
                raise AssertionError("matching child must remain alive")

        class FakeProcess:
            pid = 3210

            def children(self, recursive=True):
                return []

            def oneshot(self):
                return nullcontext()

            def create_time(self):
                return 100.0

            def exe(self):
                return "python.exe"

            def cwd(self):
                return str(self_root)

            def cmdline(self):
                return current_command

        self_root = self.lifecycle.root
        values = {"DB_NAME": "owned_database", "DJANGO_PORT": "50989"}
        for role, command in (
            ("api", ["python.exe", "manage.py", "runserver", "127.0.0.1:50989"]),
            ("dispatcher", ["python.exe", "manage.py", "run_runtime_worker"]),
        ):
            with self.subTest(role=role):
                current_command = command
                launched = {}
                registry = {}

                def popen(actual_command, **kwargs):
                    launched["command"] = actual_command
                    launched.update(kwargs)
                    return FakeChild()

                with patch.object(self.lifecycle, "_read_environment", return_value=values), \
                     patch.object(self.lifecycle, "_read_processes", return_value=registry), \
                     patch.object(self.lifecycle, "_write_processes", side_effect=registry.update), \
                     patch("world.mcp.lifecycle.worktree_python_environment", return_value={
                         "JEV_ROUTE": "openrouter", "OPENROUTER_API_KEY": "child-only-probe",
                     }) as environment, \
                     patch("world.mcp.lifecycle.subprocess.Popen", side_effect=popen), \
                     patch("world.mcp.lifecycle.psutil.Process", return_value=FakeProcess()), \
                     patch("world.mcp.lifecycle.time.sleep"):
                    self.lifecycle._launch_process(role, command)

                environment.assert_called_once_with(
                    self.lifecycle.root, include_openrouter_fallback=True,
                )
                self.assertEqual(launched["env"]["OPENROUTER_API_KEY"], "child-only-probe")
                self.assertEqual(launched["command"], command)
                self.assertNotIn("child-only-probe", str(launched["command"]))
                self.assertNotIn("child-only-probe", str(registry))
                self.assertEqual(registry[role]["command_line"], command)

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
