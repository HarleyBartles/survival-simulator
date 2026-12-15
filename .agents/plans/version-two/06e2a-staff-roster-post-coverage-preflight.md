# Scalable Staff Roster and 24-hour Post Coverage Preflight Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add typed support for all eight selected staff families and provide a deterministic, validation-only roster preflight that derives the 4:1 guest count and reports family-post and Cook meal-window coverage.

**Architecture:** Keep family identity as an exhaustive mapping from typed job code, and keep schedule codes as reusable job-specific templates backed by the existing shift catalog. A pure analyzer returns population arithmetic and precise coverage gaps; a new API exposes that result without creating a Run. Actual ratio-run, party, room, and staff-bedroom construction is a separate follow-on specified in `.agents/plans/version-two/06e3-scalable-party-room-generation.md`; this plan does not duplicate or implement that contract.

**Tech Stack:** Existing Django/Python API, `world.codex` typed enums/catalogs, Pydantic `TypedModel` validation, Django check constraints/migrations, existing deterministic schedule helpers. No new dependency.

**Spec:** `docs/v2/feature-map.md` Scale, storage and performance disposition; merged `.agents/plans/version-two/06e2-scalable-4-to-1-roster-support.md`; `.agents/plans/version-two/06e3-scalable-party-room-generation.md`; `docs/v2/simulation-invariants.md`; the user's 2026-12-15 population/room direction (G=ceil(4*S), one guest room per generated party, per-run H, no vacancy padding, partial final floor).

**Execution Strategy:** `executing-plans` - the catalog, database constraints, roster validator, schedule calculation, and validation endpoint share one typed contract and must be integrated sequentially. Per-task subagent handoffs would repeatedly reconstruct the same roster and shift invariants; one implementer with a fresh whole-branch review is the closer fit.

## Global Constraints

- Staff roster input is explicit; `S` is the number of unique staff entries, `G=ceil(4*S)`, and `N=S+G`. Do not infer family counts from the historical v1 vector.
- There is no permanent product population maximum. Keep the existing total-person run validator at 112 in this slice, and report it as a current implementation limit.
- Keep existing scenario roster contents and Run behavior unchanged. No new work, duties, access, authority, provider behavior, or forced choice comes from a job title or schedule.
- Use current shift intervals: day 06:00-18:00, coverage day 08:00-20:00, coverage overnight 20:00-08:00. The only break duration is one hour.
- Preserve meal windows: breakfast 07:00-10:00, lunch 12:00-14:00, dinner 18:00-20:00. Cook-only means `StaffJobName.COOK`.
- The future ratio scenario consumes the current seeded 1/2/3 party generator (weights 5/4/1), one guest room per generated party, and a separate per-run staff-bedroom count `H`. The separate 06e3 JIT proposes `H=ceil(S/3)` as a revisable starting default with explicit per-run override; this is not a product invariant.
- Future room inventory has exactly `P + H` room records, where `P` is the number of generated guest parties. The 06e3 JIT defines guest slots 1..P, staff-bedroom slots P+1..P+H, no vacancy-padding records, and `ceil((P+H)/20)` floors. Floors hold at most 20 room positions, and the final occupied floor may be partial. This plan does not create parties, rooms, sleeping places, Runs, or profiles.
- This planning handoff authorizes no code, tests, database/API activity, simulation run, provider/model call, profiler activity, or runtime resource use. Future implementation tasks may use the isolated migration/test workflow specified below, but that plan does not authorize using current or preserved runtime resources.

## Requirements

