# ADR-0003: Record runs for replay and intervention

- Status: Accepted
- Date: 2026-12-06
- Supersedes: None
- Amended by: [ADR-0057](0057-durable-provider-submission-history-and-ambiguous-recovery.md)

## Context

The user wants to observe an unscripted run and compare it with an intervention, such as a warning sent at a particular time. Jev responses may vary even when a simulation seed is unchanged, so a seed by itself cannot reproduce a run.

## Options considered

- Record the initial setup, random state, decisions, interventions and events, then replay the recorded history to a branch point: preserves the actual path up to the intervention.
- Save only a random seed and rerun all decisions: simpler storage, but does not guarantee the same Jev responses.
- Allow direct changes to the world without an event record: makes interventions difficult to inspect and compare.

## Decision

Persist sufficient run state and history to replay the recorded path to a committed boundary without new Jev calls. Fork subsequent execution independently from that point. Record in-world interventions and who receives them; people decide how to respond. The first intervention uses the hotel's public announcement system when it is functioning and powered.

## Consequences

The application must preserve decision inputs and answers, scenario configuration, random state and event ordering alongside checkpoints and branch lineage. Replay and recovery need version-aware state handling. Events emitted by a selected option resolver record its decision request and option IDs under a new simulation version; later deterministic events use their own source identifiers. A trace may follow stored links but must not infer causality from actor or timestamp overlap. Comparisons show the outcomes of particular recorded runs; they do not alone establish a general causal effect.
