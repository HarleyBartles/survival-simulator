---
name: using-simpy
description: Use when designing, implementing, reviewing, or debugging SimPy scheduling, processes, interruptions, shared resources, or RunRuntime recovery in Survival Simulator.
---

# Using SimPy

SimPy schedules mechanical simulation work. People make choices through the existing decision system; SQL remains the durable authority. Before changing behavior, follow the repository's simulation-modeling and ADR workflows and read the current invariants and relevant roadmap/JIT. This skill is a guide, not permission to implement a planned feature.

## Start with the current system

- Read [ADR-0053](../../../docs/decisions/0053-run-owned-simpy-runtime.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), and the relevant current [resource sequence](../../plans/07f-simpy-shared-resource-mapping-sequence.md). The sequence contains historical baseline descriptions; its current disposition and accepted ADR take precedence.
- Trace `world/run_runtime.py`, `world/engine.py`, `world/run_runtime_worker.py`, `world/run_runtime_commands.py`, and the affected service and tests at the current revision. `requirements.txt` pins SimPy 4.1.2.
- `world/bootstrap.py` is a separate seeded setup simulation, not the retained live RunRuntime. Trace its processes and persisted output independently when changing initialization or matched-arm inputs.
- A separate worker consumes durable commands; at most one fenced owner advances a Run. `RunRuntime` retains an `EngineRuntime` across boundaries, checks revision and ownership, and invalidates/discards it when no longer valid. SQL commits boundaries and command receipts atomically. Rebuild from committed state after failure, restart, stale ownership/revision, or decision reconciliation; never serialize the SimPy queue as durable truth.
- Provider calls remain outside database transactions. Respect claim and fencing rules in ADR-0053 and [ADR-0038](../../../docs/decisions/0038-idempotent-boundary-provider-work.md). A SimPy request or callback alone is not a durable claim or event.

## Choose a primitive for the actual domain

| Need | Candidate | Project concern |
| --- | --- | --- |
| Timed process | `env.process`, `env.timeout` | Persist enough start, due, remaining and outcome state to reconstruct it. |
| Concurrent slots | `Resource` | Model identity and per-person slots explicitly; preserve durable ownership and FIFO/domain priority. |
| Homogeneous stock | `Container` | Compare with a durable integer; preserve atomic consumption and rebuild from SQL. |
| Identifiable objects | `Store` / `FilterStore` | Compare against the existing table allocator, including party grouping and atomic claims. |
| Priority or preemption | `PriorityResource` / `PreemptiveResource` | Use only when the domain explicitly defines priority, interruption and recovery. |
| Wait for alternatives | `AnyOf` / `AllOf` | Define which outcomes win ties and clean up losing pending requests. |

These are candidates, not mandates. The [resource sequence](../../plans/07f-simpy-shared-resource-mapping-sequence.md) records concrete staff, food, table, housekeeping, reception, corridor and water questions and their dependencies. In particular, the later cooking/hob/takeover design requires ADR reconciliation before behavioral changes; do not treat it as existing behavior.

## Timing, interruptions and validation

SimPy processes one event at a time. Equal-time scheduling is deterministic for a given schedule, but insertion order alone is not the application's causal or phase contract. Inspect existing phase coordination in `world/engine.py`; test ties where a different order can change occupancy, observation, release, or outcome. Upstream `env.run(until=t)` stops at `t` without processing events scheduled at `t`. This engine instead uses `peek()` and `step()`: its exclusive observation end processes events before the end, while ordinary boundaries include events due at the boundary. Preserve continuation of events due exactly at the exclusive end.

An interrupt reaches a process as `simpy.Interrupt`. Decide from the domain whether the process retains or releases a held resource, and whether an outstanding request continues or is cancelled. Cancel a pending request that is abandoned; use context managers where appropriate. Define cleanup even when interruption, timeout and grant coincide. Never infer that an interruption automatically releases every domain claim.

In the current engine, `resource_requested_at` preserves request chronology for reconstruction; `work()` handles interruptions and cleans up a granted or queued SimPy request in `finally`. Restaurant table identity and group allocation use a separate allocator. Check those paths before adding another queue or release mechanism.

For changes, trace persisted inputs through choices, execution, boundary commit and causal history. Cover observable outcomes, actual affected ordering, contention, interruption, restart/rebuild, stale-owner rejection and duplicate prevention as relevant. Compare the retained runtime with `advance_to_next_boundary` case by case; equivalent independent internal event ordering need not be byte-identical. Measure performance separately from correctness and report workload and limits. Avoid tests coupled only to internal queue shape.

## Further reading

- [SimPy basics](https://simpy.readthedocs.io/en/4.1.2/topical_guides/simpy_basics.html), [events](https://simpy.readthedocs.io/en/4.1.2/topical_guides/events.html), [process interaction and interrupts](https://simpy.readthedocs.io/en/4.1.2/topical_guides/process_interaction.html).
- [Time and scheduling](https://simpy.readthedocs.io/en/4.1.2/topical_guides/time_and_scheduling.html), [environment control](https://simpy.readthedocs.io/en/4.1.2/topical_guides/environments.html), [shared resources](https://simpy.readthedocs.io/en/4.1.2/topical_guides/resources.html), and [monitoring](https://simpy.readthedocs.io/en/4.1.2/topical_guides/monitoring.html).
- [Domain architecture and restaurant sequence](../../plans/domain-architecture-restaurant-sequence.md), [meal service design](../../../docs/v2/meal-service-design.md), and [local simulation operations](../local-simulation-operations/SKILL.md). Follow links from those documents for applicable ADRs and current scope.
- [RunRuntime implementation history](../../plans/stage7-long-lived-runruntime.md) contains investigation and behavioral comparison evidence. Its earlier source snapshots and operating instructions are historical; use ADR-0053 and current code for the implemented contract.
