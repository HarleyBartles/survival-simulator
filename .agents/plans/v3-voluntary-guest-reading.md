# V3 Voluntary Guest Reading Implementation Plan

**Goal:** Let a guest with due boredom choose a known, accessible reading place in their assigned room, the lobby, or the lounge; travel when needed; and receive the existing provisional reading effect only after finishing.

**Architecture:** First-hotel definition 13/ruleset v11 adds read offerings to the assigned guest room, lobby, and a declared lounge. Owner-scoped offer knowledge feeds a typed recreation choice. Generalize the SQL-owned recreation episode to record target location and activity, retaining TV history and behavior for earlier definitions. Existing activity and Run deadlines remain durable authority; runtime timers are reconstructed from SQL.

**Execution Strategy:** `manual` - scenario versioning, owner knowledge, typed choices, episode persistence, interruption and history form one coupled behavior. The session owner will implement and validate the full slice, then request a fresh exact-head review.

**Spec:** [ADR-0084](../../docs/decisions/0084-v3-voluntary-guest-reading.md)

## Global Constraints

- Only a guest may receive these reading choices. Staff and group/social reading remain future work.
- Eligible places are the guest's currently assigned room, lobby, and lounge. A guest may choose a current local place or a feasible trip to a known place.
- Do not offer or start restaurant reading at any time, even if a restaurant offering is later added. General restaurant entry and non-service seating are deferred.
- Use the existing `read` activity definition (1,200 simulated seconds and -0.2 recreation effect), applying relief once at completion. These values remain provisional.
- Preserve personal access, known-place evidence, other eligible choices, worker replacement, and the existing TV lifecycle. Shared-place starts and completions use ADR-0012 passive observations without creating conversations, relationship changes, wakeups or new choices.
- Assume reading material is available. Add no inventory, lending, titles, chair claim, or hotel-wide seat-allocation system.
- Definition 13/ruleset v11 adds reading and a lounge. Preserve existing definition 11/ruleset v9 and definition 12/ruleset v10 choices and saved TV behavior.

## Review Focus

- A caller cannot start reading at the restaurant or another guest's room by tampering with a saved option.
- Public lobby/lounge offers appear only from person-scoped knowledge, with a source event, and current offering/access/route are rechecked on acceptance.
- Worker replacement preserves travel and activity deadlines; completion applies effect and owner history exactly once.
- Interrupting in-room reading for a guest's housekeeping response records interruption and applies no recreation effect.
- Reading in lobby, lounge, and room does not remove separately eligible food, water, rest, sleep, or TV options.
- An active recreation episode cannot advertise a pressure or housekeeping choice that `freeze_guest_choice` will reject. Housekeeping response remains the supported interruption while watching or reading, not during travel.
- Existing TV episodes and history remain readable after the model fields are generalized.

---

### Task 1: Version scenario offerings and seed owner knowledge

**Files:**
- Modify: `world/scenarios/catalog.py`
- Modify: `world/scenarios/manifest.py`
- Modify: `world/v3/persistence.py`
- Modify: `world/v3/narrator_contract.py`
- Modify: `world/knowledge/contracts.py`
- Test: `world/scenarios/tests/test_scenario_catalog.py`
- Test: `world/scenarios/tests/test_scenario_manifest.py`
- Test: `world/runs/tests/test_run_configuration_api.py`
- Test: `world/v3/test_recreation_reading.py`

**Interfaces:**
- `run_supports_first_hotel_guest_reading(run) -> bool` is true only for first-hotel definition 13/ruleset v11.
- `EvidencePredicate.READING_PLACE_OFFERED` identifies a guest owner's source-linked knowledge of a public reading place.

- [x] **Step 1: Add failure-first scenario tests** proving definition 12 has no lounge or read offering, definition 13 has one lounge and lobby/assigned-room reading, and the restaurant stays without read.
- [x] **Step 2: Add definition 13/ruleset v11** and carry forward every supported definition-12 capability without changing older gates.
- [x] **Step 3: Declare the v13 lounge and read offerings** in the lobby, lounge, and each assigned guest room; leave restaurant activities unchanged and do not add a chair allocator.
- [x] **Step 4: Seed public-place knowledge for each arriving guest** from scenario-declared guest knowledge, linked to that owner's scenario/arrival event; use the existing personal-room assignment fact for the assigned room. Revalidate live access and offering at choice admission.
- [x] **Step 5: Run scenario and knowledge tests**, including arrival-event-linked public-place knowledge and the checked-in guest's own room assignment fact.

### Task 2: Generalize durable recreation episodes

**Files:**
- Modify: `world/models.py`
- Create: generated `world/migrations/0117_v3_recreation_activity_fields.py`
- Create: generated `world/migrations/0118_v3_recreation_activity_status_constraint.py`
- Modify: `world/v3/recreation.py`
- Modify: `world/v3/persistence.py`
- Modify: `world/v3/worker.py`
- Modify: `world/v3/projections.py`
- Modify: `world/v3/awareness.py`
- Modify: `world/knowledge/contracts.py`
- Modify: `world/v3/narrator_contract.py`
- Modify: `world/v3/presentation.py`
- Test: `world/v3/test_recreation_reading.py`
- Test: `world/v3/tests.py`

**Interfaces:**
- `V3RecreationEpisode` records an `activity_code`, target `location`, travel deadline, activity start and activity deadline. Existing rows migrate as `watch_tv` episodes with their original target and times.
- `begin_recreation_episode(run, person, choice, option)` validates owner, knowledge, access, location offering, pressure, active journeys and exact saved route before persisting one TV or reading episode.
- `settle_recreation_episode(run, episode, at)` settles arrival or activity completion at the saved due time and applies the selected activity's effect only on completion.

