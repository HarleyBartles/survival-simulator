# Housekeeping SQL-to-EngineRuntime reconstruction tests JIT

Status: Exact-plan review PASS
Exact source base: `b975029254b6ba7427dcdfb99fac43dda7073487`
Owner branch: `codex/housekeeping-runtime-reconstruction`
Manager accumulation dependency: `b975029254b6ba7427dcdfb99fac43dda7073487`

## Objective and boundary

Add focused behavior coverage for the current SQL-to-`EngineRuntime` reconstruction contract of housekeeping. Prove that a pending room visit's persisted deadline survives reconstruction and expires once with the existing causal/private outcome, and that a persisted in-progress cleaning `Activity` resumes from SQL and completes once. Use the real `create_run_runtime` and `advance_run` path in the tests so they exercise the reconstructed retained runtime rather than only the synchronous `advance_engine_boundary` path.

This is test coverage only unless failure-first evidence identifies a product defect directly on these contracts. Do not change runtime code, RoomVisit or Activity semantics, `advance_run` transaction/locking, revision or fencing, event sequence, command receipts, invalidation/rebuild decisions, API, schemas, provider behavior, or scenario/bootstrap behavior. Do not implement active-cleaning rollover continuity or a runtime delivery bridge. Keep the repository parent plan and coordination knot map manager-owned and unchanged.

## Exact-base source map

- `world/runtime/lifecycle.py::create_run_runtime_from_sql` refreshes the Run, validates the ruleset, builds an SQL snapshot, and constructs the process-local `RunRuntime` with the current revision.
- `world/runtime/snapshot.py::build_run_snapshot` includes open `Activity` rows with their status, stage, timing, task and ownership fields; it also includes only pending `RoomVisitRequest` rows, carrying the durable request id, deadline, requester, activity, task, target and causal event sequence. It does not persist a SimPy timeout or process.
- `world/engine.py::_engine_boundary_stream` reconstructs a new SimPy environment from that JSON-compatible snapshot. It schedules room-visit deadline events from the snapshot request records and advances running service activities from their persisted activity state.
- `world/runtime/advance.py::prepare_advance_boundary` uses the retained runtime when supplied and otherwise uses the synchronous boundary function. The test must explicitly call `create_run_runtime(run)` after its SQL fixture is durable, then pass that runtime to `advance_run`.
- At this base, Session 2's `world/housekeeping/visits.py::apply_room_visit_boundary_events` is already present. `advance_run` still owns event persistence and invokes the operation inside its existing transaction after engine-event persistence. This JIT does not repeat or refactor that operation.
- `world/services.py::advance_run` keeps the existing post-commit runtime mark/invalidate rules. The new tests must not change those rules.

Durable source state consists of the Run time/revision, open Activity and StaffTask state, RoomVisitRequest status/deadline and causal event, private response rows, and immutable WorldEvent/Evidence outcomes. SimPy environment, timeout and process objects are disposable and reconstructed from that SQL state. A room visit's arrival event and request are created/persisted before a runtime is rebuilt; the reconstructed runtime consumes the pending request deadline. The request deadline is authoritative, not a serialized event object.

## Planned behavior proofs

1. Add a focused real-service test for a persisted pending room visit. Create the request through the existing service path, build a fresh `RunRuntime` from SQL, and advance it through the persisted deadline. Assert the Run reaches the deadline, the request transitions once from pending to expired and clears `active_task`, the cleaning Activity becomes interrupted and the task paused, and exactly one interruption event and requester-scoped `PERMISSION_NOT_GRANTED` experience are persisted with the interruption causally linked to the deadline event. Confirm no other resident receives the private result. Use the existing room-visit fixture conventions and suppress unrelated need-driven boundaries as current tests do.

2. Extend the existing `StaffWorkOpportunityTests.test_all_room_occupants_allow_then_cleaning_completes_once` behavior path so that after consent has durably resumed cleaning, the test creates a fresh `RunRuntime` from SQL and advances through the cleaning completion using that runtime. Retain its externally visible assertions for one cleaning-start outcome, one staff-work completion, exact completion time, task/activity terminal state and serialized history. This demonstrates continuation from persisted running-cleaning Activity state after runtime reconstruction.

The two tests must exercise `RunRuntime` created after the relevant durable state is committed. A fixture-only assertion on snapshot shape, import/module shape, direct engine helper invocation, or a test that merely checks current source structure is not acceptable. Keep tests in the existing owning `world/test_services.py` class unless exact source/test evidence identifies a closer existing owner.

## Failure-first proof and acceptance

Before the test additions, run the focused pre-change tests to confirm the current baseline. For each new or extended reconstruction contract, make a temporary, reversible mutation to the exact snapshot input that the behavior consumes (omit pending room visits for the deadline case; omit open running service activities for the cleaning case), run only the affected test, and record that it fails at the intended externally visible expiry/completion assertion. Restore production source immediately, verify the mutation is absent, and rerun the focused tests. Do not commit a mutation or a test result receipt.

Acceptance:

- Exact-base review confirms the tests isolate SQL-to-`RunRuntime` reconstruction rather than only the synchronous boundary path.
- The deadline case observes one persisted deadline event, one linked interruption, one requester's private outcome, and no duplicate transition.
- The cleaning case observes one completed cleaning Activity/StaffTask and one completion outcome after rebuilding from the persisted running state.
- Both failure-first mutations fail for their intended behavior assertions, are restored, and the final focused tests pass.
- No production source or contract changes are required. If a mutation reveals a genuine product defect, stop before changing runtime behavior and send the exact defect and the smallest separate scope for review.
- `git diff --check` is clean and a fresh exact-diff review passes before handoff.

## Validation and exclusions

Run the two focused `StaffWorkOpportunityTests` after review and mutation restoration, then run the complete `StaffWorkOpportunityTests` class. Because this is a Django test-file change, run the full Django suite with the repository's standard `--parallel 4` gate if the focused tests and class pass. Use only the owner-isolated test project associated with this worktree, one test command per helper schema at a time, and clean only the exact helper after validation.

No application server, simulation Run creation/advancement outside tests, provider/model calls, source behavior change, schema/API edits, rollover change, delivery bridge, manager-owned parent-plan/knot-map edit, or cross-session resource access is in scope.

## Decision references

Preserve [ADR-0022](../../docs/decisions/0022-record-engine-owned-activity-outcomes.md), [ADR-0023](../../docs/decisions/0023-persist-scoped-room-visit-requests.md), [ADR-0040](../../docs/decisions/0040-category-level-housekeeping-work.md), and [ADR-0053](../../docs/decisions/0053-run-owned-simpy-runtime.md). In particular, SQL owns current Activity and request state, while SimPy processes are reconstructed and never persisted.