- A caller supplies an explicit staff roster. Let `S` be its number of unique staff entries; derive `G = ceil(4*S)` and `N = S + G`. Since `S` is an integer, `G = 4*S` and `N = 5*S`. Do not synthesize family assignments from the v1 proportions.
- Support the eight selected v1 function families as a typed job-to-family crosswalk. A family code is derived from the typed job code, never a display title or a free-text label. Adding a job does not add a duty, task, authority, access rule, or forced choice.
- Evaluate one abstract family post for each of the eight families. The post means scheduled presence for that function family, not a particular room, station, task throughput, service quality, or physical occupancy claim.
- For the candidate 12-hour cohort scheme in this plan, prove 24-hour coverage using actual roster members, shifts, and one-hour breaks. The about-20 staff target is a target to evaluate, not a requirement that overrides a failed coverage result.
- Preserve the fixed 11-staff base roster and 12-staff manager-coverage roster, current run-creation validator maximum of 112, current schedule defaults, and all existing task/provider behavior. A stateless preflight may report a proposed total above 112, but it must report that no current ratio-run creation path supports it.
- Carry the resolved future population/room input contract through the separate 06e3 JIT: preserve the seeded 1/2/3 guest-party size generator and its 5/4/1 weights; create exactly one guest room per generated party; accept staff-bedroom count `H` as a separate per-run input. The 06e3 plan proposes `H=ceil(S/3)` as a revisable default, not a product invariant. Current code's supported staff-room counts of 0 and 6 are implementation support limits, not product rules.
- The 06e3 JIT specifies exactly `P + H` room records, guest slots 1..P, staff-bedroom slots P+1..P+H, no vacancies, `ceil((P+H)/20)` floors and a partial final occupied floor. Keep staff bedrooms as a separate room type and access class; assignment/time-sharing remains outside this roster/preflight slice.
- No scenario run, database write, party/room creation, profiler integration, performance claim, or implementation is included in this plan.

## Review Focus

1. Break and shift boundary equality: each interval is half-open, and no family loses coverage at 06:00, 08:00, 14:00, 15:00, 16:00, 18:00, or 20:00.
2. A Head Chef is part of the kitchen family post but is never counted as a Cook for meal coverage.
3. Reusing one typed schedule template for multiple people does not let a roster assign the same job-mismatched template or hide a missing cohort.
4. Legacy persisted `Run.schedule` JSON missing newly added template keys continues to resolve using current defaults; raw run-list schedule serialization remains raw.
5. A 24-person roster can pass the candidate coverage preflight while reporting `N=120`, `within_current_112_person_limit=false`, and `ratio_run_creation_supported=false`; the current 112 technical validator remains unchanged.

---

Status: plan-only candidate. This plan covers typed role and schedule support plus a deterministic roster/coverage preflight. It does not make a ratio-based simulation run available, claim operational viability, or authorize implementation.

Base inspected: `main@76bd958461b341b002b3ff6d730055524d130959`.

## Current source contract

- `docs/v2/simulation-invariants.md` requires engine-owned eligibility and mechanics, typed jobs and schedules, individual staff choice, deterministic/replayable configuration, and no duties inferred from job title alone. ADR-0010, ADR-0015, and ADR-0030 keep reporting, job identity, and task ownership distinct; real role work remains demand-backed and is not introduced by this roster slice.
- The v1 roster vector `[1,3,4,3,4,2,2,1]` at `.agents/specs/hotel-outbreak-simulation.md` in source history is a historical composition reference. It is not an automatic allocator. The v1 executable roster is absent, and the materials disagree on the kitchen split. The Stage4 audit note `stage4-kitchen-four-person-split-audit-e1723a82.md` (SHA256 `D2DAE3277C58487F461DAD88A30A9F3C1B7913E0E7437B4E2B1CFC65B9BEF9F6`) supports one Head Chef plus Cooks as a plausible typed mapping, but does not establish historical v1 execution.
- `world/codex.py` defines current jobs, job display/department catalogs, four shifts, finite job-specific schedule codes, and one-hour break templates. `coverage_day` is 08:00-20:00 and `coverage_overnight` is 20:00-08:00, with bootstrap arrival/wake/meal windows already defined. Keep those shift times and bootstrap windows. The shift labels are currently management-specific and must become role-neutral if reused across other job families; this is display wording only and must not change their times or bootstrap behavior.
- `world/scenario.py::validate_staff_roster` currently requires person-specific schedule codes, validates schedule/job matching and direct reporting, and performs Cook meal-window coverage. Replace the duplicate-code rule with template-reuse validation while preserving unique person codes, job/schedule matching, one unsupervised Hotel Manager, no reporting cycle, Cook-to-Head-Chef reporting, and other staff-to-manager reporting.
- `world/run_schedule.py::RunSchedule` requires a break entry for every catalogued schedule template, including unused templates, and rejects any Cook break overlapping any configured meal window. `resolve_run_schedule` fills omitted template keys from catalog defaults. New Cook templates therefore need meal-safe defaults, including when a template is not used by the submitted roster.
- `world/scenario_contract.py` defines breakfast 07:00-10:00, lunch 12:00-14:00, and dinner 18:00-20:00. Kitchen preparation is eligible to `StaffJobName.COOK` only. A Head Chef does not satisfy any Cook-only meal-window check.
- `world/models.py::Person` stores `job_code`, `staff_schedule_code`, and `supervisor`; the job and schedule values are enforced by model check constraints and both columns have length 32. Expanding these catalogs requires a migration updating the allow-lists. A separate persisted family column is unnecessary: use one canonical `STAFF_JOB_FAMILY` mapping keyed by `StaffJobName`, and derive family from that typed code.
- `world/scenario.py::validate_scenario_population` and `world/views.py::run_list` enforce the current 112 technical total-person limit; management coverage scenarios separately require exactly 112. This JIT does not modify either limit or any fixed scenario package.
- `world/scenario.py::create_storm_hotel_run` owns transactional Run/person/party/location/connection construction. It derives guest count from a fixed roster and uses the seeded party-size RNG. `world/room_inventory.py::make_room_inventory` currently adds vacancy slots, including a spare floor for exact multiples of 20. `make_staff_room_inventory` and `Run` constraints currently support only 0 or 6 staff rooms; the Run builder only enables staff-room time-sharing for fixed management scenarios. This coupling is why actual ratio-run construction is a separate follow-on slice.
- The main delta from prior plan base `fec3489ad300cc7144f1db224cd67d0b4a12fb81` to this base adds the separate plan `.agents/plans/version-two/06e3-scalable-party-room-generation.md` and updates Stage6 roadmap/feature-map register text. It changes no `world/` source or staff runtime interface. The 06e3 plan owns the actual party and room-construction contract, including the revisable `ceil(S/3)` initial H default; the current feature map and roadmap describe it as product direction, not implemented v2 support.
- The subsequent `364e53fc..4fe805d6` delta moves dashboard work-slice register rows from `docs/v2/roadmap.md` into shared coordination records and updates dashboard/manager guidance. It changes no Stage6 plan, `docs/v2/feature-map.md`, `world/` source, or staff runtime interface.
- The `4fe805d6..76bd9584` delta from PR #238 updates only collaboration/manager guidance; it changes no Stage6 plan, feature map, `world/` source, or staff runtime interface.

