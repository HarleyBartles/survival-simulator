# JIT plan: guest overnight sleep foundation

**Branch:** `codex/guest-overnight-sleep`, from accommodation side branch merge `89fe1da` (PR #83).
**Upstream:** v2 `95a2ae66bd8dd787cdd8605e9461faa67ac4a0f4`; fetched before planning on 2026-12-11. No open PR currently targets `codex/version-2-simpy`.
**Design:** [hotel accommodation, sleep and management coverage](../../../docs/v2/hotel-accommodation-sleep-and-coverage.md).
**Accepted decision:** ADR-0033, guest sleep follows the seeded 6-9 hour bootstrap convention.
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
- [x] Choose the smallest behavior that meets the exit criteria while preserving model choice and person-specific fatigue. Do not add a fixed bedtime, staff duty policy, or a new wake channel.
- [x] Record whether this changes durable scenario semantics enough for an ADR amendment/new ADR. This adds durable live sleep timing/recovery semantics, so create a focused ADR before implementation, while keeping ADR-0032 as the room authorization boundary.

#### Task 1 ruling and measured baseline

`world/codex.py:655-658` sets fatigue growth to `+0.035/hour` with a `0.45` offer threshold; `world/codex.py:697-699` defines `rest` as 1,200 seconds, a `-0.3` completion effect and `-0.14/hour` ongoing fatigue effect. Since ongoing effects add to baseline rates, a guest resting loses `0.105 fatigue/hour` during service. `world/codex.py:754-761` makes rest interruptible only if its activity definition says so; rest currently does not set `interruptible_by_decision`. `world/rules.py:119-121` and `world/services.py:597-610` use this contract to suppress decisions for an open non-interruptible activity. Existing restart reconstruction persists the activity and remaining service duration through `_snapshot` and `advance_to_next_boundary` in `world/services.py` and `world/engine.py`.

Bootstrap already supplies a live-design precedent: `world/bootstrap.py:25` sets sleep recovery to `0.072 fatigue/hour`; `sleep_until_waking` at lines 580-590 draws a seeded wake time 6-9 hours after sleep starts and accrues that recovery; and the overnight guest path at lines 710-714 and 754-757 uses it. Routine needs accumulate during that interval; the bootstrap sleeper is not polled for need decisions until waking. This is a stronger continuity baseline than inventing a live-only bedtime or recovery rate.

An isolated disposable-DB scripted trace (run 10, seed 61311, controlled guest fixture, 18:00 to the first boundary after 08:00) gave the guest fatigue `0.45` at start and reset other pressures to zero. The guest started in their assigned room. The deterministic provider selected rest whenever it was offered, otherwise used the repository's `ScriptedProvider`. It produced seven owner decisions and two completed rest activities: 18:00-18:20 and 03:54-04:14, 40 minutes total. Fatigue reached `0.115` after the first activity and next crossed `0.45` at 03:54. Thirst thresholds occurred at 22:10, 02:20 and 06:30; hunger at 23:27; recreation at 03:00. They all happened outside the two 20-minute rest intervals. The trace therefore does not demonstrate an overnight sleep interval or any real wake-from-sleep behavior. It is a mechanics fixture, not a calibrated guest sample. The exact external trace script and the retained run are under the Task 1 scratch workspace and dedicated `survival_test` database; neither is a repository test receipt.

**Ruling:** Keep short `rest` for its current 20-minute recovery. Add a separate guest `sleep` activity, eligible only in the guest's currently assigned bedroom, with a seeded duration 6-9 hours from the moment the person chooses sleep. Match bootstrap's `0.072 fatigue/hour` ongoing recovery, with no additional sleep completion bonus. Hunger, thirst and recreation continue to accrue but do not wake the guest; sleep completes at its persisted wake time. A future delivered urgent event may interrupt sleep only after its real communication/request path exists. The local development set confirms these semantics align with generated hotel sleep history, and the user explicitly agreed to this recommendation. Derive sleep duration from a dedicated seed/person/simulation-time namespace, freeze the exact sampled duration in the option, and do not consume a shared random stream. This is an accepted spike rule, not a claim that the rates or 6-9 hour range are calibrated.

This adds durable live activity timing and recovery semantics, so add a focused ADR before implementation. ADR-0032 continues to own assigned-bedroom personal-use authorization. Staff sleep and new wake channels remain deferred.

### Task 2: Implement the guest sleep behavior

- [x] In `world/test_rules.py`, add behavior tests proving fatigue plus an assigned room exposes `sleep`, while below-threshold fatigue or a bedroom without a current assignment suppresses it. The first run failed against the undeclared activity; the behavior tests now pass.
- [x] Add `ActivityName.SLEEP` and its typed definition in `world/codex.py`; add scenario room offering in `world/scenario.py`. The option carries the 6-9 hour bounds, exact duration and recovery meaning; bootstrap reads the shared typed recovery value. Sleep has no completion effect.
- [x] In `world/rules.py` and `world/services.py`, derive one exact duration from a SHA-256 key containing run seed, owner identity, choice time and activity code. Freeze it in the option and persist the same selected estimate as the activity duration; no shared random stream is consumed.
- [x] Preserve the assigned-bedroom check in option generation, saved-answer application and final arrival. The generic room-use guard remains authoritative. Sleep is non-interruptible by routine thresholds and this slice adds no external wake event.
- [x] In `world/test_engine.py` and `world/test_services.py`, prove sampled duration bounds and key sensitivity, fatigue/time integration across ordinary pressure thresholds, no activity interruption or owner decision while sleep remains open, completion at the persisted wake time, and persistence through a service boundary.
- [x] Bump `BOOTSTRAP_RULESET_ID` to v15 and decision `CONTRACT_VERSION` to 30. Existing incompatible-ruleset coverage in `world/test_room_inventory.py` verifies older runs reject changes while remaining inspectable.
- [x] Mutation-check the assigned-room option guard and deterministic duration: bypassing the assignment guard made the unassigned-bedroom test fail; replacing the sampled duration with the midpoint made the seed/time sensitivity test fail. Both mutations were restored.

### Task 3: Prove the overnight path and document evidence

- [x] Run a scripted guest-only trace from live 18:00 through next-day 08:00 on two seeds with a high-fatigue target. The harness applied the eligible frozen sleep option at 18:00; subsequent decisions used the scripted provider. Run 12 (seed 61311) slept 25,227 seconds and woke at 90,027; run 13 (seed 61312) slept 26,025 seconds and woke at 90,825. Each first sleep had one completion event at the saved wake time, no interruption, and two ordinary owner threshold events during that sleep; a third threshold occurred during the next sleep interval. The persisted activity durations matched the frozen options. The service reconstructed and advanced persisted boundaries; no duplicate completion occurred. Both guests chose another sustained sleep after waking, which is permitted while fatigue remains above threshold.
- [x] Keep live run data outside the repository in the dedicated `survival_test` DB and scripts under `Z:\_agent-scratch\survival-simulator-4b5047d9\codex-guest-overnight-sleep-004c5844\02-guest-overnight-sleep\`. Each trace ended at simulated 08:02:08 next day. Owner decision counts were two per scripted run, the largest owner packets were 31,095 and 43,485 bytes, and the completion event remained owner-attributed. Engine tests separately verify fatigue reaches 0.578 from 0.8 after six hours asleep while hunger, thirst and recreation rise.
- [x] After scripted behavior passed, make one bounded local System One choice sample with the hosted Jev fallback configured. Run 14 (seed 61313) offered `rest` and `sleep`; local d1:3b selected `rest` with probability 0.8902 and assigned `sleep` probability 0.1098. The call took 6,088 ms and no fallback was used. This is a single choice signal, not calibrated preference or full overnight provider evidence.
- [x] Refresh `docs/v2/feature-map.md`, this accommodation roadmap, design and ADR references from observed behavior. Upstream remains at v2 `95a2ae66bd8dd787cdd8605e9461faa67ac4a0f4`; no open PR supplies reception 7b, so Stage 2 retains its dependency hold.
- [x] Run focused rules, engine and service tests, Django system check, migration check and diff whitespace check; no schema migration was needed. Keep the full local gate for the repository hook and preserve all existing simulation runs.
- [x] Obtain a fresh independent review and merge PR #84 into `codex/hotel-accommodation-coverage` at `9432cde`. The independent review returned no findings. GitHub reported no checks for the branch and no required status-check protection on the accommodation base; focused tests and Django/migration checks were green. Do not merge this branch directly into v2.

## Coordination guard

Before implementation, fetch v2 and inspect all open PRs, the accommodation side branch head, and the separate communication worktree. Rebase/merge upstream only when the actual dependency state warrants it; preserve the communication worktree and existing simulation runs. If v2 7b changes shared sleep, interruption, or request contracts while this slice is in progress, stop at the affected task, refresh this plan and re-resolve ownership before changing those paths.
