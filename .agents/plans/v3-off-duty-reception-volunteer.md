# V3 Off-Duty Reception Volunteer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let an eligible receptionist explicitly volunteer for real queued check-in work while preserving scheduled service, independent personal choices, privacy, and historical Run behavior.

**Architecture:** Add a persisted `shift_duty` or `voluntary` commitment to each accepted check-in service. Definition-6 first-hotel Runs with ruleset `v3.declared_hotel.v4` enable off-duty and optional-break volunteering; definitions 3-5 keep their saved scheduled-only behavior. Scheduled services pause at shift end or break start and require a fresh explicit resume choice. Voluntary services may finish past a shift boundary while the receptionist remains present and able, but pause before departure or conflicting activity.

**Tech Stack:** Django, MySQL, versioned scenario manifests, Pydantic staff-work choices, Run-locked transitions, SQL-authoritative deadlines, SimPy reconstruction, owner-scoped Evidence, and existing test/PR gates.

**Execution Strategy:** `executing-plans` - service commitment, choice generation, worker boundaries, and durable recovery share the check-in transaction and must ship as one capability.

**Spec:** [ADR-0071](../../docs/decisions/0071-v3-scheduled-guest-arrival-and-check-in.md), [ADR-0030](../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), [ADR-0010](../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0075](../../docs/decisions/0075-v3-run-scoped-meal-durations-and-timed-eating.md), and [first-hotel invariants](../../docs/v3/first-hotel-invariants.md).

## Global Constraints

- Work exists only for a real, unexpired FIFO check-in request and a role-qualified receptionist physically present in the lobby.
- On-shift work is scheduled duty. Off-duty and optional-break work is explicitly voluntary, never inferred from role or schedule.
- A protected/non-interruptible break, travel, sleep, meal activity, or other conflicting activity makes a receptionist unavailable.
- Scheduled service pauses at shift end or break start and needs a fresh acceptance to resume.
- Voluntary accepted service can finish after shift end while its owner remains present and able; departure or conflicting activity pauses it durably.
- Preserve the guest's patience deadline, queue place, private request/decline decisions, room-assignment privacy, and owner-scoped communication evidence.
- Definition-3/4/5 and all historical Run behavior remains unchanged; new Runs use first-hotel definition 6 and ruleset v4.
- All transitions remain inside the existing Run-locked command boundary; SQL state is authoritative through worker replacement.

## Review Focus

- A voluntary service must remain owned through a shift boundary only when the receptionist stays present and able; a real voluntary break or conflicting activity must pause it.
- Scheduled duty must not silently become voluntary or continue through shift end; resumption needs a new explicit choice.
- Off-duty or break choices must preserve relevant personal pressure alternatives in the same owner-scoped decision.
- A receptionist's accept/decline and room reservation must not leak into guest knowledge; the guest learns a room only after completed communication.
- Old definition-3/4/5 Runs must keep their prior eligibility, service boundaries, and saved queue/deadline behavior after migration.
- Replacement workers must restore the persisted commitment and original absolute due time without duplicating service events or room assignment.
- FIFO, patience, another receptionist's eligibility after decline/pause, and same-time completion ordering must remain deterministic.

---

### Task 1: Version new receptionist volunteering without changing prior Runs

**Files:** `world/scenarios/catalog.py`, `world/scenarios/manifest.py`, `world/v3/persistence.py`, `world/v3/choices.py`, `world/v3/meal_schedule.py`, `world/v3/checkin.py`, `world/scenarios/tests/test_scenario_manifest.py`, `world/scenarios/tests/test_scenario_catalog.py`, `world/v3/tests.py`, `world/runs/tests/test_run_configuration_api.py`.

**Interfaces:** Add `run_supports_off_duty_reception_volunteer(run) -> bool`, enabled only for first-hotel definition 6 with ruleset `v3.declared_hotel.v4`. New first-hotel Runs pin definition 6/ruleset v4. Existing helper behavior for definitions 3-5 and rulesets v1-v3 stays stable. Definition-5 meal-window mechanics continue under definition 6.

- [x] Write tests for definition 6/ruleset v4 enablement, definition 5/ruleset v3 disablement, non-first-hotel and historical negatives, and preserved meal-window/cook-volunteer support.
- [x] Run the focused tests and confirm the new-version assertions fail before implementation.
- [x] Advance the catalog/default identity and only the relevant version gates; keep explicit definition 3/4/5 setup available for historical coverage.
- [x] Run scenario manifest, catalog, run-configuration, and focused v3 tests.

### Task 2: Persist commitment and enforce the service lifecycle

**Files:** `world/models.py`, new migration after 0110, `world/v3/checkin.py`, `world/v3/persistence.py`, `world/v3/worker.py`, `world/v3/tests.py`.

**Interfaces:** Add a typed `V3GuestCheckIn.ServiceCommitment` field with `SHIFT_DUTY` and `VOLUNTARY`; existing rows default to `SHIFT_DUTY`. `accept_checkin(..., commitment=...)` stores the validated commitment. Service completion uses commitment-specific boundary rules; pause retains commitment for an explicit resume decision, and resumption records the new selected commitment.

- [x] Write failure-first tests for migration/backfill, scheduled shift-end pause, explicit resume, voluntary completion after shift end, voluntary pause on departure/conflict, and exact service completion at a shift boundary.
- [x] Verify each new behavior test fails for its intended missing behavior before implementation, including the optional-break packet validation and migration backfill paths.
- [x] Add SQL field and migration with an explicit scheduled-duty default for existing rows.
- [x] Revalidate commitment, presence, schedule, and current service status under the Run lock for accept, resume, settle, and pause.
- [x] Preserve one original service deadline during ordinary recovery; a new accepted resume uses saved remaining seconds.
- [x] Run focused check-in lifecycle and migration tests.

