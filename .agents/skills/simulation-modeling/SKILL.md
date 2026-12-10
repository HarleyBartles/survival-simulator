---
name: simulation-modeling
description: Use when designing, implementing, reviewing, profiling, or explaining Survival Simulator world rules, individual profiles, drives, scalar/vector meanings, bootstrap variation, perceptions, Jev options, activities, event ordering, causality, replay, or simulation evaluation. Read before changing model behavior; not for ordinary UI styling or unrelated repository work.
---

# Simulation modeling

Read [V2 simulation invariants](../../../docs/v2/simulation-invariants.md) first. They are the governing design constraints. Then inspect the current [feature map](../../../docs/v2/feature-map.md), roadmap stage and JIT plan, and relevant code. Use [ADR workflow](../adr-workflow/SKILL.md) for durable architecture choices.

## Model a behavior change

1. State the person's decision trigger in terms of their own profile, drive, intention, condition, knowledge or observed situation.
2. Describe how the engine derives feasible options and why each is eligible. Name the fact that suppresses an option when its premise is absent.
3. State what Jev receives and selects, then what deterministic mechanics/time/resource rules execute and record.
4. Identify events at the same simulated time, stable order, affected people, passive observers and causal links. Do not turn every observation into a decision.
5. Explain seed-controlled variation, fixed scenario inputs and what must be recorded for replay. Evaluate population patterns across runs when claiming diversity or calibration.
6. Measure efficiency at the affected work and provider boundary. Keep wall-clock latency separate from simulation time. Avoid adding a library until its responsibility and integration value are concrete.
7. Update the feature map from code and observed behavior. Refresh the roadmap and plan just in time. Add or supersede an ADR when the durable architecture changes.

Do not use arbitrary random choice as a substitute for a missing profile or cause. Do not add options through scattered special cases when a shared typed definition can express their requirements, effects and outcomes. Keep unknown distinct from false, neutral, stale and disputed.
