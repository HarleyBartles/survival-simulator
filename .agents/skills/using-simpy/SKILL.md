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

### Trace map for this repository

- [`world/engine.py`](../../../world/engine.py) `_engine_boundary_stream` builds a fresh environment at the snapshot's simulation time, reconstructs processes from persisted activities and other domain rows, and yields serializable state at meaningful boundaries. The active generator retains the environment between yields. `EngineRuntime.advance_one_boundary` returns a detached copy and removes private stage timestamps from that copy.
- The engine's `work(activity)` process represents an active persisted activity, not a durable job object. Its stage, route index, remaining time, target, request chronology and resulting events must be represented in the projection that the next rebuild consumes.
- [`world/run_runtime.py`](../../../world/run_runtime.py) `RunRuntime` binds an `EngineRuntime` to a Run revision and fenced owner generation. [`world/run_runtime_worker.py`](../../../world/run_runtime_worker.py) consumes durable commands and invalidates the cache after commands that change the SQL projection. [`world/services.py`](../../../world/services.py) owns transactional persistence; [`world/run_runtime_commands.py`](../../../world/run_runtime_commands.py) owns command admission and receipts.
- Start with [`world/test_engine.py`](../../../world/test_engine.py) `ReconstructedSimPyTests` for engine behavior, [`world/test_run_runtime_commands.py`](../../../world/test_run_runtime_commands.py) for command contract units, and [`world/test_services.py`](../../../world/test_services.py) for service persistence and [`world/test_run_runtime_commands.py`](../../../world/test_run_runtime_commands.py) for worker and fencing integration. These names are navigation aids; verify the current test layout before editing.
- [`world/bootstrap.py`](../../../world/bootstrap.py) is a different simulation path. Live-engine correctness does not prove bootstrap parity, and a shared seed does not prove identical guest initialization if staff processes interact during bootstrap.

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

### Keep simulation mechanics under domain ownership

The accepted domain direction is that a person owns their journey and choices while a service owns its demand, queue and work lifecycle. See [ADR-0058](../../../docs/decisions/0058-domain-owned-operations-in-run-simpy-runtime.md) and the V2 roadmap. This is the target for staged work, not a claim that every domain already has every module boundary.

- The decision system determines what a person chooses from what they know and are eligible to do. SimPy advances the selected activity and mechanical consequences; a resource request must not silently become a new choice or durable task claim.
- A service can use SimPy to model elapsed work and contention, but its demand, task status, actor, ownership and history must have an explicit durable projection and transaction owner. Rebuild ephemeral requests from those facts.
- Duty/rota eligibility, queue closure, completion obligations and whether an off-duty worker may volunteer are domain rules. Resource capacity alone cannot express them. Put the rules in the owning service/decision boundary and make the scheduler follow their persisted result.
- Qwen may compose a person's perceptual narrative for D1 when the approved design calls for it. It does not decide mechanical timing, assign a SimPy slot or replace the typed evidence and option checks.
- For meals, separate the guest journey, restaurant order queue and kitchen work. A timeout can represent cook duration and a resource may represent an explicitly accepted hob/staff slot, but burning, pause, takeover, task claims and service-window completion need defined domain semantics and durable history before wiring them into the live runtime.

Choose the primitive by the domain fact it models. A `Resource` expresses a number of simultaneous users; it does not identify which physical table or item a group received. A `Store` holds identifiable objects, but its `get()` policy still must match selection and grouping rules. The restaurant table allocator currently commits grouped table claims atomically and records their identities, so replacing it with a generic capacity counter would lose behavior. Likewise, a SimPy `Resource.count` is a runtime observation, not persisted ownership or proof that a SQL task is claimed.

`AnyOf` means a process can resume when one event succeeds; it does not define the domain winner when multiple events share a timestamp, nor does it cancel a losing resource request. On resumption, inspect which conditions actually hold at that simulation time, apply the engine's tie policy, and cancel/release requests that no longer belong to the process. Test grant-versus-deadline and interruption-versus-grant ties when they can change visible behavior.

## Timing, interruptions and validation

SimPy processes one event at a time. Equal-time scheduling is deterministic for a given schedule, but insertion order alone is not the application's causal or phase contract. Inspect existing phase coordination in `world/engine.py`; test ties where a different order can change occupancy, observation, release, or outcome. Upstream `env.run(until=t)` stops at `t` without processing events scheduled at `t`. This engine instead uses `peek()` and `step()`: its exclusive observation end processes events before the end, while ordinary boundaries include events due at the boundary. Preserve continuation of events due exactly at the exclusive end.

An interrupt reaches a process as `simpy.Interrupt`. Decide from the domain whether the process retains or releases a held resource, and whether an outstanding request continues or is cancelled. Cancel a pending request that is abandoned; use context managers where appropriate. Define cleanup even when interruption, timeout and grant coincide. Never infer that an interruption automatically releases every domain claim.

In the current engine, `resource_requested_at` preserves request chronology for reconstruction; `work()` handles interruptions and cleans up a granted or queued SimPy request in `finally`. Restaurant table identity and group allocation use a separate allocator. Check those paths before adding another queue or release mechanism.

Keep one explicit simulation-time unit throughout a process. This application stores simulation time and activity durations as integer seconds; convert wall-clock timestamps only at the boundary. A process-local `timeout` is a scheduled wake-up, not durable remaining time. Persist the domain deadline or enough inputs to derive it, then rebuild the wake-up after restart or boundary reconciliation.

For changes, trace persisted inputs through choices, execution, boundary commit and causal history. Cover observable outcomes, actual affected ordering, contention, interruption, restart/rebuild, stale-owner rejection and duplicate prevention as relevant. Compare the retained runtime with `advance_to_next_boundary` case by case; equivalent independent internal event ordering need not be byte-identical. Measure performance separately from correctness and report workload and limits. Avoid tests coupled only to internal queue shape.

## Further reading

- [SimPy basics](https://simpy.readthedocs.io/en/4.1.2/topical_guides/simpy_basics.html), [events](https://simpy.readthedocs.io/en/4.1.2/topical_guides/events.html), [process interaction and interrupts](https://simpy.readthedocs.io/en/4.1.2/topical_guides/process_interaction.html).
- [Time and scheduling](https://simpy.readthedocs.io/en/4.1.2/topical_guides/time_and_scheduling.html), [environment control](https://simpy.readthedocs.io/en/4.1.2/topical_guides/environments.html), [shared resources](https://simpy.readthedocs.io/en/4.1.2/topical_guides/resources.html), and [monitoring](https://simpy.readthedocs.io/en/4.1.2/topical_guides/monitoring.html).
- [ADR-0058](../../../docs/decisions/0058-domain-owned-operations-in-run-simpy-runtime.md), [meal service design](../../../docs/v2/meal-service-design.md), and [local simulation operations](../local-simulation-operations/SKILL.md). Follow links from those documents for applicable ADRs and current scope.
- [RunRuntime implementation history](../../plans/stage7-long-lived-runruntime.md) contains investigation and behavioral comparison evidence. Its earlier source snapshots and operating instructions are historical; use ADR-0053 and current code for the implemented contract.
