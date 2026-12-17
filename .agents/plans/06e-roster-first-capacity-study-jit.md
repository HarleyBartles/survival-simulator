# Stage 6e roster-first capacity study JIT

Status: refreshed executable study specification, planning only. Source base audited: `main@6cecc2c095eceafec40618b1899beb80099be00a`. This plan does not authorize implementation or simulation execution. Execution requires a separately assigned and reviewed goal, current-main refresh, exact resource plan, and explicit manager clearance.

The predecessor `.agents/plans/06e-capacity-staffing-balance-study.md` is retained untouched as superseded history. Its staff-derived guest ratios and 80/20 assumptions are not current policy. The completed profiler-selection artifact `.agents/plans/06e1-profiler-scenario-selection.md` is retired in this successor slice: PR #195's implementation and boundary tests are present in this base, and this plan promotes the relevant current profiler contract and its remaining limits below.

## Decision and study question

Follow the Stage 6 row in `.agents/roadmaps/version-two/roadmap.md`: identify feasible typed role rosters and schedules at **60 and 80 guests**, measure service and resource outcomes under observed demand, and report evidence without selecting a universal staffing ratio or pass/fail staffing threshold. Guest count is an independent fixed input, never derived from staff count. Keep guest requests and service demand D1-driven; do not inject requests or tasks to manufacture load.

Compare the smallest actionable staffing changes in this order:

1. **Cook:** one versus two on-duty Cooks on each meal-service shift. This is first because meal preparation is an existing demand-backed path.
2. **Receptionist:** one versus two on-duty Receptionists on each shift, only after a run-owned service-capacity setting can be matched to the on-duty count (one versus two concurrent service slots).
3. **Daytime Housekeeper:** one versus two on the 06:00-18:00 shift, only after the daily housekeeping demand mechanic is merged and independently validated.

The Cook comparison is the smallest initial pilot. It must include both guest points and matched seed pairs. Its observed variation selects the repeat count for that comparison. Apply the same pre-registered rule to later comparisons; do not pool role outcomes to hide role-specific variation.

## Exact base audit and current capability

This specification is audited against `6cecc2c095eceafec40618b1899beb80099be00a`. Before any implementation or execution, fetch `origin/main`, re-audit the current Stage 6 roadmap row, feature-map disposition, `.agents/plans/stage6-housekeeping-demand.md`, ADR index/relevant ADRs, invariants, scenario configuration, run creation/detail serializers, roster validation, service models, and profiler. Any change to source, schema, provider route, run configuration, profiler serialization, event semantics, roadmap decision, or resource boundary requires refreshing this plan and review against the new exact head.

### What current main supports

- The Stage 6 roadmap specifies 60/80 guests, fixed non-target roles and schedules, Cook then Receptionist then daytime Housekeeper comparisons, matched seeds, observed variation, four-person coverage for two continuous 24-hour posts under two 12-hour shifts, daytime-only Housekeeping, and future separate waiter/porter studies. Feature-map disposition remains pending; current profiler/scenario capability is not capacity evidence.
- `profile_longitudinal_run` supports explicit scenario selection and a GET-only `--validate-only` scenario-catalog check. In actual profile mode it records persisted scenario and roster evidence. The validate-only contract returns before output-directory creation or Run POST. It does not validate an arbitrary role roster or D1 readiness.
- `storm_hotel` has a fixed ordinary staff roster and total-person input; total 100 means 89 guests and 11 staff. `ratio_staffed_hotel` derives guests as four times staff. Neither can encode this study's independent guest points and explicit role arms. The two manager-coverage scenarios are fixed 100-guest/12-staff packages and are not substitutes.
- The roster validator requires one unsupervised Hotel Manager, Cooks reporting to a Head Chef, and other staff reporting to the Manager. Current typed catalog, reporting, schedule, breaks, and role-obligation contracts remain in force. Head Chef is distinct from meal-preparation Cook.
- The ordinary roster currently has Manager 1, Receptionist 2 (one per shift), Security 2 (one per shift), Housekeeper 1 (day only), Head Chef 1 (day), and Cook 4 (two per shift across the meal schedule). Current shifts are 06:00-18:00 and 18:00-06:00 with scheduled breaks; actual availability can differ from roster counts.
- Two posts that each require continuous 24-hour coverage need **four people per role** at two workers per shift, or **two per role** at one worker per shift. The study's Cook and Reception arms compare those counts. Housekeeping is daytime only and does not need overnight coverage.
- Persisted meal requests, preparation, service slots, table claims, and reception request/status/timing data support some demand and completion measures. Run configuration has meal settings, while `Run.reception_service_capacity` defaults to one concurrent slot and current creation/configuration/profiler paths do not expose a verified per-run override. A Receptionist count comparison with an unchanged single slot is not interpretable as staffing capacity.
- Current recurring housekeeping tasks are static room tasks created with a Run, not the approved daily demand mechanic. The separate housekeeping plan specifies one daily obligation at 06:00 for occupied rooms and qualifying recently used unoccupied rooms; replacement of unresolved prior-day tasks with a missed-clean event; overdue derived from last completed clean; daytime-only work; and provisional 600-second duration frozen as an explicit per-Run setting. Do not use static tasks as daily demand or overdue-cleaning evidence.
- System One is D1 local Ollama, but current Run setup uses `SystemOneWithJevFallback`; current profiler choices are scripted/Jev. No explicit verified D1-only capacity configuration exists. An execution design must prove that guest service decisions use D1 and either disable fallback or stop and record any fallback. Count actual provider attempts, including errors and fallback calls; a configured choice-request ceiling is not a substitute.
- Profiler output can report simulation progression, wall time, API call count/time/endpoints, engine/SQL timing (SQL tracing adds overhead), boundary/decision counts, provider attempt evidence, model row counts/JSON bytes, process memory, and event/decision totals. It does not currently measure CPU, MySQL on-disk size, browser/Vite/TCP overhead, truthful full-interval on-duty idle time, or daily housekeeping obligations. Do not infer idle from missing task/activity rows.

