# Staff Reporting Lines and Role Duties Implementation Plan

> **For agentic workers:** Use `executing-plans` task by task. Keep the checklist current as work is completed.

**Goal:** Make the hotel's existing non-housekeeping departments perform meaningful, inspectable work, with explicit but non-coercive reporting lines and reusable task mechanics.

**Architecture:** Add staff organization and typed recurring role duties on top of the merged v17 bootstrap and grounded-choice behavior. The new current ruleset will be v18, with its version sourced from one contract and dispatched through the existing registry. Reuse the shared task lifecycle and reliable department work-list from ADR-0010. Supervisors may offer work to direct reports, but workers own tasks only after accepting. Physical radios, phones, shift rotation and message failure remain in 6f.2.

**Tech Stack:** Django, MySQL, Python, React, Phaser, pytest, Vitest.

**Spec:** `.agents/specs/hotel-staff-roles-and-communications.md`; `.agents/specs/staff-duties-and-tasks.md`; ADR-0010 as amended by ADR-0015.

**Starting point:** PR #42 merged to `main` as `9000be3`. Current ruleset is v17, defined in `backend/simulation/domain/v17_contract.py`; `v17.py` composes grounded intention/activity selection with v14 mechanics and `v17_bootstrap.py` creates the midnight-to-18:00 state. An unmerged `iteration/6f-hotel-roles-communications` branch contains a partial 6f.1 implementation built against v16 and based on `21b90d2`; treat it as a source to port, not the current baseline. Recheck the working tree and version registry before each task.

**Execution boundary:** This plan completes 6f.1 only. It includes a bounded calm-hotel inspection after duty behavior is present. Do not add shift changes, radios, phones, message delivery, or radio failure here. Stage 6f has a fixed two-plan closure: 6f.1 role duties, then 6f.2 shifts and communications. Any expansion requires a roadmap edit.

## Current Code and Evidence

- `backend/simulation/domain/v1/scenario.py` creates 20 staff across manager, receptionist, kitchen, restaurant, housekeeping, maintenance, security and first-aid roles. The current scenario has four kitchen employees; retain the 100-person population and role counts.
- `backend/simulation/domain/v14/scenario.py` seeds housekeeping room tasks, one reception post, manager roster, and personal role goals. `v14/tasks.py`, `intentions.py`, `perception.py` and `simulation.py` provide the existing task lifecycle, decision options, person context and deterministic outcomes.
- v17 is authoritative on main. Preserve its intention/activity option and translation path. Add narrow role-task option, resolution and completion hooks to the v17 adapter's v14 event loop; do not layer old v16 over v17 or let supervisor offers bypass worker choice.
- Keep v17's default call behavior unchanged. If the shared v14 event loop needs extension points, add optional keyword-only hooks with no effect when omitted; v18 supplies them and tests prove the v17 baseline still resolves the same choices and events.
- The unmerged v16 implementation already contains staff profiles, recurring task templates, voluntary offers, trace fields and focused tests. Port and adapt it to v18 rather than reimplementing accepted slices. Rename version-specific current files/tests where needed so v18 is not masquerading as v16.
- Use one v18 contract value for scenario snapshots, API/worker compatibility, registry dispatch and Jev decision packets. Keep earlier version handlers only where existing code paths and tests require them; the user has authorized clearing disposable database runs and does not require old-run data compatibility.
- The manager currently receives a bounded roster of all staff but only task context for requests it owns. Housekeeping and reception have role-specific context. Reporting data must not expose a worker's live needs, location, health, activity or observations to a supervisor.
- ADR-0010 accepts the reliable department work list as the initial delivery abstraction. It conveys task facts only. The new work must not simulate physical message delivery early.
- The scenario starts at 18:00 in a shelter-in-place storm. Duty opportunities should fit a hotel evening, and the infected guest remains a normal source of perceived risk only when observed.
- The previous 6e review found and fixed trace ordering, stale fetch and open-boundary reachability defects. New staff/task events must keep source, task, participant and observation links usable by the boundary/person trace.

## Scope and Exclusions