## Proposed typed roster and schedule

Use a canonical job-to-family map. The map derives the family from a typed job; callers do not submit a second family value that could contradict it.

| Family post | Eligible typed job(s) | Direct reporting | Candidate cohorts |
| --- | --- | --- | --- |
| Management | `HOTEL_MANAGER`, `DEPUTY_MANAGER` | One unsupervised `HOTEL_MANAGER`; each Deputy reports to that manager | Manager day; Deputy swing and night |
| Reception | `RECEPTIONIST` | Hotel Manager | Day, swing, night |
| Kitchen | `COOK`, `HEAD_CHEF` | Cooks report to Head Chef; Head Chef reports to Hotel Manager | Cook day and swing; Head Chef night |
| Restaurant/bar | New `RESTAURANT_BAR_ATTENDANT` | Hotel Manager | Day, swing, night |
| Housekeeping | `HOUSEKEEPER` | Hotel Manager | Day, swing, night |
| Maintenance | New `MAINTENANCE_TECHNICIAN` | Hotel Manager | Day, swing, night |
| Security | `SECURITY_OFFICER` | Hotel Manager | Day, swing, night |
| First aid | New `FIRST_AID_ATTENDANT` | Hotel Manager | Day, swing, night |

Add department enum values `RESTAURANT_BAR`, `MAINTENANCE`, and `FIRST_AID` with canonical titles `Restaurant/Bar Attendant`, `Maintenance Technician`, and `First Aid Attendant`. Do not add work definitions or new eligibility for those jobs. Preserve the reviewed kitchen candidate as one Head Chef plus three Cooks; one Cook covers day, one covers swing, and the additional Cook is a second member on either Cook template. This is a v2 proposal, not recovered v1 implementation. A minimum-coverage fixture with one Chef and two Cooks is only a mathematical test fixture, not the selected kitchen mix.

Use these stable reusable schedule-code values, all below the Person field's 32-character limit:

