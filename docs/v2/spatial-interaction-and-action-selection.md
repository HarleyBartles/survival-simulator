# Spatial interaction and action-selection evaluations

Status: proposed sub-studies for calm-hotel roadmap stage 4, not an executable JIT plan or an architecture choice. The sound and barrier study can examine ordinary hotel interactions first; infected-listener behavior belongs to future outbreak work. Reconcile each scope with current main, [ADR-0024](../decisions/0024-shared-spatial-geometry-for-simulation-and-display.md), [ADR-0009](../decisions/0009-separate-room-knowledge-and-entry-permission.md), [ADR-0010](../decisions/0010-shared-staff-tasks-and-housekeeping-entry.md), the room-access design, the [spatial movement and perception design](spatial-movement-and-perception.md), and the [outbreak design](hotel-outbreak-and-encounters.md). Use scripted choices and isolated fixtures; no model inference or preserved run changes are required.

## A. Sound, doors and barriers

### Question and fixture

Can one shared hotel geometry produce explainable movement and sound exposure across an open doorway, a closed door and a wall, while preserving the differences between source, exposure, attention, personal observation and later action? Start with two rooms joined by a corridor, one door, a wall separating another pair of locations, an alternate reachable route, a source, two human listeners (one can see the source) and a simplified infected listener used only for pursuit mechanics. Freeze coordinates, topology, materials, route lengths, door state and listener placement in a manifest rendered from the same geometry as the simulation.

Compare a direct-distance baseline with one barrier-aware candidate. Use fixed symbolic or explicitly provisional levels and thresholds. State whether sound crosses or travels around each barrier, how attenuation/path selection works, and why the acoustically relevant path may differ from the shortest walking route. Do not claim decibels, calibrated hearing or realistic acoustics.

### State, perception and cases

Represent emission as a timed causal event with source, type and strength. Compute physical exposure separately from a deterministic initial attention rule. Record only an observer's supported cue and uncertainty; a bang through a wall need not reveal identity, infection or exact location. Exposure alone does not wake a person. For infected pursuit, use only a permitted heard cue/region, last perceived location, explicit search termination and stable tie-breaking; do not grant omniscient tracking or secured-door opening.

Use paired cases for open/closed/locked doors, wall versus alternate opening, corner occlusion, threshold edges, reversed same-time event order, competing sounds, unseen sources, passive bystanders, blocked routes, door changes during travel/arrival/emission, restart during movement and reconstruction after exposure. Assert actual reached positions, route/attention/observation and causal links. A closed door is not automatically locked; access, permission and social convention remain separate. Compare arrival/closure/emission ordering against outbreak phases before choosing it in the JIT.

Measure route and cue correctness, option/wakeup counts, runtime, memory and implementation complexity. Compare a graph-oriented approach with a candidate compatible with the existing grid/navigation work. Include representative 100-person and bounded longitudinal workloads. No geometry resolution or library is selected in advance.

## B. Door/key action vocabulary

Compare current specialized typed handlers with a deliberately small actor/verb/target representation that invokes explicit domain handlers. This evaluates an abstraction, not a general scripting language, dynamic plugin system or production refactor. Candidate verbs include approach, unlock, open, close, offer, accept/decline and transfer; targets carry roles such as door, item or recipient. Record purpose, known facts, frozen eligibility, duration, interruption, ownership/resource requirements and causal outcome.

Use one room door, corridor, guest, receptionist and housekeeper, a guest key and a separately scoped work key. A key's custody is a physical fact; permission is separate. A work key never grants guest amenities or bypasses refusal/knock/wait policy. Do not imply guest key issuance or transfer exists in production. Distinguish an offer from recipient acceptance, message delivery and physical custody transfer. Specify whether an open/locked combination is valid, when a key is reserved, and how application/completion revalidate after state changes.

Compare guest open/unlock, matching/wrong/no key, stale/distant/duplicate transfers, accept/decline, occupied-room refusal/silence, simultaneous last-key/door actions, change-after-freeze, blocked movement, interruption, restart and replay. Reverse input order to test deterministic same-time ownership and phase order. Preserve one owner per item, no crossing a physical barrier, no overlapping activity and no provider calls in replay. If sound semantics are not yet selected, record a door action as a possible source event without assuming anyone heard it.

Measure semantic parity, meaningful options, causal traces, extension effort, branches, packet/query/runtime cost and replay. Test whether a third interaction (such as a cupboard) reuses the contract without door-specific leakage. The study may recommend retaining specialized handlers. Fewer lines alone is not a success criterion.

## C. Purpose, affordances and work selection

Compare the current typed activity/staff-work selection (including any merged 7b.1 housekeeping backlog selection) with a bounded capability-discovery prototype. Sims-style object affordances, SCUMM-style verbs/targets and RimWorld-style work discovery are complementary inspirations, not adopted mechanics. Do not build a general utility scorer, scripting engine or planner from them.

Use matched fixtures: a thirsty guest with known/free water, a limited dispenser as an explicitly shared resource, and irrelevant objects; then real housekeeping tasks with reachable/blocked rooms, uncertain occupancy, two staff and ADR-0010 consent. Compare concrete-target choices with work-kind selection followed by a deterministic atomic engine claim only where selecting the work kind meaningfully delegates target choice. Preserve ownership, access, unknown occupancy, role duties, off-shift volunteering, urgency, noninterruptible work, resource release and stable order. Do not make all object verbs visible, infer knowledge from capability, or silently pick a personally meaningful target.

Change a task/resource/access condition after freeze; prove revalidation produces an explained outcome. Deliberately break eligibility, atomic claim and the relevant barrier/resource behavior one at a time and show the behavioral assertion fails, then restore. Measure option counts/bytes, target/claim outcomes, query/time/memory cost, wait/failure rates and per-person explanations at increasing sizes. If 7b.1 is merged by then, treat it as the baseline. A recommendation to retain current catalogs is a valid exit.

## Connected work already owned by other roadmap rows

- A traveler whose restaurant closes en route, observation of that closure and feasible replanning belongs in Stage 7a.4 GOAP comparison, not a new planner stage.
- Routine interruption and differently positioned witnesses belong with 8d/9b; exposure is not attention or knowledge, and memory decay/identification remain open research questions.
- Seeded personal history and later choices belong with 8a and the owner-gated Memory research; generated history is provenance, not proof of detailed simulated events.
- Meal/service flow bottlenecks belong with 7c/8b per-order and per-resource timelines, constraining one resource at a time. They do not imply a new queue architecture.
- Event scheduling versus current wakeups belongs with measured 8b/8c performance and persistence work. Compare completion, shift handoff, resource release and due review on paired cases with exact same-time ordering, recovery and replay; throughput alone does not select a scheduler.
- The existing roadmap retains GOAP after meal service and party seating; explicit action fields do not solve goals, other people's compliance, private knowledge or simultaneous action policy.

Historical game-development posts and community analyses are inspiration only. Every evaluation reports its version, fixture, unsupported realism claims and limitations. Do not duplicate stages or move the sequence earlier without measured gate evidence.
