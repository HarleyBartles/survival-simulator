# Hotel operations test capability and Batch C JIT

Status: Active implementation plan

Base: `34a9dd7282e5a32aabe26caffafafbc172b18ed0`

## Objective

Audit and improve the operation test capability without changing production behavior. Make three persisted journeys legible and falsifiable: demand creates eligible staff work and a choice; a room visit proceeds through private consent/access into cleaning evidence; and a meal invitation/order proceeds through seat and order FIFO, cook-task acceptance, preparation and completion. Preserve smaller tests for distinct edge contracts rather than hiding them inside broad journeys. Reconcile Batch C dinner-study documentation without turning mechanics coverage into study evidence.

## Current source contracts

- `world/test_services.py` owns coordinator transaction, persistence, boundary recovery and cross-domain behavior coverage. Do not move Run transaction or replay assertions merely to create domain purity.
- `world/test_staff_offers.py` covers supervisor task offers, recipient consent, stale/expiry and same-boundary ownership. Its existing single-order meal test can prove offer-to-claim semantics, but cannot establish FIFO ordering.
- `world/housekeeping/tests/test_demand_lifecycle.py` covers daily demand selection, overdue priority, idempotency/replacement and pending-offer/visit cancellation. The deterministic task-name claim needs to be separated from actual ordering/reproducibility evidence.
- `world/housekeeping/tests/test_room_visit_lifecycle.py` contains distinct consent, access, owner-privacy, deadline, exact closing tie, reconstruction and rollback tests. Journey consolidation must retain these negative/edge cases.
- `world/restaurant/test_party_meal_plans.py` covers invitation privacy/consent/cancellation/cutoff. `world/restaurant/test_seating.py` exercises allocator FIFO/cutoff/deadline ties. `world/test_services.py` covers persisted meal demand, preparation ordering, failure/retry and reconstruction. `world/test_staff_offers.py` covers offered meal task acceptance.
- Reception's service FIFO tests (`world/reception/test_service.py`) are outside the three requested journeys; retain them as service-capacity contracts and do not conflate them with restaurant seating FIFO.
- `world/runs/tests` HTTP API suites are excluded. No production, schema, API, provider, study Run or model changes are in scope.

## Plan and evidence reconciliation

Review the seven Batch C records: shifted dinner study, party-aware seating, C/D append-only follow-up, main proof rerun, matched-seed replication plan, Candidate A replacement, and matched-seed execution proposal. Preserve the executed five-arm ordered block and its distinct evidence: Candidate A replacement remains separate; C/D remain append-only descriptive evidence and retain the original 1,800-minute cap deviation. Keep the matched-seed plan future and non-executable until current persisted guest starts, provider-route coverage/reconciliation, RunRuntime/migration/schedule contracts are checked in a new exact-main JIT. Keep Run 6 incomplete and untouched. Keep the 05d pre-service lead/patience design distinct from its unresolved cue-strength question and unexecuted. Reconcile `domain-architecture-restaurant-sequence.md` and `07a3d-party-aware-restaurant-seating.md` against ADRs 0029, 0031, 0034, 0039, 0041, 0049, 0052, 0053 and 0056, the roadmap and current implementation. Do not infer research outcomes from deterministic mechanics tests.

## Test audit and acceptance

1. Build a complete per-test inventory for assigned paths. Classify each test by persisted/application journey, owner/privacy boundary, ordering/deadline/tie, task eligibility/consent, failure/rollback, replay/reconstruction, or low-level pure contract. Record retain, merge, rename or replace with rationale and exact path/name.
2. Trace the demand-to-task path from persisted demand through task generation, packet/offer, recipient acceptance and resulting task ownership. Retain tests for not-yet-accepted work, ineligible/busy workers, stale claims, expiry/decline and transaction rollback.
3. Trace room visit through owner-private frozen choices, consent from all occupants, permission or work-key access, cleaning activity, owner-scoped knowledge/evidence and reconstruction. Keep exact deadline/closing ties, no-answer, multi-occupant privacy and rollback independent where needed.
4. Trace party invitation and guest choice into actual restaurant arrival, FIFO seat allocation/order creation, cook task acceptance, oldest-order preparation, timer completion and one-time served evidence. A single order cannot discriminate FIFO. Any test renamed as FIFO must use at least two simultaneously eligible orders with reversed identifiers/creation sequence where feasible and assert which persisted order receives the first preparation. If the real application path cannot create a multi-order case without altering product behavior, narrow the claim instead of manufacturing a claim through direct fixture order.
5. For housekeeping, distinguish deterministic task-code generation from deterministic selection/order. Assert repeat invocation idempotency and replacement separately from selection-order claims. Preserve overdue priority and missed-clean history.
6. Consolidate duplicated journey setup only if the saved database/application path remains visible. Keep assertions for exact-time, privacy, consent, task eligibility, transaction rollback, and restart/rebuild/replay as separate tests when a broad scenario would make a failure ambiguous.
7. Before adding or materially changing a negative assertion, introduce the assertion first, deliberately break the covered behavior, demonstrate the relevant test fails for that reason, and restore. Do not add change-detector tests or tests that assert only current implementation shape.
8. Run focused affected Django suites and relevant static/docs checks; record actual executed results separately from collection counts. Run no study or provider/model call.
9. Obtain a fresh independent exact-diff review and resolve findings before handing commits to the manager. No per-batch PR; manager owns rolling integration.

## Candidate test seams

- Demand/task: `world/housekeeping/tests/test_demand_lifecycle.py`, `world/test_services.py` `StaffWorkOpportunityTests`, and `world/test_staff_offers.py` supervisor offer/acceptance cases.
- Room visit: `world/housekeeping/tests/test_room_visit_lifecycle.py` plus coordinator-backed activity experience/rollback cases in `world/test_services.py`.
- Restaurant meal: `world/restaurant/test_party_meal_plans.py`, `world/restaurant/test_seating.py`, `world/test_staff_offers.py` meal-offer acceptance and `world/test_services.py` meal persistence/preparation tests.

## Boundaries

- Preserve Session 4's `world/runs/tests` ownership and all notice/provider/API/frontend/tooling, engine/runtime and housekeeping production ownership boundaries.
- Do not edit the manager-owned repository decomposition parent or shared knot map.
- Retain all study execution gates. Do not create, resume or advance a Run.
- Preserve the canonical service transaction, lock/fence, event causality, replay and recovery contracts.

## Handoff

Provide exact base/head and commit chain; a complete keep/consolidate/repair test map; removed or replaced assertions with evidence; red/green mutation proof for each material negative-test change; executed validation; fresh exact-diff review; current unresolved study/design questions; and resource cleanup state.
