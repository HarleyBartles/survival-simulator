"""Create and remove isolated local resources for one registered Git worktree."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional


class WorktreeEnvironmentError(RuntimeError):
    """Raised when worktree ownership or local resource state is unsafe."""


def _run(
    args: list[str],
    cwd: Path,
    timeout: Optional[int] = None,
    env: Optional[dict[str, str]] = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env=env,
    )


def _git_value(root: Path, *args: str) -> str:
    result = _run(["git", *args], root, timeout=15)
    if result.returncode != 0:
        raise WorktreeEnvironmentError("Could not verify this Git worktree")
    return result.stdout.strip()


def _registered_worktree_paths(root: Path) -> set[Path]:
    result = _run(["git", "worktree", "list", "--porcelain"], root, timeout=15)
    if result.returncode != 0:
        raise WorktreeEnvironmentError("Could not verify registered Git worktrees")
    paths = set()
    for line in result.stdout.splitlines():
        if line.startswith("worktree "):
            paths.add(Path(line.split(" ", 1)[1]).resolve())
    return paths


@contextmanager
def _port_allocation_lock(root: Path, identity: dict[str, object]) -> Iterator[None]:
    """Serialize port assignment across all worktrees sharing one Git repository."""
    common_dir = Path(str(identity["git_common_dir"]))
    lock_path = common_dir / "worktree-local-port-allocation.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as handle:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        deadline = time.monotonic() + 30
        locked = False
        while not locked:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
            except OSError as error:
                if time.monotonic() >= deadline:
                    raise WorktreeEnvironmentError(
                        "Timed out waiting for this repository's worktree port allocator"
                    ) from error
                time.sleep(0.05)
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


def _identity(root: Path) -> dict[str, object]:
    resolved_root = root.resolve()
    if (
        Path(_git_value(resolved_root, "rev-parse", "--show-toplevel")).resolve()
        != resolved_root
    ):
        raise WorktreeEnvironmentError(
            "The supplied root is not the current repository worktree"
        )
    if _git_value(resolved_root, "rev-parse", "--show-superproject-working-tree"):
        raise WorktreeEnvironmentError(
            "Database lifecycle commands cannot run inside a Git submodule"
        )
    if resolved_root not in _registered_worktree_paths(resolved_root):
        raise WorktreeEnvironmentError(
            "The repository root is not a registered Git worktree"
        )

    common_dir_value = Path(_git_value(resolved_root, "rev-parse", "--git-common-dir"))
    common_dir = (
        common_dir_value
        if common_dir_value.is_absolute()
        else resolved_root / common_dir_value
    )
    common_dir = common_dir.resolve()
    common_key = common_dir.as_posix()
    root_key = resolved_root.as_posix()
    if os.name == "nt":
        common_key = common_key.casefold()
        root_key = root_key.casefold()
    identity_digest = hashlib.sha256(
        f"{common_key}\0{root_key}".encode("utf-8")
    ).hexdigest()[:16]
    return {
        "format_version": 1,
        "worktree_root": str(resolved_root),
        "git_common_dir": str(common_dir),
        "compose_project_name": f"survival-simulator-wt-{identity_digest}",
        "database_name": f"survival_simulator_wt_{identity_digest}",
        "database_user": f"sim_wt_{identity_digest}",
    }


def _reserved_worktree_ports(root: Path, identity: dict[str, object]) -> set[int]:
    current_root = root.resolve()
    reserved: set[int] = set()
    for registered in _registered_worktree_paths(root):
        if registered == current_root:
            continue
        marker_path = _manifest_path(registered)
        if not marker_path.is_file():
            continue
        try:
            manifest = json.loads(marker_path.read_text(encoding="utf-8"))
            if not isinstance(manifest, dict):
                raise ValueError("marker must be a JSON object")
            expected = _identity(registered)
            if any(manifest.get(key) != value for key, value in expected.items()):
                raise ValueError("marker does not match its registered worktree")
            ports = {
                key: int(manifest[key])
                for key in ("database_port", "django_port", "vite_port")
            }
            if any(not 1 <= port <= 65535 for port in ports.values()) or len(
                set(ports.values())
            ) != len(ports):
                raise ValueError("marker ports are invalid or duplicated")
            reserved.update(ports.values())
        except (
            OSError,
            UnicodeError,
            json.JSONDecodeError,
            RuntimeError,
            KeyError,
            TypeError,
            ValueError,
            WorktreeEnvironmentError,
        ) as error:
            raise WorktreeEnvironmentError(
                f"Cannot safely allocate ports because registered sibling worktree {registered} has an invalid environment marker"
            ) from error
    return reserved


def _manifest_path(root: Path) -> Path:
    return root / ".worktree-local.json"


def _env_path(root: Path) -> Path:
    return root / ".env"


def _parse_env(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _managed_environment(root: Path) -> dict[str, str]:
    """Overlay generated local settings after removing ambient overrides."""
    values = _parse_env(_env_path(root))
    child = os.environ.copy()
    protected = set(values) | {
        "DATABASE_URL",
        "DJANGO_SETTINGS_MODULE",
        "COMPOSE_FILE",
        "COMPOSE_ENV_FILES",
        "COMPOSE_PROFILES",
        "COMPOSE_PROJECT_DIR",
    }
    for key in protected:
        child.pop(key, None)
    child.update(values)
    return child


def _write_env(path: Path, template: Path, updates: dict[str, str]) -> None:
    lines = template.read_text(encoding="utf-8").splitlines()
    written = set()
    output = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in updates:
                output.append(f"{key}={updates[key]}")
                written.add(key)
                continue
        output.append(line)
    for key, value in updates.items():
        if key not in written:
            output.append(f"{key}={value}")

    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text("\n".join(output) + "\n", encoding="utf-8", newline="\n")
    if os.name != "nt":
        temporary.chmod(0o600)
    os.replace(temporary, path)


def _update_env_values(path: Path, updates: dict[str, str]) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    written: set[str] = set()
    output: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in updates:
                output.append(f"{key}={updates[key]}")
                written.add(key)
                continue
        output.append(line)
    output.extend(
        f"{key}={value}" for key, value in updates.items() if key not in written
    )
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text("\n".join(output) + "\n", encoding="utf-8", newline="\n")
    if os.name != "nt":
        temporary.chmod(0o600)
    os.replace(temporary, path)


def _write_manifest(root: Path, manifest: dict[str, object]) -> None:
    temporary = _manifest_path(root).with_suffix(".json.tmp")
    temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    if os.name != "nt":
        temporary.chmod(0o600)
    os.replace(temporary, _manifest_path(root))


def _allocate_ports(count: int = 1, excluded: Optional[set[int]] = None) -> list[int]:
    excluded = excluded or set()
    ports: list[int] = []
    while len(ports) < count:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            candidate = int(listener.getsockname()[1])
        if candidate not in excluded and candidate not in ports:
            ports.append(candidate)
    return ports


def _new_environment(root: Path, identity: dict[str, object]) -> dict[str, object]:
    with _port_allocation_lock(root, identity):
        return _new_environment_locked(root, identity)


def _new_environment_locked(
    root: Path, identity: dict[str, object]
) -> dict[str, object]:
    reserved = _reserved_worktree_ports(root, identity)
    database_port, django_port, vite_port = _allocate_ports(3, excluded=reserved)
    env_values = {
        "COMPOSE_PROJECT_NAME": str(identity["compose_project_name"]),
        "DJANGO_SECRET_KEY": secrets.token_urlsafe(64),
        "DB_NAME": str(identity["database_name"]),
        "DB_USER": str(identity["database_user"]),
        "DB_PASSWORD": secrets.token_urlsafe(32),
        "DB_HOST": "127.0.0.1",
        "DB_PORT": str(database_port),
        "DJANGO_PORT": str(django_port),
        "VITE_PORT": str(vite_port),
        "VITE_API_TARGET": f"http://127.0.0.1:{django_port}",
        "MYSQL_ROOT_PASSWORD": secrets.token_urlsafe(32),
        # AIO setup fails with EAGAIN in some Docker Desktop environments.
        # Worktree databases are small and disposable, so use the portable path.
        "MYSQL_INNODB_USE_NATIVE_AIO": "OFF",
        "OPENROUTER_API_KEY": "",
        "TYPESAFE_API_KEY": "",
        "JEV_API_KEY": "",
    }
    env_path = _env_path(root)
    if env_path.exists() or _manifest_path(root).exists():
        raise WorktreeEnvironmentError(
            "A local environment or ownership marker already exists without a verified managed pair; preserving both"
        )

    _write_env(env_path, root / ".env.example", env_values)
    manifest = {
        **identity,
        "database_port": database_port,
        "django_port": django_port,
        "vite_port": vite_port,
        "setup_state": "starting",
    }
    _write_manifest(root, manifest)
    return manifest


def _load_verified_environment(root: Path) -> Optional[dict[str, object]]:
    manifest_path = _manifest_path(root)
    env_path = _env_path(root)
    if not manifest_path.exists() and not env_path.exists():
        return None
    if not manifest_path.is_file() or not env_path.is_file():
        raise WorktreeEnvironmentError(
            "The managed environment marker and .env must both exist; refusing to guess ownership"
        )

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise WorktreeEnvironmentError(
            "The worktree environment marker is unreadable; refusing cleanup"
        ) from error
    if not isinstance(manifest, dict):
        raise WorktreeEnvironmentError(
            "The worktree environment marker has an invalid shape; refusing cleanup"
        )
    expected = _identity(root)
    for key, value in expected.items():
        if manifest.get(key) != value:
            raise WorktreeEnvironmentError(
                f"Worktree environment ownership mismatch for {key}; refusing operation"
            )
    try:
        ports = {
            key: int(manifest[key])
            for key in ("database_port", "django_port", "vite_port")
        }
    except (KeyError, TypeError, ValueError) as error:
        raise WorktreeEnvironmentError(
            "The worktree environment marker has invalid local ports"
        ) from error
    if any(not 1 <= port <= 65535 for port in ports.values()) or len(
        set(ports.values())
    ) != len(ports):
        raise WorktreeEnvironmentError(
            "The worktree environment marker has invalid or duplicate local ports"
        )
    setup_state = manifest.get("setup_state")
    if setup_state not in (None, "starting", "ready"):
        raise WorktreeEnvironmentError(
            "The worktree environment marker has an invalid setup state"
        )

    values = _parse_env(env_path)
    expected_env = {
        "COMPOSE_PROJECT_NAME": str(expected["compose_project_name"]),
        "DB_NAME": str(expected["database_name"]),
        "DB_USER": str(expected["database_user"]),
        "DB_HOST": "127.0.0.1",
        "DB_PORT": str(ports["database_port"]),
        "DJANGO_PORT": str(ports["django_port"]),
        "VITE_PORT": str(ports["vite_port"]),
        "VITE_API_TARGET": f"http://127.0.0.1:{ports['django_port']}",
    }
    for key, value in expected_env.items():
        if values.get(key) != value:
            raise WorktreeEnvironmentError(
                f"The worktree .env does not match its ownership marker ({key}); refusing operation"
            )
    for key in ("DB_PASSWORD", "MYSQL_ROOT_PASSWORD", "DJANGO_SECRET_KEY"):
        if not values.get(key):
            raise WorktreeEnvironmentError(
                f"The worktree .env has no {key}; refusing operation"
            )
    return manifest


def _compose(
    root: Path, manifest: dict[str, object], *args: str
) -> subprocess.CompletedProcess[str]:
    return _run(
        [
            "docker",
            "compose",
            "--project-name",
            str(manifest["compose_project_name"]),
            "--env-file",
            str(_env_path(root)),
            "--file",
            str(root / "compose.yaml"),
            *args,
        ],
        root,
        timeout=240,
        env=_managed_environment(root),
    )


def _test_database_sql(database_name: str, database_user: str) -> str:
    """Grant the worktree app user Django's test-schema lifecycle privileges only."""
    identifier_pattern = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
    test_name = f"test_{database_name}"
    if (
        not identifier_pattern.fullmatch(database_name)
        or not identifier_pattern.fullmatch(database_user)
        or len(f"{test_name}_1") > 64
    ):
        raise WorktreeEnvironmentError(
            "The worktree database identity cannot safely derive a test database identity"
        )
    # MySQL treats underscores in database-level GRANT targets as wildcards.
    # Escape them so this account cannot create or drop a sibling worktree DB.
    escaped_base = test_name.replace("_", r"\_")
    grant_names = [escaped_base, f"{escaped_base}\\_%"]
    return "\n".join(
        f"GRANT ALL PRIVILEGES ON `{name}`.* TO '{database_user}'@'%';"
        for name in grant_names
    )


