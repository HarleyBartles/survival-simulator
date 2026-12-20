# Post-commit RunRuntime delivery extraction JIT

## Exact bases and current state

- Exact main base for the owner branch: `24f22bd1ce7190bb258e6068c2951d96e681beec`.
- Owner head before this slice: `0125e857a44aaa9ca660816a80f84c858b661978`; it contains the reviewed reception service-completion delivery extraction.
- PR #363 was verified OPEN/DRAFT on base `24f22bd1ce7190bb258e6068c2951d96e681beec`, head `254f9e5772df5506c1994259cd53665647b4f2f9`. This is the manager's current accumulation checkpoint at the time of this plan, not an owner branch base. Inspect its source delta again before handoff.
- Source target is the post-transaction tail of `world/services.py::advance_run`: after command receipt creation and within-transaction projection capture at approximately lines 4110-4120, the service checks the committed revision, delivers the SQL-derived kitchen projection to the retained runtime, or invalidates the runtime (approximately lines 4121-4144).
- Keep the kitchen projection capture inside the existing `advance_run` transaction. Keep preparation-start detection inside the transaction because it reads the engine boundary event projection. Do not change the `world.kitchen.runtime_projection` contract or `RunRuntime.reconcile_committed_meal_preparations` implementation.

## Bounded responsibility

Move only the post-commit retained-runtime reconciliation and invalidation branch into `world/runtime/advance_delivery.py`. The operation owns the process-local policy for deciding whether a retained runtime can receive the just-committed kitchen projection or must be discarded. `advance_run` remains responsible for the transaction and commit, Run lock and revision/fence checks before persistence, engine event materialization, the durable command receipt, the in-transaction projection capture, and returning the committed command result.

Use this explicit contract:

```python
def reconcile_committed_advance_runtime(
    run: Run,
    runtime: RunRuntime | None,
    *,
    source_revision: int,
    new_decision_count: int,
    meal_preparation_started: bool,
    committed_kitchen_projection: CommittedKitchenPreparationProjection | None,
    runtime_owner_id: str | None,
    fencing_generation: int | None,
) -> None: ...
```

The new module imports `RunRuntime` from `world.run_runtime` and the immutable projection type from `world.kitchen.runtime_projection`; neither owner imports `world.services`. If `runtime` is `None`, return without work. If a decision boundary was created or a non-skipped `PREPARATION_STARTED` event occurred, invalidate immediately. Otherwise refresh the Run revision after commit. If it is not exactly `source_revision + 1`, invalidate. When it is current, call `runtime.reconcile_committed_meal_preparations` with the projection, source revision and exact owner/fencing pair. Preserve the existing failure behavior: catch delivery exceptions, invalidate the runtime and allow `advance_run` to return the already committed command result. Do not raise a post-commit cache-delivery failure into a retryable boundary failure.

The call stays after the outer SQL transaction exits successfully. Any exception raised during SQL persistence continues through the existing pre-commit invalidation path and never invokes the new post-commit operation. Do not move projection queries outside the transaction, move or duplicate command receipt writes, bless an unexpected revision, or remove invalidation for any transition not covered by the committed kitchen projection.

## Source-grounded behavior to preserve

- A new decision boundary or explicit preparation start invalidates and rebuilds the retained runtime.
- A successful refill boundary with no new decision and no explicit start may deliver the immutable SQL-derived committed projection to the warm runtime, then mark it current only through the existing fenced `RunRuntime` method.
- If a separate `freeze_decisions` call changed the revision, or any unexpected revision delta appears, discard the runtime instead of marking stale state current.
- If post-commit projection delivery raises, keep the committed Run state and command receipt, invalidate the runtime, and return the committed result. Rebuild from SQL on the next owner operation.
- Direct pre-commit rollback invalidation, worker error handling, owner/fence checks, duplicate delivery semantics and kitchen event ordering remain unchanged.

This is a decomposition only. Do not alter product behavior, simulation time, meal preparation ownership, provider calls, evidence, event sequence, Runtime delivery semantics, or API contracts.

## Existing behavioral coverage

The real service path is exercised by `world.test_services.MealServicePersistenceTests.test_completed_preparation_refill_matches_rebuilt_runtime_outcome`. It advances a warm runtime through a refill-created preparation and compares the next observable outcome with a runtime rebuilt from committed SQL, including post-commit reconciliation and duplicate delivery. The same method injects a post-commit delivery failure through the `RunRuntime.reconcile_committed_meal_preparations` patch point and verifies that the boundary remains committed, the runtime is invalidated, and SQL reconstruction observes the committed state.

Retain the complementary cases:

- `world.test_services.MealServicePersistenceTests.test_new_cook_start_assigns_pending_orders_through_advance_run` proves explicit start boundaries keep the invalidation path.
- `world.test_services.MealServicePersistenceTests.test_meal_assignment_failure_rolls_back_advance_and_can_retry_once` proves transactional rollback and retry for a persistence failure.
- `world.test_services.RunRuntimeRevisionReconciliationTests.test_revision_only_decision_derivation_invalidates_warm_runtime` proves unexpected revision-only changes invalidate.
- `world.test_run_runtime_commands.RunRuntimeLeaseTests.test_worker_ack_failure_after_boundary_commit_does_not_advance_again_on_takeover` protects the durable command receipt boundary.

Do not add a change-detector test. No new behavior assertion is proposed unless exact review finds that the existing `advance_run` cases do not cover the extracted branch. If a gap is found, identify and prove that concrete real-path test failure before changing behavior or adding coverage.

## Review and validation

Obtain a fresh exact-plan review before source edits. Then move only the post-commit delivery branch and its import/call site. Run the listed focused real-path cases, compile checks, lint on the new module, compare any `world/services.py` Ruff diagnostics with the owner base, and run `git diff --check`. Obtain a fresh read-only exact-diff review on the final owner commit. Keep commits on the owner branch for sequential integration into PR #363; do not edit the manager branch or create a separate PR.