| Family | Day code | Swing code | Night code |
| --- | --- | --- | --- |
| Management | `r_day_hotel_manager` (`HOTEL_MANAGER`) | `r_swing_deputy` (`DEPUTY_MANAGER`) | `r_night_deputy` (`DEPUTY_MANAGER`) |
| Reception | `r_day_reception` | `r_swing_reception` | `r_night_reception` |
| Kitchen | `r_day_cook` | `r_swing_cook` | `r_night_chef` (`HEAD_CHEF`) |
| Restaurant/bar | `r_day_restbar` | `r_swing_restbar` | `r_night_restbar` |
| Housekeeping | `r_day_housekeeper` | `r_swing_housekeeper` | `r_night_housekeeper` |
| Maintenance | `r_day_maintenance` | `r_swing_maintenance` | `r_night_maintenance` |
| Security | `r_day_security` | `r_swing_security` | `r_night_security` |
| First aid | `r_day_firstaid` | `r_swing_firstaid` | `r_night_firstaid` |

Reception codes map to `RECEPTIONIST`; restaurant/bar to `RESTAURANT_BAR_ATTENDANT`; housekeeping to `HOUSEKEEPER`; maintenance to `MAINTENANCE_TECHNICIAN`; security to `SECURITY_OFFICER`; first aid to `FIRST_AID_ATTENDANT`. Kitchen codes use the jobs shown in the crosswalk. Management day uses `HOTEL_MANAGER`; management swing and night use `DEPUTY_MANAGER`. Each reusable code represents one exact job, shift, and shared break template.

Use the existing shift windows as cohorts:

| Cohort | Existing shift code | Interval | Proposed one-hour break |
| --- | --- | --- | --- |
| Day | `DAY` | 06:00-18:00 | 15:00-16:00 |
| Swing | `COVERAGE_DAY` | 08:00-20:00 | 14:00-15:00 |
| Night | `COVERAGE_OVERNIGHT` | 20:00-08:00 | 06:00-07:00 |

Create exactly the 24 new job-specific reusable schedule templates listed in the table, with stable values of at most 32 characters. Preserve all existing schedule codes and their fixed-scenario break definitions. Add the ratio-specific `r_day_hotel_manager` template for the day `HOTEL_MANAGER` with a 15:00-16:00 break; do not reuse an existing manager code or alter its fixed-scenario behavior. The new day-Cook schedule also uses 15:00-16:00, overlapping the swing cohort. The swing-Cook template uses 14:00-15:00. The night Head Chef uses 06:00-07:00. For the remaining families use the same staggered cohort break pattern.

Half-open interval reasoning: the night break 06:00-07:00 is covered by the day cohort, the swing break 14:00-15:00 by the day cohort, and the day break 15:00-16:00 by the swing cohort. Day and night overlap 06:00-08:00; day and swing overlap 08:00-18:00; swing covers 18:00-20:00; night covers 20:00-06:00. This gives continuous scheduled family presence when each family has one person in each cohort and the break rules above. Every schedule and break must still be checked with the implementation's interval calculator, not accepted from this table alone.

Under this three-cohort, 12-hour shift construction, two workers cannot cover one family post for 24 hours: each shift has a one-hour scheduled break, so two workers provide at most 22 post-hours. Three staggered workers provide the candidate coverage. For eight distinct family posts, this construction therefore needs at least 3 x 8 = 24 assigned staff. This is a lower bound for this specified shift/break/post design, not a universal staffing minimum. A 24-person coverage fixture can use three kitchen-family members (one Head Chef and two Cooks); a source-grounded 1+3 kitchen mix with three staff in each other family has S=25. S=20 gives G=80 and N=100, but cannot provide three workers to each of the eight posts; the preflight must identify the exact family and intervals without silently reallocating staff. S=24 gives G=96 and N=120; it can pass the minimum coverage fixture but exceeds the current 112 run validator. S=25 gives G=100 and N=125 for the 1+3 kitchen example, also above the current validator. The 112 limit allows at most S=22 when N=5*S; no ratio Run under the current limit can satisfy all eight posts under this candidate design. The preflight reports both facts and creates no Run.

## Future scenario-construction contract and scope split

The separate 06e3 JIT owns scenario-construction rules: select staff roster size `S`; derive `G=ceil(4*S)`; preserve the seeded party-size generator and final-party truncation; create one guest room per generated party; accept integer staff-bedroom count `H` per run. It proposes `H=ceil(S/3)` as a revisable starting default with explicit override, not a permanent ratio. For `P` generated parties, 06e3 specifies exactly `P+H` room records in deterministic slots 1..P for guest rooms and P+1..P+H for staff bedrooms; floor count is `ceil((P+H)/20)`, there are no vacancy records, and the final floor may be partial. Room generation is outside this roster/preflight implementation; do not replace or fork 06e3's contract here.

