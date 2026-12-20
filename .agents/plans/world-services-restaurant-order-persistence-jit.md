# Restaurant meal-order and table-claim persistence JIT

Status: Exact-plan review PASS for the owner dependency chain; implementation exact-diff review PASS on the owner candidate. The candidate is carried into manager PR #362; combined-head review and hosted validation are pending.
Owner implementation base: `95365d8cf79b1dfa00d19dbb82768ea255daf061` (includes the previously extracted post-eating service-completion dependency).
Current main and PR #362 base: `55b8645a014811a9a1be46b76c33f938f7ee53e7`.
The prior PR #361 candidate head was `95d441d3f8e4ca952ef70f350783bf1d02e2a908`; its service-completion implementation is now on main at `55b8645a`.
Parent workstream: [Hotel operations service-domain decomposition](hotel-operations-service-domains-workstream-jit.md).
Adjacent completed candidate: [Restaurant post-eating service completion](world-services-restaurant-meal-service-completion-jit.md), integrated in PR #361 and main at `55b8645a`.

## Objective and selected boundary

Move only the restaurant order/request and table-claim persistence block in `world.services.advance_run` into `world.restaurant.order_persistence`. The block starts by releasing durable table claims for ready meals whose EAT activities complete in the current engine result, so a table freed at this boundary can be assigned to a new order. It then consumes the boundary's `ORDER_PLACED` engine events, verifies the activity/person/location/window combination, idempotently creates or validates the owner-scoped `MealRequest`, creates or validates any `RestaurantTableClaim`, attaches the claim without changing an existing association, and returns the `meal_order_items` and persisted per-activity `meal_events` used by the following kitchen operation.

This is an ownership move with no product, API, route, schema or persistence-contract change. Keep it within the caller's existing `advance_run` transaction. Do not move RunRuntime ownership/fencing, event-row insertion, result ordering, decision refresh, kitchen task selection/acceptance, preparation assignment, revision or commit ownership. Keep the call at the exact current position before preparation-start event application.

## Source and compatibility map

At the owner implementation base, `advance_run` has already validated Run ownership and persisted the engine's ordered `event_rows` when the selected block begins. PR #361 contains the equivalent service-completion implementation under its manager cherry-pick `3dcc877f`; the order-persistence extraction is an adjacent source responsibility. The selected block first identifies EAT activities completed in the result. For each affected cohort, it locks ready requests and active claims, then releases the claim only when no other linked request remains unserved; this deliberately happens before the loop that applies new `ORDER_PLACED` result events. The same-boundary waiter test depends on this order.

The second part derives order result items from `result["events"]` in original order and resolves matching persisted `ORDER_PLACED` rows from the event sequences in `event_rows`. It validates that the activity belongs to this Run and the matching owner, that the activity target/window and owner's current location agree with the engine result, and that guest versus staff-break window ownership is valid. It obtains occurrence open/close bounds from the existing `_meal_occurrence_bounds` lookup. Pass that callback into the new module so the module does not import `world.services` or duplicate schedule semantics. It uses `get_or_create` for `MealRequest` and `RestaurantTableClaim` and preserves each existing conflict error and comparison. `meal_order_items` and the persisted event lookup map feed the following kitchen assignment block; no active-task or preparation code moves.

The new helper must be called from `advance_run` in place of the selected block and return the same two values. Keep `advance_run` responsible for the outer Run-locked atomic operation, bulk creation of event rows, ordered service of event items, later preparation processing and commit. The module may query and write restaurant request/claim rows only within that transaction. It must not open a nested owner workflow, call an HTTP view, or import the service module. The current API/compatibility entry point `advance_run` stays unchanged; there is no prior named helper/import path for this inline block.

## Runtime comparison and exclusions

Both kitchen preparation and housekeeping use the Run-owned `EngineRuntime`, durable `StaffTask`/`Activity` state, deterministic boundary settlement, causal `WorldEvent` history, SQL reconstruction and the same caller-owned Run fence/commit. That shared runtime contract is not a generic service-operation API.

Kitchen-specific ownership remains in `world.kitchen.preparations`: one durable `MealRequest` can acquire independent `MealPreparation` attempts, `MealCookSlot` ownership, cook-duty checks, per-order timers and ready/burn/retry/takeover transitions. Housekeeping-specific ownership remains in `world.housekeeping.demand` and `world.housekeeping.visits`: 06:00 demand from covered guest-use history, missed-task replacement, private occupant responses, access and visit deadlines. Cleaning proceeds through the common task/activity timer after access and has no per-order slot queue. No housekeeping rollover, kitchen lifecycle, staffing, runtime resource, or service-time policy changes are included.

## Behavior evidence and validation

Existing production-caller tests cover the selected behavior:

- `MealServicePersistenceTests.test_completed_table_can_be_reclaimed_by_waiter_in_same_persisted_boundary` verifies the old claim is released before a new same-boundary order reclaims that table, and checks `TABLE_RELEASED` precedes `ORDER_PLACED`.
- `MealServicePersistenceTests.test_service_entry_atomically_records_one_owner_scoped_meal_request` verifies one pending request is created from the actual persisted service-entry event with the matching owner, location, window, time and decision.
- `MealServicePersistenceTests.test_meal_orders_are_unique_by_activity_and_run_sequence` covers the durable duplicate identity constraints. The tested service-entry function still has to retain idempotent `get_or_create` and conflict behavior.

Read these tests and the full current class before editing. Add no helper-shape or change-detector test. Add a behavior assertion only for a concrete uncovered external contract, and prove that assertion fails under the corresponding targeted mutation before restoring it. After extraction, run the same-boundary claim test, owner-scoped service-entry test and the complete `MealServicePersistenceTests` class on the exact candidate. Also run Django system checks, migration drift check, compile validation for changed modules, and whitespace validation. Obtain fresh exact-diff review before handing the commit to the manager for sequential rolling integration; do not create a per-batch PR.

## Accepted decisions

Preserve [ADR-0029](../../docs/decisions/0029-durable-demand-backed-meal-service.md), [ADR-0034](../../docs/decisions/0034-independent-meal-preparation-slots.md), [ADR-0039](../../docs/decisions/0039-explicit-party-meal-invitations.md), [ADR-0041](../../docs/decisions/0041-party-table-joining.md), [ADR-0053](../../docs/decisions/0053-run-owned-simpy-runtime.md), and [ADR-0056](../../docs/decisions/0056-meal-window-duty-and-cooking-takeover.md). These decisions already own product semantics; this slice only changes code ownership.