def _grant_test_database_privileges(
    root: Path, manifest: dict[str, object]
) -> None:
    """Grant Django CREATE/DROP only on this worktree's exact test schema."""
    values = _parse_env(_env_path(root))
    sql = _test_database_sql(values["DB_NAME"], values["DB_USER"])
    result = _compose(
        root,
        manifest,
        "exec",
        "-T",
        "db",
        "sh",
        "-c",
        'mysql -uroot -p"$MYSQL_ROOT_PASSWORD" --protocol=socket --batch --skip-column-names -e "$1"',
        "sh",
        sql,
    )
    if result.returncode != 0:
        _raise_compose_error(result, "worktree test database permissions")


def _raise_compose_error(
    result: subprocess.CompletedProcess[str], operation: str
) -> None:
    if result.returncode == 0:
        return
    output = f"{result.stderr}\n{result.stdout}"
    if _is_port_collision_text(output):
        raise WorktreeEnvironmentError(
            f"Docker could not reserve this worktree's local database port during {operation}; retry setup"
        )
    raise WorktreeEnvironmentError(
        f"Docker Compose {operation} failed (exit {result.returncode}); inspect only this worktree's Compose project"
    )


def _is_port_collision(result: subprocess.CompletedProcess[str]) -> bool:
    return _is_port_collision_text(f"{result.stderr}\n{result.stdout}")


