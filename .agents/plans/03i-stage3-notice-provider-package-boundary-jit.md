# Stage 3 Notice Provider and Language Domain Boundary Implementation Plan

> For agentic workers: use the repository worker-session-goal workflow. This plan is capability-sized and uses one sequential source/test boundary.

**Goal:** Make notice wording generation, provider transport, and reader interpretation canonical under world.notices while preserving current callers, provider-attempt behavior, Run ordering, and public compatibility imports.

**Architecture:** Move the notice-only provider and language implementation from world.communication.py to world/notices/communication.py. Keep world.communication as a compatibility facade that re-exports the current supported names, including the private _generate_with_fallback import still used by provider-attempt tests. Keep world.services as the application injection and patch surface; it continues to prepare detached advance results and passes the current generation and interpretation callables into package-owned operations.

**Tech Stack:** Python, Django test runner, httpx.MockTransport.

**Spec:** [Live personal history and perception](../../docs/v2/live-personal-history-and-perception.md); accepted notice/provider/runtime contracts [ADR-0038](../../docs/decisions/0038-idempotent-boundary-provider-work.md), [ADR-0046](../../docs/decisions/0046-owner-scoped-board-candidate-opportunities.md), [ADR-0050](../../docs/decisions/0050-physical-exposure-candidates.md), [ADR-0057](../../docs/decisions/0057-durable-provider-submission-history-and-ambiguous-recovery.md), and [ADR-0058](../../docs/decisions/0058-domain-owned-operations-in-run-simpy-runtime.md).

**Execution Strategy:** manual, because the module move, root facade, test move, and service wiring compatibility form one sequential boundary.

## Exact current-main audit

Audit base: main@90ad5205f67f6ee67aefef930781f0c47a9f3c5b. The isolated owner branch and worktree are based on that exact commit.

- world/notices/ already owns observations, distributions, exposure_candidates, generation, interpretations, read_choices, and work_detection. The provider and wording implementation remains in the notice-only root module world/communication.py (568 lines).
- world/communication.py defines notice prompt and composition validation, local and hosted provider attempts, attempt-history recording, public result and error types, bounded generation/distribution composition, and reader interpretation. It contains no general communication behavior.
- world/notices/generation.py and world/notices/interpretations.py are package-owned detached-result operations. They accept injected provider functions and do not need new provider behavior.
- world/services.py imports NoticeGenerationError, generate_notice, generate_notice_distribution, and interpret_notice, binds them into existing package operations, and exposes test patch points such as world.services.generate_notice and world.services.interpret_notice. This remains the service composition and compatibility boundary.
- world/runtime/advance.py supplies the notice preparation callbacks, records provider attempts, persists the detached provider-enriched result, then proceeds to the existing apply/persistence ordering. This plan must not edit or reorder that flow.
- world/test_communication.py contains 20 notice-only provider/composition/interpretation tests using httpx.MockTransport. world/test_provider_attempt_history.py imports world.communication._generate_with_fallback and covers the generic durable provider-attempt protocol. world/runs/tests/test_run_notice_api.py exercises the routed Run and notice lifecycle with world.services patch targets and imports public notice result types from world.communication. Keep those Run and generic provider-history tests at their current paths.
- world/notices/tests/test_distribution_and_observations.py currently imports two notice result types from world.communication. Change those package-owned tests to use the canonical package module.
- There are no notice-specific views or URL patterns. Notice effects are represented through Run APIs, advance preparation, and persisted Run history. Do not create a notice HTTP endpoint or move Run API ownership.
- Repository production and test imports of world.communication are limited to the service facade, package test type imports, the generic provider-attempt test, Run notice integration tests, and world/test_communication.py. Recheck this inventory before editing.

## Preserved contracts and exclusions

