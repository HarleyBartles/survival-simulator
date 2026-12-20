# Stage 6 Housekeeping Cohort Extractor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a run-scoped, read-only aggregate command that independently reconstructs and reconciles daily housekeeping cohorts from persisted run-owned history and task evidence.

**Architecture:** Add one offline Django management command that accepts exactly one existing Run ID, reads only rows owned by that Run, and emits an allowlisted aggregate JSON document to stdout. It reconstructs each observed 06:00 obligation cohort from the same covered history and task semantics used by housekeeping generation, then reconciles generated tasks, replacements, overdue state, and completion evidence without altering simulation behavior or any row.

**Tech Stack:** Django management command, ORM, existing `Run`, `Person`, `Location`, `StaffTask`, and `WorldEvent` models, Django command tests.

**Spec:** [Stage 6 roster-first capacity study JIT](06e-roster-first-capacity-study-jit.md), especially Daily housekeeping mechanics, Profiler and evidence interface, Housekeeping outcomes, and the 48-hour Housekeeper horizon.

**Execution Strategy:** `executing-plans` - history reconstruction, event/task joins, and aggregate output share one run-scoped contract and are order-dependent; inline execution preserves one context, followed by one fresh independent whole-diff review.

## Global Constraints

- Fetch and audit exact current `origin/main`, this plan, the Stage 6 parent JIT, the Stage 6 roadmap row, ADR index and relevant ADRs, invariants, models, housekeeping generation/selection code, profiler, and existing tests before implementation.
- Implement only this aggregate extractor slice. Do not change simulation semantics, models/schema, APIs, profiler behavior, Session 1's roster/configuration implementation JIT/API, or Session 2's ADR-0037 reconciliation/Reception setting work.
- Do not create/advance a Run, call an API, invoke a provider/model, or use shared runtime resources. All tests use synthetic database fixtures and mocked external transports if present.
- Require one explicit existing Run ID. Never enumerate or select Runs implicitly. Every model query, event join, and validation is scoped to that exact Run; related person/location/task IDs must also resolve within that Run.
- Keep the reader read-only: no saves, updates, deletes, migrations, Run creation, API client, profiler wrapper, filesystem output, or provider/client initialization. Emit JSON to stdout only.
- Output aggregate counts/distributions only. Exclude person names/codes, room codes/IDs, task codes/IDs, event actors, raw payloads, decision/provider packet data, and any person-level rows. Run ID and explicit measured simulation bounds are allowed for traceability.
- Do not infer eligible-room history from a final `Person.location`, task count, profiler event totals, or an uncovered history interval. If required history/coverage or event/task joins are missing or contradictory, report the affected aggregate as unavailable with a stable reason and nonzero command exit; never invent a denominator.
- Treat a cohort as observed only when its persisted generation-due event establishes it; a valid cohort may have zero eligible rooms and zero tasks. Do not synthesize a cohort from wall-clock expectation, horizon, or an exclusive observation cap.
- Define `completion_fraction` only for a reconciled positive denominator. For a valid zero-obligation cohort, emit JSON `null` with `completion_fraction_reason: "no_obligations"`; for an unreconciled/unavailable cohort, emit JSON `null` with `completion_fraction_reason: "integrity_unavailable"` and a specific stable cohort-level unavailable reason. Never encode 0/0 as zero, one, NaN, or an omitted field.
- Keep each generation cohort separate by exact `available_at`; do not merge first-generation outcomes with the second generation's replacement obligations.
- Do not add meal or reception aggregates in this slice. Report them as `not_included` with follow-up dependencies. Mark truthful on-duty idle `unavailable` until complete worker-state intervals exist.
- Preserve the parent JIT's 48-hour Housekeeper window and its first/second 06:00 boundary interpretation. This extractor alone does not authorize a study arm or clear any parent gate.

## Review Focus

