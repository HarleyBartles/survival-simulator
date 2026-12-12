# Stage 6d.2: Supervisor task offers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a supervisor offer an existing due staff task to one direct report, and let that person decide whether to accept it, without forcing work or exposing unrelated coworker state.

**Architecture:** Treat an offer as a temporary reservation on an already-generated task, not as task ownership or new work. Persist offer state on the task, record each offer and response as causal events, and use the existing typed task eligibility, Jev decision boundary, claim transaction, and SimPy activity lifecycle. The recipient sees only their offer; a supervisor sees only stable direct-report identity/job eligibility and due task facts needed to choose a recipient.

**Tech Stack:** Django, MySQL, React, SimPy, Pydantic codex, existing Jev adapter.

**Spec:** [Version-two roadmap, Stage 6d.2](../../../docs/v2/roadmap.md); [simulation invariants](../../../docs/v2/simulation-invariants.md); [feature map](../../../docs/v2/feature-map.md); [ADR-0010](../../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md); [ADR-0015](../../../docs/decisions/0015-explicit-staff-reporting-and-role-work.md).

**Execution Strategy:** `executing-plans` - offer state, typed options, frozen packets, atomic transitions, causal inspection and frontend display share one lifecycle and privacy boundary. Keep them in one inline sequence so no intermediate branch exposes a partially working ownership path; a subagent-driven split would add handoffs across tightly coupled state transitions.

## Global Constraints

- The engine creates feasible task opportunities from typed rules; Jev chooses among them.
- A task offer never changes its owner. Only the recipient's recorded acceptance may claim it.
- Supervisors can see only the stable identity/job eligibility of direct reports targeted by an offer choice, plus due task facts including the destination; no unrelated report, coworker live state or private knowledge.
- The recipient sees only their own offer and task facts needed to accept or decline it.
- An offered task is unavailable to other claimers until it is accepted, declined, or expires.
- Accepting work uses the existing task claim and activity path; it cannot bypass job, access, knowledge, reachability, or one-task ownership rules.
- Use the existing reliable department work-list delivery from ADR-0010. Do not add radios, phones, communication failures, ad hoc task creation without a typed trigger, or paused-task handover in this stage.
- Preserve SimPy logical time, stable same-time processing, frozen decision packets, causal events, run isolation, replay and bounded Jev request size.

## Review Focus

- **Roster privacy:** a supervisor offer packet contains only direct reports targeted by an offer choice, with stable identity/job only, never their location, activity, needs, health, or private knowledge. Packets without offer choices contain no direct-report roster.
- **Grounded offer identity:** each task offer and response identifies the destination in its typed option and Jev criteria, so otherwise-identical tasks remain distinguishable without recipient live state.
- **Offer versus ownership:** an offer does not claim work; only the target's acceptance changes task owner and starts work. Decline/expiry returns the task to the pool.
- **Single live offer:** an offered task cannot also be accepted by another eligible worker, and an expired/stale offer cannot be accepted later.
- **Wakeup without interruption:** a busy recipient is not interrupted; their offer is available at their next genuine decision if it remains valid.
- **Bounded growth:** manager/head-chef options are measured in the 100-person request sample and remain below the 75 KB Jev guard without arbitrary truncation.
- **Provider union handling:** each typed option kind has criteria generation for its own fields. Do not assume every option is an activity with a setting or intention.

---

### Task 1: Close the 6d.1 gate and align the operating doctrine

**Files:**
- Modify: `.agents/plans/version-two/06d1-feasible-jev-options-and-packet-scale.md`
- Modify: `docs/v2/roadmap.md`
- Modify: `docs/v2/feature-map.md`
- Modify: `docs/v2/simulation-invariants.md`
- Modify: `.agents/skills/simulation-modeling/SKILL.md`

- [x] Record the green exact-head review and PR #65 merge commit in the completed 6d.1 plan and roadmap.
- [x] Clarify the narrow, task-specific direct-report packet exception consistently in the invariant and simulation-modeling skill. Keep all live coworker-state exclusions.
- [x] Keep paused-task handover deferred until after cutover unless measured task loss blocks the calm-hotel gate. Defer new ad hoc task creation until a typed operational trigger exists, such as future meal demand; 6d.2 operates only on tasks already produced by typed work rules.

### Task 2: Add typed offers and durable offer state

**Files:**
- Modify: `world/codex.py`
- Modify: `world/models.py`
- Create: `world/migrations/0024_staff_task_offers.py`
- Test: `world/test_decision.py`
- Test: `world/test_staff_offers.py`

