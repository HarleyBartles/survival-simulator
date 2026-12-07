# Jev person-state semantics implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers-plus:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Jev a consistent, versioned account of dimensionless person-state values and what they mean, without changing deterministic simulation mechanics.

**Architecture:** Keep simulation mechanics in the v4 engine and register v5 as its current snapshot/request contract. The v5 scenario wrapper delegates to v4 generation and mechanics, stamps snapshot version 5, and records `hotel-person-state-v2` in configuration. A v5 person-state projection wraps v4 perception, normalizes only the decision copy, and adds a versioned descriptor under a fixed `decision_contract` field. The generic context ranker must carry that descriptor in every Score and Choice decision envelope, not score it as an optional candidate. Store simulation and semantics versions on each frozen Decision request; validate them before the first provider call. Keep natural units and named categories intact. Individual Score-then-Choice remains the only live path; no batching or deterministic mechanics change. Keep the offline dataset exporter on the same current v5 projection so evaluation tooling can consume new frozen runs.

**Tech Stack:** Python, Django, MySQL, existing typed Jev Choice client and frozen request/history records.

**Execution Strategy:** Use `executing-plans` with Native inline execution. The v5 projection, version registry, frozen request and Jev envelope are tightly coupled; a single integration context keeps their version contract aligned. Add one fresh whole-branch review after the focused and regular backend checks.

**Plan prerequisite:** Refreshed against merged PR #6 at `4dc3ac2`. Implement on `feature/jev-person-state` from that main commit. The user's goal authorizes this implementation. Do not clear or mutate run data; test a new v5 run and confirm an old v4 request is rejected before a provider call.

## Semantics contract

All modeled dimensionless person values sent to Jev are finite JSON numbers in inclusive `[0, 1]`, rounded to at most three decimal places at the serialization boundary. JSON numeric encoding does not preserve trailing zeroes. Each field definition states its direction; higher is not universally better.

| Field | Source range | Jev range and direction | Deterministic interpretation |
|---|---:|---|---|
| `panic` | 0–100 | 0 none, 1 overwhelming pressure | Engine-calculated from unresolved concern severity and time; resolved concerns allow recovery. Informs urgency, but neither triggers a decision nor forces an action. |
| trait `patience` | 1–10 | 0 low, 1 high tolerance for waiting | Stable profile trait; review duration is the purpose-specific base multiplied by `0.5 + raw_patience / 10` (0.6–1.5). |
| trait `composure` | 1–10 | 0 low, 1 high ability to remain deliberate | Stable profile trait; higher composure lowers engine-calculated panic growth under the same concern. |
| trait `risk_tolerance` | 1–10 | 0 cautious, 1 risk tolerant | Stable preference that may inform Jev's choice; it does not change eligibility or make an infeasible option legal. |
| trait `assertiveness` | 1–10 | 0 unassertive, 1 assertive | Stable preference that may inform Jev's choice; it has no separate mechanical effect. |
| trait `trust` | 1–10 | 0 generally distrustful, 1 generally trusting | Stable general social disposition. It is distinct from relationship-specific trust and does not grant knowledge or consent. |
| relationship `trust` | 1–10 | 0 no trust, 1 high trust | Relationship-specific opinion; every value retains explicit owner and target. It does not imply knowledge or consent. |
| `hunger` | 0–`fatal_hunger` (currently 2000) | 0 satisfied, 1 fatal | Engine accrues 10 units per hour. An urgent-need reason/choice is due at `urgent_need_thresholds.hunger` (currently 500, or 0.250); reaching the fatal threshold kills the person. Normalize by the run's fatal threshold. |
| `thirst` | 0–`fatal_thirst` (currently 1500) | 0 satisfied, 1 fatal | Engine accrues 15 units per hour. An urgent-need reason/choice is due at `urgent_need_thresholds.thirst` (currently 400, or 0.267 after rounding); reaching the fatal threshold kills the person. Normalize by the run's fatal threshold. |
| `fatigue` | 0–`travel_fatigue_threshold` (currently 100) | 0 rested, 1 at/above travel penalty | Engine accrues 5 units per hour and rest reduces it. At threshold the person gets an urgent-need reason and travel time is multiplied by 2.25. Clamp the Jev value to 1 if engine fatigue exceeds threshold. |

Conversions are `panic / 100`, `(trait - 1) / 9` for each 1–10 profile and relationship trait, `hunger / fatal_hunger`, `thirst / fatal_thirst`, and `fatigue / travel_fatigue_threshold` capped at 1. Bounds are checked against v5 scenario configuration; invalid or non-finite sources fail before Jev. Do not round internal simulation state. The `stress` need is currently an inert zero placeholder; omit it from v5 Jev context until mechanics and a range are defined. Age remains integer years, timestamps/durations seconds, counts integers and categories named. Choice probability `[0,1]` is not a person-state field. Jev Score's 0–3 rubric is ordinal and separate.

The descriptor explains meanings and consequences once in the fixed decision envelope, not once per person and not as an optional rankable candidate. It includes the run's urgent/fatal thresholds so Jev can interpret normalized hunger, thirst and fatigue values. Score and Choice both receive that envelope. Record simulation version and context-semantics identifier in run configuration and each frozen request. Replay uses the frozen packet and answer. A mismatch between simulation version, packet schema and descriptor is a hard validation error before Jev is called.

## Task 1: Trace current request/version contracts and lock the wire schema