def _is_port_collision_text(output: str) -> bool:
    normalized = output.lower()
    return any(phrase in normalized for phrase in (
        "port is already allocated",
        "address already in use",
        "only one usage of each socket address",
    ))


def _reallocate_database_port(
    root: Path, manifest: dict[str, object]
) -> dict[str, object]:
    """Retry a bind failure only after clearing partial containers for this project."""
    identity = {
        key: manifest[key]
        for key in (
            "format_version",
            "worktree_root",
            "git_common_dir",
            "compose_project_name",
            "database_name",
            "database_user",
        )
    }
    with _port_allocation_lock(root, identity):
        return _reallocate_database_port_locked(root, manifest, identity)


def _reallocate_database_port_locked(
    root: Path, manifest: dict[str, object], identity: dict[str, object]
) -> dict[str, object]:
    listed = _compose(root, manifest, "ps", "-aq")
    if listed.returncode != 0:
        raise WorktreeEnvironmentError(
            "Could not inspect the isolated Compose project after its port bind failed; preserving its state"
        )
    if listed.stdout.strip():
        stopped = _compose(root, manifest, "down", "--remove-orphans")
        if stopped.returncode != 0:
            raise WorktreeEnvironmentError(
                "Could not remove partial containers for the isolated worktree after its port bind failed; preserving its state"
            )
        remaining = _compose(root, manifest, "ps", "-aq")
        if remaining.returncode != 0 or remaining.stdout.strip():
            raise WorktreeEnvironmentError(
                "The isolated worktree still has containers after port recovery; preserving its identity and volume"
            )

    reserved = _reserved_worktree_ports(root, identity) | {
        int(manifest["database_port"]),
        int(manifest["django_port"]),
        int(manifest["vite_port"]),
    }
    while True:
        port = _allocate_ports(1, excluded=reserved)[0]
        break
    updated = {**manifest, "database_port": port}
    _update_env_values(_env_path(root), {"DB_PORT": str(port)})
    _write_manifest(root, updated)
    return updated


