# Version-two roadmap

Status: active v2 sequence, refreshed 10 December 2026. PR #44 established the imported baseline and closed the bounded same-time/atomic-boundary gate. This roadmap is not blanket approval to execute every later stage; create and refresh an implementation plan against current code before each slice.

V1 baseline: `main@33e223691841d72af9505b4cb6a6f27ec11f533d`. V2 integration target: `codex/version-2-simpy`. The SimPy code and audit framework were imported and merged through PR #44; behavior beyond the bounded baseline remains subject to its stage-specific evidence and review. See the [audit](first-version-audit.md), [feature map](feature-map.md) and [simulation invariants](simulation-invariants.md).

## Baseline audit

The first-version code, accepted ADRs, designs, measurements and unfinished proposals are being reconciled into the [feature map](feature-map.md), pinned to v1 `main@33e2236` and v2 `codex/version-2-simpy@89b6b1f`. Audit and disposition close in PR #48. The old roadmap is historical evidence; it is not copied as the v2 execution sequence.

## Current sequence

| Stage | Scope and completion evidence | Status |
| --- | --- | --- |
| 0. Import and establish v2 baseline | Import the reviewed SimPy application without local databases, secrets, generated output or dependency caches. Normalize repository entry points and document exact local-only limits. Make the feature map and invariants part of normal contributor workflow. | Complete in PR #44, `d5f2aef` |
| 1. Same-time boundary correctness and atomic recovery | Process every threshold tied at the earliest simulated time, preserve state/events/frozen choices atomically, and mark no-future-work runs complete after revision and pending-boundary checks. Prove rollback and deterministic ties. | Complete in PR #44, `d5f2aef`; process restart/replay are explicitly not claimed here |
| 2a. Structured Jev context and grounded option criteria | Send the frozen typed packet as object state with canonical pressure and time meanings, expose each option's label, eligibility reason, setting and estimated duration, remove duplicate pressure values and keep contract identity/version single-sourced. Preserve engine-owned feasibility and owner-scoped knowledge. | Complete in PR #45, `6ff7ecc` |
| 2b. Typed codex and drive/situation eligibility | Validate scalar definitions and shared activity/setting/trait/condition catalog; generate options only from declared offerings, a person's unmet pressure, role/party access and reachable locations. Prove purposeful rest/shelter appears when justified and is suppressed otherwise; reject unknown catalog values clearly. | Complete in PR #46, `f4c5c76` |
| 2c.1 Time-aware, typed personal evidence | Type the evidence boundary, preserve source attribution and separate evidence learned by a person from world time described by the claim. Exclude evidence learned after a frozen decision boundary while preserving historical packet contents. Batch retrieval across decision owners and retain a bounded per-owner history. | Complete in PR #47, Plan 02c1; current understanding is complete in 2c.2, while identity beliefs and staleness remain pending |
| 2c.2 Current understanding, correction and disagreement | Derive explainable current claims from person-owned evidence; preserve conflicting reports as disputed, stale only when a fact policy gives a valid end, and apply explicit corrections without rewriting prior understanding. | Complete in PR #49, `45cfe45`; identity beliefs and staleness remain pending |
| 2c.3 Identity beliefs from encounters | Derive person-specific identity beliefs from actual interactions and observations, distinguish appearance, reported identity and true role, and prove correction without exposing hidden identities. | Pending until encounter events provide real evidence |
| 3. Seeded bootstrap | Prove multiple distinct but reproducible populations and histories. Keep fixed scenario facts distinct from seed variation, model manager-first road report and staff briefing, 16:00 storm exposure and wetness as a caused condition, and carry activities/travel cleanly into 18:00. | Existing implementation passes handoff/replay tests; branch adds a name-independence guard and bidirectional exposure evidence, pending fresh review and merge |
| 4. Hotel topology, movement and inspection | Add physically connected kitchen and staff spaces, route/door/stair semantics and capacity-safe occupancy. Make current location and destination visible and inspectable; preserve geometry across floors. | Pending |
| 5. Needs, activities and reusable lifecycle | Build activities from codex-defined requirements, duration, effects, resources, completion, failure and interruption. Keep needs, duties and perceived danger competing; let engine timing advance routine work without needless Jev calls. | Pending |
| 6. Staff roles, duties and shared tasks | Add data-driven job titles, reporting, recurring duties and task ownership. Prove at least meal preparation and timed housekeeping, including room access/consent, uncertainty when no one answers, completion and interruption. Keep manager -> head chef -> cooks and two receptionists as adjustable scenario data. | Pending |
| 7. Reception service and request chains | Add capacity-limited service with observable queues, patience and a feasible leave/return option; then one request-to-task chain such as room service. Record participants' own observations and causal outcomes. | Pending |
| 8. Calm-hotel behavior and longitudinal performance | Run a useful calm interval across representative roles and people. Inspect whether needs are met, duties complete, choices vary sensibly, and interruptions work. Measure successive simulated-time windows, Jev/provider wait, decisions, engine time, snapshots/history, DB work and memory; identify regressions before outbreak complexity. Add a bounded persistence evaluation of full snapshots, periodic checkpoints plus complete ordered deltas, and cached playback reconstruction; validate exact pre-decision and post-boundary reconstruction, same-time ordering, crash recovery, restart, replay and forks before choosing any checkpoint interval. Refresh v1 query leads by looking up run-scoped moments before unique checkpoint/event IDs, and measure whether typed/indexed person identity benefits paginated history enough to justify storage and write costs. | Pending gate |
| 9. Outbreak and witnessed danger | Add progressive infection symptoms, delayed death/turning, attacks and witness-specific feasible choices. Engine owns durations and physical outcomes; people act on perceived and known risk, condition and relationships. | Future |
| 10. Escape, outside response and outcome | Add routes, attempts, outside-world response and final escape/stay states. Keep rescue uncertain or absent according to scenario rules. | Future |

## Later social and world systems

These items are intentionally sequenced after the core simulation and calm-hotel gate. Their designs are provisional and should be refreshed when dependencies are real:

- Family and child agency, guardianship, separation, reunification and age-aware independent choices.
- Reception queues beyond the first usable service model, room service and richer shared-resource conflicts.
- Shifts, staff handover, internal phones/radios, communication networks and channel failure.
- Relationship-weight update experiment: compare the Noul+Score baseline with Choice and combined-question approaches, and immediate versus deferred interpretation of outcomes, using recorded scenarios before choosing relationship fields or update timing. Then consider shared work, named requests, social encounters, memories and evidence-linked emergent stories, including a future read-only story interface. This stays after the complete current roadmap, including stages 9 and 10.
- Degrading objects and conditions such as food spoilage, batteries, prepared food and consumption.
- Reusable simulation-modeling skill and codex governance, refreshed alongside the actual code contracts.

## Sequencing rules

- Do not expand staff, social, family or outbreak behavior until boundary correctness is proven and process restart/replay has a bounded verification plan.
- Keep the engine responsible for deterministic mechanics and eligible options; Jev supplies person choices. Do not reintroduce scattered unconditional options when a drive, belief, location or feasible activity is absent.
- Keep observations distinct from decisions, and actual state distinct from each person's knowledge.
- Capture causal links at implementation time so later trace work is not a retrofit.
- Treat SimPy, MySQL state shape, full snapshots, event deltas and event sourcing as choices to evaluate against restart, replay, throughput and storage evidence. This roadmap does not settle them.
- A stage is complete only when its acceptance evidence is observed on the current branch and its plan is closed out. No test counts or old run statuses are carried forward as proof.
