# `world.services` decision-resolution extraction JIT

Status: implementation JIT for owner branch `codex/world-services-next-run-orchestration`, exact shared integration base `06900909ab89bcf09d2a1be84b38d9799cd694f0` (2026-12-19). This base includes the reviewed decision-claim extraction (`world/decision_claims.py`) and the kitchen-preparation extraction (`world/kitchen/preparations.py`). The source and plan commits for the predecessor decision-claim slice are integrated in `9721d5e8e934ad28a898efd2b9aa960ac7a8ab70` and `06900909ab89bcf09d2a1be84b38d9799cd694f0`. This plan is limited to moving the existing provider-resolution helper group out of `world/services.py`; it does not authorize changes to provider or simulation behavior. Obtain fresh exact-plan review before source edits.

## Goal and bounded change

Move these seven adjacent functions from `world/services.py` into a new top-level `world/decision_resolution.py`:

- `_choose_provider`
- `_decision_provider_code`
- `_provider_usage`
- `_provider_attempt_outcome`
- `_provider_success_evidence`
- `_provider_failure_evidence`
- `_resolve_one`

At the exact base, the block is `world/services.py:3320-3468`. Keep the original seven names imported into `world.services` so `resolve_decisions`, direct importers and test callers continue resolving the same bindings. Do not move `resolve_decisions`, `_apply_boundary`, `_decision_claim_state`, provider transports, decision freezing, or any Run lifecycle/runtime function. The parent sequence is in [repository-source-decomposition-plan.md](repository-source-decomposition-plan.md); the preceding claim/fence slice is documented in [world-services-run-lifecycle-decision-orchestration-jit.md](world-services-run-lifecycle-decision-orchestration-jit.md).

## Source and caller audit

At exact base `06900909ab89bcf09d2a1be84b38d9799cd694f0`, the previous decision-claim move is present in `world/decision_claims.py`. `world/services.py` imports `_claim_decision` and `_lock_run_and_decision` from that module. The provider-resolution block at `world/services.py:3320-3468` calls those two functions for claim creation and fenced terminal persistence. Static call-site search found:

- `resolve_decisions` in `world/services.py` is the only production caller of `_resolve_one`.
- `_choose_provider`, `_decision_provider_code`, `_provider_usage`, `_provider_attempt_outcome`, `_provider_success_evidence`, and `_provider_failure_evidence` have no callers outside the adjacent provider-resolution block.
- `world.run_runtime_worker`, the longitudinal profiler, views and direct application callers continue to invoke `world.services.resolve_decisions`; they do not own provider-answer persistence.
- `world.test_provider_attempt_history` and `world.test_services` import `_resolve_one` from `world.services` and call it directly. Preserve that service import path. No patch target for the seven moved names was found in the test tree; provider-fallback tests patch their existing provider transport seams in `world.decision`.

The module must have one-way dependencies on `world.decision_claims`, `world.decision`, `world.codex`, `world.models`, `world.provider_attempt_history` and `world.provider_catalog`, plus Django transactions, `asgiref` sync adaptation, validation and timing utilities as required by the unchanged bodies. It must not import `world.services`, views, the runtime worker or engine. Leave `_apply_boundary` and its transaction/application logic in services. Do not add callbacks to services or turn the compatibility facade into a service locator.

## Behavior and persistence contracts

This is a structural move. Preserve function bodies and provider/evidence outcomes. In particular:

- Keep sync and async provider adaptation in `_choose_provider`; keep System One/hosted Jev ordering, bounded retries and fallback policy inside the existing provider implementation.
- Preserve typed-packet validation, provider evidence normalization, requested/observed provider attribution, error categories, usage validation and elapsed-time calculation.
- Keep `_claim_decision` before external work. Keep inference outside database transactions. Do not combine or widen the existing separate atomic transactions for failure/ambiguity persistence and answer persistence.
- After external work, retain Run-first locking, claim-token/status checks and RunRuntime fencing through `world.decision_claims`. A stale owner must not save a failure, terminal invocation or answer.
- Preserve durable `ProviderInvocation` and `ProviderSubmission` recording, including write-ahead submission rows, fenced terminalization, ambiguous-outcome stop behavior, invocation completion, and replay from the saved answer without another provider call.
- Keep `resolve_decisions` in services as the boundary coordinator. It retains current boundary validation/selection, decision ordering, lazy provider selection, waiting results, command ownership, `_apply_boundary` admission/application and post-resolution behavior.
- Do not change `DecisionRequest` state transitions, error codes, provider attempt count/order, boundary or Run revision, API fields, events, event order, replay or logical simulation time.

