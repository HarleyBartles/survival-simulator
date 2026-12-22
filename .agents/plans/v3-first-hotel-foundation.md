# V3 first hotel foundation and paired service journeys

- Status: active implementation plan for `codex/v3-simpy`
- Base: `a3c9f2a92a08e48e6703865bd5562245234d4de0`

## Outcome

Deliver the first coherent v3 path inside Django/React: a declared seeded hotel, a fenced Run owner with one retained SimPy environment, durable decision boundaries and recovery, then guest restaurant/kitchen and housekeeping journeys. Preserve historical Run, event, study, and person-history reads. Old v2 execution is unavailable for new advancement with an explicit response until replaced.

## Sequence and acceptance

1. Establish v3 package and persisted contract alongside existing historical schema. Acceptance: existing historical readers remain unchanged; a v3 Run has explicit version/settings/seed identity.
2. Implement Run-owned actor lifecycle and serialized durable commands. Commit a boundary and receipt atomically; decisions resolve outside SQL locks; committed effects reach the same paused environment. Acceptance: ordinary decisions retain runtime; stale fence, rollback, restart, or uncertain delivery discards it and reconstructs from committed projection.
3. Implement declared people, rooms/restaurant graph, movement, and simple qualified rota. Acceptance: deterministic seeded start and feasible person-centred decisions.
4. Complete restaurant seating/wait, ordering, cook choice, preparation deadline, attendance/burn and recovery. Acceptance: real API/worker journey, exact-deadline tie, departure, interruption and restart preserve causal history.
5. Complete housekeeping demand, category choice, room priority, private consent, DND, cleaning, guest return/stop and recovery. Acceptance: real API/worker journey with cutoff and consent timing behavior.
6. Adapt existing React surfaces and truthful unavailable states. Update ADR-0053 successor, v3 invariants and feature map; enumerate deferred v2 features and named continuation.

## Ownership and stop conditions

Run coordination owns clock, fencing, commits, snapshots and shared phase order. Restaurant, kitchen and housekeeping own their lifecycle rules. Stop and reconcile before deleting a path with a live non-history consumer or before any migration would remove historical evidence. No v2 compatibility runtime is retained as a second execution architecture.

## Recovery and validation

Project SQL state is authoritative. Snapshot collection must state and prove its MySQL isolation/locking assumptions, with writer coverage for the change token. Validate behavior with failure-first application tests and real independent-connection Django/MySQL worker paths. Final cut requires all supported CI contexts and a representative owner-isolated live Run with restart point; no main cut before these pass.
