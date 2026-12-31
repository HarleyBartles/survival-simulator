# ADR-0058: Keep domain operations in one Run-owned SimPy runtime

- Status: Accepted
- Date: 2026-12-20
- Supersedes: None
- Amends: [ADR-0053](0053-run-owned-simpy-runtime.md)
- Amended by: [ADR-0097](0097-v3-multi-slot-cooking.md)

## Context

ADR-0053 establishes one retained, fenced SimPy environment for each active Run and keeps committed SQL as the authority for state, time, commands and history. Decomposition has moved coherent operations into domain packages, including kitchen preparation persistence and housekeeping demand and visit lifecycle. The live engine still owns the shared SimPy environment and ordered boundary stream. Future work must preserve that single runtime while giving domains ownership of the meaning and lifecycle of their operations.

The current architecture has a real tension. Keeping every timer, queue and resource rule in one engine module centralizes phase order but makes the engine a domain-policy owner. Giving each domain its own environment would isolate policy but split time, same-boundary ordering and Run ownership. A generic operation framework would hide domain differences before the code establishes that the same contract is useful to more than one operation family.

## Options considered

- Keep all SimPy process and resource behavior inside `world.engine`. This makes shared phase order visible, but leaves domain rules coupled to a large engine coordinator and makes domain responsibility harder to test and change.
- Give each domain its own SimPy environment or worker. This isolates mechanics, but creates multiple clocks and runtime owners within one Run and complicates causal order, fencing, rebuild and replay.
- Put domain operation lifecycles in their owning packages and let one Run-owned engine coordinate their participation in a shared environment. This preserves one clock and phase contract while adding explicit cross-module inputs and outputs; it requires careful ownership and delivery boundaries.
- Introduce a generic service registry, event bus, or operation framework before multiple domains demonstrate a common need. This offers uniform dispatch but risks obscuring domain semantics and creating an abstraction without evidence.

## Decision

Keep exactly one SimPy environment and retained `EngineRuntime` per active Run, under the ownership and fencing rules in ADR-0053. The shared Run engine owns simulation time, boundary advancement, reconstruction coordination, and explicit cross-domain phase order. Domain packages own the behavior and lifecycle of their operations, including domain-specific eligibility, task meaning, interruption, deadlines, completion and failure outcomes. A domain operation may use the shared environment through explicit inputs and outputs; it does not create another runtime owner.

SQL remains the durable authority for demand, accepted work, actor and resource ownership, deadlines, outcomes, causal history and command receipts. SimPy processes, resource requests and queue membership remain disposable projections. Any new transition delivered to a warm runtime must derive from committed SQL facts and be applied only after the owning transaction commits. Until delivery is proven complete and failure-safe for a transition, retain invalidation and reconstruction as the recovery path. A runtime must never be marked current while it lacks a committed operation represented in its process state.

Use typed interfaces only for concrete information that a domain operation and the Run engine must exchange. Establish a shared operation contract from source and behavior evidence in at least two domains; preserve differences in privacy, consent, role eligibility, task ownership, timing, interruption and causal history. Do not add a generic event bus, service locator or operation framework by analogy alone.

D1 continues to own a person's choice from eligible options. SimPy executes accepted mechanics and does not silently make choices or durable claims. Qwen may compose approved language but does not select resources or establish mechanical facts.

## Consequences

- Domain modules can own substantial operation lifecycles without creating independent clocks, environments or worker owners.
- The engine remains responsible for coordination and stable shared phase order; it need not contain every domain policy or operation process.
- Durable state and causal order continue to come from committed SQL and Run-owned sequencing. Runtime delivery, replay, rollback, stale fencing and restart must be demonstrated before invalidation is removed.
- The kitchen and housekeeping lifecycles must be compared before defining any common operation interface. Active-cleaning rollover continuity is a separate behavior change and is not authorized by this architecture decision.
- Resource primitives remain candidates selected by domain semantics. A `Resource`, `Store`, priority mechanism or timeout does not replace eligibility, durable ownership, consent, queue policy or recovery rules.
