# ADR-0053: Reuse a fenced SimPy runtime within each Run

- Status: Accepted
- Date: 2026-12-17
- Supersedes: None
- Amends: [ADR-0029](0029-durable-demand-backed-meal-service.md) and [ADR-0013](0013-use-exclusively-owned-run-state.md)

## Context

The current engine constructs a SimPy environment and its processes/resources from a SQL projection for each advance request. The selected architecture is a long-lived SimPy environment owned by each active Run, which advances one meaningful boundary at a time and commits that boundary to SQL. A process restart must be able to reconstruct the runtime from SQL. This adds a process-local cache and a worker ownership lifecycle, but the user has selected this lifecycle without requiring a minimum speedup.

ADR-0029 currently describes environments and resources as disposable reconstructions at each database boundary. ADR-0013's exclusive mutable Run state and detached boundary projections support the ownership model, but its historical improvement threshold concerns replacing the repeated full-world-copy path and does not measure or gate SimPy environment reuse.

## Options considered

- Continue reconstructing the environment at every boundary. This retains current request semantics and simple recovery but does not implement the selected Run-owned lifecycle.
- Keep one environment and mutable working projection per Run between committed boundaries. This reuses process-local state, but requires explicit single-writer ownership, fencing, invalidation, SQL reconciliation, and crash recovery.
- Persist SimPy processes, event queues, or resources as durable state. This would couple recovery to library-private/runtime-version details and duplicate SQL-owned domain facts.

## Decision

Each active Run has at most one current owner that may retain one in-memory SimPy environment and mutable runtime projection across committed meaningful boundaries. The owner processes commands serially. Ownership acquisition advances a monotonic fencing generation; every SQL boundary commit validates the current generation and the expected Run revision while holding the relevant database locks. A stale owner may finish local computation but cannot write.

MySQL remains the sole durable authority for Run state, simulation time, deterministic/replay inputs and outputs, event/causal history, resource/request chronology, frozen decisions and answers, and command receipts. Every meaningful boundary and its command completion is one atomic SQL transaction. Provider calls remain outside database transactions and retain the idempotent, fail-closed claim behavior in ADR-0038.

The owner pauses at unresolved decision boundaries. After the saved decision batch is applied, it reconciles by rebuilding from the post-application SQL state before further advancement. It also rebuilds after process restart, owner-generation change, ruleset mismatch, or unexpected Run-revision change. Graceful shutdown completes or rolls back only the current uncommitted boundary; an uncommitted in-memory transition is discarded. No SimPy object or private event queue is serialized, and no SimPy resource becomes a second authority for durable demand, stock, ownership, or chronology.

The synchronous rebuild path remains available as a correctness oracle and rollback route during rollout. Exact semantic parity, deterministic continuation, restart/rebuild fidelity, command idempotency, transaction atomicity and stale-owner rejection are release requirements. Performance and memory measurements are required and reported, but no speedup threshold gates the selected lifecycle.

## Consequences

- A Run's mutable runtime is process-local and single-writer; API readers and independent provider work receive detached data only.
- The implementation needs durable ownership/fencing and command receipt state, safe command dispatch, worker shutdown/recovery, and invalidation for all Run-mutating entrypoints.
- SQL transactions remain the boundary between durable states. A failed commit invalidates the advanced cache; the owner reconstructs from the last committed state rather than trying to reverse SimPy's event queue.
- Restart and decision reconciliation require complete, version-aware reconstruction from SQL. Tests compare semantic outcomes and continuation, not private SimPy internals.
- Memory, latency, lock duration, command overhead, resource fidelity, and operational failure modes remain measured outcomes; a runtime without repeatable speedup is still the selected architecture if it satisfies the correctness and lifecycle contracts.
- The speedup threshold in ADR-0013 continues to apply to removing repeated full-world copies only. It is not a prerequisite for adopting this Run-owned SimPy lifecycle.
