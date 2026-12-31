from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.conf import settings
from django.test.runner import DiscoverRunner

from tools import test_schema_refresh as refresh
from tools.test_schema_refresh import (
    RefreshPlan,
    SchemaNames,
    SchemaRefreshError,
    SchemaState,
    derive_schema_names,
    schema_operation_lock,
)


class FakeConnection:
    alias = "default"

    def __init__(self, database_name: str, test_name: str | None = None):
        self.settings_dict = {
            "NAME": database_name,
            "HOST": "127.0.0.1",
            "PORT": "33336",
            "USER": "simulator",
            "TEST": {"NAME": test_name},
        }
        self.lock_connection = None

    def copy(self, alias=None):
        if alias and alias.endswith("_test_schema_lock") and self.lock_connection:
            return self.lock_connection
        clone = FakeConnection(self.settings_dict["NAME"], self.settings_dict["TEST"]["NAME"])
        clone.alias = alias or self.alias
        clone.settings_dict = {
            **self.settings_dict,
            "TEST": dict(self.settings_dict["TEST"]),
        }
        clone.creation = FakeCreation(clone)
        return clone


class FakeCreation:
    def __init__(self, connection):
        self.connection = connection

    def _get_test_db_name(self):
        explicit = self.connection.settings_dict["TEST"]["NAME"]
        return explicit or f"test_{self.connection.settings_dict['NAME']}"

    def get_test_db_clone_settings(self, suffix):
        return {
            **self.connection.settings_dict,
            "NAME": f"{self.connection.settings_dict['NAME']}_{suffix}",
        }


def test_clone_names_come_from_django_test_base_and_exact_numeric_suffixes():
    connection = FakeConnection("survival_simulator_local")
    connection.creation = FakeCreation(connection)

    target = derive_schema_names(connection, parallel=3)

    assert target.application_database == "survival_simulator_local"
    assert target.test_base == "test_survival_simulator_local"
    assert target.clones == (
        "test_survival_simulator_local_1",
        "test_survival_simulator_local_2",
        "test_survival_simulator_local_3",
    )


def test_parallel_one_uses_the_test_base_without_a_clone():
    connection = FakeConnection("survival_simulator_local")
    connection.creation = FakeCreation(connection)

    target = derive_schema_names(connection, parallel=1)

    assert target.test_base == "test_survival_simulator_local"
    assert target.clones == ()


def test_explicit_test_name_cannot_select_application_database():
    connection = FakeConnection("survival_simulator_local", "survival_simulator_local")
    connection.creation = FakeCreation(connection)

    with pytest.raises(SchemaRefreshError, match="application database"):
        derive_schema_names(connection, parallel=4)


def test_clone_collision_with_application_database_is_rejected():
    connection = FakeConnection("test_survival_simulator_local_1", "test_survival_simulator_local")
    connection.creation = FakeCreation(connection)

    with pytest.raises(SchemaRefreshError, match="application database"):
        derive_schema_names(connection, parallel=4)


def test_numeric_parallel_clone_collision_with_application_database_is_rejected():
    connection = FakeConnection("test_survival_simulator_local_2", "test_survival_simulator_local")
    connection.creation = FakeCreation(connection)

    with pytest.raises(SchemaRefreshError, match="application database"):
        derive_schema_names(connection, parallel=2)


def test_invalid_parallel_count_is_rejected_before_deriving_targets():
    connection = FakeConnection("survival_simulator_local")
    connection.creation = FakeCreation(connection)

    with pytest.raises(SchemaRefreshError, match="parallel worker count"):
        derive_schema_names(connection, parallel=0)


def test_refresh_lock_refuses_when_a_test_runner_already_owns_it():
    lock_connection = Mock()
    lock_cursor = Mock()
    lock_cursor.__enter__ = Mock(return_value=lock_cursor)
    lock_cursor.__exit__ = Mock(return_value=False)
    lock_cursor.fetchone.return_value = (0,)
    lock_connection.cursor.return_value = lock_cursor
    lock_connection.close = Mock()

    original = FakeConnection("survival_simulator_local")
    original.creation = FakeCreation(original)
    original.lock_connection = lock_connection

    with pytest.raises(SchemaRefreshError, match="another Django test operation"):
        with schema_operation_lock(original):
            pytest.fail("the busy lock must not enter the protected operation")

    lock_cursor.execute.assert_called_once()
    lock_connection.close.assert_called_once()


