# JIT: Isolate deterministic same-time event ordering

## Status and authority

- Status: proposed implementation JIT; this plan authorizes no source or test edits by itself.
- Audit base: manager integration branch `a3a8783d04da4bf4a9836db1e7861c18e9a791fb`.
- Audit date: 2026-12-19.
- The exact-plan reviews passed at `7cfe660f6034249de89502cbb1d91f7a2477e9aa` before this implementation began. The manager integration refresh to `a3a8783d` adds the room-visit projection module and service compatibility change; `world/engine.py`, `world/test_engine.py`, and `world/run_runtime.py` remain unchanged, as do the selected helper, call site, and caller-owned index remapping. This refresh pins current integration state for final validation and handoff; it does not retroactively gate the already-authorized implementation.

## Purpose and selected boundary

Extract only the pure stable topological-ordering algorithm currently named `_stable_same_time_event_order` in `world/engine.py` into `world/engine_event_ordering.py` (public helper name `stable_same_time_event_order`). Keep `world.engine._stable_same_time_event_order` as a compatibility import and keep the call from `finalize_arrival_exposures` in the engine stream.

This is a narrow helper boundary, not a decomposition of `_engine_boundary_stream`. The helper combines two independent ordering constraints over a list of same-time event records: preserve each actor's input order and honor caller-supplied destination-arrival priorities. It resolves unconstrained ties by original event index and raises `RuntimeError` when constraints form a cycle. It currently uses only `collections.defaultdict` and `heapq`, accepts ordinary Python sequences/mappings, and has no SimPy, Django, ORM, or domain-catalog dependency.

## Current source and callers

- `world/engine.py` was 1,999 lines at source audit base `7cfe660f6034249de89502cbb1d91f7a2477e9aa` and remains unchanged through current integration `a3a8783d04da4bf4a9836db1e7861c18e9a791fb`. `_engine_boundary_stream` spans approximately lines 223-1945 and is one retained SimPy boundary operation with a rebuilt process/resource graph, deadline selection, boundary phases, event emission and serializable yields. Do not split it by phase or line range.
- `_stable_same_time_event_order` is approximately lines 55-93. Its sole production call is inside `finalize_arrival_exposures` at approximately line 308. The caller owns same-time event collection, per-destination arrival priority construction, event-list reordering, and remapping private exposure-recipient ordinals after reorder.
- Production engine imports are `world/run_runtime.py` (`EngineRuntime`) and `world/services.py` (one-shot boundary wrapper and private exposure contract constants). `world.services.advance_run` selects retained `RunRuntime.advance_one_boundary` when an owned runtime is supplied and the one-shot `advance_to_next_boundary` path otherwise. The worker/service remain the SQL commit, Run lock/revision/fence, provider recovery and invalidation owners.
- The broad test/consumer imports include `world/test_engine.py`, `test_api.py`, `test_bedroom_occupancy.py`, `test_manager_coverage_scenarios.py`, `test_notice_exposure_candidates.py`, `test_profile_longitudinal_run.py`, `test_reception_service.py`, `test_room_inventory.py`, `test_staff_room_time_sharing.py`, `test_staff_room_coallocation.py`, and `test_services.py`. Other consumers use `EngineRuntime`, event-contract constants or `advance_to_next_boundary`; they do not call the selected ordering helper.
- Direct lookup/patch scan at the audit base finds no `patch("world.engine._stable_same_time_event_order", ...)` site. The helper is imported directly by `world/test_engine.py`; retain its old `world.engine` name and lookup site. The only direct engine patch found is `patch("world.engine.simpy.Resource", ...)`, which remains unaffected.

## Observable behavior and evidence

The selected helper runs after SimPy has collected one phase's events. It must preserve actor-causal order and destination arrival order without changing SimPy's own queue execution order. After reordering, the caller must continue to associate each private exposure-recipient entry with its exact arrival event ordinal; public event payloads must not gain private recipient metadata.

Existing falsifiable behavior coverage at source audit base `7cfe660f6034249de89502cbb1d91f7a2477e9aa`, unchanged through current integration head `a3a8783d04da4bf4a9836db1e7861c18e9a791fb`:

- `world/test_engine.py::ReconstructedSimPyTests.test_same_time_ordering_preserves_actor_and_destination_contracts_without_false_cycle` directly calls the compatibility name. Its fixture requires one actor's before/arrival order, another actor's arrival/after order, and the caller's destination arrival priority to all hold together.
- `world/test_engine.py::ReconstructedSimPyTests.test_equal_time_arrivals_capture_prior_callback_only` exercises real SimPy arrival callbacks and verifies that later equal-time arrivals see earlier callback arrivals, while exposure metadata remains attached to the correctly reordered event.
- `world/test_engine.py::ReconstructedSimPyTests.test_same_time_events_keep_simpy_queue_order` protects the engine's existing event order when simultaneous travel and activity completion are processed.
- `world/test_engine.py::ReconstructedSimPyTests.test_run_runtime_reuses_environment_with_rebuild_path_semantic_parity`, `test_retained_and_rebuilt_same_destination_arrivals_preserve_exposure_behavior`, and `test_retained_and_rebuilt_processes_match_behavior_across_distinct_destinations` protect the surrounding retained-runtime/rebuild behavior. They are integration boundaries and remain unchanged.
- `world/test_notice_exposure_candidates.py` covers persistence of event-time exposure metadata and exact event association through the service boundary. It is boundary evidence, not a reason to move SQL or event writing into the new module.

