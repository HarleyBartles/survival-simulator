# `world.services` Run lifecycle and decision orchestration decomposition JIT

Status: refreshed implementation JIT for the owner-isolated integration base `446dd773007de0ffb5fd1fc82b8aaa1e7e2384ec` (2026-12-19). The bounded first slice is the provider-work claim lifecycle below. This exact base was refreshed from `c54e03bf4056caeedaf4ad11c70672cbad9ff3b4`; the intervening integration commit extracted the six person-knowledge read helpers into `world/service_domains/person_knowledge_reads.py` and added their compatibility import at the tail of `world/services.py`. The provider-work helpers and their top-of-file import/call sites are unchanged; the tail import does not overlap. No source wiring/edit may proceed until the refreshed exact plan is reviewed. The owner goal covers the sequence, but every later source slice needs its own refreshed exact-base scope and review before edits. The repository-wide parent is [repository-source-decomposition-plan.md](repository-source-decomposition-plan.md).

## Goal and scope

Move cohesive service responsibilities out of `world/services.py` without changing Run behavior, SQL authority, provider calls, schemas, APIs, worker ownership or event history. Keep `world.services` as the compatibility and orchestration surface while each moved symbol is adopted by its current callers.

This JIT defines the sequence and authorizes only its first reviewed source slice: move the four advance provider-work claim/persist/fence helpers from `world/services.py` into `world/advance_provider_work.py`. Keep `advance_run`, `_advance_has_notice_provider_work`, decision freeze/resolve, boundary application, Run creation/continuation and runtime construction in `world.services` for this slice. Later lifecycle/freeze/resolve/boundary moves require fresh source maps, bounded JITs and exact review; this plan is not blanket authorization to move whole functions.

Do not edit Session 4's six person-knowledge helper bodies, their compatibility import/re-export block or tests owned by that slice. Do not edit Session 2's meal preparation helpers/tests. The top-level `world/advance_provider_work.py` destination avoids competing with Session 4's planned `world/service_domains/person_knowledge_reads.py` and package initializer. The parent plan's `world/service_domains/` text is a preferred destination to evaluate for applicable seams, not a mandatory package or an architectural requirement for every module.

## Exact-base architecture and current contracts

The audit base is the manager's integration head `446dd773007de0ffb5fd1fc82b8aaa1e7e2384ec`, which contains the staff payload mapper, scenario bootstrap event assembly, and person-knowledge read-projection extractions. `world/services.py` is 9,563 lines and has 119 top-level functions. The four provider-work helpers now start at lines 6764-6872; the new Session 4 compatibility import is at the file tail around line 9556 and is a separate hunk. Its largest transaction owners remain `_apply_boundary`, `advance_run` and `freeze_decisions`; their size is not a reason to fragment them without a separately mapped cohesive boundary.

The controlling contracts are ADR-0001 (worker separated from HTTP), ADR-0003/0057 (SQL replay authority and durable provider attempts), ADR-0013/0053 (exclusive Run-owned mutable state and reusable fenced SimPy runtime), ADR-0018 (typed shared protocol), and ADR-0038 (idempotent notice boundary provider work and explicit retry). See [Simulation invariants](../../docs/v2/simulation-invariants.md). The repository source-decomposition parent plan also treats transactions, lock order, fencing, command idempotency, runtime invalidation/rebuild, provider provenance and event order as retained behavior.

Specific invariants for every slice:

- SQL is the only durable authority. Keep every current transaction, lock, compare-and-set and event write at its existing semantic boundary.
- Provider network calls remain outside database transactions. Preserve one write-ahead submission per POST, invocation/source revision provenance, fenced terminalization, ambiguity stop rules, and saved-result replay without another POST.
- RunRuntime work stays single-owner and serial per Run. Validate owner and fencing generation before claims and persistence; stale owners cannot begin later provider calls or commit results.
- Keep command receipts, Run revision checks, cache invalidation, rebuild after restart/revision/generation mismatch, and post-decision reconciliation intact.
- Keep causal/world event ordering and source chronology intact. Structural moves must not alter SimPy execution order, decision eligibility/order, results or API payloads.
- Preserve names imported from `world.services` and call-site monkeypatch interception wherever existing production/tests resolve those names there.

