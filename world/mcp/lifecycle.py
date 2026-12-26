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
from urllib.parse import urlparse

import httpx
import psutil

from tools.worktree_environment import (
    WorktreeEnvironmentError,
    is_primary_checkout_root,
    primary_database_process_overrides_match,
    setup_worktree,
    verified_primary_checkout_environment,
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
        self._primary_checkout = is_primary_checkout_root(self.root)
        if not expected_database_name or len(expected_database_name) > 128:
            raise LifecycleError("invalid_configuration: expected database name is required")
        if self._primary_checkout:
            try:
                parsed = urlparse(api_base_url or "")
                port = parsed.port
            except ValueError:
                port = None
                parsed = urlparse("")
            if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1"
                    or parsed.username or parsed.password or parsed.path not in {"", "/"}
                    or parsed.query or parsed.fragment or port is None):
                raise LifecycleError("invalid_configuration: primary checkout API must use an explicit loopback port")
            self._primary_django_port = port
            try:
                verified_primary_checkout_environment(
                    self.root, expected_database_name=expected_database_name,
                    django_port=self._primary_django_port,
                )
            except WorktreeEnvironmentError as error:
                raise LifecycleError(f"worktree_identity_invalid: {error}") from error
        else:
            self._primary_django_port = None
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
            if (not self._primary_checkout
                    and worktree_database_name(self.root) != self.expected_database_name):
                raise LifecycleError("worktree_identity_mismatch: configured database does not belong to this worktree")
            values = self._read_environment(required=True)
            processes = self._read_processes()
            primary_database_state = None
            if self._primary_checkout:
                primary_database_state = self._database_status(values).get("state")
                if primary_database_state == "identity_mismatch":
                    raise LifecycleError("database_identity_conflict: primary checkout container does not match its configuration")
            if (self._primary_checkout and primary_database_state == "running"
                    and not processes.get("api")):
                claimed_api = self._claim_primary_api_process(values)
                if claimed_api is not None:
                    processes["api"] = claimed_api
                    self._write_processes(processes)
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
                if (self._primary_checkout and live_api and not live_dispatcher
                        and state.get("api", {}).get("schema") == "migrations_pending"
                        and state.get("database", {}).get("state") == "running"):
                    self._stop_process("api", processes["api"])
                    processes.pop("api", None)
                    self._write_processes(processes)
                    live_api = False
                else:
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
                if self._primary_checkout:
                    self._setup_primary_checkout(values)
                else:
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
            if self._primary_checkout:
                database = self._database_status(manifest)
                if database.get("state") not in {"running", "stopped", "exited", "created"}:
                    raise LifecycleError("database_identity_conflict: refusing to stop an unverified primary checkout database")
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
        if self._primary_checkout:
            try:
                assert self._primary_django_port is not None
                return verified_primary_checkout_environment(
                    self.root, expected_database_name=self.expected_database_name,
                    django_port=self._primary_django_port,
                )
            except WorktreeEnvironmentError as error:
                raise LifecycleError(f"worktree_identity_invalid: {error}") from error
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

    def _setup_primary_checkout(self, values: dict[str, str]) -> None:
        database = self._database_status(values)
        if database.get("state") != "running":
            started = self._compose(values, "up", "-d", "db")
            if started.returncode != 0:
                raise LifecycleError("database_start_failed: primary checkout database could not be started")
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                database = self._database_status(values)
                if database.get("state") == "running":
                    break
                if database.get("state") == "identity_mismatch":
                    raise LifecycleError("database_identity_conflict: primary checkout container does not match its configuration")
                time.sleep(0.2)
        if database.get("state") != "running":
            raise LifecycleError("database_not_ready: primary checkout database did not become healthy")
        self._verify_primary_database_connection()
        python = self.root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        try:
            migrated = subprocess.run(
                [str(python), "manage.py", "migrate", "--noinput"],
                cwd=self.root,
                env=worktree_python_environment(self.root),
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise LifecycleError("migration_failed: primary checkout migrations could not complete") from error
        if migrated.returncode != 0:
            raise LifecycleError("migration_failed: primary checkout migrations could not complete")
        self._verify_primary_database_connection()

    def _verify_primary_database_connection(self) -> None:
        python = self.root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        statement = (
            "from django.db import connection; cursor=connection.cursor(); "
            "cursor.execute('SELECT DATABASE()'); print(cursor.fetchone()[0])"
        )
        try:
            result = subprocess.run(
                [str(python), "manage.py", "shell", "-c", statement],
                cwd=self.root,
                env=worktree_python_environment(self.root),
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise LifecycleError("database_identity_conflict: root .env connection could not be verified") from error
        actual_database = result.stdout.splitlines()[-1].strip() if result.stdout.splitlines() else ""
        if result.returncode != 0 or actual_database != self.expected_database_name:
            raise LifecycleError("database_identity_conflict: root .env connection does not match the configured database")

    def _claim_primary_api_process(self, values: dict[str, str]) -> dict[str, Any] | None:
        """Record the exact pre-existing root API before the one-time managed restart."""
        expected = self._expected_command("api", values)
        legacy_command = expected[:-1]
        leaders = []
        for process in psutil.process_iter(["pid", "cmdline", "cwd"]):
            try:
                if (os.path.normcase(os.path.normpath(process.info.get("cwd") or ""))
                        != os.path.normcase(os.path.normpath(str(self.root)))):
                    continue
                command_line = process.info.get("cmdline") or []
                if command_line in (expected, legacy_command):
                    leaders.append(process)
            except (psutil.AccessDenied, psutil.ZombieProcess):
                continue
        if not leaders:
            return None
        leader_ids = {process.pid for process in leaders}
        top_level = []
        for process in leaders:
            ancestors = process.parents()
            if not any(ancestor.pid in leader_ids for ancestor in ancestors):
                top_level.append(process)
        if len(top_level) != 1:
            raise LifecycleError("unmanaged_process_conflict: primary checkout API ownership is ambiguous")
        leader = top_level[0]
        try:
            members = [leader]
            for child in leader.children(recursive=True):
                if child.name().casefold() == "conhost.exe":
                    continue
                with child.oneshot():
                    child_cwd = child.cwd()
                    child_command = child.cmdline()
                if (os.path.normcase(os.path.normpath(child_cwd))
                        != os.path.normcase(os.path.normpath(str(self.root)))):
                    continue
                if child_command[1:] in (expected[1:], legacy_command[1:]):
                    if not self._process_executable_matches(
                            child.exe(), expected[0], role="api", leader=False):
                        raise LifecycleError(
                            "unmanaged_process_conflict: primary checkout API descendant uses another interpreter"
                        )
                    members.append(child)
                elif any("runserver" in str(part).lower() for part in child_command):
                    raise LifecycleError("unmanaged_process_conflict: primary checkout API process tree is ambiguous")
            member_ids = []
            for process in members:
                with process.oneshot():
                    process_environment = process.environ()
                    if not primary_database_process_overrides_match(self.root, process_environment):
                        raise LifecycleError("unmanaged_process_conflict: primary checkout API has conflicting database overrides")
                    member_ids.append({
                        "pid": process.pid,
                        "create_time": process.create_time(),
                        "executable": process.exe(),
                        "cwd": process.cwd(),
                        "command_line": process.cmdline(),
                    })
            listeners = [
                connection for connection in psutil.net_connections(kind="inet")
                if connection.laddr and connection.laddr.port == int(values["DJANGO_PORT"])
                and connection.status == psutil.CONN_LISTEN
            ]
            recorded_pids = {member["pid"] for member in member_ids}
            if (not listeners or any(listener.pid not in recorded_pids
                                     or listener.laddr.ip != "127.0.0.1" for listener in listeners)):
                raise LifecycleError("unmanaged_process_conflict: primary checkout API listener ownership is unverified")
        except LifecycleError:
            raise
        except (psutil.Error, OSError, TypeError, ValueError) as error:
            raise LifecycleError("unmanaged_process_conflict: primary checkout API identity is unavailable") from error
        identity = {"role": "api", **member_ids[0], "members": member_ids}
        if self._process_tree_state("api", identity) != "running":
            raise LifecycleError("unmanaged_process_conflict: primary checkout API process tree changed during verification")
        return identity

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
            expected_command = self._expected_command(role, values)
            if (identity.get("role") != role
                    or not self._command_matches(role, identity.get("command_line"),
                                                 expected_command, leader=True)):
                return "mismatch"
            members = identity.get("members")
            if (not isinstance(members, list) or not members
                    or not isinstance(members[0], dict)
                    or members[0].get("pid") != identity.get("pid")):
                return "mismatch"
            states = []
            for index, member in enumerate(members):
                states.append(self._member_state(member, expected_command, leader=index == 0,
                                                 role=role))
            if "mismatch" in states:
                return "mismatch"
            live_pids = {
                member["pid"] for member, state in zip(members, states)
                if state == "matching"
            }
            if states[0] == "matching":
                leader = psutil.Process(int(identity["pid"]))
                actual_pids = {leader.pid}
                for process in leader.children(recursive=True):
                    if process.name().casefold() == "conhost.exe":
                        continue
                    with process.oneshot():
                        command_line = process.cmdline()
                        process_cwd = process.cwd()
                    if (os.path.normcase(os.path.normpath(process_cwd))
                            != os.path.normcase(os.path.normpath(str(self.root)))):
                        continue
                    service_token = "runserver" if role == "api" else "run_runtime_worker"
                    if any(service_token in str(part).lower() for part in command_line):
                        if not self._command_matches(role, command_line, expected_command, leader=False):
                            return "mismatch"
                        actual_pids.add(process.pid)
                if actual_pids != live_pids:
                    return "mismatch"
            if not live_pids:
                return "absent"
            return "running" if all(state == "matching" for state in states) else "partial"
        except (psutil.Error, KeyError, TypeError, ValueError, OSError):
            return "mismatch"

    def _member_state(self, member: dict[str, Any], expected_command: list[str],
                      *, leader: bool, role: str) -> str:
        try:
            process = psutil.Process(int(member["pid"]))
            with process.oneshot():
                command_line = process.cmdline()
                command_valid = self._command_matches(
                    role, command_line, expected_command, leader=leader,
                )
                matching = (
                    abs(process.create_time() - float(member["create_time"])) < 0.01
                    and os.path.normcase(process.exe()) == os.path.normcase(member["executable"])
                    and self._process_executable_matches(
                        process.exe(), expected_command[0], role=role, leader=leader,
                    )
                    and os.path.normcase(process.cwd()) == os.path.normcase(member["cwd"])
                    and command_valid
                )
                return "matching" if matching else "mismatch"
        except psutil.NoSuchProcess:
            return "absent"
        except (psutil.Error, KeyError, TypeError, ValueError, OSError, IndexError):
            return "mismatch"

    def _process_executable_matches(self, actual: str, expected: str,
                                    *, role: str, leader: bool) -> bool:
        allowed = {os.path.normcase(os.path.normpath(expected))}
        if self._primary_checkout and not leader:
            base_executable = self._verified_primary_base_executable(expected)
            if base_executable:
                allowed.add(os.path.normcase(os.path.normpath(base_executable)))
        return os.path.normcase(os.path.normpath(actual)) in allowed

    def _verified_primary_base_executable(self, expected: str) -> str | None:
        if os.path.normcase(os.path.normpath(sys.executable)) != os.path.normcase(
                os.path.normpath(expected)):
            return None
        config_path = self.root / ".venv" / "pyvenv.cfg"
        try:
            configured = None
            for line in config_path.read_text(encoding="utf-8").splitlines():
                key, separator, value = line.partition("=")
                if separator and key.strip().casefold() == "executable":
                    configured = value.strip().strip('"')
                    break
        except (OSError, UnicodeError):
            return None
        runtime_base = getattr(sys, "_base_executable", None)
        if (not configured or not runtime_base
                or os.path.normcase(os.path.normpath(configured))
                != os.path.normcase(os.path.normpath(runtime_base))):
            return None
        return configured

    def _command_matches(self, role: str, command_line: Any,
                         expected_command: list[str], *, leader: bool) -> bool:
        variants = [expected_command]
        if (self._primary_checkout and role == "api" and expected_command
                and expected_command[-1] == "--noreload"):
            variants.append(expected_command[:-1])
        if not isinstance(command_line, list):
            return False
        return any(
            command_line == candidate if leader
            else len(command_line) > 1 and command_line[1:] == candidate[1:]
            for candidate in variants
        )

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
                if self._member_state(member, expected_command, leader=index == 0,
                                      role=role) == "matching":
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
        if self._primary_checkout and not self._primary_container_matches(container_id, values):
            return {"state": "identity_mismatch", "error": "compose_container_identity_mismatch"}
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

    def _primary_container_matches(self, container_id: str, values: dict[str, str]) -> bool:
        try:
            inspected = subprocess.run(
                ["docker", "inspect", "--format",
                 "{{json .Config.Labels}}|{{json .NetworkSettings.Ports}}", container_id],
                cwd=self.root, capture_output=True, text=True, timeout=10, check=False,
            )
            if inspected.returncode != 0:
                return False
            labels_json, ports_json = inspected.stdout.strip().split("|", maxsplit=1)
            labels = json.loads(labels_json)
            ports = json.loads(ports_json)
            config_files = [part.strip() for part in
                            labels.get("com.docker.compose.project.config_files", "").split(",")]
            expected_compose = os.path.normcase(os.path.normpath(str(self.root / "compose.yaml")))
            actual_compose = [os.path.normcase(os.path.normpath(path)) for path in config_files]
            actual_working_dir = os.path.normcase(os.path.normpath(
                labels.get("com.docker.compose.project.working_dir", "")
            ))
            bindings = ports.get("3306/tcp") or []
            return (
                labels.get("com.docker.compose.project") == values["COMPOSE_PROJECT_NAME"]
                and labels.get("com.docker.compose.service") == "db"
                and actual_compose == [expected_compose]
                and actual_working_dir == os.path.normcase(os.path.normpath(str(self.root)))
                and len(bindings) == 1
                and bindings[0].get("HostIp") == "127.0.0.1"
                and bindings[0].get("HostPort") == values["DB_PORT"]
            )
        except (OSError, subprocess.TimeoutExpired, KeyError, TypeError,
                ValueError, json.JSONDecodeError):
            return False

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
            state = self._member_state(member_identity, expected_command, leader=is_leader,
                                       role=role)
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
                state = self._member_state(member_identity, expected_command, leader=is_leader,
                                           role=role)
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
                role=role,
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
