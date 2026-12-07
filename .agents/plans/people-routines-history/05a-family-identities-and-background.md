# Family identities and background implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Introduce the version-7 family identity and personal-history foundation: diverse reproducible profiles, directed family relationships, guardian responsibility, and owner-specific pre-start memories.

**Architecture:** Rebase the current direct-Choice and relationship-weight implementation into the sole current snapshot version, then generate a deterministic family-aware population through an isolated Faker/random stream. Persist the resulting graph and structured memories in the initial state, expose them through the versioned person-state contract, API, and person detail view, and preserve replay from saved state and answers.

**Tech Stack:** Python 3.12, Django, MySQL, Faker, pytest, React, TypeScript, Vitest.

**Spec:** `.agents/specs/families-children-and-identity.md`, increment 1 (Identity, family graph and background).

**Execution Strategy:** `executing-plans` - scenario generation, the v7 Jev contract, directed weight updates and replay all consume the same person schema. Inline execution preserves that integration context; one exact-head subagent review covers the whole PR.

## Global Constraints

- Keep the population at 100 people: 80 guests and 20 adult staff.
- Keep person IDs `person_1` through `person_100`; keep the first two guests as adult companions in the same room, with person 1 initially infected.
- Use 40 guest rooms: 12 single guests, 18 pairs, eight trios and two groups of four.
- Generate 15 children, five each ages 0-6, 7-12 and 13-17; every child has at least one adult guardian in the starting party.
- Use exact Faker version `40.69.0` and seed a separate Faker instance plus family `random.Random` from SHA-256 of the run seed and `survival-simulator-v7-population`.
- Store each generated identity, relationship and background record in the initial snapshot; replay never calls Faker.
- Keep live decisions on direct compact Choice semantics and evolving relationship weights in the new version-7 snapshot; do not use Jev Score for context selection or enable grouped decisions.
- Keep relationship importance in `[0,1]`, neutral at `0.5`, separate from directed trust in `[1,10]` and from guardian responsibility.
- Clear incompatible local test runs when the new snapshot is ready; add no old-version migration or reader.
- Keep the slow population test marked `integration`, outside the normal suite.

## Review Focus

- A seed creates an invalid family graph or changes the existing simulation random stream: cover with generator determinism and independent-stream tests in Task 1.
- A family member's private background leaks to a nonparticipant's Jev request: cover through the actual v7 projection in Task 3.
- A relationship update loses role, direction or care semantics, or changes the reverse edge: cover request validation and replay in Task 3.
- Version 6 data or an old worker is silently treated as version 7: cover registry/API/worker compatibility in Task 4.
- The person panel labels generated memories as current simulation events or hides the guardian direction: cover the person-detail render using API-shaped data in Task 4.

---

## Task 1: Lock and falsify the seeded population contract

**Files:**
- Modify: `backend/requirements.in`
- Modify: `backend/requirements.lock`
- Test: `backend/tests/test_v7_scenario.py`
- Modify: `backend/tests/test_versioned_rules.py`

**Interfaces:**
- The scenario entry point remains `scenario_for_version(version: int, seed: int) -> WorldState`.
- Version 7 population generation must be deterministic for a seed and independent of `state['random_state']` used by simulation mechanics.

- [x] Add behavior tests for 100 stable IDs, 80 guests, 20 adult staff, 40 rooms with the specified party sizes, exactly 15 minors in the three bands, and a valid adult guardian for every minor.
- [x] Add a test that `scenario_for_version(7, seed)` is structurally identical on repeat, that another seed changes generated identities/history, and that the legacy simulation random stream yields the same first value before and after family population generation.
- [x] Add a negative test proving unrelated party groups cannot share a surname, while related household members may share one.
- [x] Run only the new scenario tests and confirm they fail for missing version 7, wrong population, or missing family invariants, not for an import error or unrelated assertion.
- [x] Add `Faker==40.69.0` to `requirements.in` and `requirements.lock`; `tzdata` is its only required dependency and is already locked. Verify installation in the existing Python 3.12 virtual environment.

Use Faker's local seed method, never the process-global `Faker.seed`:

```python
seed_material = f"survival-simulator-v7-population:{seed}".encode("utf-8")
population_seed = int.from_bytes(hashlib.sha256(seed_material).digest()[:8], "big")
faker = Faker(["en_GB", "en_US", "en_CA", "en_AU"], use_weighting=False)
faker.seed_instance(population_seed)
population_rng = random.Random(population_seed)
```

## Task 2: Generate family-aware identities and directed relationships

**Files:**
- Create: `backend/simulation/domain/v7/__init__.py`
- Create: `backend/simulation/domain/v7/scenario.py`
- Create: `backend/simulation/domain/v7/population.py`
- Modify: `backend/simulation/domain/versions.py`
- Test: `backend/tests/test_v7_scenario.py`

