# Stage 6b.1: Shared work opportunities and kitchen duty

Status: complete, merged in PR #60 at `407ece63ad0f133557828b044fd3dd03b5f36595`.

Implementation base: v2 merge `07d7bf02bce326ba56d09dcb85f3902ca88199d6` (PR #59).

Visual verification limit: the browser was not inspected at small and 100-person populations. API projections and frontend lint/build were verified; the merge does not claim browser-level verification.

Roadmap: [Version-two roadmap](../../../docs/v2/roadmap.md), Stage 6b.1

Feature map: [V2 simulation feature map](../../../docs/v2/feature-map.md), staff duties and work lifecycle

Governing constraints: [V2 simulation invariants](../../../docs/v2/simulation-invariants.md), especially 1-3, 6-10 and 13-16
Accepted decisions: [ADR-0010](../../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md) and [ADR-0015](../../../docs/decisions/0015-explicit-staff-reporting-and-role-work.md)

## Goal

Add one reusable, typed staff-work path that can be reused by different roles. A due work task is one candidate in the staff member's existing person-centred Jev decision alongside any currently justified personal-pressure opportunities. Accepting the task records ownership. SimPy advances the timed work and records completion with its causal decision. Preserve ownership and remaining work if the engine supplies an interruption, but this slice does not add a live interruption trigger or invent a failure condition. Prove the path with a recurring timed kitchen-preparation duty before adding the multi-person housekeeping interaction in Stage 6b.2.

This is a bounded work-mechanics slice, not a general job scripting framework. It must not force work, expose coworkers' private state, introduce generic task options without an available task, or duplicate the activity clock.

## JIT baseline and findings

At `07d7bf0`, the current code has a typed staff roster and direct-supervisor links, but no task definition or task-instance model. `world/codex.py` defines typed pressures, intentions, activity definitions, and the 11 staff jobs. `world/rules.py::build_options` creates only pressure-backed activity options from known, reachable, role-accessible locations. `DecisionOption` requires both an activity and a pressure-backed intention, so it cannot yet represent accepting a duty without inventing a need or a fake activity.

`world/models.py::Activity` is the persisted per-person timed process, with queued/running/waiting/completed/interrupted/failed states, location route, remaining duration and causal decision. `world/engine.py::advance_to_next_boundary` rebuilds a SimPy environment from serialized state; it uses SimPy processes/timeouts/resources to advance activities, then returns serializable state/events. `world/services.py::_apply_boundary` applies the frozen Choice and creates an activity, while `advance_run` persists engine outcomes and opens decisions only for affected people. There is no current staff work queue, task owner, rejection/defer state, or meal output.

The engine is deliberately the only mechanics authority. Keep SimPy's `Environment`, `Process`, `Timeout` and resource semantics behind the existing deterministic serializable boundary. SimPy documents its event ordering and process/resource lifecycle; a SimPy process is runtime machinery, not durable task state. References: [SimPy basics](https://simpy.readthedocs.io/en/stable/topical_guides/simpy_basics.html), [SimPy environments](https://simpy.readthedocs.io/en/stable/topical_guides/environments.html), [SimPy shared resources](https://simpy.readthedocs.io/en/stable/topical_guides/resources.html).

## Decisions for this slice

- Add one canonical typed work-template definition for recurring meal preparation. It declares stable code, eligible job codes, work location, recurrence/time, work duration, and a typed completion result. Scenario code refers to the catalog; it does not separately restate the same role, location, duration or event strings.
- Persist each generated occurrence as a run-scoped task instance with a typed status, due time, target location, optional owner and source/causal identity. Definition is catalog/configuration; occurrence, availability, ownership and outcome are run state. Task identity and occurrence ordering must be deterministic from the run and schedule, not UUIDs or dictionary iteration.
- Database uniqueness/check constraints enforce one active owner and valid owner/status combinations. The application checks that the task, target and choosing person belong to the same run and hotel because those cross-table relationships are not expressible as a simple row constraint.
- Model task choice as a typed alternative in the frozen decision contract. An activity choice continues to require its current intention/activity pair. A task choice refers only to a task instance that is due, available, job-eligible and feasible for that person. It must not smuggle in a synthetic pressure/intention. Jev still chooses only among engine-generated option IDs.
- A person who owns paused work may not accept another task. Suppress that option when building the packet, and treat any stale acceptance as a claim conflict before writing the owner field so the one-task-per-person constraint cannot surface as a database error.
- Acceptance atomically claims one task for one staff member, links the frozen decision, and starts its physical work through the shared timed activity lifecycle. An interruption supplied by the engine pauses task work and preserves ownership, as required by ADR-0010. The owner receives feasible `resume` and `release` choices alongside any eligible personal-pressure choices. Choosing a personal activity leaves the task paused until that activity completes; ownership remains, and no other task can be claimed in the meantime. If there is no personal activity to choose, a typed defer choice schedules the task's declared next review. This slice has no modeled terminal failure condition; the failed status/event is not emitted until a concrete rule can produce one. Successful completion releases ownership. For this stage a task is indivisible and only one person may own it; collaboration and handover remain future work.
- A declined task remains available to another eligible worker and must not cause an immediate repeated prompt to the same person while nothing relevant changed. Persist a per-person deferral/review time or equivalent typed response state. Re-offer only on the task's next declared review/occurrence or a meaningful task change; do not create a generic `wait` option or poll the employee.
- Releasing a paused task makes it available to eligible workers and records those recipients on the causal release event before freezing their new choices. The event links to the preceding availability event, and each newly offered coworker's decision references the release event in its causal event sequence.
- Completing the task records a typed kitchen-preparation work outcome and its causal chain. This is evidence that the duty work completed; it does not assert that servings entered hotel inventory or became available to guests, and it does not create a hidden Jev decision. Pantry inventory, food spoilage, ingredient constraints and guest service/consumption belong to a later resource/service slice.
- The task may create a shared hotel opportunity visible only to staff whose own job is eligible. It does not reveal a roster, another worker's live state, or a private explanation. The direct supervisor relationship does not confer task ownership or force acceptance.
- Staff duty, needs and any perceived danger are concurrent reasons in one frozen decision when their options are eligible. Pressure thresholds remain as currently defined; a job does not become a new normalized pressure in this slice.
- No new dependency or new ADR is expected. ADR-0010 and ADR-0015 already choose shared task ownership, typed role templates, individual agency, and delayed physical communication. If implementation discovers that a durable task ownership rule must change, stop and update the ADR before silently encoding a conflicting contract.

## Scope

### Included

- Typed task/work catalog entry and validated decision-contract representation for task choices.
- Durable task occurrence, ownership, response/defer/review state, and causal references, with database ownership/status constraints and explicit same-run application checks.
- Deterministic generation of the recurring kitchen work occurrence from the simulation schedule, with no external Jev calls during bootstrap.
- Cook/head-chef eligibility as defined in the task template; test the intended eligible-role set explicitly. Do not infer eligibility from title text or reporting hierarchy.
- One decision per person and boundary can contain both need opportunities and a feasible task opportunity.
- Task acceptance, one-owner constraint, timed SimPy execution, completion and recovery without duplicate work or duplicate completion events; preserve pause/resume state when an interruption is supplied to the engine without adding a new interruption source.
- A small API/UI projection so task availability, owner, status, due time and latest outcome can be inspected alongside a person's current activity.
- Causal history links from generated occurrence to offered choice, accepted owner/activity and recorded outcome.
- Root guidance, simulation-modeling skill, feature map and roadmap updates.

### Excluded

- Housekeeping room rounds, door knocks, occupant consent/refusal/silence and staff-key semantics. These are Stage 6b.2 and have a separate JIT plan after 6b.1 review.
- Manager-created/ad hoc task generation, direct-report offers, task reassignment and handover (Stage 6d).
- Service queues, reception requests, room service, food inventory/servings, ingredients, object degradation and spoilage.
- Shift rotations, radios, telephones, communications failure, other job-specific task families, cross-person collaboration, task progress reports and child/family mechanics.
- Changing SimPy, time advancement strategy or storage architecture.

## Acceptance evidence

- A fixed seed and schedule produce the same task occurrence codes/times and task history; a different seed may vary unrelated personal bootstrap facts without perturbing the duty schedule.
- A task is absent from a guest packet, a non-eligible role's options, before its due time, after it has been claimed, and after completion. It appears for an eligible staff member only while available and feasible. An owned paused task is visible only to its owner through resume/release (and, when no personal alternative is available, defer) choices.
- If a person has a justified need option and eligible work, the frozen packet contains both and explains each eligibility reason. A low-pressure/no-need state does not gain invented rest or safety options. A task-only packet remains valid without fake intention metadata.
- Jev cannot select an option that was not frozen. Task ownership is unique even if choices are applied in the same boundary. Simultaneous staff cannot claim the same task; stable ordering determines the winner. A later frozen choice that loses the claim is recorded as a failed claim, does not roll back or corrupt the winner's task, and reopens only that person's decision with the no-longer-available task removed.
- A paused owner is not offered an accept action for another occurrence. If an older or corrupted packet nevertheless selects one, application records a claim conflict and leaves both task ownership records valid.
- Declining/defering does not immediately re-offer the same unchanged task to that same employee; a declared review/next occurrence makes it eligible again. Other eligible staff can still see it. Choosing a personal activity while a task is paused defers the task until that activity completes without releasing ownership or permitting another task claim.
- After interruption, the owner can explicitly resume or release the paused task; when a personal-pressure activity is also eligible, it competes in the same frozen decision. A resume continues remaining work without duplication; release clears ownership; choosing the pressure activity retains paused ownership and wakes the owner about the task at activity completion.
- The work activity uses simulation time, is interruptible under existing mechanics, retains accurate remaining work, and can recover on the next decision without fabricating success. Provider latency does not advance its clock.
- Exactly one completion event is recorded when timed work completes. It references the task, owner, activity and accepting decision and carries the declared kitchen-preparation work result. Interruption does not emit a completion result. This slice emits no task-failure event because no grounded task-failure rule exists yet. The completion event does not imply a stored or consumable meal batch.
- Reloading serialized state between boundaries preserves due tasks, ownership, deferral, activity timing and deterministic completion. No SimPy runtime object is persisted.
- Tests prove invalid task option and duplicate-owner behavior by demonstrating the new negative test fails for the intended reason before the implementation is restored. Avoid change-detector tests.
- Validate migrations, task/catalog and decision tests, SimPy lifecycle and same-boundary conflicts, services/API and the full backend suite; run frontend lint/build and `git diff --check`. Record checks in the PR discussion only, not as a committed development receipt.
- Refresh this plan's checklist and feature-map/roadmap state from the actual reviewed implementation. Re-run relevant run/data checks after clearing stale local runs only if needed; user has authorized clearing them.
- Obtain a fresh independent Luna review on the exact final PR head, resolve findings and rerun affected checks. Merge into `codex/version-2-simpy` only after green review; then fast-forward the checkout.

## Implementation tasks

### Task 1: Extend the typed catalog and frozen choice contract

- [x] Define task template, task status, task result and task-choice vocabulary in one canonical codex location.
- [x] Represent activity and task options without forcing task choices into pressure-backed activity fields. Validate the exact discriminated shape and reject ambiguous/extra data.
- [x] Include only the decision owner's feasible task occurrences and their concise person-relevant definition in the packet. Bump the Jev contract version from its single canonical declaration once; old runs may be cleared, no runtime compatibility path is needed.
- [x] Add actual behavior tests for packet eligibility, task-only choice and mixed task/need choices, including privacy negatives.

### Task 2: Persist deterministic work occurrences and responses

- [x] Add run-scoped task occurrence and person response/deferral state with database constraints for owner/status consistency and application enforcement of same-run relationships.
- [x] Generate the meal-preparation occurrence on its declared schedule using stable run-local IDs and event sequence.
- [x] Ensure rejected/deferred tasks remain available to other eligible staff but not as an unchanged repeated option for the same employee; wake that person at the declared review time.
- [x] Add migration and lifecycle tests for due/available/claimed/deferred/completed state, uniqueness and cross-run rejection.

### Task 3: Claim work and execute through SimPy

- [x] Apply accepted work choices atomically with the frozen decision; claim only a currently eligible/unowned task and create its timed activity with a causal link.
- [x] Extend the shared activity engine through typed task definition data, keeping event ordering, resource release, interruption and remaining-duration behavior correct.
- [x] On completion, atomically finish task/activity and emit the typed kitchen-preparation work outcome once. Keep provider waits outside state-application transactions; do not imply inventory creation.
- [x] Add negative tests for invalid/stale task selection, duplicate simultaneous claims and no false completion after interruption; demonstrate the knowledge negative fails if its eligibility rule is removed.

### Task 4: Inspect and explain work

- [x] Project due task, owner, response status and scheduled review in run/person inspection without exposing unrelated workers' private data.
- [x] Show accepted task and latest outcome in activity/event history with causal links to its decision and occurrence.

### Task 5: Validate, update records and close out

- [x] Run focused tests, migration check/application in the disposable test database, Django checks, backend suite, frontend lint/build and diff checks; verify one new negative test can fail for its intended reason, then restore and pass.
- [x] Update the feature map and roadmap with exact behavior and evidence; mark 6b.1 complete only after implementation and review. Keep 6b.2 and 6c pending.
- [x] Update applicable repository guidance if implementation exposed a new reusable invariant; retain ADR-0010/0015 as the architecture record unless their accepted decision needs amendment.
- [x] Publish PR #60 into `codex/version-2-simpy`, obtain a fresh green exact-head subagent review, merge, then fast-forward the integration checkout to `407ece6`.
