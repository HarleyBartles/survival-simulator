# `_apply_boundary` Activity history projection implementation JIT

## Status and exact base

- Status: implementation JIT refreshed for `310c47a7ce578a37994dec03e7fe24bff3ee5549`; fresh independent exact-plan review PASS received after the corrected parent/source ranges and Session 4 confirmed its hunk is disjoint. The reviewed source extraction is underway.
- The prior plan-only audit at `a3a8783d04da4bf4a9836db1e7861c18e9a791fb` found this conditional one-way seam. Its source claims are refreshed below against exact shared integration head `310c47a7ce578a37994dec03e7fe24bff3ee5549`.
- The base adds Session 4's staff-profile projections from `world/services.py` to `world/service_domains/staff_profile_projections.py`. Those helper definitions/imports and the service-tail compatibility exports are outside this slice. The exact candidate service hunk is only inside `_apply_boundary`, after room-visit resolution and before coverage/revision/command finalization.
- This slice moves two related persisted-history projections only: newly created Activity `STARTED` events and lifecycle events derived from changed pre-existing Activity state. No product behavior, schema, API, provider behavior, or runtime ownership change is intended.

## Decision and bounded change

Extract the adjacent Activity-event projection loops from `world.services._apply_boundary` into `world/boundary_activity_history.py`, with a small explicit helper such as `record_boundary_activity_history(...)`. Keep the service call at the same causal point: after all selected decisions, direct/domain event writes and room-visit resolution, and after `boundary.status = APPLIED`; before history-coverage projection, Run revision/status, retry refreeze and optional command completion.

Pass the locked `run`, `first_new_activity_sequence`, `next_event_sequence`, `activity_state_before`, `activity_history_causes` and `applied_decision_ids`. The helper returns the next event-sequence cursor. It may query the same Run's Activity and WorldEvent rows and write only the Activity `STARTED` and lifecycle `WorldEvent` rows represented by these loops. It must not own or start a transaction, acquire locks, make provider calls, mutate Activity/domain state, alter the Boundary or Run, or complete/refreeze commands.

The module must import model/event-name contracts directly and must not import `world.services`, views, workers, RunRuntime, decision orchestration or provider code. Preserve `world.services._apply_boundary` and all service-level patch points. Keep event model manager patchability: the current `WorldEvent.objects.create` failure-injection tests must still intercept writes made through the helper. If that cannot be shown with the existing Django model/manager identity, pass the service's `WorldEvent` class explicitly rather than adding a reverse import or hiding the write boundary.

## Exact source and call map at `310c47a7`

An AST scan of `world/services.py` at this base reports `freeze_decisions` lines 1491-2226, `_apply_boundary` lines 3331-5630, and `resolve_decisions` lines 5633-5642. The preceding Session 4 staff-profile extraction removes 78 lines before `_apply_boundary` and adds an import block at EOF; it does not edit the target function or its event logic. `world/services.py` remains the compatibility service entry point.

`_apply_boundary` has signature `(boundary_id, domain_catalog=None, *, runtime_owner_id=None, fencing_generation=None, command_id=None)` and one enclosing `transaction.atomic()`. It reads the boundary Run id, locks `Run` and then `Boundary`, validates the runtime lease/generation, provider-attempt owner and current ruleset, and handles already-applied, incomplete and stale boundaries. Stale room-use or base-revision cases mark the Boundary stale and call `freeze_decisions` inside the existing transaction/savepoint before returning `-1` or `-2`.

For an applicable boundary, it snapshots pre-existing Activity status/stage/wait reason, initializes shared Activity and WorldEvent sequence cursors and causal/retry accumulators, then applies answered choices in stable person-id order. Choice handlers may write domain events, mutate Activities and attach direct causal evidence. Touched room visits are resolved from private responses after the loop, with their events/evidence/experience written before the Activity-history projection. The two target loops then:

1. Query activities created at or after `first_new_activity_sequence` in stable `(created_sequence, id)` order and emit one `STARTED` event for each, using the current Activity/person/location, same-time simulation time, actor, cause and payload.
2. Find direct/source-linked interruptions already persisted by choice handlers, compare each pre-existing Activity snapshot to its current status/stage/wait reason in stable order, suppress duplicate interruption history, classify completed/failed/cancelled/interrupted/resumed/state-changed events, and attach the recorded causal decision/event/reason where present.

