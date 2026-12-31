from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import subprocess
from subprocess import CompletedProcess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tools import worktree_environment as lifecycle


@pytest.fixture
def worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, dict[str, object]]:
    root = tmp_path / "worktree"
    root.mkdir()
    (root / ".env.example").write_text(
        "DJANGO_SECRET_KEY=replace-me\nDB_NAME=example\nDB_USER=example\nDB_PASSWORD=replace-me\n"
        "DB_HOST=127.0.0.1\nDB_PORT=33336\nMYSQL_ROOT_PASSWORD=replace-me\n"
        "OPENROUTER_API_KEY=should-not-copy\nTYPESAFE_API_KEY=should-not-copy\nJEV_API_KEY=should-not-copy\n",
        encoding="utf-8",
    )
    identity = {
        "format_version": 1,
        "worktree_root": str(root.resolve()),
        "git_common_dir": str((tmp_path / "repo.git").resolve()),
        "compose_project_name": "survival-simulator-wt-test1234567890",
        "database_name": "survival_simulator_wt_test1234567890",
        "database_user": "sim_wt_test1234567890",
    }
    monkeypatch.setattr(
        lifecycle.shutil, "which", lambda executable: f"/mysql-client/{executable}"
    )
    monkeypatch.setattr(lifecycle, "_identity", lambda _: identity)
    monkeypatch.setattr(
        lifecycle, "_registered_worktree_paths", lambda _: {root.resolve()}
    )
    monkeypatch.setattr(
        lifecycle,
        "_allocate_ports",
        lambda count=1, excluded=None: [
            port
            for port in (43101, 43102, 43103, 43104, 43105, 43106)
            if port not in (excluded or set())
        ][:count],
    )
    return root, identity


