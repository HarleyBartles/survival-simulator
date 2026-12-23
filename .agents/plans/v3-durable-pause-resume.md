# V3 durable Run pause and resume

## Goal and observable acceptance

Implement durable pause/resume for v3 Runs through the existing serialized `RunCommand` and fenced worker boundary. A successful pause stops simulation advancement after all earlier accepted commands reach terminal receipts. While paused, new advance and resolve requests are rejected without creating commands. Resume is durable and idempotent, restores the Run to running, and can update the observation end using the existing request field. Neither transition advances simulation time. V2 remains historical and read-only. Stopping or restarting a worker process is not a simulation pause.

POST responses remain `202` with the actual queued command identity/status; the client must not report the transition complete until the command receipt is `complete`. Duplicate keys return the original receipt and conflicting reuse remains rejected. Uncertain outcomes can be reconciled with the existing idempotency lookup. Worker replacement must preserve paused state and must not advance until an explicit successful resume.

## Contract and dependencies

- Depends on the merged Run-owned v3 runtime, existing Run statuses (`ready`, `running`, `paused`, `complete`), command sequence and idempotency constraints, lease fencing, and SQL-backed receipts. No schema migration is expected unless source inspection disproves that.
- Pause commands run after all commands accepted earlier. The successful pause transaction writes Run status and the pause command completion receipt atomically under the worker fence. Earlier commands are not cancelled.
- Resume is accepted only from `paused`. It atomically changes status to `running`, optionally validates and writes `observation_end_seconds`, and completes its receipt under the fence. Simulation time, world state and event history remain unchanged by the status transition. An active bound cannot be changed before it is reached; resuming after a reached bound requires a later bound or explicit null to continue without one.
- An observation end is inclusive: advancement is capped at it, all domain timers due exactly there are settled, the Run becomes paused in the same transaction, and the advance receipt reports `observation_window_ended`. No boundary may pass the end.
- Advance, resolve, pause and resume validation use locked current Run state. Reject new advance/resolve while paused, duplicate pending transitions, and transitions from complete Runs.
- The worker continues polling while paused so it can process resume, but must not execute a later advance while paused. A stale worker cannot write status or receipt after losing fencing generation.
- `/api/health/` reports API/database/schema readiness and `/api/decision-providers/` reports provider readiness; neither proves a Run worker is available. Add a Run-scoped lease signal to the v3 detail projection and label it as lease state, not worker-process readiness. The durable command receipt remains authoritative.
- UI durable controls replace the local-only “Pause auto-advance” implication. Auto-advance is a client loop; explicit durable controls show queued/running/complete/failed truth. Pausing stops client auto-advance. Reload into a paused Run must show the persisted state.
- V2 API rejection and historical UI read-only behavior remain unchanged.

## Implementation tasks

1. Add focused service/worker tests proving current v3 pause/resume rejection and paused advance behavior fail for the intended reasons. Inspect command claiming/sequence and v3 observation-end completion paths; confirm status writes follow the Run-first lock/fence protocol.
2. Implement fenced worker handlers for pause and resume. Commit Run status, optional observation end, result and completion receipt atomically. Preserve idempotency and fail-closed behavior on stale owners or uncertain commits.
3. Update API validators to allow only valid transitions and reject paused advance/resolve, complete Runs, duplicate pending transitions and unsupported resume payloads. Preserve v2 409 behavior and HTTP response shapes.
4. Add worker recovery coverage: pause and receipt commit once; replacement worker stays paused; resume restores running at identical simulation time; stale owner cannot transition; duplicate request returns the original command; prior queued commands precede pause; later advance is rejected until resume.
5. Add frontend API/state and controls. Poll command receipt to terminal status, display queued/running distinctly, stop auto-advance on pause, reload into paused state accurately, and allow explicit resume. Keep v2 controls read-only.
6. Add a bounded Run-scoped runtime lease observation to v3 detail and UI. Test unclaimed, active and expired lease states; do not represent lease presence as global process health. Update OpenAPI, route/UI inventory and this roadmap. ADR-0069 records the pause/resume contract; assess code against ADR-0060 and ADR-0069.

## Verification and stop conditions

- Demonstrate new negative API/worker tests fail before implementation for the unavailable v3 transition/paused advancement they cover, then pass after the fix. Tests must prove the actual path and durable state, not only response wording.
- Run focused Django command/API/recovery tests, relevant frontend tests and typecheck/lint, then the repository pre-commit gate as applicable. Preserve MySQL historical Run records and inspect schema current before any local Run check.
- Use a representative live v3 Run to pause during active operation, observe a completed pause receipt and unchanged simulation time, replace/restart the worker and confirm it stays paused, then resume and observe continued progress. Keep run evidence outside the repo.
- Stop if transactional pause/resume cannot be made atomic with the existing receipt and fencing protocol, request semantics cannot distinguish queued from completed, or a migration would alter retained historical data. Re-plan architecture first.

## Ownership seams

- `world/run_runtime_commands.py`: queue serialization, locked validation and transition eligibility.
- `world/run_runtime_worker.py` plus a small v3 worker boundary helper: fenced pause/resume execution and atomic receipts.
- `world/runs/views.py`: request contract and validation.
- `world/v3/tests.py`, `world/test_run_runtime_commands.py`, and `world/runs/tests/`: API, ordering, idempotency, fencing and recovery cases.
- `frontend/src/pages/SimulationPage.tsx` and adjacent API/hooks/components/tests: durable controls and truthful command lifecycle.
- `world/v3/projections.py` and `docs/api/openapi.yaml`: Run-scoped lease state distinct from process health and command outcome.
- `docs/api/openapi.yaml`, `.agents/roadmaps/version-three/roadmap.md`, and this plan: public contract and delivery tracking.
