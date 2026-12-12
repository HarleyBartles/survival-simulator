# Stage 7a.3c: Independent meal slots and sitting-fit evaluation

> **For agentic workers:** execute this plan task by task and keep the checkboxes current. Refresh against merged v2 immediately before implementation changes.

**Goal:** Measure how independent meal-preparation slots and a shared per-order duration affect a two-cook sitting and natural hotel demand. The implementation gives each order its own lifecycle. The production slot and duration defaults remain unchanged until measured evidence and a separate decision support tuning.

**Current code baseline:** v2 integration target `95a2ae6`; feature branch `codex/7a3c-cooking-skill-evaluation` contains `8d6154c`, slot implementation `52895e3`, and reviewer fixes `6ab11ee`. Fresh review of `6ab11ee` found mixed paused/preparing records with incompatible due-time values and an ambiguous paired-run count; the engine fix and plan clarification are in the current working tree for re-review. Migration `0034_retire_meal_batches` is applied locally, and the API reports `schema: current`.

**Decision boundary:** The user selected independent per-order preparations with a bounded number of concurrent cook slots. The architecture is being implemented. Fixed one-slot-per-cook is the control. Slot counts and preparation duration are experiment variables, not calibrated world truths. Do not silently change the live default or the actual four-seat restaurant while measuring kitchen capacity.

**Relevant records:** [Meal-service design](../../../docs/v2/meal-service-design.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), [roadmap](../../../docs/v2/roadmap.md), [feature map](../../../docs/v2/feature-map.md), [ADR-0029](../../../docs/decisions/0029-durable-demand-backed-meal-service.md), [ADR-0030](../../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), [ADR-0031](../../../docs/decisions/0031-purposeful-meal-seat-waiting.md), [ADR-0032](../../../docs/decisions/0032-assign-meal-batches-after-cook-acceptance.md), [ADR-0033](../../../docs/decisions/0033-record-run-meal-batch-capacity-policy.md), and [ADR-0034](../../../docs/decisions/0034-independent-meal-preparation-slots.md).

## Model under evaluation

- The hotel has four Cook roles: two on each 12-hour shift. The separate day Head Chef is excluded because the current typed kitchen-preparation job eligibility includes Cook only.
- A cook's slot capacity is the maximum number of independently tracked meal orders they can have in preparation concurrently. It is distinct from job title, duty, kitchen equipment and duration.
- Each accepted kitchen-work commitment fills free cook slots from the oldest eligible pending order first. While that commitment remains active, a freed slot may take the next order mechanically; do not add a Jev call per order. If no kitchen commitment is active, actual demand creates a decision option, and the cook decides whether to accept.
- Each order has its own start, remaining duration, completion, causal event and cook/slot assignment. All orders within a scenario use one shared preparation duration. A completed order becomes ready independently and stays ready if the worker later pauses. Pausing a cook commitment preserves the remaining duration and slot for each unfinished preparation; resuming continues each one independently.
- At a shared simulated second, apply all due preparation completions before FIFO refill; apply shift end or an accepted interruption before refill. Thus completed food stays ready, unfinished preparations pause with remaining time, and a worker whose task paused gets no new orders. New seated orders at the same second join by durable request sequence before refill considers the queue. Meal-window close still precedes new seat/order admission.
- The existing `StaffTask` lifecycle remains the decision/ownership boundary. Unclaimed work owns no order. Simultaneous cooks cannot double-claim an order; deterministic application order plus FIFO `(request sequence, id)` decides assignment.
- Test fixed slot counts of 1, 2, 3, 4 and 6 per Cook. Compare scenario-wide per-order preparation times of 10, 15 and 20 minutes. The old 30-minute timer was inherited from the generic task duration and is rejected by the user as too long for one meal; none of the replacement values is calibrated yet.
- Keep cooking skill normalized to 0..1, seeded by run seed and stable person code, and persisted for reproducibility. Evaluate whether it should map to slot count only after the fixed-capacity sweep. Do not let skill change meal duration, quality, job eligibility, duty or unrelated choices.

## Two complementary experiments

### Controlled kitchen capacity

- Two cooks are already committed to kitchen duty so this run measures throughput mechanics, not whether Jev chooses the duty.
- Generate 50 valid meal orders in a two-hour dinner sitting, using enough restaurant seats to avoid the actual four-seat bottleneck. Use both an opening burst and a deterministic spread of arrivals across 18:00-20:00. Retain the half-open close rule: no new seat/order at 20:00; orders already admitted may finish afterward.
- Sweep slot counts 1, 2, 3, 4 and 6 per Cook and preparation durations 10, 15 and 20 minutes against identical arrivals. Record orders accepted, prepared and served by 20:00; seats/slots utilization; FIFO; queue size; and exact tail minutes beyond close. Compute theoretical ceilings separately from observed outcomes.
- Theoretical kitchen ceiling for a two-hour sitting with two continuously working cooks is `2 cooks x slots per cook x floor(120 minutes / preparation minutes)` completed preparations. For 50 opening-burst orders this implies at least 3 slots at 10 minutes, 4 at 15 minutes, or 5 at 20 minutes to finish cooking within two hours. Actual spread arrivals, task choices and eating time can change the result.

### Integrated calm-hotel fit

- Use the real 80-guest/20-staff scenario, role schedules, actual four restaurant seats, staff-room demand, meal windows and scripted decision provider. Do not use the 50-seat diagnostic as a claim about current hotel throughput.
- Compare the one-slot control with the best finite slot/duration candidate from the controlled run over at least three distinct paired seeds: at least six 100-person/24-hour integrated runs total. Within each pair, hold the seed, scenario and versioned decision script fixed while varying the selected capacity/duration condition; let choices respond to each condition's actual packet and log divergences instead of forcing later actions.
- Inspect how the four actual seats, order waits, accepted work, cook availability/breaks and Jev/script choices interact. Report requests by service window, waiting-for-seat expiries, order waits, food-ready time, eater-served time, requests still unadmitted at close, admitted orders completing after close, unserved demand, slot occupancy, decisions, boundaries, runtime and serialized history.
- Inspect at least one period with two active cooks, both cook trajectories, and one representative order from seat claim through cook assignment, slot start, readiness and eating completion.

