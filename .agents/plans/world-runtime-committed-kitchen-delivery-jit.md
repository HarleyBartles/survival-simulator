# Retained kitchen runtime recovery follow-up

## Status and exact base

The committed preparation-delivery and fenced-owner implementation is present on current main `150558d700dfb11ecf17cbc9767ddc63397ec113`. This retained recovery follow-up is an input to the capability-sized [SimPy operation/runtime plan](simpy-domain-operation-runtime-delivery-design.md), which now owns the current shared runtime, commit, fencing, recovery and test-evidence contract. The historical exact-base and PR checkpoints below are provenance only, not a current implementation gate. Preserve this artifact through the consolidation change; do not retire it before successor main contains the promoted contract.

The callback-failure correction from owner commit `06327e93ba172449b7e0d6dbb9f175c337635c0e`, refreshed at `a5fb6b493fe42caa97e065ab7207deae48e251f1`, was included in PR #363. The owner-binding correction from `0eb21858f027fcaf16d0250d63315927cdfe77ec` was included in the rolling candidate. Those review and hosted-check statements describe historical checkpoints only.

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

`EngineRuntimeStreamFailureTests.test_callback_failure_after_simpy_progress_closes_the_retained_runtime` proves callback reachability and clock advancement before asserting closure and no reuse. It does not inject a failure from generator cleanup; `test_cleanup_failure_preserves_original_advance_error_and_releases_lock` now covers that narrow case in the runtime plan's test cleanup. Historical owner-reported test evidence below must not be treated as a current test run. No generic event bus, second runtime, persistent SimPy state, or domain framework is in scope.

## Fenced owner binding follow-up

The merged owner-binding correction is implemented in `world/run_runtime.py::RunRuntime.assert_current`: the runtime `(owner_id, fencing_generation)` pair must equal the caller pair exactly. Ownerless direct calls remain valid only when both values are `None`; a fenced caller cannot advance an ownerless runtime. This is a fail-closed cache-identity check and does not change worker lease acquisition, SQL fencing or command receipts. `RunRuntimeOwnerBindingTests` in `world/test_engine.py` covers bound, unowned and direct-call behavior. The remaining `stream.close()` exception-preservation coverage question is tracked separately from this completed owner-binding implementation.

## Governing contracts

Review against ADR-0003, ADR-0013, ADR-0029, ADR-0053, ADR-0056, ADR-0058, and `docs/v2/simulation-invariants.md`. Kitchen operation meaning and durable facts stay in `world.kitchen`; the Run coordinator retains transaction, revision/fence, causal event sequence and command receipt; SimPy queues/events remain disposable projections.
