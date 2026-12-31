"""Safely inspect and refresh stale Django parallel test schemas."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import re
from typing import Iterator

from django.conf import settings
from django.core.management import call_command
from django.db import connections
from django.db.migrations.executor import MigrationExecutor
from django.test.runner import DiscoverRunner


class SchemaRefreshError(RuntimeError):
    """A test-schema operation could not prove its scope and ownership."""


@dataclass(frozen=True)
class SchemaNames:
    application_database: str
    test_base: str
    clones: tuple[str, ...]


@dataclass(frozen=True)
class SchemaState:
    name: str
    exists: bool
    pending_migrations: tuple[str, ...] = ()
    error: str | None = None

    @property
    def current(self) -> bool:
        return self.exists and not self.pending_migrations and self.error is None


@dataclass(frozen=True)
class RefreshPlan:
    names: SchemaNames
    database_alias: str
    database_host: str
    database_port: str
    server_uuid: str
    base: SchemaState
    clones: tuple[SchemaState, ...]
    active_schemas: tuple[str, ...]

    @property
    def stale_clones(self) -> tuple[SchemaState, ...]:
        return tuple(clone for clone in self.clones if clone.exists and not clone.current)


_SAFE_MYSQL_IDENTIFIER = re.compile(r"[A-Za-z0-9_$]{1,64}\Z")
_MAX_PARALLEL = 64


def derive_schema_names(connection, parallel: int) -> SchemaNames:
    """Ask this Django backend for its exact test and worker-clone names."""
    if type(parallel) is not int or not 1 <= parallel <= _MAX_PARALLEL:
        raise SchemaRefreshError(
            f"parallel worker count must be between 1 and {_MAX_PARALLEL}"
        )

    application_database = connection.settings_dict["NAME"]
    test_base = connection.creation._get_test_db_name()
    if not _valid_identifier(application_database) or not _valid_identifier(test_base):
        raise SchemaRefreshError("Django produced an unsafe MySQL schema identifier")
    if application_database == test_base:
        raise SchemaRefreshError(
            "Django test database name collides with the application database"
        )
    test_connection = connection.copy(alias=f"{connection.alias}_test_name_probe")
    test_connection.settings_dict["NAME"] = test_base
    clone_suffixes = range(1, parallel + 1) if parallel > 1 else ()
    clones = tuple(
        test_connection.creation.get_test_db_clone_settings(str(suffix))["NAME"]
        for suffix in clone_suffixes
    )
    if any(not _valid_identifier(name) for name in clones):
        raise SchemaRefreshError("Django produced an unsafe MySQL clone identifier")
    if len(set(clones)) != len(clones):
        raise SchemaRefreshError("Django produced duplicate test clone identifiers")
    if application_database in clones:
        raise SchemaRefreshError(
            "Django test clone name collides with the application database"
        )
    if test_base in clones:
        raise SchemaRefreshError("Django test clone name collides with its base")
    return SchemaNames(application_database, test_base, clones)


def _valid_identifier(value: object) -> bool:
    return isinstance(value, str) and _SAFE_MYSQL_IDENTIFIER.fullmatch(value) is not None


def _lock_name(connection, test_base: str) -> str:
    host = str(connection.settings_dict.get("HOST", "")).casefold()
    port = str(connection.settings_dict.get("PORT", ""))
    digest = hashlib.sha256(f"{host}\0{port}\0{test_base}".encode()).hexdigest()[:48]
    return f"ss-test-schema:{digest}"


@contextmanager
def schema_operation_lock(connection) -> Iterator[None]:
    """Hold a MySQL lock on a dedicated connection through the whole operation."""
    names = derive_schema_names(connection, parallel=1)
    lock_connection = connection.copy(alias=f"{connection.alias}_test_schema_lock")
    lock_name = _lock_name(connection, names.test_base)
    acquired = False
    try:
        with lock_connection.cursor() as cursor:
            cursor.execute("SELECT GET_LOCK(%s, 0)", [lock_name])
            acquired = cursor.fetchone()[0] == 1
        if not acquired:
            raise SchemaRefreshError(
                "another Django test operation or schema refresh owns this database"
            )
        yield
    finally:
        if acquired:
            try:
                with lock_connection.cursor() as cursor:
                    cursor.execute("SELECT RELEASE_LOCK(%s)", [lock_name])
                    if cursor.fetchone()[0] != 1:
                        raise SchemaRefreshError(
                            "the Django test-schema advisory lock was not released"
                        )
            finally:
                lock_connection.close()
        else:
            lock_connection.close()


@contextmanager
def _select_database(connection, database_name: str) -> Iterator[None]:
    """Temporarily retarget the local command process to one checked schema."""
    alias = connection.alias
    old_wrapper_name = connection.settings_dict["NAME"]
    old_config_name = settings.DATABASES[alias]["NAME"]
    connection.close()
    connection.settings_dict["NAME"] = database_name
    settings.DATABASES[alias]["NAME"] = database_name
    try:
        yield
    finally:
        connection.close()
        connection.settings_dict["NAME"] = old_wrapper_name
        settings.DATABASES[alias]["NAME"] = old_config_name


def _migration_state(connection, database_name: str) -> SchemaState:
    with _select_database(connection, database_name):
        try:
            executor = MigrationExecutor(connection)
            migration_plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
            if any(backwards for _migration, backwards in migration_plan):
                return SchemaState(
                    database_name,
                    True,
                    error="migration history requires an unsafe backward migration",
                )
            pending = tuple(migration.name for migration, _ in migration_plan)
            return SchemaState(database_name, True, pending_migrations=pending)
        except Exception as error:  # A missing or inconsistent migration table is stale.
            return SchemaState(
                database_name,
                True,
                error=f"{type(error).__name__}: {error}",
            )


def inspect_target(connection, parallel: int) -> RefreshPlan:
    """Read exact schema existence, migration state, and active target sessions."""
    names = derive_schema_names(connection, parallel)
    if connection.settings_dict.get("ENGINE") != "django.db.backends.mysql":
        raise SchemaRefreshError("test-schema refresh is supported only for MySQL")
    if connection.alias != "default" or set(settings.DATABASES) != {"default"}:
        raise SchemaRefreshError(
            "scoped test-schema refresh currently supports only the single default database alias"
        )

    target_names = (names.test_base, *names.clones)
    placeholders = ", ".join(["%s"] * len(target_names))
    with connection.cursor() as cursor:
        cursor.execute("SELECT DATABASE(), @@server_uuid", [])
        connected_database, server_uuid = cursor.fetchone()
        if connected_database != names.application_database:
            raise SchemaRefreshError(
                "the connected database does not match the configured application database"
            )
        cursor.execute(
            f"SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME IN ({placeholders})",
            list(target_names),
        )
        existing = {row[0] for row in cursor.fetchall()}
        cursor.execute(
            f"SELECT DB FROM information_schema.PROCESSLIST WHERE DB IN ({placeholders})",
            list(target_names),
        )
        active_schemas = tuple(sorted({row[0] for row in cursor.fetchall() if row[0]}))

    base = (
        _migration_state(connection, names.test_base)
        if names.test_base in existing
        else SchemaState(names.test_base, False)
    )
    clones = tuple(
        _migration_state(connection, name) if name in existing else SchemaState(name, False)
        for name in names.clones
    )
    return RefreshPlan(
        names=names,
        database_alias=connection.alias,
        database_host=str(connection.settings_dict["HOST"]),
        database_port=str(connection.settings_dict["PORT"]),
        server_uuid=str(server_uuid),
        base=base,
        clones=clones,
        active_schemas=active_schemas,
    )


def verify_primary_checkout_identity(connection) -> dict[str, str]:
    """Prove the settings still target this primary checkout's managed DB."""
    from pathlib import Path

    from tools.worktree_environment import (
        WorktreeEnvironmentError,
        primary_database_process_overrides_match,
        verify_primary_checkout_database_runtime,
        verified_primary_checkout_environment,
    )

    root = Path(settings.BASE_DIR).resolve()
    try:
        identity = verified_primary_checkout_environment(
            root,
            expected_database_name=connection.settings_dict["NAME"],
            django_port=8011,
        )
    except WorktreeEnvironmentError as error:
        raise SchemaRefreshError(str(error)) from error
    process_identity = {
        "DB_NAME": connection.settings_dict["NAME"],
        "DB_HOST": connection.settings_dict["HOST"],
        "DB_PORT": str(connection.settings_dict["PORT"]),
        "DB_USER": connection.settings_dict["USER"],
        "DB_PASSWORD": connection.settings_dict["PASSWORD"],
    }
    if (
        connection.settings_dict["HOST"] != "127.0.0.1"
        or str(connection.settings_dict["PORT"]) != identity["DB_PORT"]
        or not primary_database_process_overrides_match(root, process_identity)
    ):
        raise SchemaRefreshError(
            "Django connection settings do not match the primary checkout's managed database"
        )
    try:
        verify_primary_checkout_database_runtime(
            root,
            expected_project_name=identity["COMPOSE_PROJECT_NAME"],
            expected_database_port=int(identity["DB_PORT"]),
        )
    except WorktreeEnvironmentError as error:
        raise SchemaRefreshError(str(error)) from error
    return identity