def _wait_for_database(root: Path, manifest: dict[str, object]) -> None:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        listed = _compose(root, manifest, "ps", "-q", "db")
        container_id = listed.stdout.strip() if listed.returncode == 0 else ""
        if container_id:
            health = _run(
                [
                    "docker",
                    "inspect",
                    "--format",
                    "{{.State.Health.Status}}",
                    container_id,
                ],
                root,
                timeout=15,
            )
            status = health.stdout.strip().lower() if health.returncode == 0 else ""
            if status == "healthy":
                return
            if status == "unhealthy":
                raise WorktreeEnvironmentError(
                    "The worktree database container reported unhealthy"
                )
        time.sleep(1)
    raise WorktreeEnvironmentError(
        "Timed out waiting for the isolated worktree database to become healthy"
    )


def _cleanup_incomplete_setup(root: Path, manifest: dict[str, object]) -> None:
    """Remove only Compose resources from a setup that never reached ready state."""
    stopped = _compose(root, manifest, "down", "--volumes", "--remove-orphans")
    if stopped.returncode != 0:
        raise WorktreeEnvironmentError(
            "Could not remove the incomplete isolated worktree database; its ownership marker and volume are preserved"
        )
    remaining = _compose(root, manifest, "ps", "-aq")
    if remaining.returncode != 0 or remaining.stdout.strip():
        raise WorktreeEnvironmentError(
            "The incomplete worktree database still has containers; preserving its ownership marker"
        )
    volumes = _run(
        ["docker", "volume", "ls", "--quiet", "--filter",
         f"label=com.docker.compose.project={manifest['compose_project_name']}"],
        root,
        timeout=30,
        env=_managed_environment(root),
    )
    if volumes.returncode != 0 or volumes.stdout.strip():
        raise WorktreeEnvironmentError(
            "The incomplete worktree database still has volumes; preserving its ownership marker"
        )


def _venv_python(root: Path) -> Path:
    if os.name == "nt":
        return root / ".venv" / "Scripts" / "python.exe"
    return root / ".venv" / "bin" / "python"


def _ensure_python312(root: Path) -> Path:
    venv_python = _venv_python(root)
    if venv_python.exists():
        version = _run(
            [
                str(venv_python),
                "-c",
                "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')",
            ],
            root,
            timeout=15,
        )
        if version.returncode != 0 or version.stdout.strip() != "3.12":
            raise WorktreeEnvironmentError(
                "The existing worktree .venv is not Python 3.12; preserving it"
            )
        return venv_python

    if os.name == "nt" and shutil.which("py"):
        python_command = ["py", "-3.12"]
    elif shutil.which("python3.12"):
        python_command = ["python3.12"]
    elif sys.version_info[:2] == (3, 12):
        python_command = [sys.executable]
    else:
        raise WorktreeEnvironmentError(
            "Python 3.12 is required to create this worktree's .venv"
        )
    result = _run(
        [*python_command, "-m", "venv", str(root / ".venv")], root, timeout=120
    )
    if result.returncode != 0 or not venv_python.exists():
        raise WorktreeEnvironmentError(
            "Could not create the worktree-local Python 3.12 .venv"
        )
    return venv_python


