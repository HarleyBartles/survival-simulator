# JIT: Candidate A Run2 pre-advance stop disposition

- Status: proposed, plan-only. This document does not authorize access to Run2, a test run, source implementation, or another simulation arm.
- Exact refreshed planning/source base: `main@f5f6bdb416f6d6e3e4a533e5c5133f1d7cb6949b`. The intervening PR #231 changes only the Stage3 notice JIT and its roadmap row; PRs #229 and #230 remain the separate roster-JIT and Candidate A replacement-roadmap changes. None changes the cook-start characterization or the saved Run2 boundary evidence below.
- Evidence-only inputs: Session 1's saved owner-card checkpoint for Run2 ID2 and the reviewed Candidate A replacement aggregate `Z:\_agent-scratch\survival-simulator\run-controllers\candidate-a-replacement-20261215-aggregate.md` (SHA256 `53696DABCDA90D23F531681617216CD2E670380D46EA733F8B6389151743E2FC`). Do not open, query, resume, migrate, mutate, or clean Run2, its API, database, or Compose project.
- Related current-main contract: `.agents/plans/version-two/07a3e-cook-task-next-boundary.md`, merged characterization coverage in `world/test_services.py::test_new_cook_start_assigns_pending_orders_through_advance_run`, and the Stage 1 rows in `.agents/roadmaps/version-two/roadmap.md`.

## Decision and objective

The saved Run2 stop is **not adjudicable as either an expected transitional state or a demonstrated cook-assignment defect**. Keep the Run2 and Candidate runs 3-5 gates blocked. The saved checkpoint ended before another engine advance, so it does not contain the transition outcome needed to distinguish those explanations. Do not call the stop a bug, and do not infer that it would have recovered normally.

This JIT records that evidence limit and identifies the smallest next planning decision. A separate manager assignment must either (a) keep the comparison blocked and accept Run2 as incomplete evidence, or (b) request a plan for a new isolated characterization of simultaneous order placement and cook-task acceptance after the intended same-boundary ordering contract has been stated. Neither choice is made by this JIT. No execution is authorized.

## Saved evidence, separated by arm

### Earlier incomplete Candidate A arm

The earlier follow-up used seed `112613102`, runtime pin `d5d82df95690e74a62a0be9962148a713ac043f8`, and inventory `[2,2,2,4]`. It stopped at sim70910/rev882 before dinner opening because the 360-minute setup-to-closeout cap expired. The saved roadmap reports 323 actual System One attempts, 3,713,283 input tokens, and zero dinner orders, preparations, and table claims. It contributes no dinner-window evidence and cannot be pooled with a dinner outcome.

### Candidate A replacement arm

The reviewed replacement aggregate uses seed `112613103`, runtime source `e1723a82f4c859309b184ad6ef3ea402dcedc0df` (tree `1aa9220a4173afb93b7aa956193f9f1be21a16fb`), and the same inventory. It reached dinner and stopped successfully under `dinner_terminal_after_close` at sim80760/rev1561, before exclusive cap82800. The persisted Run status remained `running`. It recorded 20 dinner orders served, 20 complete dinner preparations, and 20 dinner claims released; one separate staff-break meal is not a dinner order. There was no accepted/joined party. The arm is one descriptive Candidate A trajectory, not an inventory comparison, default recommendation, or shared-party result. It provides no missing Run2 next-boundary evidence.

### Preserved Run2 stop, from its existing owner-card record only

The saved Run2 checkpoint is ID2, seed `112613101`, runtime pin `e2890f1d69513f167c33b52c7c957b4e53fe7ef8`, sim73854/rev1199. At that stop, requests16-18 had been placed at sim73854 and remained pending with active table claims. Cook1 owned task `kitchen_preparation:000062` with a linked running task activity; all four cook slots were empty and the task had no MealPreparation rows. The other cooks' same-boundary acceptance decisions were stale task-claim conflicts. No advance or resolve followed the checkpoint.

