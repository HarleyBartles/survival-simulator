# `world.services` Run lifecycle and decision orchestration decomposition JIT

Status: lifecycle/decision-orchestration sequence plan, refreshed to manager integration head `271f9297c4dc01d9ae2c109174c166f6478f45f6` (2026-12-19). The advance provider-work claim lifecycle slice is integrated at `0b3ff85d`; the decision claim/lock slice at `9721d5e8`; the provider-resolution helpers at `e64456f5`; and housekeeping demand at `271f9297`. Their `world.services` compatibility bindings remain available. Provider resolution passed 11 focused behavior tests and fresh exact-plan/exact-diff review before manager integration. The next bounded claim-state projection has its own [exact-base JIT](world-services-decision-claim-state-projection-jit.md) at 271f9297. Session 2's housekeeping persistence remains in `world/housekeeping_demand.py`; meal preparation remains in `world/kitchen/preparations.py`. The broader owner goal remains active, and every later source slice needs a current-base scope and review. The repository-wide parent is [repository-source-decomposition-plan.md](repository-source-decomposition-plan.md).

## Goal and scope

Move cohesive service responsibilities out of `world/services.py` without changing Run behavior, SQL authority, provider calls, schemas, APIs, worker ownership or event history. Keep `world.services` as the compatibility and orchestration surface while each moved symbol is adopted by its current callers.

The provider-work claim/persist/fence helpers are integrated in `world/advance_provider_work.py`; `_lock_run_and_decision` and `_claim_decision` are integrated in `world/decision_claims.py`; and the seven provider-resolution helpers are integrated in `world/decision_resolution.py`. The current exact-base claim-state projection candidate is specified in [world-services-decision-claim-state-projection-jit.md](world-services-decision-claim-state-projection-jit.md), pinned to `271f9297c4dc01d9ae2c109174c166f6478f45f6`. Keep `serialize_run`, decision freeze, boundary application, Run creation/continuation and runtime construction in services. Later freeze, boundary and lifecycle moves require fresh source maps, bounded JITs and exact review; this plan is not blanket authorization to move whole functions.

Do not edit Session 4's six person-knowledge helper bodies, their compatibility import/re-export block or tests owned by that slice. Do not edit Session 2's meal preparation helpers/tests. The integrated modules are `world/advance_provider_work.py`, `world/decision_claims.py`, and `world/decision_resolution.py`. The current claim-state candidate adds one helper to existing `world/decision_claims.py`; it does not create a package or require `world/service_domains/`. The parent plan's `world/service_domains/` text is a preferred destination to evaluate for applicable seams, not a mandatory package or an architectural requirement for every module.

## Exact-base architecture and current contracts

At exact integration head `271f9297c4dc01d9ae2c109174c166f6478f45f6`, `world/services.py` is 8,982 lines with 103 top-level functions. The provider-work lifecycle is in `world/advance_provider_work.py`, decision claim/locking and lease ownership are in `world/decision_claims.py`, provider answer/evidence resolution is in `world/decision_resolution.py`, housekeeping demand is in `world/housekeeping_demand.py`, and meal preparation is in `world/kitchen/preparations.py`. The current candidate `_decision_claim_state` occupies lines 3147-3154 and is called only by `serialize_run` at line 8618. `serialize_run` remains in services. `world.test_api.HotelRunApiTests.test_run_detail_explains_fresh_and_expired_decision_claims` covers the end-to-end run-detail fields for fresh, expired and pending decisions. The exact source map found no patch target for the helper; existing service imports of the lease constant must remain.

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

The current candidate moves only `_decision_claim_state` (`world/services.py:3147-3154`) into the existing `world/decision_claims.py`. Its sole production caller is in `serialize_run` (starting at `world/services.py:8572`, call at 8618). The projection is read-only and keeps pending decision fields for the run-detail response. Preserve the `world.services` alias and the existing `DECISION_CLAIM_LEASE` compatibility import; the API test imports that constant through services.

The new function does not add dependencies: `world.decision_claims` already imports `timezone` and defines `DECISION_CLAIM_LEASE`. It must remain independent of services, views and serializers. Keep the exact age clamp/truncation, missing timestamp behavior and strict `>` stale boundary. Do not modify `serialize_run`, response fields, claim transactions, lease duration, API routing or claim/retry behavior.

The existing `world.test_api.HotelRunApiTests.test_run_detail_explains_fresh_and_expired_decision_claims` covers fresh, stale and unclaimed cases through `GET /api/runs/<id>/`; it also imports the lease constant from `world.services`. No patch target for `_decision_claim_state` was found. Add no test; run this existing behavior case and verify import compatibility.

## Ordered decomposition sequence

1. **Advance provider-work claim lifecycle (integrated at `0b3ff85d`).** The four provider-work helpers live in `world/advance_provider_work.py`; behavior tests cover stale fences, retry provenance and saved-result reuse.
2. **Decision claim and Run-lock owner (integrated at `9721d5e8`).** `_lock_run_and_decision` and `_claim_decision` live in `world/decision_claims.py`, preserving Run-first lock order, atomic scope, fencing generation, attempt-version gates, ambiguity stop, stale no-submission retirement, invocation creation and service compatibility imports.
3. **Decision resolution/provider orchestration (integrated at `e64456f5`).** The seven helper functions live in `world/decision_resolution.py`; service imports retain their bindings. `resolve_decisions` and `_apply_boundary` remain in services.
4. **Decision-claim state projection (next reviewed slice).** Follow [world-services-decision-claim-state-projection-jit.md](world-services-decision-claim-state-projection-jit.md), exact base `271f9297c4dc01d9ae2c109174c166f6478f45f6`. Move only `_decision_claim_state` into existing `world/decision_claims.py`, retaining helper and lease-constant compatibility via `world.services`; preserve `serialize_run` and run-detail response behavior.
5. **Decision freezing and boundary application (future reviewed slices).** Treat `freeze_decisions` and `_apply_boundary` as Run-owned transactional orchestration. Map all cross-domain writes, lock order, event sequence, callbacks, transaction/savepoint scope and compatibility patch points before considering delegation. Prefer cohesive leaf modules whose dependencies are one-way. Keep writers in the existing transaction owner unless the slice explicitly moves a complete transaction protocol and proves atomicity/recovery behavior.
6. **Run lifecycle and Runtime coordination (future reviewed slice).** Re-audit `create_run`, `continue_run`, `create_run_runtime`, `advance_run`, command receipts, RunRuntime invalidation/rebuild, lease fencing and worker call sites. Keep durable command ownership in `world.run_runtime_commands` and worker dispatch/shutdown in `world.run_runtime_worker`. Do not create another runtime/owner or move a lifecycle function without retaining its service lookup/patch behavior.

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

For the current claim-state projection candidate, run the existing behavior test `world.test_api.HotelRunApiTests.test_run_detail_explains_fresh_and_expired_decision_claims`. Acceptance is the unchanged exact helper behavior, both `world.services` compatibility names (`_decision_claim_state` and `DECISION_CLAIM_LEASE`), no serializer/API or claim-transaction changes, fresh exact-plan/exact-diff reviews, and manager cherry-pick of the isolated commit.

## Rollback and artifacts

Each source slice is structural and additive. Roll back only its isolated commit, restoring the moved functions in `world.services` and removing the new module/import, without data migration. Keep the parent plan and this JIT through the complete lifecycle/orchestration goal; refresh the exact base and current sequence after each integration.
