# First-version audit for the v2 transition

Audit started: 9 December 2026; refreshed 10 December 2026\
V1 source baseline: `main` at `33e223691841d72af9505b4cb6a6f27ec11f533d` (PR #43 merged)\
V2 working branch: `codex/version-2-simpy` at `d5f2aefca97a77f0005493634ac81288e522bc70` (PR #44 merged)\
V2 prototype source: `Z:/_agent-scratch/survival-simulator/simpy-prototype`, imported and reviewed on PR #44

This audit separates design intent, code present at the cited v1 baseline, source imported from the v2 scratch prototype, and observed behavior. A passing unit test or an accepted ADR does not by itself establish an end-to-end capability. V1 is retained in Git history. The v2 source import was merged into the integration target through PR #44; its presence does not establish behavioral acceptance.

See the [feature map](feature-map.md) for a disposition by capability and the [v2 roadmap](roadmap.md) for the proposed sequence. Neither this inventory nor the roadmap is a claim that future work is implemented or authorized for execution.

## V1 architecture and reusable value

### Scenario and simulation rules

- The hotel outbreak domain is implemented under `backend/simulation/domain/`. Its scenario provides a storm-stranded hotel, guests and staff, a room/location graph, a closed-road premise, movement, needs, intentions, activities, tasks and an outbreak path.
- The engine owns physical feasibility and rule execution; Jev selects among typed, engine-generated options. This separation is valuable. V1 accumulated version-specific choice builders and special cases, so v2 should preserve the boundary while rebuilding the eligibility model around a shared codex and composable rules.
- V1's version registry is at `backend/simulation/domain/versions.py`; v18 builds on v17 bootstrap and earlier engine/rule modules. Request freezing, validated answers and replay depend on versioned semantics. Preserve the invariants, not every intermediate version module.

### Bootstrap and population

- `backend/simulation/domain/v17_bootstrap.py` generates a seeded 00:00-18:00 lead-up with per-person variation, routines, outings, arrivals, storm exposure, wetness and history. It is rules-driven, not a second Jev simulation. The manager-first road report and staff briefing are captured by ADR-0016.
- The bootstrap is a useful model for fast, reproducible history generation, but its schedules and outcome distributions need to be judged against the desired SimPy bootstrap rather than copied mechanically.
- The v1 live population disables child behavior and sanitizes minor/family mechanics. The family and age-aware designs remain useful deferred requirements, not proof that children work in the live path.

### Choices, knowledge and relationships

- V1 constructs owner-specific packets from needs, status, evidence, observations and relationships. The person whose choice is pending should not receive another person's private knowledge or global truth.
- V1 records evidence and some causal links, but co-presence is an imperfect proxy for attention and observation. More explicit belief identity, correction, staleness and perception rules remain design work.
- Direct choice is the established Jev pattern. A previous relevance-scoring direction was retired; grouped decision efficiency remains experimental. Keep provider packets bounded and typed, save the exact request and answer, and never repeat external calls during replay.
- Relationship importance changes were explored in v1 but remain a future research question for the deeper social roadmap.

### Activities, work and staff

- V1 includes personal needs and leisure, location offerings, purposeful waits, movement, guest room assignments and room-access rules. The engine should offer only activities feasible for the person's drives, knowledge, location, access and current pressure.
- The merged v18 staff slice adds role titles, reporting and recurring duty/task choices. It is a useful vertical-slice reference, not a general workforce system. Duties, requests, interruption, task ownership and handover should be rebuilt as reusable activity/task lifecycles in v2.
- Housekeeping access, meal preparation, service capacity and room-service chains remain opportunities to test the generic model rather than justify role-specific scripts.

### Infection, safety and outcomes

- V1 contains a simple discrete infection and reanimation path with attacks, movement, restraints, condition expiry, hiding, barricades, defense, treatment and escape-related rules. It is a starting reference, not the desired progressive illness and witness simulation.
- Preserve room for symptoms to affect choices, delayed death/turning, fatal attacks, witness-specific feasible responses, perceived rather than omniscient danger, outside response and meaningful escape. Add these after a calm hotel loop is credible.

### Persistence, execution and UI

- Django/MySQL owns runs, frozen decision requests, answers, events and state checkpoints. The v1 store holds full JSON state in run initial/current state, moments and checkpoints; decision and event details also include JSON. This is snapshot-plus-history, not event sourcing.
- `backend/simulation/services.py` freezes request context and options before Jev, then validates and applies results. `worker.py` has lease/fencing behavior; `replay.py` supports forks. The exact crash/recovery and long-run storage behavior require explicit verification in the new engine.
- `OwnedSimulationState` reduces some copies but does not remove the full-snapshot growth model. The open-moment lookup received an index fix in PR #39. A previous isolated 12.44-second query was traced to a missing index and improved on the copied database; that one case does not prove sustained performance.
- The React/Phaser UI provides useful operator/debug surfaces: floor playback, people and status, timelines, boundary timing, decision/event inspection, trace and run controls. Reuse the inspectability goals; do not assume the old renderer or its coordinates are the right v2 geometry.

## V2 prototype audit

The notes below describe the prototype source now imported by the v2 baseline PR. They are source inspection, not a claim of production readiness or test execution.

### Present in scratch

- Django, MySQL, React and SimPy form the candidate stack. Django models represent runs, locations/connections, people, activities, boundaries, decision requests, evidence and world events.
- `world/bootstrap.py::simulate_bootstrap_day` uses seeded SimPy activity from midnight to 18:00 without Jev. Scenario rules fix the hotel, storm, road report to the manager, staff briefing and handoff; seed variation affects people, parties, rooms, schedules, outings, arrivals and choices. Wetness is caused by outdoor exposure after 16:00.
- `world/scenario.py::create_storm_hotel_run` builds the hotel run. The current cohort is minimal: manager, one receptionist, one housekeeper and two security staff. Kitchen topology and kitchen roles are absent.
- `world/engine.py::advance_to_next_boundary` and `world/services.py::freeze_decisions` / `_apply_boundary` provide an early SimPy/database boundary flow. Frozen person-scoped packets are persisted before provider calls; provider work is outside the transaction; application checks the state revision and commits changes atomically.
- `world/decision.py` provides scripted and Jev providers, bounded request size, retries and typed answer validation. React shows a floor plan, people, needs, knowledge, activity, decisions and events.
- Map geometry has physical footprints and capacity checks. Current React rendering places people at locations but does not reproduce the old Phaser route interpolation.

### Important unknowns and defects to resolve early

1. **Same-time boundary completeness.** The imported baseline emitted only one minimum need threshold and committed state/events before freezing the resulting choices. Merged PR #44 emits every threshold tied at the earliest time and places state, events and resulting frozen choices in one transaction. Runs with no future work are marked complete after revision and pending-boundary validation. Focused behavioral tests cover simultaneous actors, rollback on freeze failure and terminal status. Process-kill recovery and longer-run replay remain unproven.
2. **Jev packet fidelity.** The v2 baseline sent JSON serialized as a text string and gave choice criteria only labels, although the frozen packet contained eligibility reasons. Merged PR #45 sends structured state with the canonical codex terms and concise option details. Stage 2b types the initial shared catalog and tests drive/setting eligibility; belief projection and broader dynamic requirements remain separate work.
3. **SimPy reconstruction and restart.** The engine is rebuilt from database semantics per operation because generator processes are not serializable. This is an intentional candidate design, but restart between frozen request, provider answer and application has not been demonstrated end-to-end.
4. **Snapshot and throughput cost.** `_snapshot` and boundary advancement deep-copy world state; the persistence model writes state snapshots. No sustained 100-person run establishes its performance or storage behavior.
5. **Behavioral coverage.** No proof is claimed for real-provider recovery, deterministic replay, sustained throughput, all interruption paths, role duties, resource conflicts or outbreak behavior.
6. **People and opportunities.** Needs and activities are represented, but persistent intentions, richer belief correction, broad staff hierarchy, task lifecycle and resource chains are incomplete. Avoid adding choices through scattered role or pressure conditionals; define codex semantics and eligibility ownership first.
7. **Operational boundary.** The scratch settings contain a committed development secret and `DEBUG=True`; views use CSRF exemptions and the local Compose configuration exposes development credentials. Keep this prototype bound to loopback/disposable local use. Do not expose it to a network or treat it as deployable.

## Planning and ADR audit

- The v1 plans and `.agents/plans/people-routines-history/roadmap.md` are historical. Their completed status describes v1 work only; their tick, snapshot and scheduler prescriptions do not bind the SimPy design.
- `docs/decisions/README.md` indexes ADR-0001 through ADR-0017. ADR-0015 and role/duty behavior are part of the merged v1 baseline; ADR-0017 records the v2 Jev packet boundary. Older drafts claiming PR #43 is open are stale.
- ADR-0001 (Django/React/MySQL) remains compatible with v2. SimPy is a candidate backbone in the scratch prototype, not yet a settled replacement decision. ADR-0002 (engine rules / Jev choices), ADR-0003 (record/replay), owner-scoped knowledge, data-driven offerings, work and seeded lead-up remain useful contracts to revisit during v2 planning.
- ADR-0004's relationship update direction and ADR-0013's exclusively-owned v1 state model are implementation-specific or exploratory for v2. Do not assume they settle v2 architecture. If v2 makes a different durable choice, create a successor ADR and update the index rather than rewriting historical rationale.
- ADRs 0005-0007 (family/children), communications, room service, queues, social coordination and story discovery remain future requirements or proposals. They should inform data boundaries without expanding the first core slice.
- Specs state desired behavior, plans describe historical execution, and ADR acceptance describes a decision. None substitutes for current code and observed behavior.

## Audit disposition

The valuable inheritance is the simulation contract and explainability goals: seeded history, engine-filtered choices, Jev person decisions, owner-scoped information, activities that consume simulation time, explicit task outcomes, causal records, replay and an inspectable map. The implementation is a prototype and can be replaced wholesale where it obscures those goals.

The first v2 engineering gate should close the boundary/scheduler correctness gap, including restart-safe frozen decisions and same-time ordering. Only then should the roadmap deepen codex/knowledge and drive-grounded choices, bootstrap, map and activities. The [feature map](feature-map.md) records the individual dispositions; the [roadmap](roadmap.md) sequences them with explicit evidence gates.
