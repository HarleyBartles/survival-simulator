# Plan 05b: Grounded intention and activity choice

**Architecture:** One typed decision option pairs a broad intention with its concrete first activity. The engine constructs only pressure-supported pairs at declared, reachable, access-permitted and known locations. Jev chooses one pair from the frozen person packet; the deterministic engine stores the purpose and executes the selected activity. Bootstrap uses the same pair definitions with its existing per-person seed stream, without Jev.

**Tech Stack:** Django, MySQL, SimPy, Pydantic catalog models, React; no new dependency.

**Spec:** [V2 invariants](../../docs/v2/simulation-invariants.md), [feature map](../../docs/v2/feature-map.md), [roadmap Stage 5b](../../docs/v2/roadmap.md), [ADR-0021](../../docs/decisions/0021-choose-intention-and-first-activity-together.md), and the historical intention design at `.agents/specs/intentions-activities-and-travel.md` as background only.

**Execution Strategy:** Inline on `codex/v2-grounded-intentions`. The catalog, frozen packet, rules, service application and bootstrap share the same option schema and persistence semantics; one continuous implementation pass reduces contract drift. Commit this plan before code, then implement in dependency order and publish one PR into `codex/version-2-simpy` for fresh exact-head review.

**Global Constraints:** Preserve engine-owned eligibility and mechanics, person-owned knowledge, logical time, frozen choice inputs, seeded RNG ownership, deterministic event ordering, activity/resource semantics, and replay evidence. No old-run compatibility is required; do not add tests that only lock code shape. Prove negative eligibility checks can fail for their intended reason. Do not add general-purpose planning or retry rules.

**Review Focus:** Can every pair be explained by this person's pressure, known location, access and declared activity? Are unsupported purposes absent? Is intention distinct from action label and completion? Is bootstrap still seeded, deterministic and causal? Does Jev still receive one frozen choice with all scale meanings and cannot invent an option?

## Goal

Represent a person's broad purpose separately from the activity they use to pursue it. When a decision is due, let the engine generate only feasible intention/activity pairs grounded in that person's current pressure and accessible offerings, and let one Jev choice select the pair. Record the selected purpose with the activity and bootstrap history so the reason for the action remains inspectable.

## Current code evidence

- `Person.intention` and `PersonState.intention` are free-text fields. `world/services.py::_apply_boundary` stores `selected.label`, so the current value repeats the concrete action label and is not a broad goal.
- `world/rules.py::build_options` checks only pressure threshold, declared activity, role/party access and graph reachability. It does not distinguish known locations from locations a person could physically access. `DecisionOption` has an activity code and reason, but no intention code.
- `ActivityDefinition` and its Pydantic catalog in `world/codex.py` already define pressure association, completion and ongoing effects, duration and labels. Pressure calculation and integration are now shared after PR #54.
- At plan start, bootstrap in `world/bootstrap.py` used `build_options` and seeded weighted choices, but choice events recorded only the activity. It attached a public-location offer map during generation, but that fact was not persisted into live state. Ordinary routines stop at the storm boundary; no active SimPy process is serialized into the live run.
- `world/decision.py` sends one `choice` question per frozen person packet and validates the selected option ID. The packet contract version and bootstrap ruleset identity each have one source of truth.
- The current hotel has five staff and no full duty/task model. This plan does not introduce staff duties, service queues, infection, or a general-purpose planner.

## Decision and scope

- Use a small typed intention catalog, with each current intention tied to one existing pressure domain and a plain-language purpose. The initial catalog may express food, drink, rest, recreation and perceived danger; it must not add a purpose for which the engine has no grounded activity.
- A decision option is a concrete pair: `intention_code` plus one declared `activity_code` at a reachable, known and access-permitted location. Multiple activities/settings may pursue the same purpose. Preserve each pair's existing eligibility reason and duration.
- With no active intention, offer eligible pairs across the person's currently threshold-eligible pressures. Jev chooses both the purpose and first activity in that one call. If an active intention exists, include it in the packet as current context; the engine still derives feasible pairs from current pressures and options, and a new selected pair may change the purpose when another grounded need is relevant. Do not force continuation when a person's state no longer supports it.
- When an activity completes, clear the active intention only if its corresponding pressure is now below its defined offer threshold; otherwise retain it until a later choice or material state change. An interrupted activity does not apply its completion effect. Do not add a second paused-intention slot in this slice.
- During bootstrap, use the existing per-person seeded RNG to choose from the same typed pair representation. Record the intention code, activity, eligible alternatives and selection basis on the existing causal choice event. Carry the selected purpose while its pressure remains supported; after completion, record its causal completion or clear it at the 18:00 handoff if unsupported. Preserve RNG stream ownership, event order and need progression. The day-outing routine opportunity remains bootstrap-only, is separately typed and recorded from catalogued activity pairs, and carries a recreation intention only when recreation pressure meets threshold; it is not a live hotel activity offering. Update the centralized bootstrap ruleset identity because the generated choice history and handoff state change.
- Add no generalized requirement language or separate rules package. Keep the existing typed Pydantic catalog and deterministic eligibility function; introduce shared definitions only where they eliminate a duplicate or ambiguous meaning. Represent static hotel knowledge explicitly: guests know public areas and their assigned room; staff know public areas and their assigned work spaces. Keep this separate from physical access. Do not infer knowledge of transient occupancy, locked doors, unseen resources or private spaces, and do not claim that dynamic owner-scoped location beliefs are solved here.
- Keep provider latency outside simulation time and leave one decision per person/frozen boundary. Existing ScriptedProvider behavior may be updated to read the typed purpose/pressure association, but it remains a deterministic test policy, not a behavioral benchmark.

