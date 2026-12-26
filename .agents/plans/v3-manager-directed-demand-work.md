# V3 Manager-Directed Demand Work Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the first-hotel manager or deputy offer a specific existing demand-backed task to a qualified staff member, then let that worker personally accept or decline it with durable, replayable consequences.

**Architecture:** Keep v3 work lifecycles in their existing domain models and add one Run-scoped offer record that points to an existing task by typed domain kind and stable task identity. The manager's frozen choice names the specific work and recipient; a successful offer is immediately delivered, and the recipient gets an independent choice with the communicated task facts. If the recipient already has a due personal choice, resolve that choice first and keep the offer pending. Acceptance revalidates the task, recipient role and duty commitment, and the owning domain's physical and travel rules before calling the existing task acceptance path. Only first-hotel definition 8 with `v3.declared_hotel.v6` enables this behavior; older Runs retain their recorded behavior.

**Tech Stack:** Django, MySQL constraints and migrations, Pydantic decision packets, v3 frozen choices and Run-locked mutations, existing cook, reception and housekeeping lifecycles, event history, and deterministic Django tests.

**Execution Strategy:** `executing-plans` - the shared offer lifecycle crosses manager choice, recipient choice, three existing task domains, ruleset identity, and recovery under one Run lock.

**Spec:** [Staff duties and tasks](../specs/staff-duties-and-tasks.md), [Hotel staff roles and communications](../specs/hotel-staff-roles-and-communications.md), [ADR-0010](../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0030](../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), and [ADR-0070](../../docs/decisions/0070-v3-decision-scoped-supervisor-context.md).

## Global Constraints

- Offer only existing, live demand-backed work: a seated meal order, a waiting or paused guest check-in, or a due room-cleaning obligation.
- Only manager and deputy jobs may initiate offers; each offer names one specific task, one staff recipient, and the communicated need. Their ordinary decision availability remains subject to the existing person-decision lifecycle.
- Offers do not assign ownership; acceptance is a recipient decision and ownership changes only after current eligibility and domain prerequisites are revalidated.
- Scheduled shift work remains `shift_duty`; off-shift help remains `voluntary` and never counts as scheduled coverage. Break availability is not scheduled duty.
- Preserve due personal choices ahead of offer responses; a decline remains durable for that recipient and task while leaving valid work available to others.
- The manager may see outstanding task facts, waiting guest facts, and staff identity/job. No manager or recipient packet may expose unrelated staff needs, health, live location, activity, private beliefs, or observations.
- Contact is modeled as immediately delivered within the Run. Do not add phone, radio, conversation, queue, or delivery-failure mechanics.
- Definition 8 carries forward definition 7's hydration, scheduled check-ins, meal windows, cook/reception volunteering, and unanswered-knock housekeeping behavior; older Runs keep their recorded scenario definition and bootstrap ruleset behavior.

## Review Focus

- A manager offer is stale if another worker completed, claimed, or invalidated its task before acceptance; prove no work is duplicated and the response records unavailability.
- An offer recipient is no longer eligible when schedule, physical location, activity, access, demand, or travel feasibility changes; prove acceptance is rejected or marked stale without partial task effects.
- Two managers or workers act on the same task at one simulation boundary; prove the Run lock yields one task owner and one durable winner.
- A recipient declines while another qualified worker remains; prove the task remains offerable and the first recipient is not re-prompted for that task.
- Offer and response recovery after worker replacement must preserve delivery, decision ownership, event links, and task deadlines without duplicate events or work.

---

### Task 1: Close live-acceptance evidence gates and record the supervisor-offer decision

**Files:** Modify `.agents/plans/v3-off-duty-cook-voluntary-help.md`, `.agents/roadmaps/version-three/roadmap.md`, `.agents/specs/staff-duties-and-tasks.md`, `.agents/specs/hotel-staff-roles-and-communications.md`, `docs/decisions/0070-v3-decision-scoped-supervisor-context.md`, and `docs/decisions/README.md`; create the next sequential ADR.

**Interfaces:** Define the accepted authority and privacy boundary: managers and deputies may immediately offer any eligible staff member one existing demand-backed task; offer context communicates only the specific task facts needed to decide; the recipient response remains personal; historical definitions 1-7 do not gain the new workflow. Record Run 39 and Run 40 as scheduled-duty-only observations and remove live provider acceptance as a release gate while retaining deterministic and recovery proof.

- [x] Verify existing deterministic cook volunteer, receptionist volunteer, and offer-response tests cover the prior live-only gates; name the existing tests and limits in the updated roadmap.
- [x] Add the accepted ADR and index entry for all-staff manager/deputy offers, immediate delivery, offer/response causality, task non-ownership until acceptance, and private-state boundaries.
- [x] Update the staff-work design/spec with bounded existing task kinds, duplicate handling, simultaneous response behavior, and current manager/deputy availability.
- [x] Update Stage 6 evidence notes: Runs 39 and 40 observed no live off-duty cook acceptance; deterministic and recovery coverage is the acceptance evidence.
- [x] Review plan and ADR text against ADR-0010, ADR-0030, ADR-0070, the v2 invariants, and the user's accepted scope.