The governing decisions are [ADR-0003](../../docs/decisions/0003-record-runs-for-replay-and-intervention.md), [ADR-0026](../../docs/decisions/0026-local-system-one-with-hosted-jev-fallback.md), [ADR-0038](../../docs/decisions/0038-idempotent-boundary-provider-work.md), [ADR-0049](../../docs/decisions/0049-composable-intention-and-action-decisions.md), and [ADR-0057](../../docs/decisions/0057-durable-provider-submission-history-and-ambiguous-recovery.md). Preserve the applicable invariants in [simulation-invariants.md](../../docs/v2/simulation-invariants.md), especially frozen decisions, provider waits outside transactions, saved-answer replay and causal traceability.

## Existing behavior coverage

Do not add a layout-only test. These existing cases exercise the moved helper directly and verify the frozen-boundary coordinator still reaches provider resolution and applies the selected behavior:

- `world.test_provider_attempt_history.DecisionProviderAttemptPersistenceTests.test_answered_jev_submission_is_persisted_with_the_fenced_decision_claim`
- `world.test_provider_attempt_history.DecisionProviderAttemptPersistenceTests.test_lost_system_one_response_stops_the_fenced_decision_chain`
- `world.test_provider_attempt_history.DecisionProviderAttemptPersistenceTests.test_system_one_connect_failure_records_no_send_and_allows_one_jev_fallback`
- `world.test_provider_attempt_history.DecisionProviderAttemptPersistenceTests.test_outer_decision_deadline_records_cancelled_system_one_submission_as_ambiguous`
- `world.test_provider_attempt_history.DecisionProviderAttemptPersistenceTests.test_outer_decision_deadline_records_cancelled_jev_submission_as_ambiguous`
- `world.test_provider_attempt_history.DecisionProviderAttemptPersistenceTests.test_known_local_status_records_each_attempt_and_links_jev_fallback`
- `world.test_services.BoundaryRecoveryTests.test_local_fallback_answer_and_provider_attempts_persist_together`
- `world.test_services.BoundaryRecoveryTests.test_deadline_failure_is_persisted_and_reclaimable_before_the_lease`
- `world.test_services.BoundaryRecoveryTests.test_late_provider_answer_cannot_overwrite_a_new_claim_owner`
- `world.test_services.BoundaryRecoveryTests.test_failed_local_and_hosted_attempts_are_persisted_under_the_claim`
- `world.test_services.KnownWaterSourceCompositionTests.test_injected_registered_provider_freezes_and_applies_with_empty_legacy_options`

Run these through the owner-isolated Django helper. The first six cases are in `world/test_provider_attempt_history.py::DecisionProviderAttemptPersistenceTests`; the next four are in `world/test_services.py::BoundaryRecoveryTests`; the final case is in `world/test_services.py::KnownWaterSourceCompositionTests`. The coordinator case proves the service-level `resolve_decisions` path still freezes, resolves and applies a provider choice after the compatibility import is introduced. Do not edit Session 2's kitchen-preparation behavior tests or Session 4's room-visit/person-knowledge projection hunks.

## Implementation, review and handoff

1. Obtain fresh exact-plan review on the frozen JIT and source map before changing production source.
2. Move only the seven listed functions, with exact bodies, into `world/decision_resolution.py`; replace their definitions in services with compatibility imports. Retain any existing service-level import of a dependency that is still used elsewhere.
3. Run the eleven focused behavior tests above, relevant import/contract checks and `git diff --check`. Review dependency direction and verify imports succeed through both `world.services` and the new module.
4. Obtain fresh read-only exact-diff review on the exact source head; fix findings and repeat relevant checks/review.
5. Deliver the reviewed commit to the manager for cherry-pick onto `codex/repo-decomposition-integration`. Do not edit that shared branch and do not create a PR to main.

Acceptance requires the original service bindings to remain usable; the new module to have no service dependency; the eleven behavior tests to pass; Run-first fencing, transaction boundaries, provider provenance, ambiguity handling, replay and event/application ordering to remain unchanged; and fresh exact-plan and exact-diff reviews to pass.

## Exclusions and rollback

No provider/model/Run execution, API/schema/OpenAPI, migrations, behavior change, dependency addition, test-file split, Session 2/4 source edit, or `resolve_decisions`/`_apply_boundary` extraction is included. Rollback is limited to restoring these seven bodies to `world.services`, removing the new module and removing its compatibility import. No persisted data changes are involved.