**Interfaces:**
- `generate_scenario_v7(seed: int) -> WorldState` starts from the current hotel setup, creates version 7 configuration, and returns a complete snapshot.
- `build_population(state: WorldState, seed: int) -> WorldState` assigns the stable guest party layout, names, ages, gender, family/party IDs, guardian/dependent IDs and directed relationship records without advancing or replacing the legacy simulation RNG state.
- Each relationship record keeps `person_id`, `kind`, `relationship_role`, directed `trust`, `importance`, `importance_source` and a short `description`. Each owner stores their own edge record.

Example owner-directed edge:

```python
{"person_id": "person_23", "kind": "companion", "relationship_role": "parent",
 "trust": 8, "importance": 0.5, "importance_source": "neutral_initialization",
 "description": "close and protective", "care_role": "guardian"}
```

- [x] Confirm Task 1 fails for the expected missing v7 behavior.
- [x] Rename `backend/simulation/domain/v6/` to `backend/simulation/domain/v7/`, update version symbols and imports, and register only version 7 as current/supported. Preserve the current direct-choice and deterministic relationship-weight behavior as the starting point; do not leave a misleading v6 implementation directory.
- [x] Generate guest parties before room placement: first the infected adult and adult companion together; then five guardian-child pairs, six two-guardian/one-child families, two two-guardian/two-child families, 12 solo guests, 12 adult pairs and two adult friend trios. Use the aggregate party sizes to fill exactly 40 guest rooms.
- [x] Use a local seeded multi-locale Faker instance for given/family names; use a separate family RNG for ages, gender, role assignment, directional trust and relationship descriptions. Enforce surname uniqueness across unrelated parties while allowing relatives to use different surnames.
- [x] Ensure every party member shares its generated starting location, all children begin with an adult guardian in the same room, each person retains the door key for their assigned bedroom, and the initial guest knowledge/routes expose their own assigned room plus public spaces, without making this a permanent access ban. Keep hotel staff locations and roles, and make staff adults.
- [x] Create explicit parent/child/sibling/partner/friend relationship roles, directional trust and short descriptions. Preserve `kind: companion` for family/partner/friend relations that can be a companionship target. Keep acquaintance distinct.
- [x] Pass the exact population tests. Add a test showing age/gender/profile draws do not alter the older outbreak RNG sequence.

## Task 3: Generate private, structured background and upgrade Jev semantics

**Files:**
- Create: `backend/simulation/domain/v7/person_state.py`
- Create: `backend/simulation/domain/v7/perception.py`
- Create: `backend/simulation/domain/v7/scheduler.py`
- Create: `backend/simulation/domain/v7/relationships.py`
- Create: `backend/simulation/domain/v7/simulation.py`
- Rename: `backend/tests/test_v6_person_state.py` to `backend/tests/test_v7_person_state.py`
- Test: `backend/tests/test_v7_person_state.py`
- Modify: `backend/tests/test_relationship_importance.py`
- Modify: `backend/tests/test_jev_relationship_weights.py`
- Modify: `backend/simulation/worker.py`
- Modify: `backend/simulation/jev.py`

**Interfaces:**
- `perceive_v7(state: WorldState, person_id: str) -> dict` returns normalized person context containing profile, directed relationships, guardian/dependent roles and owner-only structured history.
- `prepare_decisions_v7(state: WorldState) -> list[dict]` keeps the existing frozen direct Choice options and supplies v7 semantic identifiers.
- Relationship update packet creation, validation and replay remain owner-specific, now importing the v7 contract identifier and preserving extra relationship fields.

- [x] Add failing tests for a personal baseline on every person, shared event IDs on every participant's history, private history excluded from uninvolved owners, and chronological negative pre-start timestamps.
- [x] Add failing contract tests for age/gender/family/care/relationship meaning, normalized trust and importance, and rejection of v6 packet/snapshot semantics before provider transport.
- [x] Generate one personal baseline per person plus one or more shared party memories. Use stable structured fields (`id`, `event_id`, `kind`, `time`, `participants`, `provenance`, `description`) and keep pre-start memories out of the live world-event timeline.

Example shared pre-start history row, copied only into each participant owner's `history`:

```python
{"id": "history-background-party_04-1-person_23", "event_id": "background-party_04-1",
 "kind": "shared_family_memory", "time": -86400,
 "participants": ["person_23", "person_24"],
 "provenance": "generated_background", "description": "They stopped for tea together on the drive."}
```
- [x] Promote the deterministic v6 history compactor to v7 without changing its owner-local scope or source IDs; include all recent records and preserve provenance in older summaries.
- [x] Upgrade `hotel-person-state-v3` to a version-7 identifier and define age units, named gender categories, family roles, direction of trust, neutral importance, guardian responsibility and generated-background provenance. Keep physical mechanics under engine authority.
- [x] Update `worker.py`, `jev.py` and tests to use the v7 relationship updater. Retain the current Noul gate and direct Choice behavior, with update failures leaving prior values.
- [x] Prove the private-history and directed-edge tests fail when a source row is deliberately copied to a nonparticipant or an update is applied to the reciprocal edge; restore and run the focused backend tests.