## Architecture and ADR

ADR-0021 records the accepted direction: when a decision is due and purpose and first activity can be evaluated from the same frozen person-state packet, represent them as one typed option pair and ask Jev once. Record why the engine made each pair eligible. Retain the existing boundary for cases that genuinely depend on information produced by an earlier choice; a second call is allowed only after such a state dependency, not just to split goal selection from activity selection. The ADR and its index are already in this branch.

This complements ADR-0002, ADR-0017 and ADR-0018. It does not settle generic activity failure/recovery, service queues, role duties, detailed location knowledge, relationships, family behavior or the future activity requirement library.

## Files and responsibilities

- `docs/decisions/0021-choose-intention-and-first-activity-together.md` and `docs/decisions/README.md`: retain the accepted and indexed durable one-choice pair contract already in this branch.
- `world/codex.py`: add typed intention IDs/definitions, link an intention to its pressure semantics, add `intention_code` to `DecisionOption`, and include relevant definitions in the frozen packet. Keep the canonical choice contract version centralized and bump it once for the packet shape/meaning change.
- `world/views.py` and `world/services.py`: expose the intention catalog from the codex endpoint and serialize both the stored intention code and its human-readable label from the same definition.
- `world/models.py`, `world/scenario.py`, `world/codex.py`, `world/rules.py`: persist each person's static `known_location_codes` and serialize them in `PersonState`; derive public locations from `Location.known_to_roles` and add the person's own room or assigned work post. Carry current route reachability separately from personal knowledge and physical access. Generate pairs only from pressure-supported activities in locations declared known, reachable and access-permitted. Include a reason naming the supporting pressure and offering; keep known location, reachability and access as separate checks. Reject unknown catalog values clearly. Bump the centralized bootstrap ruleset identity because these eligibility changes can alter generated prehistory.
- `world/engine.py` and `world/services.py`: carry intention codes in semantic snapshots, clear an intention mechanically when its associated pressure falls below threshold after activity completion, and persist the result with the same atomic boundary update. Record intention completion alongside the causal activity outcome.
- `world/services.py`: persist the selected intention code rather than the display label; load and save it through snapshots; record prior and selected intention plus activity in the causal decision event.
- `world/decision.py`: describe the pair semantics to Jev and keep option-ID validation against the frozen packet. Update the deterministic ScriptedProvider using the typed pair definitions.
- `frontend/src/App.jsx`: display the broad intention label separately from the current activity/location and retain the stored intention code for inspection/debug detail.
- `world/bootstrap.py` and `world/scenario.py`: use the same pair shape with seeded weighted selection, persist the handoff intention when still pressure-supported, and include intention in bootstrap choice history. Bump the centralized bootstrap ruleset identity once because the recorded generated history shape changes.
- `world/test_rules.py`, `world/test_decision.py`, `world/test_bootstrap.py`, `world/test_services.py`, and `world/test_api.py`: cover eligibility/suppression, pair serialization, exact selected purpose persistence, completion and interruption, bootstrap determinism and the 18:00 handoff through behavior.
- `docs/v2/feature-map.md`, `docs/v2/roadmap.md`, and `.agents/plans/version-two/05a-pressure-progression-and-activity-rates.md`: reflect verified current behavior and mark Stage 5b progress only after merge evidence. Keep Stage 5c lifecycle outcomes pending.

## Acceptance

