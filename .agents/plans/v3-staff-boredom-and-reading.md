# V3 Staff Boredom and Voluntary Reading

**Goal:** Give staff person-scoped boredom that grows over committed awake time, then offer voluntary bounded reading in role-appropriate locations while preserving actual demand-backed work, personal choice, durable interruption and worker recovery.

**Architecture:** First-hotel definition 20/ruleset v18 versions staff recreation without changing historical definitions. Reuse `Person` recreation rate/remainder and `V3RecreationEpisode` for reading. Add one durable kitchen return journey for an accepted cook task when the cook is away; the restaurant domain still owns demand and preparation. Keep activity eligibility in the staff role and location rules, and task/route revalidation in the work domain.

**Tech Stack:** Django, typed v3 choice packets, SimPy-backed durable Run boundaries, scenario manifest, seeded draws, owner-scoped world events and a migration if the new journey model is required.

**Execution Strategy:** Implement one capability-sized slice on a short-lived branch from current main, with failure-first behavioral tests, exact recovery assertions, fresh independent review and required hosted checks.

**Spec:** [ADR-0091](../../docs/decisions/0091-v3-staff-boredom-and-voluntary-reading.md)

## Global Constraints

- Staff recreation growth uses the existing provisional person-variable 0.04500-0.05500 rate band, exact persisted remainder arithmetic, 0.450 threshold and 1,200-second read activity with its existing completion-only -0.2 recreation effect.
- Growth accrues across committed awake time, including leisure, and pauses during actual accepted work. Sleeping time remains excluded. Seed rates per staff code with a distinct purpose and `initial-staff` occurrence; do not change other profile draws.
- Boredom growth covers staff roles. On shift, reading is limited to the selected cases: housekeeper in staffroom; receptionist at the lobby post; cook in staffroom when no seated kitchen demand is currently due. If demand arrives after the cook begins reading, the existing cook or manager-offer path must keep it actionable; the cook may accept, interrupt reading, and return to the kitchen before preparation. During the schedule's existing `BREAK_AVAILABLE` personal interval, every role may choose only the staffroom. Off shift, staff in every role may choose a declared, personally known, accessible and reachable communal reading place. Guest rooms still require personal room assignment; staff access for work does not grant private leisure access. Break availability does not create an on-duty coverage or work policy.
- Reading is voluntary and exclusive with travel, work, sleep and other active journeys. A declined/deferred work choice preserves the reading episode; accepted work records interruption and no reading relief.
- On-duty staff with suitable real work due receive its existing role/manager work path. Do not offer a new discretionary reading choice while that work is already due. A pending manager offer remains a personal decision and may be resolved during an interruptible reading episode; declining preserves the episode, accepting interrupts it.
- Off-duty work is explicitly voluntary. Break time never becomes scheduled duty, and ineligible/protected breaks remain unavailable.
- Every accepted kitchen task path, especially a manager-offered task to a cook away from the kitchen, begins a durable, time-consuming route to the kitchen. Preparation does not start before arrival and current demand, role eligibility and route are revalidated then. Failed revalidation preserves available demand and records a causal unavailable outcome without overlapping reading or dropping the task.
- Staff choices, narrator input, API projection and owner history remain person-scoped. New staff recreation event labels must not describe staff as guests, and old guest projections remain stable. Shared location does not create interaction. No automatic work acceptance, generic duty pressure, chair allocation, TV, room service, or social recreation.
- Definitions 1-19 and their persisted Runs retain prior behavior and profile values.

## Review Focus

- Seeded staff rates and exact boundary accumulation are reproducible, independent from names and other seeded profiles, and worker replacement does not double-apply growth or threshold events.
- Real accepted work pauses recreation growth from its committed start timestamp, including travel, and through the boundary that completes or fails that work; accrual resumes on the following interval. Decline does not pause or interrupt reading. Verify no gap or double accrual at acceptance, travel arrival, service completion, stale arrival or worker replacement. Sleep remains excluded.
- Each on-duty role receives only its authorized read location; off-duty staff can use a known, accessible declared reading place. Real due duty remains visible first. Reading's saved route and deadline survive worker replacement.
- New demand during reading reaches the existing role or manager offer choice. A manager-offer decline leaves reading and demand intact. Acceptance terminates reading once without its completion effect, starts exactly one task journey, and never overlaps activities.
- An away cook's accepted task remains durable through worker replacement, does not start preparation early, and is revalidated at kitchen arrival for current demand, cook eligibility and route. If demand disappears, no task is recreated. If demand remains but route or eligibility fails, the task becomes available and explicitly re-offerable; no automatic acceptance occurs.
- Staff choices, narrator input, API projection and owner history expose only their own causal pressure, activity, work interruption and outcomes. Job title, code and reporting remain distinct from names, duty and task eligibility.
- Historical definition 19 and earlier Run behavior remains unchanged in the relevant profile, packet, and work paths.

