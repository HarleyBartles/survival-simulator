# Separation, Temporary Care and Reunification Implementation Plan

> **For agentic workers:** Execute task-by-task in this document. Keep the iteration in one PR, refresh this plan if implementation reveals a changed contract, and obtain a fresh exact-head review before merge.

**Goal:** Let separated families search from sourced knowledge, let adults offer and accept temporary care under age-aware rules, and let temporary caregivers pursue safe reunification without hidden-location leaks or unauthorized room entry.

**Architecture:** Advance the one supported simulation/context version from v8 to v9. Store observer-specific last-sighting records and temporary-care transitions as durable snapshot state and events. Keep the world simulation deterministic; Jev selects among engine-generated options, while the engine resolves observations, routes, door permissions, transfers and reunion outcomes.

**Tech Stack:** Python 3.12, Django, MySQL, React and TypeScript. Current simulation version is 8; this iteration advances it to 9 without an old-snapshot reader.

**Spec:** `.agents/specs/families-children-and-identity.md`, increment 3 (Separation and temporary care).

**Dependencies:** Version 8 family agency and timed route travel are merged in PR #13 (`7e457d6`). Guest room invitations/consent remain stage 5d; this iteration must stop at inaccessible doors.

**Execution Strategy:** Inline execution. Keep state transitions in the versioned domain, update API/provider/UI contracts together, and preserve replay determinism.

## Global constraints

- New runs use v9 and matching person-state semantics. Do not read or migrate prior snapshots; disposable incompatible runs may be cleared as authorized.
- A person knows only their own observed/sourced sightings. Never derive a relative's location from the true world state during a decision.
- Preserve original guardian/dependent links during temporary care. Transfers and reunions require explicit recorded transitions.
- A reunion requires real co-location through feasible routes; closed doors and absent permission block entry. Do not implement invitation or staff-access policy ahead of stage 5d.
- Keep Jev calls to typed decisions. The engine determines search destinations, age eligibility, travel, sighting, care authority and outcomes.
- Do not add a general social graph, hotel-wide search, promises, staff hierarchy, ordinary pre-18:00 simulation, or infection progression in this iteration.
- Do not add or run tests unless the user explicitly asks for test/verification; preserve falsifiable behavioral acceptance criteria for future validation.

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
- [ ] Commit the refreshed plan/design before implementation.

### 2. Introduce v9 state and Jev semantics

- [ ] Set v9 as the single current version in scenario generation, version registry, API, worker, snapshot/provider validation, and person-state semantics.
- [ ] Replace bare `known_person_locations` values in v9 with observer-owned records `{person_id, location, observed_at, source_id, source_kind}`. Keep generation knowledge explicit and distinguish it from observed movement.
- [ ] Update observation capture so only the observer, witnesses in the same perceivable space, and named recipients of a sourced report receive a location record.
- [ ] Serialize only the deciding person's allowed sightings and active care relationships into Jev context; document field meanings and age/danger effects in the semantics contract.
- [ ] Keep v8 and earlier snapshots unsupported, aligned with the existing no-back-compat rule.

### 3. Generate age-appropriate separation and help choices

- [ ] Detect separation from recorded family/care relations and the person's own current knowledge; do not trigger from hidden location differences alone.
- [ ] Generate feasible searches from known sightings and known routes, including a return-to-last-sighting option only when the sighting remains in the person's knowledge.
- [ ] Do not offer young children multi-space search planning; offer age-appropriate help/call/wait choices based on current danger. Preserve independent choices for older children.
- [ ] Generate adult help offers only when an adult can actually perceive an unaccompanied child. Represent offer, acceptance/refusal and the observed basis as typed options/events.
- [ ] Establish temporary care for ages 0-6 only through the specified deterministic engine rule after an observable eligible offer. For older children, transfer requires their accepted choice. Keep original guardian links intact.

### 4. Resolve search and reunification mechanically

- [ ] Resolve travel on known feasible routes and update last-sighting records only at actual observation/report boundaries.
- [ ] Generate a reunion intention for a temporary caregiver with sourced reason to expect the original guardian may be found, unless immediate danger makes safe shelter urgent.
- [ ] Let Jev decide whether/where to pursue reunion from engine-supplied accessible choices; record attempts, stale sightings and outcomes.
- [ ] Require actual co-location and legal access for reunion. Stop at a closed/inaccessible bedroom door and retain the care relationship; stage 5d owns invitation and role permission.
- [ ] End temporary care only on reunion, explicit safe handoff, or a recorded terminal outcome; retain actor IDs, timestamps, source/basis and event references.

### 5. Surface the model and complete iteration closeout

- [ ] Add timeline and person-detail presentation for sightings, care offers/transfers, reunion attempts and outcomes, preserving source/time and current caregiver identity.
- [ ] Remove or update all v8-only assumptions and report one version across API and worker before starting a run.
- [ ] Clear incompatible disposable runs only after v9 guards and scenario generation are aligned; start and stop one scripted v9 run if the local services are healthy.
- [ ] Perform implementation verification only when separately requested by the user; do not run the slow integration-marked population test as part of the regular path.
- [ ] Review the whole diff against ADR/spec/plan, commit and push one PR, request a fresh exact-head review, and merge only after that review has no actionable findings and required checks are green.
- [ ] Fast-forward the main checkout and bring up one aligned local API/worker/frontend instance after merge.

## Acceptance criteria

- No decision input exposes actual target location without a sighting or named sourced report owned by that observer.
- Every saved sighting has a target, place, time and source, and can be explained from an observable event or delivered report.
- Search options are feasible from the person's knowledge and age; absence from the last known place is recorded as a new observation, not a revelation of where the person went.
- Temporary care is attributable, preserves original guardianship and has a recorded basis and end state.
- Immediate danger can defer reunification, and reunion never teleports people or grants room access.
- Replayed v9 state reproduces the same sightings, care transitions and reunion outcomes without provider calls.
- API, worker, scenario generator, decision contract and playback all identify the same sole current v9 version.