- [x] **Step 1: Add failure-first reading lifecycle tests** for a local read, a trip to a public place, and a replaced worker settling the saved activity deadline once.
- [x] **Step 2: Add and verify an additive, data-preserving migration** that renames room/watch fields to location/activity fields, sets preexisting episodes to `watch_tv`, and adds a reading-active status.
- [x] **Step 3: Generalize episode creation and settlement** using declared `ActivityDefinition` duration and effect, retaining existing TV events and completion semantics.
- [x] **Step 4: Derive reading travel and activity timers from persisted episode state** and settle each exact phase once across replacement.
- [x] **Step 5: Update person/run projections** to expose the active activity, target location and deadline, and the latest activity-specific outcome.
- [x] **Step 6: Record idempotent source-linked passive observations** of reading starts/completions by visible co-present people in lobby/lounge, without waking them or creating interaction; private-room reading has no bystander.

### Task 3: Offer and revalidate voluntary reading choices

**Files:**
- Modify: `world/v3/choices.py`
- Modify: `world/v3/recreation.py`
- Modify: `world/v3/persistence.py`
- Test: `world/v3/test_recreation_reading.py`
- Test: `world/v3/tests.py`

**Interfaces:**
- Reading choices use `DecisionOption` with kind `recreation_reading`, activity `read`, a stable location-specific ID, current origin and saved route/duration.
- `freeze_guest_choice` offers each known, currently accessible, reachable allowed reading place alongside existing recreation and pressure choices.

- [x] **Step 1: Verify a new positive reading choice test fails** before implementing the option path.
- [x] **Step 2: Offer room, lobby, and lounge choices** only for definition 13, when recreation is due and no conflicting personal activity is active.
- [x] **Step 3: Revalidate pressure, definition, guest role, saved owner knowledge, destination whitelist, access, read offering, route and journey conflicts on acceptance.** Reject restaurant and unassigned-room destinations even if a forged packet names them.
- [x] **Step 4: Wire reading through the same exclusive durable episode path as TV** and let the existing choice/defer flow remain voluntary.
- [x] **Step 5: Exercise the failure-first negative cases** for restaurant access while open/closed, unknown lounge, inaccessible destination, changed route and competing journey.

### Task 4: Recovery, interruption, and closeout

**Files:**
- Modify: `world/v3/choices.py`
- Modify: `world/v3/recreation.py`
- Modify: `world/v3/persistence.py`
- Modify: `.agents/roadmaps/version-three/roadmap.md`
- Modify: `.agents/roadmaps/version-two/feature-map.md`
- Modify: `docs/decisions/0060-v3-durable-run-runtime-and-guest-pressure.md`
- Modify: `docs/decisions/0081-v3-guest-in-room-tv-recreation.md`
- Modify: `docs/decisions/0083-v3-guest-recreation-pressure-growth.md`
- Modify: `docs/decisions/README.md`
- Create: `docs/decisions/0084-v3-voluntary-guest-reading.md`
- Remove: `.agents/plans/v3-guest-recreation-pressure-growth.md`

- [x] **Step 1: Interrupt active assigned-room reading when the guest answers housekeeping**, preserving the owner response and applying no reading effect; keep public reading uninterrupted by unrelated co-presence.
- [x] **Step 2: Test person-scoped start, completion and interruption history**, including causal choice IDs, target location, exact times, passive shared-place observations and no social-interaction event.
- [x] **Step 3: Verify migration preservation and definition 11/12 TV behavior** along with v13 reading and restaurant exclusion.
- [x] **Step 4: Update ADR links, feature disposition and the Stage 5 roadmap** to reflect merged PR #427 and this reading slice; retire the fully delivered recreation-pressure plan because its accepted decision and implementation are already in the successor base.
- [x] **Step 5: Run focused and required checks, review the final change against ADR-0008, ADR-0011, ADR-0012, ADR-0060, ADR-0081, ADR-0083 and ADR-0084, obtain fresh exact-head review, integrate, and verify the local MCP target and schema.**

### Task 5: Keep active recreation choice availability coherent

**Files:**
- Modify: `world/v3/choices.py`
- Modify: `world/v3/worker.py`
- Test: `world/v3/test_recreation_reading.py`

**Interfaces:**
- `next_choice_available(run)` and `_guest_choice_due(person, run)` must not advertise or dispatch ordinary guest pressure choices while a durable recreation episode is travelling, watching, or reading.
- An active housekeeping visit remains a valid reason to offer the existing guest response that interrupts stationary assigned-room recreation; it does not interrupt travel to another reading place.

- [x] **Step 1: Cover pressure and housekeeping eligibility** during active reading, including an overlapping housekeeping visit during travel and the existing stationary interruption.
- [x] **Step 2: Verify the tests distinguish active recreation from ordinary due pressure choices and travel from stationary interruption.**
- [x] **Step 3: Suppress ordinary pressure and travelling-housekeeping availability** in `next_choice_available` and `_guest_choice_due`, preserving stationary housekeeping interruption.
- [x] **Step 4: Confirm active recreation reaches its saved arrival while overlapping housekeeping is pending, and stationary interruption remains available.**
- [x] **Step 5: Update the Stage 5 roadmap with the live observation and the fixed availability/resolution mismatch; keep its single-Run limitations explicit.**

## Stop Conditions

- Stop if reading-place knowledge or access cannot be verified from existing owner-scoped evidence and scenario offerings without exposing unrelated private state.
- Stop if enforcing seats requires a new hotel-wide allocation system; do not model a capacity that is not mechanically enforced.
- Stop if preserving old TV episodes requires dropping or rewriting outcome history.
- Stop if restaurant reading cannot be explicitly excluded while leaving meal travel and service choices intact.
