"""Check or refresh retained parallel Django test schemas in the main checkout."""

from __future__ import annotations

import argparse
import os
import sys


def _print_plan(plan) -> None:
    print(
        f"alias={plan.database_alias} host={plan.database_host}:{plan.database_port} "
        f"server_uuid={plan.server_uuid} application_database={plan.names.application_database} "
        f"test_base={plan.names.test_base}"
    )
    if not plan.base.exists:
        print("test_base_status=missing")
    elif plan.base.current:
        print("test_base_status=current")
    elif plan.base.error:
        print(f"test_base_status=needs_migration ({plan.base.error})")
    else:
        print(
            "test_base_status=needs_migration ("
            + ", ".join(plan.base.pending_migrations)
            + ")"
        )
    for clone in plan.clones:
        if not clone.exists:
            status = "absent, untouched"
        elif clone.current:
            status = "current, untouched"
        elif clone.error:
            status = f"stale ({clone.error})"
        else:
            status = "stale (" + ", ".join(clone.pending_migrations) + ")"
        print(f"clone={clone.name} status={status}")
    if plan.active_schemas:
        print("active_test_schema_connections=" + ",".join(plan.active_schemas))
    else:
        print("active_test_schema_connections=none")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect or refresh exact Django-derived parallel test clones."
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="read-only preview")
    action.add_argument("--apply", action="store_true", help="migrate the test base and refresh stale clones")
    parser.add_argument(
        "--parallel",
        type=int,
        required=True,
        help="Django parallel worker count whose exact numeric clones to inspect",
    )
    parser.add_argument(
        "--recreate-base",
        action="store_true",
        help="explicitly recreate the stale test base if its existing migrations cannot be advanced",
    )
    args = parser.parse_args(argv)
    if args.recreate_base and not args.apply:
        parser.error("--recreate-base requires --apply")

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, root)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

    try:
        import django

        django.setup()

        from django.db import connections

        from tools.test_schema_refresh import (
            SchemaRefreshError,
            apply_refresh,
            inspect_target,
            schema_operation_lock,
            verify_primary_checkout_identity,
        )

        connection = connections["default"]
        verify_primary_checkout_identity(connection)
        with schema_operation_lock(connection):
            plan = inspect_target(connection, args.parallel)
            _print_plan(plan)
            if args.check:
                return 0
            if not plan.base.exists:
                raise SchemaRefreshError(
                    "the test base is absent; use the standard Django runner without --keepdb after verifying its target"
                )
            refreshed = apply_refresh(
                connection, plan, recreate_base=args.recreate_base
            )
            print("refreshed_clones=" + (",".join(refreshed) if refreshed else "none"))
            verified = inspect_target(connection, args.parallel)
            _print_plan(verified)
            if not verified.base.current or verified.stale_clones:
                raise SchemaRefreshError(
                    "post-refresh verification found a stale test schema"
                )
    except Exception as error:
        print(f"test schema refresh stopped: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
