# ADR-0053: Reuse a fenced SimPy runtime within each Run

- Status: Superseded for v3 Runs by [ADR-0060](0060-v3-durable-run-runtime-and-guest-pressure.md); retained as historical v2 decision
- Date: 2026-12-17
- Supersedes: None
- Amends: [ADR-0001](0001-use-a-django-react-and-mysql-stack.md), [ADR-0029](0029-durable-demand-backed-meal-service.md), and [ADR-0013](0013-use-exclusively-owned-run-state.md)

## Context

The current engine constructs a SimPy environment and its processes/resources from a SQL projection for each advance request. The selected architecture is a long-lived SimPy environment owned by each active Run, which advances one meaningful boundary at a time and commits that boundary to SQL. A process restart must be able to reconstruct the runtime from SQL. This adds a process-local cache and a worker ownership lifecycle, but the user has selected this lifecycle without requiring a minimum speedup. ADR-0001 requires the simulation worker to remain separate from HTTP request processes; this decision defines that worker's command protocol and lifecycle.

ADR-0029 currently describes environments and resources as disposable reconstructions at each database boundary. ADR-0013's exclusive mutable Run state and detached boundary projections support the ownership model, but its historical improvement threshold concerns replacing the repeated full-world-copy path and does not measure or gate SimPy environment reuse.

The application has no broker-backed task infrastructure. Ordinary HTTP commands need a supported consumer without running simulation work in request processes or adding a broker solely for SimPy.

## Options considered

- Continue reconstructing the environment at every boundary. This retains current request semantics and simple recovery but does not implement the selected Run-owned lifecycle.
- Keep one environment and mutable working projection per Run between committed boundaries. This reuses process-local state, but requires explicit single-writer ownership, fencing, invalidation, SQL reconciliation, and crash recovery.
- Poll durable SQL commands in a standalone Django worker process, dispatching bounded per-Run actors. This preserves ADR-0001's request/worker separation and reuses the existing database as the command queue, but requires an independently supervised worker process and polling/backpressure behavior.
- Start a thread or actor in the web process for each Run. This gives the HTTP service a simple local wakeup but violates ADR-0001's process boundary and couples simulation availability to request-server lifecycle.
- Persist SimPy processes, event queues, or resources as durable state. This would couple recovery to library-private/runtime-version details and duplicate SQL-owned domain facts.

## Decision

Each active Run has at most one current owner that may retain one in-memory SimPy environment and mutable runtime projection across committed meaningful boundaries. The owner processes commands serially. Ownership acquisition advances a monotonic fencing generation; every SQL boundary commit validates the current generation and the expected Run revision while holding the relevant database locks. A stale owner may finish local computation but cannot write.

Run owners live in a standalone Django management-command worker process, separate from HTTP request processes. The worker polls durable SQL commands and dispatches bounded per-Run actors in its process. It may be supervised or replicated; the SQL lease and fencing generation, not process-local thread registries, are authoritative. The request process only commits commands and reads status. No broker is required.

MySQL remains the sole durable authority for Run state, simulation time, deterministic/replay inputs and outputs, event/causal history, resource/request chronology, frozen decisions and answers, and command receipts. Every meaningful boundary and its command completion is one atomic SQL transaction. Provider calls remain outside database transactions and retain the idempotent, fail-closed claim behavior in ADR-0038. A Run-owned provider claim, each pre-call revalidation, and success/failure result persistence must validate the current lease generation in short transactions. If a worker loses ownership during an external call, it cannot start later provider calls or write the result; the incomplete claim remains fail-closed for operator recovery.

The owner pauses at unresolved decision boundaries. After the saved decision batch is applied, it reconciles by rebuilding from the post-application SQL state before further advancement. It also rebuilds after process restart, owner-generation change, ruleset mismatch, or unexpected Run-revision change. Graceful shutdown completes or rolls back only the current uncommitted boundary; an uncommitted in-memory transition is discarded. No SimPy object or private event queue is serialized, and no SimPy resource becomes a second authority for durable demand, stock, ownership, or chronology.

The synchronous rebuild path remains available as a correctness oracle and rollback route during rollout. Compare outcomes case by case against the behavioral contracts: preserve behavior where required, fix unintended regressions, and obtain explicit acceptance for intentional behavior changes. Do not require byte-for-byte equality with internal ordering or a change-detector baseline when observable outcomes and causal/history contracts are unchanged. Deterministic continuation, restart/rebuild fidelity, command idempotency, transaction atomicity and stale-owner rejection remain release requirements. Performance and memory measurements are required and reported, but no speedup threshold gates the selected lifecycle.

## Consequences

- A Run's mutable runtime is process-local and single-writer; API readers and independent provider work receive detached data only.
- Owned decision claim, answer and failure updates lock the Run and verify lease generation before locking the decision row. This matches boundary application and prevents stale-worker lock inversion during takeover.
- The implementation needs durable ownership/fencing and command receipt state, safe command dispatch, worker shutdown/recovery, and invalidation for all Run-mutating entrypoints.
- Local and deployed environments must start and supervise a command worker separately from the request server. A worker restart loses only the in-memory cache; queued commands and Run state remain in MySQL for lease-expiry recovery.
- SQL transactions remain the boundary between durable states. A failed commit invalidates the advanced cache; the owner reconstructs from the last committed state rather than trying to reverse SimPy's event queue.
- Restart and decision reconciliation require complete, version-aware reconstruction from SQL. Tests compare semantic outcomes and continuation, not private SimPy internals.
- Memory, latency, lock duration, command overhead, resource fidelity, and operational failure modes remain measured outcomes; a runtime without repeatable speedup is still the selected architecture if it satisfies the correctness and lifecycle contracts.
- The speedup threshold in ADR-0013 continues to apply to removing repeated full-world copies only. It is not a prerequisite for adopting this Run-owned SimPy lifecycle.