## Task 4: Expose family identity in the API and person panel

**Files:**
- Modify: `backend/simulation/api.py`
- Modify: `frontend/src/types.ts`
- Modify: `frontend/src/components/PersonDetail.tsx`
- Modify: `frontend/src/App.test.tsx`
- Modify: `backend/tests/test_api.py`

**Interfaces:**
- Person-detail responses retain the full person record and add a compact `related_people` list resolving relationship IDs to stable display names and roles from the same checkpoint.
- The person panel displays name components, age, gender, family role, guardians, dependents and owner-directed relationships. It labels pre-start memories separately from live history.

Each relationship row resolves from the same checkpoint:

```json
{"person_id":"person_23","name":"Riley Patel","role":"guest","relationship_role":"parent","care_role":"guardian","trust":8,"importance":0.5,"description":"close and protective"}
```

- [x] Add a backend API assertion that relationship target IDs resolve only from the selected run's checkpoint and preserve owner direction.
- [x] Add a React test that a guardian relationship reads as owner-to-child, another person's reciprocal opinion is not substituted, and generated memories appear under a `Before Day 1, 18:00` label.
- [x] Confirm each new UI assertion fails on the old person panel with the intended missing label or relationship presentation.
- [x] Implement the API projection and small person-panel presentation. Keep the existing map, timeline, playback and current position rendering unchanged.
- [x] Run the targeted API and frontend tests.

## Task 5: Align versions, disposable data and operational docs

**Files:**
- Modify: `README.md`
- Modify: `backend/tests/test_versioned_rules.py`
- Modify: `backend/tests/test_worker_status.py`
- Modify: `docs/decisions/README.md`
- Create: `docs/decisions/0005-seeded-family-identities-and-background.md`
- Modify: `.agents/specs/families-children-and-identity.md`
- Modify: `.agents/plans/people-routines-history/roadmap.md`

**Interfaces:**
- Only version 7 is accepted by new run creation, replay, worker heartbeat and the Jev packet validator.
- The README documents Faker pinning, reproducible generation, the v7 request contract, disposable-run cleanup and the future child-behavior increments.

- [x] Add a version test showing an old snapshot is rejected before any provider call and a current v7 run reports version 7 to both UI/API and worker.
- [x] Update ADR index and add an accepted ADR describing versioned identity generation, Faker seeding and recorded pre-start history.
- [x] Update the roadmap to mark 5a in progress and create explicit follow-on entries for child agency/group journeys, separation/reunification and room invitations/emergency shelter; keep hotel duties and simulated lead-up after them.
- [x] Update the README's current-version and population description. Keep the old batching/Score funnel documented as retired historical work.
- [ ] Clear incompatible local app runs only after the v7 generator and version guards are ready. Run one seeded v7 create/start/stop smoke flow with the normal API and worker, using scripted provider responses for the smoke test.

## Task 6: Verify, review and publish PR #12

**Files:** all changes from Tasks 1-5.

**Interfaces:** PR #12 targets `main` from `feature/families-identities-background`.

- [x] Run focused new scenario, person-state, relationship and API tests while implementing. At closeout run `python manage.py check`, `npm test -- --run` and `npm run build`. The current checkout has only Git's sample hooks, so run the regular backend suite once before commit unless a configured hook is present at execution time and proves the same staged candidate. Keep the marked population integration test outside that regular suite unless a concrete failure hypothesis requires it.
- [x] Verify a generated population with a stored seed and inspect a guest family, one strained tie, one staff profile and Jev's frozen Choice request. Confirm all were generated from state, not test-only mocks.
- [ ] Review the full diff against the family spec, plan and roadmap. Search for remaining v6-only live references and ensure archived v5 research is not accidentally wired into production.
- [ ] Stage only intended source/docs, commit normally, and rely on the pre-commit gate; do not bypass it.
- [ ] Push the exact branch, open/update PR #12, and attach the PR to this chat. Obtain a fresh exact-head whole-branch subagent review, fix findings, and re-review any material change.
- [ ] Merge only after a fresh green check state and clean review. Fast-forward the main checkout to the merged PR, verify clean status, and start one aligned API/worker/frontend instance for the user.

## Deferred to following plans

- Child response protocols, guardian reconsideration, group travel pace and travel interruption.
- Temporary caregiver offers, age-specific separation choices and knowledge-bounded reunification.
- Hotel staff duties, shifts, meal preparation and breaks.
- A simulated hotel lead-up before 18:00.
