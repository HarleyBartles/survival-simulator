# Stage 6d.3: Shared-resource queue ordering and restart recovery

Status: Implementation and local MySQL acceptance are complete on `codex/v2-6d3-queue-recovery`, refreshed against `codex/version-2-simpy@57f06d6` after PR #67. Fresh exact-head review and merge are pending. This slice closes one reproducible FIFO reconstruction defect and demonstrates database-backed recovery through a backend restart. It does not select a new scheduler or promise exactly-once external provider calls.

## Outcome

SimPy rehydration must preserve which activity currently owns a shared resource and the order of all queued requests across event boundaries. A process restart must resume timed work from persisted activity state, reuse successful saved Jev answers, recover an expired decision claim visibly, and apply a frozen boundary at most once.

The engine remains responsible for deterministic time, resource ownership and activity outcomes; MySQL remains the durable activity/decision state; Jev remains outside database transactions. Keep the current SimPy boundary model and avoid introducing a broker, worker pool or alternate persistence architecture in this slice. Follow [ADR-0022](../../../docs/decisions/0022-record-engine-owned-activity-outcomes.md) and the [v2 simulation invariants](../../../docs/v2/simulation-invariants.md).

## Findings and constraints

- `advance_to_next_boundary` rebuilds each `simpy.Resource` and starts all active activity processes in `(created_sequence, id)` order. Activity creation order can differ from arrival/request order when routes take different times.
- The run snapshot stores current activity stage, status and remaining seconds, but no resource-request ordering fact. A waiting request can therefore be promoted ahead of an existing holder when the environment is reconstructed.
- A decision answer is saved before boundary application, and `resolve_decisions` skips `ANSWERED` decisions. A `CLAIMED` request can be reclaimed after the named real-time claim lease; claim age and stale readiness are not yet exposed in the API/UI. Provider calls are outside transactions.
- If a process dies after Jev returns but before the answer is saved, a retry can make a duplicate external request. Do not claim this interval is eliminated.
- The run and schema are local prototypes. Existing running/waiting resource activities have no persisted request chronology, so migration cannot reconstruct their true order. After applying the migration, clear old disposable runs through `clear_simulation_runs` before advancing them; do not backfill an order guessed from activity creation.

## Decisions for this slice

- Persist `resource_requested_at` on an activity when it first requests a configured SimPy resource. Preserve it while that request is holding the resource or waiting across boundaries. Clear it when the request is cancelled, interrupted, fails or completes; a later resumption is a new request.
- Rehydrate existing service-stage resource requests before processes that may newly arrive at those resources. Order existing requests by `(resource_requested_at, created_sequence, id)`. `created_sequence` and stable activity ID resolve requests made at the same simulated second. Preserve the resulting rule for all resource capacities, not only capacity one.
- Make the existing two-minute decision claim lease a named duration used by both recovery logic and API/UI status. Expose claim time, age and stale/retry readiness so operators can distinguish a fresh in-progress response from an abandoned claim. Playback must keep simulated time separate from real claim age.
- During playback, resolve pending/failed decisions and stale claims; do not advance the simulation past a fresh claim. Preserve saved answers and never call the provider for them again.

## Task 1: Persist resource request chronology

**Files:**
- Modify: `world/models.py`
- Add migration: `world/migrations/0025_activity_resource_requested_at.py` (generated after verifying the current leaf is 0024)
- Modify: `world/services.py`
- Modify: `world/engine.py`
- Test: `world/test_engine.py`
- Test: `world/test_services.py`

- [x] First add a falsifiable engine test with a later-created current holder whose resource request predates an earlier-created waiting activity. Verify the existing holder completes at its recorded remaining time and the waiter only then begins its full remaining service.
- [x] Store and restore the resource-request time through the Django model, run snapshot and boundary persistence. Keep it null for non-resource travel and activities that use no configured resource.
- [x] Reconstruct resource holders and waiters in the persisted request order before new arrivals, with explicit stable same-second ordering.
- [x] Verify a route whose two people arrive simultaneously follows the stable tie-break, capacity greater than one preserves the first capacity holders, and an interrupted waiter releases its queue place and receives a fresh request time only after a later choice.
- [x] Verify completion, unsupported-offering failure, and interruption clear the persisted request chronology. Current cancellation paths apply only to non-resource room-visit work; they clear the field defensively and cannot transfer a queue place to another activity.
- [x] Run the failing test before the fix, then the focused engine/service tests; keep the bug proof behavior-based rather than asserting internal function shape.

