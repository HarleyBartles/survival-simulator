# 6c.8 Productive routine decisions

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Keep the checkboxes current.

**Status:** Implementation corrections complete; fresh exact-head re-review and merge pending. The full calm-hotel checkpoint is tracked separately as stage 6c.9.

**Design:** `.agents/specs/intentions-activities-and-travel.md`, sections `Completion, retries and continuity` and `Interruptions and decisions`.

**Related decisions:** ADR-0002 (Jev choices within engine rules), ADR-0010 (shared staff tasks), ADR-0011 (location offerings as data). This iteration refines their existing boundaries; it does not adopt a new scheduler, provider or persistence architecture, so it needs no new ADR.

**Goal:** Prevent repeated Jev decisions that alternate intentions without starting useful work or advancing simulated time. Keep the engine responsible for offering choices that can be carried out from the person's current situation and knowledge. Preserve actual changes, interruptions and retry choices.

## Evidence and scope

After PR #36 merged, a fresh v13 run with seed 61308 used real Jev calls through OpenRouter. It began at 18:00 with 100 people and was stopped at elapsed second 340 after 88 committed boundaries. It had 231 recorded choices and 643 events; 70 of 87 consecutive boundary gaps were zero seconds. Recorded Jev choice usage was about $0.0623.

- Receptionist Wendy Raymond alternated `change:help` and `resume_paused:abandon_active` 34 times each at elapsed second 340. The repeated boundary reason was `pursue_intention`; the active help intention had no feasible help approach in her request. The API's `inherited_road_choice` filter drops every `ask_reception` approach, including non-road-purpose options, while v4 still offers generic intention changes.
- Housekeeping worker Kristopher Sandoval selected `approach:check_first_aid:staff` six times. Each attempt completed a 30-second interaction with `observed_change: null`; v4 adds this option without using its existing attempt retry suppression.
- Guest routines did make progress: at the stopped checkpoint 38 guests were in a location offering activity, 29 in downtime and 12 in purposeful waits. Multiple guests and staff ate or drank. This run did not reach the scheduled cleaning window: all 40 housekeeping tasks were still scheduled for elapsed second 54,000 (15 hours after the 18:00 start).
- Do not copy the run database snapshot into tests. Reconstruct the relevant state from the version-13 scenario builder and assert the choice contract directly.

This plan fixes no-progress intention changes and no-change completed approaches. It does not change staff schedules, add manager-created work, or extend the initial hotel task model. Retain the 15-hour scheduled cleaning start unless separate evidence justifies changing that schedule. Repeat the calm-hotel checkpoint after the fix; 6d remains blocked on that checkpoint.

The first post-fix live run stopped with a worker error at elapsed second 2,570: a child followed their guardian to a corridor while retaining an earlier restaurant-drink approach, and the engine then tried to start that offering outside the restaurant. A second run reached elapsed second 2,505, where a hidden adult repeatedly selected an unavailable offer-to-care action. Its option generator omitted actor eligibility that the resolver enforces. A third run reached 2,143 seconds, where the configured intention review delay collapsed to one second because the v4 scheduler mutates `routine_step_seconds` to match a transient engine step. The receptionist then repeated intention changes and reviews each second. These bounded continuity and feasibility fixes are included because the required ordinary-routine checkpoint exposed them.

The fourth real-Jev run used seed 61308 and run ID `098ef930-3c60-4f71-b69c-8134f2785ebf`, after the initial implementation and before the fresh-review corrections. It stopped cleanly at elapsed second 735 (12 minutes 15 seconds of game time) after about 11 minutes wall time, with 39 committed moments, 227 decisions, 745 events and $0.053543574 recorded choice usage. Fourteen of 38 moment gaps were zero seconds. The run showed guests using offerings, downtime, waits, food and drinks, and staff using waits. It recorded no unavailable care offers and no repeat of the prior worker errors. The earlier 60-minute game-time target was not reached and would exceed the 30-minute wall cap at this observed rate. This run did not reach the family-journey edge case or scheduled housekeeping window. The final checkpoint is bounded separately in stage 6c.9; it does not require an open-ended 60-minute target.

## Implementation tasks

### Task 1: Reproduce both no-progress paths

- [x] Add a deterministic v13 regression case for a receptionist with an active duty intention, a paused duty intention, no actionable help opportunity, and a known meal offering. Show the current engine offers `change:help` and can alternate it with `resume_paused:abandon_active` without advancing time.
- [x] Add a deterministic v13 regression case for a completed `check_first_aid` approach with no observed change inside `repeat_wait_seconds`. Show that the same action is currently offered again.
- [x] Run the new tests against current code, record both intended failures, then restore the behavior under test before implementation. All four initial tests failed for the reproduced gaps; the future-review test also failed when its deferral path was deliberately disabled.

### Task 2: Keep generated intention changes actionable

