# Notice distribution choice application JIT

Status: owner-slice exact-plan and exact-diff review PASS on candidate `e14f99176820e5c3c4dd76f3e83f995ba0a01057` against exact main `24f22bd1ce7190bb258e6068c2951d96e681beec`. The manager has integrated this with a separate notice pending-request validation slice in the local PR #363 candidate; combined exact review and hosted checks remain pending.
Exact current main source base: `24f22bd1ce7190bb258e6068c2951d96e681beec` (PR #362 merge; the intervening `advance_run` runtime reconciliation and kitchen projection changes do not touch the selected notice-choice branch).

## Objective and boundary

Move the existing `NoticeDistributionOption` validation and decision-payload construction branch from `world.services._apply_boundary` into the existing `world.notices.distributions` owner. The selected operation validates the exact source report and its manager-owned Evidence, validates each configured board and every selected claim against that same evidence, and adds the existing `notice_distribution` value to `option_payload`.

The service coordinator keeps the typed option dispatch and invokes the domain operation at the same point in the ordered decision loop. `world.services` continues to own the Run/Boundary lock, stale revision and fence checks, answer application, generic `DECISION_APPLIED` event and sequence, decision status/history/receipt, retry/refreeze, and transaction. The operation does not create notice posts. The later `advance_run` provider-preparation and persistence flow remains in `world.notices.distributions` and retains its current call-time `world.services.generate_notice_distribution` lookup.

## Source-grounded contract to preserve

At the exact base, the branch:

1. Selects the source `HEAD_CHEF_REPORTED_FOOD_STOCKOUT` event by the option's exact sequence under `select_for_update`.
2. Loads report Evidence only for the decision owner, exact source event, world subject `restaurant`, and predicate `restaurant_meal_service_report`.
3. Requires the chooser to be staff with the Hotel Manager job, an actor and named recipient of that exact source report, and requires the Evidence value to equal the report's claims.
4. Rejects unconfigured board IDs and claim bundles whose claims are not all present as literal `True` in the exact source Evidence.
5. Writes the current payload shape and insertion order: source report sequence, selected mode, then ordered board assignments with board ID, claim-bundle ID and the registry-derived ordered claim IDs. It does not increment the event sequence or create a modeled posting activity.
6. Preserves `DecisionError` codes/messages: `stale_notice_distribution`, `invalid_notice_board`, and `unsupported_notice_claim`.

Use the existing `world.notices.distributions` package; do not add a generic choice framework, change the option schema or contract version, alter claim policy, change the two-boundary decision/publication lifecycle, add event/evidence, or change audience/visibility semantics. Preserve the service import and patch surfaces used by the real caller tests, including the later `world.services.generate_notice_distribution` patch point.

## Behavior evidence and validation

`world.test_notice_distribution.ManagerNoticeDistributionTests.test_manager_distribution_persists_exact_board_set_and_private_text` reaches the real `_apply_boundary` choice branch and then the existing `advance_run` publication path. The class also covers maximum packet configurations, partial-existing-post rejection, and publication when advance has no future work. Keep this behavior suite unchanged unless exact source review reveals a demonstrated gap; this extraction does not introduce a new assertion and requires no mutation proof.

The original exact-plan PASS at 13e preceded source edits. After rebasing to current main 24f, source audit confirmed the merged runtime changes are disjoint from this branch and call path. The implementation was revalidated on 24f with the relevant `ManagerNoticeDistributionTests` class, Django checks, migration drift, compileall and diff validation. The slice makes no model, schema or migration change. Compare source callsites, patch targets, event ordering and transaction behavior before and after the move. Obtain fresh exact-plan and exact-diff review for this current-main candidate before handoff; the implementation already proceeded under the prior exact-plan PASS.

## Scope exclusions and handoff

Do not change notice generation, wording or validation, packet construction/versioning, Qwen/provider calls, physical exposure/observation, notice reads, activity creation, Run event persistence, API projections or feature-map behavior dispositions. No live Run, API server, provider/model request, or study execution is in scope.

This is a Session 2 owner commit for the manager-owned rolling decomposition PR. Do not create a per-batch PR or edit the manager integration branch. After exact review and local validation, hand the commit and evidence to the manager; refresh to the resulting integrated head before selecting another operation.
