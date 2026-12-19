# `world.services` decision-claim state projection extraction JIT

Status: implemented and integrated on the shared branch at `4a5cf402125ff08d2dba0e80784eaf73088ca560`. This JIT's implementation base was `271f9297c4dc01d9ae2c109174c166f6478f45f6`. Manager and independent exact-plan reviews passed; the unchanged projection moved into `world/decision_claims.py`, the service compatibility binding remains, and `world.test_api.HotelRunApiTests.test_run_detail_explains_fresh_and_expired_decision_claims` passed 1/1. The owner-isolated test helper was cleaned and verified absent. Keep this artifact through the manager's consolidated integration PR.

## Goal and bounded change

Move only `_decision_claim_state(decision, now=None)` from `world/services.py:3147-3154` into `world/decision_claims.py`. Add it to the existing compatibility import from `world.decision_claims` in `world.services`, preserving `world.services._decision_claim_state` for its serializer call and any existing direct importers. Keep `DECISION_CLAIM_LEASE` available from `world.services`; `world.test_api` and `world.test_services` import this constant through that module.

Do not move `serialize_run`, `DecisionRequest` state transitions, the claim transaction helpers, Run command/fence logic, provider resolution, `resolve_decisions`, `freeze_decisions`, `_apply_boundary`, or any Runtime/lifecycle function. Do not add a module, test, endpoint or response field. Keep the helper body unchanged.

## Source and caller audit

At exact integration head `271f9297c4dc01d9ae2c109174c166f6478f45f6`:

- `world/decision_claims.py` already owns `DECISION_CLAIM_LEASE`, `_lock_run_and_decision`, and `_claim_decision`; it imports `django.utils.timezone` and uses the lease constant in the existing stale-claim transaction.
- `_decision_claim_state` is eight source lines at `world/services.py:3147-3154`. Its only production caller is in `serialize_run` (`world/services.py:8572+`), when constructing `pending_decisions`; the call is at line 8618. Session 2's housekeeping extraction changed earlier file offsets but not this helper or its caller.
- The helper reads a `DecisionRequest`, performs no database access or writes, and returns `(claim_age_seconds, claim_is_stale)`. Age is a nonnegative truncated integer number of seconds or `None` when unclaimed. Staleness applies only to `CLAIMED`; a missing `claimed_at` is stale, otherwise elapsed time must be strictly greater than `DECISION_CLAIM_LEASE`. Preserve the helper's exact `now = now or timezone.now()` behavior and strict boundary comparison.
- `config/urls.py` routes `GET /api/runs/<int:run_id>/` to `world.views.run_detail`; that path uses `serialize_run` and exposes `claim_age_seconds` and `claim_is_stale` on each pending-decision projection.
- `world.test_api.HotelRunApiTests.test_run_detail_explains_fresh_and_expired_decision_claims` exercises the current end-to-end response for fresh, expired and pending claims. No direct patch target for `_decision_claim_state` was found. Existing tests also import `DECISION_CLAIM_LEASE` from `world.services`; preserve that binding.

The new dependency direction remains one-way: `world.services` imports the projection alongside existing claim names, while `world.decision_claims` must not import services, views, serializers or the runtime worker. `timezone` and `DECISION_CLAIM_LEASE` are already owned by `decision_claims`, so no new runtime dependency is needed.

## Behavior and compatibility contract

This is a structural move only. Keep the original helper body and these observable semantics exactly:

- `now` defaults through the existing `timezone.now()` expression.
- `claim_age_seconds` remains `None` without a claim timestamp and otherwise stays clamped at zero before integer truncation.
- `claim_is_stale` is true only for a claimed decision whose timestamp is absent or whose elapsed time is strictly greater than the existing lease; equality remains fresh.
- `serialize_run` retains its current fields, iteration, ordering and response shape. Do not add database queries, mutate decisions, change lease duration or alter retry/reclaim eligibility.
- `world.services._decision_claim_state` and `world.services.DECISION_CLAIM_LEASE` stay importable. Do not change existing `world.decision_claims` function signatures or claim lock/transaction behavior.

Relevant durable contracts are indexed in [ADR index](../../docs/decisions/README.md), especially [ADR-0003](../../docs/decisions/0003-record-runs-for-replay-and-intervention.md), [ADR-0038](../../docs/decisions/0038-idempotent-boundary-provider-work.md), [ADR-0053](../../docs/decisions/0053-run-owned-simpy-runtime.md), and [ADR-0057](../../docs/decisions/0057-durable-provider-submission-history-and-ambiguous-recovery.md). Preserve the current lease and Run ownership behavior; no ADR or feature-map change is needed for a pure code-ownership move.

## Existing behavior validation

Do not add a change-detector or layout-only test. Run the existing behavior test through the owner-isolated Django helper:

- `world.test_api.HotelRunApiTests.test_run_detail_explains_fresh_and_expired_decision_claims`

That test asserts the API's projected timestamps, elapsed ages, stale/fresh distinction and unclaimed behavior. It also imports the lease constant through `world.services`, so the compatibility binding is exercised. Use this existing behavior coverage rather than duplicating it in a unit test.

## Implementation, review and handoff

1. Obtain fresh exact-plan review on this exact-base JIT/source map before editing source.
2. Move the unchanged helper body to `world.decision_claims.py`; import it back into `world.services` next to the existing claim bindings.
3. Run the focused API test above, an import identity check, and `git diff --check`. Verify `serialize_run` output keys and lease comparison are unchanged.
4. Obtain fresh read-only exact-diff review on the final exact head; fix findings and repeat relevant validation/review.
5. Hand the reviewed commit to the manager for cherry-pick onto `codex/repo-decomposition-integration`. Do not edit the shared integration branch or create a PR to main.

Acceptance requires the unchanged behavior test to pass; both service compatibility bindings to remain available; no new query/write, schema/API/provider/Run/event/replay change; the `world.decision_claims` module to have no service dependency; and fresh plan and exact-diff reviews to pass.

## Exclusions and rollback

No behavior change, test addition, schema/migration, API/OpenAPI, provider/model/Run operation, Runtime, decision-resolution, serializer or `world.services` patch-target change is included. Rollback restores the seven-line helper to `world.services` and removes only its imported binding from `decision_claims`. No persisted data changes are involved.
