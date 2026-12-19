# `world.services` Run lifecycle and decision orchestration decomposition JIT

Status: refreshed implementation JIT for the owner-isolated integration base `c5f6cd06375fd5ca64e2db301c68fedebea9c630` (2026-12-19). The first provider-work claim lifecycle slice has integrated at `0941c36e` / `0b3ff85d`; its six focused behavior tests passed again on the resulting tree and its helper was cleaned. Since `642c8fb3`, Session 2 extracted kitchen preparation persistence and related tests. That changed `world/services.py` in the meal-preparation family and changed `world/test_services.py`; the person-decision claim helper bodies are unchanged, now at lines 3251-3314. The six selected tests do not overlap Session 2's changed test classes. The person-decision claim/Run-lock move is implemented on this owner branch; six focused behavior tests passed on the c5f6-based tree, the owner helper was cleaned, and fresh exact-head source/JIT review passed at `76c30ea3c8460d5e77f154513bda2acae044ada6`. This bounded candidate is ready for manager cherry-pick. The owner goal covers the broader sequence, but every later source slice needs its own refreshed exact-base scope and review. The repository-wide parent is [repository-source-decomposition-plan.md](repository-source-decomposition-plan.md).

## Goal and scope

Move cohesive service responsibilities out of `world/services.py` without changing Run behavior, SQL authority, provider calls, schemas, APIs, worker ownership or event history. Keep `world.services` as the compatibility and orchestration surface while each moved symbol is adopted by its current callers.

The completed first slice moved the four advance provider-work claim/persist/fence helpers from `world/services.py` to `world/advance_provider_work.py`. The next candidate scope, pending fresh review, moves only `_lock_run_and_decision` and `_claim_decision` from `world/services.py` to `world/decision_claims.py`. Keep `_decision_claim_state`, `_resolve_one`, `resolve_decisions`, decision freeze, boundary application, Run creation/continuation and runtime construction in services for this slice. Later resolve/provider orchestration, freeze, boundary and lifecycle moves require fresh source maps, bounded JITs and exact review; this plan is not blanket authorization to move whole functions.

Do not edit Session 4's six person-knowledge helper bodies, their compatibility import/re-export block or tests owned by that slice. Do not edit Session 2's meal preparation helpers/tests. The completed provider-work module is top-level at `world/advance_provider_work.py`; the next candidate module is top-level `world/decision_claims.py`, with no dependency on services or `world/service_domains/`. The parent plan's `world/service_domains/` text is a preferred destination to evaluate for applicable seams, not a mandatory package or an architectural requirement for every module.

## Exact-base architecture and current contracts

The audit base is the manager's integration head `c5f6cd06375fd5ca64e2db301c68fedebea9c630`, which includes the provider-work claim extraction, room-visit projection plan and kitchen-preparation extraction. `world/services.py` is 9,301 lines and has 112 top-level functions. Session 2 moved meal-preparation persistence from `world/services.py:3181-3355` to `world/kitchen/preparations.py`; `world/test_services.py` received meal-specific coverage. No decision-claim code or selected behavior-test class changed. The next claim seam in this exact base is `_lock_run_and_decision` and `_claim_decision` at lines 3251-3314; `_resolve_one` at 3459-3532 calls these for claim acquisition and fenced answer/failure persistence. `resolve_decisions` at 6037-6070 remains the worker-facing coordinator. The Session 4 compatibility import remains at the file tail and is disjoint.

The controlling contracts are ADR-0001 (worker separated from HTTP), ADR-0003/0057 (SQL replay authority and durable provider attempts), ADR-0013/0053 (exclusive Run-owned mutable state and reusable fenced SimPy runtime), ADR-0018 (typed shared protocol), and ADR-0038 (idempotent notice boundary provider work and explicit retry). See [Simulation invariants](../../docs/v2/simulation-invariants.md). The repository source-decomposition parent plan also treats transactions, lock order, fencing, command idempotency, runtime invalidation/rebuild, provider provenance and event order as retained behavior.

Specific invariants for every slice:

- SQL is the only durable authority. Keep every current transaction, lock, compare-and-set and event write at its existing semantic boundary.
- Provider network calls remain outside database transactions. Preserve one write-ahead submission per POST, invocation/source revision provenance, fenced terminalization, ambiguity stop rules, and saved-result replay without another POST.
- RunRuntime work stays single-owner and serial per Run. Validate owner and fencing generation before claims and persistence; stale owners cannot begin later provider calls or commit results.
- Keep command receipts, Run revision checks, cache invalidation, rebuild after restart/revision/generation mismatch, and post-decision reconciliation intact.
- Keep causal/world event ordering and source chronology intact. Structural moves must not alter SimPy execution order, decision eligibility/order, results or API payloads.
- Preserve names imported from `world.services` and call-site monkeypatch interception wherever existing production/tests resolve those names there.

