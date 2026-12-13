# Calm-hotel roadmap

This is the forward-facing roadmap for the current simulation. Stages identify work areas, not a serial queue: independent slices may run in parallel once their actual dependencies and shared ownership are clear. Each behavior change needs a current just-in-time plan and independent review; roadmap entries are not executable plans. The [feature map](feature-map.md), [simulation invariants](simulation-invariants.md) and accepted [architecture decisions](../decisions/README.md) remain authoritative for current capabilities and behavior constraints.

We will iterate on a believable hotel day, inspecting real recorded people, choices and outcomes, and fixing what we find. There is no prewritten pass/fail gate separating the stages below. Full-day and overnight runs, recovery and performance checks are tools for learning; their outcomes inform what we do next. The target population is a design decision to revisit, with 100 people as the existing scenario and larger capacity studied deliberately.

## Earlier stage references

Earlier numbering remains in historical designs and active branch plans. The old 7a.3d maps to stage 1; accommodation 11a to stage 2; 2c.3 and 8a knowledge to stage 3; 8d to stage 4; 8f to stage 5; 8e to stage 6; 7b.2, 7c and 8a-8c inspection/performance to stage 7; and the former full-day proof and acceptance to stage 8. The old 9 and 10 outbreak/escape stages and the remaining 11 ideas are future work, except ordinary hotel scope carried into stages 2-7. An old number in a historical record does not assign current ownership.

## Working in parallel

Use the [coordination board](../../.agents/coordination/README.md) before claiming overlapping work or shared resources. Each active session records its scope, branch, PR, dependencies, overlapping files, resources and next handoff. Coordinate interfaces and merge order directly; do not require completed sessions to remain available. A finished session records its result, unresolved work, artifact locations and released leases before closing its row. A session may use a completed handoff without waiting for its author.

## Current sequence

