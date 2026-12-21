"""Atomic SQL ownership for locked Run operations."""

from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Literal
from uuid import UUID

from django.db import transaction

from world.models import Boundary, Run


@dataclass(frozen=True)
class RunOperationContext:
    """Identity and fencing inputs for one Run-owned SQL operation."""

    run_id: int | None
    operation: Literal["continue", "runtime_reconstruction", "apply_boundary",
                       "advance_completion", "advance"]
    expected_revision: int | None = None
    owner_id: UUID | None = None
    fencing_generation: int | None = None
    command_id: int | None = None


@dataclass(frozen=True)
class LockedRunOperation:
    """Locked SQL rows and revision evidence for the caller's operation."""

    context: RunOperationContext
    run: Run
    boundary: Boundary | None
    captured_revision: int
    revision_matches: bool


@contextmanager
def run_unit_of_work(context: RunOperationContext, *, boundary_id: int | None = None):
    """Lock Run then optional Boundary in one atomic scope and yield their state.

    Fence checks, command completion and domain writes remain explicit calls in
    the operation's body so each caller retains its existing order and lookup
    behavior.
    """
    if boundary_id is None:
        if context.operation == "apply_boundary" or context.run_id is None:
            raise ValueError("a boundary operation requires a boundary id and resolved Run context")
        with transaction.atomic():
            run = Run.objects.select_for_update().get(pk=context.run_id)
            yield LockedRunOperation(
                context=context,
                run=run,
                boundary=None,
                captured_revision=run.revision,
                revision_matches=(context.expected_revision is None
                                  or context.expected_revision == run.revision),
            )
        return

    if context.operation != "apply_boundary":
        raise ValueError("only boundary application may lock a Boundary")

    with transaction.atomic():
        boundary_run_id = Boundary.objects.filter(pk=boundary_id).values_list(
            "run_id", flat=True,
        ).get()
        if context.run_id is not None and context.run_id != boundary_run_id:
            raise ValueError("boundary Run does not match its operation context")
        run = Run.objects.select_for_update().get(pk=boundary_run_id)
        boundary = Boundary.objects.select_for_update().select_related("run").get(pk=boundary_id)
        locked_context = replace(context, run_id=run.pk)
        yield LockedRunOperation(
            context=locked_context,
            run=run,
            boundary=boundary,
            captured_revision=run.revision,
            revision_matches=boundary.base_revision == run.revision,
        )
