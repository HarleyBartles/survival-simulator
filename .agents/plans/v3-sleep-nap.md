# V3 person-chosen sleep and naps

- Status: active implementation plan for `codex/v3-simpy`
- Base: `5b38e092` (current `codex/v3-simpy` checkpoint)
- Owner: sole v3 implementation owner
- Execution strategy: Native executing-plans, because fatigue, choice, timer, Run revision and MySQL recovery changes share one fenced state machine. Parallel implementation would split transaction and contract context and is excluded by the user's sole-owner direction.

## Outcome

Give a fatigued v3 guest an optional, person-grounded choice to eat, sleep naturally overnight, take a daytime nap, or defer when those alternatives are feasible. A choice at 20:00 through 05:59 selects natural sleep until refreshed; a choice from 06:00 through 19:59 selects a nap lasting at most 90 minutes or until refreshed. The selected kind remains fixed if travel crosses a clock boundary. No alarm is selected. The frozen D1 packet and Qwen scene include the predicted wake timestamp and readable day/time, marked as a prediction. The Run-owned environment retains sleep timers during ordinary commits and reconstructs them only from coherent SQL state after recovery.

The initial seeded fatigue profile is a model candidate, not calibration: growth 0.045-0.055 per awake simulated hour, tolerance 0.800-0.950, and a 5-10 hour full-meter recovery duration drawn from a triangular distribution with mode 9 hours. A 90-minute nap cap, two-hour fatigue reconsideration after a capped nap that leaves fatigue above tolerance, and one-hour fatigue-only deferral remain provisional. A combined hunger/fatigue choice keeps the existing hunger deferral interval. Current evidence is limited to small scripted/model runs; do not describe it as population calibration.

## Ownership and boundaries

- `world/v3/sleep.py` owns fatigue profile draws, additive growth, threshold/review timing, sleep option timing, and sleep lifecycle rules.
- `world/v3/choices.py` owns pressure competition and freezes exact option identity and wake forecast. `world/v3/narrator_contract.py` projects the forecast without changing options. D1 remains the chooser.
- `world/v3/persistence.py` and `world/v3/runtime.py` own durable timers and the single Run environment. `world/v3/worker.py` owns commit order and orchestration. SQL remains authoritative; all snapshot-visible writers lock Run first.
- `V3SleepEpisode` is one durable episode linked to one Run, person and applied choice. It records chosen kind, route, arrival, recovery input, initial fatigue, wake deadline and terminal reason. MySQL constraints prevent duplicate episode ownership and invalid time/status combinations; writers recheck owner generation and revisions.
- Only newly created v3 guests receive the seeded fatigue profile. Existing v2 history and earlier v3 rows with null profile fields stay unchanged and are explicitly ineligible for new sleep choices. No data backfill or reset is part of this capability.
- Generated beliefs are outside the sleep mechanics in this plan and are now tracked by the active narrator and belief plan under ADR-0065.
- No synthetic `sleep_interrupt` operator command is accepted as a real-world wake event. Worker/process interruption is a recovery case. The user decided that a sleeping guest puts DND on the door; a housekeeper does not knock, marks the visit not done, releases the obligation and moves on. Sleep is uninterrupted by housekeeping.

## Current checkpoint and remaining work