| Stage | Scope and dependencies | Status |
| --- | --- | --- |
| 1. Restaurant seating and meal service | Finish shared-party allocation and opt-in invitations, preserving each guest's choice. Compare the control and four requested two-top/four-top inventories, including temporary joining of two free two-tops for eligible cohorts. Evaluate real shared dining, dinner waits, table turnover, kitchen slots and recovery; keep constructed evidence distinct. Mechanics merged in PR #121 at `6c29269`; this is not an inventory recommendation or a completion claim. Per-run schedules and resumable observation windows were delivered by PR #134 under ADR-0043. The normal schedule and 18:00 bootstrap handoff remain defaults; the study uses dinner 20:00-22:00, overnight-cook breaks 22:00-23:00 and 23:00-24:00, and an observation end at 23:00 to test same-day invitation lead-in. Next compare the five inventories in fresh isolated worktrees/databases, refresh the study pin against current `main`, and capture actual invited shared-party dinner evidence. Preserve the partial seed 112613101 pilot (control sim 66570/rev 387; arms A-D sim 64800/rev 0), earlier runs and Run 6; do not reuse or resume them. See the [allocation plan](../../.agents/plans/version-two/07a3d-shared-party-table-allocation.md), [table study](../../.agents/plans/version-two/07a3d-dinner-table-mix-study.md), [shifted dinner study JIT](../../.agents/plans/version-two/07a3d-shifted-dinner-table-study.md), and [schedule JIT](../../.agents/plans/version-two/stage1-predinner-dinner-start.md). | Active: shared-party seating mechanics merged in PR #121; schedule support was delivered by PR #134. Inventory comparison and actual same-dinner shared-party evidence remain. |
| 2. Staff, rooms and hotel services | Continue staff accommodation through staffed reception and exclusive room allocation, preserving privacy and consent. Stage 2's first implementation slice is merged: a voluntary fatigue-grounded request, private offer, exclusive run-long spare-room allocation, owner-only room use, off-duty sleep ending before the next shift, and ordinary off-duty rest/recovery. Scripted coverage includes no-room response, explicit decline, stale offers and two same-boundary acceptances for the last room. Migration `0047_staff_room_allocation_and_offers` follows Stage 1 `0046_shared_party_table_allocation`. PR #146 adds a frozen 900-second initial, uncalibrated per-run response window for delivered offers, durable `EXPIRED` state, and passive source-linked owner-only `no_response` evidence. Exact observation-cap ties wait for explicit continuation, then expire once at their original time. Migration 0049 preserves historical terminal outcomes and gives existing pending offers a full window. These are tested mechanics, not calibrated response behavior or natural demand. No existing attributable wake channel reaches staff sleepers; no alarm or automatic interruption was added. A route-less request is suppressed before creation. The [accessibility evidence JIT](../../.agents/plans/version-two/02c-staff-reception-accessibility-evidence.md) documents why no owner-visible explanation is grounded without an observed failed trip; current behavior remains unchanged pending a future route/interaction event contract. A narrow voluntary-release proposal is recorded in [Proposed ADR-0044](../decisions/0044-voluntary-staff-room-release.md) and the [release JIT](../../.agents/plans/version-two/02d-staff-room-explicit-release.md); the current exclusive grant remains run-long unless its owner chooses release after the proposal is accepted and implemented. Consent by every holder, sharing/time-sharing, late sleepers and handover remain separate pending work. Compare manager/deputy shift coverage, breaks, reachability and request response after accommodation and sleep exist. Keep actual shift work, notices, named requests, channels, room-service charges and calibration as later work. The notice-writing comparison remains a bounded scratch study; [design and results](notice-writing-skill-harness-experiment.md) and its [plan](../../.agents/plans/hotel-accommodation/06b-notice-writing-skill-harness.md) remain for later reader-quality follow-up. See [Stage 2 design](hotel-accommodation-sleep-and-coverage.md), [first-slice JIT](../../.agents/plans/version-two/02-staff-accommodation-and-sleep.md), [offer-expiry JIT](../../.agents/plans/version-two/02b-staff-room-offer-response.md) and [feature map](feature-map.md). | In progress: the first staff accommodation/sleep slice merged in PR #127 at `adca6b0`; unanswered-offer expiry merged in PR #146. Explicit release is only a proposal; Stage 2 remains open. |
| 3. People, knowledge and communication | Evaluate unforced routes and owner-scoped notice exposure, source-linked reports, stale information and corrections, and the next natural decision. Preserve exposure, attention, observation, belief and decision as distinct; avoid automatic broadcast or wakeups. Retain identity beliefs from real encounters, personal histories, relationships and trust as evidence supports them. The preserved JIT26/27 proposals in `C:/Users/hbart/.codex/worktrees/personal-knowledge-jit26/survival-simulator/.agents/plans/personal-knowledge-spike/` and original runs remain isolated; their current owner must be established before integration; the previous shared card filename was reused for unrelated lifecycle work. These are proposals awaiting refresh and review: notices must exist at advance start and strictly precede arrival, with owner/board/post-event idempotency and no induced decision wakeup. | Pending; route baseline precedes the board-exposure study. |
| 4. Everyday movement, space and interaction | Compare bounded grid, walkable-point and navigation-mesh approaches using shared geometry; include doors, barriers, sound-emitting devices, sound, attention, personal observation, interruption, restart and recorded replay. Evaluate specialized handlers against typed action vocabulary and capability-based selection with actual drinking and housekeeping cases. Expand to ordinary hotel movement and interactions as evidence supports it. Follow [ADR-0024](../decisions/0024-shared-spatial-geometry-for-simulation-and-display.md) and [spatial study](spatial-interaction-and-action-selection.md). | Pending; agree interfaces with stages 3 and 7. |
| 5. Food, satiety and daily needs | Define typed immediate food effects and `satiety_reserve`, its decay and influence on hunger pressure; compare full meals and snacks and research food quality without selecting a calibration in advance. Keep seeded history consistent with live mechanics, schedule thresholds and preserve replay. Inspect daily trajectories and meaningful choices across people and seeds. See [meal service design](meal-service-design.md). | Pending; coordinate with stage 1's meal outcomes. |
| 6. Hotel capacity, staffing and service balance | Decide the intended population and assess room inventory, dining, kitchen, reception and staff/shift capacity as explicit scenario inputs. Compare service waits, throughput, idle capacity, floor-plan capacity, runtime and storage at representative sizes, including whether a larger hotel is useful. Measure seeded variation, generated history, service bottlenecks, restaurant closure and replanning. Consider a front-of-house role for communication or exceptions when supported by observed needs; engine-owned allocation remains deterministic. | Pending; table and service studies inform configuration. |
| 7. Playback, diagnostics, performance and recovery | Build truthful playback from recorded events and bounded event/person-history reads; preserve privacy and distinguish plans from observed movement. Implement bounded persistent fallback diagnostics and evaluate decision-loop alerts without suppressing decisions. Profile representative hotel runs and data access, measure provider and engine costs, storage, concurrency, restart and replay; evaluate snapshots, deltas and worker approaches only against measured needs. See [fallback diagnostics JIT](../../.agents/plans/version-two/07b2-provider-fallback-diagnostics.md), [decision-loop design](decision-loop-observability.md) and [offline decision-loop study JIT](../../.agents/plans/version-two/07d1-decision-loop-observability-study.md). | Bounded event history integrated in PR #129 and bounded person-history reads in PR #132. Fallback diagnostics completed in PRs #123/#124 at `main@503bba1`. Constructed-only offline decision-loop study merged in PR #141 at `main@5eaf5a3`; it reports candidate signals but does not qualify real actions as no-progress or deliver alerts. Read-only recorded-event feed playback integrated in PR #148 at `main@9ee4e47`; it traverses a frozen loaded event window and does not reconstruct historical map/person state. Alert integration/policy, performance and recovery remain pending. |
| 8. Integrated hotel-day iteration | Run and inspect representative full days and overnight, using isolated scripted and real-provider studies as appropriate. Trace guests and staff from situation through options, choices and outcomes; examine meals, rest, service coverage, movement, personal knowledge, queue churn, failures and repeated decisions. Test pause/restart, recovery and replay and follow measured bottlenecks. Stop early to fix observed pathology; continue iterating until the hotel day is convincing. Runs 1-5 remain incomplete; Run 6 is paused at sim 66799/rev 644 with a frozen boundary and no restart/recovery proof. Earlier fixes are in PRs #104, #109, #112, #115 and #117; preserve incomplete evidence and label limitations. | Pending; begin bounded runs whenever useful and revisit as the other stages progress. |

