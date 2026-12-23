# V3 first hotel foundation and paired service journeys

- Status: active implementation plan for `codex/v3-simpy`
- Base: `5fa15616` (v3-only provider writer clear-down)

## Outcome

Deliver the first coherent v3 path inside Django/React: a declared seeded hotel, a fenced Run owner with one retained SimPy environment, durable decision boundaries and recovery, and person-driven guest restaurant/kitchen and housekeeping journeys. Preserve historical Run, event, study, and person-history reads. V2 execution remains unavailable for new advancement while its consumers are mapped and obsolete runtime code is removed in replacement-sized slices.

## Sequence and acceptance

1. Establish v3 package and persisted contract alongside historical schema. Acceptance: historical readers remain intact; a v3 Run has explicit version/settings/seed identity, durable room assignments, and a full qualified 24-hour cook rota including breaks.
2. Implement fenced Run owner and SQL snapshot protocol. Snapshot under verified MySQL isolation with Run-first writers; capture revision, decision-state version, lease generation and every recovery timer; construct after commit and recheck before publish. Acceptance: independent-connection Django/MySQL tests reject stale D1 answers, Qwen presentations, provider ambiguity, and fence changes; a writer attempting an independently updated provider state during snapshot collection remains fenced until the coherent read finishes; ordinary decisions retain the live environment.
3. Implement guest pressure as durable per-person state. Acceptance: stable seeded rate/tolerance, exact remainder growth at committed boundaries, individually scheduled crossings even without other work, D1 context and meal/deferral options, pressure definitions that match the individual rate and tolerance without conflicting shared thresholds, later reconsideration, and no duplicate growth after recovery.
4. Complete restaurant and kitchen journey. Acceptance: guest chooses and travels from assigned room to seating, orders the single all-day standard meal, qualified cook makes a D1 choice, preparation settles at original due time, cook absence burns while diner departure alone does not, and ready meal can be consumed. Each transition appears in person-scoped causal history; guest meal choice and cook work acceptance link to their initiating D1 requests. Exercise API and fenced worker paths with interruption/restart.
5. Complete housekeeping in the same first-hotel capability. Acceptance: housekeeper chooses a work category, engine picks the highest-priority reachable room deterministically, occupants can see and answer access requests in the existing React person panel, private access and consent/DND are enforced, guest stop requests preserve actual cleaner occupancy until a recoverable exit boundary, and outcomes appear in person-scoped causal history. The accepted work event links to the initiating D1 request; an occupant response links to the access request; and consented cleaning start links to the occupant response.
6. Adapt React surfaces and truthful unavailable states. Keep ADRs and canonical v3 contracts current; enumerate deferred scope and the next capability. The traced v2 engine/service/runtime/advance chain and its coupled behavior suites have now been removed; remaining clearance includes bootstrap/scenario policy, dormant domain packages and read-only diagnostics. Retain the shell, historical serializers, studies, migrations and user data while assessing those consumers.
7. Restrict provider-attempt writes to v3 choice invocations. The unused v2 decision and advance invocation creators and v1 source-lock writer branches are removed after tracing callers. Historical models and the read-only provider reconciliation path remain so persisted v2 provider evidence is available. Acceptance: v3 Qwen and D1 independent-submission/recovery paths remain fenced and tested; the new negative provider test proves the shared recorder cannot append a v2 submission, and a historical reconciliation test proves completed v2 provider evidence remains readable.
8. Remove v2 scenario configuration from first-hotel startup. Replace the legacy scenario catalog setup response with a v3-owned setup contract for the declared first hotel and its actual editable settings. Keep historical scenario manifests and Run summaries as read projections. Acceptance: new Run UI and API create a Run only from typed v3 start/settings, setup lists no v2 scenario or study arms, and historical v2 Run detail still renders its saved scenario summary.

## Ownership and stop conditions

Run coordination owns clock, fencing, commits, snapshots and shared phase order. Restaurant, kitchen and housekeeping own their lifecycle rules. Stop and reconcile before deleting a path with a live non-history consumer or before any migration would remove historical evidence. No v2 compatibility runtime is retained as a second execution architecture.

## Recovery and validation

Project SQL state is authoritative. Snapshot collection assumes MySQL `READ COMMITTED`, locks Run before projection rows, and uses Run revision plus decision-state version for coverage. Validate behavior with falsifiable failure-first tests and real independent-connection Django/MySQL worker paths. Final cut requires all supported CI contexts and an owner-isolated representative live Run with interruption/restart evidence; no main cut before these pass.

### Active decision-boundary correction

- The UI's resolve/advance choice is advisory. API admission, fenced worker execution, and the locked boundary commit each reject an advance when an owner decision is already due (`person_choice_due`).
- A time boundary that newly causes a pressure choice remains a valid committed boundary; the next command must resolve that choice before any later time advance.
- Acceptance: prove API rejection without command creation, queued-command worker rejection without clock movement, an independent-connection admission/execution race, and commit-time recheck rollback if owner choice becomes due after worker admission. Replacement-owner restart must not retry the failed advance or apply pressure growth twice.