def install_dependencies(root: Path) -> None:
    python = _ensure_python312(root)
    requirements = root / "requirements.txt"
    if requirements.is_file():
        result = _run(
            [str(python), "-m", "pip", "install", "-r", str(requirements)],
            root,
            timeout=900,
        )
        if result.returncode != 0:
            raise WorktreeEnvironmentError(
                "Could not install Python requirements into this worktree's .venv"
            )

    lockfile = root / "frontend" / "package-lock.json"
    if lockfile.is_file():
        npm = shutil.which("npm")
        if not npm:
            raise WorktreeEnvironmentError(
                "npm is required to install this worktree's frontend dependencies"
            )
        result = _run([npm, "ci"], root / "frontend", timeout=900)
        if result.returncode != 0:
            raise WorktreeEnvironmentError(
                "Could not install this worktree's frontend dependencies"
            )

    print("Installed dependencies in this worktree's .venv and frontend/node_modules")


def bootstrap_worktree(root: Path) -> None:
    """Provision dependencies and the isolated local environment in the safe order."""
    _require_mysql_client_tools()
    install_dependencies(root)
    setup_worktree(root)


def run_worktree_python(
    root: Path,
    arguments: list[str],
) -> int:
    """Run a command with this worktree's venv and generated environment."""
    if not arguments:
        raise WorktreeEnvironmentError("Provide a Python command, such as manage.py runserver")
    manifest = _load_verified_environment(root)
    if manifest is None or manifest.get("setup_state") != "ready":
        raise WorktreeEnvironmentError(
            "This worktree is not ready; run `python tools/run.py worktree-bootstrap --apply` first"
        )
    python = _venv_python(root)
    if not python.is_file():
        raise WorktreeEnvironmentError(
            "The worktree Python environment is missing; run `python tools/run.py worktree-bootstrap --apply` first"
        )
    command = arguments
    if arguments[0].lower() in {"python", "python.exe", "py", "py.exe"}:
        command = arguments[1:]
    if not command:
        command = ["--version"]
    child_environment = _worktree_python_environment(
        root,
        include_openrouter_fallback=(
            _is_manage_runserver(command) or _is_manage_runtime_worker(command)
        ),
    )
    result = subprocess.run(
        [str(python), *command],
        cwd=root,
        env=child_environment,
        check=False,
    )
    return result.returncode


def _is_manage_runserver(command: list[str]) -> bool:
    return (
        len(command) >= 2
        and Path(command[0]).name.lower() == "manage.py"
        and command[1].lower() == "runserver"
    )


def _is_manage_runtime_worker(command: list[str]) -> bool:
    return (
        len(command) >= 2
        and Path(command[0]).name.lower() == "manage.py"
        and command[1].lower() == "run_runtime_worker"
    )


def _worktree_python_environment(
    root: Path, *, include_openrouter_fallback: bool = False
) -> dict[str, str]:
    """Build a scrubbed environment, with scoped server/worker OpenRouter access."""
    operating_system_keys = {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
        "COMSPEC",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "HOME",
        "APPDATA",
        "LOCALAPPDATA",
    }
    child = {}
    for key in operating_system_keys:
        value = os.environ.get(key)
        if value is not None:
            child[key] = value
    child.update(_parse_env(_env_path(root)))
    for secret_name in ("OPENROUTER_API_KEY", "TYPESAFE_API_KEY", "JEV_API_KEY"):
        child.pop(secret_name, None)
    selected_route = os.environ.get("JEV_ROUTE", child.get("JEV_ROUTE", "openrouter"))
    if "JEV_ROUTE" in os.environ:
        child["JEV_ROUTE"] = selected_route
    if include_openrouter_fallback:
        if selected_route == "openrouter":
            shared_key = os.environ.get("JEV_API_KEY", "")
            if shared_key:
                child["JEV_API_KEY"] = shared_key
            key = os.environ.get("OPENROUTER_API_KEY", "")
            if not key and not shared_key:
                key = _read_openrouter_credential() or ""
            if key:
                child["OPENROUTER_API_KEY"] = key
        elif selected_route == "typesafe":
            for secret_name in ("TYPESAFE_API_KEY", "JEV_API_KEY"):
                key = os.environ.get(secret_name, "")
                if key:
                    child[secret_name] = key
    return child


