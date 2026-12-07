# Jev grouped decisions: efficiency and simulation effects

**Status:** Draft follow-up to PR #6. This design does not enable grouped decisions in the live worker.

## Purpose

Measure two separate outcomes of sending related person decisions to Jev in one request:

1. Whether grouped requests improve actual boundary throughput or provider efficiency compared with the current concurrent individual path.
2. What changes in the simulation when Jev considers related people and their shared situation while choosing for each person.

Choice agreement is descriptive evidence of behavioral change. It is not a quality target because there is no ground-truth answer for an individual.

## Evidence from the previous spike

The PR #6 factorial used current full-context packets for 30 complete boundaries across four runs. Grouped Choice changed 47.6% of selected answers against 17.7% individual repeat variability. Grouped Score alone was inconclusive against repeat variability. The isolated grouped-Choice effect was large, but the offline trial did not measure production boundary concurrency or full-run outcomes. This shows that grouped Choice changes behavior; it does not show whether the changes help the simulation or make it faster.

## Decision-context semantics

Every Jev request must explain the meaning of the values it contains and the relevant rules of the simulation. Use a versioned `hotel-person-state-v2` semantics descriptor in the fixed decision envelope. The descriptor is shared once per grouped request and accompanies each person's separate state.

Dimensionless modeled person values use finite JSON numbers in `[0, 1]`, rounded to at most three decimal places at the decision boundary. JSON numeric encoding does not preserve trailing zeroes. The field direction and range reflect the engine's actual scales; there is no universal assumption that a larger number is better. The current implementation uses these definitions:

| Field | Jev value | Meaning and relevant rule |
|---|---:|---|
| `panic` | `panic / 100` | Current pressure, from none to overwhelming. Unresolved concern severity and time can raise it; resolved concerns allow recovery. It informs urgency but does not trigger a decision or force an action. |
| `patience`, `composure`, `risk_tolerance`, `assertiveness`, profile `trust` | `(raw - 1) / 9` | Stable traits from low (0) to high (1). Patience lengthens wait reviews; composure slows panic growth. The others inform Jev but do not change mechanical eligibility. Profile trust is a general disposition. |
| relationship `trust` | `(raw - 1) / 9` | Relationship-specific opinion from low (0) to high (1). Keep the owner and target explicit; it does not imply knowledge or consent. |
| `hunger` | `raw / fatal_hunger` | 0 means satisfied; 1 means the fatal threshold. The engine's urgent threshold is currently 500/2000 = 0.250. |
| `thirst` | `raw / fatal_thirst` | 0 means satisfied; 1 means the fatal threshold. The engine's urgent threshold is currently 400/1500 = 0.267. |
| `fatigue` | `min(raw / travel_fatigue_threshold, 1)` | 0 means rested; 1 means the urgent/travel slowdown threshold. The current threshold is 100; crossing it makes travel 2.25 times slower. |

The `stress` need is an inert zero placeholder and is omitted from Jev context until the engine defines its mechanics and range. The simulation retains native scales internally; conversion happens only in v5 decision perception. The descriptor carries run-specific urgent/fatal thresholds. Age stays in years, time in seconds, counts as integers and categorical states as named values. Choice probabilities stay in `[0, 1]`; the separate 0-to-3 Score rubric is ordinal and is not a person-state scale. See `.agents/plans/people-routines-history/03-jev-context-semantics.md` for the implementation contract.

Jev selects only among engine-generated choices. The engine owns eligibility, timing, travel, access, needs accrual, infection, resource use and physical outcomes. The context explains the relevant directions and consequences without asking Jev to recalculate mechanics. New runs use one registered simulation and context-semantics version; saved requests retain their version for replay.

## Related-decision groups

Group only people whose decisions are due at the same committed boundary and whose frozen personal context records the same identifiable observed event. A relationship can make their responses socially relevant, but relationship alone or shared location alone does not prove they observed the same event. Do not wait for future decisions to create a group. Keep unmatched people on the individual path.

Start with group sizes 2 and 3; evaluate size 5 as an upper-size experiment. Each group has a stable event ID, member order, and question-to-person mapping. Select groups and allocate people deterministically by event and request ID, so a person appears in at most one group per boundary. Preserve each member's options and full person-specific context in a clearly labelled section, and present the shared observed event separately. Never copy one member's private belief, report, concern or history into another member's section.

