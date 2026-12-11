# Stage 7a.3c Cooking Skill and Batch-Size Evaluation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Determine with a bounded, paired hotel experiment whether a person-specific cooking skill that changes batch size improves service behavior enough to justify changing the fixed-throughput meal system. Keep skill policy opt-in to study runs unless the evidence supports adoption.

**Architecture:** Compare the existing fixed-four path with an assignment-time prototype: pending meal demand creates a cook task, and only after a cook accepts that task does one atomic boundary claim the oldest unassigned requests and create the durable batch. Record the selected typed batch policy on each study run (fixed-four is always the production default), so restart and replay cannot depend on an unrecorded process setting. Run fixed-four on this new seam first to check parity, then compare skill-based capacity. Use a common demand trace for mechanical throughput and a separate closed-loop script policy for behavior. Do not make the prototype the default until evidence supports adoption.

**Tech Stack:** Django, MySQL, Pydantic codex, SimPy 4.1.2, scripted decision provider, React inspection only if a new state becomes operator-visible.

**Spec:** [Meal-service design](../../../docs/v2/meal-service-design.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), [roadmap](../../../docs/v2/roadmap.md), [feature map](../../../docs/v2/feature-map.md), [ADR-0029](../../../docs/decisions/0029-durable-demand-backed-meal-service.md), [ADR-0030](../../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), [ADR-0031](../../../docs/decisions/0031-purposeful-meal-seat-waiting.md).

**Execution Strategy:** `executing-plans`. The candidate changes when durable meal batches are formed and must preserve cook task ownership, decision boundaries, FIFO request assignment, recovery and replay. Prototype behind an experiment-only policy, run the matched comparison, and retain production behavior only if results support a separate explicit decision.

## Global Constraints

- The engine owns feasibility, assignment, time, resource capacity and outcomes; System One or hosted Jev chooses only among frozen eligible tasks.
- Actual demand, not job title or a recurring kitchen schedule, creates cook work. Work remains visible to eligible on-shift cooks and is not automatically performed.
- A cooking skill is a stable normalized ability, not a probability, mood or duty scalar. It is distinct from job title, demand and kitchen equipment.
- Preserve oldest-first FIFO meal requests, atomic claims, batch/order ownership, same-time ordering, restart, replay and causal events.
- No food inventory, recipes, quality, spoilage, ingredient shortage, general economy, duration bonus or changes to meal windows are in scope.
- Bootstrap must use the same person-specific skill value and capacity policy if the mechanic is adopted, because its SimPy cook process batches the same FIFO requests before 18:00.
- Do not claim population calibration from the initial seeded distribution or a small number of runs.
- Do not change the canonical decision contract version unless a frozen packet field or interpretation changes; it remains single-sourced in `world.codex.CONTRACT_VERSION`.
- Use disposable runs and the documented local operations workflow. Old test runs may be cleared when their stored packets or schema conflict with this iteration.

## Review Focus

- The current scheduler creates meal batches before a cook owns the task. The candidate must not pretend a generic batch's capacity belongs to whichever cook accepts it later. Preserve the actual selected owner and determine capacity only after ownership is established.
- If two cooks accept work at the same simulated boundary, each order can belong to at most one batch and pending requests remain in stable FIFO order.
- An interruption, timeout, failed task, process restart or retry must not duplicate a batch, strand an order, change its owner, or lose the selected cook's capacity basis.
- The same skill value must not alter the fixed-cap baseline or silently influence unrelated choices and roles.
- A test must fail if the skill-based sizing function is bypassed or uses the wrong cook, and must separately prove fixed-cap behavior remains intact.

## JIT refresh