## Tasks

### 1. Record the staff recreation and interruption contract

- [x] Add ADR-0091, amending ADR-0030, ADR-0078, ADR-0083 and ADR-0084. Record the role/location boundary, work-priority and reading-interruption rules, exact provisional parameters, cook return/revalidation behavior, versioning and exclusions.
- [x] Add definition 20/ruleset v18 and a capability predicate without broadening historical feature gates.
- [x] Retire the completed staff-names plan in this first substantive successor slice after confirming its full scope and ADR-0090 promotion are present in current main. Update the version-three roadmap, feature map, ADR index and cross-links.

### 2. Persist deterministic staff boredom growth

- [x] Add failure-first coverage for distinct deterministic staff growth profiles and unchanged guest/name/hunger/fatigue/thirst profile draws.
- [x] Seed staff growth only for definition 20; accrue exact growth across committed awake intervals and exclude sleeping or active accepted-work intervals.
- [x] Persist and rebuild threshold/deferral boundaries coherently, emitting an owner-scoped threshold event once across worker replacement.
- [x] Verify exact arithmetic under different boundary partitions and around work start, completion, interruption and sleep deadlines.

### 3. Add role-appropriate voluntary staff reading

- [x] Expose reading on shift to an eligible housekeeper in staffroom, receptionist at lobby post and cook in staffroom when no seated kitchen demand is currently due. If kitchen demand arrives during cook reading, preserve it through the existing role or manager-offer choice; acceptance interrupts reading and begins a durable return journey. During existing break intervals, offer every role only the staffroom. Off shift, offer every staff role declared, personally known, accessible and reachable communal reading places, while retaining private guest-room assignment boundaries.
- [x] Keep existing staff meal, sleep and water choices independent; enforce access, route, current activity and actual work-duty gates at choice freeze and acceptance.
- [x] Reuse the durable recreation episode for staff route, 20-minute deadline, completion-only pressure effect and owner-scoped causal history.
- [x] Verify other job roles gain no unspecifically authorized reading destination, and no co-presence creates interaction.

### 4. Integrate work priority, interruption and cook return travel

- [x] Preserve due role work review during active reading and allow a pending manager offer to be answered during reading with explicit interruption context.
- [x] On manager-offer decline, retain the reading episode and work obligation. On any accepted role-specific or offered work, interrupt reading once, release active activity ownership, and route through the owning work domain. Do not interrupt on a stale/rejected acceptance.
- [x] Add durable accepted cook return-to-kitchen travel for cooks away from kitchen, with saved route/deadline and worker recovery.
- [x] At arrival, revalidate task demand, cook qualification/commitment and current route before starting preparation. If demand ended, record a terminal causal unavailable result without recreating it. If demand remains but route/eligibility fails, return the task to the eligible pool and verify it can be offered again. Do not overlap work or lose demand.
- [x] Preserve receptionist lobby post and housekeeper/cook role paths; validate shift, break, duty and existing active work invariants.

### 5. Verify the bounded behavior and close this plan

- [x] Add or strengthen meaningful tests for on/off shift and break eligibility, all three on-duty role/location cases, off-duty all-role reading at known/accessible places, duty appearance during reading, manager-offer decline versus acceptance, single interruption, completion effect, cook travel/demand/route failure/re-offer, privacy and staff-specific event/projection/narrator language, timer persistence and worker replacement.
- [x] Prove each new negative/behavior test can fail for the reason it exists; avoid change-detector-only and development-receipt tests.
- [x] Run focused Django tests, migration/schema validation, local plan/ADR link checks and `git diff --check`. No frontend files changed.
- [x] Run the full serial Django suite against the final implementation and migration (686 tests passed).
- [x] Update the feature map and v3 roadmap with shipped scope and limitations in the completing PR. Do not claim natural frequency or calibration from mechanics tests or a small observation.

## Stop Conditions

- Stop and ask only if implementation reveals a consequential unresolved product choice or would require a broader duty/role policy than authorized.
- Do not invent on-duty reading or coverage rules for manager, deputy or head chef; their new reading eligibility is off shift at declared, known, accessible places.
- Do not start cook preparation until an accepted away-cook return journey reaches the kitchen and revalidates current prerequisites.
- Do not change historical scenario behavior or unrelated seeded profile outputs.
- Do not expand to staff TV, general social activity, restaurant reading, room service, broad activity interruption, new staffing policy or population calibration.