A grouped request exposes the whole packet to Jev. Labels and instructions are not a technical privacy barrier. The experiment must check whether uncommunicated private facts affect another person's answer. A group request does not create a conversation or transfer knowledge in the simulation; information changes only through recorded simulation events. If Jev's cross-person influence cannot respect this rule in controlled perspective cases, grouped decisions remain disabled until the request semantics can prevent it.

## Evaluation design

Run two evaluations with the same `hotel-person-state-v2` context semantics, provider model and grouped membership rules.

### Boundary efficiency benchmark

Use 30 to 50 eligible committed boundaries across at least three independent runs, selecting groups of two or three and recording available groups of five separately. Compare the current individual calls at worker concurrency eight with grouped Choice requests, grouped Score requests and both grouped, using the same people and options. Match each group's prompts and questions to its frozen decision boundary. Randomize condition order and repeat each condition twice. Include packet construction, queueing, validation, retry and durable answer recording in the measured boundary time.

Report p50 and p95 boundary wall time, game time advanced, decisions completed, total provider calls and attempts, input/output tokens, provider-reported cost where returned, estimated cost otherwise, retries, invalid/missing answers and all exclusions. Count one grouped call's usage once. Keep the worker's current all-or-nothing decision barrier; a missing or invalid grouped answer is retried individually for only the affected member before failing the boundary.

Efficiency is a separate result from behavioral difference. The proposed adoption target is at least 20% lower p95 boundary wall time with no more than 10% higher provider cost per committed boundary and no material increase in failure rate. Report the full time/cost trade-off even if the target is missed. The benchmark must exercise the actual concurrent boundary path; sequential offline call timing cannot establish this result.

### Paired full-run behavior check

Run matched individual and grouped simulations from identical initial conditions and scenario seeds, using the same context semantics and model. Start with three paired seeds and the normal 100-person, seven-day scenario; preflight the provider estimate and attempt cap before any paid calls. If the approved budget cannot cover this sample, reduce the number or duration before contacting Jev and record the limitation.

Do not score one path as the ground truth. Report the resulting infection, death, escape and survival trajectories; family/companion separation and reunification; group travel and safety outcomes; action diversity; repeated failures or stalled intentions; and boundary wall time and cost. Show representative divergence sequences with the event history and each person's knowledge. Human review decides whether the resulting group behavior is interesting and plausible; the report does not turn this into a synthetic “quality score.”

Validity gates are mechanical: all returned choices map to the correct person and are among that person's offered options; no request contains hidden world state; perspective cases preserve uncommunicated information; groups do not cause duplicated or skipped decisions; and a failed grouped response cannot commit a partial boundary. Behavioral changes that pass these gates are reported as outcomes, not penalized for disagreeing with individual calls.

## Adoption decisions

- **Faster and coherent:** Consider enabling the tested group policy, while keeping individual decisions for unmatched people and unsupported group sizes.
- **Interesting behavior without a speed gain:** Keep it as an explicit group-decision mechanic proposal, not as an efficiency optimization. Decide separately whether to make that mechanic selectable.
- **Speed gain with invalid or implausible behavior:** Keep it disabled and refine group context or membership.
- **Mixed or underpowered results:** Keep individual decisions as the default and report uncertainty, costs and scenario coverage.

No result automatically enables grouped decisions. Persist the policy on the run, record exact grouped packets and answers for replay, and display the active policy in run details if an experimental mode is added.

## Out of scope

- Replacing individual decisions globally or automatically grouping everyone at a boundary.
- Inventing group discussion, consent, information exchange or shared beliefs when the engine did not record them.
- Treating identical answers as proof of quality or divergent answers as proof of failure.
- Changing the mechanics of needs, panic, infection, movement or survival merely to improve benchmark results.
- Shared-fact factoring in this iteration; the previous factorial held person context separate to isolate Score and Choice grouping.

## Handoff and sequencing

First implement `.agents/plans/people-routines-history/03-jev-context-semantics.md`: normalize dimensionless person-state values at the Jev boundary, state their scale meanings and deterministic effects, and version the request semantics without changing engine mechanics. Keep the live path individual. Then refresh this specification and write the just-in-time grouped evaluation plan against the merged semantics implementation, the actual provider contract and available source data. Preflight the selected provider and budget before evaluation runs. Raw datasets, request packets and responses remain outside Git.