This plan does not modify `create_storm_hotel_run`, `make_room_inventory`, `make_staff_room_inventory`, Run/person/party/location persistence, `POST /api/runs/`, or the profiler. The run builder is one atomic scenario-construction flow across those seams and is specified separately in 06e3. The new 24-person covered candidate totals 120, already above `MAX_SUPPORTED_PERSON_COUNT=112`; preserving the current technical limit means no full-coverage ratio Run can be created by this slice. Staff-bedroom ownership, occupant assignment, and time-sharing remain separate behavior questions; 06e3 explicitly preserves current staff-room time-sharing semantics and gates any other H value. Any later change to technical run support requires separate review. Do not describe the settled guest-room rule as undecided or contradict 06e3's revisable `ceil(S/3)` initial default.

## Implementation plan

### Task 1: Extend typed staff identity and reusable schedule templates

**Files:**
- Modify: `world/codex.py` (job, department, family map, schedule enums and definitions)
- Modify: `world/models.py` (Person job/schedule constraints)
- Create: `world/migrations/0056_scalable_staff_roster_catalog.py` (next sequence at reviewed source base 4fe805d6; recalculate against exact main before implementation)
- Test: `world/test_staff_catalog.py`
- Test: `world/test_migrations.py`

**Interfaces:** `STAFF_JOB_FAMILY: dict[StaffJobName, StaffFamilyName]` is exhaustive; every staff job maps to exactly one family. Schedule definitions remain `StaffScheduleDefinition(shift, job_code, break_start_seconds, break_end_seconds)` and are reusable by any number of roster entries. No second persisted family column is added.

- [ ] Add the three typed job codes and canonical title/department definitions; add `StaffFamilyName` and the exhaustive job-to-family map. Do not add behavior, task eligibility, access, authority, or work definitions.
- [ ] Add exactly the 24 schedule-code values in the proposed mapping table. Assert each persisted schedule code fits the existing 32-character Person field and enum/model allow-list; each code's `StaffScheduleDefinition.job_code` matches its table mapping.
- [ ] In `world/test_staff_catalog.py`, assert `r_day_hotel_manager` is a new ratio-specific `HOTEL_MANAGER` template with the table's day shift and 15:00-16:00 break; assert the new-template set equals the table's 24 codes, and existing fixed schedule definitions remain unchanged.
- [ ] Reuse shift definitions `DAY`, `COVERAGE_DAY`, and `COVERAGE_OVERNIGHT` with their existing times and bootstrap windows. Generalize only their job-specific display labels; preserve start/end and bootstrap values exactly.
- [ ] Use break defaults 15:00-16:00 for day, 14:00-15:00 for swing, and 06:00-07:00 for night. Do not change any existing fixed-scenario schedule's break.
- [ ] Add a migration that expands Person job/schedule choices and check constraints. It must preserve all existing person rows and values; no migration may rewrite a fixed roster or stored Run schedule.
- [ ] Add a falsifiable catalog test that rejects a job whose schedule template names another job, plus a mutation test that removes one family mapping and proves the exhaustive-map check fails.

### Task 2: Add pure roster and post-coverage analysis

**Files:**
- Create: `world/roster_validation.py`
- Modify: `world/scenario.py::validate_staff_roster` to delegate shared structural validation while preserving its existing fixed-roster contract
- Modify: `world/run_schedule.py` only if the shared schedule catalog integration requires it
- Test: `world/test_staff_roster_coverage.py`
- Test: `world/test_run_schedule.py`

**Interfaces:** `analyze_staff_roster(roster, run_schedule) -> RosterAnalysis` returns derived counts, sorted family coverage gaps, meal-window Cook coverage, and structural validation errors. `RosterAnalysis` contains `staff_count`, `guest_count`, `total_count`, `family_counts`, `family_gaps: tuple[FamilyCoverageGap]`, `cook_window_gaps: tuple[CookWindowGap]`, `structural_errors: tuple[StructuralError]`, and `within_current_112_person_limit`. `FamilyCoverageGap` has `family_code`, `start_seconds`, and `end_seconds`; `CookWindowGap` has `meal_code`, `start_seconds`, and `end_seconds`; `StructuralError` has a stable `code` and non-sensitive message. `ratio_run_creation_supported` is false in this slice. `validate_staff_roster(roster)` remains the raising compatibility wrapper used by fixed scenario creation.

