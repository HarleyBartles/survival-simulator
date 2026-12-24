# First-Hotel Hydration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a v3 first-hotel thirst journey in which a person notices their own thirst, chooses an eligible local drink or a feasible trip to a water source they know, and receives the effect only after drinking completes.

**Architecture:** Adapt the accepted plentiful-water, five-second local drink, and personally-known reachable-source contracts to v3's single fenced Run worker and SQL-authoritative domain state. V3 persists the declared Run start directly and has no pre-start bootstrap phase: version-2 hydration starts at thirst zero at the declared simulation time, with no synthesized prior drinks or learned-source experiences. Version-2 first-hotel creation offers tap water in each existing indoor location. At the declared start, each person knows offered sources only at locations whose existing `Location.known_to_roles` includes their role; owner-scoped, event-linked Evidence makes that scenario knowledge explicit to the existing typed travel validator. This baseline scenario knowledge is distinct from prior personal experience. Do not infer knowledge from mere offering or from a mutable current location; access remains a separate check. Keep thirst profile and timer boundaries in the pressure domain, water travel and drink deadlines in a v3 water operation, choice feasibility in the existing typed packet validator, and causal personal experience in source-linked events and evidence. Activate the new behavior only for newly created `first_hotel` definition version 2 Runs; version 1 and unversioned Runs retain their existing advancement behavior.

The current v3 packet builder has an unfinished phase-aware envelope: it labels flat action alternatives as competing, but ADR-0049 requires the new packet lifecycle to select deduplicated intentions before actions. Water is its first proving case. New guest/staff personal pressure packets offer one `IntentionChoiceOption` per feasible intention, persist selection under the Run lock, then freeze a separately validated action packet from current state. A singleton intention is internally applied through the same durable transition and causal event without a provider call. `Person.intention` carries the selected goal across water travel and arrival; clear it only when the goal completes or is deliberately deferred or abandoned. Action packets link to the committed intention event. Historical packet versions retain their saved joint-choice meaning.

The phased lifecycle applies to newly created Runs whose saved first-hotel definition is version 2. New choices on version-1 and unversioned Runs keep the existing single/competing packet and direct-action behavior; a persisted v2 intention still resumes its action phase after worker recovery.

**Tech Stack:** Django, MySQL, Pydantic decision packets, SimPy, v3 domain services and React projections.

**Execution Strategy:** `executing-plans` - inline implementation keeps the tightly coupled profile, pressure, operation, recovery and packet contract in one owner session; use a fresh independent read-only reviewer for the exact final diff.