- [x] Trace the version-13 option pipeline from `available_decisions_v9` through `available_decisions_v13`; preserve the road-information suppression while distinguishing road inquiries from other approaches that happen to target reception.
- [x] Generate or validate each offered broad-intention change against the concrete feasible actions for that hypothetical intention, using only the person's available knowledge and physical capabilities. Exclude choices whose only follow-up would be a generic intention transition, an unavailable target, or a self-service action that the person's role cannot perform.
- [x] If a selected intention has no feasible next step after the decision is applied, schedule its next review at a future configured routine boundary. Preserve earlier wakeups for new relevant observations or material outcomes. Do not silently substitute a choice or introduce a hard attempt cap.
- [x] Preserve the existing paused-intention contract: resuming remains an available choice when meaningful, but it must not cause an alternating same-time loop.
- [x] Use a stable, scenario-configured `intention_review_seconds` delay (300 seconds by default), independent of the runtime scheduler step size.
- [x] When a dependent follows a family journey, replace any prior target-specific approach with travel to the shared destination so arrival cannot resume an incompatible offering or request.
- [x] Apply care-offer actor eligibility in option generation and hypothetical intention feasibility, matching the resolver's hidden, age, health and infection requirements.

### Task 3: Suppress unproductive completed retries

- [x] Apply the existing intention/approach/target retry suppression to `check_first_aid`, including completed attempts with `observed_change: null`.
- [x] Keep the completed outcome, attempt count and no-change evidence in person history and Jev context. A relevant knowledge or observation change, or expiry of the configured retry wait, can make the approach available again.
- [x] Ensure other completed approaches that reveal a new fact are not suppressed when their recorded observation changed the situation.

### Task 4: Verify causal timing and real-run behavior

- [x] Assert that the reproduced receptionist case reaches a timed activity or a future review without more than one non-progressing same-time follow-up, and that the simulated clock advances. Assert the selected action came from the engine's feasible options.
- [x] Assert that a new relevant observation still interrupts a future review and that the resulting decision retains its source event ID.
- [x] Assert `check_first_aid` is unavailable during the configured retry wait after a no-change completion, but becomes available after a relevant observation or the retry wait.
- [x] Record the first post-fix run's failure at elapsed second 2,570: the family follower's stale restaurant-drink approach was applied at a corridor destination. The worker stopped with `Offering is no longer known or available at this location`. Reproduced this against `_start_group_journey`; the old implementation left the follower's approach pointed at the restaurant.
- [x] Replace a follower's prior approach with an explicit travel approach to the shared destination. The regression test now verifies that arrival cannot resume the stale restaurant offering.
- [x] Record the second run's repeated unavailable care offer at elapsed second 2,505; the adult actor was hidden, but the option generator had offered the choice. Add a deterministic test that failed against the old options.
- [x] Record the third run's one-second intention review loop and reproduce it after setting the transient `routine_step_seconds` to one. The new stable-delay regression failed against the old implementation with review time 341 instead of 640.
- [x] Add a scenario-owned 300-second intention review setting and verify the stable delay remains 300 seconds when the transient engine step is one second.
- [x] Run the focused affected backend selection after the initial implementation and fresh-review corrections across routine productivity, housekeeping tasks, offerings, intentions, purposeful waiting, scheduler boundaries, family retries, timed travel and dashboard progress.
- [x] Attempt the 100-person real-Jev checkpoint with a 60 simulated-minute target and 30 wall-minute cap before the first review corrections. Record the actual 12:15 game-time run, boundary/decision/event counts, zero-time gaps, provider cost and activities observed above. The target was not reached; stage 6c.9 owns the bounded checkpoint and throughput assessment.
- [x] Separately exercise the housekeeping task path across its scheduled start using focused tests; record that this is mechanics evidence, not a real-Jev behavioral checkpoint. Do not claim room cleaning was observed in the live run. The focused selection covers task claim, room entry, timed completion, daily rescheduling and travel behavior.
- [x] Address the first fresh-review findings with reproduced tests: derive feasibility from the final v13 option pipeline, retain and validate companionship targets, recognize actual `rest` offerings, and suppress untyped reception choices until a matching purpose-specific resolver exists.
- [x] Address the second fresh-review findings with tests that failed before the correction: recognize treatment/defense action IDs as feasible help steps; preserve family room-access proposals for the known intended host; suppress untyped reception actions after family wrapping while retaining the typed sourced family road inquiry.

### Task 5: Update the checkpoint and close out

- [x] Update the 6c.7 plan with its post-merge findings and this plan with the fourth real-Jev run, explicitly noting it predates fresh-review corrections; keep stage 6c.9 as the explicit checkpoint gate and 6d pending until that checkpoint is assessed.
- [x] Keep this plan, design and dashboard checkboxes aligned; keep run JSON, provider packets and raw benchmark output outside Git.
- [x] Run the focused affected backend tests and `git diff --check`; no test results are committed to the repository.
- [ ] Obtain a fresh exact-head subagent code and plan review, address all important findings, merge PR #37 only after approval, then fast-forward the local checkout to merged `main`.

## Acceptance

- A person cannot be offered an intention transition with no feasible next step in their own current knowledge and situation.
- Same-time decision chains stop when the person has made a no-progress transition; the engine advances to a meaningful future boundary unless an actually perceived event makes an earlier decision due.
- A family follower's previous destination-specific approach cannot resume at the shared journey's different destination.
- Repeated successful-but-unproductive approaches retain evidence and are not offered immediately as if completion changed the world.
- Existing road-inquiry, room-access, family, activity and replay semantics remain covered by meaningful tests.
- A bounded post-fix real-Jev run and its exact request/answer evidence are recorded. It demonstrated progression and routine activity but did not reach the earlier 60-game-minute target, so stage 6c.9 owns one finite follow-up and assessment. Deterministic validation covers the scheduled housekeeping task mechanics.
- 6d remains pending until the ordinary-routines checkpoint has been reviewed against its stated evidence.
