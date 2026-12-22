# V3 implementation clearance map

Source base: `a3c9f2a92a08e48e6703865bd5562245234d4de0` (`origin/main`). Refreshed against `1ed9b5de` on `codex/v3-simpy`, including durable v3 guest restaurant/kitchen and housekeeping journeys, the Run-owned worker and recovery protocol, and the typed Qwen scene/provider ledger boundary with bounded same-person applied-choice history. V2 ADRs, invariants, roadmaps and feature map are historical inputs, not vetoes. V3 work may delete, change or supersede any ADR; durable guidance must follow demonstrated v3 behavior.

## Retain: shell, history and data

- Django project, auth, URL routing and React app: the user requires the existing application shell/UI.
- `Run`, `WorldEvent`, person/activity/decision history records and migrations: consumed by `world/runs/projections.py`, `world/history/` and API history routes; React `SimulationPage`, person history and playback consume those projections. Keep migrations and rows readable; do not rewrite or delete historical data.
- Study records and historical study endpoints: `world/runs/setup/views.py` has capacity-study setup and related persisted evidence. Existing study history remains readable even when creation/execution is unavailable.
- Provider integrations and typed person choice concepts: reuse selectively behind v3 APIs; no assumption that v2 packet or runtime internals remain.

## Replace/remove for v3 execution

- `world/engine.py`, `world/run_runtime.py`, `world/run_runtime_worker.py`, `world/run_runtime_commands.py`, `world/runtime/`, `world/runs/advance_coordinator.py`, `world/runs/advance_persistence.py`, and `world/services.py` advance/resolve path collectively implement the v2 boundary stream and its worker lifecycle. Replace with a v3 Run actor and explicit durable boundary; do not retain as a second engine.
- `world/bootstrap.py` and scenario construction are v2 initialization policy. Replace with a declared seeded v3 start and sandbox defaults plus per-Run override. Preserve only reusable typed data where it serves the new model.
- V2 execution test families (`test_engine`, runtime worker/command integration, advance/service behavior, bootstrap/scenario behavior) are not permanent architecture requirements. Retain assertions only when they prove v3 observable behavior; delete or rewrite tests coupled to removed internals.
- Kitchen/restaurant and housekeeping v2 packages are behavioral references. Replace their orchestration when lifecycle rules or model differ; preserve historical SQL/read projections until v3 historical access is proven.

## Temporarily unavailable at first cut

- Rich scenario templates, reception/accommodation, group meal invitations, broad needs and outbreak behaviors may be unavailable in v3 execution. Existing historical records remain readable. Before any main cut, name affected UI actions and return an explicit unsupported response with a concrete successor slice; no silent fallback to v2 runtime.
- Existing Run advance/resume for v2 in-progress Runs is not required. Detail/history remain available; incompatible advancement must fail clearly.

## Reuse only when it serves v3

- Django models/migrations for historical facts, authentication, command receipt patterns, provider-attempt accounting, and safe API projection utilities are candidates after tracing transaction ownership.
- Typed identities, person knowledge, causal event representation, provider clients and React map/person/history components are candidates; each requires contract-level fit review.
- SimPy 4.1.2 is retained for a single Run-owned environment. V2 engine process graph and resource reconstruction are not assumed reusable.

## First known seam and next clearance

`world/runs/views.py` dispatches v3 Run commands into the v3 owner. V2 command validation rejects execution, and `RunRuntimeWorker._execute` fails queued v2 commands with `historical_run_read_only`; historical detail reads use `world.runs.projections` and do not import the v2 `world.services` facade into the request shell. The v3 first-hotel path now has person-scoped guest restaurant/kitchen and housekeeping operations, a fenced durable choice boundary, a single Run-owned SimPy runtime, and a typed Qwen scene passed alongside the unchanged frozen packet. Scene and D1 POSTs have separate write-ahead submissions under one exactly-one-source v3 choice invocation. Restaurant and housekeeping events preserve their choice/request causality; guest access responses link to their originating housekeeping request, and consented cleaning links to the occupant response.

The v2 setup routes/tests were retired in `fb9432f9` and `ff89b5be`; remaining old scenario and capacity-study Run creation tests coupled to the removed v2 POST route were retired after the full suite confirmed that route is GET-only. Direct bootstrap/reference tests, the scenario-configuration read, roster preflight, and historical Run projection tests remain; v2 Run entry/dispatch replacement landed in `e3987b87`. The remaining generic lease/command test module was rewritten to exercise v3 Run creation, dispatch, durable commands, fencing and fail-closed historical v2 behavior; v2 boundary, pause and service-coupled assertions were removed after the route and worker contracts changed. The v3 scene/provider implementation is in `764414b9`; generated Qwen belief state is deferred and absent from the output contract and persistence. These are the justified first removals and replacements. The v2 `RunRuntimeHousekeepingSqlJourneyTests` service-worker class was retired after the full suite confirmed it still asserted v2 runtime continuation; v3 retains a fenced housekeeping journey and same-environment test in `world.v3.tests`. The v2 `world.services` / `world.engine` / `world.runtime` chain and most legacy domain packages remain. Current direct source consumers include the v2 longitudinal profiler, its environment checks, and extensive service/domain test modules. No current v3 module imports the v2 engine or service facade. Trace and retire or replace those consumers before removing the shared core; preserve historical serializers, provider rows, migrations and user data. V3 pause/resume still has no implemented contract. This branch remains a staged rebuild, not complete clearance.
