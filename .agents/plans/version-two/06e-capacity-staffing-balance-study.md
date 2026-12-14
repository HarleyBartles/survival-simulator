# Stage 6e: Capacity and staffing balance study

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Compare explicitly named hotel scenario packages on observed service demand, room capacity, staff coverage, seeded starting state, runtime and persisted-history growth without selecting a product population or staffing ratio.

**Architecture:** Reuse the existing opt-in longitudinal profiler and run-scoped model/event data, with a small immutable scenario matrix and repeatable seeded scripted runs. Report scenario-package outcomes and seed variation; do not interpret this design as an isolated causal estimate of staff-to-guest ratio.

**Tech stack:** Existing Django scenario/API, `profile_longitudinal_run` management command, MySQL run data and scratch-only JSONL/summary outputs. Scripted decisions only; no provider inference is part of the capacity comparison.

**Spec:** [Stage 6 roadmap](../../../docs/v2/roadmap.md#current-sequence), [scenario and scale feature map](../../../docs/v2/feature-map.md), [V2 simulation invariants](../../../docs/v2/simulation-invariants.md), and the [Stage 6d.4 profiler and baseline](06d4-early-longitudinal-performance-baseline.md).

**Execution Strategy:** `manual` - the runs share one controlled matrix, sequential run ownership and a single evidence interpretation; splitting each arm among implementers would increase configuration and evidence reconciliation without useful parallelism.

## Global constraints

- Current source/plan baseline for this refreshed draft: `main@40f54eb301c9b6b5df93786c5a7045fef8647fad`. PR #189 merged the 06e/06e1 plan documents only; it did not add profiler scenario-selection code. Since the prior source audit at `cbc036b8`, PR #193 added the plan-only Stage 2 sleep-duration JIT, PR #194 added typed owner-scoped notice interpretations, PR #192 added a plan-only cook-start boundary characterization, and PR #196 updated that plan and added service tests. PR #191 updated the dashboard/roadmap, PR #198 closed that dashboard work slice, and PR #197 added the plan-only Stage 7 historical-person JIT. Those dashboard and Stage 7 plan changes do not affect the scenario roster/configuration or profiler CLI contract. The notice projection changes packet and evidence behavior; the cook characterization adds no source behavior.
- The user-suggested 80-guest/20-staff point is a proposed test package only, not a preferred ratio, product cap or product decision.
- The 80/20 arm is unsupported by the current staff roster/scenario configuration. Do not approximate it with the ordinary 80-person scenario, whose roster is 11 staff, or change a roster ad hoc.
- The current supported total-person ceiling is 112. Do not add an arm above it or interpret that technical ceiling as a hotel-size recommendation.
- Do not access or mutate Stage 1's run, API, database or provider resources. Do not begin any study run while Stage 1 remains active.
- Stage 1 Run2 remains an incomplete, preserved dinner-study arm at sim73854/rev1199. Stage 1 is active; this capacity study remains blocked from setup and execution. Do not inspect or access that run's API, database, provider or project.
- Stage 2 time-sharing implementation is already on this main. This does not clear the Stage 1 gate or authorize a capacity arm; refresh current scenario/configuration, service and profiler interfaces and obtain a fresh exact JIT review before any later setup or run.
- Stage 2's staff-chosen sleep-duration JIT, [02k](02k-staff-sleep-across-shift-start.md), was added to main by PR #193 as a plan-only artifact. Its proposed shift-aware duration options are not implemented on this base. The current source contract and study interpretation must follow actual supported choices and persisted activities, not that proposal. If its implementation lands before study setup, refresh the scenario, staffing-availability assumptions and measurement JIT against that new source before creating any run.
- Stage 3's typed owner-scoped notice-interpretation projection merged in PR #194. It derives interpretations from existing owner `Evidence` and adds a typed field to frozen `DecisionPacket` payloads; it adds no new model or migration. The profiler's request wall timing is always collected; detailed SQL count/time is collected only with `--trace-sql`. Its dynamic row/JSON metrics include `Evidence.value` and `DecisionRequest.packet`. Treat those costs as part of this exact source version; do not add instrumentation in this study.
- Stage 1's [07a3e cook-start boundary characterization](07a3e-cook-task-next-boundary.md) was added by PR #192 as a plan-only artifact. It asks whether pending meal orders are assigned when a newly accepted cook task starts; it changes no current source behavior. Measure current persisted task/preparation states as they occur on main. If an implementation changes the assignment/start boundary before study setup, refresh and re-review the kitchen measures and service timing contract first.
- At this plan base the profiler creates a run without forwarding a scenario code. Before the study uses the named manager-coverage scenarios, current main must contain an independently reviewed scenario-selection path and the no-run validation defined in 06e1. A merged plan or draft implementation is not evidence that the capability is on main; this JIT does not authorize a capacity arm.
- Preserve logical-time, replay, causal-event and role-eligibility invariants. Scripted results measure mechanics and resource demand under the scripted policy, not human preferences or calibrated staffing adequacy.
- Keep raw run output outside the repository. No credentials, private prompt/response bodies or person names in the report; use run IDs and aggregate counts.

## Review focus

- **A package comparison is not a ratio effect.** Guest total, total population, role composition, guest-room count and staffing all differ between 80/20 and 100/12. Keep these as named packages and do not claim causation for the ratio.
- **Scheduled headcount is not available labor.** Report rostered coverage separately from who is on task, occupied, on break, queued, or carrying due work.
- **No request is not a service failure.** Distinguish observed demand, requests, fulfilled requests, wait/expiry/failure and unmet need indicators; do not infer that every guest wanted service.
- **Missing metrics do not mean zero.** If current event/model output cannot measure a specified outcome, mark it unavailable and return for a separately reviewed instrumentation JIT rather than add instrumentation during the run.
- **A partial run is not a full-day result.** State actual simulated interval, wall cap, overshoot and missing windows; no extrapolation to a hotel day.
- **Population is not workload.** Record active demand beside total people: scheduled/on-task staff, queued and in-service requests, active meal preparations, outstanding due work and frozen decisions. Link unusual latency windows to time-aligned endpoint/SQL/query-fingerprint diagnostics where the existing profiler emits them.

---

## Current source contract and gates

Source contract below was refreshed against exact current `main@40f54eb301c9b6b5df93786c5a7045fef8647fad`. PR #189 merged the two JIT documents but no profiler source code. Relative to the prior source audit at `cbc036b8`, PR #193 added plan-only 02k, PR #194 added owner-scoped notice interpretation behavior, PR #192 added the plan-only 07a3e cook-start characterization, and PR #196 updated that plan and added service tests. PR #191 updated the dashboard/roadmap, PR #198 closed that dashboard work slice, and PR #197 added the plan-only Stage 7 historical-person JIT; the latter dashboard and plan changes do not touch the simulation scenario or profiler CLI paths. The scenario roster/configuration and profiler CLI/run-creation contract remain unchanged; PR #194's added projection cost is covered by existing request wall timing and dynamic run-owned row/JSON-field measurements, with detailed SQL counts/timing available only when `--trace-sql` is enabled. PR #192 changes no source behavior:

- `world/scenario.py` defines an 11-person fixed ordinary staff roster and two 12-person manager-coverage rosters. The manager-coverage control and experimental scenarios each require exactly 112 total people (100 guests + 12 staff). The variants change manager/deputy schedules, not staffing count.
- `world/scenario.py` derives guest count as total `person_count` minus the selected scenario roster. Thus total 100 in the ordinary scenario means 89 guests + 11 staff, not 80 + 20. `world/views.py::scenario_configuration` likewise advertises the two 100/12 coverage variants and their schedule split.
- `MAX_SUPPORTED_PERSON_COUNT` is 112. Ordinary scenario creation accepts total population up to this ceiling, but it does not accept a caller-supplied arbitrary staff roster.
- `world/management/commands/profile_longitudinal_run.py` accepts a person count and scripted/Jev provider, seed, meal settings and bounds, but its run-creation request does not include a scenario. It currently cannot profile the named manager-coverage variants as written.
- Per-run meal, dining and reception settings exist in `world/models.py::Run`; guest rooms persist occupant and sleeping capacities on `Location`; restaurant table inventory and claims, `MealRequest`, cook slots/preparations, reception requests and typed staff tasks have run-scoped models. Stage 6d.4 already measures API/service/engine/SQL timing, process working set, all run-owned model row counts and serialized JSON-field bytes. The PR #194 notice projection uses existing owner `Evidence` and extends `DecisionRequest.packet`, both included in those dynamic counts/byte totals.

The current source can instantiate the existing 100/12 coverage packages through the run API, but the existing profiler cannot select them. It cannot instantiate an 80/20 package at all. The study execution gate therefore stays closed until a separately reviewed, supported scenario/roster contract exists for 80/20 and a reviewed measurement path can select all matrix scenarios. The profiler-selection JIT is [06e1](06e1-profiler-scenario-selection.md). PR #189 merged this plan, not the implementation. At this plan base, current main still lacks scenario selection; require the implementation to be present and independently verified on current main before relying on it. Do not substitute a nearby package. Even after that tool change, do not run this study until Stage 1 closes and 80/20 has its own reviewed supported scenario contract.

## Comparison matrix

Use these as separate scenario packages. Settings not named as an arm difference must be identical and recorded. Include exactly three arms; no larger population arm is justified by current source support.

| Arm | Guests / staff / total | Scenario and schedule | Status and purpose |
| --- | --- | --- | --- |
| A - proposed balance point | 80 / 20 / 100 | A future explicit supported roster/scenario with named job and shift composition. No composition is invented here. | Blocked today. User-suggested measurement point only. Cannot run until separate scenario support is merged and reviewed. |
| B - manager coverage control | 100 / 12 / 112 | Existing `management_coverage_control`: manager 06:00-18:00, deputy 18:00-06:00; existing role roster. | Current supported comparison package and schedule baseline. Not a matched-total or ratio control for A. |
| C - shifted manager coverage | 100 / 12 / 112 | Existing `management_coverage_experimental`: manager 08:00-20:00, deputy 20:00-08:00; existing role roster. | Schedule sensitivity package only. Same 100/12 roster as B; do not describe it as a staffing-density comparison. |

No arm above 112 total: the current source ceiling is already met by B and C. Do not add the prior roadmap's exploratory 800-guest concept without a separately supported configuration and reviewed JIT.

## Study protocol after the gates clear

1. Refresh to exact current `main`; record source SHA, schema version, ruleset/bootstrap identity, profiler SHA and the exact scenario-configuration response. Verify Stage 1 is closed, Stage 2's packet/service merge is present, whether 02k remains plan-only or has an implementation on main, whether 07a3e remains plan-only or has an implementation on main, and that Stage 3's PR #194 notice projection is represented in the measured source. If a 02k implementation has changed sleep choices or staffing availability, or a 07a3e implementation has changed cook-task assignment timing, refresh and re-review this measurement JIT before setup. If any gate is unresolved, do not create a run.
2. Verify all three matrix configurations in source/API. If A is still unsupported, stop this comparison and record A as blocked. Do not run B/C and present them as a substitute for the requested 80/20 package. A later manager-assigned goal may authorize a separately scoped schedule-only study.
3. Confirm current main contains the independently reviewed 06e1 profiler scenario-selection implementation. Run its GET-only no-run validation to verify the selected scenario and population against the catalog. Separately rely on the focused profiler command test to verify that the selected scenario is forwarded in a run-create request; the no-run validation returns before that request. If either capability is absent, stop before run creation. Do not add an alternate harness without a separate reviewed JIT.
4. Use scripted provider only. For each arm, use three fixed seeds `61601`, `61602`, and `61603`, identically across arms, with no seed chosen after seeing results. Same seed IDs improve reproducibility; because package composition differs, they do not make people or histories paired observations.
5. Keep currently supported settings at their documented defaults across arms: run schedule from the scenario, meal slot capacity, meal preparation duration, restaurant table capacities, service capacities, and staff-room configuration. Record every resolved value from the created run. Do not vary two settings in one contrast. If a setting cannot be fixed to the same value because a scenario rejects it, record that as another package difference and do not claim a single-variable comparison.
6. Target one full logical hotel day from the existing live start at 18:00 through 18:00 the next day (86,400 simulated seconds). This spans dinner, overnight, breakfast, lunch and the next dinner opening. Use a per-run 5,400-second wall cap, matching the bounded extended-run envelope in 06d.4. Stop at the cap or target between ordinary requests; record actual final time and any one-advance boundary overshoot. A run that does not reach the target remains partial and cannot stand in for the daily profile.
7. Run one arm/seed at a time in a dedicated owner-isolated worktree, database/project and scratch output directory after a new run-operations/resource preflight. Do not query another session's database, reuse another session's API, or clean unrelated runs. Retain each owned run only through aggregate review/handoff, then use the authorized exact-owner cleanup path.
8. Analyze run-scoped data read-only after each completed run. Prefer existing profiler summaries and run models/API projections. Before execution, the refreshed JIT must name a small versioned scratch analysis script or exact aggregate query set for any metrics not emitted by the profiler; no ad hoc dashboard/API polling may become the measurement source after results are seen.

The active-workload counters are not a substitute for population size: report both. Capture them at the same logical windows as service and performance measures so a slow interval can be compared with simultaneous decision count, outstanding service work, on-duty role counts and resource queue depth. The profiler's SQL timings/fingerprints and endpoint timings may help locate an outlier; do not infer a causal subsystem from correlation alone. CPU is not currently part of the profiler contract and remains unavailable unless a later reviewed instrumentation plan adds it.

## Measures and evidence source

Report per run, per seed and by fixed logical windows (06d.4 windows, plus meal-window and shift-window rollups). Use medians/ranges across the three seeds; keep each run visible and do not hide incomplete or anomalous runs.

| Domain | Measures | Existing evidence path and interpretation |
| --- | --- | --- |
| Dining / restaurant | Restaurant seats and table count; meal requests by configured meal window; status counts (pending/preparing/ready/served/cancelled); request-to-served duration where timestamps exist; table-claim occupancy and release; queued resource waits, meal-window closure outcomes, and current hunger distribution at meal-window boundaries. | Run settings and `RestaurantTable`/`RestaurantTableClaim`/`MealRequest`, `Activity`, `WorldEvent`, `Person` pressure fields. Count only requests/outcomes the run records. A guest with no request is not a service failure. |
| Kitchen | Cook-slot count by active worker; `MealPreparation` status counts; started-to-completed duration; preparation backlog and due/paused work over time; cook-role scheduled vs actually assigned and occupied; failed/expired task outcomes if emitted. | `MealCookSlot`, `MealPreparation`, `StaffTask`, staff `Person` job/schedule and persisted events. Do not call a configured slot count labor utilization without reporting the worker and task state. |
| Reception | `ReceptionServiceRequest` counts by status, inquiry/need kind, queue wait (`service_started_at - queued_at`), time-to-delivery and timeout/abandonment; max simultaneous service count and configured capacity; scheduled receptionist presence and actual task/activity overlap. | Run configuration, `ReceptionInquiryNeed`, `ReceptionServiceRequest`, `StaffTask`, `Activity`, `WorldEvent`, and `Person.staff_schedule_code`. Attribute each value to logical time. |
| Guest rooms | Generated guest-room count; total declared sleeping capacity and physical occupant capacity; peak occupants and sleepers per room; party-to-room assignment; attempted room/sleep capacity failures if explicitly recorded; unoccupied capacity at each 15-minute sample. | `Location.sleeping_capacity`, `Location.occupant_capacity`, `Person.location`, assigned party codes, `Activity`, and explicit room-related outcomes/events. Missing failure events are unavailable evidence, not proof no pressure existed. Keep six optional staff-room settings out of the comparison or identical across all arms. |
| Shift / role coverage | Scheduled people by role per 15-minute interval and shift; actually on duty/available; active task owners; due/offered/claimed/paused/completed/failed/expired task counts; oldest due-task age and uncovered demand windows; breaks. | Typed staff job/schedule definitions, `Person.staff_schedule_code`, `StaffTask`, task responses/events and active activities. Show schedule coverage separately from physical availability, task acceptance and work completion. |
| Seeded starting history | Actual guest/staff counts and role/job composition; party-size and room distributions; bootstrap meal/commute/arrival counts by role and time; initial hunger/thirst/fatigue/recreation/danger distribution; starting room/table/service inventories. | Exact seed and bootstrap ruleset, persisted people, locations, parties, activities and bootstrap `WorldEvent`/meal history. Report count/distribution and seed spread, not “realistic” or “calibrated” history. |
| Runtime and storage | Simulated seconds reached; wall seconds and wall seconds per simulated hour; resolve/advance/detail/list request time and status; SQL count/time when `--trace-sql` is enabled (disclose wrapper overhead); engine duration where emitted; boundary/decision/choice/event counts; process working set; rows and serialized JSON-field bytes by model at checkpoints. | Existing `profile_longitudinal_run` JSONL and summary, which capture API/service/engine/SQL timing, choice/history counters, working set and row/JSON bytes. Label test-client time as excluding TCP/browser/Vite. JSON bytes/rows are not MySQL on-disk size. Provider time is zero for ScriptedProvider and must not be described as ordinary local-model throughput. |

Report both absolute counts and sensible denominators: per guest, per staff member of the relevant role, per request, per meal window, per simulated hour, and per room/seat/slot where applicable. Include numerator and denominator so small denominators remain visible. Missing fields/metrics are marked unavailable rather than estimated.

## Analysis and decision limits

- Present a matrix of per-seed results, then median and min/max for each arm and metric. With three seeds, these are descriptive ranges, not confidence intervals or proof of stable population effects.
- Contrast A vs B only as a package comparison: 80/20/100 versus 100/12/112 changes guest count, staff count, total people, roster composition, party population, guest-room inventory and likely history volume together.
- Contrast B vs C as a manager/deputy schedule-package sensitivity only. Their roster and total population match, but there is no evidence this isolates all schedule consequences from seeded people/history interactions.
- Report raw requests, waiting, failures, closure, idle seats/rooms/slots and scheduled/actual coverage. Do not choose a preferred staffing number, invent a service-level threshold, infer guest satisfaction/loyalty, infer unrecorded demand, or claim that capacity is adequate from low requests.
- Treat the historical 06d.4 measurements as method/context only. Compare directly only when commit, scenario, instrumentation, measurement window and settings match; otherwise show them separately.
- A bounded external analogy review of Project Zomboid supports measuring active operation/workload and time-aligned diagnostics beside total population, with a clean repeatable baseline. It supplies no transferable capacity curve, player limit, hotel staffing ratio or FPS target. See the official [Build 42.20.1 hotfix](https://theindiestone.com/forums/topic/98369-build-42201-stable-hotfix-released/) and [Build 42.20.3 hotfix](https://theindiestone.com/forums/topic/99711-42203-stable-hotfix-released/); the reviewed scope and limits are summarized in the session scratch research note, not as a project benchmark.
- No stage or cutover blocker is established by a result alone. Any confirmed behavior defect routes to the owning stage with a concrete trace; any product population decision needs a separate user/design decision.

## Tasks and exits

### Task 1: Clear prerequisites before setup

**Files/resources:** No source files in this plan-only task. Future run work uses an isolated measurement worktree, one owned helper project/database and external scratch outputs.

- [ ] Confirm Stage 1's active study is closed without accessing its run or database; obtain closure from the coordination card/manager, not by querying its resource.
- [ ] Refresh the source/JIT against exact current `main` after Stage 2's implementation merge; independently review the refreshed plan and scenario/profiler interface.
- [ ] Verify and record the explicit 80/20 roster/scenario contract, all matrix scenario IDs, the profiler's scenario-selection behavior and all default settings. If any is absent, stop with the exact blocker and required separate JIT; do not create runs.
- [ ] Confirm available disk/runtime headroom and provision only the exact isolated helper project through the repository runbook. Record owner, project/database/ports, start time and stop trigger before the first run query.

### Task 2: Capture the matched-seed package matrix

**Future evidence:** Scratch-only profiler output and compact aggregate report. Do not add run results to Git.

- [ ] Execute arms A, B and C sequentially for seeds 61601-61603, only after Task 1 passes. Use ScriptedProvider, fixed per-run settings and the 24-hour logical target / 90-minute wall cap.
- [ ] Before every run, verify its selected scenario, exact guest/staff counts, schedule/role composition, settings, seed, code/ruleset identity and unique output path. Refuse a mismatched or duplicate run rather than silently adjusting it.
- [ ] After each run, reconcile profiler outcome counts to API boundaries and persisted run counts. Mark provider/status/run errors, early stop, wall-cap stop and overshoot separately. Never resume a partial run to extend the target.
- [ ] Capture the measures table from only that run's persisted data. Keep provider calls disabled; record ScriptedProvider and zero provider attempts as the measurement condition.

### Task 3: Interpret and close the evidence package

- [ ] Produce per-run tables, three-seed median/range summaries, actual window coverage and the limitations in “Analysis and decision limits.” Keep incomplete arms visible.
- [ ] Compare the matched settings and scenario packages; explicitly separate package differences from measured runtime, bottlenecks and capacity outcomes.
- [ ] State which requested measures were not available in current persisted data and create a bounded follow-up JIT before adding instrumentation or changing mechanics.
- [ ] Hand the manager the report path/hash, exact source/schema/ruleset, run IDs, seed and setting matrix, per-arm completion, cleanup proof and findings. Update Stage 6 roadmap/feature-map only in a separately sequenced substantive evidence handoff; this JIT alone changes neither disposition.
- [ ] Remove only the exact owned helper project and its run data after aggregate review/handoff using the repository's identity-checked cleanup command; verify its container, volume and network are absent. Record any cleanup failure as an open resource blocker.

**Exit:** The measurement goal closes only if all three package configurations are supported and reviewed, the three seeds for each arm reach the full logical target or are honestly classified incomplete, each requested measure is reported or marked unavailable, cleanup is verified, and an independent exact-head review of the execution JIT/evidence handoff passes. This plan does not select a population, ratio, capacity target or product acceptance threshold.

## Stops and dependencies

- **Stage 1 active, Run2 incomplete:** no run setup or execution. The preserved Run2 remains incomplete at sim73854/rev1199. Clear only after the manager confirms the Stage 1 study has closed; do not inspect its DB/API/run.
- **Stage 2 time-sharing merged:** its implementation is present on this base. Stage 2 sleep-duration plan 02k was added by PR #193 but remains plan-only here. Neither fact clears the Stage 1 or unsupported 80/20 gates. Refresh source contracts and this JIT from exact current `main` before any eventual study setup, then obtain a fresh exact-plan review.
- **Cook start characterization:** PR #192 added 07a3e as a plan-only Stage 1 characterization. It has not changed the measured source behavior. If a follow-on implementation changes pending-order assignment or cook start boundaries before setup, refresh/re-review the kitchen measurement contract.
- **80/20 scenario unsupported:** stop before run creation. A separately reviewed scenario/roster/configuration implementation must identify 20 staff by typed job, schedule, supervisor and role coverage. The current fixed roster is not a template to extend by guesswork.
- **Profiler lacks scenario selection on current main:** stop before run creation until the exact-reviewed implementation is present on main and its no-run validation proves the selected scenario. Do not use default `storm_hotel` output as if it were B or C.
- **Source/settings/instrumentation changes after refresh:** stop and refresh/re-review this JIT before the next run. Do not combine this study with feature development, staff-room changes, inference, architecture comparisons or calibration.
- **Wall cap, provider/configuration failure or incomplete evidence:** pause the owned run at the next safe boundary, classify it incomplete and report actual coverage. Do not extend a cap, retry uncertain provider work, or promote a partial window into a full-day result.