- [ ] Derive `S` from unique roster member codes; compute `G=4*S` and `N=5*S` with integer arithmetic. Return invalid input errors for empty roster, repeated person codes, unknown job/schedule, job/schedule mismatch, unknown/missing supervisor, reporting cycle, invalid manager count, and invalid direct-report type.
- [ ] Derive family only through `STAFF_JOB_FAMILY`. Do not accept family names in request input and do not use the historical v1 vector to allocate jobs.
- [ ] Allow multiple people to share a job-matched schedule template. Remove the `schedule_code` uniqueness rule only; retain unique `person_code` and every other structural constraint.
- [ ] Evaluate scheduled presence over the repeating 24-hour day from shift and break boundaries using half-open intervals. Return deterministically sorted uncovered intervals per family post. A person on break is unavailable; off-shift people do not cover a post.
- [ ] Evaluate meal windows independently from family coverage. Use the resolved `RunSchedule`, count only `COOK`, and return gaps for breakfast, lunch, and dinner. Do not count `HEAD_CHEF` as a Cook.
- [ ] Set `within_current_112_person_limit` from `N <= MAX_SUPPORTED_PERSON_COUNT`, but do not reject a preflight merely because N exceeds 112. Keep `ratio_run_creation_supported=false` because no ratio Run creator is implemented in this slice. These are capability diagnostics, not a permanent population limit.
- [ ] Preserve strict global `RunSchedule` validation: every catalog template has a break; no catalogued Cook break overlaps any configured meal window, including unused templates; wrap-midnight shifts and legacy schedule defaults still resolve.
- [ ] Prove the schedule construction: a 24-staff fixture with three members per family has no family gaps; an S=20 fixture is explicit test data (not a generated default) and returns its exact gaps; removing the swing member from one family yields a gap from 18:00-20:00; overlapping day and swing breaks yields a precise gap; a break at 06:00-07:00 is covered by the day cohort.
- [ ] Prove meal separation: the 24-staff kitchen fixture has a Cook for each default meal window; a Head-Chef-only breakfast fixture fails breakfast; moving both Cook breaks to overlap lunch fails the Cook-window check or `RunSchedule` validation for the specific documented reason.
- [ ] Test the default fixed 11-staff and 12-staff roster structures through their existing validators. Do not rewrite their members, schedules, or output packages.

### Task 3: Expose a deterministic validation-only API

**Files:**
- Modify: `config/urls.py`
- Modify: `world/views.py` (including additive staff job/schedule catalog fields in `codex`)
- Test: `world/test_api.py`

**Contract:** Add `POST /api/staff-roster/validate/`. Input is an explicit `staff_roster` list with `code`, `job_code`, `schedule_code`, and `supervisor_code`; optional `schedule` uses the existing per-run partial schedule shape. The server derives S/G/N. Return the `RosterAnalysis` values as JSON, a stable sorted list of structural errors/gaps, and `ratio_run_creation_supported: false` with reason that this endpoint only validates and current ratio-run construction is not implemented. Include `within_current_112_person_limit`. This endpoint performs no DB read/write, creates no Run, and returns no generated people, parties, or rooms. Add typed job and schedule definitions to the read-only `/api/codex/` response so clients need not duplicate catalog strings.

- [ ] Validate unknown fields, malformed roster entries and unknown schedule/job codes deterministically; use the existing API error envelope for invalid syntax and typed diagnostics for a valid roster that has coverage gaps.
- [ ] Resolve an omitted schedule from existing defaults. For a supplied partial schedule, call `resolve_run_schedule`; do not accept a second schedule vocabulary.
- [ ] Return identical JSON for identical request data independent of process order. Sort family codes, gap intervals, and error codes.
- [ ] Verify a 24-person minimum-coverage fixture returns S=24, G=96, N=120, all eight family posts covered, Cook windows covered, and `within_current_112_person_limit=false`, while `ratio_run_creation_supported=false`. The 1+3-kitchen candidate with three staff in each other family is a separate S=25, G=100, N=125 fixture, not an allocator.
- [ ] Verify an S=20 candidate returns G=80, N=100 and coverage gaps; it must not be silently expanded or labeled covered.
- [ ] Verify `/api/scenario-configuration/` and run creation still advertise only existing fixed scenarios and still reject totals above 112. No profiler or UI claims ratio-run support.