### Dependencies before the affected arm

**Shared roster and guest-count interface, required before any arm.** A separate source/configuration JIT must add a study-capable scenario or equivalent explicit Run configuration accepting an independent guest count and typed roster/schedules. Preserve existing `ratio_staffed_hotel` semantics. Validate the exact guest count, role codes/counts, reporting relationships, shift/schedule and breaks; return these fields from the scenario/configuration GET and persist them on creation. Extend the profiler with explicit roster and guest-count selection plus GET-only validation. Verify POST response and initial persisted Run detail against all selected values before any resolve. Test unknown role, invalid supervisor, wrong count/schedule and unsupported guest count fail before persistence. A profile-only override is insufficient if Run creation cannot persist and expose the same roster.

**D1 demand and provider route, required before any arm.** Add an explicit run-owned D1/System One route suitable for the study, with pinned model/provider/profile/tokenizer and a way to prove the actual route. Disable Jev fallback where supported; otherwise the controller must detect a fallback before further resolution and stop. Keep request creation endogenous to guest choices. Prove no hidden request injection. Define per-run and group actual-attempt counters, including failed calls, and unambiguous checkpoints; ambiguous requests are never retried.

**Reception service-capacity interface, required before Receptionist arm.** Expose and persist the concurrent reception-service slot count as a frozen Run setting; return it in read-only configuration and run detail. Set it to one or two to match the on-duty Receptionist treatment, hold every other setting fixed, and verify persisted value before resolve. Reconcile ADR-0037's Proposed status against the existing implementation and contracts in a separate narrow decision/interface slice before this arm. If slot capacity cannot be varied independently and verified, defer this arm; do not attribute a result to headcount.

**Daily housekeeping mechanic, required before Housekeeper arm.** Complete and review `.agents/plans/stage6-housekeeping-demand.md` against then-current main. Merge its daily obligation, missed-clean replacement, overdue derivation and frozen duration setting with focused invariant tests. Confirm task generation at 06:00, no night/occupied-room cleaning, idempotent daily boundaries, no stale open backlog, and truthful persisted cohort outcomes. Confirm a new Run has no synthetic prior-day housekeeping cohort that could be mistaken for the first measured generation. The study must identify obligations by their generation boundary so the second day's replacement/missed-clean outcome can be distinguished from first-day work. Refresh this JIT after merge and before execution. If the mechanic or outcomes differ, defer the Housekeeper arm and report the exact change needed.

**Profiler and evidence interface, required before any arm.** Refresh profiler serialization so every run captures source/config/provider pins, guest point, typed roster/schedule, target arm, seed, selected settings, actual provider attempts/fallbacks, and enough persisted outcomes to reconstruct the defined aggregates. Add or use a run-scoped read-only aggregate extractor. Avoid names, prompts, raw packets, or person-level exports in the handoff. Add on-duty idle only if a separate instrumentation contract persists complete worker state intervals (on duty, break, task/activity, and unassigned); otherwise explicitly mark it unavailable.

Keep already approved waiter table service and porter room-service via-delivery as separate future studies, gated on their actual demand-backed work paths and measurable outcomes. They are outside this matrix.

## Frozen design for a future execution goal

### Roster arms

At both guest points, use the same baseline non-target roster and schedules:

| Role | Baseline count | Schedule |
| --- | ---: | --- |
| Hotel Manager | 1 | Day, 06:00-18:00 |
| Receptionist | 2 | One per 12-hour shift |
| Security | 2 | One per 12-hour shift |
| Housekeeper | 1 | Day, 06:00-18:00 |
| Head Chef | 1 | Day, 06:00-18:00 |
| Cook | 2 | One per shift, using the same frozen meal schedule/break pattern |