## Source map and first bounded slice

The four adjacent helpers in `world/services.py:6764-6872` form a database-backed claim lifecycle:

- `_lock_advance_provider_owner(run_id, source_revision, owner_id, fencing_generation)` locks the Run, validates the lease generation when owned, rejects incomplete owner context and rejects an unexpected Run revision.
- `_claim_advance_provider_work(run, source_revision, ...)` opens an atomic transaction, locks/validates the Run owner, enforces version-1 fencing, creates or reuses the `(run, source_revision)` claim, creates the fenced invocation and links an authorized ADR-0038 retry, returns a saved completed result, and fails closed for failed/in-progress claims.
- `_persist_advance_provider_work(work, source_revision, ...)` opens an atomic transaction, revalidates owner/revision, locks and compare-and-sets the claimed work row, persists its result/status, and finalizes the current-generation provider invocation as completed, failed or ambiguous based on the recorded submissions.
- `_revalidate_advance_provider_owner(...)` performs the short atomic owner/revision validation before a later external notice-provider step.

Their direct service orchestration caller is `advance_run` (`world/services.py:7231` onward): it checks whether the boundary needs notice provider work, claims the source revision before external work, revalidates ownership before calls, persists the result, then later applies it through the existing Run boundary path. Keep that orchestration in `advance_run`. `_advance_has_notice_provider_work` performs the notice detection/query and also remains in services.

The new `world/advance_provider_work.py` may import Django transaction/time utilities, required `world.models`, `DecisionError`, provider-attempt recorder/history primitives, and `assert_run_lease_locked`. It must not import `world.services`, `advance_run`, HTTP views, runtime worker, or the engine. Keep the moved helper bodies and their behavior unchanged. `world.services` adds a direct compatibility import of the same four symbols, leaving all four lookup names available to `advance_run`, existing direct imports, and any patch at the service lookup site. The module's own `_claim`/`_persist` references to `_lock_advance_provider_owner` resolve within the new module so the owner lock implementation is cohesive. Do not add a lazy service locator or broad re-export package.

Current call and compatibility evidence:

- `advance_run` calls `_claim_advance_provider_work`, `_persist_advance_provider_work` and `_revalidate_advance_provider_owner`; `_claim` and `_persist` call `_lock_advance_provider_owner` internally.
- `world/test_api.py` directly imports/uses the claim and persist helpers. `HotelRunApiTests` proves stale-owner claim/persist rejection, no provider work starts under a stale owner, retry confirmation/history, in-progress exclusion and completed-result reuse after restart.
- `world/test_provider_attempt_history.py` directly imports/uses claim/persist helpers. `ProviderAttemptHistoryPersistenceTests` proves authorized retry links prior invocation/submissions and aggregate deviation, and reconciliation covers claim provenance.
- A current test-patch scan found no patch of these four function symbols or their internal lock/history functions through `world.services`. One unrelated `world.services.WorldEvent.objects.bulk_create` patch exists in a separate event-persistence test; both imports refer to the same Django model class, and the move must not alter that event test's behavior. Preserve the tests' direct `world.services` imports. Any newly discovered name-lookup patch target must be retained or explicitly injected, with an exact behavior test proving patch interception.
- `world.run_runtime_worker` imports `advance_run`, `continue_run`, `create_run_runtime` and `resolve_decisions` from services. `profile_longitudinal_run.py` patches `world.services.create_run_runtime` and `world.services.provider_for`. The first slice changes neither entrypoint nor provider global.

## Ordered decomposition sequence