## Future work

The following ideas remain available after the calm-hotel work is sensible. Their ordering and implementation depend on later design and evidence; they are not prewritten execution plans.

- **Outbreak and escape:** illness, injuries, care and finite medicine; infection, bites, delayed symptoms and reanimation; spatial encounters, sound, witnesses, spread, outside response and escape. No rescue occurs during the scenario: a run ends with people remaining in the hotel or escaping its boundary, recording survival at departure without inventing later fate. Compare witnesses and source-linked stale-report corrections without automatic broadcast. Separate actual condition, observation and belief. See [outbreak design](hotel-outbreak-and-encounters.md).
- **Family and children:** child agency, guardianship, separation and reunification, care and distress; see the retained [family design](../../.agents/specs/families-children-and-identity.md).
- **Wider social and story systems:** relationship evolution, source-specific trust, witness accounts and read-only evidence-linked story-following UI or MCP access; preserve actual experience and disagreement.
- **Offsite activity and bounded economy:** compare coarse offsite simulation if costs justify it; explore room service, shops, charges, finite supplies and degradation only where they support meaningful choices and ownership.
- **Planning and authoring research:** retain grouped Jev decision comparison as disabled research pending evidence; compare GOAP with current intention/activity choices after suitable service scenarios exist; consider reusable affordances, typed actions and bounded authored scenarios based on evidence, without selecting a framework in advance.
- **Character language research:** retain the existing Qwen3.5:4b notice-writing recommendation and revisit adapters only for a demonstrated need.

## Completed history

These completed plans and stages are recorded by delivery PR. Their prior plan contents are available in Git history; active work and durable decisions remain linked above and in the feature map. Completion of a past slice does not establish a realistic full day.

| Delivered capability | Delivery |
| --- | --- |
| Import and establish v2 baseline | PR #44 |
| Same-time boundary correctness and atomic recovery | PR #44 |
| Structured Jev context and grounded option criteria | PR #45 |
| Typed codex and drive/situation eligibility | PR #46 |
| Time-aware, typed personal evidence | PR #47 |
| Current understanding, correction and disagreement | PR #49 |
| Seeded bootstrap | PR #50 |
| Hotel topology, movement and inspection | PR #52 |
| Pressure progression and activity rates | PR #54 |
| Grounded intention and activity choice | PR #55 |
| Reusable activity lifecycle and outcomes | PR #56 |
| Staff identity and reporting structure | PR #58 |
| Shared recurring duties and work lifecycle | PR #60, PR #63 |
| Calm-hotel behavior checkpoint | PR #64 |
| Feasible Jev options and full-hotel packet scale | PR #65 |
| Supervisor task offers and recipient choice | PR #66 |
| Shared-resource queue ordering and restart recovery | PR #68 |
| Early longitudinal performance baseline | PR #69 |
| Staff shift eligibility and break windows | PR #72 |
| Local System One provider and explicit hosted fallback | PR #75 |
| Live personal activity history | PR #76 |
| Local singleton choice handling | PR #77 |
| Demand-driven meal production and fulfilment | PR #78 |
| Person-specific choices while waiting for a meal seat | PR #80 |
| Cooking slots, preparation-time tuning and meal-sitting fit | PR #95 |
| V2 promotion to main | PR #97 |
| Deterministic sole-option routing | PR #100 |
| Accommodation room inventory, guest sleep, notice work and reception | PR #98 |
| Explicit tables and private opt-in party invitations | PR #99, PR #101 |
| Supervisor offer loop correction and repeat diagnostics | PR #104 |
| Party option provider contract and pressure deferral fixes | PR #109, PR #112 |
| Same-boundary restaurant table reuse | PR #115 |
| Category-level housekeeping backlog selection | PR #117 |
| Offline personal-memory evaluation harness | PR #110 |
| Worktree-local environment lifecycle | PR #120 |
| Dinner table-mix design and bounded controlled study | PR #119 |
| Per-run schedules and resumable observation windows | PR #134 |

## Boundaries for every slice

Keep causal explanations from a person's own situation and knowledge through eligible options, choice and mechanical outcome. Keep physical state distinct from observed or reported knowledge; preserve consent, privacy, deterministic time ordering, durable outcomes, recovery and replay. Decisions should do useful work: investigate unchanged repetitions and failures with evidence, rather than silently suppressing them. Coordinate provider leases and preserve the paused run evidence.