## Work plan

### Task 1: Preserve the useful assignment seam

- [x] Trace meal entry, seat claim, request creation, cook task visibility, both direct and supervisor acceptance paths, preparation start/completion, interruption and recovery. Current task ownership is assigned before any cook-specific capacity is resolved.
- [x] Add a separate durable meal-service location on kitchen tasks and delay order assignment until successful cook ownership; focused ownership/FIFO tests passed. Keep this because slots still depend on the selected, accepted cook.

### Task 2: Retire batch-cap prototype and implement per-order slots

- [x] Replace run `meal_batch_policy` with persisted typed slot-capacity and preparation-duration fields. Keep production behavior explicit.
- [x] Replace `MealBatch` with one durable `MealPreparation` per `MealRequest`, recording cook, task, slot, time, status, completion and causal source; constrain one preparation per order and one current preparation per cook slot.
- [x] Assign pending orders in stable FIFO order after a cook owns kitchen work, refill a freed slot while the work commitment continues, and preserve preparations across task pause/resume.
- [x] Refill a free slot on an already active cook when a later order is placed; retain FIFO and link each assignment to that order's own placement event.
- [x] On paused-task handover, move unfinished preparations to the replacement cook's slots atomically and preserve remaining preparation time.
- [x] Reconstruct mixed paused and preparing orders without sorting NULL paused due times against active due times; keep paused work unchanged while active cooks progress.
- [x] Preserve same-boundary ownership, meal-window close, seat ownership, frozen packet, replay, restart and idempotent boundary semantics. Per-order engine tests prove independent completion and slot reuse; service tests cover FIFO ownership and recovery.
- [x] Persist slot capacity and preparation duration on each run and expose workload, free slots and duration in typed cook context.
- [x] Keep seeded cooking skill reproducible but independent from current fixed-capacity slot values; mapping skill to slots remains a later evidence-based decision.
- [x] Remove the old model, policy fields and runtime paths through forward migration `0034_retire_meal_batches`; apply migrations to MySQL and clear disposable old runs through the named command.
- [x] Add profiler parameters for run-scoped slot capacity and preparation duration so matched integrated conditions are recorded in the run metadata.
- [x] Advance the canonical bootstrap ruleset identity because generated meal-preparation mechanics changed; new runs use v14.
- [x] Amend ADR-0034 to define late-order slot refill and paused-task handover ownership.

### Task 3: Prove slot throughput and natural-demand fit

- [ ] Run the paired 50-order controlled sitting across the slot/duration sweep with identical burst and spread arrival traces, 50 seats, two committed cooks and no provider calls. Stop only for a reproducibility or correctness failure, not a short wall-time cap.
- [ ] Use the 50-order results to select a finite candidate capacity/duration for the integrated test; state theoretical ceiling and the observed distance from it.
- [ ] Run at least three paired seeds (six 100-person/24-hour runs) comparing fixed one slot with the selected candidate and the actual four-seat restaurant. Record run revision, seed, script identity, provider, condition and exact service-window end times.
- [ ] Report natural demand separately from the 50-order stress condition. Quantify what is caused by kitchen throughput, four-seat turnover, staff schedule/break coverage, choice timing and arrival spread.
- [ ] Inspect the cook and diner decision-to-outcome traces; report duration and order completion spill beyond meal-window close and whether seat-waiters lose the chance to order.
- [ ] Recommend a bounded capacity/duration range, retain one-slot behavior, adjust and retest, or defer experience mapping if evidence is inconclusive. Do not claim a calibrated population distribution from three seeds.

### Task 4: Close the decision and validate

- [x] Record the user's selected independent-order slot architecture in ADR-0034. Numeric slot and duration tuning remains pending measurement.
- [x] Update meal-service design, feature map, roadmap and ADR status together. Remove obsolete batch-cap code and fields; retain old migrations plus a forward schema migration.
- [x] Focused engine, service, bootstrap, rules, staff-offer and meal-capacity coverage includes late-order refill, replacement-cook handover and mixed paused/preparing reconstruction. Earlier API/management checks, profile CLI smoke, migration drift check, Django check, frontend lint/build and schema check remain applicable.
- [ ] Run the normal pre-commit path and complete fresh exact-head independent review; resolve findings before merging.
- [ ] Merge into `codex/version-2-simpy`, refresh the integration checkout and check the progress dashboard.

## Bounded earlier batch-policy observation

Before the slot clarification, two 24-hour scripted runs completed for seed `846320119` at revision `8d6154c`: fixed-four served all 49 requests in 32 batches, with 2,402-second mean request-to-ready wait; the broad skill-derived batch cap served all 48 in 31 batches, with 2,507-second mean wait. Broad caps ranged 3-5, but actual batches remained mostly 1-3 requests. These are one-seed closed-loop observations, not a controlled common-demand comparison, and they do not evaluate independent slots. The centered curve run was stopped when the model question changed. Do not infer the slot model is ineffective from these results.

## Exit condition

The stage closes with correct durable independent order preparations and slot assignment under FIFO, same-time contention, interruptions, restart and replay; a 50-order capacity sweep at stated durations with exact sitting-close spill; and a three-seed natural hotel comparison that distinguishes four-seat occupancy from kitchen throughput. The recommendation is finite and makes no claim that slot counts or duration are calibrated.
