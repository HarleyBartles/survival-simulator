# PR suite coverage and tooling test repair JIT

## Goal and exact base

- Refreshed against exact current `main@150558d700dfb11ecf17cbc9767ddc63397ec113` (PR #366).
- Deliver a source-grounded test repair for the currently failing tools suite and make each supported suite an explicit, executed PR merge-gate context.
- Preserve the existing `Django tests` and `Frontend checks` contexts. Add distinct `Vitest` and `Tools pytest` contexts. The manager enforces all four contexts as green before merge.
- Keep GitHub branch protection unchanged. At planning time `gh api repos/HarleyBartles/survival-simulator/branches/main/protection/required_status_checks` returned 404 `Required status checks not enabled`; `gh api repos/HarleyBartles/survival-simulator/rulesets` returned an empty list. Current policy is manager-enforced merge checks, not technical branch protection.
- Do not edit `.agents/plans/repository-source-decomposition-plan.md` or `roadmap-coordination/proposals/repo-decomposition-knot-map.md`. Do not remove or combine tests merely to reduce method count. Do not perform broad plan retirement until this promotion has merged to main.

## Exact-source inventory and evidence

### Supported runners and fresh collection

| Suite | Exact command | Collection / current state | Dependency source |
| --- | --- | --- | --- |
| Django | `python manage.py test --parallel 4 --timing --durations=20` | 1,008 tests, counted with `DiscoverRunner.build_suite().countTestCases()` against this exact base | Python 3.13; `requirements.txt`; MySQL 8.4 service for the full suite |
| Vitest | `npm test` (`vitest run`) | 67 tests in 15 files; `npm ci && npm test -- --reporter=dot` passed 67/67 locally | Node 22 and `frontend/package-lock.json`; `vitest` 4.1.12 is already in `frontend/package.json` devDependencies |
| Tools pytest | `python -m pytest tools -q` | 107 cases collected. Clean venv baseline: 105 passed, 1 failed, 1 skipped | `requirements.txt` plus a pinned pytest test dependency; current five `tools/test_*.py` files import pytest and/or unittest |

The host Python has an ambient `pytest-django` plugin not declared by the repository; the first system-Python invocation produced plugin setup errors. A clean venv installed from repository requirements plus pytest 8.4.2 removed that plugin mismatch. The Codex host also injects a malformed Git config into child processes (`GIT_CONFIG_COUNT=10`, empty value at index 0). The dashboard test `RoadmapDashboardTests.test_canonical_roadmap_reads_fetched_main_not_checkout` passes alone and passes in the complete tools suite when only that injected count is set to `0` for the child test command. GitHub Actions does not receive this host-only injection. Keep that test and do not alter it to accommodate the local Codex process.

The remaining exact-base tools failure is repository-owned and reproducible on the untouched base:

`tools/test_memory_eval.py::ExactTokenAdmissionTests::test_receipt_builder_and_validator_bind_raw_artifact_and_manifest_one_way`

`build_score_context_admission()` writes `per_request_token_ceiling = min(MAX_REQUEST_TOKENS, profile context ceiling)`. At this base `MAX_REQUEST_TOKENS` is 16,383 and the verified profile ceiling is 32,767, so the receipt and frozen manifest correctly use 16,383. `validate_score_context_admission()` incorrectly requires the manifest ceiling to equal both 32,767 and 16,383, so the builder's own receipt is rejected. Repair the validation comparison to the capped supported ceiling while retaining the independent raw profile-ceiling check. The existing behavior test is the failure-first proof: it fails before the repair and must pass after it. Do not broaden into token-budget tuning or provider behavior.

The first exact-head hosted run exposed two additional environment-dependent test failures. The Vitest recovery test's mocked `npm ci` state installs the direct dependency but omits the locked Linux/x64 optional esbuild package, although it applies on the GitHub Ubuntu runner. Repair the fixture so its simulated successful install contains all platform-applicable locked packages and retains the assertion that a failed repair is reported. The tools suite has three token-cost tests that intentionally use the production tokenizer, not a stub; all fail when `systemone/d1-tokenizer.json` is absent. The canonical runbook says not to commit this separately licensed asset: download the exact Hugging Face revision `da1fe36a861f24690f27f622dca1d8688503d113` into runner temporary storage, verify SHA256 `8096ecb9f54599d756c8de728a598a340bc1e43c0deb77ddd62456c38349fcee`, and expose only that path through `SYSTEM_ONE_TOKENIZER_PATH` for the tools job. Do not add a tokenizer/model inference call or modify token-cost expectations.

### Relevant plan, source and test reconciliation

- OpenAPI: `docs/api/openapi.yaml`, `tools/check_openapi_contract.py`, and `world/test_openapi_contract.py` carry the schema, route inventory and response/error checks. Preserve route identity, request/response schemas and malformed-input errors. The old OpenAPI JIT's exact-base observations are historical; do not retire it in this PR.
- React architecture: current app source is TypeScript/TSX with React Router, TanStack Query, styled-components, and Vitest/RTL. `frontend/src/` and `frontend/scripts/` contain 15 Vitest files covering API validation, dashboard warning/source behavior, route shell/playback and script safety. The architecture plan's pre-migration test/toolchain claims are stale, but no test deletion is justified. Keep it until the consolidation promotion is merged.
- Manager dashboard: `world/management/tests/test_dashboard_api.py`, `tools/test_roadmap_dashboard.py`, and dashboard Vitest files exercise loopback/DEBUG denial, allowlisted response privacy, malformed card/question data, warning behavior and rendered state. The dashboard's visible manual/scheduled refresh acceptance is unresolved; preserve its plan and test obligations.
- Scenario setup/authoring: `world/scenarios/tests/test_catalog_api.py`, `test_bootstrap.py`, and scenario/OpenAPI/client coverage protect audience filtering, unknown-audience errors, typed creation, versioned identity and seeded history. Catalog and persisted definition identity are delivered; later generation/variation and richer setup-choice slices remain. Preserve these future slices and their JIT.
- Current domain behavior suites remain authoritative for API route identity, OpenAPI contracts, privacy, malformed input, frontend state and tooling safety. No method or test is to be removed or combined for count reduction. Code/test repairs are limited to the reproduced admission-ceiling mismatch, the cross-platform Vitest install fixture, provisioning the documented tokenizer file for the tools CI job, and workflow filter assertions that suite dependencies and commands are wired.
- Canonical docs: `docs/decisions/README.md` and ADR-0001 / ADR-0054 retain the Django/React and curated-versioned-scenario decisions. The PR testing policy is the canonical operational location for the four manager-required check contexts; update it in this slice. Do not change branch protection.

## Bounded implementation

1. Add `requirements-test.txt` containing `-r requirements.txt` and a pinned `pytest==8.4.2`. This keeps pytest out of the application runtime requirements while giving CI a reproducible test install.
2. Fix only `tools/memory_eval/context_admission.py`'s capped per-request ceiling comparison. Keep the profile's `context_tokens - output_reserve_tokens` check and the receipt/manifest binding checks. Preserve the existing failing behavior test as the regression proof; demonstrate it fails before the fix and passes after it.
3. Add a dedicated `Vitest` job to `.github/workflows/pull-request-tests.yml` using Node 22, `npm ci`, and `npm test`. Keep `Frontend checks` on its existing lint/build commands and keep the existing Django suite/context unchanged.
4. Add a dedicated `Tools pytest` job using Python 3.13, install the system client build dependencies required by `requirements.txt`, install `requirements-test.txt`, download the pinned public tokenizer file from the canonical runbook revision to runner temporary storage, verify the canonical SHA256, set `SYSTEM_ONE_TOKENIZER_PATH` to that temporary file, and run `python -m pytest tools -q`. No database service, model process or provider inference is needed; do not create a Run or touch shared runtime resources. Do not commit the separately licensed tokenizer file.
5. Apply the same PR metadata/code-change condition used by existing jobs: workflow validation runs on PR opened/reopened/synchronize, base-retarget edits, and merge groups; title/body-only edits allocate no test job. Keep `merge_group` unconditional, static job display names, and the current concurrency groups unchanged.
6. Extend `tools/test_pull_request_workflow_filter.py` to cover all four context names and job conditions, assert the workflow contains each suite's dependency-install and full runner commands, and ensure Vitest/tools jobs run for code changes and merge groups while metadata-only edits skip them. Retain existing filter, concurrency, and static-context behavior tests. Prove command-coverage test sensitivity by temporarily removing a suite command from the workflow and confirming the focused workflow test fails for the missing suite command, then restore the workflow.
7. Repair `frontend/scripts/dependency-integrity.test.js`'s successful-install fixture to include platform-applicable optional packages after its mocked `npm ci`; retain the real assertion that recovery is rechecked, and prove the Linux failure is cleared without deleting or weakening the test.
8. Update `.agents/docs/collaboration/pr-testing-and-integration.md` to name `Django tests`, `Frontend checks`, `Vitest`, and `Tools pytest` as manager-enforced green contexts, and state that this process gate does not change branch protection. Keep branch-protection configuration untouched.

## Acceptance and validation

- The existing admission receipt behavior test fails on the exact base for the reproduced ceiling mismatch, then passes with the capped-comparison repair. The workflow tests add two tools cases, so the complete tools pytest suite executes 109 cases, with only its existing documented Windows-case-insensitive-path skip.
- Vitest executes and passes all 67 tests, including the successful-install fixture on Linux. Frontend lint/build remain in their current `Frontend checks` context.
- Workflow-focused tests prove all four names, dependency installation and actual runner commands are present, the tools job provisions and verifies the pinned tokenizer, applicable PR/merge-group conditions run each suite, and metadata-only edits cannot cancel active tests. A deliberately removed suite command makes the focused workflow test fail before restoration.
- The Django suite remains the existing complete `--parallel 4` command and hosted job. No Django production API behavior, route identity, OpenAPI schema, or privacy behavior changes.
- The updated policy and PR use all four contexts as manager-enforced green merge gates. GitHub protection and rulesets are not changed; verify their live state remains as observed before handoff.
- Run focused tools regression, the workflow-filter test, `python -m pytest tools -q` in a clean project test environment, full Vitest, frontend lint/build, Django `manage.py check` and `makemigrations --check --dry-run`; hosted PR CI must run the full Django suite and all other distinct contexts on the exact head. Report setup/test failures separately.
- Run `git diff --check`, verify changed plan links, and obtain a fresh independent exact-diff review. The worktree is isolated from shared accumulation PRs and no external runtime resource is used.

## Stop and custody boundaries

- Stop only if correcting the validator requires changing the approved context profile or token-budget policy; return that precise product decision rather than retuning limits.
- No API/client/schema/migration, simulation behavior, plan-retirement, provider/model, Run or runtime changes.
- Preserve the existing OpenAPI, React architecture, dashboard and scenario plans through this completing PR. Reconcile their complete versus remaining scope in this JIT; retire a completed plan only in a later substantive successor after this promotion is merged and its durable outcomes are on main. Dashboard refresh and scenario generation/richer setup work remain live.
