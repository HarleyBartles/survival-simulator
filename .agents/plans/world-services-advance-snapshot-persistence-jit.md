# `advance_run` snapshot persistence leaf JIT

Status: proposed implementation child of the active Run lifecycle workstream. Exact source base: shared integration head `d8d692323e3fe86a73b4ddc5f3be873e372210c2`. Owner branch: `codex/world-services-advance-persistence-20261220`.

## Goal and bounded responsibility

Extract the ordered application of a completed SimPy boundary snapshot from `world.services.advance_run` into `world/runtime/advance_persistence.py`. This phase updates the locked Run's person, activity, task, and work-offer rows from `result`, and returns the in-memory maps and pre-advance evidence consumed by the later event projection. It is a persistence-backed operation, not a second transaction or an engine/runtime owner.

Keep these responsibilities in `advance_run`: initial Run lock, expected-revision and runtime-lease checks; capture of the source Run revision; `transaction.atomic` extent; event sequence allocation and engine-event projection; candidate/history evidence and causal checks; connection, meal, reception, staff and room effects; decision freezing, coverage/revision finalization, command receipt, runtime invalidation and public response. The module must not import `world.services`.

## Exact source map and ordering

On the exact base, `world/services.py:5932-7652` is `advance_run`. Its main SQL transaction is `6022-7629`, following engine/provider preparation and the separately extracted no-future-work terminal transaction (`world/runtime/advance_completion.py`). The transaction first locks `Run` at 6023, rejects revision drift at 6024-6025, and validates the matching runtime lease at 6026-6028. The proposed leaf is the next ordered phase, lines 6029-6117:

1. Capture source simulation time and event-sequence cursor, and read current staff-break windows.
2. Apply engine simulation time and increment Run revision in memory.
3. Load/update people, including location, intention, pressure deferrals and normalized need fields; bulk-update in current code order.
4. Build the Activity snapshot and event-time lookup, load current Activities with current relations, and capture pre-advance Activity status/stage/wait state.
5. Apply Activity fields and timestamps, bulk-update Activities, clear a matching observation boundary, and save the Run at the current point.
6. Apply the StaffTask snapshot to the existing task objects; load and apply work-offer status/key updates.
7. Return the phase outputs required downstream: source time, source event cursor, staff-break windows, people by code and id, locations by code, Activities, pre-advance Activity state, tasks and work offers.

The next statements allocate `next_event_sequence` and initialize event-projection accumulators. Later uses include source coverage provenance (`source_simulation_time`, `source_sequence_cursor`), staff eligibility (`staff_break_windows`), event/person/activity causal projection (`people_by_code`, `people_by_id`, `locations_by_code`, `activities`, `activity_states_before_advance`), and domain event persistence (`tasks`, `work_offers`). Do not move or reorder that consumer phase.

## Module and compatibility contract

Add a frozen data carrier such as `AdvanceSnapshotState` in `world/runtime/advance_persistence.py`, plus one named function such as `persist_advance_snapshot_state(current_run, result, engine_snapshot, ...)`. The helper is called inside the existing `advance_run` atomic block, after its Run lock and both existing checks. It must not open/close a transaction, lock another row, re-check a fence, complete a command, invalidate a runtime, or perform provider/SimPy work.

To preserve existing dynamic service lookup and patch behavior, pass the call-time `world.services` collaborators explicitly: the current `run_schedule_for`, `pressure_decimal`, `NEED_MODEL_FIELDS`, and the `Person` and `Activity` model symbols used for manager bulk updates. Task and offer rows continue to be loaded from their current Run relation managers as before; do not add separate model queries. The new module may import stable enum/status definitions and other dependency-neutral types directly; it must not import the services facade or retain stale service aliases. Keep `advance_run`'s signature, `world.services.advance_run` caller path, all query shapes/select-related fields, bulk-update field lists, event timestamps, and SQL write order unchanged.

This phase is grouped because all four row families are the current SQL projection of one immutable SimPy result and their mapped ORM instances are consumed by one subsequent event projection. Do not broaden this to event-row construction, domain-event loops, API output or hotel operation modules. If hidden/local patch behavior or data dependencies make these outputs require a generic collaborator container, retain the current phase and document the exact blocker instead of adding one.

## Behavior and validation

Reuse existing public `advance_run` behavioral tests; do not add a file-layout or import-shape test. The current service suite exercises people pressure/location persistence, activity state and completion timestamps, staff task and work-offer outcomes, event ordering, replay, stale revisions, lease fencing, provider attempt behavior, atomic rollback and command receipts. First identify the specific tests that establish each output and run the smallest relevant set before editing; run `world.test_services` and `world.test_run_runtime_commands` after the extraction. If a genuine behavior gap appears, add only a falsifiable behavior assertion and demonstrate the intended mutation makes it fail before restoring the implementation.

Exact-diff review must verify: identical query and update order; snapshot updates remain after the locked Run/revision/lease checks and before event projection; exceptions roll back snapshot rows together with the later event/domain writes; all existing service-level patches still intercept the helper dependencies; and no later path reads altered or missing phase state. No behavior, schema, API, provider, model, Run or runtime-owner change is intended. `git diff --check` and Python compile checks apply.

## Stop and rollback

Stop before source edits if current source has drifted from the mapped responsibility, the phase's outputs cannot be represented explicitly without moving event/domain ownership, or existing service-level patch interception cannot be kept. Revert only this isolated extraction if behavior/order/atomicity changes; preserve earlier integrated commits and compatibility names.