The seeded fatigue profile, person-chosen natural sleep/nap episode, wake forecast, durable timers and DND housekeeping behavior are implemented on `codex/v3-simpy`; see the sleep and nap implementation commit and ADR-0062. Live Run 22 went through the API and fenced worker with a real Qwen 3.5 4B scene and System One D1 choice in the same provider invocation; the guest selected natural sleep, the worker restarted, and the reconstructed episode reached its predicted wake exactly with fatigue reduced to 0.014 and DND cleared. Its frozen D1 option and typed narrator input both carried the same predicted timestamp and readable day/time. Live Run 24 used Qwen 3.5 4B narration and a scripted D1 path to observe a full natural-sleep cycle followed by a person-chosen daytime nap; the nap reached its 90-minute cap at the frozen forecast and left fatigue at 0.525. Fresh Run 28 exercised a real Qwen 3.5 4B plus System One daytime nap at noon: the frozen wake forecast was Day 1, 13:30, both provider submissions were answered, and a new fenced worker owner reconstructed the active sleep timer after the first worker process exited. It settled exactly at 48,600 with one wake event, fatigue 0.695302675755 (from 0.97000000 across the 5,400-second nap at 19,658-second full recovery), and DND cleared. Failure-first tests show that a due DND room receives one no-knock visit recorded as not done; its obligation remains available but is excluded from repeat eligibility until DND clears, and the housekeeper can select another due room. Worker availability uses the same eligibility check, so an all-DND-blocked obligation set does not trigger a futile housekeeping choice. Exact 06:00 and 20:00 packet/narrator forecast tests and 145 focused sleep/v3/provider/decision tests pass on the worktree MySQL database; 15 historical projection/study tests passed after this prompt-only refinement. A separate mechanics-only cohort used production fatigue profile/timing functions for 400 synthetic people across 20 seeds and five days under immediate-sleep and one-hour-deferral policies: 2,103 and 2,085 episodes, mean start intervals of 19.775 and 18.670 hours, mean absolute phase drift of 2.373 and 3.022 hours, and no naps above tolerance. A full-world scripted cohort exercised the actual fenced worker and v3 domains for three fresh Runs, four guests each, five simulated days, seeds 2701-2703: 70 sleep episodes (53 natural, 17 naps), 65 completed, 74 served meals and 12 housekeeping visits. Mean completed duration was 5.688 hours, mean start interval 18.999 hours, median start interval 23.618 hours and mean absolute phase drift 2.851 hours. No sleep episode was interrupted by housekeeping. Run 22 now has eleven valid Qwen 3.5 4B scenes and one `fallback_invalid` scene rejected for `partial_knowledge_overclaim` before the prompt refinement. Valid scenes carried same-person recorded histories up to five entries. After the refinement, choice request 406 narrated four earlier choices and System One selected the unchanged `consume:26` option. Further fenced-worker commands produced valid Qwen scenes for requests 407, 408 and 410, all for the same guest and all with five recorded choices; System One selected the frozen nap, meal and consumption options. Request 409 was a valid cook scene with one same-person choice in history; its only eligible action was engine-selected, so no D1 provider POST occurred. The choice 406 Qwen submission completed in 5.58 seconds. This is a small single-Run sample, not a provider reliability rate. The owner-history test now creates six same-person applied choices and proves only the latest five serialize and render; another guest remains private. Temporary dictionary indexing reproduced the raw-fallback failure, then typed attribute access restored a passing scene. These small cohorts do not establish calibration or provider variability. Still open: refreshed exact-head focused checks, independent exact-head review, applicable CI and remaining full v3 review/live-run gates before any integration decision. These live Runs do not establish calibration. Preserve Runs 23-27. Belief persistence is tracked separately under ADR-0065 and is not part of the sleep-mechanics acceptance evidence.

## Task sequence and acceptance

### 1. Reconcile contracts and preserve spike custody

- Confirm this branch head, migrations and tests, and inspect but do not edit `v3-sleep-reconcile` or `v3-sleep-calibration`. Do not copy the spike's migration chain: 0091-0096 includes abandoned alarm/wake-table churn already applied to its disposable database.
- Review ADR-0036, ADR-0042, ADR-0057, ADR-0060, ADR-0061, `docs/v3/first-hotel-invariants.md`, provider ledger sources and existing Run-first writer rules. Reconcile the stale v3 invariant that still requires generated belief persistence with the later accepted direction in ADR-0061.
- Add ADR-0062 only for the accepted v3 sleep contract, amend ADR-0060 where needed, update the index and first-hotel invariants in the same capability slice. Keep the global hour split and numeric profile explicitly provisional.

### 2. Persist seeded, bounded fatigue state

- Add typed bounded fatigue growth, tolerance and full-meter recovery duration to new v3 guest creation using versioned stable draws keyed by Run seed and person code. Never draw from a shared sequence whose order changes with other people.
- Implement fixed-point fatigue growth with persisted remainder so partitioned time advances equal one long advance. Fatigue grows while awake, including travel, and recovers linearly during sleep. Ordinary committed SQL boundaries apply each interval once.
- Create one clean additive migration from current migration 0090 for the model fields and `V3SleepEpisode`; add the needed indexes and constraints. Do not backfill old v3 or v2 people, clear Runs or edit migration records.
- Failure-first tests prove stable profile identity, bounds, additive fixed-point growth, saturation, old null-profile behavior and exact person/Run/choice identity.

### 3. Freeze competing meal, sleep and deferral choices

- At a fatigue crossing, offer only feasible meal, sleep and deferral choices. A person below their own tolerance receives no fatigue choice. A sleeping or travel-to-sleep guest cannot receive another ordinary choice. Do not let a shared v2 fatigue threshold override the individual tolerance or rate.
- Freeze either `sleep:natural` or `sleep:nap` from the decision-time clock. Compute route travel, projected fatigue at arrival and a predicted absolute wake timestamp. Use no selected alarm. Keep the chosen kind when arrival crosses 06:00 or 20:00.
- Version `DecisionPacket` phase/option additions deliberately while continuing to parse historical packet versions. D1 and Qwen must see the expected wake timestamp and readable day/time. Qwen cannot add, remove or rename engine options; raw structured D1 remains fallback.
- Failure-first tests cover 05:59/06:00 and 19:59/20:00, threshold absent/present, competing hunger and fatigue, one-hour fatigue-only deferral, existing hunger interval, option identity, narrator projection, travel forecasts and a clock-boundary crossing during travel.

