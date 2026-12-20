# SQL-to-engine Run snapshot projection JIT

Status: plan-only candidate refreshed against exact PR #358 head `eb2ccfb53b06c0f9b0746501de5fb92d51a04afa`. No source edits are authorized until this exact plan receives fresh independent review.

## Bounded responsibility

Move the read-only SQL-to-engine snapshot projection currently implemented by `world.services._snapshot` into `world/runtime/snapshot.py`. Keep `world.services._snapshot(run)` as a compatibility wrapper and preserve the call-time `_scenario_event_schedule` collaborator so existing service patches continue to affect both direct snapshot reads and runtime reconstruction. Keep model queries, relation loading, filters, deterministic ordering, field shaping and the returned snapshot contract unchanged. The new runtime module must not import `world.services`.

This projection is the source for cold `RunRuntime` reconstruction and for rebuild-per-advance execution. It is one cohesive SQL read/engine-state mapping operation. It is read-only: Run transactions, Run/Boundary locks, revision and provider fences, command completion, runtime invalidation, event writes, and engine advancement remain in their existing owners. Do not move any persistence, decision, provider or event behavior, alter engine state shape, or add a new framework/API.

## Exact source and compatibility map

At the exact candidate base `eb2ccfb53b06c0f9b0746501de5fb92d51a04afa`, `world/services.py::_snapshot` spans lines 2058-2342. It projects persisted Run time and observation settings; people, location and current bedroom-entry context; activities and deferred staff responses; meal/party/reception state; connections; preparation, staff and room-visit work into the engine dictionary. It assembles rows with the current query filters, `select_related`/prefetch choices, and explicit ordering. `_scenario_event_schedule(run)` is the only service helper passed through the operation; three `world/test_reception_service.py` cases patch that lookup by its `world.services` name.

The returned operation is consumed through a callback: `world/services.py:4050` supplies `_snapshot` to `create_run_runtime`, and `:4106` supplies it to `prepare_advance_boundary`. `world/runtime/lifecycle.py:125` calls the reconstruction callback after refreshing and ruleset-validating the Run. `world/runtime/advance.py:57` calls it only when no warm runtime is present. The longitudinal profiler imports `_snapshot` from `world.services` at `world/management/commands/profile_longitudinal_run.py:174` and uses it at `:205`; retain that name and behavior for the profiler, callers and tests.

The facade should delegate as `build_run_snapshot(run, scenario_event_schedule=_scenario_event_schedule)`, with the new module importing its models, codex values, schedule, connection and location projection dependencies directly. It must not look up service globals or import the facade. Keep `_location_state`, `_connection_state_snapshot` and `run_schedule_for` owned by their current modules. Do not change the Run lifecycle/advance owners or replace their dynamic callback injection.

## Behavior and validation

Preserve snapshot values, stable collection ordering, current filters and query/relation behavior. Verify by running existing behavior tests through the `world.services._snapshot` compatibility surface, including the snapshot and persisted-replay coverage in `world/test_services.py`, the staff-room/coallocation snapshots in `world/test_staff_room_coallocation.py` and `world/test_staff_room_time_sharing.py`, `world/test_room_inventory.py`, `world/test_party_meal_plans.py`, `world/test_reception_service.py`, and `world/test_notice_distribution.py`. The three reception tests patch `_scenario_event_schedule` and must still observe their patched result. Exercise both cold reconstruction and rebuild-per-advance through the existing Runtime/service tests. No new shape-only/change-detector test is needed: existing tests assert actual engine behavior and persisted domain outcomes from the produced snapshot.

For Django source changes, run the full serial Django suite with `--parallel 4` as required by the owner workflow, plus Django system checks and `git diff --check`. First run focused relevant tests during implementation; fix failures before handoff. Obtain a fresh exact-diff review after implementation, then hand the reviewed commit to the manager-owned PR #358. Do not create a separate PR or edit the shared branch.

## Reopen and stop conditions

Stop and refresh/re-review the JIT if extraction requires changing snapshot contents or ordering, moves SQL write/lock/fence ownership, changes the snapshot callback signature, creates a dependency cycle, or breaks a caller/patch contract. Reopen scope only if source review proves the projection is not one responsibility or cannot move without an engine contract change; otherwise keep the bounded compatibility wrapper and proceed.
