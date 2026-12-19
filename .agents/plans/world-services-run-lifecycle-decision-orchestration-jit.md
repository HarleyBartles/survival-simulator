# `world.services` Run lifecycle and decision orchestration decomposition JIT

Status: lifecycle/decision-orchestration sequence plan, refreshed to manager integration head `4a5cf402125ff08d2dba0e80784eaf73088ca560` (2026-12-19). The advance provider-work claim lifecycle slice is integrated at `0b3ff85d`; decision claim/lock at `9721d5e8`; provider-resolution helpers at `e64456f5`; housekeeping demand at `271f9297`; and the decision-claim state projection at `4a5cf402`. Their `world.services` compatibility bindings remain available. Provider resolution passed 11 focused behavior tests and the run-detail behavior test passed 1/1 for the claim-state move. The next bounded coordinator candidate has its own [exact-base JIT](world-services-decision-orchestration-coordinator-jit.md) at 4a5cf. Session 2's housekeeping persistence remains in `world/housekeeping_demand.py`; meal preparation remains in `world/kitchen/preparations.py`. The broader owner goal remains active; every later source slice needs a current-base scope and review. The repository-wide parent is [repository-source-decomposition-plan.md](repository-source-decomposition-plan.md).

## Goal and scope

Move cohesive service responsibilities out of `world/services.py` without changing Run behavior, SQL authority, provider calls, schemas, APIs, worker ownership or event history. Keep `world.services` as the compatibility and orchestration surface while each moved symbol is adopted by its current callers.

The provider-work claim/persist/fence helpers are integrated in `world/advance_provider_work.py`; `_lock_run_and_decision`, `_claim_decision` and `_decision_claim_state` are integrated in `world/decision_claims.py`; and the seven provider-resolution helpers are integrated in `world/decision_resolution.py`. The claim-state implementation is described by [world-services-decision-claim-state-projection-jit.md](world-services-decision-claim-state-projection-jit.md), based on `271f9297` and integrated at `4a5cf402`. The current exact-base coordinator candidate is specified in [world-services-decision-orchestration-coordinator-jit.md](world-services-decision-orchestration-coordinator-jit.md), pinned to `4a5cf402125ff08d2dba0e80784eaf73088ca560`. Keep `freeze_decisions`, boundary application, Run creation/continuation and runtime construction in services. Later freeze, boundary and lifecycle moves require fresh source maps, bounded JITs and exact review; this plan is not blanket authorization to move whole functions.

Do not edit Session 4's six person-knowledge helper bodies, their compatibility import/re-export block or tests owned by that slice. Do not edit Session 2's meal preparation helpers/tests. The integrated modules are `world/advance_provider_work.py`, `world/decision_claims.py`, and `world/decision_resolution.py`. The current claim-state candidate adds one helper to existing `world/decision_claims.py`; it does not create a package or require `world/service_domains/`. The parent plan's `world/service_domains/` text is a preferred destination to evaluate for applicable seams, not a mandatory package or an architectural requirement for every module.

## Exact-base architecture and current contracts

At exact integration head `4a5cf402125ff08d2dba0e80784eaf73088ca560`, `world/services.py` is 8,974 lines with 102 top-level functions. The provider-work lifecycle is in `world/advance_provider_work.py`, decision claim/locking/state projection in `world/decision_claims.py`, provider answer/evidence resolution in `world/decision_resolution.py`, housekeeping demand in `world/housekeeping_demand.py`, and meal preparation in `world/kitchen/preparations.py`. The current candidate is the `resolve_decisions` coordinator at lines 5710-5743. Its worker, profiler, API admission and behavioral test paths are mapped in the linked exact-base JIT. `world.services.resolve_decisions` remains the compatibility and collaborator-injection seam; the call retains SQL boundaries, provider ordering and command/fencing behavior.

The controlling contracts are ADR-0001 (worker separated from HTTP), ADR-0003/0057 (SQL replay authority and durable provider attempts), ADR-0013/0053 (exclusive Run-owned mutable state and reusable fenced SimPy runtime), ADR-0018 (typed shared protocol), and ADR-0038 (idempotent notice boundary provider work and explicit retry). See [Simulation invariants](../../docs/v2/simulation-invariants.md). The repository source-decomposition parent plan also treats transactions, lock order, fencing, command idempotency, runtime invalidation/rebuild, provider provenance and event order as retained behavior.

Specific invariants for every slice:

- SQL is the only durable authority. Keep every current transaction, lock, compare-and-set and event write at its existing semantic boundary.
- Provider network calls remain outside database transactions. Preserve one write-ahead submission per POST, invocation/source revision provenance, fenced terminalization, ambiguity stop rules, and saved-result replay without another POST.
- RunRuntime work stays single-owner and serial per Run. Validate owner and fencing generation before claims and persistence; stale owners cannot begin later provider calls or commit results.
- Keep command receipts, Run revision checks, cache invalidation, rebuild after restart/revision/generation mismatch, and post-decision reconciliation intact.
- Keep causal/world event ordering and source chronology intact. Structural moves must not alter SimPy execution order, decision eligibility/order, results or API payloads.
- Preserve names imported from `world.services` and call-site monkeypatch interception wherever existing production/tests resolve those names there.

