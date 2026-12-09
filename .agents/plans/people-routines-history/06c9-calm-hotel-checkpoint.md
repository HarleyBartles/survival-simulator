# 6c.9 Calm-hotel checkpoint and throughput triage

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Keep the checkboxes current.

**Status:** Complete; PR #38 merged to `main` as merge commit `a692e83` after a fresh exact-head review of `2a174bb`.

**Design:** `.agents/plans/people-routines-history/roadmap.md`, section `Finite closure for 6c`; `.agents/specs/intentions-activities-and-travel.md`.

**Related decisions:** ADR-0002, ADR-0010 and ADR-0011. This is a bounded behavior and throughput assessment using existing mechanics; it does not choose a new architecture or require a new ADR.

**UI visibility requirement:** The live overview, person detail and timeline must display simulation time to second precision and show elapsed/game-boundary durations in hours, minutes and seconds. Phaser playback already uses a seconds-resolution clock; keep its display consistent.

## Goal and limits

Assess whether the merged v13 simulation can run a useful calm-hotel sample after the 6c.8 corrections. Observe ordinary guest and staff behavior, confirm the fixed no-progress cases stay fixed, and attribute elapsed processing to Jev waits and engine phases. This stage is the final closure gate for 6c, not a new optimization program.

This short checkpoint cannot establish how processing changes across hours or days. The separate stage 6g longitudinal study follows the core staff and communication work in 6f; it must not delay 6c closure or the just-in-time design for 6d.

- Use one 100-person run with seed `61308`, the same seed as the earlier comparison run. Confirm the returned snapshot version is the current version and the start clock is 18:00.
- Make real Jev calls through the configured OpenRouter route. The worker already overlaps up to eight requests and logs choice/relationship wave latency, persistence time, preparation, evolution, relationship-request construction, commit, lease renewal and total boundary time. Do not add instrumentation unless this run proves the existing measurements inadequate.
- Stop when the run reaches 720 elapsed simulated seconds (12 minutes) or at 15 minutes wall time, whichever comes first. At the wall limit, request a graceful stop and let the current frozen decision boundary finish; record drain time separately. Do not begin another boundary after the stop request.
- If behavior is sound but the 720-second target is missed, preserve provider-versus-engine timing evidence and close 6c without another performance iteration. Allow at most one narrowly scoped correctness fix and one equally bounded rerun if a concrete blocker appears. If a blocker remains after that rerun, leave 6d pending and report the specific unresolved gate.
- Do not require housekeeping to run live: its first scheduled sweep is at elapsed second 54,000. Use the already merged deterministic task mechanics coverage and do not claim live cleaning behavior from this short run.
- Keep run packets, responses, exported JSON, full worker logs and any replay captures outside Git. Record only the run ID and concise aggregate findings needed to make the assessment reproducible.

## Implementation tasks

### Task 1: Refresh execution preconditions

- [x] Inspect the merged v13 decision pipeline, run creation/version registry, worker readiness, safe-stop behavior, and available boundary-timing metrics. The worker log already reports the phase durations required for this checkpoint.
- [x] Confirm the local MySQL service is healthy and `log_bin` is disabled. Confirm only the database is running before starting one API, one worker and one UI instance from this checkout.
- [x] Confirm the existing local OpenRouter credential is present without printing or copying its value. Use the default OpenRouter route; never place credentials in a command transcript or repository file.

### Task 2: Execute one bounded real-Jev run

- [x] Update the live overview, person detail and timeline clock labels to show `HH:MM:SS`, elapsed time with seconds, and each boundary's game-time duration in seconds. Keep playback's exact clock consistent. Add a focused formatting assertion so a one-second advance is visible to the operator.
- [x] Start the API, simulation worker and UI from the merged checkout, and confirm the API and worker report compatible current rules before run creation.
- [x] Create the run with seed `61308`; record its ID, snapshot version, population and 18:00 starting clock. Confirm the 100-person opening wave sends real Jev requests and reaches running status.
- [x] Measure wall time from run start. The monitoring interval overshot the 720-second target: the run reached 900 elapsed game seconds (15:00) before graceful stop was requested. The active simulation processing from first moment creation to final commit took 334.1 wall seconds; the 15-minute wall deadline was not reached. The stop request drained the already-open boundary and the run ended `stopped` at sequence 30, time 900.
- [x] No concrete correctness blocker was found; no fix or rerun was needed. The measured engine/persistence slowdown is retained for stage 6g rather than expanding this finite closeout.

### Task 3: Assess behavior and processing costs

