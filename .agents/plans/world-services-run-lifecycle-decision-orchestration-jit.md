# `world.services` Run lifecycle and decision orchestration decomposition JIT

Status: lifecycle/decision-orchestration JIT refreshed through the prior exact-base `freeze_decisions` audit at `7cfe660f6034249de89502cbb1d91f7a2477e9aa`. Current Session 3 plan-only goal audits `_apply_boundary` against exact integration head `a3a8783d04da4bf4a9836db1e7861c18e9a791fb`; the room-visit projection integration is disjoint from the lifecycle source range. The prior `freeze_decisions` disposition remains retain/defer. The `resolve_decisions` coordinator is integrated as manager commits `2dd926ed` / `7cfe660f`, retaining the `world.services` wrapper and dynamic collaborator patch points. This JIT is refreshed as the lifecycle parent; the bounded current audit is [the `_apply_boundary` audit JIT](world-services-apply-boundary-audit-jit.md). No implementation, tests/helpers, Run, database or provider work is in scope. The repository-wide parent is [repository-source-decomposition-plan.md](repository-source-decomposition-plan.md).

## Goal and scope

Long-term goal: move cohesive service responsibilities out of `world/services.py` without changing Run behavior, SQL authority, provider calls, schemas, APIs, worker ownership or event history. This JIT is not blanket edit authorization. The completed plan-only `freeze_decisions` audit recommends retaining its transaction boundary. The current plan-only assignment audits `_apply_boundary` against exact integration source and conditionally identifies a tail activity-history projection seam. Keep `world.services` as the compatibility and orchestration surface.

The provider-work claim/persist/fence helpers are integrated in `world/advance_provider_work.py`; `_lock_run_and_decision`, `_claim_decision` and `_decision_claim_state` are integrated in `world/decision_claims.py`; and the seven provider-resolution helpers are integrated in `world/decision_resolution.py`. The claim-state implementation is described by [world-services-decision-claim-state-projection-jit.md](world-services-decision-claim-state-projection-jit.md), based on `271f9297` and integrated at `4a5cf402`. The `resolve_decisions` coordinator is integrated at `7cfe660f` as documented below. The completed exact-base audit covers `freeze_decisions`; it recommends retaining the whole function and its transaction in services. The current `_apply_boundary` audit is documented in its linked child JIT at exact base a3; Run creation/continuation and runtime construction remain future audits. This plan is not blanket authorization to move whole functions.

Do not edit Session 4's six person-knowledge helper bodies, their compatibility import/re-export block or tests owned by that slice. Do not edit Session 2's meal preparation helpers/tests. The integrated modules are `world/advance_provider_work.py`, `world/decision_claims.py`, and `world/decision_resolution.py`. The current claim-state candidate adds one helper to existing `world/decision_claims.py`; it does not create a package or require `world/service_domains/`. The parent plan's `world/service_domains/` text is a preferred destination to evaluate for applicable seams, not a mandatory package or an architectural requirement for every module.

## Exact-base architecture and current contracts

At exact integration head `a3a8783d04da4bf4a9836db1e7861c18e9a791fb`, `world/services.py` has 8,919 lines. Provider-work claims live in `world/advance_provider_work.py`; decision claim/locking/state projection in `world/decision_claims.py`; provider answer/evidence resolution in `world/decision_resolution.py`; and the `resolve_decisions` coordinator in `world/decision_orchestration.py`. Their `world.services` compatibility bindings remain. Housekeeping demand and meal preparation remain in `world/housekeeping_demand.py` and `world/kitchen/preparations.py`. The completed exact-source audit of `freeze_decisions` at lines 1569-2304 recommends retain/defer. The active `_apply_boundary` audit is at lines 3409-5708 and its full current map/disposition is in the linked child JIT.

The controlling contracts are ADR-0001 (worker separated from HTTP), ADR-0003/0057 (SQL replay authority and durable provider attempts), ADR-0013/0053 (exclusive Run-owned mutable state and reusable fenced SimPy runtime), ADR-0018 (typed shared protocol), and ADR-0038 (idempotent notice boundary provider work and explicit retry). See [Simulation invariants](../../docs/v2/simulation-invariants.md). The repository source-decomposition parent plan also treats transactions, lock order, fencing, command idempotency, runtime invalidation/rebuild, provider provenance and event order as retained behavior.

