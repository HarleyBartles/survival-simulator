# JIT plan: Dinner-service restaurant table-mix comparison

- Status: controlled harness passed independent review and ran once; integrated engine implementation/runs require the separate JIT in `07a3d-shared-party-table-allocation.md`
- Roadmap: Stage 7a.3d Gate E, controlled table-mix comparison
- Base: `main@d33f3d901a2753684159a26874b10d271afa445f`
- Related: [party-aware restaurant seating](../../../docs/v2/party-aware-restaurant-seating-design.md), [meal-service design](../../../docs/v2/meal-service-design.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), existing Gate E in [07a3d plan](07a3d-party-aware-restaurant-seating.md)

## Purpose

Compare dinner-service seating inventories without requiring a 24-hour proof run. Preserve the current paused Run 6, its database, six-seat inventory and partial evidence unchanged. This study is a bounded capacity experiment, not calm-hotel acceptance, not a calibration claim, and not authorization to resume Run 6 or call a provider.

## Current-code findings and scope boundary

- `world/restaurant_tables.py` validates an immutable per-run list of table capacities; `world/scenario.py` persists it and derives restaurant seat capacity from its sum.
- `world/engine.py` currently allocates a table token per eating activity and emits `cohort_code = solo-<activity_id>`. It does not group accepted party members into one shared table allocation. The party invitation lifecycle records opt-in plans, but that is not evidence of shared cohort seating.
- `world/services.py` releases the durable claim when the cohort's meal activities complete and processes same-boundary frees before new claims. This boundary behavior must remain represented in integrated follow-up, but the controlled capacity model must not claim to validate Django persistence/recovery.
- Current-run default is `(2, 4)`, which is the six-seat candidate control, not a decided production inventory. 7a.3c's historical four-seat setup had seat-only semantics and cannot be treated as a directly equivalent table-mix arm.

Therefore the controlled study has two explicitly separate readings: (1) an abstract single-diner table-capacity workload, not the production `FilterStore` queue ordering; and (2) an explicitly synthetic cohort-fit stress case that can illustrate capacity fit for parties but cannot establish current engine behavior. Do not combine these results or use synthetic party results as validation of shared-party seating. Shared-party integrated validation must wait until the engine allocates a source-linked accepted cohort atomically, or be separately implemented and reviewed as a prerequisite.

The user proposes an additional synthetic mechanic for evaluation: a party too large for a 2-top may temporarily combine any two otherwise-free 2-tops (maximum combined capacity four), then release both atomically so they become independent again. For this spike, assume two free 2-tops are physically joinable; do not model floor geometry or adjacency. Compare single-table-only fit against this combine-two-2-tops policy in the synthetic arm, selecting the two lowest stable table IDs only when no single table fits. Never join occupied tables, share a combined seating with strangers, partially seat a party, or release only one member of a joined pair. Results establish feasibility/trade-offs only; implementing this production behavior requires a separate reviewed behavior plan, durable atomic claims and recovery/replay proof.

Run 6's full-day proof was a previously recorded roadmap prerequisite for advancing Stage 7a.3d. The user has now explicitly directed that Run 6 remain paused and that seating experiments use dinner service without a 24-hour duration requirement. This JIT authorizes only the independent controlled dinner study. Any change to the roadmap prerequisite, any integrated engine run, and any claim that later 7a.3d gates are unblocked must be recorded with exact evidence and reviewed separately. The paused Run 6 remains an incomplete proof and is not retroactively waived or passed.

## Candidate inventories

Use the same immutable inventory mechanism and stable allocation rules for each case:

| Case | Table capacities | Total seats |
| --- | --- | ---: |
| Current candidate control | 2, 4 | 6 |
| User mix A | 2, 2, 2, 4 | 10 |
| User mix B | 2, 2, 2, 4, 4 | 14 |
| User mix C | 2, 2, 2, 2, 4 | 12 |
| User mix D | 2, 2, 2, 2, 4, 4 | 16 |

Retain the historical four-seat 7a.3c case only as a separately identified historical control; do not rewrite or conflate its one-person seat semantics with table allocation. Inventories are candidates, not production defaults. Do not add every possible mix before the first controlled results establish whether finer comparisons are useful.

## Study stages