def apply_refresh(
    connection, plan: RefreshPlan, *, recreate_base: bool = False
) -> tuple[str, ...]:
    """Migrate the exact test base and rebuild only existing stale clones."""
    if plan.active_schemas:
        joined = ", ".join(plan.active_schemas)
        raise SchemaRefreshError(
            f"active connections use test schemas ({joined}); no schema was changed"
        )

    if recreate_base:
        if plan.base.current:
            raise SchemaRefreshError(
                "--recreate-base is only valid when the existing test base is stale"
            )
        old_wrapper_name = connection.settings_dict["NAME"]
        old_config_name = settings.DATABASES[connection.alias]["NAME"]
        if connection.creation._get_test_db_name() != plan.names.test_base:
            raise SchemaRefreshError(
                "Django's configured test base changed after the preflight"
            )
        try:
            connection.creation.create_test_db(
                verbosity=0, autoclobber=True, keepdb=False
            )
        finally:
            connection.close()
            connection.settings_dict["NAME"] = old_wrapper_name
            settings.DATABASES[connection.alias]["NAME"] = old_config_name
    else:
        with _select_database(connection, plan.names.test_base):
            call_command("migrate", database=connection.alias, interactive=False, verbosity=0)
    migrated_base = _migration_state(connection, plan.names.test_base)
    if not migrated_base.current:
        detail = migrated_base.error or ", ".join(migrated_base.pending_migrations)
        raise SchemaRefreshError(
            f"Django could not bring the exact test base to the current migration graph: {detail}"
        )

    refreshed: list[str] = []
    with _select_database(connection, plan.names.test_base):
        for suffix, clone in enumerate(plan.clones, start=1):
            if not clone.exists or clone.current:
                continue
            connection.creation.clone_test_db(
                suffix=str(suffix), verbosity=1, keepdb=False
            )
            refreshed.append(clone.name)

    for clone_name in refreshed:
        state = _migration_state(connection, clone_name)
        if not state.current:
            detail = state.error or ", ".join(state.pending_migrations)
            raise SchemaRefreshError(
                f"refreshed clone {clone_name} does not match the current migration graph: {detail}"
            )
    return tuple(refreshed)


class LockedDiscoverRunner(DiscoverRunner):
    """Serialize this checkout's standard Django test lifecycle with refresh."""

    def run_tests(self, test_labels, **kwargs):
        connection = connections["default"]
        derive_schema_names(connection, parallel=max(1, self.parallel))
        with schema_operation_lock(connection):
            return super().run_tests(test_labels, **kwargs)
