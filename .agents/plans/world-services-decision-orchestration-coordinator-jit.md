# Run decision-resolution coordinator extraction JIT

Status: completed implementation JIT. The `resolve_decisions` coordinator implementation is integrated on the shared integration branch at `7cfe660f6034249de89502cbb1d91f7a2477e9aa`; this plan records the reviewed source base `4a5cf402125ff08d2dba0e80784eaf73088ca560` and the delivered compatibility boundary. It grants no further source-edit authority. Keep this completed artifact through the integration PR; retire it only in a successor after refreshed `main` contains both this plan and the promoted implementation outcome.

## Bounded scope and recommendation

Move the decision-resolution coordination sequence into `world/decision_orchestration.py`, while keeping a `world.services.resolve_decisions` wrapper with its current public signature and service-level collaborator lookup. The new module owns no provider transport, provider-attempt persistence, Run command lifecycle, boundary transaction or runtime cache. It coordinates those existing owners through explicit injected collaborators.

The wrapper must pass the current service bindings at call time: `_require_provider_attempt_owner`, `_require_current_ruleset`, `provider_for`, `_resolve_one`, and `_apply_boundary`. The new module may import `Boundary`, `DecisionRequest`, and `DecisionError`, but it must not import `world.services`, views, the worker, or the profiler. This preserves existing `patch("world.services.provider_for", ...)` behavior and keeps module dependencies one-way. Passing `_resolve_one`, `_apply_boundary`, and the guard functions preserves service patch interception even where no direct test patch was found.

Keep the wrapper's parameter list and defaults unchanged: `run`, `domain_catalog=None`, `runtime_owner_id=None`, `fencing_generation=None`, and `command_id=None`. Keep the worker, profiler, fixtures, tests and other callers on `world.services.resolve_decisions`. No direct caller migration is included.

## Exact-base source and call map

At exact shared head `4a5cf402125ff08d2dba0e80784eaf73088ca560`:

- `world/services.py` has 8,974 lines and 102 top-level functions. `resolve_decisions` is 34 lines at lines 5710-5743. It refreshes the Run, validates owner and current ruleset, selects the newest boundary, resolves unresolved decisions in stable ID order with one lazily constructed provider, refreshes the boundary, returns a waiting result while choices remain, otherwise delegates application and translates the two negative outcomes into `DecisionError`.
- The coordinator opens no transaction. Provider-attempt writes/calls remain owned by `_resolve_one` and `world/decision_resolution.py` plus the existing claim and recorder modules. SQL boundary mutation, locking, fencing and terminal command completion remain owned by `_apply_boundary`. Preserve those transaction boundaries and keep network calls outside database transactions.
- `world/run_runtime_worker.py:21,108` imports/calls `resolve_decisions` from services for committed RESOLVE commands, then invalidates its in-memory runtime after the result. Do not change worker dispatch, command receipt, lease fencing or invalidation.
- `world/management/commands/profile_longitudinal_run.py:840` calls `services.resolve_decisions` for the resolve action. Keep the profiler on the same service entry point.
- `world/views.py:409` handles API resolve admission by queuing a RunCommand; it does not call this coordinator. Keep that route, validation, idempotency key and response unchanged.
- `world/test_services.py` has broad direct coverage in `BoundaryRecoveryTests`. In particular, `test_pressure_deferral_is_saved_with_its_review_event_cause_and_visible_option` patches `world.services.provider_for` and validates application plus causal follow-up; `test_failed_local_and_hosted_attempts_are_persisted_under_the_claim` exercises persisted provider attempts; restart tests exercise saved-answer reuse and fresh-claim handling. Preserve their exact service patch target and run these existing tests rather than adding shape tests.
- `world/test_api.py:3422+` contains `RunResolveAdmissionConcurrencyTests.test_inflight_resolve_and_admission_serialize_on_run_before_boundary`, whose apply-side path patches `world.services._require_current_ruleset` and verifies Run-first serialization. The coordinator must continue passing the current guard and boundary applier from services so these patches remain effective.

The selected seam is the call-level coordination sequence, not `_apply_boundary` or `freeze_decisions`. `freeze_decisions` remains a 736-line Run-owned transaction with extensive cross-domain writes and failure/rollback tests; `_apply_boundary` remains a 2,300-line Run-owned transactional writer. They need separate complete transaction maps before any move.

## Behavior and compatibility contract

The extracted module must preserve this order and all outputs exactly:

1. Refresh the Run from SQL.
2. Validate provider-attempt owner/fence, then current ruleset.
3. Select the latest boundary; retain `no_pending_boundary` when missing or already applied.
4. Iterate decisions ordered by ID. Construct the provider lazily, once, only when the first unresolved decision is encountered; pass each decision ID and exact owner/fencing values to `_resolve_one`.
5. Refresh the same boundary from SQL and return `{"applied": False, "waiting_for_provider": True, "activities_started": 0}` while any decision is neither ANSWERED nor APPLIED.
6. Otherwise call `_apply_boundary` with the same boundary ID, domain catalog, owner/fence and command ID. Preserve `room_use_conflict` for `-1`, `stale_boundary` for other negative values, and the current applied result shape.

Do not change Run revision or lease checks, provider selection/fallback, attempt accounting, ambiguity/replay behavior, answer order, event order, transaction ownership, errors, command completion, provider-call count, runtime invalidation, API responses or profiler metrics. Do not add transactions around orchestration or provider work.

## Validation and handoff

- Run the existing `world.test_services.BoundaryRecoveryTests` class through the owner-isolated Django helper. It covers decision completion, persisted provider attempts, deferral events and restart/reclaim behavior.
- Run the existing `world.test_api.HotelRunApiTests.test_resolve_admission_rechecks_pending_boundary_under_run_lock` and `world.test_api.RunResolveAdmissionConcurrencyTests.test_inflight_resolve_and_admission_serialize_on_run_before_boundary` where label discovery confirms the class path. These guard admission/application concurrency; no new API behavior is intended.
- Verify service function signature compatibility and that patched `world.services.provider_for`, `_resolve_one`, `_apply_boundary`, `_require_provider_attempt_owner`, and `_require_current_ruleset` are the values used by the coordinator. Use the existing behavioral tests as the proof; do not add change-detector or layout tests without a genuine coverage gap.
- Check module imports for cycles, inspect the source diff for only the new coordinator, the service wrapper/import and any exact JIT updates, and run `git diff --check`.
- Obtain fresh read-only exact-diff review. Fix findings and re-review before handing reviewed commits to the manager for cherry-pick to `codex/repo-decomposition-integration`. Do not create a PR to main or modify the shared branch.

Rollback restores the original `resolve_decisions` body in services, removes its imported coordinator binding, and deletes `world/decision_orchestration.py`. No schema or persisted data is involved.