**Interfaces:**
- Add a typed `StaffDirectReportContext` containing only stable person ID, name and job code, plus a typed supervisor-offer option carrying task ID, direct-report person ID, task code/status, destination ID/name, reason and action.
- Add typed recipient accept/decline options carrying only the offer addressed to that person.
- Add an `OFFERED` task status plus nullable `offered_by`, `offered_to` and `offer_expires_at` fields. Enforce in the database that `OFFERED` tasks have no owner and complete offer fields, and that all non-offered statuses clear those fields. Validate same-run supervisor and target relationships in the application transaction.
- Add canonical offer-created, accepted, declined and expired event kinds in the codex.

- [x] Add enum-backed action/status/event values and typed option models; extend `DecisionPacket` validation so malformed offers, self-assignments, invalid jobs and actions for the wrong status are rejected.
- [x] Add model fields and constraints, generate a real forward migration, and confirm the migration applies on MySQL. Do not edit migration history or add a hand-written schema version.
- [x] Add decision-model tests for option serialization/validation and model/service tests for status/field consistency. Test each invalid transition by asserting its actual rejection.

### Task 3: Generate person-centred supervisor and recipient options

**Files:**
- Modify: `world/rules.py`
- Modify: `world/services.py`
- Test: `world/test_rules.py`
- Test: `world/test_staff_offers.py`
- Test: `world/test_api.py`

**Interfaces:**
- Extend the option builder with `direct_reports` containing only stable `id`, `name`, and `job_code` fields for reports needed to form due offers. The frozen packet contains only reports targeted by at least one offer choice.
- Offer candidates are pairs of one available typed task and one direct report whose job matches the task definition. A due task can be offered by its direct supervisor; no role-specific script is added.
- Include the task destination in offer and recipient-response choices so Jev can distinguish multiple due tasks at different rooms.
- Recipient option generation includes only the pending offer whose `offered_to` is the decision owner. An offer to a busy person stays persisted until their next genuine decision and does not interrupt their current activity.

- [x] Generate supervisor offers only when a real available task and at least one eligible direct report exist; keep personal needs/options in the same packet.
- [x] Keep only offer-target reports in the frozen packet and identify each offered task's destination in its option.
- [x] Generate accept/decline only for the target's current pending offer. Suppress the task from all ordinary task claimers while offered.
- [x] Test a supervisor with no tasks, an ineligible direct report, a non-supervisor, a recipient with no offer and a busy recipient. Assert no live coworker state enters any packet.

### Task 4: Apply offer transitions atomically and schedule expiry

**Files:**
- Modify: `world/rules.py`
- Modify: `world/services.py`
- Modify: `world/engine.py`
- Test: `world/test_staff_offers.py`
- Test: `world/test_engine.py`
- Test: `world/test_api.py`