### Task 2: Persist versioned manager/deputy offers

**Files:** Modify `world/models.py`, `world/v3/persistence.py`, `world/scenarios/catalog.py`, `world/scenarios/manifest.py`; create a migration after the current leaf migration; update scenario manifest and v3 persistence tests.

**Interfaces:** Add a Run-scoped v3 offer model with one initiator, one recipient, one typed existing task identity, communicated task facts, creation time, pending/accepted/declined/unavailable state, and causal manager/recipient choice links. Contact and delivery are immediate in this slice, so no offer expiry mechanic is introduced. Enforce one offer per task/recipient and one accepted owner through the owning task's existing constraints. Persist definition 8 and ruleset v6 for new first-hotel Runs; seed a deputy manager with the canonical deputy job and schedule, reporting to the hotel manager. Extend every definition-7 support predicate to the matching definition-8/v6 identity where v8 retains that behavior.

- [x] Write failing tests for v7/v5 historical behavior, v8/v6 offer support, definition-8 inheritance for each definition-7 feature, seeded deputy identity/supervisor/schedule, and SQL offer uniqueness/status invariants.
- [x] Verify those tests fail on the missing v3 support.
- [x] Add the model, migration, definition-8 preset, v6 bootstrap, and explicit manifest helper without broadening earlier definitions.
- [x] Run the focused migration, manifest, and seed tests.

### Task 3: Freeze specific manager offer choices and private recipient responses

**Files:** Modify `world/codex.py`, `world/v3/choices.py`, `world/v3/projections.py`, and `world/v3/tests.py` or `world/v3/test_staff_work_offers.py`.

**Interfaces:** `freeze_manager_work_choice(run_id, manager_id)` creates typed offers only for a current supported demand and one role-qualified staff target; its packet contains staff identity/job and operational task facts but no coworker private state. `freeze_staff_work_offer_response(run_id, offer_id)` creates an accept/decline choice for only the named recipient, includes the sender and task facts actually communicated, and leaves any already-due personal choice first in the decision sequence. Duplicate offers or repeated declines for a task/recipient are not generated.

- [x] Write packet tests for manager and deputy offer eligibility, current real work only, task-specific communicated need, qualified staff contact, off-duty and break recipient choice, due personal-choice precedence, and privacy exclusions.
- [x] Prove the manager-choice test fails when manager choice generation is disabled.
- [x] Implement typed packet options and frozen choices, including bounded task and target selection and deterministic option ordering.
- [x] Run focused choice, contract, and privacy tests.

### Task 4: Apply offers and responses atomically with domain revalidation and recovery

**Files:** Modify `world/v3/choices.py`, `world/v3/worker.py`, `world/v3/events.py`, and v3 staff work tests.

**Interfaces:** A manager's selected offer creates one immediately delivered pending offer and causal event. A recipient's accepted offer revalidates the actual order/check-in/room obligation, job, duty commitment, personal decline state, activity and physical/travel requirements under the Run lock, then calls the existing cook, receptionist, or housekeeper acceptance path. A decline records a causal response and durable per-task/recipient unavailability without claiming or cancelling work. Stale or competing responses complete as unavailable without partial task changes.

- [x] Write behavior tests for scheduled-duty and voluntary commitment, all three supported task kinds, stale meal demand, an already-preparing cook, durable decline, and competing responses.
- [x] Prove the active-cook test fails when a second offer is generated for a cook already preparing another meal.
- [x] Implement Run-locked create/respond flows, causal event links, domain dispatch, and one-owner conflict behavior.
- [x] Add a worker-replacement test proving a frozen response resumes from persisted offer and choice rows and records one causal response.
- [x] Run focused worker, task lifecycle, event, and recovery tests.

### Task 5: Close the roadmap slice and verify the exact change

**Files:** Update the Stage 6 row and successor sequence in `.agents/roadmaps/version-three/roadmap.md`, the completed implementation plan, ADR index, and any affected staff-work spec.

- [x] Run focused tests and the repository gate; verify migrations are current and a new v8/v6 Run starts.
- [x] Review the implementation against all relevant ADRs and v2 invariants; correct any contract mismatch.
- [x] Obtain fresh independent read-only review of the exact final diff and address the active-cook finding.
- [x] Publish a PR into `main`, verify all four required hosted contexts on the exact head, and merge after independent review and checks pass.
- [x] Fast-forward the main checkout and refresh the roadmap from the merged state; broader handover and remaining staff routines stay future work pending a separate scope.

## Recovery and Stop Conditions

- Keep all offer and response state in the Run's SQL transaction. Do not rely on an in-memory worker queue to retain pending offers.
- A response applied after worker restart must reconstruct from persisted offer and choice rows and preserve original task identity and deadlines.
- If demand or eligibility changed, record one unavailable outcome and leave no owner, partially-started journey, consumption, or duplicate task outcome.
- Stop and revisit the plan if the current domain handlers cannot accept a task through their existing travel, shift, permission, or recovery rules without changing their semantics; do not add a second handler that bypasses those rules.
- Stop if making the deputy visible requires changing prior Run behavior; version the bootstrap instead.