Specific invariants for every slice:

- SQL is the only durable authority. Keep every current transaction, lock, compare-and-set and event write at its existing semantic boundary.
- Provider network calls remain outside database transactions. Preserve one write-ahead submission per POST, invocation/source revision provenance, fenced terminalization, ambiguity stop rules, and saved-result replay without another POST.
- RunRuntime work stays single-owner and serial per Run. Validate owner and fencing generation before claims and persistence; stale owners cannot begin later provider calls or commit results.
- Keep command receipts, Run revision checks, cache invalidation, rebuild after restart/revision/generation mismatch, and post-decision reconciliation intact.
- Keep causal/world event ordering and source chronology intact. Structural moves must not alter SimPy execution order, decision eligibility/order, results or API payloads.
- Preserve names imported from `world.services` and call-site monkeypatch interception wherever existing production/tests resolve those names there.


### `freeze_decisions` exact-source audit (plan-only, base 7cfe660f)

`freeze_decisions` is 736 lines (1569-2304) and decorated with `@transaction.atomic`. It immediately reloads and locks the Run (`Run.objects.select_for_update` at 1573), checks the provider-attempt owner/fence (1574-1579) and current ruleset (1580), then rejects an already-open boundary (1587-1589). It selects scenario/schedule and latest causal facts, preloads owner-scoped data for the requested people (1591-1838), constructs per-person eligible context/options and phase-aware compositions (1839-2145), gathers current evidence and predecessor decisions, then builds frozen `DecisionPacket`s (2146-2221). It detects same-time duplicate packet content (2223-2246) and persists the next `Boundary`, `DecisionRequest`s and causal links (2248-2260). The transaction also marks time-sharing/coallocation proposals delivered and sets their deadlines (2261-2295); when called with a runtime command, it completes that command in the same transaction (2296-2303). During candidate derivation it can also abandon an infeasible active intention by writing a causal `WorldEvent`, changing intention and incrementing Run revision (around 2107-2119). Thus packet assembly and writes are not currently a pure compute-then-save pipeline.

The only production callers in `world/services.py` are:

- `create_run` at 1340, inside its outer atomic creation operation (1314-1343), to persist the first decision boundary before creation commits.
- `_apply_boundary` at 3455, 3463 and 5697, inside its `transaction.atomic()` and Run/Boundary lock scope (3412-3419), when stale/conflicting or newly actionable decisions need a replacement boundary.
- `advance_run` at 6642, to freeze a selected-intention action phase (the freeze operation persists the `command_id` completion when applicable), and at 8400 while the engine-boundary SQL commit holds the Run lock in the transaction opened at 6817. The latter keeps event/task/state changes and any new frozen decisions atomic; command completion follows in that commit path.

No provider network call occurs in `freeze_decisions`; `catalog.derive`, `build_options` and `build_packet` prepare the persisted packet. Provider calls and durable attempt recording occur later through the resolver/decision-attempt protocol. `freeze_decisions` calls many service-local helpers for knowledge, routing, staff, reception, meal, room and notice context, alongside direct ORM projections. Existing callers and tests resolve the public function as `world.services.freeze_decisions`; tests also patch service globals used inside the body, including `build_options`, `_require_current_ruleset`, `Evidence` and `WorldEvent`. Behavior coverage is spread across `SharedIntentActionPhaseTests`, `KnownWaterSourceCompositionTests`, rollback tests for decision-freeze failure, runtime revision-reconciliation tests, API admission/recovery tests, and provider-attempt history cases. Examples include `test_intention_phase_rollback_retry_and_post_commit_replay_are_single_application`, `test_state_and_events_roll_back_when_decision_freezing_fails`, and `test_revision_only_decision_derivation_invalidates_warm_runtime`.

**Disposition: retain/defer extraction of the function itself.** It is a single transaction-owning Run operation combining owner fencing, cross-domain frozen context, candidate derivation with causal side effects, boundary/request persistence, consent-delivery state and optional command completion. A mechanical move would need a broad service-collaborator injection layer to preserve tested `world.services` lookup targets; splitting read preparation from effects is not yet justified because context selection and causal decision eligibility are coupled inside the locked Run snapshot. Keep the public function and transaction in `world.services`. Reopen only when a specific subprotocol can be separated with an explicit input/output boundary, one-way imports and failure-first behavior proof while preserving this exact Run lock/savepoint and patch-lookup contract. This audit is plan-only; no source changes, tests or runtime actions were performed.

