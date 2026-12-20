# Restaurant post-eating service completion extraction JIT

Status: Exact-plan review PASS; implementation and exact-diff review are in progress.
Exact owner base: `38d1216ef4ea5a70a13b073553403346656c75ab`.
Current main: `9ca062fbc5092b74cb126509557bb93deccf4618`.
Parent workstream: [Hotel operations service-domain decomposition](hotel-operations-service-domains-workstream-jit.md).

## Objective and boundary

Move the existing post-eating meal completion block from `world.services.advance_run` into `world.restaurant.meal_service_completion`. The operation handles only `ActivityEventName.COMPLETED` results for an `EAT` activity whose persisted `MealRequest` is still `READY`: transition that request to `SERVED`, set `served_at`, release its active restaurant table-claim cohort when all its requests have been served, require the persisted eating-completion source event, write the causally linked `MealServiceEventName.SERVED` event with the existing preparation/cook payload, and add that event to the caller's persisted-boundary event map.

This is a behavior-preserving ownership move. Keep the call at its current position in `advance_run`, inside the existing Run-owned atomic boundary. Do not move transaction, RunRuntime lease/fence, revision, engine-result settlement, generic event persistence, activity history, affected-owner selection, decision refresh, command receipt, or commit ownership. The helper must not open its own transaction or import `world.services`.

## Current source and ownership evidence

At the exact owner base, `advance_run` persists the engine boundary and the kitchen preparation outcomes before it scans `result["events"]` for completed eating activities. For each qualifying activity it currently locks the request, changes READY to SERVED, and records the serve time. If the request has a table claim, it locks the still-active claims for that cohort and releases the cohort only after no linked request remains unserved. It then looks up the persisted `ActivityEventName.COMPLETED` by activity ID, selects the latest completed `MealPreparation` when one exists, writes a `SERVED` event at the next database event sequence, and adds it to `persisted_boundary_events`. Room-visit boundary application follows this block, so preserve the existing ordering relative to both earlier kitchen persistence and later housekeeping application.

The operation has direct domain dependencies on `MealRequest`, `RestaurantTableClaim`, `MealPreparation`, and `WorldEvent`. A suitable explicit call boundary is `run`, the original result event list, the already loaded activities map, and the mutable persisted-boundary event map. Preserve iteration and source lookup order exactly. The helper may return no value; callers do not use a served-owner result. The existing public/service API has no named function for this inline block, so there is no additional compatibility import to preserve beyond the unchanged `advance_run` entry point.

## Shared runtime and distinct operation rules

Kitchen preparation and housekeeping both run through the single Run-owned `EngineRuntime` and the same persisted `StaffTask`/`Activity` timeline. Both depend on deterministic same-time settlement, causal source events, SQL-authoritative reconstruction and the existing Run lock/fence/commit boundary. Those are shared runtime needs for later SimPy work.

The domain lifecycles remain distinct. Kitchen preparation has `MealRequest`, per-order `MealPreparation`, `MealCookSlot`, independent preparation timers, cook duty, ready/burn/retry and takeover rules. Housekeeping demand is generated from covered guest-use history at 06:00, preserves missed-clean history, and room cleaning uses private `RoomVisitRequest` responses, access and deadlines. Once access is granted, cleaning uses the generic task/activity timeline; it has no per-order preparation slots. This extraction changes none of those mechanics and does not change active-cleaning rollover. It introduces no shared operation framework or runtime resource abstraction.

## Contracts to preserve

- Iterate only the engine result events in their existing order; ignore non-completion and non-`EAT` activities.
- Ignore missing meal requests and requests not in READY state.
- Keep request row locking, READY-to-SERVED transition, exact `served_at`, and cohort release predicate.
- Keep table cohort lock scope and update fields (`released_at`, `active_table_code`) unchanged; a cohort stays claimed while any linked request is not served.
- Require the persisted completion event for the same activity and preserve its causal sequence on the `SERVED` event.
- Preserve the existing latest completed preparation lookup, actor, location, decision link, payload keys and null values, event-sequence calculation, and insertion into `persisted_boundary_events`.
- Keep this operation before room-visit boundary application and within the caller transaction so a later failure rolls back request, table and event changes together.

No behavior, API, schema, route, serializer or ADR change is in scope. The current behavior is already specified by accepted [ADR-0029](../../docs/decisions/0029-durable-demand-backed-meal-service.md), [ADR-0034](../../docs/decisions/0034-independent-meal-preparation-slots.md), [ADR-0041](../../docs/decisions/0041-party-table-joining.md), [ADR-0052](../../docs/decisions/0052-schedule-aware-pre-service-meal-wait.md), [ADR-0053](../../docs/decisions/0053-run-owned-simpy-runtime.md), and [ADR-0056](../../docs/decisions/0056-meal-window-duty-and-cooking-takeover.md). No new durable choice is introduced.

## Behavior coverage and validation

The production-path tests already exercise this operation through `advance_run`:

- `MealServicePersistenceTests.test_cook_completion_releases_its_slot_and_eating_serves_once` proves the actual EAT completion path reaches SERVED exactly once. Its current assertions do not check the new SERVED event's causal source or payload. Extend this existing test to assert that the event points to the persisted completion event for the same eating activity and carries the exact request, latest preparation, cook and preparation-duration values.
- `MealServicePersistenceTests.test_completed_table_can_be_reclaimed_by_waiter_in_same_persisted_boundary` proves the completed order releases its table before a waiting guest claims it in that same boundary, including TABLE_RELEASED-before-ORDER_PLACED event order.

Read both tests and the rest of the class before editing. Do not add a test that merely proves the helper exists or that a wrapper calls it. The causal-source and payload assertions above close the concrete served-event coverage gap. Prove the causal-source assertion fails when its matching persisted completion sequence is omitted, restore the behavior, and show the test passes. For the ownership-only move, run the two named real-caller tests and the full `MealServicePersistenceTests` class after extraction.

Run Django system checks, migration drift check, Python compile validation for changed modules, and whitespace validation. Obtain fresh exact-diff review after implementation. Keep the owner branch isolated and hand reviewed commits to the manager for serialized inclusion in the rolling accumulation; do not create a per-batch PR.

## Exclusions

Do not change request creation, seating or table allocation, meal readiness/preparation timers, cook-slot assignment/refill, D1 choices, meal windows, duty/takeover, service projections, housekeeping demand/visits, RunRuntime delivery, active-cleaning rollover, or generic staff-work/operation abstractions. Keep the current manager-owned integration target and source ownership intact.