### 4. Execute and recover the durable sleep lifecycle

- Persist sleep selection and travel to the assigned room under the current choice and fencing generation. Recheck room assignment, route, housekeeping state and Run revision before starting. Do not infer room access from sleep or DND state.
- Schedule arrival and wake/nap-cap boundaries in the retained SimPy environment. At arrival, revalidate the destination and recalculate the natural recovery deadline from committed fatigue. At wake, atomically persist fatigue recovery, episode outcome, person event, Run revision and command receipt.
- A capped nap that leaves fatigue at or above tolerance schedules a two-hour review. A nap ending earlier because the person is refreshed creates no cooldown. Hunger continues to accrue during sleep, but does not itself wake the guest; it is reconsidered after wake.
- Snapshot collection includes each active sleep/travel deadline under a verified MySQL isolation level and Run-first locks. Rebuild after commit and recheck lease owner, fencing generation, Run revision and decision-state version before publishing. Ordinary committed decisions keep the existing environment.
- Failure-first MySQL tests use independent Django connections for choice-versus-recovery, arrival, wake, stale-owner, repeated settlement, rollback and lost acknowledgement. A process restart must not double-grow fatigue, double-recover fatigue, duplicate a wake event or reuse stale timers.
- Do not expose the spike's generic operator `sleep_interrupt`. The user decided that DND prevents housekeeping knocks, so housekeeping cannot wake the guest. Only natural refresh and nap cap wake people in this slice.

### 5. Integrate visible history and validate realistic runs

- Expose active sleep, predicted/actual wake and completed outcome through the v3 person projection and current UI without leaking another person's state. Keep room assignment, housekeeping consent and sleeping distinct.
- Verify D1 and Qwen packets at the 06:00/20:00 boundaries, a real daytime nap and an overnight natural sleep through API, fenced worker and MySQL restart. Verify the choice's predicted wake is visible before execution and compare it with actual wake after route travel.
- Run scripted multi-seed cohorts separately from a real local Qwen/D1 Run. Measure cycle start intervals, episode duration, naps, residual fatigue, phase drift, cooldown outcomes, fallback rate and provider latency. Use enough guests and simulated days to identify obvious saturation or clustering; keep the 0.045-0.055, 0.800-0.950 and 90-minute values provisional unless evidence justifies changing them.
- Preserve raw spike evidence in its existing worktree and keep new current-branch Runs in this worktree's database. Never clear user or historical Run/study data.
- Run focused v3/provider/recovery tests, scenario and historical projection tests, Django checks, migration checks and applicable full CI. Obtain exact-head review and representative live recovery evidence before any integration decision. Keep `main` untouched.

## Review focus

- A choice made just before 06:00 or 20:00 crosses the boundary while travelling; the frozen sleep kind and wake forecast remain coherent.
- Hunger rises while a guest sleeps, but the worker does not offer a normal meal decision until the guest wakes.
- A run revision, decision-state version or fencing generation changes during snapshot construction; no runtime with an old sleep timer is published.
- An older v3 guest with null fatigue fields remains readable and does not receive fabricated fatigue history or sleep attributes.
- A housekeeper reaches a sleeping guest's room; DND prevents the knock, the visit is marked not done, and the guest continues sleeping.

## Stop conditions

- Do not integrate an interruption path for housekeeping. The accepted DND rule means that source does not reach or wake the guest.
- Stop any writer that cannot reserve and finish its durable provider submission under the current owner; never silently retry ambiguous POSTs.
- Stop publication when Run revision, decision-state version, packet digest, sleep episode state or fencing generation changed.
- Do not claim calibration, broaden to staff sleep or add an alarm/chronotype model from the current small evidence set.

## Validation commands

- Focused: `python tools/run.py worktree-python -- manage.py test world.v3.test_sleep world.v3.tests world.test_provider_attempt_history world.test_decision --keepdb`
- Historical/read boundary: `python tools/run.py worktree-python -- manage.py test world.runs.tests.test_run_projection_api world.scenarios.tests.test_capacity_study_scenario --keepdb`
- Schema: `python tools/run.py worktree-python -- manage.py check` and `python tools/run.py worktree-python -- manage.py makemigrations --check --dry-run`
- Full Django CI: `python tools/run.py worktree-python -- manage.py test --timing --durations=20 --keepdb` (single worker in this Windows worktree because the local environment lacks MySQL CLI cloning; hosted Ubuntu CI remains required).
