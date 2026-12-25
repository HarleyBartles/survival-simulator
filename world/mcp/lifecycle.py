"""Fail-closed lifecycle control for the MCP's one configured worktree."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import psutil

from tools.worktree_environment import (
    WorktreeEnvironmentError,
    setup_worktree,
    verified_worktree_environment,
    worktree_database_name,
    worktree_python_environment,
)


PROCESS_ROLES = ("api", "dispatcher")
PROCESS_FILE = Path(".local") / "survival-mcp-processes.json"


class LifecycleError(RuntimeError):
    """Raised when a lifecycle operation cannot safely control its target."""


class ApplicationLifecycle:
    def __init__(self, worktree_root: Path, expected_database_name: str,
                 api_base_url: str | None = None):
        self.root = worktree_root.resolve()
        self.expected_database_name = expected_database_name
        self.api_base_url = api_base_url
        if not expected_database_name or len(expected_database_name) > 128:
            raise LifecycleError("invalid_configuration: expected database name is required")
        try:
            derived_database = worktree_database_name(self.root)
        except WorktreeEnvironmentError as error:
            raise LifecycleError(f"worktree_identity_invalid: {error}") from error
        if derived_database != expected_database_name:
            raise LifecycleError("worktree_identity_mismatch: configured database does not belong to this worktree")
        self._lock_path = self.root / ".local" / "survival-mcp-lifecycle.lock"

    def status(self) -> dict[str, Any]:
        manifest = self._read_environment(required=False)
        if manifest is None:
            return {
                "worktree_root": str(self.root),
                "database": {"state": "unconfigured"},
                "api": {"state": "stopped", "ready": False},
                "dispatcher": {"state": "stopped"},
                "schema": "unavailable",
                "ready": False,
            }

        db = self._database_status(manifest)
        processes = self._read_processes()
        api_process = self._process_status("api", processes)
        dispatcher = self._process_status("dispatcher", processes)
        api = self._api_status()
        if api.get("state") == "running" and api_process["state"] != "running":
            api["state"] = "unmanaged"
        api["process"] = api_process
        return {
            "worktree_root": str(self.root),
            "database": db,
            "api": api,
            "dispatcher": dispatcher,
            "schema": api.get("schema", "unavailable"),
            "ready": db.get("state") == "running" and api.get("state") == "running"
            and api.get("ready") is True
            and dispatcher.get("state") == "running",
        }

    def start(self) -> dict[str, Any]:
        with self._operation_lock():
            if worktree_database_name(self.root) != self.expected_database_name:
                raise LifecycleError("worktree_identity_mismatch: configured database does not belong to this worktree")
            values = self._read_environment(required=True)
            processes = self._read_processes()
            self._ensure_no_unmanaged_role("api", processes)
            self._ensure_no_unmanaged_role("dispatcher", processes)

            live_api = self._matching_process("api", processes.get("api"))
            live_dispatcher = self._matching_process("dispatcher", processes.get("dispatcher"))
            partial_roles = [
                role for role in PROCESS_ROLES
                if processes.get(role)
                and self._process_tree_state(role, processes[role]) == "partial"
            ]
            if partial_roles:
                return {
                    **self.status(),
                    "start_error": "managed_process_tree_partial",
                    "recovery": "stop_app_then_start_app",
                }
            if live_api or live_dispatcher:
                state = self.status()
                if state["ready"]:
                    return state
                if (
                    live_api and not live_dispatcher
                    and state.get("api", {}).get("ready") is True
                    and state.get("database", {}).get("state") == "running"
                ):
                    self._launch_process("dispatcher", self._expected_command("dispatcher", values))
                    time.sleep(0.15)
                    state = self.status()
                    if state["ready"]:
                        return state
                    return {**state, "start_error": "dispatcher_failed_to_start"}
                return {
                    **state,
                    "start_error": "managed_processes_not_ready",
                    "recovery": "stop_app_then_start_app",
                }

            try:
                setup_worktree(self.root, quiet=True)
            except (WorktreeEnvironmentError, OSError, subprocess.TimeoutExpired) as error:
                raise LifecycleError(f"worktree_setup_failed: {error}") from error
            values = self._read_environment(required=True)
            if values["DB_NAME"] != self.expected_database_name:
                raise LifecycleError("worktree_identity_mismatch: generated database does not match MCP configuration")

            processes = self._read_processes()
            if not self._matching_process("api", processes.get("api")):
                self._launch_process("api", self._expected_command("api", values))
            self._wait_for_api()

            processes = self._read_processes()
            if not self._matching_process("dispatcher", processes.get("dispatcher")):
                self._launch_process("dispatcher", self._expected_command("dispatcher", values))
            time.sleep(0.15)
            processes = self._read_processes()
            dispatcher_state = self._process_status("dispatcher", processes)
            if dispatcher_state["state"] != "running":
                return {**self.status(), "start_error": "dispatcher_failed_to_start"}
            state = self.status()
            if not state["ready"]:
                raise LifecycleError("startup_incomplete: application components did not reach ready state")
            return state

    def stop(self) -> dict[str, Any]:
        with self._operation_lock():
            manifest = self._read_environment(required=False)
            if manifest is None:
                return self.status()
            processes = self._read_processes()
            self._ensure_no_unmanaged_role("api", processes)
            self._ensure_no_unmanaged_role("dispatcher", processes)
            conflicts = [role for role in PROCESS_ROLES
                         if processes.get(role)
                         and self._process_tree_state(role, processes.get(role)) == "mismatch"]
            if conflicts:
                raise LifecycleError("process_ownership_conflict: refusing to signal " + ", ".join(conflicts))
            for role in ("dispatcher", "api"):
                identity = processes.get(role)
                if identity:
                    self._stop_process(role, identity)
                    processes.pop(role, None)
                    self._write_processes(processes)
            try:
                stopped = self._compose(manifest, "stop", "db")
            except (OSError, subprocess.TimeoutExpired) as error:
                raise LifecycleError("database_stop_failed: exact worktree database service could not be stopped") from error
            if stopped.returncode != 0:
                raise LifecycleError("database_stop_failed: exact worktree database service could not be stopped")
            return self.status()

    def _read_environment(self, *, required: bool) -> dict[str, str] | None:
        try:
            values = verified_worktree_environment(self.root)
        except WorktreeEnvironmentError as error:
            if not required and "environment is not ready" in str(error):
                return None
            raise LifecycleError(f"worktree_identity_invalid: {error}") from error
        if values["DB_NAME"] != self.expected_database_name:
            raise LifecycleError("worktree_identity_mismatch: configured database does not match marker")
        expected_url = f"http://127.0.0.1:{values['DJANGO_PORT']}"
        if self.api_base_url and self.api_base_url.rstrip("/") != expected_url:
            raise LifecycleError("worktree_identity_mismatch: configured API port does not match worktree marker")
        return values

    def _read_processes(self) -> dict[str, dict[str, Any]]:
        path = self.root / PROCESS_FILE
        if not path.exists():
            return {}
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise LifecycleError("process_registry_invalid: refusing process control") from error
        if (not isinstance(value, dict) or value.get("worktree_root") != str(self.root)
                or value.get("database_name") != self.expected_database_name
                or not isinstance(value.get("processes"), dict)):
            raise LifecycleError("process_registry_identity_mismatch: refusing process control")
        return value["processes"]

    def _write_processes(self, processes: dict[str, dict[str, Any]]) -> None:
        path = self.root / PROCESS_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        document = {
            "worktree_root": str(self.root),
            "database_name": self.expected_database_name,
            "processes": processes,
        }
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
        if os.name != "nt":
            temporary.chmod(0o600)
        os.replace(temporary, path)

    def _matching_process(self, role: str, identity: dict[str, Any] | None) -> bool:
        return self._process_tree_state(role, identity) == "running"

    def _process_tree_state(self, role: str, identity: dict[str, Any] | None) -> str:
        if not isinstance(identity, dict):
            return "mismatch"
        try:
            values = self._read_environment(required=True)
            if identity.get("role") != role or identity.get("command_line") != self._expected_command(role, values):
                return "mismatch"
            members = identity.get("members")
            if (not isinstance(members, list) or not members
                    or not isinstance(members[0], dict)
                    or members[0].get("pid") != identity.get("pid")):
                return "mismatch"
            expected_command = self._expected_command(role, values)
            states = []
            for index, member in enumerate(members):
                states.append(self._member_state(member, expected_command, leader=index == 0))
            if "mismatch" in states:
                return "mismatch"
            live_pids = {
                member["pid"] for member, state in zip(members, states)
                if state == "matching"
            }
            if states[0] == "matching":
                leader = psutil.Process(int(identity["pid"]))
                actual_pids = {process.pid for process in leader.children(recursive=True)} | {leader.pid}
                if actual_pids != live_pids:
                    return "mismatch"
            if not live_pids:
                return "absent"
            return "running" if all(state == "matching" for state in states) else "partial"
        except (psutil.Error, KeyError, TypeError, ValueError, OSError):
            return "mismatch"

    def _member_state(self, member: dict[str, Any], expected_command: list[str],
                      *, leader: bool) -> str:
        try:
            process = psutil.Process(int(member["pid"]))
            with process.oneshot():
                command_line = process.cmdline()
                command_valid = (command_line == expected_command if leader
                                 else command_line[1:] == expected_command[1:])
                matching = (
                    abs(process.create_time() - float(member["create_time"])) < 0.01
                    and os.path.normcase(process.exe()) == os.path.normcase(member["executable"])
                    and os.path.normcase(process.cwd()) == os.path.normcase(member["cwd"])
                    and command_valid
                )
                return "matching" if matching else "mismatch"
        except psutil.NoSuchProcess:
            return "absent"
        except (psutil.Error, KeyError, TypeError, ValueError, OSError, IndexError):
            return "mismatch"

    def _process_status(self, role: str, processes: dict[str, dict[str, Any]]) -> dict[str, Any]:
        identity = processes.get(role)
        if identity is None:
            return {"state": "stopped"}
        state = self._process_tree_state(role, identity)
        if state == "absent":
            return {"state": "stopped"}
        if state != "running":
            return {"state": "identity_mismatch", "pid": identity.get("pid")}
        return {"state": "running", "pid": identity["pid"]}

    def _launch_process(self, role: str, command: list[str]) -> None:
        values = self._read_environment(required=True)
        assert values is not None
        child_env = worktree_python_environment(
            self.root, include_openrouter_fallback=True
        )
        log_dir = self.root / ".local" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        with (log_dir / f"mcp-{role}.log").open("ab") as output:
            child = subprocess.Popen(
                command,
                cwd=self.root,
                env=child_env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                close_fds=True,
                creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0),
            )
        try:
            time.sleep(0.4)
            process = psutil.Process(child.pid)
            members = [process, *process.children(recursive=True)]
            member_identities = []
            for member in members:
                with member.oneshot():
                    member_identities.append({
                        "pid": member.pid,
                        "create_time": member.create_time(),
                        "executable": member.exe(),
                        "cwd": member.cwd(),
                        "command_line": member.cmdline(),
                    })
            identity = {
                "role": role,
                **member_identities[0],
                "members": member_identities,
            }
            if (os.path.normcase(identity["cwd"]) != os.path.normcase(str(self.root))
                    or identity["command_line"] != command):
                child.terminate()
                raise LifecycleError(f"process_identity_unexpected: {role} did not match its launch request")
        except (psutil.Error, OSError) as error:
            child.terminate()
            raise LifecycleError(f"process_identity_unavailable: {role}") from error
        processes = self._read_processes()
        processes[role] = identity
        self._write_processes(processes)

    def _ensure_no_unmanaged_role(self, role: str, processes: dict[str, dict[str, Any]]) -> None:
        identity = processes.get(role)
        state = self._process_tree_state(role, identity)
        owned_pids: set[int] = set()
        values = None
        if state in {"running", "partial"} and isinstance(identity, dict):
            values = self._read_environment(required=True)
            expected_command = self._expected_command(role, values)
            for index, member in enumerate(identity.get("members", [])):
                if self._member_state(member, expected_command, leader=index == 0) == "matching":
                    owned_pids.add(int(member["pid"]))
        expected_token = "runserver" if role == "api" else "run_runtime_worker"
        for process in psutil.process_iter(["pid", "cmdline", "cwd"]):
            try:
                process_cwd = process.info.get("cwd")
                same_worktree = (
                    process_cwd is not None
                    and os.path.normcase(os.path.normpath(process_cwd))
                    == os.path.normcase(os.path.normpath(str(self.root)))
                )
                if (same_worktree
                        and any(expected_token in str(part).lower()
                                for part in (process.info.get("cmdline") or []))):
                    if process.info["pid"] not in owned_pids:
                        raise LifecycleError(
                            f"unmanaged_process_conflict: {role} process exists in this worktree"
                        )
            except (psutil.AccessDenied, psutil.ZombieProcess):
                continue
        if role == "api":
            values = values or self._read_environment(required=True)
            try:
                listeners = psutil.net_connections(kind="inet")
            except (psutil.Error, OSError) as error:
                raise LifecycleError(
                    "api_listener_inspection_failed: cannot verify the configured Django port"
                ) from error
            api_port = int(values["DJANGO_PORT"])
            for listener in listeners:
                address = listener.laddr
                if (address and address.port == api_port
                        and listener.status == psutil.CONN_LISTEN
                        and listener.pid not in owned_pids):
                    raise LifecycleError(
                        "unmanaged_process_conflict: configured Django port already has a listener"
                    )

    def _wait_for_api(self) -> None:
        deadline = time.monotonic() + 20
        last_error = "api_unavailable"
        while time.monotonic() < deadline:
            result = self._api_status()
            if result.get("ready"):
                return
            last_error = result.get("error", last_error)
            processes = self._read_processes()
            if self._process_status("api", processes)["state"] != "running":
                raise LifecycleError(f"api_failed_to_start: {last_error}")
            time.sleep(0.2)
        raise LifecycleError(f"api_not_ready: {last_error}")

    def _api_status(self) -> dict[str, Any]:
        values = self._read_environment(required=False)
        if values is None:
            return {"state": "stopped", "ready": False, "schema": "unavailable"}
        base_url = f"http://127.0.0.1:{values['DJANGO_PORT']}"
        try:
            with httpx.Client(timeout=httpx.Timeout(1.5, connect=0.4), trust_env=False,
                              follow_redirects=False) as client:
                health = client.get(f"{base_url}/api/health/")
                health_data = health.json()
                if health.status_code == 503:
                    schema = health_data.get("schema", "unavailable")
                    error = ("schema_migrations_pending" if schema == "migrations_pending"
                             else "schema_status_unavailable")
                    return {"state": "running" if schema == "migrations_pending" else "unavailable",
                            "ready": False, "schema": schema, "error": error}
                if health.status_code != 200:
                    return {"state": "unavailable", "ready": False,
                            "schema": health_data.get("schema", "unavailable"),
                            "error": f"health_http_{health.status_code}"}
                identity = client.get(f"{base_url}/api/mcp/identity/")
                identity_data = identity.json()
            if (identity.status_code != 200 or identity_data.get("service") != "survival-simulator"
                    or identity_data.get("database_name") != self.expected_database_name
                    or identity_data.get("engine") != "simpy"):
                return {"state": "identity_mismatch", "ready": False,
                        "schema": health_data.get("schema", "unavailable"),
                        "error": "api_identity_mismatch"}
            current = health_data.get("status") == "ok" and health_data.get("schema") == "current"
            return {"state": "running", "ready": current,
                    "database_name": identity_data.get("database_name"),
                    "schema": health_data.get("schema", "unavailable"),
                    "error": None if current else "schema_unavailable"}
        except (httpx.HTTPError, ValueError):
            return {"state": "stopped", "ready": False, "schema": "unavailable",
                    "error": "api_unavailable"}

    def _database_status(self, values: dict[str, str]) -> dict[str, Any]:
        try:
            result = self._compose(values, "ps", "-q", "db")
        except (OSError, subprocess.TimeoutExpired):
            return {"state": "error", "error": "compose_status_failed"}
        if result.returncode != 0:
            return {"state": "error", "error": "compose_status_failed"}
        container_id = result.stdout.strip()
        if not container_id:
            return {"state": "stopped"}
        try:
            inspect = subprocess.run(
                ["docker", "inspect", "--format",
                 "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}",
                 container_id],
                cwd=self.root, capture_output=True, text=True, timeout=10, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return {"state": "error", "error": "container_inspect_failed"}
        if inspect.returncode != 0:
            return {"state": "error", "error": "container_inspect_failed"}
        state, _, health = inspect.stdout.strip().partition(" ")
        return {"state": "running" if state == "running" and health == "healthy" else
                "starting" if state == "running" else state, "health": health}

    def _compose(self, values: dict[str, str], *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["docker", "compose", "--project-name", values["COMPOSE_PROJECT_NAME"],
             "--env-file", str(self.root / ".env"), "--file", str(self.root / "compose.yaml"),
             *arguments], cwd=self.root, capture_output=True, text=True, timeout=30, check=False,
        )

    def _stop_process(self, role: str, identity: dict[str, Any]) -> None:
        if self._process_tree_state(role, identity) == "mismatch":
            raise LifecycleError("process_ownership_conflict: process identity changed before stop")
        values = self._read_environment(required=True)
        expected_command = self._expected_command(role, values)
        for member_identity in reversed(identity["members"]):
            is_leader = member_identity["pid"] == identity["pid"]
            state = self._member_state(member_identity, expected_command, leader=is_leader)
            if state == "absent":
                continue
            if state != "matching":
                raise LifecycleError("process_ownership_conflict: process identity changed during stop")
            process = psutil.Process(int(member_identity["pid"]))
            try:
                process.send_signal(signal.SIGTERM)
                process.wait(timeout=8)
            except psutil.NoSuchProcess:
                continue
            except psutil.TimeoutExpired:
                state = self._member_state(member_identity, expected_command, leader=is_leader)
                if state == "absent":
                    continue
                if state != "matching":
                    raise LifecycleError("process_ownership_conflict: process identity changed during stop")
                try:
                    process.kill()
                    process.wait(timeout=5)
                except psutil.NoSuchProcess:
                    continue
        if any(
            self._member_state(
                member_identity,
                expected_command,
                leader=member_identity["pid"] == identity["pid"],
            ) != "absent"
            for member_identity in identity["members"]
        ):
            raise LifecycleError("process_stop_incomplete: recorded service process tree remains active")

    def _expected_command(self, role: str, values: dict[str, str] | None) -> list[str]:
        if values is None:
            raise LifecycleError("worktree_identity_invalid: generated environment is unavailable")
        executable = str(self.root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
        if role == "api":
            return [executable, "manage.py", "runserver",
                    f"127.0.0.1:{values['DJANGO_PORT']}", "--noreload"]
        if role == "dispatcher":
            return [executable, "manage.py", "run_runtime_worker"]
        raise LifecycleError("invalid_process_role: refusing process control")

    @contextmanager
    def _operation_lock(self):
        self._lock_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock_path.open("a+b") as handle:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