- A second Run contains matching task/event codes, but its rows must never affect the selected Run's denominator or results; the test uses isolated Run ownership and cross-run references.
- Same-time arrivals and cleaning completions can change eligibility at 06:00; the test covers ordered `(simulation_time, sequence)` and requires complete same-tick history coverage before producing a denominator.
- An exact observation cap at 06:00 may leave generation due but unprocessed; the test proves the command emits no cohort for a missing generation event.
- A missed-clean link can point to the wrong room, Run, or generation; tests require both task IDs to resolve to same-run cleaning tasks for the same room and exact replacement boundary.
- A completion row can disagree with its event time or terminal status, and a valid cohort may have zero obligations; tests require matching completion evidence and distinguish valid `null/no_obligations` from invalid `null/integrity_unavailable` without producing NaN or inventing a ratio.
- Unreconciled completion evidence makes every completion-latency summary member `null`; the stable cohort `integrity_reason` explains why, while a valid empty cohort retains latency count zero.

---

## Current source audit

Audited against exact current `origin/main@e050392930ac574252f9025b7113f84cf6a7abb1` (after PRs #305 through #310). Since the previous implementation base `f78b37c`, #307 added the `capacity_study` scenario, a nullable `Run.guest_count` field/migration, and capacity-study configuration/serialization paths; #308 clarified helper authorization policy; #309 updated only the Stage 7 profile JIT; #310 added the next planned meal-service aggregate JIT and adjusted Stage 6 sequencing. These changes do not alter housekeeping source contracts. The source diff changes no `Location`, `Person`, `StaffTask`, or `WorldEvent` schema and does not change `_ensure_housekeeping_work` or `_select_room_cleaning_task`. The extractor still reads the same run-owned history/task/event contract; its worktree must apply migration 0065 before DB tests. ADR statuses and housekeeping behavior remain unchanged. This plan is a JIT, not durable product truth.

| Evidence area | Current persisted/source seam | What this plan may conclude |
| --- | --- | --- |
| Profiler | `world/management/commands/profile_longitudinal_run.py::_event_counts`, `_history_size`, and `handle` | The profiler has run-scoped event-kind counts and row/JSON-size measurements. Its validation-only path reads scenario catalog through a local API client; normal profile mode creates/advances a Run. It does not produce housekeeping eligible-room or cohort outcome aggregates and must not be reused as the read-only extractor. |
| Housekeeping obligations | `world/services.py::_ensure_housekeeping_work`, `_select_room_cleaning_task`; `Run.history_contract_version`, history coverage fields; guest `INITIALIZED`/`ARRIVED` history events; `StaffTask`; `WorldEvent` | The source creates daily obligations only at 06:00 when a persisted generation-due event exists. Occupied guest rooms qualify; otherwise a room qualifies after covered guest use strictly later than its latest successful clean. The history watermark includes a same-tick sequence boundary. Generation tasks carry `available_at`; missed-clean payloads carry old `task_id` and new `replacement_task_id`; task status/completed time and completion events are persisted. This supports a read-only cohort reader if coverage and joins validate. |
| Meals | `MealRequest` and `MealPreparation` in `world/models.py`; meal event writers in `world/services.py` | Request status and requested/ready/served times plus preparation status/start/completion times are persisted. Meal evidence is a future aggregate slice; this JIT does not reinterpret request, preparation, service-window, seating, or completion semantics. |
| Reception | `ReceptionInquiryNeed` and `ReceptionServiceRequest` in `world/models.py`; [ADR-0037](../../docs/decisions/0037-capacity-limited-reception-service.md) | Inquiry and service request status/timing are persisted, and Run has a reception capacity field. The Stage 6 JIT still requires a verified per-Run setting path before a Receptionist arm. ADR-0037 remains Proposed pending its implementation acceptance conditions; this plan neither changes it nor claims a capacity comparison is ready. |

The parent study's Housekeeper horizon starts at 18:00, crosses generation boundaries at +12h and +36h, and ends at +48h (18:00), leaving a 12-hour daytime work window after the second cohort. A generation is reported only from its persisted event/task evidence; an exclusive observation cap exactly at 06:00 does not create a cohort. On-duty idle remains unavailable because absence of a task does not establish complete on-duty/break/activity/unassigned intervals.

### Task 1: Add an explicit, read-only Run selection and output contract

**Files:**
- Create: `world/management/commands/aggregate_housekeeping_cohorts.py`
- Test: `world/test_management_commands.py`

**Interfaces:**
- Consumes: one required positional `run_id` parsed as an integer primary key.
- Produces: one stdout JSON object with `schema_version`, `run_id`, `status`, `unavailable_reasons`, `observed_cohorts`, and `excluded_measures`. `status` is `complete` only when every observed cohort passes reconstruction and reconciliation; otherwise it is `unavailable` and command exit is nonzero.
- Each cohort object contains only `generation_at`, `eligible_room_count`, `generated_task_count`, `overdue_count`, `task_status_counts`, `completed_count`, `completion_fraction`, `completion_fraction_reason`, `completion_latency_seconds` summary (`count`, `median`, `p95`), `replacement_link_count`, `integrity`, and `integrity_reason`. `completion_fraction` is numeric only for a valid positive denominator; it is `null` with `no_obligations` for a valid empty cohort, or `null` with `integrity_unavailable` plus a specific `integrity_reason` if evidence cannot be reconciled. Latency summary members are all `null` when `integrity` is `unavailable`; `integrity_reason` supplies the stable reason. For a valid empty cohort, latency count is zero and median/p95 are `null`. No identifier arrays or raw event values are emitted.

Example of the public output shape (the command includes only aggregate values and the selected Run ID):

```json
{
  "schema_version": 1,
  "run_id": 123,
  "status": "complete",
  "unavailable_reasons": [],
  "observed_cohorts": [
    {
      "generation_at": 108000,
      "eligible_room_count": 8,
      "generated_task_count": 8,
      "overdue_count": 2,
      "task_status_counts": {"AVAILABLE": 6, "COMPLETE": 2},
      "completed_count": 2,
      "completion_fraction": 0.25,
      "completion_fraction_reason": null,
      "completion_latency_seconds": {"count": 2, "median": 1800, "p95": 2400},
      "replacement_link_count": 0,
      "integrity": "valid",
      "integrity_reason": null
    },
    {
      "generation_at": 194400,
      "eligible_room_count": 0,
      "generated_task_count": 0,
      "overdue_count": 0,
      "task_status_counts": {},
      "completed_count": 0,
      "completion_fraction": null,
      "completion_fraction_reason": "no_obligations",
      "completion_latency_seconds": {"count": 0, "median": null, "p95": null},
      "replacement_link_count": 0,
      "integrity": "valid",
      "integrity_reason": null
    }
  ],
  "excluded_measures": {
    "meals": "not_included",
    "reception": "not_included",
    "on_duty_idle": "unavailable"
  }
}
```

- [ ] **Step 1: Add tests for required and nonexistent Run IDs.** Use the existing Django command-test patterns in `world/test_management_commands.py`. Call `call_command("aggregate_housekeeping_cohorts", stdout=StringIO())` without an ID and with an unknown ID. Assert both fail before writing JSON and that no new Run exists.
- [ ] **Step 2: Run the two focused tests and confirm the command is missing.** Run `python manage.py test world.test_management_commands.AggregateHousekeepingCohortsCommandTests --parallel 4`. Expected before implementation: Django reports the requested command cannot be found.
- [ ] **Step 3: Implement argument parsing and exact Run lookup.** Resolve one `Run` by primary key; return a `CommandError` for missing/unknown input. Keep every subsequent query scoped to the resolved key, for example:

```python
try:
    run = Run.objects.get(pk=options["run_id"])
except Run.DoesNotExist as exc:
    raise CommandError("unknown run_id") from exc

events = WorldEvent.objects.filter(run_id=run.pk)
tasks = StaffTask.objects.filter(run_id=run.pk)
```

Use no `Client`, API route, `Run.objects.all()`, provider factory, output path, or write operation. Serialize the explicit top-level schema to `self.stdout` with stable sorted JSON keys.
- [ ] **Step 4: Run the focused tests and assert side-effect absence.** Re-run the command test class. Assert selected Run and a second fixture Run retain identical row counts and key values before/after command execution; mock/patch the Django test client/provider factory constructors to fail if touched.

### Task 2: Reconstruct observed eligible room cohorts from persisted history

**Files:**
- Modify: `world/management/commands/aggregate_housekeeping_cohorts.py`
- Test: `world/test_management_commands.py`

**Interfaces:**
- Consumes: exact Run selection from Task 1 and run-owned `WorldEvent`, guest `Person`, `Location`, `StaffTask`, and Run history-coverage fields.
- Produces: a sorted set of actual cohorts keyed by the persisted `housekeeping_demand_generation_due` event's simulation time, each paired with an independently reconstructed expected guest-room set and the task rows whose `available_at` equals that time. Zero eligible rooms is a valid observed cohort when evidence is complete.

- [ ] **Step 1: Add fixtures and tests for occupied rooms, covered empty-room use, last-clean cutoff, and same-tick arrival ordering.** Construct events with guest `INITIALIZED`/`ARRIVED` locations and successful-clean events; assert occupied rooms and unoccupied rooms used strictly after the latest clean are eligible, while unused rooms and use at/before the clean tuple are excluded. Include an occupied room plus a history watermark that does not cover all same-tick guest use; assert the whole eligible-room denominator is unavailable rather than reporting only the countable occupied subset.
- [ ] **Step 2: Run the reconstruction tests and confirm they fail before implementation.** Run `python manage.py test world.test_management_commands.AggregateHousekeepingCohortsCommandTests.test_reconstructs_eligible_rooms_from_covered_history --parallel 4`. Expected before implementation: the command returns no reconstructed cohort or the test helper is absent.
- [ ] **Step 3: Implement historical reconstruction.** Accept only generation events at `simulation_time % 86400 == 21600`. Require `history_contract_version == 1`, coverage from at or before `LIVE_START`, coverage through at or after generation time, and a non-null through-sequence covering all same-time guest initialization/arrival rows that the source generator requires. Derive each guest's room at the boundary from the latest same-run `INITIALIZED` or `ARRIVED` history event ordered by `(simulation_time, sequence)`; `DEPARTED` records origin and does not itself change persisted location. Mirror `_ensure_housekeeping_work`: occupied guest rooms qualify; otherwise a guest-room use qualifies only if its `(time, sequence)` is strictly after the latest successful room-clean completion. Refuse to emit any eligible-room denominator if history cannot prove the complete cohort boundary, even if occupied rooms alone appear countable.
- [ ] **Step 4: Prove cohort reachability and non-invention.** Test a real persisted generation-due event plus matching task rows yields a cohort; test an otherwise identical Run with an exact-06:00 exclusive observation cap and no generation-due event yields none. Test non-06:00 due-like events are ignored and retry/idempotent duplicate task rows cannot inflate the count.

### Task 3: Reconcile task generation, replacements, overdue state, and completion outcomes

**Files:**
- Modify: `world/management/commands/aggregate_housekeeping_cohorts.py`
- Test: `world/test_management_commands.py`

**Interfaces:**
- Consumes: each reconstructed cohort from Task 2 and same-Run cleaning tasks/events at that generation boundary.
- Produces: expected-vs-generated counts, aggregate task-state counts, overdue count, exact old-to-new replacement-link count, and completion/latency summaries. Integrity mismatches make the affected cohort unavailable and the overall command nonzero.

- [ ] **Step 1: Add positive and negative reconciliation tests.** Cover exactly one generated guest-room-cleaning task per eligible room; a valid persisted generation event with zero eligible rooms, zero tasks, integrity `valid`, `completion_fraction=null`, `completion_fraction_reason="no_obligations"`, and null `integrity_reason`; positive-denominator fraction calculation; and an incomplete/malformed zero-task cohort with `completion_fraction=null`, `completion_fraction_reason="integrity_unavailable"`, and a specific non-null stable `integrity_reason`. Also cover an ineligible or missing/duplicate task; a same-time generation task with the wrong room/Run/template; a missed event with valid old/new codes; dangling, duplicate, wrong-room, wrong-Run, or wrong-boundary replacement references; a completed task with matching event/time; and mismatches for status, missing time, wrong event time, or duplicate completion events. Assert no output contains NaN and the valid zero-obligation case does not set a command failure.
- [ ] **Step 2: Run the reconciliation tests and confirm failures are for absent validation.** Run `python manage.py test world.test_management_commands.AggregateHousekeepingCohortsCommandTests --parallel 4`. Expected before implementation: the command does not yet report the asserted aggregate or reject malformed evidence.
- [ ] **Step 3: Implement exact same-Run reconciliation.** Match availability evidence to tasks using same-Run event payload task ID and task code, and require task template `guest_room_cleaning`, target room in that Run, and `available_at == generation_at`. Match `housekeeping_clean_missed` using payload `task_id` and `replacement_task_id`; require both tasks are same-Run cleaning tasks for the same target, old task is `EXPIRED`, and replacement task is available at the missed event's generation time. Count replacements on the new cohort, not as completed work in either cohort. For each completed task require status `COMPLETE`, non-null `completed_at`, and exactly one matching same-Run `staff_task_completed` event for the task at that exact time.
- [ ] **Step 4: Implement overdue and summary calculations.** Mirror the current priority boundary: overdue at generation if no earlier completed clean exists for that room, or latest successful cleaning `completed_at < generation_at - 86400`; equality is not overdue. Include nonterminal, failed, expired, and incomplete tasks in status denominators. For a reconciled cohort with `eligible_room_count > 0`, set `completion_fraction = completed_count / eligible_room_count`, `completion_fraction_reason = null`, and `integrity_reason = null`. For a reconciled cohort with zero eligible rooms and zero generated tasks, set `completion_fraction = null`, `completion_fraction_reason = "no_obligations"`, zero completion-latency count, `integrity = "valid"`, and `integrity_reason = null`. For an unavailable cohort, set `completion_fraction = null`, `completion_fraction_reason = "integrity_unavailable"`, `integrity = "unavailable"`, a specific stable `integrity_reason`, and null `count`, `median`, and `p95` latency members so unreconciled completions disclose no numeric latency. These cases must not be collapsed. Never produce NaN or substitute zero/one for a zero denominator. For a valid cohort, latency is `completed_at - generation_at`, summarized deterministically with count, median, and p95 using the nearest-rank percentile convention over matched completed tasks. Keep first and second daily cohorts in separate output records.
- [ ] **Step 5: Test the strict overdue cutoff and cohort independence.** Test one completed clean just below, exactly at, and just above the 24-hour threshold; test a 48-hour horizon with first and second 06:00 generations and unresolved first-cohort tasks replaced at the second boundary. Assert the output retains two distinct denominators and does not mark second-cohort replacements as first-cohort completions.

### Task 4: Enforce aggregate-only output and document the complete acceptance boundary

**Files:**
- Modify: `world/management/commands/aggregate_housekeeping_cohorts.py`
- Test: `world/test_management_commands.py`
- Modify: `.agents/plans/06e-roster-first-capacity-study-jit.md`
- Modify: `.agents/roadmaps/version-two/roadmap.md`

**Interfaces:**
- Consumes: fully reconciled or explicitly unavailable cohort records from Tasks 1-3.
- Produces: an allowlisted aggregate document plus the parent plan and Stage 6 roadmap links to this child JIT.

- [ ] **Step 1: Add privacy and unsupported-measure tests.** Assert serialized output contains no person names/codes, room/task identifiers, actor lists, event payloads, decisions, or row-level arrays. Assert meals and reception are `not_included` in this slice, reception remains gated by its separate persisted Run setting/ADR implementation prerequisites, and on-duty idle is `unavailable` until complete interval instrumentation exists.
- [ ] **Step 2: Implement allowlisted serialization and unavailable measures.** Build output from explicit aggregate fields only; do not serialize model instances, payload dictionaries, querysets, IDs other than the Run ID, or free-form source text. Include per-measure state and concise stable reason codes. Do not write files or alter rows.
- [ ] **Step 3: Link the plan from its parent and roadmap.** Add a concise child-JIT link under the existing parent section `Profiler and evidence interface`; state this is the first bounded housekeeping aggregate only, does not complete the full meal/reception/profiler gate, and grants no arm authorization. Add one Stage 6 roadmap queue item linked to the child plan without changing the Stage 6 study decision or feature-map disposition.
- [ ] **Step 4: Run focused verification and inspect the diff.** Run `python manage.py test world.test_management_commands.AggregateHousekeepingCohortsCommandTests --parallel 4`, then the repository's normal Django test command with `--parallel 4` because the future implementation changes Django source. Run `git diff --check`. Verify links resolve and the new queue row is in Stage 6 order. No live Run, API, provider, model, database service, or shared port may be used.
- [ ] **Step 5: Obtain independent exact-head review and hand off.** Request a fresh read-only review of the exact final diff against this plan, parent JIT, current ADRs, and current source. Fix all actionable findings and repeat exact-head review. Keep the draft PR description accurate as the work changes; title/body-only edits skip test jobs in the current workflow. Own required hosted checks through green. Hand off the exact reviewed PR and evidence without merging or authorizing a study arm.

## Acceptance Criteria

- One explicit existing Run is selected and all reads are scoped to its primary key.
- The command is demonstrably read-only, has no API/provider/model side effects, and emits JSON to stdout only.
- Every reported eligible denominator comes from a persisted 06:00 generation cohort with complete required history coverage; absent, capped, or incomplete evidence is not inferred.
- Expected eligible rooms reconcile with same-run generated task rows; replacement events link exact same-room old/new tasks; completion status/time reconcile against exact completion events.
- A valid zero-obligation cohort is a successful cohort with zero eligible/generated/completed counts, `completion_fraction: null`, `completion_fraction_reason: "no_obligations"`, and `integrity_reason: null`; unavailable evidence uses `completion_fraction_reason: "integrity_unavailable"` plus a stable non-null `integrity_reason`. Positive denominators use a numeric fraction. No NaN or invented ratio is emitted.
- Completion latency is numeric only for a valid cohort; when integrity is unavailable its `count`, `median`, and `p95` are all `null`, including when malformed task rows claim completion.
- First and second 06:00 cohorts remain separately attributable over the parent's 48-hour Housekeeper horizon.
- Output is aggregate-only and excludes identity, room/task codes, actors, raw event/request/decision data, and row-level records.
- Meals and reception are explicitly out of scope for this slice; truthful on-duty idle is explicitly unavailable without full worker-state interval evidence.
- Focused and full Django suites pass with `--parallel 4`; diff/link validation and fresh exact-head independent review pass; hosted required checks are green on the published head.
- The parent JIT and roadmap route to this bounded child plan; no feature-map disposition, API contract, ADR-0037 text, Session 1 implementation JIT, or simulation behavior is changed by the plan.
- The PR is handed off as draft/green with accurate metadata and no merge or study-arm action.

## Explicit exclusions and dependencies

This slice must not be interpreted as a complete capacity-study extractor or profiler update. Meal and reception aggregates, configuration/provider/source pin capture, profiler integration, aggregate-only orchestration, and arm readiness remain governed by the parent JIT and their separate dependencies. The Stage 6 reception setting prerequisite remains separately planned; ADR-0037 is still Proposed until implementation meets its acceptance conditions. Do not infer reception capacity from roster count. No new product semantics are needed for the housekeeping cohort reader on this audited base; if an implementation question requires changing occupancy, clean, replacement, completion, or history-coverage meaning, stop and request a product decision instead of altering the source contract.
