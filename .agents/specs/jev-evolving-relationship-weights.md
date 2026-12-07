# Jev-evolving relationship importance weights

**Status:** Approved for implementation in the next simulation iteration
**Scope:** Replace live Jev context-candidate ranking with direct compact Choice requests, add a cached directed relationship-importance value, and update it from observed outcomes using a post-resolution Jev request.

## Purpose

The simulation should give Jev coherent person-specific context and let each person's experiences change how much their relationships matter to their decisions. Jev should not spend a Score call ranking arbitrary context fragments on every decision. The engine owns what a person can know, what actions are legal, and what happened after an action. Jev chooses an action and interprets the social meaning of recorded outcomes.

This iteration starts with directed person-to-person relationships. It does not introduce a general graph of arbitrary world objects. The existing directional trust value remains independent from one cached importance weight. Care, reliance, guardian responsibility and other family dimensions wait for the family model.

## Decisions

### 1. Retire live context-candidate scoring

- Production decisions use a single direct Choice request with a compact, structured, person-specific state.
- The engine constructs the decision state from the person's profile, current situation, current needs and concerns, current activity and intention, known relationships, observations, knowledge, history and all engine-generated choices.
- The engine applies deterministic history compaction before sending the packet: keep the newest 30 history entries individually and represent older entries as provenance-bearing structured aggregates. Preserve all current concerns, pending observations and available choices as individual data. No Jev Score pass chooses which context fields survive.
- The meaning of every numeric field remains in the versioned decision contract. The relationship-importance field has an explicit normalized `[0, 1]` scale and is separate from directional trust.
- Keep offline candidate-ranking evaluation material only where it explains past decisions or supports reproducibility; it is not in the live worker path.

### 2. Add one directed relationship-importance weight

- Every relationship stores `importance` as a finite number in `[0, 1]`, initially `0.5` (neutral). The value means how strongly the owner expects the target person to shape their choices. It is subjective context, not probability, trust, consent, family-care duty, or an engine rule.
- Include the owner's relationship weights and their definitions in that owner's next direct Choice context. No other person's private weight or context is copied into it.
- The engine does not use `importance` to change feasibility, action effects, movement, timing, infection, resource accounting or physical outcomes in this iteration. Jev sees it as decision metadata; later evaluation can test whether it changes choices usefully.
- Existing directional trust remains on its existing scale and retains its current mechanical behavior. No equation derives importance from trust.

### 3. Use a post-resolution Jev update phase

