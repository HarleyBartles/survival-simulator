# Restaurant seating boundary extraction JIT

## Status and authority

This is a behavior-preserving first slice of the restaurant boundary sequence in [the domain architecture and restaurant sequence plan](domain-architecture-restaurant-sequence.md). It is refreshed against exact `main@0d8f04b08ec04ba5239bdac80a6753d27e7bb8f4` after PR #331 merged. The #330 Run-owned runtime is already in the audited 591 base; current main adds no source changes above it, confirmed by diffing `world/engine.py` and `world/run_runtime.py`. PR #329 is docs-only scenario-authoring planning and does not change restaurant source or ADRs. PR #332 updates only collaboration and manager-loop documentation. It authorizes only an internal package extraction of the existing restaurant table inventory and seating allocator. It does not authorize new cooking, hob attendance, interruption, abandonment, takeover, spoilage, stock, staffing-duty or other simulation behavior. It does not authorize a schema, API, URL, migration, model-label or RunRuntime ownership change.

At slice start, Completed Artifact Custody classification: the newly merged restaurant sequence plan is active and mixed-scope, with later people/work interfaces, cooking/hob rules, stock, language and crisis integration still pending. Preserve the parent plan through this PR; this child JIT does not complete or retire it. The source decomposition plan is also still mixed-scope and remains tracked. Promote no architecture disposition beyond this focused package boundary.

## Source audit and selected seam

Restaurant behavior currently spans the engine and persistence service because seat allocation, meal request creation, staff-task acceptance, preparation lifecycle and completion are one ordered Run operation:

- `world/restaurant_seating.py` owns `meal_occurrence_opening_at` and the deterministic SimPy `RestaurantTableAllocator`. The engine builds the allocator from snapshot inventory, active persisted claims and frozen party cohorts; allocation and release events are returned with the boundary result.
- `world/restaurant_tables.py` owns the strict Pydantic table definition and deterministic inventory builder.
- `world/engine.py` owns the boundary timeline: resource construction, guest table requests, atomic seating/order transition in working state, table-release events, meal-ready timers, cancellation, and same-boundary ordering. It imports the allocator directly.
- `world/services.py::_snapshot` reconstructs persisted restaurant tables, active claims, meal requests, preparations, party cohorts and related schedule context for the engine. `advance_run` owns the fenced Run transaction and calls `_ensure_meal_work`, `_apply_meal_preparation_boundary`, and result persistence. The meal request creation, claim locking, task assignment, preparation row writes and completion/event persistence remain inside those existing orchestration boundaries.
- `world/models.py` owns durable `RestaurantTable`, `RestaurantTableClaim`, `MealRequest`, `MealCookSlot`, `MealPreparation`, `StaffTask` and `WorldEvent` labels, constraints and relations. They remain in place.
- `world/meal_capacity.py` owns kitchen-specific slot/duration validation and seeded cooking skill. It is not restaurant seating and remains unchanged.

The safe first seam is the existing pure/engine-local seating primitive plus the fixed table inventory definitions, grouped under `world.restaurant`. Moving the large engine boundary or Run-locked service writes would couple the extraction to ordering, transaction and patch-target behavior. Keep that orchestration in its current owners for this slice. The package establishes an import boundary for the existing seating concern without pretending the full restaurant workflow has already moved.

## Bounded change

1. Create `world/restaurant/__init__.py`, `world/restaurant/seating.py`, and `world/restaurant/tables.py`.
2. Move the current definitions unchanged: `meal_occurrence_opening_at`, `RestaurantTableAllocator`, `DEFAULT_RESTAURANT_TABLE_CAPACITIES`, `RestaurantTableDefinition`, and `restaurant_table_definitions`.
3. Retain `world.restaurant_seating` and `world.restaurant_tables` as compatibility façades that re-export the exact original objects. Keep engine and test callers on those paths in this first slice unless an existing internal import can be switched to the package without changing test patch targets; do not force a bulk import migration.
4. Keep `world.meal_capacity`, `world.engine`, `world.services`, `world.models`, migrations, API/OpenAPI, route composition and RunRuntime ownership unchanged. No new façade around the transaction-owning `advance_run` is introduced.
5. Do not rename catalog values, event kinds, table codes, resource keys, serialized fields, query order, party matching, arrival cutoffs, table choice, event chronology, claim ownership/release, seat wait policy or preparation timer behavior.

The move must not alter behavior described by [ADR-0029](../../docs/decisions/0029-durable-demand-backed-meal-service.md), [ADR-0031](../../docs/decisions/0031-purposeful-meal-seat-waiting.md), [ADR-0034](../../docs/decisions/0034-independent-meal-preparation-slots.md), [ADR-0039](../../docs/decisions/0039-explicit-party-meal-invitations.md), [ADR-0041](../../docs/decisions/0041-party-table-joining.md), or [ADR-0053](../../docs/decisions/0053-run-owned-simpy-runtime.md). In particular, preserve ADR-0034's current pause/resume remaining-time and preparation-transfer contract. The later proposal that cooking proceeds through interruption and can be handed to a cook already at the kitchen conflicts with that accepted rule and remains excluded until an ADR-0029/0034 reconciliation is accepted in its own slice.

## Validation and falsifiable evidence

- Run focused existing behavior coverage for the allocator, party plans, seat waiting, meal capacity/requests, completion and Run rebuild paths. Tests must exercise actual arrivals, party cutoffs, table selection/claim/release, meal request ownership, preparation-ready timing and replay/rebuild behavior. Do not add tests that only assert the new import path or compare symbol identity.
- Run the full Django suite with `--parallel 4` because this extraction touches Django-facing service/engine modules and must detect accidental import or behavior fallout. Run applicable frontend checks only if the diff touches frontend files; this slice should not.
- Run the repository's changed-file lint/type/static gates, Django system and migration checks applicable to the changed Python modules, and `git diff --check`.
- Fresh independent exact-head review must verify the old imports remain usable, moved definitions preserve code/field/event semantics, and no ORM transaction, database/model label, resource ordering or API behavior moved.

## Stop conditions

Stop and return for a refreshed design if the package move requires changing table allocation, party cohort semantics, meal request/claim atomicity, task ownership, pause/transfer behavior, same-time ordering, database labels, schema/API, RunRuntime ownership or old import patch targets. Do not use this slice to make the current cooking/hob/takeover proposal appear accepted. If reviewers find the package boundary is only cosmetic or existing tests do not protect a moved behavior, retain the current modules and recommend a better evidence-backed seam rather than broadening into the engine or transaction owner.