- A decision packet has a typed intention definition and every option names exactly one supported intention and one declared activity. Returned option IDs must select a pair from that frozen packet; unknown or invented values cannot be applied.
- A threshold-supported pressure with at least one reachable, known, permitted offering creates pair options. The same activity is absent when its supporting pressure is below threshold, its location does not offer it, it is unknown to this person, access/party rules prohibit it, or it is unreachable. No option is created solely because an intention/activity handler exists.
- Multiple feasible routes to one purpose remain distinct (for example private reading and communal television for recreation), while unrelated purposes are suppressed when their premise is absent. Reasons name the pressure, threshold and location offering supporting each pair.
- Jev receives one `choice` request selecting both purpose and activity. No follow-up call is made merely to split those selections. The request remains frozen before provider work, and provider latency does not advance simulation time.
- `_apply_boundary` stores the typed purpose code, starts exactly the selected activity and records the prior/selected purpose and activity in the causal event. A completed activity clears its purpose only when that purpose's pressure is below its threshold and records that completion alongside its activity outcome; an interruption applies no completion effect and does not falsely complete the intention.
- Run and person inspection return the canonical intention code plus a label sourced from the same codex definition; the UI displays the label separately from the active activity.
- Bootstrap uses no Jev calls, is deterministic for the same seed and ruleset, continues to vary across seeds, records purpose/activity pairs in causal choices, and leaves only a still-supported purpose at 18:00. The manager-first road report, staff briefing, rain exposure, arrival constraints and RNG stream independence remain unchanged.
- No generic `wait`, `safety` or `hide` option is introduced. No custom intention branch is added outside the typed catalog and shared pair evaluator. Staff duty generation and activity failure/recovery are left to later stages.
- A test for each new negative eligibility guarantee is shown to fail when the specific supporting condition is deliberately broken, then restored. Do not add a test that merely locks exact code shape or string counts.
- Frozen packet contents, provider answers, deterministic boundaries, role/party access, route/resource semantics, state revisions, replay evidence and migration checks remain valid. Existing obsolete local runs may be cleared; no old-run compatibility layer is added.

## Tasks

### Task 1: Encode typed purpose/activity pairs

- [x] Add canonical intention IDs/definitions and connect each to the corresponding pressure semantics.
- [x] Extend decision options and packet construction so each offered choice is a typed pair; serialize only definitions relevant to offered pairs.
- [x] Update the provider instructions and ScriptedProvider to consume the same typed semantics, preserving one frozen Jev choice call.

### Task 2: Make the engine own pair eligibility and persistence

- [x] Generate pairs only from pressure-supported, declared, known, reachable and access-permitted activities, with person-and-situation reasons. Prove known-location and access rules independently so one cannot mask the other.
- [x] Persist the selected purpose code separately from activity labels, keep or clear it according to its pressure after completion, and trace the pair through the causal event.
- [x] Prove unsupported pressure, unknown catalog values, inaccessible locations and unreachable destinations cannot create eligible options.

### Task 3: Carry seeded purpose through bootstrap

- [x] Use the existing isolated per-person RNG to select a typed pair in bootstrap without Jev; record intention, activity, alternatives and basis in existing choice events.
- [x] Preserve the current storm and handoff rules; persist a live-start intention only when its supporting pressure remains above threshold.
- [x] Prove same-seed equality, cross-seed variation, name independence, unchanged manager/staff briefing and correct 18:00 handoff semantics.

### Task 4: Validate and close Stage 5b

- [x] Run focused tests with falsifiable negative checks, backend suite, migration/Django checks, frontend lint/build if packet/API shape changes, and `git diff --check`.
- [x] Inspect representative guest and staff packets and multiple seeded bootstrap histories; confirm a range of feasible alternatives and no ungrounded purpose patterns. Treat one scripted policy or run as bounded evidence.
- [x] Refresh feature map and roadmap only from observed code/run evidence; leave service queues, duties and generic failure/recovery pending in 5c and later stages.
- [x] Obtain a fresh independent exact-head review, address findings, confirm available checks green, merge PR #55 into v2 at `29a1e30`, and fast-forward the v2 checkout. The final review of `7ef6d1e` was green with no findings; the 78-test backend suite, migration/Django checks, frontend lint/build and diff check passed. Lint retains the unrelated existing warning at `frontend/src/App.jsx:302`.

## Research and package choice

- SimPy's `Environment` owns logical simulation time and event scheduling; it does not provide the domain semantics for a person's broad goal or which activity is eligible. Keep SimPy for timed mechanics and implement typed intention/activity pairs at the existing application decision boundary. [SimPy environments](https://simpy.readthedocs.io/en/stable/topical_guides/environments.html).
- Game-AI research distinguishes goal-based utility criteria from evaluations of only local actions. This supports keeping purpose and activity separate while retaining finite engine-generated options; it does not justify adding GOAP, a behavior-tree package, or a general planner for this bounded catalog. [Long-term goal achievement in utility-based game AI](https://www.jstage.jst.go.jp/article/artsci/20/2/20_139/_article/-char/en).
- Reuse the existing Pydantic catalog and SimPy environment. No library found in this slice removes meaningful complexity beyond those dependencies; reconsider when tasks, resources or multi-step plans require materially richer planning.