The complete engine test file has 3,051 lines, 87 test methods, and two classes (`ReconstructedSimPyTests` plus `HousekeepingDemandBoundaryTests`). It intentionally covers several operation areas through one reconstructed-SimPy boundary fixture; do not split or move tests merely to mirror the proposed helper module.

## Engine phase and ownership map

`_engine_boundary_stream` clones and validates the persisted semantic snapshot, creates one SimPy environment and declared resources, rebuilds active processes and timers from persisted activities/requests, then advances to one meaningful boundary. At the current time it drains due SimPy callbacks, captures and finalizes arrival exposure, and settles meal preparations. It can yield immediately for current-time service/outage events or failures. Otherwise it computes the next time from SimPy work, need thresholds/deferrals, task and offer deadlines, room/reception deadlines, housekeeping generation, staff transitions, scenario events, and the observation cap. It integrates needs and preparation timers, emits typed completion/expiry/transition outcomes in the existing ordered loops, drains same-time finish callbacks, settles due preparations, and yields a detached serializable state. The selected helper is called only inside the arrival-exposure finalization subphase; it does not choose the next boundary or own any state transition.

`EngineRuntime` retains the generator and SimPy environment across calls and returns a detached `deepcopy` boundary state with private stage deadlines removed. The `RunRuntime` wrapper adds Run identity, revision, owner and fencing validation. `world.services.advance_run` advances the retained runtime when supplied, otherwise reconstructs a one-shot engine from the SQL snapshot; the service validates/commits the result and invalidates or retains the runtime based on transaction outcome. ADR-0053 keeps SQL authoritative and requires reconstruction after restart, generation change, ruleset mismatch, or unexpected revision, with semantic continuation rather than serialization of SimPy internals.

## Bounded implementation acceptance

1. Move the algorithm unchanged to `world/engine_event_ordering.py`; the module depends only on the Python standard library and has no import from `world.engine`.
2. Import the function into `world.engine` under the existing private name. Leave `finalize_arrival_exposures` and its call site in place so old imports and any future patch at the existing lookup name continue to resolve.
3. Keep original-index stable tie resolution, actor event edges, destination-priority edges, cycle detection and exact exception type/message. Do not reorder events outside the helper's current phase input.
4. Keep event payloads, public exposure privacy, event sequence assignment, recipient metadata remapping, same-time phase ordering, resource queue semantics, and simulation time unchanged.
5. Run the focused engine tests covering the three behaviors above and any narrow new helper test justified by the exact implementation review. Run full Django validation required by the owner integration workflow before handoff.
6. Prove test sensitivity: mutate the helper so destination priority is ignored or reversed; the direct actor/destination behavior assertion must fail. Restore the implementation and rerun the affected tests. If a negative cycle test is added, demonstrate it fails when cycle rejection is removed, then restore.
7. Obtain fresh exact-head independent source review and green hosted required checks for the eventual implementation. Do not change PR metadata after hosted CI starts.

## Explicit exclusions and ownership

- Do not extract, split, rename or restructure `_engine_boundary_stream`, `EngineRuntime`, or the one-shot wrapper.
- Do not add another SimPy environment/runtime owner. `RunRuntime` remains the one per-Run in-memory owner; its persisted snapshot and SQL reconstruction contracts remain unchanged.
- Do not change event producers/consumers, causality, event priorities, transition phases, physical-exposure candidate coverage, D1 boundaries, or API/serializer behavior.
- Do not move ORM, SQL transaction, Run lock, revision/fencing, command receipt, provider-attempt, or commit/rebuild logic from `world.services` and `world.run_runtime*`.
- Do not edit historical migrations or the shared source-decomposition parent plan in the implementation slice unless separately assigned.

## ADR and invariant compatibility

This helper-only extraction records no new product behavior or runtime architecture. Preserve ADR-0003/0013 replay and exclusive mutable Run state, ADR-0022 typed event outcomes, ADR-0050 exact callback-order exposure capture, and ADR-0053's single fenced RunRuntime, SQL-authoritative boundary commits, restart reconstruction and semantic continuation requirements. Preserve simulation invariant 7: same-time events remain complete, ordered, causal and replayable. No ADR amendment is proposed for moving the pure algorithm.

## Reopen and stop conditions

Reopen this JIT only after refreshing its exact base and confirming the helper and tests remain at the mapped call sites. Stop for a new plan review if extraction would change the order relation, alter caller-owned event/index mapping, require a new runtime owner, or overlap a concurrent edit to `world/engine.py` that changes the selected function or call site. Any broader SimPy refactor remains a separately assigned and reviewed slice.