**Files:** Verified `backend/simulation/domain/versions.py`, `domain/v4` perception/scheduler/rules/travel, `backend/simulation/services.py`, `backend/simulation/jev.py`, `backend/simulation/context_candidates.py`, frozen Decision JSON and run snapshot persistence.

- [x] Trace request path: `services.prepare_moment` uses the version handler's perceiver to persist the frozen Decision request; the worker passes that exact request to Jev. The version handler's prepare function chooses due actor IDs, then service rebuilds each context. The generic context ranker must preserve `decision_contract` in its fixed envelope for both Score and Choice.
- [x] Frozen Decision JSON and initial/checkpoint snapshots retain all needed values; no new model column or migration is required.
- [x] Envelope fields: `simulation_version`, `context_semantics_version`, `decision_context_mode`, `context.decision_contract`, clock, person context, reasons/concerns and legal options.
- [x] Verified profile traits are 1–10, v4 adds patience/composure 1–10, panic is capped at 100, hunger/thirst fatal limits are 2000/1500, urgent thresholds 500/400, fatigue urgent/travel threshold 100. Relationship trust starts at 2 and rises to 10. `stress` has no engine writer and remains zero; it will be omitted from Jev context.
- [x] The registry accepts only its current version; new-run creation derives that version from the registry. V5 will reject stale request/context metadata before transport. No existing run is rewritten.

## Task 2: Add the v5 semantics projection and version registration

**Files:** Add `backend/simulation/domain/v5/person_state.py`, `scenario.py`, `perception.py`, and `scheduler.py`; update `backend/simulation/domain/versions.py`, `backend/simulation/context_candidates.py`, `backend/simulation/services.py`, `backend/simulation/jev.py`, `backend/simulation/batching_eval/dataset.py`, `README.md`, and focused tests under `backend/tests/`.

- [x] Register v5 as sole current version. Reuse v4 actions, evolve, eligibility, interruption and deterministic mechanics; add a v5 scenario wrapper that delegates seeded v4 generation and changes only snapshot/config versions.
- [x] Implement pure normalization for five 1–10 traits, panic, hunger, thirst and fatigue using the run's actual need thresholds. Reject booleans, unsupported types, non-finite and out-of-range values; preserve engine state and normalize only the Jev-facing projection. Omit inert `stress` from Jev context.
- [x] Implement the semantics descriptor with meaning, direction, source conversion, stable/dynamic classification, deterministic effects and urgent/fatal need thresholds. Include `assertiveness` and distinguish general trust disposition from relationship trust.
- [x] Make v5 perception preserve natural units, relationship owner/target, history provenance, personal knowledge and named categories while normalizing modeled scalars and adding one descriptor.
- [x] Keep `decision_contract` mandatory in the generic ranker envelope so both Score and Choice receive it outside candidate ranking.
- [x] Stamp simulation/context versions from the registry on run configuration and frozen requests. Validate versions and decision mode before any Jev call; expose a clear error without network access.
- [x] Route v5 through the v5 serializer and scheduler. Keep v4 mechanics intact for reuse and direct tests; do not rewrite or clear old run data. Update the offline batching exporter to emit current v5 semantics.

## Task 3: Prove wire semantics and runtime-path coverage

**Files:** Add or update focused tests in `backend/tests/` for conversion, descriptor validation, live request preparation, Jev request validation, run version registration and frozen request replay.

- [x] Test lower bound, midpoint and upper bound conversion for traits and panic, urgent/fatal thresholds for hunger/thirst, and fatigue saturation. Include a non-round source value to prove rounding occurs only at the decision boundary.
- [x] Test out-of-range, unsupported, boolean and non-finite values with a transport spy that proves Jev is not called. Demonstrate the test fails when normalization or version validation is bypassed, then restore.
- [x] Test `create_run` and `services.prepare_moment` produce a v5 frozen request with consistent metadata and descriptor. Assert the Jev Score and Choice bodies both receive exactly one fixed descriptor, normalized fields, legal person-specific options, and preserved owner/target/source/time fields.
- [x] Test natural units and named categories remain unchanged, and stale version/descriptor requests fail before provider invocation. Replay saved answers without provider access.
- [x] Test frozen request replay retains the same versioned context and does not regenerate values from subsequently changed person state.
- [x] Keep the offline dataset exporter on current v5 requests and prove its output contains the v5 contract. Run focused tests and the regular backend suite at the handoff gate.

## Task 4: Refresh docs and close the semantics handoff

**Files:** Update `README.md`, `.agents/specs/jev-grouped-decision-efficiency.md`, `.agents/plans/people-routines-history/roadmap.md`, and this plan.

- [x] Document simulation v5, normalized person-state scales and their mechanical meanings. Keep the runtime descriptor as the actual source used to construct Jev packets.
- [x] Confirm the live individual decision path uses v5 semantics and no batching behavior changed.
- [x] Record any provider serialization limitation or added token overhead that changes how the later grouping benchmark must be measured.
- [x] Keep raw provider packets, response logs and evaluation outputs in scratch storage, not Git. No paid calls were made in this stage.
- [x] After clean fresh subagent review and merge of PR #7, update the roadmap and refresh the grouped evaluation plan as `.agents/plans/people-routines-history/04-grouped-boundary-evaluation.md`. Grouped paid calls remain outside this plan.

## Plan-readiness gate

Before implementation, verify that the feature branch starts at merged PR #6 main, source ranges and deterministic effects match the current code, the fixed descriptor fits Jev's actual Score and Choice packets, and focused tests can run against the shared local MySQL test service. If any point fails, revise the plan first. The user has authorized completion of the roadmap goal and this next stage.