These are saved owner-card facts only. They do not prove that the pending requests existed before the task's preparation-start event, whether the event had already run in the same boundary, or whether a later boundary would assign them. This JIT must not inspect Run2 to fill those gaps.

## What the merged characterization does and does not discriminate

On current main, `test_new_cook_start_assigns_pending_orders_through_advance_run` constructs the pending requests before freezing and applying the cook's acceptance decision. It verifies that the ordinary `advance_run` path later reaches the task's `PREPARATION_STARTED` event and persists FIFO request assignment, distinct slots, and causal links. The test is evidence for the pre-existing-order-at-cook-start case.

Run2 differs at the critical point: its saved record says the new meal requests and cook acceptances occurred at the same simulation time/boundary. The characterization does not construct that simultaneous order-placement/acceptance case. Therefore it cannot establish whether Run2's pending orders were eligible for assignment at its already-started task event, nor what the next engine boundary would have done. Current saved evidence contains no post-stop event or state with which to apply a falsifiable discriminator to Run2 itself.

For a future, separately authorized characterization, the minimum evidence discriminator would be a source-pinned service-path case that captures the order-placement event sequence, cook-task acceptance/start event sequence, and available slot state, then advances the ordinary engine through the first reachable preparation-start boundary. The desired treatment of an order created in the same boundary as task acceptance must be specified first; this JIT does not silently choose same-boundary precedence. Assertions must distinguish orders persisted before the preparation-start event from orders persisted after it, and verify any assignment through persisted request, preparation, slot, and causal-event rows. This is a proposed test discriminator, not a test assignment or proof about Run2.

## No-go and clearing event

- **Current disposition:** no-go on classifying Run2 as either a defect or a recovered transitional state; preserve it as an incomplete arm and leave Candidate runs 3-5 blocked.
- **Falsifiable discriminator for the saved Run2:** none is available from the saved pre-advance checkpoint and current merged characterization, because the test covers pre-existing requests and Run2's relevant next transition was not observed.
- **Clearing event:** the manager makes an explicit disposition after reviewing this JIT: maintain the block and accept the incomplete result, or assign a separate plan-only characterization JIT that defines the simultaneous-boundary contract and test evidence. A later run or DB access requires its own reviewed plan and explicit execution assignment. No Run2 access is required or permitted by this JIT.
- A future test result may show whether the chosen contract is implemented by the ordinary engine path. A constructed test still cannot establish the unobserved Run2 outcome or substitute for a controlled inventory comparison.

## Scope, constraints, and evidence references

This is a planning/documentation gate only. No code, tests, data, provider calls, run, API, database, or runtime resources are part of the work. Preserve the existing one-worktree/one-DB sequential-run policy for any separately assigned future study. Keep the 4,500 actual-attempt run cap and 22,500 group cap in any future execution JIT; do not recalculate Run2 totals by querying it.

References at the exact base:

- `.agents/roadmaps/version-two/roadmap.md`: `s1-run2-candidate-a` records the saved stop and blocker; `s1-runs3-5` remains blocked pending diagnosis and a refreshed JIT; `s1-meal-prep-followup` records PR #196 as a characterization test with no production behavior change.
- `.agents/plans/version-two/07a3e-cook-task-next-boundary.md`: accepted cook-task start behavior, persistence assertions, and the explicit Run2 non-access constraint.
- `world/test_services.py::test_new_cook_start_assigns_pending_orders_through_advance_run`: current merged characterization, with requests created before cook acceptance.
- `world/services.py::_apply_meal_preparation_started`, `_assign_meal_preparations`, and `advance_run`: current source path inspected read-only; the exact same-boundary Run2 sequence is not represented by the cited characterization test.
- Reviewed replacement aggregate above: replacement arm outcome, run/source receipt, aggregate counts, and replacement-arm inference limits.
- Session 1 `session-1.md`: saved Run2 stop fields and earlier incomplete-arm handoff. No Run2 resource was accessed.
