# Stage 6 Meal-Service Aggregate JIT

Status: planning only. Initial source audit: `main@15ff2ecd9ba7b3c4d393c1da573908967eaf8f59`. This JIT defines a later read-only, single-Run meal aggregate slice. The implemented housekeeping cohort extractor is `world/management/commands/aggregate_housekeeping_cohorts.py`; this plan does not duplicate its daily room-obligation contract. It authorizes no implementation, study arm, or Run. Refresh current main and review this JIT before implementation. The wider Stage 6 roster, Reception-capacity, D1/provider, profiler/source-pin, and budget gates remain independent and uncleared.

## Purpose and boundary

Add one explicit-Run, read-only aggregate for persisted meal-service evidence. The artifact may contain aggregate counts, distributions, denominator coverage, and validation state only. It must not resolve choices, call a provider/model, advance or mutate a Run, enumerate Runs, expose person/cook/table names or codes, export prompts/packets, or write derived data to the application database. Keep Reception-specific settings and aggregates in their separately owned slice. Do not infer capacity, demand, delivery, or calibration from the aggregate.

The Stage 6 parent plan calls for observed meal choices/requests, request status/completion, preparation and seating/table outcomes, waits with explicit origins, and unmet/expired/abandoned outcomes where persisted. Current source supports a narrower set. This child makes the boundary explicit and leaves unsupported denominators unavailable until a separately reviewed instrumentation prerequisite exists.

## Source audit and evidence contract

Re-audit these contracts at implementation time: `world/models.py` (`MealRequest`, `MealPreparation`, `MealCookSlot`, `RestaurantTableClaim`, `WorldEvent`, `DecisionRequest`, `Boundary`, `Run`); meal event enums in `world/codex.py`; event writers and persistence in `world/engine.py` and `world/services.py`; `profile_longitudinal_run.py`; ADR-0029, ADR-0031, ADR-0034, ADR-0039, ADR-0052; the Stage 6 parent and housekeeping child JITs; the meal-service design and simulation invariants. Any changed persistence/event meaning requires refreshing this plan.

**Profiler comparison.** The current profiler emits event-kind and decision-status counts by profiling pulse/window, plus run-owned row counts and JSON payload sizes. It profiles by creating a Run and posting advance/resolve requests; --validate-only validates scenario selection but does not produce service outcomes. It has no aggregate for meal-choice denominators, request-to-ready/served outcomes, queue waits, table claims, or preparation slots. Do not reuse its profile workflow as the read-only extractor, and do not treat pulse event totals or global history size as meal-service evidence.