- Preserve prompt validation, audience and claim constraints, local/hosted fallback ordering, provider attempt and ambiguity accounting, error/result fields, output bounds, and every current return value.
- Provider calls remain outside the Run SQL transaction. Do not change provider retry/ambiguity policy or attempt-history record contents.
- Preserve source-linked interpretation inputs: only text actually read and reader-owned known context are passed to interpretation. Do not merge passive observation, explicit read, interpretation, or belief semantics.
- Preserve audience and owner privacy. Do not add candidates to Evidence or packets, infer observation from physical possibility, or create new knowledge or wakeups.
- Keep world.services, world/runtime/advance.py, world/runs/** production files, world/people/**, world/knowledge/**, and all decision/domain behavior unchanged. Keep existing route paths and API/schema payloads unchanged.
- Do not call providers or models for this work. Unit tests must continue to use a mocked HTTP transport; database-backed tests may exercise only their normal synthetic fixtures.

## Plan custody classification

The full notice-related plan inventory on this base is:

- .agents/plans/03h-stage3-notice-uptake-descriptive-study-jit.md: retain. It describes a future five-seed descriptive study, explicitly requires a separate execution goal and exact-current-main preflight, and authorizes no Run or provider/model operation. This package relocation completes none of its study scope.
- .agents/plans/07e3-stage7-notice-interpretation-safe-projections.md: retain. Its future response projection is unimplemented and has its own exact-base and Stage 7 sequencing gate.
- .agents/plans/07e4-stage7-notice-generation-safe-projections.md: retain. Its future response projection is unimplemented, separately gated, and sequenced after 07e3. Do not infer completion from moving provider implementation into the notice domain package.
- .agents/plans/notice-physical-observation-domain-jit.md: absent from this base and has no inbound links. PR #377 retired its completed package/test scope; ADR-0046 and ADR-0050 preserve the durable candidate boundaries. Do not restore the retired artifact. Candidate-backed packet semantics remain deferred.
- The manager-owned repository source decomposition parent/map is outside this owner plan and must not be edited here.

No current notice plan has full-scope completion in this successor slice, so no plan is retired or rewritten. This source move changes no durable product behavior and needs no new ADR. ADR-0038, ADR-0057, and ADR-0058 constrain provider invocation, ambiguity, transaction, and Run ownership; ADR-0046 and ADR-0050 keep physical candidates distinct from observation and belief.

## Implementation tasks

1. After fresh exact-plan review, move world/communication.py to world/notices/communication.py without changing provider or wording behavior.
2. Replace world/communication.py with a compatibility facade preserving all current repository-imported public names plus _generate_with_fallback. Keep object identity by re-exporting the canonical definitions, not wrappers.
3. Move world/test_communication.py to world/notices/tests/test_communication.py and update only its imports to use the canonical package module. Update world/notices/tests/test_distribution_and_observations.py to import notice result types from world.notices.communication. Keep world/test_provider_attempt_history.py and world/runs/tests/test_run_notice_api.py on world.communication so they exercise compatibility imports and existing test patch points.
4. Run targeted and combined notice/provider/Run API tests, prove the moved validation test is behavior-sensitive under one temporary targeted mutation, restore source, rerun the affected tests, run Django system checks and Ruff, and verify no stale direct package imports remain.
5. Obtain fresh exact-diff review. Fix any finding, rerun affected checks, and receive review on the corrected final commit. Deliver the commit and exact evidence through the normal owner PR lane unless the manager assigns a rolling accumulation target.

## Acceptance

- Canonical package module contains the unchanged implementation body and is imported by package-owned tests.
- Existing world.communication imports used by world.services, world.test_provider_attempt_history, and world.runs.tests.test_run_notice_api continue to resolve the same callable/type objects, including _generate_with_fallback.
- Existing world.services patch targets and its injected notice-generation/interpretation callbacks still intercept provider functions.
- All prior 20 provider/composition/interpretation tests remain present under world/notices/tests; no test assertion is removed or weakened.
- Existing distribution/observation, exposure-candidate, provider-attempt, and Run notice integration behavior tests remain and pass. Run API tests remain in the Run package.
- The complete focused test set passes with mocked HTTP transports; a temporary mutation that bypasses the bounded interpretation validation makes its focused negative test fail for the expected invalid-output reason, then restored code passes.
- Django system checks, Ruff, import/reference scan, and git diff --check pass. No URL, OpenAPI, model, schema, migration, stored-event, response-shape, provider policy, or simulation behavior changes occur.
- The exact final diff has an independent PASS review. Owned test helper is removed and verified absent before handoff.

## Verification commands

Run from the exact owner worktree, one Django invocation at a time:

- python tools/run.py worktree-python -- manage.py test world.notices.tests world.test_provider_attempt_history world.runs.tests.test_run_notice_api --parallel 1
- python tools/run.py worktree-python -- manage.py check
- ruff check world/communication.py world/notices/communication.py world/notices/tests world/test_provider_attempt_history.py world/runs/tests/test_run_notice_api.py

The test command is evidence on synthetic database fixtures and mocked provider transports only; it is not permission to create a live Run or contact a provider/model.

## Stop conditions

Stop before source editing if the exact import map reveals an external compatibility contract beyond the names above, an active peer owns the provider module/test move, or the implementation cannot be relocated without changing provider call timing, transaction ownership, attempt history, stored event shape, or reader knowledge semantics. Record the exact source and caller evidence and request the needed boundary decision. Do not broaden this plan into 07e3/07e4 response projection work or Stage 3 study execution.