**Interfaces:**
- A newly available work item reaches eligible workers and their eligible direct supervisors through the reliable work list. Its availability event queues only those recipients in the same frozen boundary; busy people wait for their next genuine decision.
- Offer creation records the supervisor decision and causal offer event, reserves the task, and queues the target for a decision when they are idle.
- Acceptance validates the frozen task/offer revision, target, direct supervisor, role, task scope, owner limit and reachability before one transaction records acceptance, claims the task and starts the existing timed work activity.
- Decline and expiry clear the reservation and restore `AVAILABLE` (or `EXPIRED` when the task's own deadline has passed). Use the existing typed review interval bounded by `task.expires_at`; no arbitrary wall-clock timeout.
- When a decline or expiry returns a task to the pool, emit a scoped availability event for only the eligible workers who are not in cooldown. Link it to the decline/expiry outcome and preserve the original offer decision on expiry-created cooldown rows.

- [x] Implement offer, accept, decline and expiry transitions under the existing run/task row locks. Record each result with its decision and causal offer event; make retries idempotent.
- [x] Add offer-expiry time to the deterministic due-work schedule. At equal times, expire before exposing ordinary claim options; the old target cannot accept after expiry.
- [x] Prove a supervisor cannot offer another supervisor's task, an ineligible job cannot accept, and two same-boundary claimant/offer decisions cannot both obtain one task. A losing frozen choice records a causal conflict and does not roll back the winning outcome or fail the boundary; stale/duplicate responses leave one valid outcome.
- [x] Prove an offer received during an activity neither interrupts that activity nor forces a decision; the offer is presented at the next activity completion boundary if it has not expired.
- [x] Prove scheduled housekeeping availability wakes only the eligible worker and direct supervisor together, while unrelated supervisors and busy people are not added to the decision boundary.
- [x] Prove workers awakened after decline or expiry receive a causal link to a scoped task-availability event, while the private offer remains limited to its participants.

### Task 5: Make offers visible in run inspection

**Files:**
- Modify: `world/services.py`
- Modify: `frontend/src/App.jsx`
- Modify: `frontend/src/index.css`
- Test: `world/test_api.py`
- Test: `world/test_staff_offers.py`

- [x] Include active offer status, giver, recipient, expiry and task in the operator run-detail projection without changing Jev packet privacy.
- [x] Show the pending offer in the target person's inspection and the causal create/accept/decline/expiry event sequence. Keep existing map/activity display unchanged.
- [x] Verify API projections do not reveal unrelated coworker needs, location, health, activity or private knowledge.

### Task 6: Validate packet scale and live task choice

**Files:**
- Modify: `.agents/plans/version-two/06d2-supervisor-task-offers.md`
- Modify: `docs/v2/feature-map.md`
- Modify: `docs/v2/roadmap.md`

- [x] Add falsifiable engine/API coverage for no-task suppression, eligible supervisor offer, wrong-recipient suppression, acceptance, decline, expiration, simultaneous task conflict, idempotency, privacy and non-interruption. Add provider coverage for distinct room destinations in generated offer and recipient-response criteria; the live Jev run exposed and fixed an activity-only `setting` assumption for the typed option union.
- [x] Build a manager packet for all scheduled housekeeping rooms in a seeded 100-person scenario; route it through the exact Jev serializer with a fake transport, verify each room has distinct criteria, and assert the request stays within the named provider guard. This verifies packet construction and size, not live room selection.
- [x] Prove scheduled housekeeping availability queues only the housekeeper and manager together; verify no-task manager packets contain no roster, mixed task packets include only eligible offer targets, and Jev criteria distinguish room destinations.
- [x] Run focused tests after the final documentation and implementation changes: `.venv/Scripts/python.exe manage.py test world.test_decision world.test_rules world.test_staff_offers world.test_engine world.test_api --keepdb` (121 tests passed).
- [x] Inspect `showmigrations --plan`, apply `migrate`, restart Django through development autoreload and verify `/api/health/` reports `schema: current`. Clear the two disposable prior runs using `clear_simulation_runs --yes` under the user's standing authorization and create a fresh run.
- [x] Run frontend lint/build and `git diff --check`; lint retains the existing `App.jsx:367` effect warning.
- [x] Run a bounded current-v2 100-person real-Jev scenario from 18:00 through the due kitchen-preparation offer. Run 129, seed 61402, applied 92 choices over two same-time 18:00 boundaries. Jev selected one Head Chef offer to Cook Lawrence Johnson, who accepted; three same-boundary cook claims were recorded as conflicts. Offer-created event #4954 links to task-availability event #4869 and decision 1940; acceptance #4959 links to offer #4954 and decision 1945. The task entered its existing timed activity as claimed work. Reconstructed outbound requests from frozen packets and saved provider questions/criteria using the provider's exact JSON serializer: maximum 43,545 bytes with 7 options across 92 saved Jev requests. The first resolve attempt found the provider-parser bug before transport on the task-offer packet, after 87 answers had been persisted; after the parser fix, retry reused those saved answers and recovered the stale claim after its two-minute lease. This was a same-process retry, not a process-restart test, and it did not exercise the provider-response-before-persist uncertainty. This is one seed, short horizon and one offer, not a population-behavior claim.
- [x] Repeat migration check, frontend lint/build and `git diff --check` after final documentation changes; migration check and diff check are clean, frontend build passes and lint retains the existing `App.jsx:367` effect warning.
- [x] Obtain fresh exact-head subagent code and plan reviews, resolve causal-release and migration line-ending findings, merge PR #66 into `codex/version-2-simpy` after green review, then fast-forward the v2 integration checkout to `f53cae2`.

## Explicitly deferred

- Creating an ad hoc task without a declared need or causal trigger. Introduce such work with Stage 7 meal/reception demand or a later scenario rule.
- Handover of a paused, partly completed task. Keep it after cutover unless measured task loss blocks the calm-hotel gate; preserve remaining work and historical activity/person ownership without restarting, rewriting or stealing active work.
- Radios, phones, unreliable communication, shift rotation, staff meal breaks, service queues, room service, generalized economy, outbreak behavior, and an arbitrary option cap.
