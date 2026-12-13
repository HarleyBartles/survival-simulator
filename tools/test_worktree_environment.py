from __future__ import annotations

import json
from pathlib import Path
from subprocess import CompletedProcess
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
    monkeypatch.setattr(lifecycle, "_identity", lambda _: identity)
    monkeypatch.setattr(
        lifecycle, "_allocate_ports", lambda count: [43101, 43102, 43103][:count]
    )
    return root, identity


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