## Completed slice and next bounded candidate

The completed provider-work slice moved the four adjacent helpers at `world/services.py:6764-6872` into `world/advance_provider_work.py`. The manager integrated it as `0b3ff85d`; focused behavior tests passed 6/6 on the refreshed local tree. This section records the next decision claim candidate.

The next two adjacent helpers in `world/services.py:3251-3314` form a fenced database-backed decision claim lifecycle:

- `_lock_run_and_decision(decision_id, ...)` resolves the owning Run, locks it before the decision row, validates the current fencing generation when provided, and returns both locked objects. The Run-first lock order is required for takeover safety.
- `_claim_decision(decision_id, ...)` opens one atomic transaction, locks/revalidates the Run and decision, requires fenced context for provider-attempt version 1, avoids reclaiming answered/applied or live claimed decisions, fails closed when any prior submission is started/ambiguous, retires a stale no-submission invocation, claims the decision, and creates its version-1 invocation before returning the claim token.

`_resolve_one` (`world/services.py:3459-3532`) calls `_claim_decision` before the provider call and `_lock_run_and_decision` in separate atomic transactions to persist provider failure/ambiguity or the answer after the call. Keep those transaction boundaries, recorder fencing, provider I/O placement and answer persistence in `_resolve_one`; the new module owns only claim/locking logic. `_decision_claim_state` (`3317-3323`) is used by `serialize_run` (`8891-9110`) to project the existing claim age/stale fields and remains in services. `resolve_decisions` (`6037-6070`) retains boundary selection, ordered decision loop, lazy provider construction, waiting result, and `_apply_boundary` admission/application.

The new `world/decision_claims.py` may import Django transaction/time utilities, the required models, `DECISION_CLAIM_LEASE_SECONDS`, `DecisionError`, `ProviderAttemptHistoryError`, `create_decision_invocation_locked`, and `assert_run_lease_locked`. It must not import `world.services`, `_resolve_one`, views, runtime worker or engine. Keep the moved helper bodies and behavior unchanged. The module owns `DECISION_CLAIM_LEASE`; `world.services` imports it alongside `_lock_run_and_decision` and `_claim_decision`, preserving `_decision_claim_state`, direct existing imports and service lookup compatibility. No lazy service locator or broad re-export package.

Current call and compatibility evidence for the candidate:

- `_resolve_one` is the only production caller of `_claim_decision` and calls `_lock_run_and_decision` after external provider completion or failure. `resolve_decisions` remains in services and is used by the worker, management profiler, views and direct behavior tests.
- `world.test_api` directly imports `_claim_decision` and has a stale-owner rejection case; `world.test_provider_attempt_history` directly imports `_claim_decision` and `DECISION_CLAIM_LEASE` to verify stale no-submission reclaim/invocation history. Preserve both service import paths.
- A patch-target scan finds no patch of `_lock_run_and_decision` or `_claim_decision` via `world.services`. The `_resolve_one` callers in `world.test_services` and `world.test_provider_attempt_history` prove stale-claim rejection, answer/failure persistence, retries and ambiguity behavior; retain their assertions.
- `_decision_claim_state` is read by `serialize_run` only and is intentionally out of scope. `DECISION_CLAIM_LEASE` remains imported/exposed by `world.services` for that serializer helper and the existing test import.

## Ordered decomposition sequence

1. **Advance provider-work claim lifecycle (integrated at `0b3ff85d`).** The four provider-work helpers live in `world/advance_provider_work.py`; behavior tests cover stale fences, retry provenance and saved-result reuse.
2. **Decision claim and Run-lock owner (next candidate, pending fresh review).** Move only `_lock_run_and_decision` and `_claim_decision` to `world/decision_claims.py`, preserving the Run-then-decision lock order, atomic scope, fencing generation check, attempt-version gates, ambiguity stop, stale no-submission claim retirement, invocation creation and the service-level compatibility imports. Keep `_decision_claim_state`, `_resolve_one` and `resolve_decisions` in services. Run existing behavior tests for stale owner claim rejection, stale no-submission reclaim and provider outcome/fence persistence. Add no layout-only tests.
3. **Decision resolution/provider orchestration (future reviewed slice).** Re-audit `resolve_decisions`, `_resolve_one`, provider selection, `DecisionRequest`/`ProviderInvocation` locking, recorder binding, saved-answer replay and command completion against the then-current integration base. Keep `world.decision` as provider transport boundary. Do not move `freeze_decisions` or `_apply_boundary` by association. Preserve ADR-0049 decision ordering and ADR-0057 ambiguity/replay/fencing.
4. **Decision freezing and boundary application (future reviewed slices).** Treat `freeze_decisions` and `_apply_boundary` as Run-owned transactional orchestration. Map all cross-domain writes, lock order, event sequence, callbacks, transaction/savepoint scope and compatibility patch points before considering delegation. Prefer cohesive leaf modules whose dependencies are one-way. Keep writers in the existing transaction owner unless the slice explicitly moves a complete transaction protocol and proves atomicity/recovery behavior.
5. **Run lifecycle and Runtime coordination (future reviewed slice).** Re-audit `create_run`, `continue_run`, `create_run_runtime`, `advance_run`, command receipts, RunRuntime invalidation/rebuild, lease fencing and worker call sites. Keep durable command ownership in `world.run_runtime_commands` and worker dispatch/shutdown in `world.run_runtime_worker`. Do not create another runtime/owner or move a lifecycle function without retaining its service lookup/patch behavior.

