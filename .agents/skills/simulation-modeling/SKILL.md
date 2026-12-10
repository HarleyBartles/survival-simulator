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

## Model staff organization

- Use the canonical typed job catalog for job identity and derive display title and department from it. Do not introduce free-text role labels or duplicate department fields.
- Store one direct supervisor relationship for organizational structure. Validate that reporting stays within one run, has no self-link or cycle, and matches the declared scenario hierarchy.
- A person's packet may identify their own job and direct supervisor. A narrowly scoped supervisor decision about due work may include only the direct reports targeted by feasible offer choices, with stable identity/job and task facts needed to offer; do not include unrelated reports or send coworkers' live location, activity, needs, health or private observations. A recipient sees only their own offer and its task facts.
- Keep job identity and reporting separate from social trust, room access, location knowledge, task acceptance and voluntary decisions. Reporting lines alone do not wake anyone or force an action.
- Read [ADR-0010](../../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md) and [ADR-0015](../../../docs/decisions/0015-explicit-staff-reporting-and-role-work.md) before changing staff duties or reporting behavior.
- A staff duty is an opportunity generated from a typed work definition and a due task occurrence. A job title alone never creates a duty choice. Before offering it, verify the owner's role eligibility, task availability, known and reachable target, access, and other declared prerequisites. Jev may accept or defer only an eligible occurrence; acceptance establishes recorded ownership, while SimPy and the engine carry out time and outcomes. Reuse this path across roles instead of adding per-role behavior loops.
- When offering a duty alongside personal needs, use the same frozen, person-centred decision and include only the owner's own role and relevant task facts. Do not invent a normalized duty pressure or hide personal needs behind an automatic schedule. Deferred work must have a meaningful scheduled review trigger so the same unchanged task is not repeatedly offered at every unrelated boundary. Distinguish interruption handling from the rule that causes an interruption, and failure states from a modeled failure condition.