def test_setup_requires_mysql_client_tools_before_touching_worktree_resources(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _identity = worktree
    compose = Mock(side_effect=AssertionError("must fail before starting Compose"))
    monkeypatch.setattr(lifecycle.shutil, "which", lambda _executable: None)
    monkeypatch.setattr(lifecycle, "_compose", compose)

    with pytest.raises(
        lifecycle.WorktreeEnvironmentError,
        match="MySQL client tools are missing from PATH: mysql, mysqldump",
    ):
        lifecycle.setup_worktree(root)

    compose.assert_not_called()
    assert not (root / ".env").exists()
    assert not (root / ".worktree-local.json").exists()


def test_bootstrap_requires_mysql_client_tools_before_installing_dependencies(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _identity = worktree
    install = Mock()
    setup = Mock()
    monkeypatch.setattr(lifecycle.shutil, "which", lambda _executable: None)
    monkeypatch.setattr(lifecycle, "install_dependencies", install)
    monkeypatch.setattr(lifecycle, "setup_worktree", setup)

    with pytest.raises(
        lifecycle.WorktreeEnvironmentError,
        match="MySQL client tools are missing from PATH: mysql, mysqldump",
    ):
        lifecycle.bootstrap_worktree(root)

    install.assert_not_called()
    setup.assert_not_called()


def test_new_environment_generates_private_credentials_and_distinct_ports(
    worktree: tuple[Path, dict[str, object]],
) -> None:
    root, identity = worktree
    manifest = lifecycle._new_environment(root, identity)
    values = lifecycle._parse_env(root / ".env")

    assert values["DJANGO_SECRET_KEY"] != "replace-me"
    assert values["DB_PASSWORD"] != "replace-me"
    assert values["MYSQL_ROOT_PASSWORD"] != "replace-me"
    assert values["OPENROUTER_API_KEY"] == ""
    assert values["TYPESAFE_API_KEY"] == ""
    assert values["JEV_API_KEY"] == ""
    assert values["MYSQL_INNODB_USE_NATIVE_AIO"] == "OFF"
    assert [manifest[key] for key in ("database_port", "django_port", "vite_port")] == [
        43101,
        43102,
        43103,
    ]
    assert values["VITE_API_TARGET"] == "http://127.0.0.1:43102"
    assert (
        json.loads((root / ".worktree-local.json").read_text(encoding="utf-8"))
        == manifest
    )


def test_primary_checkout_environment_uses_existing_env_and_compose_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "survival-simulator"
    root.mkdir()
    subprocess.run(["git", "init", "--quiet", str(root)], check=True)
    (root / ".env").write_text(
        "DB_NAME=survival_simulator_local\nDB_PORT=33337\nDB_USER=simulator\n"
        "DB_PASSWORD=private\n",
        encoding="utf-8",
    )
    (root / "compose.yaml").write_text("services: {db: {image: mysql:8.4}}\n", encoding="utf-8")
    original_run = lifecycle._run

    def fake_run(args, cwd, **kwargs):
        if args[:3] == ["docker", "compose", "--project-directory"]:
            return CompletedProcess(
                args=[], returncode=0,
                stdout=json.dumps({
                    "name": "survival-simulator",
                    "services": {"db": {
                        "environment": {"MYSQL_DATABASE": "survival_simulator_local"},
                        "ports": [{"published": "33337", "target": 3306}],
                    }},
                }),
                stderr="",
            )
        return original_run(args, cwd, **kwargs)

    monkeypatch.setattr(lifecycle, "_run", fake_run)

    values = lifecycle.verified_primary_checkout_environment(
        root,
        expected_database_name="survival_simulator_local",
        django_port=8011,
    )

    assert values == {
        "DB_NAME": "survival_simulator_local",
        "DB_PORT": "33337",
        "DJANGO_PORT": "8011",
        "COMPOSE_PROJECT_NAME": "survival-simulator",
    }
    assert "DB_PASSWORD" not in values


def test_primary_database_runtime_verifies_exact_healthy_container_and_port(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "survival-simulator"
    root.mkdir()
    (root / ".env").write_text(
        "DB_NAME=survival_simulator_local\nDB_PORT=33337\nDB_USER=simulator\nDB_PASSWORD=private\n",
        encoding="utf-8",
    )
    compose_path = root / "compose.yaml"
    compose_path.write_text("services: {db: {image: mysql:8.4}}\n", encoding="utf-8")
    labels = {
        "com.docker.compose.project": "survival-simulator",
        "com.docker.compose.service": "db",
        "com.docker.compose.project.working_dir": str(root.resolve()),
        "com.docker.compose.project.config_files": str(compose_path.resolve()),
    }
    inspect_output = "|".join(
        (
            json.dumps(labels),
            "running",
            "healthy",
            json.dumps({"3306/tcp": [{"HostIp": "127.0.0.1", "HostPort": "33337"}]}),
        )
    )

    def fake_run(args, cwd, **kwargs):
        if "ps" in args:
            return CompletedProcess(
                args=[],
                returncode=0,
                stdout=json.dumps(
                    {
                        "ID": "container-id",
                        "Service": "db",
                        "State": "running",
                        "Health": "healthy",
                        "Publishers": [{
                            "URL": "127.0.0.1",
                            "TargetPort": 3306,
                            "PublishedPort": 33337,
                            "Protocol": "tcp",
                        }],
                    }
                ),
                stderr="",
            )
        return CompletedProcess(args=[], returncode=0, stdout=inspect_output, stderr="")

    monkeypatch.setattr(lifecycle, "_run", fake_run)

    lifecycle.verify_primary_checkout_database_runtime(
        root,
        expected_project_name="survival-simulator",
        expected_database_port=33337,
    )


def test_primary_database_runtime_rejects_a_sibling_container_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "survival-simulator"
    root.mkdir()
    (root / ".env").write_text(
        "DB_NAME=survival_simulator_local\nDB_PORT=33337\nDB_USER=simulator\nDB_PASSWORD=private\n",
        encoding="utf-8",
    )
    compose_path = root / "compose.yaml"
    compose_path.write_text("services: {db: {image: mysql:8.4}}\n", encoding="utf-8")
    labels = {
        "com.docker.compose.project": "sibling-project",
        "com.docker.compose.service": "db",
        "com.docker.compose.project.working_dir": str(root.resolve()),
        "com.docker.compose.project.config_files": str(compose_path.resolve()),
    }
    inspect_output = "|".join(
        (
            json.dumps(labels),
            "running",
            "healthy",
            json.dumps({"3306/tcp": [{"HostIp": "127.0.0.1", "HostPort": "33337"}]}),
        )
    )

    def fake_run(args, cwd, **kwargs):
        if "ps" in args:
            return CompletedProcess(
                args=[],
                returncode=0,
                stdout=json.dumps(
                    {
                        "ID": "container-id",
                        "Service": "db",
                        "State": "running",
                        "Health": "healthy",
                        "Publishers": [{
                            "URL": "127.0.0.1",
                            "TargetPort": 3306,
                            "PublishedPort": 33337,
                            "Protocol": "tcp",
                        }],
                    }
                ),
                stderr="",
            )
        return CompletedProcess(args=[], returncode=0, stdout=inspect_output, stderr="")

    monkeypatch.setattr(lifecycle, "_run", fake_run)

    with pytest.raises(
        lifecycle.WorktreeEnvironmentError,
        match="missing, unhealthy, or mismatched",
    ):
        lifecycle.verify_primary_checkout_database_runtime(
            root,
            expected_project_name="survival-simulator",
            expected_database_port=33337,
        )


def test_primary_checkout_rejects_compose_configuration_that_targets_another_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "survival-simulator"
    root.mkdir()
    subprocess.run(["git", "init", "--quiet", str(root)], check=True)
    (root / ".env").write_text(
        "DB_NAME=survival_simulator_local\nDB_PORT=33337\nDB_USER=simulator\n"
        "DB_PASSWORD=private\n",
        encoding="utf-8",
    )
    (root / "compose.yaml").write_text("services: {db: {image: mysql:8.4}}\n", encoding="utf-8")
    original_run = lifecycle._run

    def fake_run(args, cwd, **kwargs):
        if args[:3] == ["docker", "compose", "--project-directory"]:
            return CompletedProcess(
                args=[], returncode=0,
                stdout=json.dumps({
                    "name": "survival-simulator",
                    "services": {"db": {
                        "environment": {"MYSQL_DATABASE": "other_database"},
                        "ports": [{"published": "33337", "target": 3306}],
                    }},
                }),
                stderr="",
            )
        return original_run(args, cwd, **kwargs)

    monkeypatch.setattr(lifecycle, "_run", fake_run)

    with pytest.raises(lifecycle.WorktreeEnvironmentError,
                       match=".env and Compose identity do not match"):
        lifecycle.verified_primary_checkout_environment(
            root, expected_database_name="survival_simulator_local", django_port=8011,
        )


def test_primary_checkout_rejects_linked_worktree_identity_before_reading_environment(
    tmp_path: Path,
) -> None:
    root = tmp_path / "linked-worktree"
    root.mkdir()
    (root / ".git").write_text("gitdir: ../repo.git/worktrees/linked-worktree\n", encoding="utf-8")

    with pytest.raises(lifecycle.WorktreeEnvironmentError,
                       match="not the primary Git checkout"):
        lifecycle.verified_primary_checkout_environment(
            root, expected_database_name="survival_simulator_local", django_port=8011,
        )


def test_primary_database_process_overrides_are_compared_without_returning_values(
    tmp_path: Path,
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / ".env").write_text(
        "DB_NAME=survival_simulator_local\nDB_HOST=127.0.0.1\nDB_PORT=33337\n"
        "DB_USER=simulator\nDB_PASSWORD=private\n",
        encoding="utf-8",
    )

    assert lifecycle.primary_database_process_overrides_match(root, {})
    assert lifecycle.primary_database_process_overrides_match(root, {
        "DB_NAME": "survival_simulator_local", "DB_HOST": "127.0.0.1",
        "DB_PORT": "33337", "DB_USER": "simulator", "DB_PASSWORD": "private",
    })
    assert not lifecycle.primary_database_process_overrides_match(root, {
        "DB_PASSWORD": "different-secret",
    })


def test_new_environment_reserves_ports_recorded_by_registered_sibling(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, identity = worktree
    sibling = root.parent / "sibling"
    sibling.mkdir()
    sibling_identity = {
        **identity,
        "worktree_root": str(sibling.resolve()),
        "compose_project_name": "survival-simulator-wt-sibling",
        "database_name": "survival_simulator_wt_sibling",
        "database_user": "sim_wt_sibling",
    }
    monkeypatch.setattr(
        lifecycle,
        "_identity",
        lambda candidate: identity
        if Path(candidate).resolve() == root.resolve()
        else sibling_identity,
    )
    (sibling / ".worktree-local.json").write_text(
        json.dumps(
            {
                **sibling_identity,
                "database_port": 43101,
                "django_port": 43102,
                "vite_port": 43103,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        lifecycle,
        "_registered_worktree_paths",
        lambda _: {root.resolve(), sibling.resolve()},
    )

    manifest = lifecycle._new_environment(root, identity)

    assert {
        manifest["database_port"],
        manifest["django_port"],
        manifest["vite_port"],
    }.isdisjoint({43101, 43102, 43103})


def test_new_environment_refuses_ports_when_sibling_marker_is_invalid(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _ = worktree
    sibling = root.parent / "sibling"
    sibling.mkdir()
    (sibling / ".worktree-local.json").write_text("{broken", encoding="utf-8")
    monkeypatch.setattr(
        lifecycle,
        "_registered_worktree_paths",
        lambda _: {root.resolve(), sibling.resolve()},
    )
    allocate = Mock(side_effect=AssertionError("ports must not be allocated"))
    monkeypatch.setattr(lifecycle, "_allocate_ports", allocate)

    with pytest.raises(
        lifecycle.WorktreeEnvironmentError,
        match="registered sibling worktree.*invalid environment marker",
    ):
        lifecycle._new_environment(root, lifecycle._identity(root))

    allocate.assert_not_called()


def test_new_environment_preserves_existing_env_and_marker(
    worktree: tuple[Path, dict[str, object]],
) -> None:
    root, identity = worktree
    existing_env = "operator-owned environment\n"
    existing_marker = "operator-owned marker\n"
    (root / ".env").write_text(existing_env, encoding="utf-8")
    (root / ".worktree-local.json").write_text(existing_marker, encoding="utf-8")

    with pytest.raises(lifecycle.WorktreeEnvironmentError, match="preserving both"):
        lifecycle._new_environment(root, identity)

    assert (root / ".env").read_text(encoding="utf-8") == existing_env
    assert (root / ".worktree-local.json").read_text(
        encoding="utf-8"
    ) == existing_marker


def test_verified_environment_rejects_marker_for_another_worktree(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, identity = worktree
    lifecycle._new_environment(root, identity)
    foreign = {**identity, "worktree_root": str(root / "other")}
    (root / ".worktree-local.json").write_text(json.dumps(foreign), encoding="utf-8")

    with pytest.raises(lifecycle.WorktreeEnvironmentError, match="ownership mismatch"):
        lifecycle._load_verified_environment(root)


def test_cleanup_check_is_read_only_and_apply_targets_only_verified_compose_project(
    worktree: tuple[Path, dict[str, object]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, identity = worktree
    lifecycle._new_environment(root, identity)
    monkeypatch.setattr(
        lifecycle, "_registered_worktree_paths", lambda _: {root.resolve()}
    )
    calls: list[list[str]] = []

    def compose(
        _root: Path, manifest: dict[str, object], *args: str
    ) -> CompletedProcess[str]:
        calls.append([str(manifest["compose_project_name"]), *args])
        return CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(lifecycle, "_compose", compose)
    lifecycle.remove_worktree_resources(root, root, apply=False)
    assert calls == []
    assert identity["compose_project_name"] in capsys.readouterr().out

    lifecycle.remove_worktree_resources(root, root, apply=True)
    assert calls == [
        [str(identity["compose_project_name"]), "down", "--volumes", "--remove-orphans"]
    ]


def test_cleanup_refuses_unregistered_target_before_compose(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, identity = worktree
    lifecycle._new_environment(root, identity)
    monkeypatch.setattr(lifecycle, "_registered_worktree_paths", lambda _: set())
    monkeypatch.setattr(
        lifecycle,
        "_compose",
        lambda *_: pytest.fail("unregistered cleanup must not invoke Compose"),
    )

    with pytest.raises(
        lifecycle.WorktreeEnvironmentError, match="not a registered worktree"
    ):
        lifecycle.remove_worktree_resources(root, root, apply=True)


def test_command_bus_dispatches_worktree_cleanup_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from tools import run

    remove = Mock()
    monkeypatch.setattr(run, "remove_worktree_resources", remove)
    target = tmp_path / "target"

    assert run.main(["worktree-remove", "--check", "--worktree-root", str(target)]) == 0
    assert run.main(["worktree-remove", "--apply", "--worktree-root", str(target)]) == 0
    calls = [call.args for call in remove.call_args_list]
    assert [(target_root, apply) for _, target_root, apply in calls] == [
        (target, False),
        (target, True),
    ]


def test_command_bus_dispatches_bootstrap_and_worktree_python_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tools import run

    bootstrap = Mock()
    python = Mock(return_value=7)
    monkeypatch.setattr(run, "bootstrap_worktree", bootstrap)
    monkeypatch.setattr(run, "run_worktree_python", python)
    root = Path(run.__file__).resolve().parents[1]

    assert run.main(["worktree-bootstrap", "--apply"]) == 0
    assert run.main(["worktree-python", "--", "manage.py", "test", "world"]) == 7
    bootstrap.assert_called_once_with(root)
    args = python.call_args.args
    assert args[0] == root
    assert args[1] == ["manage.py", "test", "world"]


def test_test_database_sql_grants_only_the_derived_test_schema() -> None:
    sql = lifecycle._test_database_sql(
        "survival_simulator_wt_1234567890", "sim_wt_1234567890"
    )

    assert sql == (
        "GRANT ALL PRIVILEGES ON `test\\_survival\\_simulator\\_wt\\_1234567890`.* TO 'sim_wt_1234567890'@'%';\n"
        "GRANT ALL PRIVILEGES ON `test\\_survival\\_simulator\\_wt\\_1234567890\\_%`.* TO 'sim_wt_1234567890'@'%';"
    )
    assert "CREATE DATABASE" not in sql
    assert "DROP DATABASE" not in sql
    assert len(sql.splitlines()) == 2


@pytest.mark.parametrize(
    ("database_name", "database_user"),
    [("other-db", "sim_user"), ("db" * 40, "sim_user"), ("safe_db", "bad'user")],
)
def test_test_database_sql_rejects_untrusted_identifiers(database_name: str, database_user: str) -> None:
    with pytest.raises(lifecycle.WorktreeEnvironmentError, match="database identity"):
        lifecycle._test_database_sql(database_name, database_user)


def test_bootstrap_installs_dependencies_before_environment_setup(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _identity = worktree
    calls: list[str] = []
    monkeypatch.setattr(lifecycle, "install_dependencies", lambda _root: calls.append("deps"))
    monkeypatch.setattr(lifecycle, "setup_worktree", lambda _root: calls.append("setup"))

    lifecycle.bootstrap_worktree(root)
    assert calls == ["deps", "setup"]


def test_worktree_python_uses_verified_venv_and_generated_environment(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, identity = worktree
    manifest = lifecycle._new_environment(root, identity)
    manifest["setup_state"] = "ready"
    lifecycle._write_manifest(root, manifest)
    python = lifecycle._venv_python(root)
    python.parent.mkdir(parents=True)
    python.touch()
    monkeypatch.setattr(lifecycle, "_registered_worktree_paths", lambda _: {root.resolve()})
    monkeypatch.setenv("DJANGO_SECRET_KEY", "wrong-ambient-secret")
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated-ambient-provider-secret")
    monkeypatch.setenv("OPENROUTER_API_KEY", "ambient-openrouter-secret")
    observed: dict[str, object] = {}

    def run(args, **kwargs):
        observed["args"] = args
        observed.update(kwargs)
        return CompletedProcess(args, 0)

    monkeypatch.setattr(lifecycle.subprocess, "run", run)
    assert lifecycle.run_worktree_python(root, ["manage.py", "check"]) == 0
    assert observed["args"] == [str(python), "manage.py", "check"]
    assert observed["cwd"] == root
    assert observed["env"]["DJANGO_SECRET_KEY"] == lifecycle._parse_env(root / ".env")["DJANGO_SECRET_KEY"]
    assert observed["env"].get("OPENAI_API_KEY") is None
    assert "OPENROUTER_API_KEY" not in observed["env"]
    assert observed["env"]["PATH"] == os.environ["PATH"]


def test_worktree_runserver_can_inherit_only_openrouter_fallback(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, identity = worktree
    manifest = lifecycle._new_environment(root, identity)
    manifest["setup_state"] = "ready"
    lifecycle._write_manifest(root, manifest)
    python = lifecycle._venv_python(root)
    python.parent.mkdir(parents=True)
    python.touch()
    monkeypatch.setattr(lifecycle, "_registered_worktree_paths", lambda _: {root.resolve()})
    monkeypatch.setenv("OPENROUTER_API_KEY", "ambient-openrouter-secret")
    monkeypatch.setenv("TYPESAFE_API_KEY", "ambient-typesafe-secret")
    monkeypatch.delenv("JEV_API_KEY", raising=False)
    observed: dict[str, object] = {}

    def run(args, **kwargs):
        observed["args"] = args
        observed.update(kwargs)
        return CompletedProcess(args, 0)

    monkeypatch.setattr(lifecycle.subprocess, "run", run)
    assert lifecycle.run_worktree_python(
        root,
        ["manage.py", "runserver", "127.0.0.1:43102"],
    ) == 0
    child_environment = observed["env"]
    assert child_environment["OPENROUTER_API_KEY"] == "ambient-openrouter-secret"
    assert "TYPESAFE_API_KEY" not in child_environment
    assert "JEV_API_KEY" not in child_environment
    assert lifecycle._parse_env(root / ".env")["OPENROUTER_API_KEY"] == ""


def test_worktree_runtime_worker_can_inherit_only_openrouter_fallback(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, identity = worktree
    manifest = lifecycle._new_environment(root, identity)
    manifest["setup_state"] = "ready"
    lifecycle._write_manifest(root, manifest)
    python = lifecycle._venv_python(root)
    python.parent.mkdir(parents=True)
    python.touch()
    monkeypatch.setattr(lifecycle, "_registered_worktree_paths", lambda _: {root.resolve()})
    monkeypatch.setenv("OPENROUTER_API_KEY", "ambient-openrouter-secret")
    monkeypatch.setenv("TYPESAFE_API_KEY", "ambient-typesafe-secret")
    monkeypatch.delenv("JEV_API_KEY", raising=False)
    observed: dict[str, object] = {}

    def run(args, **kwargs):
        observed.update(kwargs)
        return CompletedProcess(args, 0)

    monkeypatch.setattr(lifecycle.subprocess, "run", run)
    assert lifecycle.run_worktree_python(
        root, ["manage.py", "run_runtime_worker", "--poll-seconds", "0.25"],
    ) == 0
    child_environment = observed["env"]
    assert child_environment["OPENROUTER_API_KEY"] == "ambient-openrouter-secret"
    assert "TYPESAFE_API_KEY" not in child_environment
    assert "JEV_API_KEY" not in child_environment
    assert lifecycle._parse_env(root / ".env")["OPENROUTER_API_KEY"] == ""


@pytest.mark.parametrize("command", [
    ["manage.py", "runserver", "127.0.0.1:43102"],
    ["manage.py", "run_runtime_worker"],
])
def test_worktree_hosted_fallback_comes_from_credential_manager_for_api_and_worker(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch,
    command: list[str],
) -> None:
    root, identity = worktree
    manifest = lifecycle._new_environment(root, identity)
    manifest["setup_state"] = "ready"
    lifecycle._write_manifest(root, manifest)
    python = lifecycle._venv_python(root)
    python.parent.mkdir(parents=True)
    python.touch()
    monkeypatch.setattr(lifecycle, "_registered_worktree_paths", lambda _: {root.resolve()})
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("JEV_API_KEY", raising=False)
    monkeypatch.setattr(
        lifecycle, "_read_openrouter_credential", lambda: "credential-manager-value",
        raising=False,
    )
    observed: dict[str, object] = {}

    def run(args, **kwargs):
        observed["args"] = args
        observed.update(kwargs)
        return CompletedProcess(args, 0)

    monkeypatch.setattr(lifecycle.subprocess, "run", run)
    assert lifecycle.run_worktree_python(root, command) == 0
    assert observed["env"]["OPENROUTER_API_KEY"] == "credential-manager-value"
    assert "credential-manager-value" not in str(observed["args"])
    assert lifecycle._parse_env(root / ".env")["OPENROUTER_API_KEY"] == ""


@pytest.mark.parametrize("route", ["typesafe", "OpenRouter"])
def test_non_openrouter_or_invalid_route_never_reads_or_receives_openrouter_credential(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch,
    route: str,
) -> None:
    root, identity = worktree
    manifest = lifecycle._new_environment(root, identity)
    manifest["setup_state"] = "ready"
    lifecycle._write_manifest(root, manifest)
    env_path = root / ".env"
    env_path.write_text(
        env_path.read_text(encoding="utf-8").replace(
            "DJANGO_SECRET_KEY=", f"JEV_ROUTE={route}\nOPENROUTER_API_KEY=stale-value\n"
            "DJANGO_SECRET_KEY=",
            1,
        ),
        encoding="utf-8",
    )
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    monkeypatch.delenv("JEV_API_KEY", raising=False)
    monkeypatch.delenv("JEV_ROUTE", raising=False)
    if route == "typesafe":
        monkeypatch.setenv("TYPESAFE_API_KEY", "mock-typesafe-value")
    read_credential = Mock(side_effect=AssertionError("wrong route must not read WCM"))
    monkeypatch.setattr(lifecycle, "_read_openrouter_credential", read_credential, raising=False)

    child = lifecycle._worktree_python_environment(root, include_openrouter_fallback=True)

    assert child["JEV_ROUTE"] == route
    assert child.get("OPENROUTER_API_KEY") is None
    if route == "typesafe":
        assert child["TYPESAFE_API_KEY"] == "mock-typesafe-value"
    else:
        assert child.get("TYPESAFE_API_KEY") is None
    read_credential.assert_not_called()


def test_missing_credential_leaves_openrouter_fallback_unconfigured(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, identity = worktree
    lifecycle._new_environment(root, identity)
    env_path = root / ".env"
    env_path.write_text(
        env_path.read_text(encoding="utf-8").replace(
            "DJANGO_SECRET_KEY=", "OPENROUTER_API_KEY=stale-file-value\nDJANGO_SECRET_KEY=", 1,
        ),
        encoding="utf-8",
    )
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(lifecycle, "_read_openrouter_credential", lambda: None, raising=False)

    child = lifecycle._worktree_python_environment(root, include_openrouter_fallback=True)

    assert "OPENROUTER_API_KEY" not in child
    assert child.get("JEV_ROUTE", "openrouter") == "openrouter"


def test_unrelated_worktree_commands_do_not_attempt_credential_lookup(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, identity = worktree
    lifecycle._new_environment(root, identity)
    read_credential = Mock(side_effect=AssertionError("unrelated command queried WCM"))
    monkeypatch.setattr(lifecycle, "_read_openrouter_credential", read_credential, raising=False)

    class TrackingEnvironment(dict):
        def __init__(self, values):
            super().__init__(values)
            self.secret_reads: list[str] = []

        def get(self, key, default=None):
            if key in {"OPENROUTER_API_KEY", "TYPESAFE_API_KEY", "JEV_API_KEY"}:
                self.secret_reads.append(key)
            return super().get(key, default)

        def items(self):
            for key, value in super().items():
                if key in {"OPENROUTER_API_KEY", "TYPESAFE_API_KEY", "JEV_API_KEY"}:
                    self.secret_reads.append(key)
                yield key, value

    parent_environment = TrackingEnvironment({
        "PATH": "C:/safe/path", "OPENROUTER_API_KEY": "mock-ambient-value",
    })
    monkeypatch.setattr(lifecycle.os, "environ", parent_environment)

    child = lifecycle._worktree_python_environment(root)

    assert child.get("OPENROUTER_API_KEY", "") == ""
    assert parent_environment.secret_reads == []
    read_credential.assert_not_called()


def test_unrelated_commands_never_receive_provider_secrets_from_env_file(
    worktree: tuple[Path, dict[str, object]],
) -> None:
    root, identity = worktree
    lifecycle._new_environment(root, identity)
    env_path = root / ".env"
    env_path.write_text(
        env_path.read_text(encoding="utf-8").replace(
            "DJANGO_SECRET_KEY=",
            "OPENROUTER_API_KEY=file-openrouter-value\n"
            "TYPESAFE_API_KEY=file-typesafe-value\n"
            "JEV_API_KEY=file-shared-value\nDJANGO_SECRET_KEY=",
            1,
        ),
        encoding="utf-8",
    )

    child = lifecycle._worktree_python_environment(root)

    assert not {"OPENROUTER_API_KEY", "TYPESAFE_API_KEY", "JEV_API_KEY"} & child.keys()


def test_windows_credential_read_decodes_and_frees_the_generic_credential(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FileTime(ctypes.Structure):
        _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_uint32)]

    class Credential(ctypes.Structure):
        _fields_ = [
            ("flags", ctypes.c_uint32), ("credential_type", ctypes.c_uint32),
            ("target_name", ctypes.c_void_p), ("comment", ctypes.c_void_p),
            ("last_written", FileTime), ("credential_blob_size", ctypes.c_uint32),
            ("credential_blob", ctypes.c_void_p), ("persist", ctypes.c_uint32),
            ("attribute_count", ctypes.c_uint32), ("attributes", ctypes.c_void_p),
            ("target_alias", ctypes.c_void_p), ("user_name", ctypes.c_void_p),
        ]

    token_bytes = "mock-token".encode("utf-16-le")
    blob = ctypes.create_string_buffer(token_bytes, len(token_bytes))
    native = Credential()
    native.credential_blob_size = len(token_bytes)
    native.credential_blob = ctypes.addressof(blob)
    target_calls: list[str] = []
    freed: list[int] = []

    class Function:
        def __init__(self, callback):
            self.callback = callback

        def __call__(self, *args):
            return self.callback(*args)

    def read(target, credential_type, flags, out_pointer):
        target_calls.append(target)
        assert credential_type == 1 and flags == 0
        ctypes.cast(out_pointer, ctypes.POINTER(ctypes.c_void_p)).contents.value = (
            ctypes.addressof(native)
        )
        return 1

    dll = SimpleNamespace(
        CredReadW=Function(read),
        CredFree=Function(lambda pointer: freed.append(pointer.value)),
    )
    monkeypatch.setattr(lifecycle.os, "name", "nt")
    monkeypatch.setattr(lifecycle.ctypes, "WinDLL", lambda *_args, **_kwargs: dll,
                        raising=False)

    credential = lifecycle._read_openrouter_credential()

    assert target_calls == ["openrouter:api"]
    assert credential == "mock-token"
    assert freed == [ctypes.addressof(native)]
    assert blob.raw == b"\x00" * len(token_bytes)


def test_missing_windows_credential_is_a_normal_absent_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Function:
        def __init__(self, callback):
            self.callback = callback

        def __call__(self, *args):
            return self.callback(*args)

    freed: list[object] = []
    dll = SimpleNamespace(
        CredReadW=Function(lambda *_args: 0),
        CredFree=Function(lambda pointer: freed.append(pointer)),
    )
    monkeypatch.setattr(lifecycle.os, "name", "nt")
    monkeypatch.setattr(lifecycle.ctypes, "WinDLL", lambda *_args, **_kwargs: dll,
                        raising=False)

    assert lifecycle._read_openrouter_credential() is None
    assert not freed


@pytest.mark.parametrize("command", [
    ["manage.py", "test", "world"],
    ["manage.py", "check"],
])
def test_worktree_tests_and_checks_do_not_inherit_openrouter_fallback(
    worktree: tuple[Path, dict[str, object]],
    monkeypatch: pytest.MonkeyPatch,
    command: list[str],
) -> None:
    root, identity = worktree
    manifest = lifecycle._new_environment(root, identity)
    manifest["setup_state"] = "ready"
    lifecycle._write_manifest(root, manifest)
    python = lifecycle._venv_python(root)
    python.parent.mkdir(parents=True)
    python.touch()
    monkeypatch.setattr(lifecycle, "_registered_worktree_paths", lambda _: {root.resolve()})
    monkeypatch.setenv("OPENROUTER_API_KEY", "ambient-openrouter-secret")
    observed: dict[str, object] = {}

    def run(args, **kwargs):
        observed.update(kwargs)
        return CompletedProcess(args, 0)

    monkeypatch.setattr(lifecycle.subprocess, "run", run)
    assert lifecycle.run_worktree_python(root, command) == 0
    assert "OPENROUTER_API_KEY" not in observed["env"]


def test_worktree_python_refuses_unprepared_environment(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, identity = worktree
    lifecycle._new_environment(root, identity)
    manifest = json.loads((root / ".worktree-local.json").read_text(encoding="utf-8"))
    assert manifest["setup_state"] == "starting"
    monkeypatch.setattr(lifecycle, "_registered_worktree_paths", lambda _: {root.resolve()})
    monkeypatch.setattr(lifecycle.subprocess, "run", Mock(side_effect=AssertionError("must refuse before spawning")))

    with pytest.raises(lifecycle.WorktreeEnvironmentError, match="not ready"):
        lifecycle.run_worktree_python(root, ["manage.py", "check"])


def test_compose_and_migrations_ignore_conflicting_ambient_database_settings(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _ = worktree
    lifecycle._new_environment(root, lifecycle._identity(root))
    python = lifecycle._venv_python(root)
    python.parent.mkdir(parents=True)
    python.touch()
    monkeypatch.setenv("DB_NAME", "unrelated_database")
    monkeypatch.setenv("DB_USER", "unrelated_user")
    monkeypatch.setenv("DB_PASSWORD", "unrelated_password")
    monkeypatch.setenv("DB_HOST", "unrelated.host")
    monkeypatch.setenv("DB_PORT", "64000")
    monkeypatch.setenv("DJANGO_SECRET_KEY", "unrelated_secret")
    monkeypatch.setenv("DJANGO_SETTINGS_MODULE", "unrelated.settings")
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "unrelated_project")
    child_environments: list[dict[str, str]] = []

    def run(_args, _cwd, timeout=None, env=None):
        assert timeout is not None
        assert env is not None
        child_environments.append(env)
        return CompletedProcess(_args, 0, "", "")

    monkeypatch.setattr(lifecycle, "_run", run)
    monkeypatch.setattr(lifecycle, "_wait_for_database", lambda *_: None)
    lifecycle.setup_worktree(root)
    generated = lifecycle._parse_env(root / ".env")

    assert len(child_environments) == 6
    for child in child_environments:
        for key in (
            "DB_NAME",
            "DB_USER",
            "DB_PASSWORD",
            "DB_HOST",
            "DB_PORT",
            "DJANGO_SECRET_KEY",
        ):
            assert child[key] == generated[key]
        assert child["COMPOSE_PROJECT_NAME"] == generated["COMPOSE_PROJECT_NAME"]
        assert child["MYSQL_INNODB_USE_NATIVE_AIO"] == "OFF"
        assert "DJANGO_SETTINGS_MODULE" not in child


def test_setup_grants_test_schema_privileges_after_migrating_app_database(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _identity = worktree
    python = lifecycle._venv_python(root)
    python.parent.mkdir(parents=True)
    python.touch()
    operations: list[tuple[str, str]] = []

    def compose(_root: Path, _manifest: dict[str, object], *args: str) -> CompletedProcess[str]:
        if args[:3] == ("exec", "-T", "db"):
            operations.append(("grant", args[-1]))
        else:
            operations.append(("compose", args[0]))
        return CompletedProcess(args, 0, "", "")

    def run(args, _cwd, timeout=None, env=None):
        operations.append(("migrate", ""))
        return CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(lifecycle, "_compose", compose)
    monkeypatch.setattr(lifecycle, "_wait_for_database", lambda *_: None)
    monkeypatch.setattr(lifecycle, "_run", run)

    lifecycle.setup_worktree(root)

    grant_index = next(index for index, item in enumerate(operations) if item[0] == "grant")
    migrate_index = next(index for index, item in enumerate(operations) if item[0] == "migrate")
    sql = operations[grant_index][1]
    assert migrate_index < grant_index
    assert sql.startswith("GRANT ALL PRIVILEGES ON `test\\_")
    assert "CREATE DATABASE" not in sql
    assert "DROP DATABASE" not in sql


def test_failed_first_setup_removes_only_its_incomplete_project_and_volume(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, identity = worktree
    python = lifecycle._venv_python(root)
    python.parent.mkdir(parents=True)
    python.touch()
    calls: list[tuple[str, ...]] = []

    def compose(_root: Path, manifest: dict[str, object], *args: str) -> CompletedProcess[str]:
        assert manifest["compose_project_name"] == identity["compose_project_name"]
        calls.append(args)
        return CompletedProcess(args, 0, "", "")

    def run(args, _cwd, timeout=None, env=None):
        if args[:3] == ["docker", "volume", "ls"]:
            return CompletedProcess(args, 0, "", "")
        raise AssertionError("migration must not run after database readiness fails")

    monkeypatch.setattr(lifecycle, "_compose", compose)
    monkeypatch.setattr(lifecycle, "_wait_for_database", Mock(side_effect=lifecycle.WorktreeEnvironmentError(
        "database startup failed"
    )))
    monkeypatch.setattr(lifecycle, "_run", run)

    with pytest.raises(lifecycle.WorktreeEnvironmentError, match="database startup failed"):
        lifecycle.setup_worktree(root)

    assert calls == [
        ("up", "-d", "db"),
        ("down", "--volumes", "--remove-orphans"),
        ("ps", "-aq"),
    ]
    marker = json.loads((root / ".worktree-local.json").read_text(encoding="utf-8"))
    assert marker["setup_state"] == "starting"
    assert (root / ".env").is_file()


def test_retry_cleans_a_stale_incomplete_project_before_starting_it_again(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, identity = worktree
    lifecycle._new_environment(root, lifecycle._identity(root))
    python = lifecycle._venv_python(root)
    python.parent.mkdir(parents=True)
    python.touch()
    calls: list[tuple[str, ...]] = []

    def compose(_root: Path, actual: dict[str, object], *args: str) -> CompletedProcess[str]:
        assert actual["compose_project_name"] == identity["compose_project_name"]
        calls.append(args)
        return CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(lifecycle, "_compose", compose)
    monkeypatch.setattr(lifecycle, "_wait_for_database", lambda *_: None)
    monkeypatch.setattr(
        lifecycle,
        "_run",
        lambda args, _cwd, timeout=None, env=None: CompletedProcess(args, 0, "", ""),
    )

    lifecycle.setup_worktree(root)

    assert calls[:3] == [
        ("down", "--volumes", "--remove-orphans"),
        ("ps", "-aq"),
        ("up", "-d", "db"),
    ]
    assert json.loads((root / ".worktree-local.json").read_text(encoding="utf-8"))["setup_state"] == "ready"


@pytest.mark.parametrize("collision_message", [
    "port is already allocated",
    "ports are not available: bind: Only one usage of each socket address "
    "(protocol/network address/port) is normally permitted",
])
def test_setup_reallocates_colliding_database_port_and_preserves_project_volume(
    worktree: tuple[Path, dict[str, object]], monkeypatch: pytest.MonkeyPatch,
    collision_message: str,
) -> None:
    root, identity = worktree
    allocations = iter(([43101, 43102, 43103], [43104]))
    monkeypatch.setattr(
        lifecycle,
        "_allocate_ports",
        lambda _count=1, excluded=None: next(allocations),
    )
    python = lifecycle._venv_python(root)
    python.parent.mkdir(parents=True)
    python.touch()
    calls: list[tuple[str, ...]] = []

    def compose(
        _root: Path, _manifest: dict[str, object], *args: str
    ) -> CompletedProcess[str]:
        calls.append(args)
        if args == ("up", "-d", "db") and calls.count(args) == 1:
            return CompletedProcess(args, 1, "", collision_message)
        if args == ("ps", "-aq"):
            cleanup_started = any(call and call[0] == "down" for call in calls[:-1])
            container = "" if cleanup_started else "partial-container"
            return CompletedProcess(args, 0, container, "")
        return CompletedProcess(args, 0, "", "")

    observed_manifest: list[dict[str, object]] = []
    monkeypatch.setattr(lifecycle, "_compose", compose)
    monkeypatch.setattr(
        lifecycle,
        "_wait_for_database",
        lambda _root, manifest: observed_manifest.append(manifest),
    )
    monkeypatch.setattr(
        lifecycle,
        "_run",
        lambda args, _cwd, timeout=None, env=None: CompletedProcess(args, 0, "", ""),
    )

    lifecycle.setup_worktree(root)

    manifest = json.loads((root / ".worktree-local.json").read_text(encoding="utf-8"))
    env = lifecycle._parse_env(root / ".env")
    assert manifest["database_port"] == 43104
    assert env["DB_PORT"] == "43104"
    assert observed_manifest == [
        {**identity, "database_port": 43104, "django_port": 43102, "vite_port": 43103,
         "setup_state": "starting"}
    ]
    assert ("down", "--remove-orphans") in calls
    assert all("--volumes" not in call for call in calls)


@pytest.mark.skipif(os.name == "nt", reason="Windows paths are case insensitive")
def test_case_distinct_worktrees_get_distinct_resource_identities(
    tmp_path: Path,
) -> None:
    repository = tmp_path / "source"
    repository.mkdir()

    def git(*args: str, cwd: Path = repository) -> str:
        import subprocess

        result = subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
        )
        return result.stdout.strip()

    git("init")
    git("config", "user.name", "Worktree Test")
    git("config", "user.email", "worktree-test@example.invalid")
    (repository / "README.md").write_text("test\n", encoding="utf-8")
    git("add", "README.md")
    git("commit", "-m", "base")
    upper = tmp_path / "CaseTree"
    lower = tmp_path / "casetree"
    git("worktree", "add", "-b", "case-upper", str(upper))
    git("worktree", "add", "-b", "case-lower", str(lower))

    assert (
        _identity_for_test(upper)["compose_project_name"]
        != _identity_for_test(lower)["compose_project_name"]
    )


def _identity_for_test(root: Path) -> dict[str, object]:
    return lifecycle._identity(root)
