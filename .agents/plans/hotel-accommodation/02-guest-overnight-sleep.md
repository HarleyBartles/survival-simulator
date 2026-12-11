# JIT plan: guest overnight sleep foundation

**Branch:** `codex/guest-overnight-sleep`, from accommodation side branch merge `89fe1da` (PR #83).
**Upstream:** v2 `95a2ae66bd8dd787cdd8605e9461faa67ac4a0f4`; fetched before planning on 2026-12-11. No open PR currently targets `codex/version-2-simpy`.
**Design:** [hotel accommodation, sleep and management coverage](../../../docs/v2/hotel-accommodation-sleep-and-coverage.md).
**Scope:** dependency-independent guest sleep using assigned guest bedrooms. Staff lodging, reception requests, room-sharing, physical sleeping-place claims, deputy coverage and staff sleep remain out of scope.

## Current code evidence and boundaries

- `world/codex.py` defines fatigue growth at 0.035/hour, an offer threshold of 0.45, and `rest` as a 1,200-second activity with a -0.3 completion effect and -0.14/hour ongoing effect.
- Rest is already guest-eligible in private settings and restricted to on-break staff in staff-only settings. It is not a demonstrated sleep schedule or overnight lifecycle.
- Live simulation begins at 18:00. Guest bedrooms have persisted party assignments and personal-use checks from ADR-0032. There is no durable staff room grant, sleeping-place claim, or occupancy lifecycle.
- Existing SimPy activity persistence supports staged work, completion, interruption, events, and replay. Verify the exact threshold wake behavior and whether rest can be interrupted before choosing the sleep implementation.
- V2 7b reception is pending. Stage 2 staff room allocation is explicitly held until that queue or a reconciled shared precursor is available. Do not duplicate reception request/service behavior in this slice.

## Exit criteria

Demonstrate with falsifiable engine and service behavior that a guest can enter their own assigned room, choose sleep grounded in fatigue, and make sustained progress over an evening-to-morning interval without excessive repeated short rest loops. Show a non-fatigued guest does not gain a sleep option, unauthorized room use remains impossible, fatigue/time stay consistent across boundaries, applicable existing wake or interruption stimuli are delivered and attributed correctly, and persisted state resumes without inventing time or work. Do not claim sleep calibration, staff sleep, shared occupancy, management coverage, or readiness of the whole accommodation design.

## Tasks

### Task 1: Establish a measurable baseline and settle the narrow behavior

- [x] Trace the current live option, SimPy threshold, activity completion, interruption, persistence and restart paths for guest `rest`; write a short ruling in this plan with exact code references and observed values.
- [x] Use deterministic engine/service fixtures to measure whether repeated 1,200-second rests can represent an overnight interval, when fatigue crosses its next decision threshold, which other needs can wake the guest, and how many decisions occur between 18:00 and 08:00. Keep this separate from any local model run.
- [ ] Choose the smallest behavior that meets the exit criteria while preserving model choice and person-specific fatigue. **Blocked pending the human sleep-duration/wake rule below.** Do not silently add a fixed bedtime, an unagreed sleep duration, staff duty policy, or a new wake channel.
- [ ] Record whether this changes durable scenario semantics enough for an ADR amendment/new ADR. Follow the ADR workflow before implementation when a durable decision is required.

#### Task 1 ruling and measured baseline

`world/codex.py:655-658` sets fatigue growth to `+0.035/hour` with a `0.45` offer threshold; `world/codex.py:697-699` defines `rest` as 1,200 seconds, a `-0.3` completion effect and `-0.14/hour` ongoing fatigue effect. Since ongoing effects add to baseline rates, a guest resting loses `0.105 fatigue/hour` during service. `world/codex.py:754-761` makes rest interruptible only if its activity definition says so; rest currently does not set `interruptible_by_decision`. `world/rules.py:119-121` and `world/services.py:597-610` use this contract to suppress decisions for an open non-interruptible activity. Existing restart reconstruction persists the activity and remaining service duration through `_snapshot` and `advance_to_next_boundary` in `world/services.py` and `world/engine.py`.

An isolated disposable-DB scripted trace (run 10, seed 61311, controlled guest fixture, 18:00 to the first boundary after 08:00) gave the guest fatigue `0.45` at start and reset other pressures to zero. The guest started in their assigned room. The deterministic provider selected rest whenever it was offered, otherwise used the repository's `ScriptedProvider`. It produced seven owner decisions and two completed rest activities: 18:00-18:20 and 03:54-04:14, 40 minutes total. Fatigue reached `0.115` after the first activity and next crossed `0.45` at 03:54. Thirst thresholds occurred at 22:10, 02:20 and 06:30; hunger at 23:27; recreation at 03:00. They all happened outside the two 20-minute rest intervals. The trace therefore does not demonstrate an overnight sleep interval or any real wake-from-sleep behavior. It is a mechanics fixture, not a calibrated guest sample. The exact external trace script and the retained run are under the Task 1 scratch workspace and dedicated `survival_test` database; neither is a repository test receipt.

**Ruling:** The existing rest loop cannot stand in for overnight sleep: a guest can complete only a short rest, and no ordinary threshold can offer them a choice while rest is open. A longer sleep behavior needs both a completion/wake rule and a decision about which stimuli wake a guest. No fixed duration, morning time, or guest wake policy has been agreed in the accommodation design. This slice stops before implementation rather than inventing one. A new sleep activity with durable time and interruption semantics will need an ADR decision after the policy is chosen; ADR-0032 continues to own assigned-bedroom personal-use authorization.

**Human decision needed to unblock Task 1:** choose the first guest sleep duration/completion rule and which existing need thresholds, if any, may wake a sleeping guest. Staff sleep and new delivery channels remain deferred.

### Task 2: Implement the guest sleep behavior

- [ ] Write a behavior test that fails against the current short-rest baseline for the exact sleep gap demonstrated in Task 1. Do not test source shape or a test-only path.
- [ ] Implement the narrow typed activity/rule/engine behavior chosen in Task 1. Preserve the assigned-bedroom check in both option generation and final arrival; do not grant sleeping use from map capacity, room knowledge, job or party membership outside the current assignment rule.
- [ ] Keep sleep effects and time progression in the shared typed model used by live and bootstrap where applicable. If bootstrap is excluded, state the explicit handoff state and reason; do not imply bootstrap generated sleep history proves live sleep.
- [ ] Add service coverage for exact simulation-time progression, threshold behavior, completion/interruption attribution, and persistence/restart. Preserve saved decisions, event ordering, and state revision semantics.
- [ ] Add a falsifiable negative test for an ineligible/unauthorized case and perform a mutation check demonstrating the test fails when its guard or outcome is broken. Restore the mutation before continuing.

### Task 3: Prove the overnight path and document evidence

- [ ] Run a scripted guest-only trace from live 18:00 through at least 08:00 on multiple seeds, with representative low and high fatigue guests. Verify the target guest actually reaches their assigned room, sleep is selected from an eligible choice, elapsed time and fatigue are plausible under the typed rates, other pressures continue, and a restart boundary neither duplicates nor skips sleep.
- [ ] Capture choice count, time asleep/resting, decision count, interruptions/wake reasons, fatigue at start/end, event attribution, provider/fallback and packet sizes. Keep run data outside the repository and distinguish scripted from local d1 evidence.
- [ ] If local d1 is configured, run a bounded real-provider sample after scripted behavior passes; use the agreed hosted fallback and report each provider path. Do not use provider output as proof of engine eligibility or time effects.
- [ ] Refresh `docs/v2/feature-map.md`, this accommodation roadmap, design and ADR records from observed behavior. Update Stage 2's dependency status from live v2 state; retain the hold if 7b remains pending.
- [ ] Run focused tests, Django check, migration check, lint/build if affected, and `git diff --check`; do not run the full local gate or touch existing simulation databases/runs.
- [ ] Obtain a fresh independent review and green required checks before creating and merging a PR into `codex/hotel-accommodation-coverage`. Do not merge this branch directly into v2.

## Coordination guard

Before implementation, fetch v2 and inspect all open PRs, the accommodation side branch head, and the separate communication worktree. Rebase/merge upstream only when the actual dependency state warrants it; preserve the communication worktree and existing simulation runs. If v2 7b changes shared sleep, interruption, or request contracts while this slice is in progress, stop at the affected task, refresh this plan and re-resolve ownership before changing those paths.