Keep the approved direct-supervisor structure and typed job catalog. Use the same room inventory, table inventory, meal windows/duration/slot settings, service policy, schedule breaks and all non-target role counts across each matched pair. Record total staff and guests separately. The base is nine staff; Cook +2 adds two Cooks (two per shift); Reception +2 adds two Receptionists (two per shift); Housekeeper +1 adds one daytime Housekeeper. If a frozen interface requires another role or changes this base, update and review the plan before running. Do not change non-target staffing to make a total-person count constant.

The Cook block runs first: for each guest point compare one Cook on each shift (two total) with two Cooks on each shift (four total). Receptionist then compares one versus two on each shift while the Cook roster stays fixed at the pre-registered baseline. Housekeeper then compares one versus two daytime Housekeepers with other roles fixed. The interpretation is a local contrast around those chosen rosters, not a global staffing curve.

### Seeds, order and repeats

Use matched seed pairs within every guest-point/role comparison. Freeze one five-seed pool in the implementation JIT after verifying provider/runtime support; do not substitute seeds after observing outcomes. Start with three seeds for the Cook pilot at each guest point and both Cook arms (12 Runs). Use a deterministic counterbalanced order: alternate arm order by seed, reverse the starting arm at 80 relative to 60, and record order. Do not share or resume Runs between arms.

For each role block and guest point, compare paired seed differences for these pre-registered primary outcomes: meal completion fraction and median guest wait; for Reception, delivered fraction and median service wait; for Housekeeping, eligible obligation completion fraction and overdue/missed count. Report denominators and no-demand cases explicitly. For each available primary measure, calculate a paired 95% t-interval half-width; select the smallest repeat count N from 3 through 5 that reaches the descriptive precision bands (completion fractions ±0.10, waits ±900 simulated seconds, task counts ±1) for all available primary outcomes at both guest points. These are reporting-precision targets, not pass/fail service criteria. Always add matched pairs so arm order remains balanced. If any primary measure is unavailable or the band is not reached at N=5, stop that block at five seeds, report the uncertainty and recommend a separately scoped follow-up instead of silently expanding the sample.

The pilot therefore begins at 12 Runs. Each complete role block uses at most 20 Runs (2 guest points × 2 arms × 5 seeds); all three blocks use at most 60 Runs. The Cook pilot's observed paired variation selects its own final N before the Cook block is closed. Do not use unpaired runs or post-hoc seed selection.

### Run horizon and budgets

Cook and Receptionist Runs use one fixed 24-hour simulation horizon, starting at 18:00 and ending at the next 18:00 (86,400 simulation seconds). The Housekeeper comparison uses a fixed **48-hour** horizon, starting at 18:00 and ending at 18:00 two days later (172,800 simulation seconds). It crosses the first 06:00 generation after 12 hours and the second after 36 hours, then leaves a 12-hour daytime work window after that second generation. The first measured generation creates the prior-day obligations; the second boundary permits unresolved prior-day obligations to be replaced/recorded as missed and creates the next cohort. Reconcile each cohort separately, including completion, carry/replacement, missed-clean and overdue outcomes through the final 18:00 boundary. Do not combine first-generation work with second-generation replacement denominators. If the merged mechanic's exact semantics do not support this interpretation, stop and refresh the JIT before the Housekeeper arm. Do not extend any Run to finish a desirable outcome; an incomplete horizon is reported as incomplete.

The future execution JIT must verify these finite ceilings against measured current throughput and provisioned resources before any Run:

- Cook and Receptionist Runs have at most 480 wall-clock minutes each, including profile and reconciliation.
- Housekeeper Runs have a distinct cap of 600 wall-clock minutes each for their 48-hour simulated horizon.
- At most 3,000 actual provider attempts per Run, counting successful, failed and fallback calls.
- Cook and Receptionist blocks each have at most 9,600 wall-clock minutes and 60,000 actual attempts at N=5.
- The Housekeeper block has at most 12,000 wall-clock minutes and 60,000 actual attempts at N=5.
- At most 31,200 wall-clock minutes and 180,000 actual attempts for all three role blocks (9,600 each for Cook and Receptionist, 12,000 for Housekeeper).
- Pilot Cook block at N=3: at most 5,760 wall minutes and 36,000 attempts.

These are hard ceilings, not targets. The future owner must show a finite aggregate tracker that includes all scoped Runs, reconcile attempts after each Run, and demonstrate remaining group budget before creating the next Run. Stop before a Run if conservative completion cost does not fit. Stop on the first failed/ambiguous provider request, unapproved fallback, pin/config mismatch, missing evidence, or budget ceiling; do not retry or create a replacement Run for an ambiguous outcome. Require a new reviewed execution plan for any higher cap.

