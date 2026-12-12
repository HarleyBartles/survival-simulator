# ADR-0033: Record the meal-batch capacity policy on each run

- Status: Superseded by [ADR-0034](0034-independent-meal-preparation-slots.md)
- Date: 2026-12-11
- Supersedes: None
- Amends: [ADR-0032](0032-assign-meal-batches-after-cook-acceptance.md)

## Context

The cooking-skill evaluation compares the current fixed-four batch limit with two illustrative skill-derived capacity curves. The policy must be reproducible through bootstrap, live decisions, persistence and replay. An implicit process setting would make two otherwise identical run records ambiguous and could cause resumed work to apply a different capacity rule. The meal task is assigned before the cook accepts it, so the chosen cook must own the task before the engine can resolve a skill-based cap.

## Options considered

- Keep the existing fixed cap only and evaluate skill curves in an external model. This avoids prototype state but cannot validate actual bootstrap and assignment behavior.
- Select policy from an environment variable or command-line setting. This is easy to change but does not make the policy part of durable run identity.
- Persist a typed policy on each run, preserve fixed-four as the default, and enable other declared policies only through programmatic study-run creation. This adds schema and packet fields but makes each experimental condition explicit and replayable.

## Decision

Each run records one declared `meal_batch_policy`. `fixed_four` remains the default and keeps production meal throughput behavior independent of cooking skill. `skill_broad` and `skill_centered` are opt-in study policies, not an adopted production model or a UI choice.

Cooking skill is a normalized, stable per-cook trait derived from a domain-separated seed using the run seed and stable person code. It is persisted before bootstrap and does not consume or perturb profile-generation or bootstrap-history random streams. Bootstrap and live meal service use the same typed capacity calculation. Skill has no effect on job eligibility, cooking duration, food quality or unrelated choices. Fixed-four decision packets omit the unused cooking-skill trait; skill-policy packets include it and carry the active policy definitions.

Capacity is resolved only after a cook accepts ownership of a task. The engine records the exact cap on the durable meal batch and its creation/completion events, alongside the run policy and assigned request identities. Existing deterministic acceptance ordering and FIFO request assignment remain authoritative.

The skill curves and skill distribution are experimental. Their inclusion in this ADR does not endorse calibration or adoption. A separate evidence-based recommendation is required before any skill policy becomes the default.

## Consequences

- A run's bootstrap, live service, frozen decisions and replay have an explicit policy identity.
- Fixed-four remains a matched control even though cook profiles contain reproducible study skill values.
- Experimental runs can compare a broad mean-three curve and a fixed-four-centered mean-four curve without environment drift.
- The schema and canonical packet contract change together; incompatible local runs may be cleared during iteration under the documented operations workflow.
- Results remain bounded by the scripted policies, seeds, scenario and measured service conditions; they do not establish realistic human skill distributions.