## Integrated slices and current source disposition

The advance provider-work claim lifecycle is integrated in `world/advance_provider_work.py` at `0b3ff85d`. The Run-first decision-claim helpers `_lock_run_and_decision` and `_claim_decision` are integrated in `world/decision_claims.py` at `9721d5e8`, with their service bindings preserved. The seven provider-resolution helpers are integrated in `world/decision_resolution.py` at `e64456f5`; all seven bodies match their source-base AST, the eleven focused behavior tests passed, and exact-plan/source reviews passed. `resolve_decisions` was integrated as a coordinator in `world/decision_orchestration.py` at `7cfe660f`; its public service wrapper and dynamic collaborator lookup remain.

The decision-claim state projection is integrated at `4a5cf402`. The `resolve_decisions` coordinator is integrated at `7cfe660f`; its service wrapper preserves the public signature and passes service-bound collaborators dynamically. The current freeze audit concludes that `freeze_decisions` remains in services as the transaction owner; no source extraction is selected by this plan.

The coordinator module is one-way: it does not import services, views, runtime worker or profiler. It delegates provider attempts to the existing resolver and boundary writes/transactions to `_apply_boundary`. The freeze audit preserves those same owners and declines a helper split without a clearer leaf contract. The current boundary audit preserves `_apply_boundary` as transaction/lock/fence and SQL decision owner; it conditionally proposes moving only the tail Activity history event derivation/writer, with explicit snapshots/causes/cursor inputs, after all selected-choice and room-visit effects.

The existing `world.test_api.HotelRunApiTests.test_run_detail_explains_fresh_and_expired_decision_claims` covered fresh, stale and unclaimed claim states and passed for the prior slice. For the freeze audit, the cited tests were inspected as existing behavior evidence; no tests were run under the plan-only goal. Future source work must use those rollback/replay/privacy/fence cases as applicable and add a test only for a genuine uncovered behavior gap.

## Ordered decomposition sequence

1. **Advance provider-work claim lifecycle (integrated at `0b3ff85d`).** The four provider-work helpers live in `world/advance_provider_work.py`; behavior tests cover stale fences, retry provenance and saved-result reuse.
2. **Decision claim and Run-lock owner (integrated at `9721d5e8`).** `_lock_run_and_decision` and `_claim_decision` live in `world/decision_claims.py`, preserving Run-first lock order, atomic scope, fencing generation, attempt-version gates, ambiguity stop, stale no-submission retirement, invocation creation and service compatibility imports.
3. **Decision resolution/provider orchestration (integrated at `e64456f5`).** The seven helper functions live in `world/decision_resolution.py`; service imports retain their bindings. `resolve_decisions` and `_apply_boundary` remain in services.
4. **Decision-claim state projection (integrated at `4a5cf402`).** `_decision_claim_state` lives in `world/decision_claims.py`; its `world.services` alias and lease binding remain. The original seven-line body was unchanged and the existing run-detail behavior test passed 1/1.
5. **Decision-resolution coordinator (integrated at `7cfe660f`).** The `resolve_decisions` coordination sequence lives in `world/decision_orchestration.py`; the service wrapper retains its public signature and dynamically passes current service collaborators. Provider attempts remain in the resolver and boundary transactions in `_apply_boundary`.
6. **Decision freezing and boundary application.** The exact-base `freeze_decisions` audit recommends retaining the whole function and its transaction in `world.services`; see the evidence/disposition above. The current a3 `_apply_boundary` audit is in [the child JIT](world-services-apply-boundary-audit-jit.md): it conditionally identifies only the final Activity lifecycle event projection/writer as a potential leaf. That future move must stay inside the existing transaction and preserve Run/Boundary lock/fence ownership, event causality and order, rollback, revision, retry refreeze and command receipts. The present assignment is plan-only and does not authorize implementation. Do not infer that a possible tail helper authorizes moving `_apply_boundary` or any other writer.
7. **Run lifecycle and Runtime coordination (future reviewed slice).** Re-audit `create_run`, `continue_run`, `create_run_runtime`, `advance_run`, command receipts, RunRuntime invalidation/rebuild, lease fencing and worker call sites. Keep durable command ownership in `world.run_runtime_commands` and worker dispatch/shutdown in `world.run_runtime_worker`. Do not create another runtime/owner or move a lifecycle function without retaining its service lookup/patch behavior.