- Add explicit staff department, job title and optional direct supervisor identity. Keep organizational reporting separate from personal relationships and trust.
- Assign one of the current four kitchen staff as head chef and the other three as cooks. Establish the manager as the head chef's supervisor. Other departments keep their current roles and are given the minimum job identity needed to supply work choices.
- Use shared, typed task templates for recurring food preparation, restaurant setup/service, facility inspection and public-area security rounds. Use an event-driven first-aid response only when that worker observes or receives a suitable event; no empty repetitive standby decisions.
- Schedule work with the existing event-driven clock. An assigned or available task is an opportunity; it does not force a person to work. Personal needs, current activity and perceived danger remain feasible alternatives at decision boundaries.
- Use typed engine outcomes for meal availability, inspection facts and observed patrol results. Do not infer unobserved room occupancy or danger, and do not create unlimited resources from completed work.
- Extend supervisor offers only where a direct reporting line makes the worker eligible. Acceptance remains necessary for task ownership.
- Keep kitchen work, service and inspections readable in the 6e trace. Add no broad history/MCP story layer.
- Defer shifts and handovers, fixed phones, portable radios, channel arbitration, sound propagation and communications failure to 6f.2. Defer new infection/attack mechanics to stage 7.

## Task 1: Version and seed the staff organization profile

**Files:**
- Add: `backend/simulation/domain/v18.py`, `v18_contract.py` and the narrowly required role-task module.
- Modify: `backend/simulation/domain/versions.py`, scenario generation and current-version contract tests.
- Inspect: `backend/simulation/domain/v17.py`, `v17_contract.py`, `v17_bootstrap.py`, role definitions, current worker contract and replay tests.
- Test: scenario generation, current version registry and deterministic seed/replay.

- [x] Define the typed job fields and allowed job titles/departments. Store `supervisor_id` as an explicit staff link, never as a trust or family edge.
- [x] Seed a head chef from the existing four kitchen staff deterministically; assign the other three as cooks, with only the head chef's direct supervisor set to the hotel manager.
- [x] Assign the other staff existing roles a stable department/title without changing the current population or changing family/room placement.
- [x] Expose each employee's own role, title and supervisor in Jev context; expose only bounded direct-report identities to a supervisor. Do not include subordinates' current state or availability.
- [x] Make v18 current from one contract value propagated to scenario state, resolver/registry, worker capability and decision packet. Preserve v17 bootstrap and grounded intention/activity semantics as direct parent behavior.
- [x] Prove hierarchy generation is deterministic for the same seed and that it does not perturb existing names, families or assigned rooms.
- [x] Prove the v17 adapter's default behavior remains unchanged when the new optional role-task hooks are not supplied; keep its historical version registration and tests passing.

## Task 2: Generate role work from shared task templates

**Files:**
- Add or modify: current versioned task, intention/scheduler and scenario modules.
- Inspect: `v14/tasks.py`, `v14/intentions.py`, `v14/scheduler.py`, `v14/simulation.py`, and event-driven scheduling helpers.
- Test: task due-time, eligibility, deduplication and no-decision-while-progressing behavior.

- [x] Define typed task templates with department/job eligibility, schedule or trigger, location/target, duration/completion, required state or equipment, progress, interruption and result.
- [x] Add bounded evening tasks: prepare a finite meal batch; prepare/reset dining service; inspect shared building systems; patrol named public areas. Add first-aid response only when a relevant observed/received event exists.
- [x] Have the engine create a task when its schedule/event is due, then schedule task progress and completion through existing event-driven boundaries. Do not poll every person each second.
- [x] Generate choices from the person's job and department-visible work only. Include a current activity, personal needs and perceived risk as competing choices where feasible.
- [x] Preserve one active and one paused task bounds, avoid duplicate equivalent scheduled work, and record source, supervisor, task ID and due/completion reason.
- [x] Implement typed consequences with finite resource accounting; a task that lacks required inputs or equipment records failure/blockage instead of silently succeeding.

## Task 3: Support direct-report task offers without forced assignment

**Files:**
- Modify: shared task offer lifecycle and v18 person-context/decision generation.
- Test: manager-to-head-chef offer, head-chef-to-cook offer, refusal/deferral, assigned worker no longer eligible, and replay.

**Ruling:** A pending offer is a private, causal record for its named direct report and does not reserve the shared duty. Acceptance reserves a remote duty to that worker while they travel; actual task ownership begins only after arrival, or immediately when acceptance happens at the work location. A competing claim expires pending offers, and a worker who abandons accepted travel releases the reservation. Decline and deferral never transfer ownership; deferral suppresses another offer until its review time.

