# ADR-0013: Use exclusively owned mutable state within a simulation run

- Status: Accepted, amended by [ADR-0053](0053-run-owned-simpy-runtime.md)
- Date: 2026-12-08
- Supersedes: None
- Amends: None

## Context

The event-driven engine repeatedly clones a large mutable world while applying one run's sequential rules. In a bounded 100-person, 90-second evaluator scenario, an owned-state prototype was 7.4 times faster than the repeated-copy path while preserving the scripted decisions, events, outcomes and random state. This is one local run and does not prove that every copy is redundant. The engine also needs frozen decision context, independent trial setup, durable snapshots and replay, so unbounded mutable aliasing is not acceptable.

## Options considered

- Keep cloning the full world for each rule and orchestration step. This provides broad isolation but retains the measured copying cost.
- Use immutable or copy-on-write world snapshots. This can make sharing explicit but needs a larger representation change and has not been measured in this engine.
- Give each run one exclusively owned mutable working state, cloning only when data crosses an actual isolation boundary. This can avoid redundant internal copies but requires explicit single-writer, snapshot and decision-packet contracts.

## Decision

Use one exclusively owned mutable working state for each live simulation run. Create it from an isolated clone of the run's initial state. Only the run's sequential engine path may mutate it. Decision packets and choices must be detached from that state: construct all requests for a boundary from the same pre-application state, wait for the complete valid answer batch, then apply answers in the existing deterministic order. Persisted events, checkpoints, API/UI projections, replay inputs and fork starting states must also be detached snapshots.

Remove only full-world copies demonstrated redundant by the ownership contract. Keep targeted copies where state crosses into a concurrent reader, another run, persistence or an externally retained result. Do not use a global `__deepcopy__` override to suppress copies implicitly. Keep the repeated-copy path available until the implementation passes exact behavior, isolation, recovery and replay comparisons.

## Consequences

The engine can avoid repeated traversal and allocation for internal transitions. Single-run state is not safe for concurrent mutation; independent Jev work may read only frozen request packets, and world effects remain serialized at deterministic boundaries. The initial clone and all external snapshots still cost time and memory. Tests must cover shared-resource decisions, answer completion order, cross-run isolation, persisted snapshot immutability and restart/replay. The 6c.3 timing result motivates implementation but is not a general speed guarantee; plan 6c.4's repeatable improvement criterion applies to replacing the repeated full-world-copy path. It does not gate the separately selected Run-owned SimPy lifecycle; see ADR-0053.