For any later source slice, refresh this JIT to the exact current integration head, record precise changed/caller/test hunks, coordinate direct `world/services.py` overlap, and obtain fresh exact-plan review before source edits. If the source map shows a module cycle, unclear transaction ownership, moved patch lookup, changed provider call count, event-order shift or broader product behavior, narrow or stop and return a concrete evidence-backed question.

## Focused validation and review

For the completed step 1, these focused tests passed on the tree based on `446dd773` and now integrated at `0b3ff85d`:

- `world.test_api.HotelRunApiTests.test_stale_owner_cannot_claim_advance_provider_work`
- `world.test_api.HotelRunApiTests.test_stale_owner_cannot_persist_advance_provider_result`
- `world.test_api.HotelRunApiTests.test_stale_advance_owner_does_not_start_notice_provider_work`
- `world.test_api.HotelRunApiTests.test_provider_work_retry_requires_confirmation_and_records_repeated_call_risk`
- `world.test_api.HotelRunApiTests.test_completed_provider_work_is_reused_after_restart_before_apply`
- `world.test_provider_attempt_history.ProviderAttemptHistoryPersistenceTests.test_operator_retry_keeps_ambiguous_history_and_links_new_revision`

For the completed decision-claim candidate, the owner-isolated database/test runner passed these existing behavior cases on the c5f6-based source tree. Session 2's c5f6 extraction changed meal-preparation behavior tests in `world/test_services.py`; this slice did not edit tests, and its `BoundaryRecoveryTests.test_late_provider_answer_cannot_overwrite_a_new_claim_owner` case remained outside the kitchen test hunk.

- `world.test_api.HotelRunApiTests.test_stale_owner_cannot_claim_a_decision`
- `world.test_provider_attempt_history.DecisionProviderAttemptPersistenceTests.test_stale_claim_without_a_submission_is_preserved_before_reclaim`
- `world.test_api.HotelRunApiTests.test_run_detail_explains_fresh_and_expired_decision_claims`
- `world.test_provider_attempt_history.DecisionProviderAttemptPersistenceTests.test_answered_jev_submission_is_persisted_with_the_fenced_decision_claim`
- `world.test_services.BoundaryRecoveryTests.test_late_provider_answer_cannot_overwrite_a_new_claim_owner`
- `world.test_provider_attempt_history.DecisionProviderAttemptPersistenceTests.test_lost_system_one_response_stops_the_fenced_decision_chain`

These cases prove stale-owner rejection, stale no-submission reclaim and invocation finalization, the serializer's service-level lease constant import, fenced answer persistence, late-owner exclusion and ambiguity fail-closed behavior. Tests must assert behavior, not module layout or import strings. Also run relevant repository validation and `git diff --check`, then obtain a fresh read-only exact-diff review. If the full local gate is required, follow the repository pre-commit workflow rather than launching a second duplicate full suite.

Acceptance for the completed decision-claim candidate:

1. The two claim/locking helpers live in `world/decision_claims.py` with their atomic scope, Run-first lock order, owner fencing and provider-history behavior unchanged.
2. Existing `world.services` names remain available to `_resolve_one` and direct importers; result/failure writes still lock the Run and decision through the preserved service lookup.
3. Focused existing behavior tests pass; no behavior test is deleted/weakened and no tautological/change-detector test is added.
4. No schema/migration, provider call count/order, API, event history, runtime worker, `resolve_decisions`, `_resolve_one`, `_decision_claim_state`, Session 2 meal preparation or Session 4 person-knowledge helper/import changes.
5. Fresh exact-diff review passes and the isolated commit is handed to the manager for cherry-pick to `codex/repo-decomposition-integration`; no separate PR to main.

The claim-state projection is integrated at `4a5cf402`, and the coordinator is integrated at `7cfe660f`. The active freeze audit is plan-only and its source disposition requires no tests or implementation in this goal.

## Rollback and artifacts

Each source slice is structural and additive. Roll back only its isolated commit, restoring the moved functions in `world.services` and removing the new module/import, without data migration. Keep the parent plan and this JIT through the complete lifecycle/orchestration goal; refresh the exact base and current sequence after each integration.