def _read_openrouter_credential() -> Optional[str]:
    """Read the generic WCM credential without logging or persisting its value."""
    if os.name != "nt":
        return None

    class _FileTime(ctypes.Structure):
        _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_uint32)]

    class _Credential(ctypes.Structure):
        _fields_ = [
            ("flags", ctypes.c_uint32),
            ("credential_type", ctypes.c_uint32),
            ("target_name", ctypes.c_void_p),
            ("comment", ctypes.c_void_p),
            ("last_written", _FileTime),
            ("credential_blob_size", ctypes.c_uint32),
            ("credential_blob", ctypes.c_void_p),
            ("persist", ctypes.c_uint32),
            ("attribute_count", ctypes.c_uint32),
            ("attributes", ctypes.c_void_p),
            ("target_alias", ctypes.c_void_p),
            ("user_name", ctypes.c_void_p),
        ]

    pointer = ctypes.c_void_p()
    free = None
    native_blob = None
    native_size = 0
    try:
        credential_manager = ctypes.WinDLL("advapi32", use_last_error=True)
        read = credential_manager.CredReadW
        read.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                         ctypes.POINTER(ctypes.c_void_p)]
        read.restype = ctypes.c_int
        free = credential_manager.CredFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = None
        if not read("openrouter:api", 1, 0, ctypes.byref(pointer)):
            return None
        credential = ctypes.cast(pointer, ctypes.POINTER(_Credential)).contents
        size = int(credential.credential_blob_size)
        if not credential.credential_blob or size <= 0 or size > 65536 or size % 2:
            return None
        native_blob = credential.credential_blob
        native_size = size
        raw = bytearray(ctypes.string_at(credential.credential_blob, size))
        try:
            value = raw.decode("utf-16-le", errors="strict")
            return value if value and "\x00" not in value else None
        except UnicodeError:
            return None
        finally:
            raw[:] = b"\x00" * len(raw)
    except (AttributeError, OSError, TypeError, ValueError):
        return None
    finally:
        if native_blob and native_size:
            ctypes.memset(native_blob, 0, native_size)
        if pointer.value:
            if free is not None:
                free(pointer)


def verified_worktree_environment(root: Path) -> dict[str, str]:
    """Return non-secret local identity values after verifying marker and .env."""
    manifest = _load_verified_environment(root)
    if manifest is None or manifest.get("setup_state") != "ready":
        raise WorktreeEnvironmentError("The worktree environment is not ready")
    values = _parse_env(_env_path(root))
    return {
        "DB_NAME": values["DB_NAME"],
        "DB_PORT": values["DB_PORT"],
        "DJANGO_PORT": values["DJANGO_PORT"],
        "COMPOSE_PROJECT_NAME": values["COMPOSE_PROJECT_NAME"],
    }


def is_primary_checkout_root(root: Path) -> bool:
    """Return whether root is the repository's non-linked primary checkout."""
    resolved_root = root.resolve()
    git_dir = resolved_root / ".git"
    if not git_dir.is_dir():
        return False
    identity = _identity(resolved_root)
    return Path(str(identity["git_common_dir"])).resolve() == git_dir.resolve()


def verified_primary_checkout_environment(
    root: Path, *, expected_database_name: str, django_port: int
) -> dict[str, str]:
    """Read the existing primary checkout identity without creating a worktree marker."""
    resolved_root = root.resolve()
    if not is_primary_checkout_root(resolved_root):
        raise WorktreeEnvironmentError("The configured root is not the primary Git checkout")
    if (type(django_port) is not int or not 1 <= django_port <= 65535
            or not expected_database_name or len(expected_database_name) > 128):
        raise WorktreeEnvironmentError("The primary checkout database or API identity is invalid")
    env_path = _env_path(resolved_root)
    compose_path = resolved_root / "compose.yaml"
    if not env_path.is_file() or not compose_path.is_file():
        raise WorktreeEnvironmentError("The primary checkout environment is incomplete")
    try:
        values = _parse_env(env_path)
        database_name = values["DB_NAME"]
        database_port = int(values["DB_PORT"])
        if (database_name != expected_database_name or not 1 <= database_port <= 65535
                or not values.get("DB_USER") or not values.get("DB_PASSWORD")):
            raise ValueError("database settings are invalid")
        rendered = _run(
            ["docker", "compose", "--project-directory", str(resolved_root),
             "--env-file", str(env_path), "--file", str(compose_path),
             "config", "--format", "json"],
            resolved_root,
            timeout=30,
            env=_managed_environment(resolved_root),
        )
        if rendered.returncode != 0:
            raise ValueError("Compose configuration is unavailable")
        compose = json.loads(rendered.stdout)
        project_name = compose["name"]
        db_service = compose["services"]["db"]
        compose_database_name = db_service["environment"]["MYSQL_DATABASE"]
        published_ports = db_service.get("ports", [])
        port_matches = [
            port for port in published_ports
            if int(port["target"]) == 3306
            and int(port["published"]) == database_port
            and port.get("host_ip", "127.0.0.1") == "127.0.0.1"
        ]
        if (not isinstance(project_name, str) or not project_name
                or compose_database_name != database_name or len(port_matches) != 1):
            raise ValueError("Compose identity does not match the root environment")
    except (OSError, UnicodeError, KeyError, TypeError, ValueError, json.JSONDecodeError,
            subprocess.TimeoutExpired) as error:
        raise WorktreeEnvironmentError(
            "The primary checkout .env and Compose identity do not match"
        ) from error
    return {
        "DB_NAME": database_name,
        "DB_PORT": str(database_port),
        "DJANGO_PORT": str(django_port),
        "COMPOSE_PROJECT_NAME": project_name,
    }