### Task 3: Offer explicit voluntary service with personal alternatives

**Files:** `world/v3/checkin.py`, `world/v3/choices.py`, `world/v3/worker.py`, `world/v3/tests.py`, `world/v3/test_staff_meals.py` if shared typed behavior requires it.

**Interfaces:** `receptionist_is_present` remains the scheduled eligibility predicate. Add a version-aware availability/commitment resolver for receptionist work. Definition-6 qualified receptionists at the lobby can receive real check-in work as `SHIFT_DUTY` while on shift or `VOLUNTARY` off shift/during optional break, subject to no conflicting activity. Packets carry correct commitment and retain applicable personal pressure choices. Apply-choice revalidates the frozen commitment and task state.

- [x] Write tests for off-duty acceptance, no real demand, per-request decline persistence, and personal alternatives in the same packet.
- [x] Add coverage for optional-break volunteering and voluntary departure pause; the current schedule catalog has only optional `BREAK_AVAILABLE`, so protected breaks remain ineligible by commitment classification.
- [x] Add coverage for wrong location and travel/sleep conflict; the schedule and activity predicates also reject unavailable meal activity.
- [x] Verify negative tests fail for the reason named before implementation.
- [x] Implement person-scoped volunteer options using existing typed staff-work vocabulary and the current FIFO task selection.
- [x] Preserve the existing independent personal-choice and guest privacy paths.
- [x] Run focused choice, eligibility, privacy, and receptionist worker tests.

### Task 4: Reconcile worker boundaries and recovery

**Files:** `world/v3/worker.py`, `world/v3/persistence.py`, `world/v3/choices.py`, `world/v3/checkin.py`, `world/v3/tests.py`.

**Interfaces:** Worker scheduling uses the next shift/break boundary for scheduled service, but does not interrupt a voluntary service solely for shift end. Every voluntary service still schedules departure/conflicting-activity checks and its persisted service deadline. If no receptionist is eligible, queued requests wake at the next relevant shift start or break end.

- [x] Write tests for active voluntary service across shift end and scheduled shift/break pause and resume.
- [x] Add a voluntary departure pause test that verifies saved remaining service time.
- [x] Add tests for departure/conflict, worker replacement mid-service, queued FIFO reassignment and patience expiry.
- [x] Run tests before implementation and confirm the old worker/boundary logic fails the intended cases.
- [x] Update next-boundary scheduling and snapshot reconstruction based on persisted commitment.
- [x] Verify no same-time loop, repeated choice, duplicate completion, lost room reservation, or stale owner is possible through queue, patience, boundary, privacy and replacement-worker tests.
- [x] Confirm the live scheduled shift-end pause and fresh explicit resume path. Run 24 (`provider=system_one`, seed 2026122703) started at 17:26. A 17:56 check-in was accepted by receptionist-001 as `shift_duty`, paused at the 18:00 day-shift end with 60 seconds remaining, resumed by receptionist-002 after a fresh `shift_duty` choice, and completed at 18:01. This bounded Run does not establish full-day scheduled/volunteer behavior or off-duty receptionist acceptance.
- [ ] Run representative full-day scheduled and volunteer cases, including an off-duty receptionist accepting real queued check-in demand.

Run 21 is a bounded live sample with `provider=system_one`, from 17:30 through next-day 07:53:07. It exercised two scheduled check-ins at 18:00 and 18:15, both accepted by receptionist-002 as `shift_duty` and completed at 18:05 and 18:20. Run 23 (`provider=system_one`, seed 2026122702) started at 18:26; its 18:56 request was accepted by swing-shift receptionist-002 and completed at 19:01, within that schedule's 20:00 end. Run 24 (`provider=system_one`, seed 2026122703) proves the day-shift boundary: receptionist-001 accepted a 17:56 check-in, paused at 18:00 with 60 seconds remaining, then receptionist-002 explicitly resumed it and completed at 18:01. Runs 23 and 24 are bounded, not full-day evidence. Off-duty receptionist acceptance and representative full-day scheduled/volunteer cases remain open.

### Task 5: Promote contracts and verify integrated behavior

**Files:** `docs/decisions/0071-v3-scheduled-guest-arrival-and-check-in.md`, `docs/decisions/README.md`, `docs/v3/first-hotel-invariants.md`, `.agents/design-principles.md` if materially changed, `.agents/roadmaps/version-three/roadmap.md`, this plan.

- [x] Amend ADR-0071 with the accepted voluntary-off-duty and optional-break semantics, durable recovery, privacy, FIFO/patience and version compatibility.
- [x] Update definition/ruleset references and stage-6 scope; do not claim unmeasured staffing or arrival quality.
- [x] Review all changed behavior against ADR-0010, ADR-0030, ADR-0071, ADR-0075 and v3 invariants; no design-principle change was needed.
- [x] Mutation-prove the off-duty negative/temporal tests and restore production behavior before the final run.
- [ ] Run migrations, focused tests, complete Django/Tools/frontend gates, and a bounded scripted live Run with service held across a boundary and verified durable pause/resume.
- [ ] Obtain fresh independent review of the exact final diff, fix findings and repeat review, publish the PR, and merge only after required exact-head hosted checks pass.

**Stop conditions:** Stop if optional break availability cannot be represented truthfully by the current schedule catalog, if an existing activity cannot be safely interrupted without overlap or lost state, if room/decision privacy cannot be preserved, or if a historical definition cannot keep its saved behavior.