| Question | Persisted evidence and safe measure | Denominator / limit |
| --- | --- | --- |
| Orders requested | `MealRequest` rows, one per eater/activity, linked to the same Run, service window, order-entry causal event, and optional applied causal decision. Count requests by service window and status. | Denominator is persisted orders only. `requested_at` is the atomic seat/order claim time, not the initial meal choice or arrival. Do not call this total demand. |
| Observed meal-choice opportunity | A `DecisionRequest` joined through its `Boundary.run`, with an applied answer, valid frozen `DecisionPacket`, and explicit intention-phase meal candidate. A selected non-meal intention can be counted as “meal intention available but not selected” only when exact packet/answer linkage and provider evidence satisfy the implementation's declared D1 pin. | Denominator is covered, valid, applied D1 decision opportunities with a meal intention candidate, not people, meals, hunger, latent demand, or absent orders. If provider identity, packet validity, answer, or causal linkage is not provable, report this measure unavailable with a reason. Never infer no-demand from no `MealRequest`. |
| Pre-service choice | ADR-0052 pre-service wait choices are distinct from an order and post-opening seat wait. | Exclude them from orders and service demand. This aggregate does not evaluate preference or cue effects. |
| Seat waiting | Match `meal_seat_queue_joined` and `meal_seat_wait_expired` events to same-Run activity/person/location and, on successful entry, to the order-entry event and `MealRequest.requested_at`. For queued successful entry, elapsed seat wait is order/claim time minus queue `requested_at`. For expiry, use the persisted request/deadline/event times. | Denominator is matched queued activities with known start and terminal order/expiry. Immediate seating has no queue-join event; report its count only if complete event coverage makes classification provable, otherwise leave it unknown. Do not turn unmatched events into zero wait. |
| Preparation start/wait | `MealPreparation.started_at` joined to its one `MealRequest`, with the matching same-Run `meal_preparation_started` event for the preparation task at that boundary. The preparation row's `causal_event` is the order-assignment event, not the task-start event. Preparation start minus order `requested_at` is order-to-preparation-start elapsed time when row, task event, and timestamps reconcile. | Denominator is orders with one valid preparation and both endpoints. This elapsed interval can include waiting for cook assignment; do not label it labor time. |
| Preparation completion/readiness | Preparation status and `completed_at`, request status and `ready_at`, plus matching `meal_order_ready` event. Count complete/active/paused/failed/cancelled rows by status only after same-Run join and event/status consistency validation. | Completion/readiness rate denominator is orders with a preparation started by the declared observation cutoff and enough covered history to classify terminal or still open state. Do not classify in-flight work as failure. |
| Preparation elapsed | `completed_at - started_at` for reconciled completed preparation. May be reported as simulated elapsed preparation interval. | Completed preparations with valid ordered endpoints. It includes paused time; `duration_seconds` is configured work duration, not observed active labor or calibration. |
| Slot evidence | Preparation's persisted `slot` points to a cook slot and slot number, but paused work can be handed to another cook/slot. Events include starts, pauses, and readiness; current rows alone do not give a complete historical slot-occupancy interval. | Count preparations by verified final/current persisted slot only if useful and explicitly labeled as such. Peak concurrency, slot utilization, and historical worker occupancy are unavailable unless a complete interval reconstruction is validated against handovers and all transition events. |
| Served completion | `MealRequest.SERVED`, `served_at`, its `meal_served` event, and the causal completed eating activity must agree. This timestamp marks completion of eating, not food delivery. | Denominator is orders with covered history through the horizon. A ready order that has not completed eating is not failed or undelivered. |
| Delivery | No separate waiter/food-delivery lifecycle or delivery timestamp is established by these contracts. `ready_at` means preparation ready; `served_at` means eating complete. | `delivery` is `unavailable: not_persisted`; do not rename readiness or eating completion as delivery. Any delivery measure needs a separate product/source prerequisite. |
| Seating/table claim | `RestaurantTableClaim` records run, table, cohort code, claim/release timestamps, and active code; MealRequest optionally links to the shared cohort claim. Table allocation/release events provide transitions. | Report validated table-claim cohorts/counts and claim-to-release elapsed time only where transitions reconcile. A shared cohort claim is not a per-person seat assignment or evidence of exact occupancy; do not sum it as diners/seats consumed. |
| No order / window close | `meal_service_window_closed` records actors still waiting without a persisted request at that close; seat expiry records a terminal queue outcome. Applied D1 packets may support the narrowly defined observed non-selection above. | Window-close events are a selected subset, not the eligible guest denominator. Cancellation enum exists, but only count cancellation if a persisted row and source event/causal path are verified. Otherwise cancellation, abandonment, unmet demand, and general no-demand remain unavailable. |

## Output and fail-closed behavior

The implementation JIT must define a deterministic, versioned, aggregate-only output with:

- Explicit Run ID supplied by the caller and verified against every selected row/event through Run ownership. Include the run's simulation horizon, source revision/configuration pins when persisted, extractor version, and the selected meal windows. Do not search or list other Runs.
- Per-window counts and rates whose numerator, denominator, observation cutoff, and exclusion rules are named. Include raw integer numerator/denominator alongside a rate; use `null` plus a machine-readable unavailable reason when the denominator or source coverage is inadequate. A valid zero denominator is `null`/`no_observations`, never zero percent.
- Distinct categories for observed D1 meal-option opportunity/non-selection, persisted order, queue wait/expiry, preparation start/readiness, served eating completion, table claim, and unavailable delivery/no-demand measures. Never collapse them into a single “demand served” rate.
- Deterministic ordering, canonical enum/window labels, integer simulation seconds, and no timestamps from the host clock. Output must be repeatable for the same immutable persisted Run snapshot.
- Privacy by construction: no names, person codes/IDs, table/cook codes, prompts, raw packets, provider payloads, or per-person rows. Aggregate output must not permit reconstructing a person's journey from small groups; the implementation JIT must specify minimum-cell suppression or a justified alternative before exposing groups.