- [x] Offer only tasks within the supervisor's authorized department and direct-report set.
- [x] Include purpose, source, priority, location, requirements and task state in the recipient's person-scoped packet after the department work list makes it visible.
- [x] Keep offer creation separate from worker acceptance. Declined/deferred/expired offers do not create ownership or grant unrelated knowledge.
- [x] Keep urgency as information; Jev may continue existing work, rest, eat, seek safety or decline according to the actual feasible choices and received facts.
- [x] Add causal links from observed/received trigger through task creation, offer, response and task result; do not infer a link from role or proximity.

## Task 4: Expose staff work and provenance in the existing trace

**Files:**
- Modify only as needed: boundary summary/person trace, playback detail and staff/task UI.
- Test: boundary event participants, task source links, passive observations, and person-scoped job/offer information.

- [x] Show role title, department and current task where the person is selected on the Phaser map.
- [x] Ensure the 6e trace follows task/offer IDs and shows their recorded states and task outcomes.
- [x] Check that a guest or unrelated staff person cannot retrieve private task offers or supervisor-only direct-report detail.

## Task 5: Validate behavior and close 6f.1

- [x] Run focused backend scenario, task, Jev-contract, replay and API tests. Keep long population/provider runs out of the regular full-suite path.
- [x] Run frontend boundary/playback tests and production build where UI changed.
- [x] Use a bounded real-Jev calm-hotel run to inspect the first evening's work and needs. Run `3ff82978-25dd-4115-b7e8-10a3ab2357b3` used the OpenRouter provider, seed 8501, and stopped cleanly at 19:05 (65 simulated minutes): 161 moments, 669 decisions, 1,942 events, and $0.271601 recorded choice cost. All 669 answers matched frozen choices; no invalid options, missing answers or provider failures were observed. The run predates the final release-provenance and escaped-worker edge fixes.
- [x] Inspect head chef, restaurant service, maintenance and security traces. The run recorded a manager-to-head-chef offer, 12 prepared meal portions, restaurant service readiness, a facilities finding and a patrol observation. In this sample, cooks chose personal activities and did not directly claim a task; this is evidence about one run, not a rate claim. No first-aid trigger occurred. Focused tests cover the post-run release/claim provenance and escaped-worker cases.
- [x] Record provider/decision outcomes: this run produced no invalid decisions or provider failures, so there was no recovery case to assess. Later release/defer provenance and escaped-worker defects found in exact-head review were corrected and covered by focused behavior tests, including reassignment after both release and deferral.
- [x] Update plan checkboxes and the 6f.1 roadmap entry from actual results. Obtain a fresh exact-head subagent review against `REVIEW.md` and ADR-0010/0015, resolve its findings, and publish PR #43. The final reviewed head is `3e1f6e5f8a26c15bd387ba4b057edce45222cbd7`; merge and checkout fast-forward follow the green review gate.

## Acceptance

- The fixed 100-person scenario has explicit staff departments, job titles and direct supervision with no stochastic change to identities, family/room placement or population.
- Kitchen and other in-scope staff have recurring or event-triggered duties generated through the same task lifecycle; a task consumes bounded time and has a typed, replayable result.
- A supervisor's offer is visible only through the allowed work information path and only to an eligible direct report. A worker retains a real choice; no offer transfers ownership by itself.
- At least one duty competes with food/rest needs and at least one can be interrupted by perceived danger. No silent global knowledge or automated work priority erases those alternatives.
- A bounded first-evening inspection shows understandable role-specific activity, useful task progress and causal traceability. A person on a stable intention path does not receive repeat decisions until meaningful work or circumstances change.

## Review Focus

- Does the hierarchy grant only task-offer authority, not current worker state or guaranteed obedience?
- Are task schedules/durations/completion and resource effects deterministic and event-driven?
- Are each person's choices based on their own knowledge, including danger and service availability?
- Do task provenance links survive replay and remain inspectable in stage 6e without broadening private information?
- Does v18 preserve v17's bootstrap, grounded alternatives, replay and person-scoped knowledge while adding role duties? Is the active version read from one source?
