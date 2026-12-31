# ADR-0091: Model staff boredom and voluntary role-aware reading

- Status: Accepted
- Date: 2026-12-31
- Amended by: [ADR-0094](0094-v3-location-agnostic-manager-work-offers.md), [ADR-0095](0095-v3-engine-driven-management-work-dispatch.md)
- Supersedes: None
- Amends: [ADR-0030](0030-active-role-obligations-for-demand-backed-work.md), [ADR-0078](0078-v3-manager-directed-demand-work.md), [ADR-0083](0083-v3-guest-recreation-pressure-growth.md), and [ADR-0084](0084-v3-voluntary-guest-reading.md)

## Context

Guest boredom growth and voluntary reading are already modeled using seeded person-specific pressure, committed awake-time arithmetic, durable recreation episodes, owner-scoped history and completion-only relief. Staff recreation was explicitly left for a separate design because demand-backed shift obligations must stay actionable and reading cannot hide real work.

The user has authorized staff boredom and voluntary reading with these concrete on-duty role/location cases: a housekeeper may read in the staffroom; a receptionist covering the desk may remain at the lobby post and read there; a cook may read in the staffroom while kitchen demand remains actionable and no currently eligible due on-shift work obligation blocks discretionary activity. Off shift, every staff role, including manager, deputy and head chef, may choose a declared communal reading place they personally know, can access and can reach. Guest rooms remain private personal leisure places requiring the guest's assignment; staff access for work does not confer leisure access. Staff on and off shift can experience boredom. Actual accepted work pauses its growth. Work remains a person's choice under existing role decisions and management work-queue offers. Accepting work while reading must end reading coherently. An off-duty cook who accepts real kitchen work away from the kitchen must physically return before preparation.

The existing `V3RecreationEpisode` already persists exclusive reading/travel state, deadlines, source choice and terminal outcome. Kitchen preparation requires a cook at the kitchen, but no durable accepted return journey exists. Work arrival, route and demand revalidation therefore need an explicit persisted path. Existing duty and break rules in ADR-0030 and offers in ADR-0078 need a narrow clarification for an interruptible reading episode.

## Options considered

- Keep staff recreation out of v3. This preserves current scope but omits the authorized staff personal routine and leaves staff boredom behavior unlike guest behavior without a modeling reason.
- Treat every job as a fixed reading location and let leisure run until completion. This invents role policies, risks hiding real demand and cannot satisfy a work acceptance made while reading.
- Add one broad interruptible-activity work framework. This expands beyond the only new interruption case and risks changing sleep, meal, water and other established journeys.
- Reuse the recreation episode for the named role/location cases, keep duty in each existing work domain, and add only the durable kitchen return journey that the cook prerequisite requires. This preserves work ownership while making reading interruptible at an explicit work acceptance boundary.

## Decision

First-hotel definition 20/ruleset `v3.declared_hotel.v18` adds staff recreation. Definitions 1 through 19 and existing Runs retain their behavior. All first-hotel staff roles receive a stable seeded recreation growth rate using the existing provisional 0.04500-0.05500 per awake-hour band, existing 0.450 threshold, exact persisted remainder and seed/person-specific draw scheme. Use a staff-specific occurrence and purpose so names, gender and other profiles do not change. Staff start at the existing recreation value; this does not add seeded initial boredom variation.

Pressure grows across committed awake time, pauses during active accepted work, and excludes sleeping time. The engine derives due boundaries from persisted state and records the owner-scoped threshold event once through worker replacement. It does not automatically select reading or work. Existing work-domain boundaries remain the source of accepted-work start and end; no generic work clock or duty scalar is added.

