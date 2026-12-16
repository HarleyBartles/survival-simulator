# Plan 05a: Pressure progression and activity rates

> **Execution:** Completed inline on `codex/v2-pressure-progression`. PR #54 merged the implementation into `codex/version-2-simpy` at `97a8436cebb462122de51b5b0879a47e73a7b83d`. Stage 5b replaces the old broad lifecycle scope with grounded intention/activity choice; shared failure/recovery mechanics are planned separately in Stage 5c.

## Goal

Make normalized needs advance consistently as simulation time passes, regardless of how many unrelated event boundaries divide that time. Move the live rest rate out of a one-off engine special case and into the typed activity catalog so Jev and the deterministic engine receive the same documented meaning.

## Current base and evidence

- **Base:** `codex/version-2-simpy@31038c2e4113084ab446cb3cbf70d84ba7d735a2` (PRs #44-#53 merged).
- `PressureDefinition.growth_per_hour` is the common source for bootstrap and runtime growth, but both paths use floating point and round every accrual to three decimals (`world/bootstrap.py::_clamp`, `world/engine.py::_clamp`). Runtime also stores every pressure in a three-decimal `DecimalField` and rounds again in `world/services.py::advance_run`.
- This makes elapsed-time results depend on unrelated boundaries. For example, hunger starting at 0.1 with the catalogued 0.055/hour rate yields 0.155 after one 3,600-second update but remains 0.100 after 3,600 one-second updates.
- Live `rest` has a catalogued one-time fatigue effect and a separate `activity_code == rest` engine branch that changes its rate only during a running service stage. The branch inspects activity state after SimPy processes the boundary, so an activity finishing at the boundary can lose its rate over the interval that just elapsed. Bootstrap sleep uses another hardcoded fatigue rate.
- `ActivityDefinition` is serialized in Jev's frozen packet. Its current one-time effect is described by `CODEX["activity_effect"]`; the runtime contract version is centralized in `world/codex.py::CONTRACT_VERSION`. The bootstrap ruleset identity is centralized in `world/scenario_contract.py::BOOTSTRAP_RULESET_ID`.
- SimPy 4.1.2 is already pinned. Its event-driven `Environment` and `Timeout` are suitable for advancing to the next meaningful boundary; its `Resource` queues and cancellation behavior are already used for service capacity. This slice needs no replacement scheduler or new dependency.

## Design decisions

- Keep pressure in the normalized 0..1 range and keep the current `growth_per_hour` and completion-effect values. Store and calculate pressures at 12 decimal places internally and in MySQL, with one named precision/quantum and an explicit rounding mode. User-facing percentages may remain rounded for display.
- Use `Decimal` from canonical string values for pressure deltas, elapsed seconds, threshold deadlines, and activity per-hour effects. Keep Jev packet fields numeric; do not serialize decimal values as prose strings.
- Extend `ActivityDefinition` with typed `ongoing_effects_per_hour`, separate from effects applied once on completion. Document the ongoing effect as applying only during the activity's running service phase and as additive to baseline growth. For current fatigue growth of `+0.035/hour`, encode rest as `-0.14/hour`, yielding the existing net `-0.105/hour`; preserve the existing completion effect in this slice. Bootstrap sleep recovery is `-0.072/hour`, additive to baseline growth.
- Apply each interval's pressure change using the activity phase that was active over that elapsed interval, then resolve completion/interruption effects at its endpoint. A service completion at time `t` receives its ongoing effect through `t`; no ongoing service effect accrues during travel or resource waiting. Threshold deadlines use the net rate active during the interval and are recomputed after activity transitions.
- Use one shared pressure-arithmetic helper in bootstrap and live advancement. Preserve the bootstrap sleep-recovery rate and schedule, but express it as a named per-hour ongoing effect passed to that helper. Keep seed inputs and RNG stream ownership unchanged.
- Bump `CONTRACT_VERSION` once because the serialized activity definition now includes rate semantics. Bump `BOOTSTRAP_RULESET_ID` once because bootstrap precision/output changes. Leave consumers importing those constants; do not duplicate version literals or add a change-detector test. Existing ADR-0017 already requires a single centralized contract version and permits clearing obsolete local runs.
- Do not add a package, migration compatibility layer, new decision option, new Jev wakeup, duty, failure/retry policy, or demographic/profile variation. Stage 5b will handle generic lifecycle failure, interruption/retry and recovery.

## Files and responsibilities

- `world/pressures.py` (new): named precision, conversion/clamping, shared elapsed-pressure integration, and threshold-time calculation.
- `world/codex.py`: contract version, rate/effect field types and meanings, activity catalog rates, and packet terms.
- `world/models.py` plus a new migration: increase pressure storage precision without changing normalized limits.
- `world/bootstrap.py`: use shared arithmetic for passive growth and named sleep recovery; preserve per-person seeded scheduling and decisions.
- `world/engine.py`: use the shared arithmetic, derive service rates from activity definitions, integrate the interval's start-of-interval phase before applying its due effects, and schedule only reachable positive-rate pressure thresholds.
- `world/services.py`: retain precision when projecting and persisting pressure values; continue freezing choices only for people affected at the boundary.
- `world/test_pressure.py`, `world/test_engine.py`, `world/test_bootstrap.py`, and `world/test_api.py`: prove partition behavior, activity timing, threshold behavior, bootstrap reproducibility and packet semantics through observable contracts.
- `.agents/roadmaps/version-two/feature-map.md` and `.agents/roadmaps/version-two/roadmap.md`: record the verified pressure behavior and split remaining Stage 5 lifecycle work into a later slice.

## Acceptance

- For the same pressure, elapsed seconds, and rate changes, a single interval and varied partitions (including 3,600 one-second intervals) produce values within `0.000000002` normalized units. A regression assertion must fail on the current three-decimal implementation for the reason it exists.
- Integration includes bootstrap passive growth and sleep, runtime baseline growth, runtime rest service, movement, resource waiting, completion and interruption. Only the rates active in each simulated interval contribute; activity completion effects apply once, after elapsed effects, and never on interruption.
- A rest completing or being interrupted at the earliest boundary accrues its rate through exactly that boundary. It has no rate effect during travel or resource wait. Other activities without ongoing effects retain their current completion-only effects.
- A pressure threshold is scheduled only when the person's current net rate can reach it. It occurs at the first whole simulated second at or above the threshold, produces one causal event, and joins all tied threshold events in the same boundary. People who have no eligible opportunity do not receive a fabricated decision.
- Existing SimPy tie ordering, activity/resource state, frozen person-specific packets, deterministic logical time, run recovery transaction, seeded bootstrap determinism and same-seed reproducibility remain intact. The engine introduces no additional Jev call at a non-decision boundary.
- Same bootstrap seed reproduces the same resulting state/history under the bumped ruleset; different seeds continue to vary. No claims about distribution quality or broader population diversity are added.
- Schema/model checks pass. The codex endpoint and frozen Jev packet explain the ongoing-effect unit and phase. No new dependency is required.

## Tasks

### Task 1: Establish a falsifiable pressure contract

- [x] Add partition tests for equal elapsed time, baseline growth, runtime rest, bootstrap sleep, threshold crossing, completion and interruption. Include deterministic irregular partitions as well as one-second partitions.
- [x] Run the partition assertion against current code and prove it fails with the known repeated-rounding drift, then keep the failure rationale tied to the pressure result rather than implementation shape.
- [x] Add tests for completion-boundary rate accounting and verify movement/resource-wait phases do not receive service effects.

### Task 2: Centralize pressure arithmetic and packet meanings

- [x] Implement named Decimal precision, rate conversion, normalized clamping, elapsed integration and first-whole-second threshold calculation in `world/pressures.py`.
- [x] Add `ongoing_effects_per_hour` to the typed activity definition and codex terms; express rest recovery and bootstrap sleep recovery as named per-hour effects.
- [x] Bump only the centralized Jev contract and bootstrap ruleset constants; preserve their use across APIs, stored runs and packet creation.

### Task 3: Apply pressure rates at bootstrap and live boundaries

- [x] Increase all normalized pressure columns to 12 decimal places while retaining 0..1 check constraints.
- [x] Replace bootstrap and live three-decimal per-boundary rounding with the shared integrator; keep bootstrap schedules and RNG streams unchanged.
- [x] In live SimPy advancement, integrate the time interval using the activity phase active before the boundary is resolved, then apply completion effects and collect same-time threshold/completion events in deterministic order.
- [x] Calculate threshold deadlines from net pressure rate, recomputing them when an activity starts, completes or is interrupted.
- [x] Persist exact-enough pressure values through `advance_run` without formatting them back to three decimals; continue exposing numeric values to Jev/API consumers.

### Task 4: Validate and close Stage 5a

- [x] Run focused tests, the full backend suite, migration checks, Django checks, frontend lint/build if packet/API output changes, and `git diff --check`.
- [x] Run seeded bootstrap cases and a 100-person calm scripted run through pressure thresholds; inspect same-time events, eligible decision counts, activity rates and rate effects around completion.
- [x] Compare equal elapsed time under different boundary partitions and confirm the independent regression test passes within its stated tolerance.
- [x] Update the feature map and roadmap with only verified Stage 5a behavior; leave intention/activity selection (5b) and lifecycle/failure work (5c) pending.
- [x] Obtain a fresh independent exact-head review, address findings, merge only with clean review and green available checks, then fast-forward `codex/version-2-simpy`. Fresh review was clean after migration line-ending normalization; PR #54 merged at `97a8436`, and the v2 integration checkout was fast-forwarded.

## Research

- SimPy's event-driven environment advances by scheduled events; `peek()` and `step()` expose the next event boundary without fixed-time polling. This supports preserving logical simulation time while need changes are integrated across elapsed intervals. [SimPy environments](https://simpy.readthedocs.io/en/4.1.1/topical_guides/environments.html), [SimPy events](https://simpy.readthedocs.io/en/4.1.1/topical_guides/events.html).
- SimPy `Resource` queues requests when capacity is exhausted, and request cancellation/release must be handled on interruption. This supports retaining existing resource semantics while Stage 5a only clarifies which pressure rates apply during service. [SimPy shared resources](https://simpy.readthedocs.io/en/4.1.1/topical_guides/resources.html).
- Python's standard `decimal` module provides exact decimal representation and explicit precision/rounding controls; it is sufficient for normalized scalar evolution, so this work does not need a new numeric package. [Python Decimal documentation](https://docs.python.org/3/library/decimal.html).
