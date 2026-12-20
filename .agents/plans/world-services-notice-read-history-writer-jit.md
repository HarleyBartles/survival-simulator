# Guest notice-read history writer extraction JIT

Status: active implementation candidate refreshed to exact base 6e09ec4dee51e38591afb8b26733b178cddff4c9. PR #356 advanced from 8b9 with the staff-category offer-choice extraction in a disjoint _apply_boundary hunk; the guest notice-read code is unchanged except for line movement. Fresh exact-base read-only review passed on owner HEAD ddedf68fccb0bfea76422c05739f21ce3a5afa27 plus this docs refresh. The 23 focused notice-read/distribution behavior tests passed on the exact 6e09 source with clean Django system checks; py_compile and git diff --check pass.

## Outcome

Move the complete persistence step for a completed guest notice-reading activity into world/notice_observations.py. This step writes the causal NoticeEventName.READ event, records the explicit guest-read observation against the matching public reception post, and writes owner-scoped interpretation Evidence when a successful interpretation exists. Preserve the current service loop and callback ordering through a thin compatibility wrapper that resolves model and observation collaborators from world.services at call time.

This is a structural change only. Keep provider interpretation and its durable provider-attempt path in their current owners, and leave the enclosing advance_run transaction/UoW, locks, revision/fence checks, event sequencing owner, activity completion, and response unchanged.

## Exact source and ordering at base 6e09ec4dee51e38591afb8b26733b178cddff4c9

In world/services.py, advance_run iterates result["events"] and selects items carrying notice_read_result (around lines 5865-5870 at the service callsite). For each:

1. Find the persisted activity completion event with sequence at or after boundary_first_event_sequence, matching the activity id. Missing completion raises the existing ValueError and must continue to abort/roll back the enclosing advance.
2. Resolve the reader and the source notice event by their existing persisted identities.
3. Append the NoticeEventName.READ event at the current maximum sequence plus one, at the result's simulation time, with the reader, reception location, completion event and its causal decision. Keep the payload limited to board id, reader code, source notice sequence, and activity id; never put notice text or model interpretation in the event.
4. Resolve the matching public reception NoticeBoardPost. When present, call the existing _record_notice_observation service wrapper using explicit_guest_read and the activity semantic key. That helper may append its own later-sequence observation event and owner-scoped Evidence.
5. If interpretation is present, append exactly one owner-scoped NOTICE_INTERPRETATION Evidence row linked to the read event, with the current subject code, text plus interpretation payload, observed kind/source and simulation timestamps. A failed/missing interpretation still records the read event/observation but creates no interpretation Evidence.

Keep the surrounding event loop position unchanged: completed engine events and persisted state precede this writer; it runs before notice-post materialization and before later boundary effects. Do not move the completion lookup, reorder the observation and interpretation writes, change the source post selection, or add a new event or Evidence contract.

## Proposed module boundary

Add record_guest_notice_read_history(...) to world/notice_observations.py. It accepts the current Run, result item, read result, lower completion-sequence bound, reader and location mappings, plus explicit model classes and the existing observation callback. It owns only the reads/writes above and returns the appended read event (or raises the same missing-completion error).

Keep a private _record_guest_notice_read_history(...) wrapper in world.services at the current callsite. The wrapper supplies WorldEvent, NoticeBoardPost, Evidence, and _record_notice_observation from the live service module so existing model-manager patches and service-level callback patches remain effective. Keep all names and signatures already consumed by callers unchanged; the new helper has no import of world.services.

## Behavioral contracts and existing coverage

The behavior already has direct tests, so do not add a tautological test or a code-shape assertion:

- world.test_notice_distribution.ManagerNoticeDistributionTests.test_typed_guest_read_persists_owner_observation_without_generic_event_text asserts read-source sequence, omission of raw/model text from the event, owner-scoped observation and interpreted projection.
- world.test_api notice-reading tests cover successful materialization and typed projection, exactly one interpretation row, causal link to the activity completion, provider-work claim/restart reuse, empty-board absence, same-boundary source-post choice, real-engine completion, failed interpretation without guessed knowledge, and ambiguous-provider recovery. Relevant tests include test_guest_reads_board_and_learns_only_interpreted_posted_wording, test_overlapping_advance_reuses_claimed_notice_interpretation, test_completed_provider_work_is_reused_after_restart_before_apply, test_empty_board_has_no_read_option_or_read_event, test_read_at_same_boundary_as_post_sees_pre_boundary_state, test_reception_notice_read_activity_completes_in_the_real_engine, and failed/ambiguous interpretation cases.
- Focused validation is these existing behavior tests plus the full notice-observation/distribution test module. If a test failure exposes a real contract gap, add only a behavior test that would fail when the relevant persistence/causal/privacy behavior is removed.

## Review and checks

Before source edits, obtain a fresh read-only exact-plan review on this base. After implementation, obtain a fresh exact-diff review. Run focused notice-reading/observation tests, the applicable module tests, py_compile, and git diff --check. Do not run provider calls or a live Run; tests use existing fixtures and stubs. No migrations, API contract, ADR, simulation invariant, or feature-map disposition changes are expected. Revisit ADR-0003 and ADR-0019/0020/0027/0048 only if the implementation changes persistence or knowledge semantics (which this JIT forbids).