## Task 2: Recover persisted activities and decisions after restart

**Files:**
- Modify: `world/services.py`
- Modify: `world/views.py` or the owning API projection only if required
- Test: `world/test_services.py`
- Test: `world/test_api.py`

- [x] Test that an activity reloaded from MySQL resumes from its persisted simulation time, phase, remaining seconds and resource request order and records one terminal outcome.
- [x] Build a partially answered boundary with one valid persisted answer, one stale claimed decision and remaining pending decisions. Resolve it from freshly loaded ORM objects with a counting provider; prove the saved answer is not sent again, the stale request is reclaimed, all choices apply once, and the claim attempt/token changes as expected.
- [x] Test an unexpired `CLAIMED` request remains owned by the in-progress caller; only a claim older than the named lease is eligible for retry.
- [x] Preserve the provider-return-before-persist caveat in API/operator language and the runbook. Do not report exactly-once Jev delivery.

## Task 3: Make claim recovery visible and actionable

**Files:**
- Modify: `world/services.py`
- Modify: `frontend/src/App.jsx`
- Modify: `frontend/src/index.css`
- Test: `world/test_api.py`
- Verify: frontend lint and build

- [x] Expose `claimed_at`, claim age and a server-computed stale/retry-ready flag on unresolved decisions; keep provider error and attempt count visible.
- [x] Explain fresh claims as in progress and stale claims as retryable. A fresh claim must not make playback attempt to advance simulation time; stale claims route through the existing resolve/reclaim path.
- [x] Verify answered decisions do not count as provider work, expose pending, fresh-claimed, stale-claimed, failed and answered states in the expandable UI details (including error code and attempt count), and verify API state with focused tests.

## Task 4: Prove local MySQL and backend restart recovery

**Files:**
- Update: `.agents/runbooks/local-simulation-schema-and-runs.md`
- Update: `.agents/roadmaps/version-two/roadmap.md`
- Update: `.agents/roadmaps/version-two/feature-map.md`

- [x] Confirm migration plan and current schema, apply the real migration and restart the local backend using the linked runbook. Do not edit an active user run during the restart proof.
- [x] With a disposable scripted run and saved resource waiter/holder state, restart only Django while MySQL stays up. Resume through the API/UI and verify correct queue order, remaining duration and one completion event.
- [x] With a separate disposable partially answered boundary, restart Django, resolve through the API/UI, verify the stored answer was reused and stale claims were visible/retried. Record the provider-return-before-persist limitation.
- [x] Verify `/api/health/` reports `schema: current`, run detail exposes meaningful recovery state, and no old process or in-memory SimPy object is required.
- [x] Keep any long or manual Docker restart experiment out of the regular automated test path. Do not commit run data or test receipts.

## Task 5: Close the stage and review

- [x] Update the feature map with exact tested queue and recovery guarantees and remaining limits.
- [x] Update the roadmap with the passing queue and restart acceptance evidence, keep 6d.4 next, and leave the review/merge gate explicit.
- [x] Run focused engine/service/API checks, migration check and frontend lint/build. Preserve the repo's distinction between unit/service tests and the manual MySQL process-restart acceptance.
- [x] Obtain a fresh exact-head independent review, resolve findings, merge PR #68 into `codex/version-2-simpy` at `389dfe98c9c978bfcd4839fa68367a97bfd7d563`, and fast-forward the v2 checkout.

## Exit conditions

Stage 6d.3 is complete only when FIFO resource ownership/order survives a boundary and interruption under a falsifiable test; a local MySQL-backed Django restart resumes both timed work and a partially answered boundary without duplicate application; persisted answers are reused; stale claims are explained and recoverable; the response-return-before-persist retry window is accurately disclosed; and the exact-head review is green. The stage does not claim population throughput, multi-hour performance or exactly-once external Jev calls. Those belong to 6d.4 and the separate provider boundary limitation above.