def verify_primary_checkout_database_runtime(
    root: Path, *, expected_project_name: str, expected_database_port: int
) -> None:
    """Require the configured primary checkout's exact healthy DB container."""
    resolved_root = root.resolve()
    env_path = _env_path(resolved_root)
    compose_path = resolved_root / "compose.yaml"
    environment = _managed_environment(resolved_root)
    compose_args = [
        "docker",
        "compose",
        "--project-directory",
        str(resolved_root),
        "--env-file",
        str(env_path),
        "--file",
        str(compose_path),
    ]
    listed = _run(
        [*compose_args, "ps", "--format", "json", "db"],
        resolved_root,
        timeout=30,
        env=environment,
    )
    try:
        rows = [json.loads(line) for line in listed.stdout.splitlines() if line.strip()]
        if listed.returncode != 0 or len(rows) != 1:
            raise ValueError("the primary database service is not uniquely running")
        row = rows[0]
        if not isinstance(row, dict):
            raise ValueError("the primary database service identity is malformed")
        container_id = row.get("ID") or row.get("Id")
        publishers = row.get("Publishers")
        if (
            row.get("Service") != "db"
            or str(row.get("State", "")).casefold() != "running"
            or str(row.get("Health", "")).casefold() != "healthy"
            or not isinstance(container_id, str)
            or not container_id
            or not isinstance(publishers, list)
            or not any(
                publisher.get("URL") == "127.0.0.1"
                and int(publisher.get("TargetPort", 0)) == 3306
                and int(publisher.get("PublishedPort", 0)) == expected_database_port
                and str(publisher.get("Protocol", "")).casefold() == "tcp"
                for publisher in publishers
                if isinstance(publisher, dict)
            )
        ):
            raise ValueError("the primary database service is not healthy on its configured loopback port")

        inspected = _run(
            [
                "docker",
                "inspect",
                "--format",
                "{{json .Config.Labels}}|{{.State.Status}}|{{.State.Health.Status}}|{{json .NetworkSettings.Ports}}",
                container_id,
            ],
            resolved_root,
            timeout=30,
            env=environment,
        )
        if inspected.returncode != 0:
            raise ValueError("the primary database container identity is unavailable")
        labels_text, status, health, ports_text = inspected.stdout.strip().split("|", 3)
        labels = json.loads(labels_text)
        ports = json.loads(ports_text)
        if not isinstance(labels, dict) or not isinstance(ports, dict):
            raise ValueError("the primary database container identity is malformed")
        config_files = labels.get("com.docker.compose.project.config_files")
        bindings = ports.get("3306/tcp", [])
        if not isinstance(config_files, str) or not isinstance(bindings, list):
            raise ValueError("the primary database container identity is incomplete")
        configured_files = [
            Path(value.strip()).resolve()
            for value in config_files.split(",")
        ]
        if (
            labels.get("com.docker.compose.project") != expected_project_name
            or labels.get("com.docker.compose.service") != "db"
            or Path(labels.get("com.docker.compose.project.working_dir", "")).resolve()
            != resolved_root
            or compose_path.resolve() not in configured_files
            or status.casefold() != "running"
            or health.casefold() != "healthy"
            or not any(
                binding.get("HostIp") == "127.0.0.1"
                and int(binding.get("HostPort", 0)) == expected_database_port
                for binding in bindings
                if isinstance(binding, dict)
            )
        ):
            raise ValueError("the live database container does not match the primary checkout")
    except (KeyError, TypeError, ValueError, json.JSONDecodeError, OSError) as error:
        raise WorktreeEnvironmentError(
            "The primary checkout database container is missing, unhealthy, or mismatched; refusing test-schema access"
        ) from error