def test_refresh_lock_releases_dedicated_connection_after_operation():
    lock_connection = Mock()
    lock_cursor = Mock()
    lock_cursor.__enter__ = Mock(return_value=lock_cursor)
    lock_cursor.__exit__ = Mock(return_value=False)
    lock_cursor.fetchone.side_effect = [(1,), (1,)]
    lock_connection.cursor.return_value = lock_cursor
    lock_connection.close = Mock()

    original = FakeConnection("survival_simulator_local")
    original.creation = FakeCreation(original)
    original.lock_connection = lock_connection

    with schema_operation_lock(original):
        pass

    assert lock_cursor.execute.call_count == 2
    lock_connection.close.assert_called_once()


def test_apply_refuses_active_test_schema_before_migrating_or_cloning(monkeypatch):
    connection = object()
    plan = RefreshPlan(
        names=SchemaNames("survival_simulator_local", "test_survival_simulator_local", ("test_survival_simulator_local_1",)),
        database_alias="default",
        database_host="127.0.0.1",
        database_port="33336",
        server_uuid="local-server",
        base=SchemaState("test_survival_simulator_local", True),
        clones=(SchemaState("test_survival_simulator_local_1", True, ("0122_example",)),),
        active_schemas=("test_survival_simulator_local_1",),
    )
    migrate = Mock()
    monkeypatch.setattr(refresh, "call_command", migrate)

    with pytest.raises(SchemaRefreshError, match="active connections"):
        refresh.apply_refresh(connection, plan)

    migrate.assert_not_called()


def test_forward_migration_failure_does_not_implicitly_recreate_test_base(monkeypatch):
    base = "test_survival_simulator_local"
    plan = RefreshPlan(
        names=SchemaNames("survival_simulator_local", base, (f"{base}_1",)),
        database_alias="default",
        database_host="127.0.0.1",
        database_port="33336",
        server_uuid="local-server",
        base=SchemaState(base, True, ("0122_example",)),
        clones=(SchemaState(f"{base}_1", True, ("0122_example",)),),
        active_schemas=(),
    )
    connection = SimpleNamespace(
        alias="default",
        settings_dict={"NAME": "survival_simulator_local"},
        creation=SimpleNamespace(create_test_db=Mock(), clone_test_db=Mock()),
    )
    monkeypatch.setattr(refresh, "_select_database", lambda *_args: null_context())
    monkeypatch.setattr(refresh, "call_command", Mock(side_effect=RuntimeError("migration failed")))

    with pytest.raises(RuntimeError, match="migration failed"):
        refresh.apply_refresh(connection, plan)

    connection.creation.create_test_db.assert_not_called()
    connection.creation.clone_test_db.assert_not_called()


def test_apply_migrates_test_base_then_refreshes_only_stale_existing_clones(monkeypatch):
    base = "test_survival_simulator_local"
    clone_one = f"{base}_1"
    clone_two = f"{base}_2"
    events: list[str] = []
    plan = RefreshPlan(
        names=SchemaNames("survival_simulator_local", base, (clone_one, clone_two)),
        database_alias="default",
        database_host="127.0.0.1",
        database_port="33336",
        server_uuid="local-server",
        base=SchemaState(base, True, ("0122_example",)),
        clones=(
            SchemaState(clone_one, True, ("0122_example",)),
            SchemaState(clone_two, True),
        ),
        active_schemas=(),
    )
    connection = SimpleNamespace(
        alias="default",
        creation=SimpleNamespace(
            clone_test_db=lambda **kwargs: events.append(f"clone {kwargs['suffix']}")
        ),
    )

    @contextmanager
    def selected_database(_connection, _name):
        yield

    def migrate(*_args, **_kwargs):
        events.append("migrate base")

    states = iter((SchemaState(base, True), SchemaState(clone_one, True)))
    monkeypatch.setattr(refresh, "_select_database", selected_database)
    monkeypatch.setattr(refresh, "call_command", migrate)
    monkeypatch.setattr(refresh, "_migration_state", lambda *_args: next(states))

    assert refresh.apply_refresh(connection, plan) == (clone_one,)
    assert events == ["migrate base", "clone 1"]


def test_apply_after_refresh_does_not_rebuild_current_clones(monkeypatch):
    base = "test_survival_simulator_local"
    clones = (f"{base}_1", f"{base}_2")
    plan = RefreshPlan(
        names=SchemaNames("survival_simulator_local", base, clones),
        database_alias="default",
        database_host="127.0.0.1",
        database_port="33336",
        server_uuid="local-server",
        base=SchemaState(base, True),
        clones=tuple(SchemaState(name, True) for name in clones),
        active_schemas=(),
    )
    connection = SimpleNamespace(
        alias="default",
        creation=SimpleNamespace(clone_test_db=Mock()),
    )
    monkeypatch.setattr(refresh, "_select_database", lambda *_args: null_context())
    monkeypatch.setattr(refresh, "call_command", Mock())
    monkeypatch.setattr(
        refresh,
        "_migration_state",
        lambda _connection, name: SchemaState(name, True),
    )

    assert refresh.apply_refresh(connection, plan) == ()
    connection.creation.clone_test_db.assert_not_called()


