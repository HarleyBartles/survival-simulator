# Social coordination and emergent stories: provisional roadmap

> Historical source roadmap. Remaining work is consolidated in the [calm-hotel roadmap](../../../docs/v2/roadmap.md); statuses and stage numbers below describe the earlier branch and do not direct current work.


Historical provisional source roadmap. Its remaining proposals are consolidated into rows 11b-11d of the [active v2 roadmap](../../../docs/v2/roadmap.md); the old dependency on completing the v1 people/routines roadmap no longer governs sequencing. Retain this file for original rationale. Refresh each v2 item against current code and evidence before writing a JIT plan.

## Objective

People notice and respond to shared problems, request and carry out work, communicate through physical devices, and react to danger based on what they know. Their experiences and relationships can evolve, and a viewer or analysis agent can follow evidenced story threads. The engine owns time, physical outcomes and knowledge boundaries; Jev supplies bounded person-specific judgments and choices.

## Proposed sequence

| # | Stage | Status | Plan file | Commit | PR | Rating | Notes |
|---|---|---|---|---|---|---|---|
| 1 | Simulation modelling skill and baseline | pending | JIT | - | - | - | Define scalar and vector semantics, perspective, uncertainty, updates and Jev legends. Inspect existing contracts and ADRs. |
| 2 | Social experience and Jev relationship spike | pending | JIT | - | - | - | Compare current Noul plus Score baseline, Choice-based interpretation and combined independent questions; compare immediate and deferred interpretation on recorded scenarios. |
| 3 | Experiences and relationship evolution | pending | JIT | - | - | - | Based on spike results, link personal observations, reports, sentiments and relationship changes; no-change and reassessment; preserve provenance and failure recovery. |
| 4 | Competing requests and delegated work | pending | JIT | - | - | - | Extend existing tasks with named requests, competing choices, responses, personal manager view and bounded follow-up, filling only gaps left by current stages. |
| 5 | Shared work and changing objectives | pending | JIT | - | - | - | Timed group contributions, capacity, partial outputs, interruptions, blockers and reports; exercise the food-at-risk scenario. |
| 6 | Phones, radios and sound events | pending | JIT | - | - | - | Fixed phones, portable radios, one channel, audible reception, seeded simultaneous arbitration, retry and linked messages; resolve power and queue rules JIT. |
| 7 | Movement, attack and intervention | pending | JIT | - | - | - | Build on infection work: condition-aware speed, mechanical zombie perception and pursuit, timed encounters, seeded outcomes and independent or coordinated help. Split if the refreshed scope requires it. |
| 8 | Evidence threads and read-only MCP | pending | JIT | - | - | - | Linked person, task and incident queries with historical perspective, bounded retrieval and evidence identifiers. Confirm existing trace and access boundaries. |
| 9 | Story-following UI | pending | JIT | - | - | - | Open evidence-linked people and replay moments, follow connected threads, distinguish facts from interpretations; expand based on discovery use. |

## Stage checkpoints and dependencies

- **Baseline:** after the current roadmap's relevant stages and infection work, inspect what exists and identify gaps. Do not assume current stage numbers or implementation details remain unchanged.
- **Spike:** use the same recorded help, refusal, apparent abandonment, later explanation and shared-danger scenarios across approaches. Compare knowledge isolation, no-change and reassessment, timeliness, call count, latency, cost and failure recovery. Sibling Jev questions share frozen input; a dependent judgment requires another call. Document the result outside permanent development receipts and choose implementation based on evidence.
- **Coordination:** run a calm hotel and an outage scenario. Check several people and roles for requests, competing duties, partial work, stale manager knowledge and follow-up. The outage and food deadlines are example scenario data, not prescribed physical truth.
- **Communication and danger:** show that a person hears only delivered messages, simultaneous radio senders resolve reproducibly, and sounds originate at actual devices. Demonstrate an observed attack, intervention timing, seeded physical outcomes, changed pursuit and no hidden knowledge leakage.
- **Story access:** follow one real recorded thread through decisions, events and outcomes from MCP to UI. Label agent inference and preserve links and times. The MCP is read-only; it does not modify or steer a run.

## Open decisions and handoff

The relationship spike determines whether and when to use new trust, distrust, confidence or sentiment fields. Later designs must resolve task eligibility and competing-request timing, radio queue ordering and power dependencies, sound propagation, movement and encounter formulas, and MCP access and pagination. Ordering is provisional: communication and danger dependencies should be reconsidered against merged stage 6f and infection work. Create each detailed plan only after refreshing the owning code and user decisions.
