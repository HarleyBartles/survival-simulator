# ADR-0021: Choose an intention and first activity together

- Status: Superseded by [ADR-0049](0049-composable-intention-and-action-decisions.md)
- Date: 2026-12-09
- Supersedes: None
- Amends: [ADR-0002](0002-use-jev-for-person-decisions.md), [ADR-0017](0017-structured-jev-state-and-grounded-option-criteria.md), [ADR-0018](0018-typed-codex-catalog.md)

## Context

The simulation needs each person to have a recognizable purpose, while preserving the separation between the person's goal and the concrete activity that carries it out. V2 currently stores the selected activity's display label in `Person.intention`; the field does not represent a broad purpose, guide future choices, or explain why the activity fit the person's drives. Calling Jev once to choose a purpose and again to choose an activity would repeat the same frozen context when both can be evaluated at the same decision boundary.

Options also need to remain grounded in the person's own state and the engine's feasible world model. Bootstrap has no Jev calls, but still makes seeded individual choices and should record the purpose behind those activities.

## Options considered

- Keep activity-only options and infer purpose later. This preserves the current narrow packet but leaves intent labels ambiguous and cannot reliably explain why an action was selected.
- Ask Jev for an intention, then make a second call for its activity. This separates the concepts but adds provider cost and latency without new information when both choices use the same frozen state.
- Offer typed intention/activity pairs in one person-specific choice, with the engine generating only pairs supported by current pressure and feasible offerings. This makes the causal relationship explicit while retaining Jev's judgment among alternatives.
- Assign intentions and activities with deterministic need-specific switches. This is easy to start but repeats policy code, hides the decision basis, and makes future choice diversity depend on scattered branches.

## Decision

When an intention and its first activity can be evaluated from the same frozen person-state packet, represent them as one typed option pair and ask Jev to choose once. The engine owns the intention and activity catalogs, eligibility, known scenario boundaries, physical feasibility, time, access and effects. Jev chooses among concrete eligible pairs; it cannot invent a goal, activity, target or hidden fact. For the initial hotel, guests know public areas and their assigned room, and staff know public areas and their assigned work spaces. Knowing a place and being physically allowed to enter it are separate conditions.

Keep the purpose distinct from its activity in person state and causal records. A purpose is grounded in an unmet need or another explicitly modeled decision-relevant situation. Multiple feasible activities or settings may pursue one purpose. Bootstrap uses its isolated seeded rules, not Jev, to select from the same typed pair model and records the selected purpose with its activity.

A second Jev call is appropriate only when an earlier choice or world outcome changes the information needed for the next choice. This decision does not establish a general planner, dynamic belief system for location offerings, staff duty model, activity failure/recovery policy, or a particular population calibration.

## Consequences

Packets and saved choices can explain both why a person acted and how they chose to pursue the goal. One call avoids a redundant provider round trip while preserving the option to change purpose when a later frozen state supplies new pressure or information. The engine must maintain typed pair eligibility, intention lifecycle and a clear purpose threshold; an oversized pair catalog or generic rule language would undermine this simplicity. The packet contract and bootstrap ruleset identity must be updated centrally when the meaning or shape changes. Existing obsolete local runs may be cleared; old-run compatibility is not required.

## References

- SimPy's environment schedules simulation-time events and advances to the next event; the application remains responsible for higher-level intention and eligibility semantics. [SimPy environments](https://simpy.readthedocs.io/en/stable/topical_guides/environments.html).
- Research distinguishes goal-based utility measures that evaluate progress toward a final goal from local action evaluations. This supports keeping purpose and concrete activity separate, without selecting a general planning library for the current bounded hotel choice set. [Long-term goal achievement in utility-based game AI](https://www.jstage.jst.go.jp/article/artsci/20/2/20_139/_article/-char/en).