After the helper returns its sequence cursor, `_apply_boundary` computes history coverage from the persisted event maximum, increments Run revision and sets status, persists those fields, performs reception retry/task work, refreezes selected people if required, completes the optional command under the same ownership fence, and returns the started-activity count. Any exception rolls the whole boundary transaction back. Provider/network work is outside this function.

Production path remains HTTP resolve command -> durable command worker -> `world.decision_orchestration.coordinate_decision_resolution` (provider work outside the apply transaction) -> dynamically injected `world.services._apply_boundary`. The longitudinal profiler also uses the service `resolve_decisions` path. Existing direct callers/tests import `_apply_boundary` through `world.services`; do not move that binding.

## Behavior evidence and uncovered-gap decision

Reuse these existing behavior tests; do not add a test solely to assert the new module or unchanged code shape:

- `world.test_api.HotelRunApiTests` verifies that resolve results' `activities_started` matches newly persisted `ActivityEventName.STARTED` events, that those events identify the matching Activity/person/activity code, and that history coverage reaches the emitted event sequence.
- `world.test_services.SharedIntentActionPhaseTests.test_intention_phase_rollback_retry_and_post_commit_replay_are_single_application` injects an event-write failure and verifies transaction rollback, retry-once and replay rejection.
- `world.test_services.KnownWaterSourceCompositionTests.test_phase_action_rollback_retry_and_post_commit_replay_are_single_application` covers the corresponding action-phase rollback/replay contract.
- `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests.test_room_visit_boundary_failure_rolls_back_earlier_responses_and_events` verifies late failure rolls back prior room-visit response/event and private experience writes.
- `world.test_api.RunResolveAdmissionConcurrencyTests.test_inflight_resolve_and_admission_serialize_on_run_before_boundary` protects the Run-before-Boundary lock order.
- Domain suites for party meals, reception, notice distribution, staff offers, staff-room consent/time-sharing and capability interaction exercise varied Activity changes and their history effects.

The prior audit found no targeted existing assertion that is absent for the moved loops, and the current base's Session 4 API additions do not alter these behaviors. During implementation, run the focused tests before and after extraction and inspect failures. Add a behavior assertion only if exact current test execution reveals a concrete uncovered contract, such as direct interruption duplication or a causal event sequence. If added, mutate the production behavior, demonstrate that assertion fails for the intended reason, restore the source, then rerun it. Do not add import-string, line-count, module-shape or change-detector tests.

## Acceptance and preservation requirements

- For each moved event, preserve kind, exact payload fields/values, actor, person, activity, location, causal decision, causal event sequence, simulation time and order. Preserve stable query ordering and sequence cursor increments.
- Preserve suppression of an interruption already emitted directly or through a source-linked offer wake. Preserve reason-code and causal-source mapping from `activity_history_causes`.
- Preserve the enclosing transaction and SQL authority. Run/Boundary lock order, stale checks/refreeze, runtime and provider-attempt fences, choice writes, room-visit resolution, Boundary status, history coverage, Run revision/status, retries, command recovery and return value remain in `_apply_boundary`.
- Preserve `world.services._apply_boundary`, `resolve_decisions` dynamic callback injection and existing service helper patch sites. Writes through the helper remain intercepted by current `WorldEvent.objects.create` failure injection.
- No import cycle, schema/API/ADR change, provider/Run operation, runtime ownership change or unrelated test/module split.

## Review and validation

1. Fresh exact-plan review must PASS on the complete refreshed plan diff at base `310c47a7`; source remains untouched until it does.
2. Run focused baseline tests before the move. After the move, run those same tests and any justified new behavior test. Run Ruff on the new module, relevant import/cycle checks and `git diff --check`.
3. Compare helper behavior against the base implementation directly: all event creation branches and payload construction should be preserved; any edits must be limited to extracting the loops and threading explicit inputs/sequence output. Obtain fresh independent exact-diff review of the final exact candidate and fix/re-review findings.
4. Hand off a reviewed commit on the owner branch for sequential manager integration. Do not edit the shared integration branch or publish a main PR. Update the Session 3 card with exact base/head, reviews, validation and resource state.

If a pure one-way helper cannot preserve transactions, causal ordering, manager patching or direct-interruption suppression, retain `_apply_boundary` unchanged, document why and close this goal with the evidence.
