# `world.services` person-history payload extraction JIT

Status: source-mapped, implementation not yet cleared. Audited against exact `main@d0a2339bb1b21d5be3868d04bb1dabd31421c7c0`, including merged PR #315's repository source decomposition plan. This is a refactor only: no API, schema, behavior, error, or transaction contract change. The proposed implementation is held until Session 3's active RunRuntime changes to `world/services.py` are integrated or the manager explicitly confirms the exact non-overlapping symbols and import edit boundary. Refresh this JIT against then-current main before source edits.

## Assignment and bounded slice

Take one cohesive first-wave read-projection slice from the [repository source decomposition plan](repository-source-decomposition-plan.md): move the three pure person-history row-to-payload helpers and their private event-kind classification constant out of `world/services.py` into `world/person_history_payloads.py` (or the equivalent narrowly named module selected at implementation refresh). Keep `world.services` as the compatibility facade and preserve every existing symbol name there. Do not move query/orchestration code, endpoint logic, the full person/run serializers, or unrelated room-visit/staff-task payload functions. Do not split to reduce line count alone.

The slice is limited to:

- `_person_decision_history_payload(item, *, include_id=False)`;
- `_person_activity_history_payload(item, *, include_id=False)`;
- `_person_event_history_payload(event, *, include_payload=True)`;
- `STAFF_TASK_OFFER_EVENT_NAMES`, currently consumed only by the event history payload helper.

No database query, write, transaction, lock, provider call, simulation mutation, or new dependency belongs in this module. Its only vocabulary dependencies should be the event enums currently used by the helper. Keep ORM access, ordering, pagination, coverage checks, authorization, API errors, and response assembly at their current call sites.

## Source and caller map

At the audited base, `world/services.py` has 9,310 lines. The three functions are adjacent in its read-projection tail, currently around lines 9093-9138, and each maps one already-loaded decision/activity/event row to a dictionary without querying or mutating state. The event projection deliberately omits `payload` when `include_payload=False`, marks staff-task-offer events from `STAFF_TASK_OFFER_EVENT_NAMES`, and marks pressure-deferral event types from the codex enum. Preserve these field-presence and classification rules exactly.

`serialize_person` in `world.services` calls the three helpers for unbounded history and bounded previews. `world/history_views.py` imports these names from `world.services` and reuses them in the paginated decision, activity, and event history responses. This makes the helper group a read-payload concern shared by two existing consumers; the extraction must not move query policy or pagination from either consumer.

The code review scanned `world` for all helper names, direct imports, string-based `patch("world.services.*")` targets, and references to `STAFF_TASK_OFFER_EVENT_NAMES`. No tests patch these three helper names. The stable `world.services` names are still imported by `history_views`, so preserve the module attributes and existing history-view imports. Do not change those test/production lookup sites as cleanup.

Existing behavior coverage to retain and run after the future extraction:

- `world.test_history_api.RunEventHistoryApiTests`, including event projection equivalence with Run detail, payload redaction, cursor ordering/scope, and query pagination;
- `world.test_api` person/run projection cases covering person detail, private history, room visits, reception and staff task/offer projections;
- the full Django suite with `--parallel 4` before the implementation PR.

Do not add tests that only assert the new module or exact source shape. Add a behavior test only if the refreshed audit reveals a real response contract gap; if so, identify the uncovered observable field/error and demonstrate a relevant failing mutation before restoration, following repository policy.

## Session 3 overlap and safe boundary

At the audit checkpoint, Session 3's active branch `codex/stage7-runruntime` is based on `d581b6a3189044ed4da99fa77a459c5ba1fc544` at owner HEAD `82b1da63657bd68fd132a3ca2a4eb668771b8033`. Its `world/services.py` diff changes runtime lifecycle and write orchestration, including `continue_run`, `create_room_visit_request`, decision freezing/claiming/resolution, `_apply_boundary`, provider-work claim/persist/revalidation and `advance_run`; it adds owner/fencing parameters and runtime-command completion. The current branch also changes the import block. The proposed person-history helper bodies are not in those diff hunks, but the production file and import section are shared. Therefore this JIT does not authorize editing either the helper definitions/constants or the import surface while Session 3 is active. At implementation time, re-read Session 3's latest card and exact diff, then obtain manager confirmation of the non-overlapping symbols/import location or wait until that branch is integrated.

Preserve the Run/Boundary lock acquisition, transaction boundaries and runtime owner/fencing checks from the RunRuntime path. This extraction is not allowed to move or wrap a caller that owns a transaction or revision check. It must leave the sequential engine/worker ownership boundary from ADR-0001 and the detached snapshot/projection requirements from ADR-0013 intact. It does not change ADR-0018 codex identifiers or ADR-0049 registered decision-phase composition.

## Implementation acceptance

- The new module owns only the four listed read-payload symbols; payload values, key presence/absence, enum classification, and optional IDs remain identical.
- `world.services` still exports all four original names. `serialize_person` and existing `world.history_views` consumers continue to resolve them through the same `world.services` compatibility surface.
- No ORM/database access, writes, transaction/lock changes, provider/model activity, Run behavior, route, status/error, API schema, migration, or dependency changes.
- Existing History API and person/run projection tests pass, including boundary cases and redaction; full Django `--parallel 4` passes on the implementation head.
- Diff review confirms Session 3's runtime-owner and revision-fencing logic is not changed. The implementation JIT is refreshed to the exact post-integration base before edits, and an independent reviewer approves the exact final source diff before a draft PR.

## References

- [Repository source decomposition plan](repository-source-decomposition-plan.md), especially Priority 1's first-wave service boundaries and patch-target compatibility.
- [ADR index](../../docs/decisions/README.md), [ADR-0001](../../docs/decisions/0001-use-a-django-react-and-mysql-stack.md), [ADR-0013](../../docs/decisions/0013-use-exclusively-owned-run-state.md), [ADR-0018](../../docs/decisions/0018-typed-codex-catalog.md), and [ADR-0049](../../docs/decisions/0049-composable-intention-and-action-decisions.md).
- Session 3 operational state is recorded in `roadmap-coordination/sessions/session-3.md` outside the repository. Before source edits, inspect that live card and worktree; do not rely on this historical checkpoint.
