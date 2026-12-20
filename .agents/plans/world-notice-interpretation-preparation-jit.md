# Notice interpretation preparation extraction JIT

Status: the implementation is carried as the first source batch in rolling PR #358. Exact source base `7e30c03e1e3d757a15df103131e4acf73b0486d8` is the PR #357 merge of tree `58fae021f1dfe2035a67f2e17b4d3d6116344477`; the owner implementation commit is `eb2ccabda504988edec874eea28605d0afc1897b`. The owner exact-plan/source reviews passed on that identical source tree, and the combined notice/provider/lifecycle suite passed 41/41. Manager review and PR #358 hosted checks apply to this exact successor batch.

## Bounded scope

Move only `world.services._prepare_completed_notice_interpretations` into `world/notices/interpretations.py`. Retain the existing service function signature as a compatibility wrapper and resolve `interpret_notice`, `NoticeGenerationError`, `ProviderSubmission.Task.NOTICE_INTERPRETATION`, and `bind_provider_attempt_recorder` at wrapper invocation so existing test patches continue to intercept the provider path. Keep the `prepare_notice_interpretations` callback in `world/runtime/advance.py` and its wiring in `advance_run` unchanged. Keep provider-work claim, owner-fence revalidation, provider-attempt recording, result persistence, recovery and boundary commit ownership in their current owners.

The extracted preparation may keep the current scoped ORM reads and mutate only the detached engine result. It must not open a transaction, own a Run/Boundary lock or fence, write durable events/Evidence/posts, alter revision, change the order of provider work, or import `world.services`. Preserve the existing single-world Django feature-package direction and keep service compatibility during migration.

## Source and behavior contract

At owner HEAD `58fae021`, `_prepare_completed_notice_interpretations` is at `world/services.py:4041`; `advance_run` passes it as `prepare_notice_interpretations` at `world/services.py:4313` to `world/runtime/advance.py:prepare_advance_boundary`. It processes completed activity events in order, selects only completed guest reception reads with an applied `NoticeReadOption`, and uses the option's persisted event sequence to retrieve the board state from the start of this advance. Public typed reception posts and legacy posted-notice events remain supported. Missing notice source attaches `notice_source_missing` to the engine event and does not call the provider.

For a found notice, the reader context is derived from the selected decision packet's breakfast meaning and owner-scoped activity-outcome Evidence. Before provider submission it invokes the optional current-owner fence callback, then binds the provider attempt to `NOTICE_INTERPRETATION` and calls the current `interpret_notice` provider function. Ambiguous provider errors are re-raised to the runtime recovery owner; known terminal errors attach a failure payload while preserving the completed read. Success attaches the provider result. The detached `notice_read_result` is later persisted by the existing ordered advance event materializer and used by typed notice-observation/Evidence recording. Generation preparation runs before interpretation; result persistence follows both.

## Preserve compatibility and evidence

Keep the wrapper callable from current service code and preserve its module-global patch points. Existing behavior evidence includes `NoticeInterpretationProjectionTests`, especially the overlapping advance/reuse, same-boundary old-board-state, known-failure, and ambiguous-stop cases in `world/test_api.py`; end-to-end event and Evidence behavior is exercised through `advance_run`. Retain test imports of the compatibility wrapper. Do not add a test that only checks which module is called; add behavior coverage only if the fresh review finds a real contract gap.

## Validation and review

Fresh exact-plan review against owner base `58fae021` passed with no findings. The extraction moves only the named helper into `world/notices/interpretations.py` and retains the service wrapper. `NoticeInterpretationProjectionTests` passes 5/5, including same-boundary old-board selection and completed provider-work replay; known terminal and ambiguous error behavior cases pass 2/2. Compile validation and `git diff --check` pass. Fresh exact-source review confirms the wrapper and call-time patch points, selected notice sequence, typed/legacy post behavior, owner context, provider fence/task attribution, ambiguous propagation, result attachment order, and unchanged runtime recovery/durable event/Evidence ownership. The combined notice/provider/lifecycle suite passed 41/41; changed-plan link validation passed before handoff.

The manager carries the reviewed owner commit into rolling PR #358. If current-source review shows that moving this helper requires changing provider claim/recovery, durable event/Evidence ordering, or decision semantics, keep this slice plan-only and report the concrete coupling.