def primary_database_process_overrides_match(
    root: Path, process_environment: dict[str, str]
) -> bool:
    """Compare inherited DB overrides without returning or logging their values."""
    try:
        expected = _parse_env(_env_path(root))
        return all(
            key not in process_environment or process_environment[key] == expected.get(key)
            for key in ("DB_NAME", "DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD")
        )
    except (OSError, UnicodeError, TypeError, ValueError):
        return False


def worktree_database_name(root: Path) -> str:
    """Return the database identity derived from this registered Git worktree."""
    return str(_identity(root)["database_name"])


def worktree_python_environment(
    root: Path, *, include_openrouter_fallback: bool = False
) -> dict[str, str]:
    """Build the scrubbed generated environment for a worktree child process."""
    return _worktree_python_environment(
        root, include_openrouter_fallback=include_openrouter_fallback
    )


def _require_mysql_client_tools() -> None:
    missing_mysql_clients = [
        executable for executable in ("mysql", "mysqldump")
        if shutil.which(executable) is None
    ]
    if missing_mysql_clients:
        missing = ", ".join(missing_mysql_clients)
        raise WorktreeEnvironmentError(
            f"MySQL client tools are missing from PATH: {missing}. "
            "Install MySQL 8.4 client tools and add their bin directory to PATH; "
            "Django needs mysql and mysqldump to clone parallel test databases."
        )


def setup_worktree(root: Path, *, quiet: bool = False) -> None:
    _require_mysql_client_tools()
    identity = _identity(root)
    manifest = _load_verified_environment(root)
    cleanup_incomplete_setup = (
        manifest is None or manifest.get("setup_state") == "starting"
    )
    needs_ready_mark = manifest is None or manifest.get("setup_state") != "ready"
    if manifest is None:
        manifest = _new_environment(root, identity)
    elif manifest.get("setup_state") == "starting":
        # A prior setup process exited before declaring this generated DB ready.
        # Its project identity is verified above, so only that incomplete project
        # and its volumes are eligible for recovery cleanup.
        _cleanup_incomplete_setup(root, manifest)

    # The worktree owns this generated .env. Keep its database on the portable
    # InnoDB I/O path even when the environment predates this helper setting.
    _update_env_values(_env_path(root), {"MYSQL_INNODB_USE_NATIVE_AIO": "OFF"})

    try:
        started = _compose(root, manifest, "up", "-d", "db")
        if started.returncode != 0 and _is_port_collision(started):
            manifest = _reallocate_database_port(root, manifest)
            started = _compose(root, manifest, "up", "-d", "db")
        if started.returncode != 0:
            _raise_compose_error(started, "database startup")
        _wait_for_database(root, manifest)

        python = _venv_python(root)
        if not python.is_file():
            raise WorktreeEnvironmentError(
                "The worktree .venv is missing; run install-deps before worktree-setup"
            )
        migrated = _run(
            [str(python), "manage.py", "migrate", "--noinput"],
            root,
            timeout=300,
            env=_managed_environment(root),
        )
        if migrated.returncode != 0:
            raise WorktreeEnvironmentError(
                "Could not apply migrations to this isolated worktree database"
            )
        _grant_test_database_privileges(root, manifest)
    except WorktreeEnvironmentError as error:
        if cleanup_incomplete_setup:
            try:
                _cleanup_incomplete_setup(root, manifest)
            except WorktreeEnvironmentError as cleanup_error:
                raise WorktreeEnvironmentError(
                    f"{error}; automatic cleanup also failed: {cleanup_error}"
                ) from error
        raise
    if needs_ready_mark:
        manifest = {**manifest, "setup_state": "ready"}
        _write_manifest(root, manifest)
    if not quiet:
        print(
            f"Prepared isolated worktree database project {manifest['compose_project_name']} on 127.0.0.1:{manifest['database_port']}"
        )


def remove_worktree_resources(root: Path, target_root: Path, apply: bool) -> None:
    resolved_target = target_root.resolve()
    if resolved_target != root.resolve():
        raise WorktreeEnvironmentError(
            "Cleanup target does not match the command bus worktree root"
        )
    if resolved_target not in _registered_worktree_paths(root):
        raise WorktreeEnvironmentError("Cleanup target is not a registered worktree")

    manifest = _load_verified_environment(root)
    if manifest is None:
        print("No managed Survival Simulator worktree environment is recorded")
        return
    if not apply:
        print(
            f"Verified cleanup target: {manifest['compose_project_name']} (database {manifest['database_name']}, port {manifest['database_port']})"
        )
        return

    stopped = _compose(root, manifest, "down", "--volumes", "--remove-orphans")
    if stopped.returncode != 0:
        _raise_compose_error(stopped, "verified worktree teardown")
    print(
        f"Removed verified worktree Compose project {manifest['compose_project_name']} and its volumes"
    )