def test_explicit_base_recreation_targets_only_test_base_and_restores_settings(
    monkeypatch,
):
    if not settings.configured:
        settings.configure(DATABASES={"default": {"NAME": "survival_simulator_local"}})
    monkeypatch.setitem(
        settings.DATABASES["default"], "NAME", "survival_simulator_local"
    )
    base = "test_survival_simulator_local"
    seen_names = []
    connection = SimpleNamespace(
        alias="default",
        settings_dict={"NAME": "survival_simulator_local"},
        close=Mock(),
    )

    def test_name():
        return base

    def recreate(**kwargs):
        seen_names.append(
            (
                connection.settings_dict["NAME"],
                test_name(),
                settings.DATABASES["default"]["NAME"],
                kwargs,
            )
        )
        connection.settings_dict["NAME"] = base
        settings.DATABASES["default"]["NAME"] = base

    connection.creation = SimpleNamespace(
        _get_test_db_name=test_name,
        create_test_db=recreate,
        clone_test_db=Mock(),
    )
    plan = RefreshPlan(
        names=SchemaNames("survival_simulator_local", base, ()),
        database_alias="default",
        database_host="127.0.0.1",
        database_port="33336",
        server_uuid="local-server",
        base=SchemaState(base, True, ("0122_example",)),
        clones=(),
        active_schemas=(),
    )
    monkeypatch.setattr(
        refresh,
        "_migration_state",
        lambda _connection, name: SchemaState(name, True),
    )
    monkeypatch.setattr(refresh, "_select_database", lambda *_args: null_context())

    assert refresh.apply_refresh(connection, plan, recreate_base=True) == ()

    assert seen_names == [
        (
            "survival_simulator_local",
            "test_survival_simulator_local",
            "survival_simulator_local",
            {"verbosity": 0, "autoclobber": True, "keepdb": False},
        )
    ]
    assert connection.settings_dict["NAME"] == "survival_simulator_local"
    assert settings.DATABASES["default"]["NAME"] == "survival_simulator_local"
    connection.creation.clone_test_db.assert_not_called()
    connection.close.assert_called_once()


def test_explicit_base_recreation_rejects_current_base_before_mutation():
    connection = SimpleNamespace(creation=SimpleNamespace(create_test_db=Mock()))
    plan = RefreshPlan(
        names=SchemaNames(
            "survival_simulator_local", "test_survival_simulator_local", ()
        ),
        database_alias="default",
        database_host="127.0.0.1",
        database_port="33336",
        server_uuid="local-server",
        base=SchemaState("test_survival_simulator_local", True),
        clones=(),
        active_schemas=(),
    )

    with pytest.raises(
        SchemaRefreshError,
        match="only valid when the existing test base is stale",
    ):
        refresh.apply_refresh(connection, plan, recreate_base=True)

    connection.creation.create_test_db.assert_not_called()


def null_context():
    @contextmanager
    def context():
        yield

    return context()


def test_standard_django_runner_holds_refresh_lock_for_entire_run(monkeypatch):
    events: list[str] = []

    @contextmanager
    def fake_lock(_connection):
        events.append("lock acquired")
        try:
            yield
        finally:
            events.append("lock released")

    class FakeConnections:
        def __getitem__(self, _alias):
            return object()

    fake_connections = FakeConnections()
    monkeypatch.setattr(refresh, "connections", fake_connections)
    monkeypatch.setattr(refresh, "schema_operation_lock", fake_lock)
    monkeypatch.setattr(
        refresh,
        "derive_schema_names",
        lambda _connection, parallel: events.append(f"targets checked: {parallel}"),
    )

    def fake_run_tests(_runner, labels, **kwargs):
        assert events == ["targets checked: 3", "lock acquired"]
        events.append(f"tests ran: {labels[0]}")
        return 0

    monkeypatch.setattr(DiscoverRunner, "run_tests", fake_run_tests)
    runner = object.__new__(refresh.LockedDiscoverRunner)
    runner.parallel = 3

    assert runner.run_tests(["world.tests.example"]) == 0
    assert events == [
        "targets checked: 3",
        "lock acquired",
        "tests ran: world.tests.example",
        "lock released",
    ]
