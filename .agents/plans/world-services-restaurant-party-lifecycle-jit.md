# Restaurant party-meal lifecycle persistence JIT

Status: Exact-plan review PASS, including the pre-advance source-time input; implementation in progress.
Exact owner base and current main: `55b8645a014811a9a1be46b76c33f938f7ee53e7`.
Parent workstream: [Hotel operations service-domain decomposition](hotel-operations-service-domains-workstream-jit.md).

## Objective and exact operation boundary

Move the contiguous party-meal lifecycle persistence block from `world.services.advance_run` into a restaurant-owned `world.restaurant.party_meal_lifecycle` operation. The block begins with `PartyMealEventName.PLAN_OPENING` reconciliation and ends after `MealServiceEventName.COHORT_CUTOFF_SET` validation and persistence. Keep the helper call at the same point in `advance_run`, after engine event insertion and category-offer event linking and before reception inquiry prompt handling.

The operation consumes the already ordered engine `result`, already persisted `event_rows`, and the existing `source_activity_arrivals`, `source_activity_snapshots`, and `source_person_locations` maps. It also receives the pre-advance simulation time from the `run` argument to `advance_run`; the current already-at-target/no-route arrival fallback uses that input time, not the locked `current_run.simulation_time` after the engine transition. It validates and applies plan opening/expiry, invitation expiry, owner-scoped opening Evidence, accepted-membership freeze, and a cohort cutoff tied to the exact accepted guest meal Activity and recorded arrival. It performs the same row locks and ordered writes in the caller's current transaction.

This is a domain SQL boundary operation under accepted [ADR-0058](../../docs/decisions/0058-domain-owned-operations-in-run-simpy-runtime.md): the restaurant owns plan/invitation/cutoff lifecycle meaning; the single Run coordinator owns the clock, event stream, map construction, phase order and transaction. It creates no SimPy process, runtime interface or generic dispatcher.

## Retained coordinator ownership and contracts

- `advance_run` retains the Run/Runtime lease and fence, outer atomic transaction, engine advancement, event-row insertion/sequence, source-arrival map construction, activity/task/person maps, call order, affected-person aggregation, later choice freezing, history watermark, command receipt and runtime commit/invalidation handling.
- The new operation does not start a transaction or call the engine. It does not own general Run event insertion or event sequence allocation; it resolves the persisted opening event from the supplied rows exactly as the current block does.
- Preserve Run-scoped `select_for_update` lookups, accepted member derivation, exact event/activity/plan matching, 300-second cutoff computation, source-arrival fallback based on the captured route snapshot and current person location plus the original input Run time, conflict checks, error codes/messages, Evidence shape/source/timestamps, row update fields and event order.
- Keep `world.restaurant.party_meal_lifecycle` independent of `world.services`. Preserve only existing compatibility surfaces that actually exist; do not invent a public `world.services` function if none currently exists.
- No API, schema, simulation, invitation, consent, schedule, seat/order, evidence-privacy, replay, RunRuntime, or accepted ADR behavior changes. ADR-0039 and ADR-0041 remain unchanged.

## Behavior evidence and validation

The real caller suite is `world.test_party_meal_plans.PartyMealInvitationTests`, which invokes `advance_run` and exercises opening/expiry, accepted-member cohort cutoff at the opening boundary, cutoff at a routed restaurant arrival in the same advance, rejection of a cutoff inconsistent with the source Activity, and deterministic same-boundary party proposals. Keep these tests unchanged unless a demonstrated behavior gap exists. Do not add placement/import assertions or a change-detector test.

Run the full `PartyMealInvitationTests` class, the relevant adjacent service tests, Django checks, migration drift, compileall and diff validation on the exact owner candidate. The move has no new behavior assertion, so do not invent a test or claim mutation evidence; preserve the existing falsifiable real-caller coverage.

## Exclusions and handoff

Do not move engine event generation or source-map reconstruction, SimPy behavior, table allocation, meal order persistence, preparation timers, reception lifecycle, or generic event/history writing. Keep the batch on the Session 2 owner branch and hand exact reviewed commits to the manager for the rolling accumulation. If Session 3's exact current diff claims the same `advance_run` block, pause only the overlapping source edit and keep the plan/callsite ownership proposal available for sequencing.