### Outcomes and interpretation

For every arm/seed report observed D1-generated opportunities and their denominators, guest count, exact roster/schedules, actual attendance/availability evidence, run horizon, provider calls/attempts/fallbacks, wall time, simulation throughput, engine/API/SQL timing where enabled, row/JSON growth, and memory. Do not treat no request as failed service.

- **Meals:** D1-observed meal choices/requests by meal window; request status and completion; preparation, seating/table outcome where persisted; guest wait distributions with explicit cohort/time origin; unmet, expired or abandoned outcomes where represented. Distinguish request time from preparation and seating completion.
- **Reception:** D1-observed reception needs/requests; service delivery, wait, timeout/abandonment and no-demand counts from persisted requests/events. Verify slot count and on-duty roster before comparing.
- **Housekeeping:** eligible room obligations by 06:00 generation boundary; tasks created/replaced, completed and missed-clean events; second-generation replacement of unresolved prior-day tasks; overdue cohort at generation and completion time through the following 18:00. Report first- and second-generation denominators and outcomes separately. The 48-hour Housekeeper horizon is necessary to observe the second generation and its post-generation work window. Distinguish daily obligations from existing static recurring tasks. Do not run this outcome before the daily mechanic is merged.
- **Staffing:** rostered and scheduled counts, breaks and persisted task/activity intervals. Report on-duty idle as unavailable unless full interval instrumentation passes its own audit; no task row is not proof of idle.

Publish run-scoped aggregates and per-seed paired differences, with medians/ranges and the selected repeat rule. Do not publish guest identities, staff identities, prompt/provider content, or raw decision packets. State that this is an ordered, single-model/provider, single-environment simulator study with matched seeds, not randomized/blinded real-world evidence. D1/provider nondeterminism, fallback or differences in hidden state can weaken pairing. Results describe only these configurations and cannot establish causal effects, natural demand rates, universal staff/guest ratios, real-hotel generalization, or replication. No preferred roster is declared absent a later explicit roadmap decision.

## Stop, recovery, and completion gates

Before each future Run, read-only verify exact source/schema/config/provider/profile/tokenizer pins, scenario and persisted roster contract, no existing active/ambiguous requests, exact D1 readiness, no unsupported fallback, run/group caps, and all role-specific dependencies. Validate the scenario/configuration via GET-only profiler mode. Create Runs only in the separately authorized exact project; never inspect or mutate historical Stage 1 Run2, other sessions' resources, or unassigned projects.

After each Run, reconcile terminal state, all boundary decisions, requests, provider attempts/fallbacks, outcome denominators, wall/attempt budgets and aggregate capture before the next Run. Keep evidence append-only. On mismatch, timeout, ambiguous operation, provider failure, process loss or cap breach, stop and preserve the exact state; do not resume, retry, migrate, replace or clean without a separately reviewed recovery disposition. Cleanup may target only an exact disposable project/resource named and authorized by that future JIT, and only after the aggregate handoff has been reviewed.

The future execution owner must obtain independent exact-plan and implementation review, explicit manager clearance, and separate resource authorization. This document itself grants none of those permissions. Do not update the Stage 6 feature map or roadmap for a plan-only artifact. Update them only after reviewed evidence changes a durable disposition. If implementation changes the ADR/contracts, follow the ADR workflow and refresh this plan before execution.

## Source and decision references

- [Stage 6 roadmap row](../roadmaps/version-two/roadmap.md), [feature-map disposition](../roadmaps/version-two/feature-map.md), [simulation invariants](../../docs/v2/simulation-invariants.md), and [design principles](../design-principles.md).
- [ADR index](../../docs/decisions/README.md); [ADR-0010](../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md) (staff entry/reporting, as amended by [ADR-0040](../../docs/decisions/0040-category-level-housekeeping-work.md)); [ADR-0025](../../docs/decisions/0025-recurring-staff-shift-schedules.md) (shifts/breaks); [ADR-0029](../../docs/decisions/0029-durable-demand-backed-meal-service.md) and [ADR-0034](../../docs/decisions/0034-independent-meal-preparation-slots.md) (meal service); [ADR-0030](../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md) (active role obligations); and [ADR-0037](../../docs/decisions/0037-capacity-limited-reception-service.md) (reception service, status to reconcile).
- [Stage 6 housekeeping demand plan](stage6-housekeeping-demand.md) for the not-yet-implemented daily mechanic; refresh its source pin before use.
- `world/scenario.py`, `world/roster_validation.py`, `world/models.py`, `world/services.py`, `world/views.py`, `world/decision.py`, and `world/management/commands/profile_longitudinal_run.py` plus focused profiler/API tests at the exact execution base.
