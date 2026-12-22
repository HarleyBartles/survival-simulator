# V3 implementation clearance map

Source base: `a3c9f2a92a08e48e6703865bd5562245234d4de0` (`origin/main`). This is a working map; dispositions are based on the consumers listed below and will be revised as v3 replaces them. V2 ADRs, invariants, roadmaps and feature map are historical inputs, not vetoes. V3 work may delete, change or supersede any ADR; durable guidance must follow demonstrated v3 behavior.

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

- Django models/migrations for historical facts, authentication, command receipt patterns, and safe API projection utilities are candidates after tracing transaction ownership.
- Typed identities, person knowledge, causal event representation, provider clients and React map/person/history components are candidates; each requires contract-level fit review.
- SimPy 4.1.2 is retained for a single Run-owned environment. V2 engine process graph and resource reconstruction are not assumed reusable.

## First known seam and next clearance

`world/runs/views.py` enqueues ADVANCE/RESOLVE/PAUSE/RESUME and serves command status; `RunRuntimeWorker` dispatches those commands into `services.advance_run/resolve_decisions/continue_run`. Replacing that route requires a v3 command contract and preserving status/history read endpoints. Begin v3 package/Run identity and actor boundary alongside current code, then switch command dispatch only when a durable v3 actor path exists. No v2 files are deleted yet because their active consumers and route replacement are still live; the first deletion must accompany a real v3 replacement.