**Spec:** [ADR-0049](../../docs/decisions/0049-composable-intention-and-action-decisions.md), [ADR-0058](../../docs/decisions/0058-domain-owned-operations-in-run-simpy-runtime.md), [ADR-0060](../../docs/decisions/0060-v3-durable-run-runtime-and-guest-pressure.md), [ADR-0069](../../docs/decisions/0069-v3-durable-pause-resume.md), [ordinary water and reaching water](../../docs/v2/meal-service-design.md#ordinary-water), and v3 roadmap capability #5.

## Global Constraints

- Use integer simulated seconds and exact remainder arithmetic for pressure growth.
- A local drink takes five simulated seconds; only its successful completion reduces normalized thirst to zero.
- Travel does not reduce thirst. Arrival opens a fresh local choice.
- A remote source must be an offered source supported by this person's scenario knowledge or owner-linked completed-drink evidence, with separately verified current access and route.
- Version-2 first-hotel water offering is explicit in each indoor Location's existing `activities` JSON. Scenario source knowledge is established at creation only for offered locations whose existing `known_to_roles` includes the person's role; each fact is linked to a person-scoped baseline scenario event and passes the existing typed evidence ID/event-sequence contract. Roles do not learn sources in locations not listed as known to them.
- V3 has no pre-start bootstrap; the version-2 start declares people at thirst zero and creates no prior drink history or learned-source experience. Baseline knowledge of scenario-offered sources is established at the declared start and remains distinct from personal experience.
- Keep SQL as durable authority and use the existing Run-first lock, fencing, command receipt, event and worker-reconstruction protocols.
- Do not infer owner knowledge from another person's evidence or expose another person's private needs, evidence or location.
- Do not add water inventory, outages, queues, staffed service, social drinks, broad needs, recreation or calibration claims.
- Existing v3 Runs without version-2 hydration state remain readable and do not receive a thirst profile or new pressure behavior by backfill.

## Review Focus

- A version-1 or unversioned Run advances without receiving new thirst growth or decisions.
- A new version-2 Run starts at its declared simulation time with zero thirst and no synthesized prior drink event or completed-drink Evidence; scenario-source Evidence is baseline knowledge, not prior experience.
- An offered but unknown remote source, foreign owner's evidence, inaccessible destination or disconnected route cannot produce a travel choice.
- A person already at an offered source can drink locally without a travel step; travel alone never changes thirst.
- Thirst continues to grow during sleep but does not wake a sleeping person; a due choice becomes available after sleep settles.
- Exact-boundary drink completion, pressure growth, pause/end and replacement-worker recovery commit once with the original deadlines and causal source.

## Task 1: Version the new first-hotel hydration behavior

**Files:**
- Modify: `world/scenarios/catalog.py`
- Modify: `world/v3/hotel.py`
- Modify: `world/v3/persistence.py`
- Modify: `world/v3/projections.py`
- Test: scenario catalog and v3 creation/projection tests
- Modify: `docs/decisions/0054-curated-versioned-scenario-definitions.md`
- Modify: `docs/decisions/README.md` only if a new ADR is required by the settled source-knowledge or versioning choice
- Modify: `.agents/roadmaps/version-two/feature-map.md`
- Modify: `.agents/roadmaps/version-three/roadmap.md`

**Interfaces:** New public first-hotel setup advertises definition version `2`; public creation persists its version-2 manifest. Version 2 adds `drink_water` to existing indoor Location offerings and seeds each person's owner Evidence for the offered locations named by `known_to_roles`, linked to one owner-scoped baseline scenario event. Existing saved version-1 and null manifests are preserved and projected unchanged. A single helper decides whether a Run has the hydration-capable first-hotel manifest; domain code must not infer enablement from mutable current catalog defaults.

- [ ] Add a creation test that proves version 2 offers water at existing indoor locations and creates owner-scoped source Evidence only where the Location's `known_to_roles` includes the person's role. Assert the evidence links to one baseline event for that person, that a staff-only source stays unknown to a guest, that the Run starts at its declared time without prior drink events or completed-drink Evidence, and that version-1/null Runs receive no water offering or source Evidence.
- [ ] Run the test and confirm the current setup does not persist owner-scoped scenario water-source knowledge.
- [ ] Implement source-knowledge initialization through the existing event/evidence boundary and keep each person's starting knowledge independent.

- [ ] Write a creation/projection test proving new product Runs pin version 2 and old version-1 and null manifests remain unchanged.
- [ ] Run those tests and confirm they fail because the v2 definition is absent and hydration capability is not resolved from saved Run identity.
- [ ] Implement and test saved-manifest capability resolution without changing existing Run rows.
- [ ] Update scenario decision and feature disposition to distinguish new version-2 behavior from preserved version-1 Runs; add an ADR only if the source knowledge or operation contract is a new durable architecture decision not already covered by ADR-0049/0058/0060.

## Task 2: Persist and schedule version-2 thirst pressure

**Files:**
- Create: `world/v3/thirst.py`
- Modify: `world/models.py`
- Create: forward Django migration for nullable version-2 thirst growth remainder
- Modify: `world/v3/persistence.py`
- Modify: `world/v3/runtime.py`
- Modify: `world/v3/worker.py`
- Modify: v3 pressure choice and boundary tests in `world/v3/tests.py`

**Interfaces:** `world.v3.thirst` owns the fixed `0.06000` normalized thirst growth per simulated hour, threshold `0.250`, integer-remainder `grow_thirst`, first-second threshold calculation, due checks and timer projection. Add `thirst_growth_remainder` to `Person` with a valid bounded remainder constraint. New version-2 people start at thirst `0` and remainder zero at the declared Run start; the system does not synthesize pre-start pressure growth or drink history. Version-1 and unversioned people do not acquire active growth. Runtime timer collections and snapshots gain a thirst timer parallel to existing hunger/fatigue timers.

- [ ] Add failure-first arithmetic tests for split versus single advances, saturation, exact threshold second, and invalid negative elapsed time.
- [ ] Add a version-gating test that shows only version-2 people get thirst timers and that sleeping people grow thirst without receiving a wake timer.
- [ ] Add model/migration tests for nullable historical state and the remainder range.
- [ ] Run each new test and confirm it fails against the current version-1-only implementation.
- [ ] Implement profile storage, exact growth, boundary commit and SQL snapshot reconstruction; update SimPy timers only after persisted state is committed.
- [ ] Prove a mutation that suppresses thirst growth or changes split-advance arithmetic makes the corresponding behavioral test fail, then restore it.

## Task 3: Freeze feasible local and travel choices

**Files:**
- Modify: `world/v3/choices.py`
- Modify: `world/codex.py`
- Modify: `world/v3/narrator_contract.py` only if the existing typed packet fields are insufficient
- Test: v3 choice and packet-validation tests

**Interfaces:** Compose guest/staff pressure candidates through ADR-0049's intention then action phases. Deduplicate candidate intentions before provider selection, independent of the number of water sources or other actions. Use one `IntentionName.QUENCH_THIRST` goal for local drinking and remote water travel; local/remote actions carry the existing source evidence ID, source event sequence, route legs and route time. The evidence source is either the person's version-2 scenario-source fact from Task 1 or their own completed-drink evidence. Freeze only owner-scoped evidence; independently reject stale, foreign, unoffered, inaccessible, or route-inconsistent metadata at apply time. Staff with due accepted work may drink only under the existing typed `may_precede_due_work` rule and must receive duty review at drink completion.

An intention phase contains only typed intention candidates and each candidate's feasible action IDs. Applying a provider-selected intention or internally applying a singleton selection commits the intention and causal event before freezing the action phase at the same simulation time. The action phase includes only actions matching the persisted active intention and references the intention event as its predecessor. Water travel preserves the active thirst intention; arrival opens a fresh action phase at the destination, and completed drinking clears it.

- [ ] Add failing choice tests for local offer, no local offer, reachable source backed by the person's baseline scenario evidence, reachable source learned from the person's own completed drink, unknown/foreign evidence, inaccessible or disconnected source, and a remote option whose metadata does not match the route.
- [ ] Add packet tests proving current v3 validation rejects forged water-travel metadata and never makes the local drink action remote.
- [ ] Prove that multiple action targets produce one deduplicated thirst intention candidate, that provider-selected and singleton intentions commit before the action phase, and that the action packet references the selected intention event at the same simulation time.
- [ ] Prove water travel preserves the selected thirst intention through arrival and local drinking, then clears it only on completed drink; historical packet versions keep their original joint-choice validation.
- [ ] Run new tests and confirm the current v3 packet/choice path cannot express the eligible water choices.
- [ ] Implement frozen choices and engine-owned prerequisite revalidation using existing route/access/source contracts; do not duplicate route or Codex policy.
- [ ] Prove a mutation that accepts foreign source evidence or grants a remote drink effect fails the corresponding negative test, then restore it.

## Task 4: Persist travel, local drinking and owner experience

**Files:**
- Create: `world/v3/water.py`
- Modify: `world/models.py`
- Create: forward Django migration for `V3WaterJourney`
- Modify: `world/v3/worker.py`
- Modify: `world/v3/persistence.py`
- Modify: `world/v3/projections.py`
- Test: v3 water journey, person history and projection tests

**Interfaces:** Add one durable `V3WaterJourney` owned by one person/Run and originating frozen choice. Persist source location, route, route index, travel deadline, five-second drink deadline, status and active-person uniqueness. The water domain owns begin travel, arrive, begin local drink, complete drink and interruption/failure transitions. Use `world.v3.events.append_event` for the owner-scoped chosen/travelled/drank causal chain; on completion create owner-linked `Evidence` for the source fact with the exact completion event sequence. Expose only the person's current water operation and latest bounded personal outcome in existing projections.

- [ ] Add failing lifecycle tests proving travel has no thirst effect, arrival opens a fresh local choice, and only five-second completion clears thirst and creates one linked event/evidence record.
- [ ] Add negative tests for cross-Run/person choice IDs, invalid route/source and duplicate completion.
- [ ] Run the new tests and confirm the v3 implementation has no durable water operation.
- [ ] Implement SQL-owned transitions with Run-first locking, stable causal links, owner evidence and exact-once effects.
- [ ] Prove a mutation that clears thirst on travel arrival (or completes the same drink twice) fails the intended test, then restore it.

## Task 5: Integrate worker recovery and observation boundaries

**Files:**
- Modify: `world/v3/worker.py`
- Modify: `world/v3/persistence.py`
- Modify: `world/v3/runtime.py`
- Modify: `world/v3/tests.py`

**Interfaces:** Travel and drink deadlines participate in `advance_one` and the Run-locked runtime snapshot. At a boundary tied with an observation end, due water operation and thirst effects commit once before the Run pauses, matching ADR-0069. Replacement workers rebuild only from committed SQL state and never replay elapsed pressure growth or a completed drink.

- [ ] Add MySQL independent-connection coverage for worker replacement during travel and during the five-second drink.
- [ ] Assert that the replacement keeps the original deadline, applies the drink once, creates one completion event/evidence fact, preserves unrelated historical facts, and pauses exactly at an inclusive observation end.
- [ ] Assert stale-owner and duplicate command attempts cannot repeat state, time or history changes.
- [ ] Run the focused recovery tests against the owner-isolated MySQL test database; report setup failure separately from behavioral failure.

## Task 6: Verify live behavior and close durable contracts

**Files:**
- Modify: `docs/v2/simulation-invariants.md` only for a genuinely shared invariant change
- Modify: `docs/decisions/0049-composable-intention-and-action-decisions.md` only if implementation exposes a contract gap
- Modify: `.agents/roadmaps/version-two/feature-map.md`
- Modify: `.agents/roadmaps/version-three/roadmap.md`
- Modify: `docs/api/openapi.yaml` only if a public request/response shape changes

**Interfaces:** There are no new public endpoints. The existing person/run projections report thirst and current water journey truthfully. Complete at least one scripted full source-to-drink path and a local-provider live run with a version-2 first-hotel Run; distinguish mechanics from provider choice and make no preference/calibration claim. Preserve a v1 Run as a negative compatibility control.

- [ ] Run focused Django/MySQL, migration, frontend projection and type checks selected from the actual diff.
- [ ] Run one representative scripted journey with a source trip and one local-provider Run that can reach a thirsty choice; record start, exact simulation endpoint, Run revision, choice, outcome, provider/fallback and limitations outside tracked code.
- [ ] Confirm `/api/health/` reports `schema: current`, inspect person and event history, and verify version-1 historical reads/advance semantics are unchanged.
- [ ] Review the final diff against ADR-0049, ADR-0058, ADR-0060 and ADR-0069; obtain fresh independent whole-change review and required exact-head checks before integration.

## Stop Conditions

- Stop if the saved Run manifest cannot distinguish version-1 behavior from newly enabled hydration without inferring state from current catalog defaults.
- Stop if current owner-scoped evidence cannot establish source knowledge without leaking another person's experience; propose a durable record change before implementing a workaround.
- Stop if worker reconstruction cannot restore route/deadline/owner state from committed SQL or a same-time operation cannot be ordered with the observation-end boundary under ADR-0069.
- Stop before adding outage, stock, queue, new water sources, calibration or broader needs; those are outside this capability.

## Ownership Seams

- `world/v3/thirst.py`: pressure rates, remainder arithmetic, threshold and timer derivation.
- `world/v3/water.py`: water operation eligibility, durable route/drink state, access, outcomes and causal owner evidence.
- `world/v3/choices.py` and `world/codex.py`: typed person options and choice validation.
- `world/v3/persistence.py`, `runtime.py`, and `worker.py`: coherent reconstruction, one Run clock and fenced boundary commits.
- `world/v3/projections.py`: truthful current and bounded person history views.
- Scenario catalog, ADRs, feature map and v3 roadmap: versioned product contract and delivery disposition.
