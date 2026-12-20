# Retained kitchen runtime recovery follow-up

## Status and exact base

This is a focused recovery follow-up to the committed kitchen delivery integrated by PR #362. Exact current main is `24f22bd1ce7190bb258e6068c2951d96e681beec`; that base already includes the SQL-derived preparation projection, idempotent post-commit EngineRuntime reconciliation, direct SQL-failure invalidation, and conservative invalidation for uncovered transitions. Accepted ADR-0058 and the [SimPy operation/runtime design](simpy-domain-operation-runtime-delivery-design.md) govern the interface.

The callback-failure correction from owner commit `06327e93ba172449b7e0d6dbb9f175c337635c0e`, refreshed at `a5fb6b493fe42caa97e065ab7207deae48e251f1`, is included in PR #363. The owner-binding correction from `0eb21858f027fcaf16d0250d63315927cdfe77ec` is now included in the rolling candidate as well. Owner-level exact reviews passed; the manager is reviewing the combined candidate and hosted checks are pending.

## Problem and boundary

`EngineRuntime.advance_one_boundary` calls `next(self._stream)` before copying the yielded state. A SimPy process can advance the environment and then raise from its completion callback. Before this follow-up, non-`StopIteration` errors escaped without closing the generator or marking the EngineRuntime closed. The detached `self.state` could still look reusable even though the generator's environment had progressed.

The narrow fix marks the runtime closed for any exception from advancement/state-copy work, attempts to close the generator, suppresses cleanup exceptions so the original failure remains visible, and always releases the advance lock. Existing `advance_run` recovery then sees the closed engine and invalidates its RunRuntime. This is recovery of a partially advanced cache, not a product or event-order change.

## Reconstruction boundary disposition

The exact-main audit at `24f22bd1` found no separate reconstruction extraction to make: `RunRuntimeWorker` acquires the Run lease and serializes durable commands before lazy runtime construction from SQL, while the profiler's direct rebuild mode also uses a fenced lease and intentionally retains no environment. Existing takeover, receipt, acknowledgment, warm/rebuild, and preparation reconstruction cases cover observable recovery. Keep the multi-query snapshot builder in its current lifecycle owner; reopen only for a reproducible mixed snapshot under current fencing, a writer that bypasses revision/fence checks, or a missing persisted fact that causes warm/rebuilt divergence.

Keep SQL authoritative, one Run-owned EngineRuntime, existing Run transaction/revision/fence/command ownership, and post-commit kitchen delivery unchanged. Do not change preparation policy, event order, provider work, personal choice, schema, API, or runtime invalidation coverage. Do not weaken the safe invalidation/rebuild fallback for uncovered transitions.

## Observable acceptance

- A real intention-completion callback is reached after SimPy time advances, then raises. The original error propagates, `EngineRuntime.closed` becomes true, and another boundary attempt is rejected without advancing time or calling the callback again.
- If generator cleanup itself raises, the original callback/advance exception remains the observed error; the advance lock is still released.
- The enclosing direct `advance_run(..., runtime=...)` recovery path invalidates the closed runtime. Existing kitchen refill warm-versus-rebuilt, duplicate-delivery, SQL rollback, post-commit delivery-failure, stale revision/fence, and worker command-recovery cases remain green.

The owner added `EngineRuntimeStreamFailureTests.test_callback_failure_after_simpy_progress_closes_the_retained_runtime`; it proves callback reachability and clock advancement before asserting closure and no reuse. Its mutation/failure-first evidence and focused engine/direct-rollback/refill results are recorded in the owner handoff. No generic event bus, second runtime, persistent SimPy state, or domain framework is in scope.

## Fenced owner binding follow-up

The same PR #363 candidate includes the reviewed owner-binding correction described in [world-runtime-fenced-owner-binding-jit.md](world-runtime-fenced-owner-binding-jit.md). `RunRuntime.assert_current` now requires the runtime `(owner_id, fencing_generation)` pair to equal the caller pair exactly. Ownerless direct calls remain valid only when both values are `None`; a fenced caller cannot advance an ownerless runtime. This is a fail-closed cache-identity check and does not change worker lease acquisition, SQL fencing or command receipts. The focused owner-bound/unowned/direct-call test proves rejection occurs before SimPy advances. The owner reports `world.test_engine` 88/88 and exact-diff review PASS; the combined PR gate remains required.

## Governing contracts

Review against ADR-0003, ADR-0013, ADR-0029, ADR-0053, ADR-0056, ADR-0058, and `docs/v2/simulation-invariants.md`. Kitchen operation meaning and durable facts stay in `world.kitchen`; the Run coordinator retains transaction, revision/fence, causal event sequence and command receipt; SimPy queues/events remain disposable projections.
