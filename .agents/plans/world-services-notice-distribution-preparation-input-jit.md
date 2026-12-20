# Manager notice-distribution preparation input JIT

Status: exact-plan review PASS on exact main `24f22bd1ce7190bb258e6068c2951d96e681beec`.
Exact main base: `24f22bd1ce7190bb258e6068c2951d96e681beec` (PR #362 merge).

## Objective and boundary

Move the read-only `_pending_notice_distribution_requests(run)` operation from `world.services` into the existing `world.notices.distributions` owner. This operation selects already-applied manager decisions for notice distribution, checks whether their exact frozen choices already have a complete compatible post set, verifies the saved applied-event payload and source-report Evidence when no posts exist, and returns the validated requests for existing provider preparation.

Keep `_pending_notice_distribution_requests(run)` as a `world.services` compatibility wrapper. Preserve the call-time lookup from `_prepare_manager_notice_distributions` and `_advance_has_notice_provider_work`, the returned `(request, selected, source)` tuple shape and order, and all collaborators that tests or callers patch through `world.services`. Do not move `_current_typed_notice_posts`, `_prepare_manager_notice_distributions`, `_prepare_completed_notice_generation`, or the Run/advance caller in this slice.

## Exact behavior to preserve

At this base, the helper:

1. Selects only `DecisionRequest` rows in the Run whose status is `APPLIED`, preloading person and boundary and ordering by boundary sequence then request id.
2. Parses each saved packet, resolves the saved option id, and considers only non-`NONE` `NoticeDistributionOption` choices.
3. For existing posts, requires the complete configured board set and exact source sequence, mode, bundle id and ordered claim ids; otherwise it raises `notice_post_conflict`. A compatible complete set is idempotently skipped.
4. With no existing posts, requires the causal `DECISION_APPLIED` event's `notice_distribution` payload to equal the frozen option's exact payload and the recipient to be the Hotel Manager; otherwise it raises `notice_distribution_conflict`.
5. Requires the exact source chef-report event, the manager as one of its actors, and owner-scoped `restaurant_meal_service_report` Evidence whose value equals the source claims; otherwise it raises `notice_source_evidence_missing`.
6. Returns `(request, selected, source)` tuples in the source query order. The downstream `world.notices.generation.prepare_manager_notice_distributions` continues to own request-to-generation preparation, while persistence, event sequence and causal writes remain in the existing caller transaction.

Preserve query ordering, source identity, privacy and all error codes/messages. Do not add row locks, a transaction, provider work, events, Evidence, new retries or writes to this read/validation operation. Do not change accepted option/payload semantics, board/claim rules, the later publication lifecycle or provider-attempt handling.

## Source and behavior evidence

`_pending_notice_distribution_requests` has two service call paths: `_prepare_manager_notice_distributions` calls it to build distributions, and `_advance_has_notice_provider_work` supplies it to the advance coordinator. Keep those service wrappers and injections so transaction, provider eligibility, durable submission ledger and service patch ownership remain unchanged.

`world.notices.distributions` owns durable manager distribution-post persistence; it is also the domain owner for validating persisted distribution requests, complete post sets and exact source Evidence. Its model and typed-option imports support this read-side operation. `world.notices.generation.prepare_manager_notice_distributions` remains the downstream provider-preparation owner; do not move or duplicate it. Avoid importing `world.services` from the distributions package; pass the existing `DecisionError` class and any service-global collaborators needed to preserve lookup behavior.

`world.test_notice_distribution.ManagerNoticeDistributionTests` provides relevant adjacent coverage: the 64-configuration case covers packet round-tripping, `test_manager_distribution_persists_exact_board_set_and_private_text` exercises normal choice and publication, the partial-post case calls the persistence owner directly, and the no-future-work case covers terminal publication. It does not cover the compatible-existing-post early skip in `_pending_notice_distribution_requests`. Add `test_existing_complete_manager_distribution_is_not_pending_provider_work`: create and publish a complete two-board distribution through `_choose_and_publish`, then assert `_advance_has_notice_provider_work(run, {"events": []})` is false. Prove it fails if the existing complete-post validation/skip is removed, then restore and rerun. This verifies the real service gate without invoking a provider or relying on internal module placement.

ADR-0046 keeps notice opportunities distinct from personal Evidence. ADR-0050 keeps generic physical-exposure candidates distinct from notice-specific opportunities and observations. ADR-0038/0057 preserve the durable provider retry and ambiguous-submission rules. This extraction must not conflate candidate, observation, request preparation, provider attempt or persisted post state.

## Review and validation

Obtain fresh exact-plan review before source or test edits. Add the missing complete-existing-post gate behavior test and prove it fails when the compatible-existing-post skip is removed, then restore. Move only the request-selection/validation body and add its service compatibility wrapper. Run the full `ManagerNoticeDistributionTests` class, Django checks, migration drift, compileall and diff validation on the exact candidate. No model, migration, schema, API or provider/model behavior change is expected. Obtain fresh exact-diff review before handing the commit to the manager for the rolling accumulation PR.

The manager currently has a separate PR #363 candidate with the adjacent notice-choice extraction. This plan is based on exact main, and its service range (`_pending_notice_distribution_requests`) is distinct from the choice branch in `_apply_boundary`. Before implementation and before handoff, inspect the then-current accumulation head and any intervening source edits; rebase and re-review the exact diff if necessary. Do not edit the manager's integration checkout or create a per-batch PR.
