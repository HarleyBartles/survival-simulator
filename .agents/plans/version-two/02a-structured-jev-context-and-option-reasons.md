# Plan 02a: Structured Jev context and grounded option descriptions

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task.

**Goal:** Make Jev receive a structured person-centred state and a concise description of why each engine-eligible option fits the current situation.

**Architecture:** Keep simulation eligibility and execution in the engine. Send Pydantic's JSON-mode packet state as an object, including canonical codex meanings for normalized pressure and simulation time, and map each stable option ID to its label, existing eligibility reason, setting and estimated simulated duration. Remove duplicate top-level pressure values so the person's need scalars have one packet source. Keep provider network calls and answer validation unchanged.

**Tech Stack:** Python 3.12, Django 6.1, Pydantic 2.14, TypeSafe System One API, OpenRouter Decisions API, MySQL.

**Spec:** `docs/v2/codex-and-personal-knowledge-design.md`; governing constraints in `docs/v2/simulation-invariants.md` and ADR-0017.

**Execution Strategy:** `executing-plans` - packet construction, API encoding, versioning and provider evidence are one tightly coupled contract; an inline sequential implementation and focused wire-shape tests avoid unnecessary implementation handoffs.

## Global Constraints

- The engine alone determines physical feasibility, time, access, resources and outcomes.
- Jev chooses only among frozen engine-eligible options, using the person's state and known information.
- Unknown world facts must not enter the person-centred state or criteria.
- Simulation time is logical time and is not affected by provider latency.
- Packet contract name and numeric version are centralized in `world/codex.py`; the version appears once and unsupported packet versions remain rejected.
- No new package is added; reuse Pydantic and the existing provider boundary.
- Existing local runs are disposable; no old-run compatibility is required.

## Review Focus

- The direct TypeSafe and OpenRouter routes receive the same structured `state` object and criteria strings; test each route through the captured transport.
- Option rationale survives provider encoding and remains tied to the frozen option ID; assert this in the fake transport body.
- Person-specific known facts remain the only evidence sent in the captured request; existing `world.test_rules` coverage proves another person's evidence is excluded before packet construction.
- Removing duplicate `pressures` does not change scripted selection; cover high hunger and recreation competing across the offered options.

---

### Task 1: Make the frozen packet's pressure source unambiguous

**Files:**
- Modify: `world/codex.py`
- Modify: `world/rules.py`
- Modify: `world/decision.py`
- Test: `world/test_rules.py`
- Test: `world/test_decision.py`

**Interfaces:**
- `PersonState.needs` remains the single mapping of normalized pressure scalars for this packet revision.
- Remove `DecisionPacket.pressures`; `ScriptedProvider` reads `packet.person.needs`.
- Keep `CONTRACT_ID` stable and unversioned; set the sole numeric `CONTRACT_VERSION` to 3.
- Keep `DecisionPacket` option IDs and `ChoiceAnswer` shape unchanged.

- [x] **Step 1: Add a behavioral test for a valid packet with one pressure source**

Create a packet with hunger `0.7` and an eat option, without a top-level `pressures` argument. Assert the packet accepts it and scripted selection chooses the eat option from `person.needs`. Add a second offered option and packet where recreation is greatest and assert the recreation option is selected. Add a negative test that an otherwise valid packet at contract revision 2 is rejected.

- [x] **Step 2: Run the focused tests and confirm the old contract rejects the new packet**

Run: `& 'Z:\_agent-scratch\survival-simulator\v2-validation-venv\Scripts\python.exe' manage.py test world.test_rules world.test_decision --keepdb`

Expected before implementation: the new packet fails because the old `DecisionPacket` requires duplicate top-level pressure values; the stale-revision negative assertion also fails because revision 2 is still accepted.

- [x] **Step 3: Remove duplicate field, version the contract once, and update scripted decision logic**

Delete the `pressures` field from `DecisionPacket`, remove its construction in `build_packet`, and change `ScriptedProvider` to rank `packet.person.needs`. In `world/codex.py`, remove the embedded `-v2` suffix from `CONTRACT_ID` and increment `CONTRACT_VERSION` from 2 to 3. Keep the stable contract identity and changing numeric revision separate. Do not alter option ordering or mechanics.

- [x] **Step 4: Run focused tests**

Run: `& 'Z:\_agent-scratch\survival-simulator\v2-validation-venv\Scripts\python.exe' manage.py test world.test_rules world.test_decision --keepdb`

Expected: all focused tests pass.

### Task 2: Send structured state and grounded option criteria

**Files:**
- Modify: `world/decision.py`
- Test: `world/test_decision.py`

