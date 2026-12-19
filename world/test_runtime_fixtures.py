"""Shared fixtures for service-level tests that exercise versioned Runs."""

from uuid import uuid4

from world.run_runtime_commands import acquire_run_lease, release_run_lease
from world.services import advance_run, freeze_decisions, resolve_decisions


def resolve_decisions_with_owner(run, *args, **kwargs):
    """Resolve through the same fenced owner contract used by the runtime worker."""
    owner_id = uuid4()
    generation = acquire_run_lease(run.pk, owner_id, lease_seconds=300)
    try:
        return resolve_decisions(
            run, *args, runtime_owner_id=owner_id,
            fencing_generation=generation, **kwargs,
        )
    finally:
        release_run_lease(run.pk, owner_id, generation)


def freeze_decisions_with_owner(run, *args, **kwargs):
    owner_id = uuid4()
    generation = acquire_run_lease(run.pk, owner_id, lease_seconds=300)
    try:
        return freeze_decisions(
            run, *args, runtime_owner_id=owner_id,
            fencing_generation=generation, **kwargs,
        )
    finally:
        release_run_lease(run.pk, owner_id, generation)


def advance_run_with_owner(run, *args, **kwargs):
    owner_id = uuid4()
    generation = acquire_run_lease(run.pk, owner_id, lease_seconds=300)
    try:
        return advance_run(
            run, *args, owner_id=owner_id,
            fencing_generation=generation, **kwargs,
        )
    finally:
        release_run_lease(run.pk, owner_id, generation)


def apply_boundary_with_owner(boundary_id, *args, **kwargs):
    from world.services import _apply_boundary

    owner_id = uuid4()
    from world.models import Boundary
    run_id = Boundary.objects.values_list("run_id", flat=True).get(pk=boundary_id)
    generation = acquire_run_lease(run_id, owner_id, lease_seconds=300)
    try:
        return _apply_boundary(
            boundary_id, *args, runtime_owner_id=owner_id,
            fencing_generation=generation, **kwargs,
        )
    finally:
        release_run_lease(run_id, owner_id, generation)