Fail closed for a missing Run, cross-Run foreign key, duplicate/conflicting event match, invalid packet/answer, unpinned provider evidence for D1 measures, impossible time ordering, event/status mismatch, incomplete coverage, or unsupported schema revision. Return a structured unavailable/invalid result rather than guessing or silently dropping contradictory rows. Distinguish source absence from valid zero count. Read-only guarantees must be demonstrated by the implementation's DB transaction/query behavior and a test that proves no Run/application rows are created or changed.

## Implementation acceptance

The later implementation goal/JIT must include falsifiable tests for:

1. A known persisted order set produces exact per-window request/status counts and denominators, while a same-count order in another Run is excluded.
2. A valid applied D1 packet with a meal candidate and a selected non-meal intention enters only the observed non-selection measure; no request absence by itself enters it. An invalid/missing provider pin or causal link makes that measure unavailable.
3. A matched queue join-to-order and queue-expiry produce the specified elapsed times; an immediate-seat order does not acquire a fabricated queue interval; cross-Run or duplicate event linkage fails closed.
4. Preparation start, pause/handover, readiness and eating completion reconcile; elapsed preparation includes paused time, and no output labels it active labor or delivery.
5. Shared table claims are counted as cohorts/claims and never as per-diner seat assignments. Unmatched release/claim histories fail closed.
6. Valid empty coverage returns null/no-observations for rates; incomplete event history or open observation horizon does not convert pending/in-flight work into failure.
7. Output is deterministic, contains only approved aggregate fields, rejects a different Run's evidence, and leaves all application rows unchanged.

Mutation proof must remove or corrupt one meaningful join/coverage guard and show the relevant behavioral test fails, then restore the implementation and rerun the focused test. Do not add tests that only inspect implementation shape.

## Dependencies and exclusions

This meal aggregate remains a separate planned capability from the implemented housekeeping cohort command at `world/management/commands/aggregate_housekeeping_cohorts.py`. It does not clear Reception service-capacity work owned separately, typed roster/guest-count configuration, full profiler/source-pin/D1/provider/budget gates, or any Stage 6 execution gate. A plan or merge here does not authorize a study Run. Future execution requires a separately assigned implementation/execution goal, refreshed exact-main review, all then-current study prerequisites, and ordinary bounded resource handling under the canonical BAU policy. Escalate unusual shared-resource pressure or cross-session impact; normal owner-isolated resources within an assigned goal do not need extra manager clearance.

If implementation audit finds a desired measure cannot be reconstructed truthfully, keep it unavailable and define the smallest independent persisted-evidence prerequisite; do not alter Reception behavior or invent meal semantics to fill the gap.

## References

- [Stage 6 roster-first capacity study JIT](06e-roster-first-capacity-study-jit.md)
- Implemented housekeeping cohort command: `world/management/commands/aggregate_housekeeping_cohorts.py`
- [Stage 6 roadmap row](../roadmaps/version-two/roadmap.md)
- [V2 simulation invariants](../../docs/v2/simulation-invariants.md)
- [Meal-service design](../../docs/v2/meal-service-design.md)
- [ADR index](../../docs/decisions/README.md), [ADR-0029](../../docs/decisions/0029-durable-demand-backed-meal-service.md), [ADR-0031](../../docs/decisions/0031-purposeful-meal-seat-waiting.md), [ADR-0034](../../docs/decisions/0034-independent-meal-preparation-slots.md), [ADR-0039](../../docs/decisions/0039-explicit-party-meal-invitations.md), [ADR-0052](../../docs/decisions/0052-schedule-aware-pre-service-meal-wait.md)
- Source audit: `world/models.py`, `world/codex.py`, `world/engine.py`, `world/services.py`, `world/management/commands/profile_longitudinal_run.py`
