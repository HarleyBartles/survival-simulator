# Plan 01: Boundary completeness and decision recovery

Status: complete on `codex/version-2-simpy` at `d5f2aef`, merged in PR #44 after fresh green review. Written JIT against imported commit `75cf928` after review identified a crash window. Review of `1285723` found that the no-future-work return left the persisted run status as `running`; the merged follow-up commits completion status under a run lock after revision and pending-boundary checks.

## Objective

At each earliest simulation time, process every scheduled threshold event at that time and preserve all affected decision wakeups atomically with the corresponding state and event changes. The fix must keep simulation time independent from request/provider latency and preserve the frozen packet/answer boundary.

## Findings this plan closes

- `world/engine.py::advance_to_next_boundary` schedules only the minimum need threshold tuple. When different people reach thresholds at the same time, state accrues for all people but only one threshold event is recorded; the other person's decision trigger is lost.
- `world/services.py::advance_run` commits simulation time, changed people, activities and events before calling `freeze_decisions`. A process failure between those commits leaves no persisted decision boundary for already-applied consequences.

## Scope and design

- Schedule every need-threshold event due at the earliest timestamp, in a stable `(time, person_id, pressure)` order. Continue processing every SimPy event at that timestamp before returning the boundary state.
- Keep passive `person_arrived` observation separate from decision wakeup. Only defined activity outcomes, interruptions and due pressure thresholds wake eligible actors.
- Persist updated run time/revision, changed people and activities, emitted events, and the resulting frozen decisions in one database transaction. Let `freeze_decisions` join the outer transaction; do not make provider calls inside it.
- Persist terminal run status in that same transaction when no events or decision boundary remain, so a failure cannot leave an apparently running run with no future work.
- On transaction failure, roll back all of those effects. A retry recomputes the same boundary from the unchanged source revision rather than skipping past work.
- Do not add a queue framework, change the persistence model, or alter provider semantics in this slice.

## Acceptance evidence

- Two people with the same earliest pressure deadline produce two threshold events at the same simulation time; the service freezes one decision for each eligible affected person.
- A forced failure while freezing decisions leaves the source simulation time, revision, people, activities and event history unchanged. The test must fail against the pre-fix implementation and pass after the transaction boundary is corrected.
- When the scheduler reports no future work, mark the run complete atomically only if its source revision is current and no decision boundary is pending.
- SimPy still returns all completion/arrival events at the same earliest timestamp in its stable order; same timestamp handling cannot advance simulation time past due events.
- Provider calls remain outside database transactions, and persisted answers can be applied only against the matching boundary revision.
- The feature map and this plan distinguish source behavior from the behavior actually established by these cases. No run-wide performance or replay guarantee is claimed by this slice.

## Tasks

- [x] Add a behavior test for simultaneous pressure thresholds and prove it fails before the fix.
- [x] Add a transaction failure test for decision-boundary freezing and prove it fails before the fix.
- [x] Update the engine to emit every earliest-time threshold event deterministically.
- [x] Move decision freezing into the state/event transaction without moving provider calls into it.
- [x] Keep the no-future-work completion status in the state transaction.
- [x] Mark no-future-work runs complete under a revision-checked transaction; prove the status path fails before the fix.
- [x] Run the focused tests and relevant repository checks; inspect database transaction boundaries.
- [x] Update audit, feature map, roadmap and plan closeout from observed results.
- [x] Obtain a fresh green subagent review of the latest PR head before merge into v2.
- [x] Merge PR #44 into the v2 branch and fast-forward the checkout; process-kill recovery and replay remain future verification rather than a claim of this bounded plan.