The fixed-throughput baseline is complete in PR #78: the typed kitchen work definition has `max_portions=4`; `world.services._ensure_meal_batches` groups oldest pending orders and creates batches before a specific cook owns the task. Cook selection and task claim happen through the existing staff-work decision path. The 100-person, three-seed diagnostic served 47-48 requested portions by next-day 14:00; seat capacity remains separate from cooking throughput. PR #80 adds pre-order seat-wait decisions without changing batch ownership. The bounded experiment seam is: (1) actual pending orders create the existing demand-backed cook task opportunity without pre-assigning orders; (2) a cook accepts and owns a task through the existing frozen choice path; (3) in that same atomic boundary, the engine assigns the oldest currently unassigned requests up to the selected policy's cap and creates the durable MealBatch; (4) subsequent SimPy preparation uses the existing task duration and completion rules. Multiple same-boundary claims are ordered by the existing deterministic decision application order and lock the shared request set. Expired unclaimed tasks own no requests. A fixed-four implementation on this seam must first be compared with current pre-owned fixed-four behavior. If these semantics require a schema/lifecycle redesign beyond this exact bounded flow, stop before implementation and write a separate plan.

The candidate is illustrative, not calibrated: skill `s` in `[0,1]` maps through `1 + floor(4s + 0.5)` to caps 1, 3 and 5 at skill 0, 0.5 and 1. For uniform skill over `[0,1)`, this yields caps 1/2/3/4/5 with probabilities 1/8, 1/4, 1/4, 1/4 and 1/8, for mean capacity 3. Compare it with the current cap 4 and a **fixed-four-centered sensitivity** `3 + floor(2s + 0.5)`; under the same uniform values this yields 3/4/5 with probabilities 1/4, 1/2 and 1/4, for mean capacity 4. Treat `floor(x + 0.5)` as explicit half-up rounding and test exact endpoints. The second curve isolates modest capacity variation around the current mean; it is not mean-matched to the broader curve. Keep both curves internal to the experiment until the recommendation is accepted.

Current scenario profiles use one sequential `random.Random(seed)` for profile generation, while bootstrap uses a per-person SHA-256 stream for historical choices. Do not draw skill from either. Derive one domain-separated seed from `(run seed, "cooking-skill", stable person code)`, draw once for each eligible cook, and persist that skill on the profile before bootstrap. Bootstrap and live service must read the same persisted value without consuming extra random draws. Use the same skill samples and demand/cook-choice inputs in paired conditions; separately run a closed-loop scenario with the same versioned deterministic script responding to each condition's actual options. Record baseline/prototype source revision, scenario seed, script identity/version and all eligibility divergences. Report where changed completion times necessarily change later service opportunities or choices.

## Tasks

### Task 1: Establish the experiment seam and baseline

- [ ] Trace batch creation, task availability, optional supervisor offer, cook choice/acceptance, ownership, preparation start/completion, timeout and restart paths in current v2.
- [ ] Build a bounded 100-person scripted baseline that records request arrival order, cook task choices, portions per batch, wait by reason, number served/unserved, meal throughput, wall time and event/storage growth across at least three seeds and all relevant meal windows.
- [ ] Freeze two comparison protocols. For mechanical throughput, replay the same exogenous FIFO meal-request timestamps and cook-acceptance sequence under each capacity policy; schedule task acceptance at the same logical boundary in both conditions. For closed-loop behavior, run the same versioned deterministic script against each condition's actual options; choices may diverge and must be recorded rather than forced.
- [ ] Capture the source revision, run-level policy, seed, provider/script identity and version, initial profile/skill values, request inputs, service capacities, task-claim order, and any choice that became ineligible. Stop the paired replay at the first non-replayable choice and report its common prefix; do not silently substitute another action.
- [ ] Implement the bounded assignment-time seam: a demand-backed task initially owns no requests; upon an eligible cook accepting it, atomically claim the oldest pending requests up to the active cap and create its linked batch. Expired unclaimed tasks create no batch. Prove the fixed-four version preserves the current FIFO and service outcomes before enabling skill-derived capacity.
- [ ] If the seam cannot preserve atomic task claims and FIFO within this exact meal-specific flow, document the blocker and stop pending a refreshed lifecycle plan.

### Task 2: Add an experiment-only skill policy

