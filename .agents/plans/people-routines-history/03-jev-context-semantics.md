# Jev person-state semantics implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers-plus:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Jev a consistent, versioned account of dimensionless person-state values and what they mean, without changing deterministic simulation mechanics.

**Architecture:** Preserve engine-native values and formulas. At the v5 perception/decision serialization boundary, convert normalized meters and 1-to-10 traits to `[0, 1]` decimals and include one versioned field-semantics descriptor in the frozen decision envelope. The descriptor defines range, direction, whether the field is stable or dynamic, and any deterministic engine consequence relevant to interpreting a decision. Keep natural units and named categories intact. Simulation v5 is the sole current version; do not carry v4 compatibility paths because test runs are disposable. The individual Choice path remains the only live path in this stage.

**Tech Stack:** Python, Django, MySQL, existing typed Jev Choice client and frozen request/history records.

**Plan prerequisite:** Refresh this plan against the merged PR #6 source and provider request contract immediately before implementation. Keep this work on the active PR #6 follow-up branch. Do not clear or mutate runs until the implementer confirms which local database and run records are disposable and required for any verification.

## Semantics contract

All dimensionless normalized values sent to Jev are finite decimals in inclusive `[0, 1]`, serialized to three decimal places. The field definition states what each endpoint means; higher is not universally better.

| Field | Source range | Jev range and direction | Deterministic interpretation |
|---|---:|---|---|
| `panic` | 0–100 | 0 none, 1 overwhelming pressure | Engine-calculated from unresolved concern severity and time; recovery follows resolved concerns. Informs urgency, but neither triggers a decision nor forces an action. |
| `hunger`, `thirst`, `fatigue` | 0–100 | 0 satisfied/rested, 1 critical unmet need | Engine accrues these meters and offers feasible needs-related choices at its thresholds. |
| `patience` | 1–10 | 0 low, 1 high tolerance for waiting | Stable profile trait; higher patience lengthens the engine's wait review interval. |
| `composure` | 1–10 | 0 low, 1 high ability to remain deliberate | Stable profile trait; higher composure slows engine-calculated panic growth. |
| `risk_tolerance` | 1–10 | 0 cautious, 1 risk tolerant | Stable preference that may inform Jev's choice; does not change eligibility or make an infeasible option legal. |
| relationship `trust` | 1–10 | 0 no trust, 1 high trust | Relationship-specific opinion; every value retains explicit owner and target. It does not imply knowledge or consent. |

Conversions are `raw / 100` for 0–100 meters and `(raw - 1) / 9` for 1–10 traits. Clamp only at the established source boundaries and quantize at the wire boundary; do not round intermediate engine state. Age remains integer years, simulation timestamps and durations remain seconds, counts remain integers, and categorical values remain named. Choice probability `[0,1]` is not a person-state field. Jev Score's 0–3 rubric is ordinal and remains separate.

The static descriptor must explain the above meanings and consequences once per request, not duplicate a long legend for every person. The context-semantics identifier must be recorded on each frozen request and run configuration. Replay uses the frozen packet and its recorded semantics version. A mismatch between simulation version, packet schema and descriptor is a hard validation error before Jev is called.

## Task 1: Trace current request/version contracts and lock the wire schema

**Files:** Inspect `backend/simulation/domain/versions.py`, the current `domain/v4` perception/scheduler paths, `backend/simulation/services.py`, Jev request construction/client validation, frozen decision persistence, run creation and existing tests. Record relevant locations in the PR discussion; do not add a development receipt to the repository.

- [ ] Confirm all live and offline request paths that serialize person context, and identify the single shared point where the semantics descriptor can be added without bypass paths.
- [ ] Confirm the frozen request stores enough information to reproduce the exact v5 person values and descriptor after source state changes.
- [ ] Define and document the v5 packet envelope, including `simulation_version`, `context_semantics_version`, descriptor identifier, clock, person context, situation/reason and legal options.
- [ ] Confirm every scalar source is in the declared source range and relationship trust retains both endpoints. Resolve any mismatch in code or narrow the descriptor before implementation; do not silently invent missing semantics.
- [ ] Confirm startup/run creation rejects stale simulation/context version combinations before creating a run or calling Jev.