The update is deliberately a second phase because TypeSafe evaluates all questions in one request independently against the same state. A Choice result cannot be input to a Score/Noul question in that same request. Jev documentation supports multiple typed questions in one request, including mixed Choice, Score and Noul, but all share one state and are independent ([State](https://docs.typesafe.ai/concepts/state)).

For each committed decision boundary:

1. Collect valid individual Choice answers against the frozen pre-boundary state.
2. Resolve all selected actions mechanically against that shared state to produce a provisional post-action state and its event delta.
3. For each decision owner whose observed event delta involves one or more people they already have a relationship with, build one owner-specific weight-update request. It contains the applied choice/outcome pairs relevant to the owner's recorded observations, the resulting observed state delta, their existing directional relationship values and importance weights, and stable source-event IDs. It does not contain unobserved decisions, hidden world facts, or another person's private profile/history.
4. For each affected directed relationship, ask a Noul question: did these observed outcomes materially change how much this target person influences the owner's choices? Ask a Score question for the owner's updated absolute importance if the evidence supports a change. The questions are independent. Apply the Score only when its paired Noul is at least `0.7`; preserve the old value for a Noul at or below `0.3`, an ambiguous value between those thresholds, or an invalid/missing answer. TypeSafe describes a Noul as a probability of yes and gives `0.7` / `0.3` as useful starting thresholds ([Noul](https://docs.typesafe.ai/primitives/noul)).
5. Commit the engine-resolved outcomes and all valid weight changes as one moment. The new weights are visible only to later decisions, never to choices in the boundary that produced them.

The candidate edges come from generic graph incidence: an observed event identifies its actors/recipient, and the owner's existing directed relationships identify which edges touch those people. No event-kind switch or Jev context-relevance ranking decides which edges are candidates. Jev decides whether an evidenced candidate edge changes and its new value.

### 4. Make the update optional and replayable

- A failed or invalid weight-update request never rolls back valid action outcomes, pauses the run, or makes the decision boundary incomplete. The engine commits the actions with prior weights and records the auxiliary failure alongside the decision evidence. The next boundary continues using the last saved weights.
- Retry transient provider failures within Jev's existing bounded retry policy. Do not create an unbounded pending-update queue; every update is tied to a specific observed delta and is attempted before that moment commits. If it fails, record it as skipped and continue. A later event can produce a fresh update from then-current weights and new evidence.
- Persist raw typed responses, model, usage/attempt evidence, source event IDs, old/new values, gate outcome and update status in the decision's recorded evidence. Store accepted weight changes in the versioned world state and as explicit simulation events.
- Replay applies recorded update evidence; it never calls Jev. Replaying a moment must reproduce both its physical outcomes and accepted weights exactly.
- A valid Choice remains authoritative even if its auxiliary Noul or Score is invalid. Auxiliary invalidity preserves the previous weight. Invalid or missing Choice answers retain the existing strict pause/failure behavior.

## State semantics and versioning

- The family identity iteration raised the registered snapshot to version 7, and ADR-0006 advanced it to version 8 for age-aware child agency and guardian-led travel. ADR-0007 advances the sole current snapshot and person-state contract to version 9 for sourced family sightings and temporary care. The active rules version is the one registered in `backend/simulation/domain/versions.py`; no old-snapshot conversion or compatibility path is required.
- Set a new context-semantics identifier and direct-Choice mode. The contract describes `relationships[].importance`, its normalized range, direction and non-mechanical effect.
- Compact history deterministically and retain the original provenance and source event references in the stored state. The compact decision projection is not itself authoritative state.
- Record the scenario's run-local importance initialization (`0.5`) in generated state so replay does not reinitialize it.

## Failure and boundary behavior

- A post-resolution transport failure, rejected request, malformed Noul/Score, unknown relationship target, non-finite score, or out-of-range score affects only that owner's affected weight update.
- Apply valid edge updates independently; keep the old value for an invalid/ambiguous edge. Never apply an answer to an edge not included in the frozen update request.
- If an update cannot fit Jev's request limit, do not split it into new semantic batches in this iteration. Skip the update for that owner, record the limit failure, and commit the resolved decisions.
- Lease ownership is checked before persisting update evidence and before commit. A lost lease must not let an old worker commit state.

## Out of scope

- Grouped Choice or shared private context.
- A generic graph of locations, objects, institutions or concepts.
- Mechanical behavior driven directly by relationship importance.
- Care, reliance, family trust/reunion changes, or mechanically changing behavior from relationship importance. Age-dependent child agency and guardian-led travel are defined separately in ADR-0006.
- Replaying old snapshot versions, preserving test runs, paid evaluation calls, or new Jev provider routes.
- Treating Jev's confidence or Noul probability as objective truth.

## Acceptance criteria

- At acceptance, new runs used snapshot version 7 and versioned direct Choice semantics. ADR-0006 advanced new runs to version 8; ADR-0007 advances the current contract to version 9. The version registry, API, worker, playback and Jev contract must stay aligned, and a version mismatch fails before provider transport.
- Live Choice sends no candidate-ranking Score packets and keeps all engine-generated options.
- Compact direct Choice packets fit the current local request-byte guard on representative stored boundaries, or fail clearly before transport without dropping legal options.
- Jev receives the current directed trust and importance weights with an unambiguous key describing each scale.
- The post-resolution phase includes only observed action/outcome evidence and only relationship edges incident to observed event participants.
- A valid Noul gate and Score update changes the correct directed edge for future decisions. Trust remains unchanged unless existing engine rules change it.
- Missing, ambiguous, malformed, over-limit or failed auxiliary updates preserve old weights and still commit valid choices and outcomes.
- Recorded accepted weights replay byte-for-byte through the state result without Jev calls.
- The normal test path excludes the existing long population integration test.