Reading uses the typed `read` activity's existing 1,200 simulated-second duration and -0.2 recreation effect, applied only on completion. On duty, a housekeeper may choose the staffroom, a receptionist may choose to read at the lobby post, and a cook may choose the staffroom only when no seated kitchen demand is currently due. When new demand arrives after the cook begins reading, the existing cook-choice or management work-queue path must keep that demand available. The cook can accept it, interrupt reading and return to the kitchen before preparation starts. During an already defined `BREAK_AVAILABLE` personal interval, any role may choose only the staffroom; this is the existing non-duty break state, not an on-duty coverage policy. No other on-duty reading or coverage policy is added for manager, deputy or head chef. Off duty, any staff role may choose a declared communal place where the Run declares reading, provided that person personally knows the place, can access and reach it, and has a free activity slot. This includes the staffroom and other declared, known, accessible reading places without inferring a role-specific location. A guest room still requires personal assignment, so staff work access does not expose guest bedrooms for leisure. Break and voluntary-work constraints continue to come from existing contracts. Reading itself does not reserve a chair or create social interaction.

Existing demand-backed on-shift work remains visible and takes priority over a new discretionary reading choice. Employment alone does not start work. A person's acceptance through a role-specific task or management work-queue path may interrupt their active reading: persist an interrupted recreation outcome with its cause, clear exclusive active activity ownership and do not apply reading relief. Declining or deferring work preserves the reading episode, subject to the existing choice and demand contracts. For a pending management work offer only, reading is an interruptible current activity so the recipient can choose accept or decline: decline keeps reading; acceptance interrupts it. A stale or rejected acceptance does not interrupt reading. Existing sleeping, meal, water and other protected activity states retain their current offer and interruption rules.

When a cook accepts a live kitchen task through any path while away from the kitchen, including a management work-queue offer, acceptance creates a durable route and arrival deadline rather than starting preparation. Travel is time-consuming and recovery reconstructs it from persisted state. At arrival, the kitchen domain revalidates that demand remains live, the cook remains qualified and eligible under scheduled or voluntary commitment, and a route to the kitchen remains feasible. Preparation starts only after those checks. If demand has disappeared, record a causal terminal unavailable result without recreating the task. If demand remains but route or eligibility is no longer valid, record the failure, release the still-live task as available, and make it eligible for a later offer. Do not lose demand, teleport the cook or start overlapping activities.

Accepted work pauses recreation growth from its committed start timestamp, including return travel, and through the committed boundary that completes or fails it. Growth resumes on the following interval. Thus acceptance and completion boundaries do not leave an unaccounted second or grow the same seconds twice; a decline does not pause growth.

Staff pressure, travel, reading, completion and interruption events use staff-specific event kinds and role-appropriate projections/narration. They remain owner-scoped. Existing guest event names and projections retain their existing meaning and visibility.

No bootstrap history is invented before a Run's saved start time. This slice changes only definition 20 and later Runs after explicit future versioning; no staff frequency or recreation calibration claim follows from deterministic mechanics.

## Consequences

- Staff and guest boredom use the same provisional rate band and exact boundary arithmetic, while separate role gates preserve historical behavior and distinct work obligations.
- Accepted work pauses staff boredom growth; workers may still choose personal activity when no suitable task is due, and voluntary off-duty participation remains voluntary.
- Work arriving during reading remains visible. Acceptance has a durable causal interruption; decline preserves reading and the task.
- Away-cook acceptance requires one new durable kitchen-return state. Demand, route and worker eligibility are rechecked before preparation begins.
- On-duty location policy is deliberately limited to housekeeper/staffroom, receptionist/lobby post and cook/staffroom when no seated kitchen demand is currently due. Every role may use only the staffroom during an already defined `BREAK_AVAILABLE` personal interval; this does not add on-duty coverage policy. New kitchen demand during an existing cook reading episode remains actionable through existing work paths, with acceptance interrupting reading and requiring durable return to the kitchen. Off-duty staff in every role may use a personally known, accessible, declared communal reading place; staff access to guest rooms for work does not grant private leisure access.
- Reading duration and effect, rate range and threshold are provisional. Deterministic tests and limited observations do not establish calibrated population behavior.

## References

- [ADR-0030](0030-active-role-obligations-for-demand-backed-work.md): demand-backed shift obligations and worker agency.
- [ADR-0078](0078-v3-manager-directed-demand-work.md): explicit manager offers and recipient choice.
- [ADR-0083](0083-v3-guest-recreation-pressure-growth.md): seeded awake-time boredom pressure.
- [ADR-0084](0084-v3-voluntary-guest-reading.md): durable reading episodes and owner-scoped history.
