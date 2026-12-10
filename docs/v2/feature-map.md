# V2 simulation feature map

This map carries valuable behavior and questions from v1 into the replacement application. It distinguishes v1 evidence from source currently imported into v2, and identifies what remains to build, defer or reconsider.

Baseline: v1 `main@33e223691841d72af9505b4cb6a6f27ec11f533d`; v2 source imported from `Z:/_agent-scratch/survival-simulator/simpy-prototype` on `codex/v2-baseline-import`, PR #44 awaiting review/merge. Source presence does not establish completed behavior. See the [audit](first-version-audit.md), [proposed roadmap](roadmap.md) and [simulation invariants](simulation-invariants.md).

Status terms: **present in v2 code** means source was found, not that it passed a complete behavioral gate. **Partial** means only part of the behavior exists. **Future** means retain the requirement, not implement it in the initial core. **Reconsider** means preserve the question and evidence, not the old implementation.

| Capability | V1 source/evidence | V2 code present | V2 disposition |
| --- | --- | --- | --- |
| Storm-stranded hotel, closed road, seven-day scenario | `backend/simulation/domain/` and `.agents/specs/hotel-outbreak-simulation.md`; broad specification exceeds the implemented outbreak slice | Storm hotel and closed road; no full outbreak path | Keep as proving world; build in bounded layers |
| Seeded population, personal history and lead-up | `v17_bootstrap.py`, ADR-0016 and bootstrap spec | SimPy day from 00:00-18:00; seed variation for people, parties, rooms, stay/outings/arrivals and activities; no Jev | Keep; verify seed spread, replay and handoff continuity |
| Needs and normalized scalar semantics | v1 person state and decision packet code; later rules tried to suppress irrelevant choices | Needs, timed activity effects, codex definitions and wet condition exist | Keep documented scales and causes; do not let arbitrary options bypass eligibility |
| Intention -> feasible activity | v1 intentions/activities/travel specs and versioned engine | Timed activities exist; persistent intention semantics incomplete | Keep the distinction; add only if it explains and constrains later choices |
| Jev packet and provider boundary | v1 frozen typed choices, validation and saved provider answers | Scripted and Jev providers; frozen packets/options and retries are present | Keep typed bounded decisions; prove crash/retry/replay before calling complete |
| Same-time work and decision scheduling | v1 event loop and 6c learnings; passive notice is distinct from decision wakeup | PR #44 groups every earliest-time threshold, atomically persists state/events/frozen choices, and marks no-future-work runs complete under revision validation; focused coverage exercises simultaneous actors and rollback on freeze failure | Broader process restart, replay and no-unnecessary-wakeup behavior still need evidence before this capability is considered complete |
| Person-specific knowledge, observation and belief | v1 evidence, observations and owner-scoped context; observation proxy has limits | Owner-keyed evidence and packet projection; belief lifecycle and observation semantics partial | Preserve privacy, provenance and known-vs-actual distinction; design correction/staleness |
| Hotel graph and physical map | v1 Phaser hotel contains kitchen, staff room, service spaces, stairs, paths and playback detail | Dimensioned React SVG, room/corridor/stair geometry and capacities; kitchen missing; no animated route interpolation | Keep Euclidean geometry/capacity; add connected kitchen/staff space; improve path and occupancy inspection |
| Guest parties, rooms and access | v1 room assignments, consent/keys/emergency-entry design | Parties and party bedrooms exist; richer access model incomplete | Keep party privacy, access knowledge and consent; defer complex emergency entry until needed |
| Activities and location offerings | ADR-0011; v1 offerings plus purposeful leisure; v2 offers eating, drink, rest, TV, reading and games | Partial data-driven set and location capacities/access/setting | Keep codex-driven alternatives; add typed requirements, completion, failure and interruption semantics |
| Staff roles and hierarchy | Merged v18 PR #43: titles, reporting, recurring duty templates and offers | Five staff: manager, one receptionist, housekeeper, two security; no kitchen/head chef or reporting | Port as data: manager -> head chef -> multiple cooks; two receptionists; exact counts configurable |
| Staff duties and work completion | v1 v18 duties include meal preparation, service, inspection and patrol patterns | No complete generic duty/task lifecycle | Build reusable task/activity lifecycle; duty must compete with needs and perceived danger |
| Housekeeping room access | v1 design: free entry to unoccupied rooms, knock/consent in occupied rooms, no-answer uncertainty | Not started | Use as test of perception, access, occupant choice, duration, completion and interruption |
| Requests, delegation and handover | V1 task offers and specs; narrow implementation | Not started | Later vertical slice: a guest request creates owned tasks with participant observations and causal outcomes |
| Reception queues and waiting | V1 designs for service and purposeful waits | Not started | Future: two capacity-one servers, observable queue/busyness, patience, leave-and-return alternatives |
| Room service and shared resources | V1 request/task direction; no full chain demonstrated | Not started | Future: request -> kitchen preparation -> staff delivery -> receipt/failure; capacity and timing visible |
| Relationships and family | ADRs 0004-0007, v1 generated identities and relationship state | Minimal/absent | Keep guest parties and meaningful relationship evidence; defer children and evolving relationship model |
| Infection and witnessed danger | V1 simple infection/turning/attack and escape mechanics | Absent | Future: progressive symptoms, sickness behavior, delayed death/turning, witnessed feasible responses and causal outcomes |
| Outside world and escape | V1 scenario premise and partial actions | Absent | Future: no guaranteed rescue; escape/stay as outcomes with routes and outside consequences |
| Recording, playback, replay and forks | ADR-0003, v1 moments/checkpoints/events/forks | Boundaries/events are modeled; exact restart/replay/fork proof absent | Keep frozen request/answer and deterministic replay; choose persistence model from evidence |
| Scale, storage and operations | 6c performance work; JSON snapshots remain in v1; one indexed query fix | DB-backed state with full snapshots/deep copies; sustained performance unknown | Measure boundary work, history growth, memory, queries and restart; bound local data |
| UI and explainability | React/Phaser playback, seconds, people/event/decision trace | React floor map and person/activity/knowledge/event inspection | Keep clear seconds, location and intention/activity, reasons, choices, outcomes and causal links |
| Staff communications and social stories | v1/social roadmap designs, not full implementation | Absent | Future after basic roles/tasks: radios/phones/failure, shared work, relationship changes, evidence-linked story discovery |
| Model codex and agent guidance | V1 vocabulary/ADR/review conventions | Scratch codex and personal-knowledge design | Establish canonical terms, scalar/vector meanings, packet contract and skill before expanding eligibility logic |

## Cross-cutting constraints

- A person acts on their own state and knowledge. Global actual state is not silently projected into their Jev packet.
- The engine decides physical feasibility, time, access, resources and outcomes. Jev chooses from the feasible typed options supplied for the person and boundary.
- Passive observations and knowledge updates do not automatically demand a decision. Wakeups need a decision-relevant reason and should be explainable.
- Record participants, what each person observed or was told, decisions, mechanical outcomes and causal links as each capability arrives. Do not defer all causal trace work to a final UI stage.
- Use seed-controlled variation for generated histories and deterministic mechanics; record the seed and ruleset identity. Do not use randomness to assign an outcome without an explainable event or profile factor.
- Keep future proposals visible without pulling their implementation into the early core: family/children, queues, room service, shifts, communication failure, richer relationships, infection, escape and story tools.