## Task 2: Add the v5 semantics projection and version registration

**Files:** Add `backend/simulation/domain/v5/` for the versioned context projection and scenario delegation as required by the current v4 structure; update `backend/simulation/domain/versions.py`; update run creation and any API/schema version display that derives from the registry; add focused tests under `backend/tests/`.

- [ ] Register v5 as the sole current simulation version through the existing version registry. Remove or replace the v4 current-path registration rather than adding scattered version constants.
- [ ] Implement pure conversion functions for the declared scalar fields. Reject NaN/infinity and invalid source types/ranges; preserve source value for engine mechanics and normalize only the Jev-facing projection.
- [ ] Implement the static semantics descriptor as typed/validated data. Include definition, stable/dynamic classification, endpoints/direction and deterministic effect for each field. Ensure wording does not claim panic directly forces behavior.
- [ ] Make the v5 perception projection include the descriptor once and values per person, while preserving natural-unit fields, relationship ownership, history provenance, personal knowledge and available choices.
- [ ] Stamp the v5 simulation and context-semantics versions into run configuration and each frozen decision request. Ensure validation fails before a paid call if they disagree.
- [ ] Keep v4 execution code out of the live path and remove obsolete branches only where the current-only registry contract makes them unreachable. Do not rewrite historical run data.

## Task 3: Prove wire semantics and runtime-path coverage

**Files:** Add or update focused tests in `backend/tests/` for conversion, descriptor validation, live request preparation, run version registration and frozen request replay.

- [ ] Test conversion at lower bound, midpoint and upper bound for each source range, including exact expected three-decimal wire values. Include a non-round source meter value to prove quantization occurs only at serialization.
- [ ] Test rejection of out-of-range, nonnumeric and nonfinite values with no Jev invocation. Demonstrate the test fails when conversion is bypassed or the version check is removed, then restore the implementation.
- [ ] Test the actual v5 worker request-preparation route so it is proven reachable: construct a v5 run, prepare an eligible decision and inspect the outgoing typed request. Assert one semantics descriptor, normalized values, person-specific options, and preserved owner/target, source and time fields.
- [ ] Test natural units and named categories remain unchanged, and that v4/stale descriptor requests fail before provider invocation rather than being silently reinterpreted.
- [ ] Test frozen request replay retains the same versioned context and does not regenerate values from subsequently changed person state.
- [ ] Use existing tests as the primary coverage when they already prove these behaviors; add no shape-only test and no broad unrelated suite. Run focused tests during implementation and the repository's required checks at the handoff gate.

## Task 4: Refresh docs and close the semantics handoff

**Files:** Update `README.md` only if it documents the current simulation version or Jev request fields; update `.agents/specs/jev-grouped-decision-efficiency.md`, `.agents/plans/people-routines-history/roadmap.md`, and this plan as completed work requires.

- [ ] Document the active person-state scales and simulation/context version where a contributor can find them. Keep the runtime descriptor as the actual source used to construct Jev packets.
- [ ] Confirm the live individual decision path uses v5 semantics and no batching behavior changed.
- [ ] Record any provider serialization limitation or added token overhead that changes how the later grouping benchmark must be measured.
- [ ] Keep raw provider packets, response logs and evaluation outputs in scratch storage, not Git.
- [ ] Update roadmap status and write the just-in-time grouped evaluation plan only after this stage is implemented and reviewed. Do not execute grouped paid calls as part of this plan.

## Plan-readiness gate

Before implementation, verify that the current PR #6 head is still the intended base, this plan's paths and provider schema match that head, all source scalar ranges and mechanics are backed by code, and the local database/run handling has a safe verification route. If any point fails, revise the plan first. Implementation is not authorized by this draft alone.
