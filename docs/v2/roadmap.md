# Version-two roadmap

Status: proposed sequence, refreshed 10 December 2026. This roadmap supersedes the scratch prototype's earlier ordering. It is a planning artifact, not blanket approval to execute every stage. Create and refresh a concrete implementation plan just in time against the current branch before each stage.

V1 baseline: `main@33e223691841d72af9505b4cb6a6f27ec11f533d`. V2 integration target: `codex/version-2-simpy`. The SimPy code and audit framework are being imported on `codex/v2-baseline-import`; completion and behavioral status remain subject to PR review and merge. See the [audit](first-version-audit.md), [feature map](feature-map.md) and [simulation invariants](simulation-invariants.md).

## Current sequence

| Stage | Scope and completion evidence | Status |
| --- | --- | --- |
| 0. Import and establish v2 baseline | Import the reviewed SimPy application without local databases, secrets, generated output or dependency caches. Normalize repository entry points and document exact local-only limits. Make the feature map and invariants part of normal contributor workflow. | PR #44, integration pending |
| 1. Boundary scheduler correctness and recovery | Process all same-time due thresholds and outcomes, gather all and only affected people/reasons, accrue needs once, persist state/events/frozen requests atomically, and mark no-future-work runs complete after validating revision and pending boundaries. Demonstrate rollback on freeze failure and stable same-time ordering before expanding behavior. | Implemented in PR #44; fresh review pending |
| 2. Codex, knowledge and grounded decisions | Establish canonical vocabulary and scalar/vector meanings; define typed person packet and owner-scoped evidence/belief projection; derive eligible options from needs, conditions, knowledge, access and feasibility. Prove irrelevant options are suppressed and useful alternatives vary with person state. | Pending |
| 3. Seeded bootstrap | Prove multiple distinct but reproducible populations and histories. Keep fixed scenario facts distinct from seed variation, model manager-first road report and staff briefing, 16:00 storm exposure and wetness as a caused condition, and carry activities/travel cleanly into 18:00. | Pending |
| 4. Hotel topology, movement and inspection | Add physically connected kitchen and staff spaces, route/door/stair semantics and capacity-safe occupancy. Make current location and destination visible and inspectable; preserve geometry across floors. | Pending |
| 5. Needs, activities and reusable lifecycle | Build activities from codex-defined requirements, duration, effects, resources, completion, failure and interruption. Keep needs, duties and perceived danger competing; let engine timing advance routine work without needless Jev calls. | Pending |
| 6. Staff roles, duties and shared tasks | Add data-driven job titles, reporting, recurring duties and task ownership. Prove at least meal preparation and timed housekeeping, including room access/consent, uncertainty when no one answers, completion and interruption. Keep manager -> head chef -> cooks and two receptionists as adjustable scenario data. | Pending |
| 7. Reception service and request chains | Add capacity-limited service with observable queues, patience and a feasible leave/return option; then one request-to-task chain such as room service. Record participants' own observations and causal outcomes. | Pending |
| 8. Calm-hotel behavior and longitudinal performance | Run a useful calm interval across representative roles and people. Inspect whether needs are met, duties complete, choices vary sensibly, and interruptions work. Measure successive simulated-time windows, Jev/provider wait, decisions, engine time, snapshots/history, DB work and memory; identify regressions before outbreak complexity. | Pending gate |
| 9. Outbreak and witnessed danger | Add progressive infection symptoms, delayed death/turning, attacks and witness-specific feasible choices. Engine owns durations and physical outcomes; people act on perceived and known risk, condition and relationships. | Future |
| 10. Escape, outside response and outcome | Add routes, attempts, outside-world response and final escape/stay states. Keep rescue uncertain or absent according to scenario rules. | Future |

## Later social and world systems

These items are intentionally sequenced after the core simulation and calm-hotel gate. Their designs are provisional and should be refreshed when dependencies are real:

- Family and child agency, guardianship, separation, reunification and age-aware independent choices.
- Reception queues beyond the first usable service model, room service and richer shared-resource conflicts.
- Shifts, staff handover, internal phones/radios, communication networks and channel failure.
- Relationship-weight update experiment, shared work, named requests, social encounters, memories and evidence-linked emergent stories, including a future read-only story interface.
- Degrading objects and conditions such as food spoilage, batteries, prepared food and consumption.
- Reusable simulation-modeling skill and codex governance, refreshed alongside the actual code contracts.

## Sequencing rules

- Do not expand staff, social, family or outbreak behavior until stage 1 proves same-time processing and restart recovery.
- Keep the engine responsible for deterministic mechanics and eligible options; Jev supplies person choices. Do not reintroduce scattered unconditional options when a drive, belief, location or feasible activity is absent.
- Keep observations distinct from decisions, and actual state distinct from each person's knowledge.
- Capture causal links at implementation time so later trace work is not a retrofit.
- Treat SimPy, MySQL state shape, full snapshots, event deltas and event sourcing as choices to evaluate against restart, replay, throughput and storage evidence. This roadmap does not settle them.
- A stage is complete only when its acceptance evidence is observed on the current branch and its plan is closed out. No test counts or old run statuses are carried forward as proof.