- [x] Record elapsed game seconds, wall seconds, graceful-stop drain, committed moments, decisions, world events, recorded Jev usage, failed/invalid choices and worker status. Run `ae37419e-6dc2-4d8e-b23d-2b182a010259` used seed `61308`, v13, 100 people, started at 18:00, and ended safely `stopped` at 900 seconds. It committed 31 moments, 216 answered Jev decisions and 709 events; no requests were left unanswered, no invalid-choice failure occurred, and the worker remained compatible. Infection counts remained 99 uninfected and one bitten. This is a short calm-hotel sample, not infection-progression evidence.
- [x] Parse the worker's `simulation_boundary_timing` lines. The opening 100-choice wave took about 9.51 seconds across 13 waves of at most eight; 57 relationship updates took about 5.31 seconds across eight waves. Around elapsed second 630, choice calls were about 0.3 seconds, while preparation and commit phases each rose to roughly 13-15 seconds; even zero-decision boundaries later cost about 14 seconds to commit. A one-choice boundary therefore took roughly 28-30 seconds end to end at the slowdown point. Provider wait is not the bottleneck in this sample.
- [x] Calculate the distribution of simulated-time gaps between committed boundaries, including zero-second boundaries, and maximum same-person same-time decisions. There were 10 zero-second gaps, no one-second gaps and a maximum gap of 215 seconds. Four decisions by one person at the same timestamp occurred only in the initial time-zero chain. At 630 seconds, 13 people first selected new intentions, followed by 11 immediate action choices and a three-boundary guardian/child follow-up. The recorded family outcome was a child choosing to travel independently, the shared trip being cancelled, and the guardian abandoning that intention. No invalid choice or old road-inquiry loop appeared.
- [x] Inspect decision and outcome traces for several guests and staff, including at least one guest household, a reception worker, a housekeeping worker and another staff member. The run produced meal and drink choices, lounge use and purposeful safety waits; representative family responses and movement were recorded. The first housekeeping sweep is scheduled far beyond this 15-minute horizon, so observed housekeeping activity is not evidence of room cleaning. Receptionists and housekeeping had recorded choices, but this sample does not test manager delegation or a full duty schedule.
- [x] Inspect the recorded Phaser playback around representative movement and activity boundaries. Verify the person remains in declared spaces, follows known routes and matches the decision, intention and outcome history. Do not mistake overlapping dots or a silent interval for a simulation state change without checking the recorded frame.
- [x] Keep deterministic housekeeping test coverage distinct from this real-Jev sample. Do not infer cleaning behavior, infection progression or a full seven-day outcome from this 15-minute checkpoint.

### Task 4: Close 6c and preserve 6d readiness

- [x] Assess the run against the bounded gate. The sample passed its behavior gate and exceeded 720 simulated seconds before the stop could take effect; phase timings expose a serious preparation/persistence cost, but the run supplies enough evidence to close 6c without expanding into a new optimization stage.
- [x] Update this plan, the 6c.8 and 6c.3a plans, and roadmap statuses from observed outcomes. Mark 6c complete only after the checkpoint assessment; mark 6c.3a and 6c.8 complete after their merged work is reflected.
- [x] Keep 6d pending until the checkpoint is assessed. Its JIT plan must then be refreshed against merged main and settle typed reception requests and sourced answers, bounded manager task triggers, task offers versus ownership, duplicate prevention, same-boundary conflicts and causal evidence before implementation.

### Task 5: Review and merge

- [x] Obtain a fresh exact-head subagent review of the plan, evidence and code changes; it found no Critical, Important or Minor findings. The reviewer could not independently recompute live-run metrics because raw worker logs were not retained in its review workspace.
- [x] Merge PR #38 after clean review, then fast-forward the checkout to merged `main` at `a692e83`. Verify dashboard progress from the merged checkboxes in the stage 6d closeout PR.

## Acceptance

- The run starts from the merged current snapshot version, at 18:00 with 100 people, and uses real Jev choices.
- The live run clock, person clock, timeline and Phaser replay expose second-level progress; elapsed summaries include hours, minutes and seconds.
- The run stops at the stated simulated-time target or wall deadline with safe boundary semantics and a recorded drain interval.
- The old no-progress intention loop, stale family approach and invalid option findings do not recur. Any other worker failure or invalid decision is investigated and bounded by this plan's one-fix/one-rerun allowance.
- Sampled ordinary behavior is grounded in each person's available information and ends in recorded activity, movement, wait, interruption or other outcome. The assessment does not claim unobserved housekeeping or later outbreak behavior.
- Provider waits and engine phases are reported separately from total wall time, including the relevant limits of overlapping calls.
- 6c is finite and closed after assessment; 6d remains pending until its own design and JIT plan are ready against the then-current merged code.
