# Plan 03: Seeded bootstrap invariants

> **For agentic workers:** Read the governing v2 simulation invariants and the simulation-modeling skill before changing generation rules. The user authorized inline roadmap execution and wants each PR reviewed independently before merge into `codex/version-2-simpy`.

**Goal:** Close the bounded seeded-bootstrap gate with direct evidence that profile variation does not leak into person-level bootstrap randomness, generated outcomes are seed-reproducible, and storm exposure produces the persisted condition it claims to cause.

**Status:** Complete, merged in PR #50 at `053126c` after fresh review.

**Implementation base:** `codex/version-2-simpy@45cfe451c26d8be764521ad306aa7432071961f2` (PR #49 merged).

**Spec:** [Simulation invariants](../../docs/v2/simulation-invariants.md), [feature map](../../docs/v2/feature-map.md), [roadmap stage 3](../../docs/v2/roadmap.md), and [codex and personal-knowledge design](../../docs/v2/codex-and-personal-knowledge-design.md).

**Execution lane:** Inline branch `codex/v2-seeded-bootstrap`, PR into `codex/version-2-simpy`, one fresh independent Luna review of the exact final head.

## Current implementation and evidence

- `world/bootstrap.py` runs a no-Jev SimPy environment from Day 1 00:00 to 18:00. It derives prior routines, applies time-based need growth/recovery, makes seeded choices from shared engine-generated options, schedules arrivals and outings, reacts to 16:00 storm exposure, and returns person state plus causal event specifications.
- `_person_rng(seed, person_code)` gives each person a deterministic stream derived from the root seed and stable person code. `world/scenario.py` separately uses a scenario `random.Random(seed)` for profile/party construction and a seeded Faker instance for names. The outputs are stored as people, events, and evidence; later replay reads persisted data rather than rerunning the generator.
- Existing `world/test_bootstrap.py` checks same-seed state and event replay, cross-seed population variation, event chronology, fixed 16:00 and 18:00 clocks, rain exposure, everyone inside at handoff, and the manager-to-staff road report with guests kept uninformed.
- The current rain test checks that every wet person has an exposure event but not the reverse. Existing tests vary seeds but do not directly guard that a name-only profile edit cannot perturb another person's generated choices.
- No distribution-quality or long-run population-plausibility claim is part of this closure. The test is an invariant check, not a calibration study.

## Decisions and boundaries

- Keep fixed scenario facts fixed: storm begins at 16:00, everyone is in the hotel by 18:00, road starts closed, the manager receives the closure report first and shares it with staff. Keep these values distinct from seeded individual variation.
- Keep variation seed-driven and explainable. Profile/name generation must not consume or shift person bootstrap-choice randomness. Preserve per-person streams; don't add random variation merely to force a target behavior count.
- Wetness is an effect/condition caused by being outdoors after the storm begins, never an assigned starting flag. Prove exposed actors and final wet conditions match for the bounded bootstrap fixture/run.
- Keep the lead-up independent of Jev; it uses shared eligible activities and mechanical SimPy execution. Do not redesign its choice weights or add runtime decisions in this closure.
- Keep the existing ruleset/version identity single-sourced. Persist generated state and event/evidence records; do not promise that the same seed regenerates the same history across arbitrary Python/Faker versions.
- Do not begin identity beliefs in stage 2c.3 before encounter-grounded evidence exists. Do not expand to hotel topology/staff tasks until stage 3 is closed.

## Files and responsibilities

- `world/test_bootstrap.py`: add a focused deterministic test proving a name-only profile edit leaves operational state/events unchanged for all people; strengthen rain exposure and condition consistency.
- `world/bootstrap.py`: change only if a new test identifies a concrete mismatch. Keep seeded RNG ownership and SimPy time logic easy to inspect.
- `docs/v2/feature-map.md`, `docs/v2/roadmap.md`: close 2c.2 after PR #49 and accurately describe stage 3 evidence and limits.
- `docs/v2/simulation-invariants.md`: no new invariant unless the test reveals a durable missing rule; existing invariants 9, 12, and 13 govern this work.

## Acceptance

- The no-Jev bootstrap returns the same persisted person state and event history for the same seed in the same code/runtime. A distinct seed produces a different generated population/history without changing fixed storm/handoff facts.
- Renaming a profile while keeping its stable person code and all behavior inputs fixed does not change any person's bootstrap choices, state, event times, or event causes. The test must compare actual bootstrap outputs, not a duplicated copy of the RNG helper.
- Every event actor exposed to rain at the storm boundary has `conditions.wet == true`; no person is wet without a causally linked exposure event. All event times and causal sequence references are valid, and no one is outside at 18:00.
- Manager and staff knowledge remain owner-scoped: manager learns the report first, staff learn only through the later internal briefing, and guests do not gain road knowledge from the report.
- No changes to Jev usage, action eligibility, live-run decisions, or choice weights. No claim of plausible population distributions without a wider statistical evaluation.
- Run the focused bootstrap tests, backend `manage.py test world --keepdb`, migration dry run, system check, frontend lint/build if frontend files change, and `git diff --check`.
- Update the feature map and mark stage 3 complete only after exact-head fresh review and merge; then fast-forward the v2 checkout and JIT-plan stage 4.

## Task 1: Prove the missing RNG isolation invariant

**Files:** `world/test_bootstrap.py`.

- [x] Add a minimal profile-set fixture for `simulate_bootstrap_day` with reachable hotel locations, one guest party and staff post.
- [x] Run the same seed twice with only one person's display name changed. Compare all non-name final states and every generated event field; prove no person's decisions or history changed.
- [x] Deliberately make the test fail by including the display name in bootstrap RNG derivation; restore the behavior and verify the test passes.

## Task 2: Close the cause and handoff checks

**Files:** `world/test_bootstrap.py`, only touch `world/bootstrap.py` if evidence requires it.

- [x] Assert both directions of the storm-condition relationship: exposed actors are wet and every wet person has an exposure event.
- [x] Confirm the existing fixed-time, manager-first knowledge, all-inside handoff, seeded replay, and causal-order tests still exercise the persisted scenario output.
- [x] Keep the test workload bounded; do not add a multi-thousand-run statistical suite to the normal full test path.

## Task 3: Update the roadmap, review and merge

**Files:** this plan, `docs/v2/feature-map.md`, `docs/v2/roadmap.md`, optionally the bootstrap design notes if semantics change.

- [x] Update the feature map from source and test evidence, state that stage 2c.2 is complete in PR #49, and keep 2c.3 explicitly pending encounter evidence.
- [x] Run the acceptance validation and inspect the final diff.
- [x] Commit and push, create PR #50 into `codex/version-2-simpy`, obtain a fresh review of its exact head, merge after green review and checks, then fast-forward the v2 checkout to `053126c`.
- [x] Refresh stage 4 against the merged topology and bootstrap code before writing its implementation plan; see [Plan 04](04-hotel-topology-movement-inspection.md).

## Research grounding

SimPy treats its environment as the owner of logical time and event scheduling; `run(until=...)` stops at a time boundary, with event-at-boundary behavior needing explicit attention. The generator already uses `Environment(initial_time=0)` and stops at `LIVE_START`; retain exact storm/handoff tests rather than inferring boundary behavior from the API alone. [SimPy environments](https://simpy.readthedocs.io/en/stable/topical_guides/environments.html).

Python documents that seeded pseudorandom streams can reproduce `random()` for compatible seeders, while most other algorithms can change between Python versions. This supports persisting generated history and ruleset identity; it does not justify a seed-only cross-runtime replay promise. [Python random reproducibility](https://docs.python.org/3/library/random.html#notes-on-reproducibility).

Dwarf Fortress world-generation discussions describe staged generation where the historical cast and relationships develop alongside world events, with mechanics carried into play rather than selecting outcomes to force a preferred story. This is a design cue, not a parity target; the hotel bootstrap should stay compact, rule-driven, inspectable, and explainable through persisted events. [Bay 12 Games, World and History Generation](https://www.bay12games.com/media/df_talk_4_transcript.html), [Tarn Adams interview on world generation](https://www.gamedeveloper.com/programming/how-tarn-adams-upgraded-and-optimized-dwarf-fortress-for-its-official-steam-release).