Before each later step, refresh this JIT to exact current integration head, record precise changed/caller/test hunks, coordinate direct `world/services.py` overlap, and obtain fresh exact-plan review before source edits. If the source map shows a module cycle, unclear transaction ownership, moved patch lookup, changed provider call count, event-order shift or broader product behavior, narrow or stop and return a concrete evidence-backed question.

## Focused validation and review

For the completed step 1, these focused tests passed on the tree based on `446dd773` and now integrated at `0b3ff85d`:

- `world.test_api.HotelRunApiTests.test_stale_owner_cannot_claim_advance_provider_work`
- `world.test_api.HotelRunApiTests.test_stale_owner_cannot_persist_advance_provider_result`
- `world.test_api.HotelRunApiTests.test_stale_advance_owner_does_not_start_notice_provider_work`
- `world.test_api.HotelRunApiTests.test_provider_work_retry_requires_confirmation_and_records_repeated_call_risk`
- `world.test_api.HotelRunApiTests.test_completed_provider_work_is_reused_after_restart_before_apply`
- `world.test_provider_attempt_history.ProviderAttemptHistoryPersistenceTests.test_operator_retry_keeps_ambiguous_history_and_links_new_revision`

For the next candidate, use the owner-isolated database/test runner and run these existing behavior cases. Session 2's c5f6 extraction changed meal-preparation behavior tests in `world/test_services.py`; this slice does not edit tests, and its `BoundaryRecoveryTests.test_late_provider_answer_cannot_overwrite_a_new_claim_owner` case is at line 2865, outside the kitchen test hunk.

- `world.test_api.HotelRunApiTests.test_stale_owner_cannot_claim_a_decision`
- `world.test_provider_attempt_history.DecisionProviderAttemptPersistenceTests.test_stale_claim_without_a_submission_is_preserved_before_reclaim`
- `world.test_api.HotelRunApiTests.test_run_detail_explains_fresh_and_expired_decision_claims`
- `world.test_provider_attempt_history.DecisionProviderAttemptPersistenceTests.test_answered_jev_submission_is_persisted_with_the_fenced_decision_claim`
- `world.test_services.BoundaryRecoveryTests.test_late_provider_answer_cannot_overwrite_a_new_claim_owner`
- `world.test_provider_attempt_history.DecisionProviderAttemptPersistenceTests.test_lost_system_one_response_stops_the_fenced_decision_chain`

These cases prove stale-owner rejection, stale no-submission reclaim and invocation finalization, the serializer's service-level lease constant import, fenced answer persistence, late-owner exclusion and ambiguity fail-closed behavior. Tests must assert behavior, not module layout or import strings. Also run relevant repository validation and `git diff --check`, then obtain a fresh read-only exact-diff review. If the full local gate is required, follow the repository pre-commit workflow rather than launching a second duplicate full suite.

Acceptance for the next candidate:

1. The two claim/locking helpers live in `world/decision_claims.py` with their atomic scope, Run-first lock order, owner fencing and provider-history behavior unchanged.
2. Existing `world.services` names remain available to `_resolve_one` and direct importers; result/failure writes still lock the Run and decision through the preserved service lookup.
3. Focused existing behavior tests pass; no behavior test is deleted/weakened and no tautological/change-detector test is added.
4. No schema/migration, provider call count/order, API, event history, runtime worker, `resolve_decisions`, `_resolve_one`, `_decision_claim_state`, Session 2 meal preparation or Session 4 person-knowledge helper/import changes.
5. Fresh exact-diff review passes and the isolated commit is handed to the manager for cherry-pick to `codex/repo-decomposition-integration`; no separate PR to main.

## Rollback and artifacts

Each source slice is structural and additive. Roll back only its isolated commit, restoring the moved functions in `world.services` and removing the new module/import, without data migration. Keep the parent plan and this JIT through the complete lifecycle/orchestration goal; refresh the exact base and current sequence after each integration.