## Integrated slices and current bounded candidate

The advance provider-work claim lifecycle is integrated in `world/advance_provider_work.py` at `0b3ff85d`. The Run-first decision-claim helpers `_lock_run_and_decision` and `_claim_decision` are integrated in `world/decision_claims.py` at `9721d5e8`, with their service bindings preserved. The seven provider-resolution helpers are integrated in `world/decision_resolution.py` at `e64456f5`; all seven bodies match their source-base AST, the eleven focused behavior tests passed, and exact-plan/source reviews passed. `resolve_decisions` remains the boundary coordinator in services.

The prior candidate moved `_decision_claim_state` into `world/decision_claims.py` and is integrated at `4a5cf402`. The current coordinator candidate is `resolve_decisions` at `world/services.py:5710-5743`; its exact call, patch and transaction map is in [world-services-decision-orchestration-coordinator-jit.md](world-services-decision-orchestration-coordinator-jit.md). Keep the service wrapper's current public signature and dynamically pass service-bound collaborators so existing monkeypatches remain effective.

The prior claim-state move added no runtime dependencies and preserved exact age/stale behavior. The coordinator module must likewise remain one-way: no import from services, views, runtime worker or profiler. It delegates provider attempts to the existing resolver and boundary writes/transactions to `_apply_boundary`.

The existing `world.test_api.HotelRunApiTests.test_run_detail_explains_fresh_and_expired_decision_claims` covered fresh, stale and unclaimed claim states and passed for the prior slice. For the current coordinator move, use the existing `BoundaryRecoveryTests` behavior coverage and dynamic service collaborator injection specified in the child JIT. Add no test unless review/source audit identifies a genuine behavior gap.

## Ordered decomposition sequence

1. **Advance provider-work claim lifecycle (integrated at `0b3ff85d`).** The four provider-work helpers live in `world/advance_provider_work.py`; behavior tests cover stale fences, retry provenance and saved-result reuse.
2. **Decision claim and Run-lock owner (integrated at `9721d5e8`).** `_lock_run_and_decision` and `_claim_decision` live in `world/decision_claims.py`, preserving Run-first lock order, atomic scope, fencing generation, attempt-version gates, ambiguity stop, stale no-submission retirement, invocation creation and service compatibility imports.
3. **Decision resolution/provider orchestration (integrated at `e64456f5`).** The seven helper functions live in `world/decision_resolution.py`; service imports retain their bindings. `resolve_decisions` and `_apply_boundary` remain in services.
4. **Decision-claim state projection (integrated at `4a5cf402`).** `_decision_claim_state` lives in `world/decision_claims.py`; its `world.services` alias and lease binding remain. The original seven-line body was unchanged and the existing run-detail behavior test passed 1/1.
5. **Decision-resolution coordinator (next reviewed slice).** Follow [world-services-decision-orchestration-coordinator-jit.md](world-services-decision-orchestration-coordinator-jit.md), exact base `4a5cf402125ff08d2dba0e80784eaf73088ca560`. Move only the `resolve_decisions` coordination sequence to `world/decision_orchestration.py`, retaining a dynamic service wrapper and patch-injected collaborators. Preserve provider work in `_resolve_one` and boundary transactions in `_apply_boundary`.
6. **Decision freezing and boundary application (future reviewed slices).** Treat `freeze_decisions` and `_apply_boundary` as Run-owned transactional orchestration. Map all cross-domain writes, lock order, event sequence, callbacks, transaction/savepoint scope and compatibility patch points before considering delegation. Prefer cohesive leaf modules whose dependencies are one-way. Keep writers in the existing transaction owner unless the slice explicitly moves a complete transaction protocol and proves atomicity/recovery behavior.
7. **Run lifecycle and Runtime coordination (future reviewed slice).** Re-audit `create_run`, `continue_run`, `create_run_runtime`, `advance_run`, command receipts, RunRuntime invalidation/rebuild, lease fencing and worker call sites. Keep durable command ownership in `world.run_runtime_commands` and worker dispatch/shutdown in `world.run_runtime_worker`. Do not create another runtime/owner or move a lifecycle function without retaining its service lookup/patch behavior.

Before each later step, refresh this JIT to exact current integration head, record precise changed/caller/test hunks, coordinate direct `world/services.py` overlap, and obtain fresh exact-plan review before source edits. If the source map shows a module cycle, unclear transaction ownership, moved patch lookup, changed provider call count, event-order shift or broader product behavior, narrow or stop and return a concrete evidence-backed question.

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

The claim-state projection implementation is integrated at `4a5cf402`; its existing run-detail behavior test passed 1/1 on the exact reviewed source candidate. For the active coordinator JIT, use its exact existing test set and acceptance list.

## Rollback and artifacts

Each source slice is structural and additive. Roll back only its isolated commit, restoring the moved functions in `world.services` and removing the new module/import, without data migration. Keep the parent plan and this JIT through the complete lifecycle/orchestration goal; refresh the exact base and current sequence after each integration.