- [ ] Define the candidate scalar meaning and mappings in one typed experiment policy: normalized 0..1 novice-to-expert skill; `1 + floor(4s + 0.5)` gives exact 1/3/5 anchors and a mean-three broad curve; `3 + floor(2s + 0.5)` gives a mean-four fixed-four-centered sensitivity. Treat uniform distribution, rounding and endpoints explicitly.
- [ ] Generate one skill per Cook from a domain-separated seed keyed by run seed and stable person code. Persist it before bootstrap; both bootstrap and live service read the same value without perturbing profile or historical-choice random draws. Non-cooks do not receive this trait.
- [ ] Resolve the batch cap only after a specific cook owns the task. Keep an experiment-only fixed-cap-four condition and the stable FIFO rule; do not alter batch duration or other meal mechanics.
- [ ] Add a typed persisted `meal_batch_policy` for study runs, defaulting to fixed-four; do not overload `bootstrap_ruleset` or expose an unfinished policy selector in the UI. Record the policy and capacity in the run/event projections. Write an ADR for the durable run-level policy and batch-claim boundary before implementation. If this requires broad schema/state redesign beyond one run field and the assignment-time batch event, stop and refresh the plan.
- [ ] Persist the skill on the cook profile before bootstrap and the resulting FIFO order membership and applied capacity on the durable batch/event. Restart and replay must use the recorded batch membership rather than recompute a past choice from mutable code.
- [ ] Add behavioral tests for fixed cap four, skill endpoints/midpoint, stable rounding, selected-owner identity, concurrent same-boundary cooks, FIFO assignment, no duplicate/stranded requests, interruption/retry, reconstruction and replay. Prove the skill path test fails when the selection is replaced with fixed four, then restore it.

### Task 3: Compare the policies and decide

- [ ] Run the paired common-demand replay under current pre-owned fixed four, assignment-time fixed four, the broad skill curve and the fixed-four-centered sensitivity across at least three seeds. Keep provider calls out of the engine-isolation comparison.
- [ ] Run at least three full 100-person scripted hotel seeds under the closed-loop script for fixed four and skill-based variants; script identity/version stays the same while choices follow each condition's actual options.
- [ ] Report batch-size distribution, completed portions, wait and backlog by service window, requests left unserved, cook time/task count, decision count, boundary count, runtime and durable history growth. Explain restaurant-seat bottlenecks separately from kitchen throughput.
- [ ] Inspect at least one low-skill and one high-skill cook trajectory, including the choices and causal order/request outcomes that produced it. Flag population-wide convergence or implausible service starvation.
- [ ] Make a finite recommendation: adopt a bounded scalar, adjust/retest the curve, keep fixed capacity four, or defer due to insufficient fidelity. If benefits are inconclusive or depend on arbitrary calibration, keep the production path unchanged.
- [ ] If adoption is supported, update the codex, profile generation/bootstrap, packet definition only if needed, durable batch handling, feature map, meal-service design and ADR(s) before making the skill policy live. Otherwise remove experiment-only runtime changes and retain only the findings/limits.

### Task 4: Validate and close

- [ ] Run focused behavior tests and the repository's normal pre-commit validation path; do not commit generated run receipts or raw experiment output.
- [ ] Review the result against invariants 1-3, 6-12 and 14-17, especially role duty, person variation, determinism, replay and explicit resources.
- [ ] Update the feature map and meal-service design with the recommendation and evidence limits; keep the cooking skill status distinct from implementation status.
- [ ] Complete fresh exact-head subagent review, resolve findings, merge into `codex/version-2-simpy`, fast-forward the integration checkout, and check the dashboard, schema and clean tree.

## Exit condition

The stage closes with a reproducible fixed-four control and skill-policy comparison on matched scripted demand, correct cook ownership and FIFO behavior under retries/recovery, inspected person-level traces and a finite recommendation. It does not claim calibrated cooking ability, realistic population distributions, full-day provider quality or a live-provider benefit. If the candidate cannot be evaluated without a broad rework to task ownership or persistence, the stage closes with that evidenced blocker and a separate bounded proposal.

## Research

- Use [SimPy resource semantics](https://simpy.readthedocs.io/en/stable/topical_guides/resources.html) only for timed capacity and queue behavior; skill-based task batch size is an application rule and must remain durable across reconstructed environments.
- Use the project [simulation-modeling skill](../../../.agents/skills/simulation-modeling/SKILL.md) to check bootstrap alignment, seeded variation, causal history, ongoing activity consequences and cross-seed behavior.
