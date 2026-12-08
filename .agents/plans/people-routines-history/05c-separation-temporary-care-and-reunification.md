# Separation, Temporary Care and Reunification Implementation Plan

> **For agentic workers:** Execute task-by-task in this document. Keep the iteration in one PR, refresh this plan if implementation reveals a changed contract, and obtain a fresh exact-head review before merge.

**Goal:** Let separated families search from sourced knowledge, let adults offer and accept temporary care under age-aware rules, and let temporary caregivers pursue safe reunification without hidden-location leaks or unauthorized room entry.

**Architecture:** Advance the one supported simulation/context version from v8 to v9. Store observer-specific last-sighting records and temporary-care transitions as durable snapshot state and events. Keep the world simulation deterministic; Jev selects among engine-generated options, while the engine resolves observations, routes, door permissions, transfers and reunion outcomes.

**Tech Stack:** Python 3.12, Django, MySQL, React and TypeScript. Current simulation version is 9; this iteration advances it from v8 without an old-snapshot reader.

**Spec:** `.agents/specs/families-children-and-identity.md`, increment 3 (Separation and temporary care).

**Dependencies:** Version 8 family agency and timed route travel are merged in PR #13 (`7e457d6`). Guest room invitations/consent remain stage 5d; this iteration must stop at inaccessible doors.

**Run observation included in this iteration:** A confirmed road report should resolve a road-information intention and lead to a meaningful downtime choice. The engine currently has only a generic short downtime timer and no leisure actions. Add a bounded first pass for reading or watching television when the hotel location/equipment supports it, including a feasible route to a known leisure location when the person is elsewhere; do not expand into staff shifts or a full needs model.

**Execution Strategy:** Inline execution. Keep state transitions in the versioned domain, update API/provider/UI contracts together, and preserve replay determinism.

## Global constraints

- New runs use v9 and matching person-state semantics. Do not read or migrate prior snapshots; disposable incompatible runs may be cleared as authorized.
- A person knows only their own observed/sourced sightings. Never derive a relative's location from the true world state during a decision.
- Preserve original guardian/dependent links during temporary care. Transfers and reunions require explicit recorded transitions.
- A reunion requires real co-location through feasible routes; closed doors and absent permission block entry. Do not implement invitation or staff-access policy ahead of stage 5d.
- Keep Jev calls to typed decisions. The engine determines search destinations, age eligibility, travel, sighting, care authority and outcomes.
- Do not add a general social graph, hotel-wide search, promises, staff hierarchy, ordinary pre-18:00 simulation, or infection progression in this iteration.
- Keep the regular backend test path fast; any population integration test remains separately marked.

## Review focus

- Any decision packet can leak a target's actual location instead of the observer's sourced sighting.
- Sightings can be forged, have no source/time, or appear in the wrong person's context.
- A temporary caregiver transfer can erase guardianship, occur without an offer/response/basis, or end without a reunion/handoff/outcome.
- A child is given adult search autonomy despite age, or an older child is denied the stated ability to accept/refuse help.
- A search or reunion path silently crosses a locked guest-room door.
- State/event/replay or API/worker/provider version contracts disagree.

## Tasks

### 1. Close stage 5b and record the current baseline

- [x] Verify default `main` was current at `7e457d6` before creating this worktree.
- [x] Record PR #13 / commit `7e457d6` as the completed 5b roadmap outcome and check off its merged closeout line.
- [x] Refresh the family spec and accept ADR-0007 for sourced sightings and temporary care.
- [x] Commit the refreshed plan/design before implementation.

### 2. Introduce v9 state and Jev semantics

- [x] Set v9 as the single current version in scenario generation, version registry, API, worker, snapshot/provider validation, and person-state semantics.
- [x] Replace bare `known_person_locations` values in v9 with observer-owned records `{person_id, location, observed_at, source_id, source_kind}`. Keep generation knowledge explicit and distinguish it from observed movement.
- [x] Update observation capture so only the observer, witnesses in the same perceivable space, and named recipients of a sourced report receive a location record.
- [x] Serialize only the deciding person's allowed sightings and active care relationships into Jev context; document field meanings and age/danger effects in the semantics contract.
- [x] Keep v8 and earlier snapshots unsupported, aligned with the existing no-back-compat rule.

### 3. Generate age-appropriate separation and help choices

- [x] Detect separation from recorded family/care relations and the person's own current knowledge; do not trigger from hidden location differences alone.
- [x] Generate feasible searches from known sightings and known routes, including a return-to-last-sighting option only when the sighting remains in the person's knowledge.
- [x] Do not offer young children multi-space search planning; offer age-appropriate help/call/wait choices based on current danger. Preserve independent choices for older children.
- [x] Generate adult help offers only when an adult can actually perceive an unaccompanied child. Represent offer, acceptance/refusal and the observed basis as typed options/events.
- [x] Establish temporary care for ages 0-6 only through the specified deterministic engine rule after an observable eligible offer. For older children, transfer requires their accepted choice. Keep original guardian links intact.

