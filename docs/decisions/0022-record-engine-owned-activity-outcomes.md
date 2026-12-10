# ADR-0022: Record engine-owned activity outcomes and recovery

- Status: Accepted
- Date: 2026-12-10
- Supersedes: None
- Amends: [ADR-0018](0018-typed-codex-catalog.md), [ADR-0021](0021-choose-intention-and-first-activity-together.md)

## Context

V2 represents choices as typed intention/activity pairs and executes movement and service through SimPy. Activities can complete, wait for shared resources or be interrupted, but the durable outcome contract and follow-up decision path must distinguish those cases. In particular, a resource-waiting process has no running service deadline, so interrupting it must not erase its unstarted service work. Later duty and encounter mechanics need an explainable way to observe completion, interruption or concrete failure without turning them into opaque exceptions or automatic retries.

## Options considered

- Treat activity outcomes as transient SimPy process results and infer the lasting state from current location and pressure. This keeps persistence smaller but loses the reason for a surprising action and weakens recovery after a process boundary.
- Store every activity phase and outcome in separate event-sourced state. This adds a second state authority and more infrastructure than the current prototype needs.
- Keep the relational activity as current lifecycle state and record immutable outcome events linked to the activity and originating decision. The existing SimPy environment remains ephemeral and drives logical mechanics.
- Treat every failure or interruption as cancellation and let the next decision reconstruct what happened. This conflates materially different results and cannot reliably explain whether work completed or why it stopped.

## Decision

SimPy owns timed activity mechanics and resource interactions. The relational `Activity` row owns the current activity status and phase. Durable `WorldEvent` records describe completion, interruption or a concrete engine-detected failure and retain the activity and originating decision links. Resource waiting is a live phase, not a failure. Completion effects apply only on completed outcomes. Interruption and failure do not apply completion effects and make the affected person eligible for a new grounded decision. The engine must not invent a failure when no modeled precondition, resource or world event supports it, automatically retry an unchanged failure, or advance logical time for provider or persistence latency.

Cancellation remains distinct and is not expanded into a general cancellation workflow by this decision. A later activity may resume only through an explicit subsequent choice unless a future activity definition deliberately specifies resumable continuation.

## Consequences

Activity state remains queryable without rebuilding it from a process trace; immutable events preserve the why and causal path. This requires atomic persistence of activity status, world events and any resulting frozen decision. Tests must cover interruption in travel, queued resource and service phases, exact remaining time, resource ownership, completion effects and same-time order. Future staff tasks, queues, degradation and outbreak encounters can add concrete outcome reasons through this shared boundary without inheriting guessed failure rates or a custom role script.

## References

- [SimPy process interaction](https://simpy.readthedocs.io/en/stable/topical_guides/process_interaction.html) documents process interruption.
- [SimPy resources API](https://simpy.readthedocs.io/en/stable/api_reference/simpy.resources.html) documents cancellation of pending resource requests when an interrupted process abandons the request.
- [SimPy shared resources tutorial](https://simpy.readthedocs.io/en/stable/simpy_intro/shared_resources.html) documents releasing resources and resuming queued requests.