**Interfaces:**
- `JevProvider.choose(packet: DecisionPacket)` sends `packet.model_dump(mode="json", exclude={"options"})` as a JSON object in `state`.
- Each `criteria[option.id]` remains a string and contains the option label, `reason`, setting meaning when present, and estimated duration in simulated seconds.
- The option ID remains the opaque answer key; do not add internal target IDs to criterion prose.

- [x] **Step 1: Strengthen provider-wire tests**

For both `typesafe` and `openrouter`, capture the request body and assert `state` is an object containing the packet contract, canonical `terms`, person, pressure definitions and packet's owner-scoped `known_facts`. Assert the pressure term explains the normalized 0-to-1 scale and the simulation-time term defines seconds from Day 1 midnight (including that 64,800 seconds means 18:00). Assert `state` has no `options` or duplicate `pressures` member. Assert each criterion explains its label, eligibility reason, setting and simulated duration. Existing `world.test_rules` coverage proves another person's evidence is excluded before packet construction.

- [x] **Step 2: Run the focused provider tests and confirm the current wire shape fails**

Run: `& 'Z:\_agent-scratch\survival-simulator\v2-validation-venv\Scripts\python.exe' manage.py test world.test_decision --keepdb`

Expected before implementation: `state` is a string, and criteria contain only labels.

- [x] **Step 3: Encode the typed state object and criterion description**

Serialize the frozen packet with Pydantic JSON mode into `state`. Add the canonical `CODEX` dictionary to the packet once, with explicit normalized pressure endpoints and simulation-time units. Build each criterion from the frozen option label and reason, add setting meaning from the packet's setting definitions when available, and include the estimated simulated duration. Keep stable IDs, answer validation, probability validation, retry handling, context-size guard and recorded provider evidence.

- [x] **Step 4: Run focused provider tests**

Run: `& 'Z:\_agent-scratch\survival-simulator\v2-validation-venv\Scripts\python.exe' manage.py test world.test_decision --keepdb`

Expected: both routes pass the captured-wire assertions and invalid option answers remain rejected.

### Task 3: Align the codex, ADR, roadmap and feature map

**Files:**
- Modify: `docs/v2/codex-and-personal-knowledge-design.md`
- Modify: `docs/v2/feature-map.md`
- Modify: `docs/v2/first-version-audit.md`
- Modify: `docs/v2/roadmap.md`
- Modify: `.agents/plans/version-two/00-import-baseline-and-invariants.md`
- Modify: `.agents/plans/version-two/01-boundary-completeness-and-decision-recovery.md`
- Create: `docs/decisions/0017-structured-jev-state-and-grounded-option-criteria.md`
- Modify: `docs/decisions/README.md`
- Modify: this plan

- [x] **Step 1: Record the accepted provider contract decision**

Add ADR-0017 amending ADR-0002. Record the alternatives of JSON-as-text versus structured state, and labels-only versus grounded criteria. Choose structured object state and concise option descriptions while keeping hard feasibility and execution rules in code.

- [x] **Step 2: Close merged Stage 0 and Stage 1 records**

Mark Plans 00 and 01 complete on v2 commit `d5f2aef`, PR #44. Update the audit and feature map to distinguish proven same-time scheduling, atomic freeze rollback and terminal status from unproven process-kill/replay and broader no-unnecessary-wakeup behavior.

- [x] **Step 3: Set the next roadmap status**

Mark Stage 0 and the bounded Stage 1 complete. Split the next work into packet-context fidelity (this plan), codex/activity eligibility semantics, and personal-knowledge lifecycle; keep bootstrap and later hotel work after these foundations. Link the plan and ADR from the design and roadmap.

### Task 4: Validate and publish

**Files:**
- Verify: changed Python source, tests, docs and ADR index.

- [x] **Step 1: Run backend and frontend validation**

Run backend: `& 'Z:\_agent-scratch\survival-simulator\v2-validation-venv\Scripts\python.exe' manage.py test world --keepdb`.

Run frontend: `npm run lint` and `npm run build` from `frontend` because the codex endpoint is consumed by the React viewer. Record only actual existing warnings, not output receipts.

- [x] **Step 2: Check repository hygiene**

Run `git diff --check`; confirm no local `.env`, database, generated output or unrelated formatter changes are included.

- [ ] **Step 3: Update PR and request fresh independent review**

Open or update a PR into `codex/version-2-simpy`. The reviewer checks the exact head against ADR-0017 and the simulation invariants. Merge only after the fresh review is green and any required checks report green; fast-forward the v2 checkout afterward.