### 4. Resolve completed information intentions into purposeful downtime

- [x] A receptionist shares only a concrete road report they know; a confirmed open/blocked report completes a guest's road-information intention and records the source. Unknown/no-update answers do not complete it.
- [x] After scheduled downtime expires, offer a small set of engine-valid leisure activities. Offer reading only where reading material is modeled and television only where a television and power are available; offer feasible travel to a known leisure location when needed, with guardian-child movement using the existing age-aware consent flow.
- [x] Persist leisure travel/activity and duration, then return the person to ordinary intention selection at arrival/completion. Active travel and timed activities advance without repeat Jev calls unless a new observation interrupts them.
- [x] Do not turn this into a generalized job, room-amenity or personal-interest system.

### 5. Resolve search and reunification mechanically

- [x] Resolve travel on known feasible routes and update last-sighting records only at actual observation/report boundaries.
- [x] Generate a reunion intention for a temporary caregiver with sourced reason to expect the original guardian may be found, unless immediate danger makes safe shelter urgent.
- [x] Let Jev decide whether/where to pursue reunion from engine-supplied accessible choices; record attempts, stale sightings and outcomes.
- [x] Require actual co-location and legal access for reunion. Stop at a closed/inaccessible bedroom door and retain the care relationship; stage 5d owns invitation and role permission.
- [x] End temporary care on reunion or a recorded terminal outcome (child or caregiver dies, turns, or escapes); retain actor IDs, timestamps, source/basis and event references. Adult-to-adult handoff remains unavailable until its authority and acceptance flow are designed.
- [x] When a temporary caregiver also has present dependents, include the cared-for child in the same family travel request and keep the caregiver's dependents in the age-appropriate response/group route. Use purposeful travel so leisure or care arrival never implies rest; verify arrival behavior and the grouped dependent edge case.
- [x] When a dependent accepts an alternate destination, retarget the guardian's actual route before starting the shared journey. A care search travels to its sourced sighting without inspecting the hidden guardian's current coordinates.
- [x] Suppress additional v9 care or leisure proposals while a current family travel request awaits responses or guardian review; the existing request remains the only active travel choice until resolution or cancellation.
- [x] Keep same-time follow-up eligibility identical to decision preparation. Record guardian travel proposals as child observations so a required response can interrupt timed rest or waiting; otherwise let that activity finish without empty clock boundaries.
- [x] Prevent two guardians resolving at the same boundary from starting the same dependent in overlapping family journeys; still-valid unresolved requests reserve their participants, while active journeys reserve only their actual members.
- [x] Record a guardian's trip attempt when they stay after child disagreement; suppress the same approach until the configured retry delay while leaving alternate approaches available.
- [x] Treat people with active travel as in transit when recording arrival observations; arrivals at their last recorded space must not interrupt the family journey.
- [x] Use the recorded real Jev failure as a size regression: preserve all choices and recent history, deterministically summarize older event history, version the Jev-facing context contract and prove the serialized provider request stays under its configured byte limit without mutating stored history.

### 6. Surface the model and complete iteration closeout

- [x] Add timeline and person-detail presentation for sightings, care offers/transfers, reunion attempts and outcomes, preserving source/time and current caregiver identity.
- [x] Remove or update all v8-only assumptions and report one version across API and worker before starting a run.
- [x] Clear incompatible disposable runs only after v9 guards and scenario generation are aligned; start and stop one scripted v9 run if the local services are healthy.
- [x] Perform implementation verification as requested; the regular backend path excludes the slow integration-marked population test.
- [x] Review the whole diff against ADR/spec/plan, commit and push one PR, request a fresh exact-head review, and merge only after that review has no actionable findings and required checks are green. PR #20 merged after clean exact-head review.
- [x] Fast-forward the main checkout and bring up one aligned local API/worker/frontend instance after merge. Main is at merge commit `eada259`; API, worker and frontend are each running once.

## Acceptance criteria

- No decision input exposes actual target location without a sighting or named sourced report owned by that observer.
- Every saved sighting has a target, place, time and source, and can be explained from an observable event or delivered report.
- Search options are feasible from the person's knowledge and age; absence from the last known place is recorded as a new observation, not a revelation of where the person went.
- Temporary care is attributable, preserves original guardianship and has a recorded basis and end state.
- Immediate danger can defer reunification, and reunion never teleports people or grants room access.
- Replayed v9 state reproduces the same sightings, care transitions and reunion outcomes without provider calls.
- API, worker, scenario generator, decision contract and playback all identify the same sole current v9 version.
