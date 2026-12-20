# Activity-experience evidence writer extraction JIT

Status: implementation is committed on this branch and refreshed to exact shared integration head `d4d40a30b579b300255cd37091348832f2bce836`. The reviewed implementation diff was authored at baf; the baf..d4 integration delta is limited to scenario bootstrap and planning files and does not touch the service/module/test hunk. Existing `PersonalActivityExperienceTests` passed 8/8 with clean Django checks on exact base d4. Fresh exact-diff review after this base refresh is pending. `py_compile`, `git diff --check`, and Ruff on the new module passed. Full-file Ruff reports 19 findings already present on the source base, with none in the changed lines. Owner branch: `codex/world-services-activity-experiences-20261220`.

## Bounded responsibility

Move the activity-experience outcome mapping and `_record_activity_experiences` implementation from `world/services.py` into a dependency-neutral `world/activity_experiences.py` module. This is a history writer used by both decision-boundary interruption and Run advancement, so it belongs beside the domain evidence contract rather than under the runtime-only package.

Keep the current service-visible names as compatibility exports. Preserve `_record_activity_experiences(*, run, events, activities_by_id, people_by_id)` as a `world.services` wrapper that resolves the current `Evidence` model and `ACTIVITY_EXPERIENCE_OUTCOME_BY_EVENT` mapping at call time and passes them explicitly to the module function. Keep both current callers resolving `_record_activity_experiences` through `world.services`. The new module must not import `world.services` or open its own transaction.

## Exact source and call map

At base `baf389d2d9527bc52a4fa6d3c2a8b7e47b4e7fe1`:

- `world/services.py:677-683` defines `ACTIVITY_EXPERIENCE_OUTCOME_BY_EVENT`.
- `world/services.py:686-759` implements the writer. It validates that each terminal event points to a loaded activity and same-Run owner who is named in the event actors; derives the experienced activity code and target; writes reason and seat-wait duration/window details only when supported; deduplicates identical event-owner-subject-predicate facts within the batch; rejects conflicting duplicates or persisted facts; and bulk-creates only missing evidence.
- `world/services.py:781-794` persists a decision interruption event and immediately writes its owner's experience before returning to boundary application. `_interrupt_for_decision` is used from `_apply_boundary` branches inside the existing `run_unit_of_work` transaction, so the event, activity update, evidence and eventual boundary outcome remain atomic.
- `world/services.py:6839-6849` selects only current-boundary terminal activity events ordered by sequence and calls the writer after event/room-visit persistence. This is before task causal-link assignment, task bulk update, demand regeneration and the subsequent `freeze_decisions`; resulting evidence is therefore available to the next decision packet.
- The advance activity map is loaded by `world/runtime/advance_persistence.py:72-77` with `target`, `staff_task` and `reception_inquiry` selected. Preserve this query and all caller-owned loading. The direct interruption path keeps its existing query.
- `world/test_services.py:3366-3647` contains `PersonalActivityExperienceTests`. Existing cases cover owner-only completion, duplicate replay idempotence and conflict rejection, failed outcomes, no experience for mere travel arrival, private interruption-reason exclusion, room-knock interruption before the response decision, staff-task outcome identity, and transaction rollback/retry after `Evidence.objects.bulk_create` fails. The rollback test patches `world.services.Evidence.objects.bulk_create`, so the service wrapper must pass the current model class to the extracted writer at invocation time.

## Preservation contract

Keep event-to-outcome mapping and values exactly. Preserve event-scoped identity `(event, owner, subject_kind, subject_code, predicate)`, source event/time, owner-only visibility, optional reason code, seat-wait duration and service-window semantics, within-batch duplicate handling, and conflict error behavior. Do not create experiences for non-terminal transitions, bystanders, or room-visit arrival events. Keep database uniqueness as the final idempotency guard; do not update an existing fact to “correct” it.

The writer remains inside each existing caller's transaction. Do not move `_apply_boundary`, `advance_run`, event creation/query ordering, activity/owner loading, revision updates, decision freezing, task work, or room-visit history. No model/migration/API changes, provider or Run work, or new behavior policy is in scope.

## Module interface and compatibility

`world.activity_experiences` owns the mapping and a named `record_activity_experiences` writer. The writer accepts `run`, ordered `events`, `activities_by_id`, `people_by_id`, and explicit `evidence_model` / `outcome_by_event` collaborators. It must not import `world.services`; imports should remain limited to stable codex and knowledge vocabulary. `world.services` re-exports the mapping and keeps the current private helper signature as a thin call-time adapter passing `Evidence` and the current mapping. This retains import compatibility and the current `world.services.Evidence` patch point without a service locator.

## Validation and review

No new test is planned: the existing producer-path and failure-first coverage above exercises both call paths and the durable contract. Run `world.test_services.PersonalActivityExperienceTests` after implementation, then applicable focused service coverage and ordinary repository validation; do not add import-shape tests. Exact-diff review must verify that only the writer/mapping move, additive module import, compatibility wrapper and their documentation changed. Review the final source against ADR-0022, ADR-0027 and ADR-0048; this refactor does not change their contracts and needs no new ADR unless implementation evidence reveals a semantic mismatch.

If extraction requires moving transaction ownership, changing event/query order, changing relation loading, weakening the `world.services.Evidence` patch path, or consolidating activity experiences with room-visit or boundary-history semantics, stop and refresh this JIT before source edits.