## Follow-on scenario-construction plan (not part of this implementation)

After a separate assignment and exact-main JIT review, the 06e3 ratio-run builder consumes the selected typed roster, derives `G=ceil(4*S)`, preserves the current seeded party-size algorithm, creates exactly one guest room per generated party, and accepts staff-bedroom count `H` as a separate per-run input. 06e3 proposes `H=ceil(S/3)` as a revisable starting default with explicit override; it is not a product invariant. Future exact inventory is `P+H` room records (P generated parties), with guest slots 1..P, staff slots P+1..P+H, no vacancy padding and `ceil((P+H)/20)` occupied floors, at most 20 room positions per floor, and a partial final occupied floor when needed. Do not derive party count directly from G or bedroom count from S outside this proposed default. Current `STAFF_ROOM_COUNT_VALUES=(0,6)` and the Run constraint remain technical limits unless separately changed. Staff-bedroom assignment/time-sharing requires its own explicit behavior boundary. Because N=120 is required by the candidate 24-staff coverage construction and current run support ends at 112, the follow-on must also name a separately reviewed technical capacity implementation gate before any full-coverage ratio Run is created. This plan does not claim a permanent product cap and does not lift the current code limit.

## Stop gates and compatibility risks

- Stop before changing code if current ownership of `world/codex.py`, `world/scenario.py`, `world/models.py`, or migrations is active elsewhere; refresh from exact current main and coordinate the specific interface before implementation.
- Before a Run-generation implementation, refresh `.agents/plans/version-two/06e3-scalable-party-room-generation.md` to exact main and the implemented roster interface. It must consume the selected roster from this plan rather than allocate jobs itself; any staff-bedroom ownership/time-sharing remains separately gated. No Run may be created above the current technical limit until a separate capability change is reviewed.
- Do not remove the 112 run validator or scenario-specific fixed package behavior in this slice. Do not run a ratio simulation; no complete 24-hour coverage roster fits under the current 112-person technical ceiling.
- Current Run.schedule rows are JSON. New templates must be filled from catalog defaults for old rows with missing keys. Preserve raw `/api/runs/` schedule representation and existing schedule resolution for run detail/advance.
- Model check constraints and serializer/catalog consumers must accept the three new job codes and all added schedule codes. Keep job titles, departments, schedules, family mapping, and duties as distinct concepts.
- 24-hour family post presence, Cook-only meal-window availability, actual meal throughput, shelter/service quality, staff-room use, and operational viability are separate claims. Only the first two are computed here.
- A schedule or title never forces work. New jobs remain identity-only until a separate reviewed work-definition slice adds typed tasks and eligibility under ADR-0030.

## Handoff and validation

Before implementation, the owner must refresh from current main, check current file ownership, and obtain a separate implementation authorization. The implementation lane is sequential `executing-plans`; the new job/schedule catalog, database check constraints, reusable roster validation, coverage calculation, and validation API share one contract and one deterministic schedule, so interleaving independent implementers would increase integration and context-reconstruction risk.

Plan-readiness self-review checklist:
- [ ] All eight family/job mappings, reporting rules, shift cohorts, breaks, coverage boundaries, meal-only Cook rules, current technical limit, resolved room-input policy, and explicit exclusions map to a concrete task or follow-on gate.
- [ ] No placeholder task remains; every interface and negative case has a stated expected outcome.
- [ ] The API is validation-only and cannot create a Run or trigger resource use.
- [ ] The implementation does not infer a family allocation, staff-bedroom count, staff-room assignment, product cap, or operational viability.
- [ ] A fresh exact-head independent plan reviewer confirms source claims, interval arithmetic, cap math, stop gates, and no stale room-choice language before this plan is handed to execution.

Source inspection was read-only at `main@76bd958461b341b002b3ff6d730055524d130959`; the merged 06e2 JIT, separate 06e3 party/room JIT, Stage4 kitchen split audit, and current product-direction docs are cited inputs. No source, test, schema, database, API, Run, provider/model, profiler, Docker, or runtime resource was used. This plan is a proposed implementation sequence only.