1. **Advance provider-work claim lifecycle (this first source slice).** Move only the four named functions to `world/advance_provider_work.py`, preserving atomic boundaries and service imports. Keep notice detection and all `advance_run` control flow in services. Run the focused existing behavior tests below. No new test is needed for a file move if those tests exercise the moved behavior through the preserved service import; add a test only if an exact behavior gap is found.
2. **Decision resolution/provider orchestration (future reviewed slice).** Re-audit `resolve_decisions`, `_resolve_one`, `_claim_decision`, provider selection, `DecisionRequest`/`ProviderInvocation` locking, recorder binding, saved-answer replay and command completion against the then-current integration base. Keep `world.decision` as provider transport boundary. Do not move `freeze_decisions` or `_apply_boundary` by association. Preserve ADR-0049 decision ordering and ADR-0057 ambiguity/replay/fencing.
3. **Decision freezing and boundary application (future reviewed slices).** Treat `freeze_decisions` and `_apply_boundary` as Run-owned transactional orchestration. Map all cross-domain writes, lock order, event sequence, callbacks, transaction/savepoint scope and compatibility patch points before considering delegation. Prefer cohesive leaf modules whose dependencies are one-way. Keep writers in the existing transaction owner unless the slice explicitly moves a complete transaction protocol and proves atomicity/recovery behavior.
4. **Run lifecycle and Runtime coordination (future reviewed slice).** Re-audit `create_run`, `continue_run`, `create_run_runtime`, `advance_run`, command receipts, RunRuntime invalidation/rebuild, lease fencing and worker call sites. Keep durable command ownership in `world.run_runtime_commands` and worker dispatch/shutdown in `world.run_runtime_worker`. Do not create another runtime/owner or move a lifecycle function without retaining its service lookup/patch behavior.

Before each later step, refresh this JIT to exact current integration head, record precise changed/caller/test hunks, coordinate direct `world/services.py` overlap, and obtain fresh exact-plan review before source edits. If the source map shows a module cycle, unclear transaction ownership, moved patch lookup, changed provider call count, event-order shift or broader product behavior, narrow or stop and return a concrete evidence-backed question.

## Focused validation and review

For step 1, run the existing tests that exercise the source behavior, including:

- `world.test_api.HotelRunApiTests.test_stale_owner_cannot_claim_advance_provider_work`
- `world.test_api.HotelRunApiTests.test_stale_owner_cannot_persist_advance_provider_result`
- `world.test_api.HotelRunApiTests.test_stale_advance_owner_does_not_start_notice_provider_work`
- `world.test_api.HotelRunApiTests.test_provider_work_retry_requires_confirmation_and_records_repeated_call_risk`
- `world.test_api.HotelRunApiTests.test_completed_provider_work_is_reused_after_restart_before_apply`
- `world.test_provider_attempt_history.ProviderAttemptHistoryPersistenceTests.test_operator_retry_keeps_ambiguous_history_and_links_new_revision`

Use the repository's configured database/test runner through the owner-isolated worktree. The test choice is behavior-based: these cases assert persistent claims, stale-owner rejection, provider call exclusion, replay and retry provenance. Do not add a module-layout or import-shape test. Also run the normal repository validation for changed backend code, `git diff --check`, and a fresh read-only exact-diff review. If a full local gate is required, follow the repository pre-commit workflow rather than launching a second duplicate full suite.

Acceptance for step 1:

1. The four helpers live in one top-level module and retain their behavior, SQL transaction boundaries, row lock order and fenced provider-history writes.
2. Existing `world.services` names and import call sites continue to resolve; `advance_run` uses the preserved service lookups, so a service-site patch still intercepts orchestration.
3. Focused behavior tests above pass; no existing behavior test is deleted or weakened and no tautological/change-detector test is added.
4. No changes to schemas/migrations, provider invocation count/order, event order, API contract, RunRuntime worker, `advance_run` flow, Session 2 meal helpers, or Session 4 person-knowledge helper bodies/import block.
5. Fresh exact-diff review passes and the isolated commit is handed to the manager for cherry-pick to `codex/repo-decomposition-integration`; no separate PR to main.

## Rollback and artifacts

The first source slice is structural and additive. Rollback is a single isolated commit revert restoring the four function bodies in `world.services` and removing the new module/import, without data migration or resource cleanup. Keep the parent plan and this JIT through the complete lifecycle/orchestration goal; later slices refresh the same JIT and update completed/remaining scope only after their evidence and reviews are available.