1. **Controlled dinner traces:** Use fixed, identical arrival traces across all five inventories. The abstract solo-capacity arm is not claimed to reproduce production allocator queue semantics. A separate synthetic cohort-fit arm may use solo, pair and three-person groups solely to compare geometric fit; its results must be labelled synthetic and excluded from claims about engine party seating. Include an opening rush, a deterministic spread with an opening peak, quieter middle interval and closing peak, and an in-window five-person cohort that cannot fit any candidate. Publish exact arrival times and grouping in the output along with service-window/close/tail times and allocation policy. Keep cook count, active slots, preparation duration, eating duration and kitchen FIFO order fixed. Use deterministic allocation and no provider calls. Report per-arm rejected/unseated diners/cohorts; diner-seat occupancy utilization and table-count utilization separately over the open window; mean/p95/max seat wait; mean/p95/max preparation wait per individual meal order; admitted and served counts by close; completion tail after close; time-weighted free capacity that cannot fit any waiting party; and per-table occupancy duration. Include trace records proving smallest-fit allocation, release/turnover and the too-large-cohort result. Do not treat empty seats on a larger table as stranded while a party is seated there; count stranded capacity only where no compatible waiting cohort can use the free capacity under the declared allocation policy.
2. **Choose a bounded subset:** Based on controlled results, select at most two plausible candidates plus the current candidate for integrated dinner runs. Record why rejected mixes were eliminated. Do not select solely for maximum throughput; show queue reduction against added idle table/seat capacity and tail behavior.
3. **Integrated dinner runs:** Use fresh isolated databases/projects, current main code, matched bootstrap seed(s), and the normal dinner service boundaries only. Preserve identical bootstrap, provider/model settings and meal preparation settings across candidates. Run at least three paired seeds for candidates that reach this stage, with one fresh run per inventory/seed; do not reuse a run database. No provider run is authorized by this plan alone: obtain a separately reviewed executable JIT specifying provider, lease, cost/runtime cap and exact stop conditions before inference. No 24-hour duration requirement. Stop arrivals after the dinner window, let already seated orders and the bounded existing grace/tail rules settle, and record any unseated cohort outcome at the tail deadline. Report provider calls/fallbacks, meaningful wait/return choices, throughput, table occupancy, seat/preparation waits, expiries, cancellations, tail, runtime and serialized storage. Do not mutate Runs 1-6 or their DBs.
4. **Interpretation and gate:** A table mix is a candidate for the next calibration step only if the evidence shows the opening demand, a less busy interval and a bounded closing tail, and reports the trade-off between reduced waits and unused capacity. No candidate becomes a calibrated default based on this bounded study alone. Update the Stage 7a.3d Gate E evidence and keep later paired-seed/acceptance work explicit.

## Controlled sweep result (preliminary)

The exact reviewed script was run once on 13 December 2026. Output: `Z:/_agent-scratch/survival-simulator/dinner-table-mix-20261213/controlled-sweep.json`; code revision `d33f3d901a2753684159a26874b10d271afa445f`; script SHA-256 `edea332c71023d3f9efbe61bfff4f661ed5e581bb2d8e3741901a72789cd171a`. It produced 30 deterministic cases (five inventories x two arrival traces x solo/synthetic-single-table/synthetic-join arms), with no database or provider calls.

In the abstract solo `dinner_spread` trace (24 arrivals, 2-hour service window, two kitchen slots, 15-minute preparation and 10-minute eating), the 6-seat `(2,4)` control admitted 16 diners, left 8 unseated at the one-hour queue tail, served 8 meals by close and 14 by the one-hour point after close; mean/p95 seat wait among admitted diners was 4,275/6,900 seconds. All four larger mixes admitted all 24 diners; each served 14 meals by close and 22 by the one-hour point after close. Mean/p95 seat waits were 2,175/3,600 seconds for 10 seats `(2,2,2,4)`, 1,775/3,300 for 14 `(2,2,2,4,4)`, 1,775/3,300 for 12 `(2,2,2,2,4)`, and 1,375/2,700 for 16 `(2,2,2,2,4,4)`. Two admitted meals in each larger mix completed after the one-hour reporting point, while the harness drained admitted work to completion.

This single designed trace suggests the 10-seat and 12-seat mixes are candidates for integrated comparison: the 10-seat mix removes unseated diners relative to the 6-seat control; 12 seats lowers modeled wait versus 10; the 14-seat mix did not reduce these wait statistics versus 12; and 16 seats lowered waits further without increasing by-close meals in this workload. This does not establish calibrated demand, a production default, or shared-party behavior. Synthetic party outputs are a separate stress arm and must not be folded into this solo result. Preserve the full JSON artifact in scratch; do not commit raw output as a development receipt.

The next production prerequisite is shared-cohort mechanics. Before integrated table-mix runs, define and implement a reviewed boundary that gathers only members of an explicit accepted party-meal plan who independently choose a meal and arrive within the declared cohort window; individual choices/orders remain distinct. Allocate one fitting table or atomically combine two free 2-tops for a party of 3-4 when no single table fits, hold every physical table claim until all cohort meals complete, then release all together. Unaccepted party members and strangers never join. The engine currently cannot validate the synthetic joining arm, so no integrated capacity conclusion is available yet.

## Required checks and stop conditions

- Verify the scenario snapshot persists exactly the requested table capacities and derives total dining seats from them.
- Verify smallest-fitting deterministic allocation, no party splitting, no stranger sharing, release at meal completion, and same-time release/reclaim behavior using existing behavior coverage and focused falsifiable cases only where a real gap exists.
- Before any integrated run, independently review the exact study script/configuration and confirm the run DB/project is fresh, isolated and correctly configured.
- Stop a run on provider failure/fallback outside the approved design, duplicate or stuck decision with no meaningful state change, order without a valid active claim, claim not released after meal completion, unexpected table allocation, recovery inconsistency, or resource contention. A high wait/expiry count alone is a measurement, not a stop condition; stop for queue pathology when an inspected trace shows repeated same-owner decisions without decision-relevant state change, a queue item that cannot progress or exit under its declared rules, or another concrete invariant violation.
- Preserve all run databases and logs. Do not clean up, resume paused proof runs, or change model/resource settings as part of this study.

## Deliverables

- Versioned controlled-study script and machine-readable output with source revision, script hash, explicit input inventories and arrival traces.
- Reviewed JIT update with exact test/run boundaries and stop conditions before execution.
- Bounded results table and interpretation in the party-seating design, roadmap and feature map after evidence exists.
- No implementation or default-capacity change unless the experiment identifies a specific behavior gap and a separate reviewed implementation plan authorizes it.
