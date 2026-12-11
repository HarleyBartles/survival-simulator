# Stage 7a.3c Cooking Skill and Batch-Size Evaluation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Determine with a bounded, matched hotel experiment whether a person-specific cooking skill that changes batch size improves credible service behavior enough to justify changing the fixed-throughput meal system.

**Architecture:** Compare the current fixed-capacity-four production path with a prototype in which a cook's declared 0..1 skill determines a bounded batch size after that cook accepts a due task. Keep demand and request order identical across conditions, preserve the actual cook decision and FIFO claims, and use the engine for all timing and outcomes. Do not make the prototype the default or add permanent profile state until the evidence supports adoption.

**Tech Stack:** Django, MySQL, Pydantic codex, SimPy 4.1.2, scripted decision provider, React inspection only if a new state becomes operator-visible.

**Spec:** [Meal-service design](../../../docs/v2/meal-service-design.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), [roadmap](../../../docs/v2/roadmap.md), [feature map](../../../docs/v2/feature-map.md), [ADR-0029](../../../docs/decisions/0029-durable-demand-backed-meal-service.md), [ADR-0030](../../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), [ADR-0031](../../../docs/decisions/0031-purposeful-meal-seat-waiting.md).

**Execution Strategy:** `executing-plans`. The candidate changes when durable meal batches are formed and must preserve cook task ownership, decision boundaries, FIFO request assignment, recovery and replay. Prototype behind an experiment-only policy, run the matched comparison, and retain production behavior only if results support a separate explicit decision.

## Global Constraints

- The engine owns feasibility, assignment, time, resource capacity and outcomes; System One or hosted Jev chooses only among frozen eligible tasks.
- Actual demand, not job title or a recurring kitchen schedule, creates cook work. Work remains visible to eligible on-shift cooks and is not automatically performed.
- A cooking skill is a stable normalized ability, not a probability, mood or duty scalar. It is distinct from job title, demand and kitchen equipment.
- Preserve oldest-first FIFO meal requests, atomic claims, batch/order ownership, same-time ordering, restart, replay and causal events.
- No food inventory, recipes, quality, spoilage, ingredient shortage, general economy, duration bonus or changes to meal windows are in scope.
- Bootstrap must remain consistent with any live skill semantics adopted: persist a stable profile value through 18:00 and apply the same capacity meaning to any bootstrap cook work, using isolated seeded-history rules.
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

The fixed-throughput baseline is complete in PR #78: the typed kitchen work definition has `max_portions=4`; `world.services._ensure_meal_batches` groups oldest pending orders and creates batches before a specific cook owns the task. Cook selection and task claim happen through the existing staff-work decision path. The 100-person, three-seed diagnostic produced 47-48 requested portions served by next-day 14:00; seat capacity, not a calibrated cook skill model, remains a distinct limit. PR #80 adds pre-order seat-wait decisions without changing batch ownership. Therefore a valid person-specific batch-size experiment requires capacity to be resolved after a cook actually claims work, while preserving the fixed-four control and the established role/task rules. First establish whether this can be prototyped without changing durable ownership semantics; if it needs a broad task lifecycle or schema redesign, stop and propose that as a separately bounded plan rather than smuggling it into the evaluation.

The candidate is illustrative, not calibrated: skill `s` in 0..1 maps through `1 + floor(4s)` to caps 1, 3 and 5 at skill 0, 0.5 and 1. Compare it with the current cap 4 and a mean-matched `3 + floor(2s + 0.5)` sensitivity case, using the same uniform seeded skill samples, so variation is not confused with a lower average output cap. Treat `floor(x + 0.5)` as explicit half-up rounding. Keep these candidate curves internal to the experiment until the recommendation is accepted. Generate skill reproducibly from the run seed and a stream independent of names and bootstrap activity draws. Use the same seeded people, meal requests, provider choices and service capacities across compared conditions wherever state permits; report where divergent completion times necessarily change later eligibility.

## Tasks

### Task 1: Establish the experiment seam and baseline

- [ ] Trace batch creation, task availability, optional supervisor offer, cook choice/acceptance, ownership, preparation start/completion, timeout and restart paths in current v2.
- [ ] Build a bounded 100-person scripted baseline that records request arrival order, cook task choices, portions per batch, wait by reason, number served/unserved, meal throughput, wall time and event/storage growth across at least three seeds and all relevant meal windows.
- [ ] Freeze the comparison contract: same initial population, requests, capacities, duty/break schedules and scripted decision policy; use stable decision choices where possible and explain any later divergence caused by service timing.
- [ ] Verify the experiment can identify the actual cook before applying a skill-derived batch size. If it cannot preserve atomic task claims and FIFO without an unrelated lifecycle redesign, document the blocker and stop implementation pending a refreshed plan.

### Task 2: Add an experiment-only skill policy

- [ ] Define the candidate scalar meaning and mapping in one typed policy: normalized 0..1 novice-to-expert skill; candidate caps of 1/3/5 at 0/0.5/1, plus a bounded mean-matched sensitivity case. Treat rounding and endpoints explicitly.
- [ ] Generate candidate cook skill from the run seed on an isolated profile stream. Keep it absent for non-cooks and do not add it to production decision packets until there is an approved reason for Jev to use it.
- [ ] Resolve the batch cap only after a specific cook owns the task. Keep an experiment-only fixed-cap-four condition and the current stable FIFO rule; do not alter batch duration or other meal mechanics.
- [ ] Persist only the state required for restart/replay. If capacity selection needs new durable fields, contract meaning or broad state changes, stop and update the plan/roadmap before proceeding.
- [ ] Add behavioral tests for fixed cap four, skill endpoints/midpoint, stable rounding, selected-owner identity, concurrent same-boundary cooks, FIFO assignment, no duplicate/stranded requests, interruption/retry, reconstruction and replay. Prove the skill path test fails when the selection is replaced with fixed four, then restore it.

### Task 3: Compare the policies and decide

- [ ] Run the same scripted hotel scenarios under fixed cap four, the illustrative 1/3/5 skill curve and the mean-matched sensitivity curve across at least three seeds. Keep provider calls out of the engine-isolation comparison.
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
