# Run API test package decomposition JIT

## Authority and exact base

This is a behavior-preserving test organization slice for the Session 4 People/history/API decomposition goal. The owner branch is `codex/s4-run-api-test-package`, based on the exact manager-owned PR #363 head `254f9e5772df5506c1994259cd53665647b4f2f9` at the time of this audit. That PR head already contains the knowledge contract/projection package batch, housekeeping visit choices, reception service execution and Run boundary completion. It does not modify `world/runs/tests/test_run_api.py`.

The goal is to split the 2,774-line Run API behavior module into behavior-named modules under the existing `world/runs/tests/` package. Source audit found that `test_run_api.py` and the existing 908-line `test_run_projection_api.py` each define the exact same `create_run` wrapper, which marks direct-service fixtures as legacy. The latter has 11 behavior tests and uses the wrapper in six tests. Move this shared helper to `world/runs/tests/support.py` and import it from the split modules and unchanged `test_run_projection_api.py`, removing the duplicate definitions and their now-unused imports. Keep the helper behavior, Run fixtures and test bodies intact.

The Run API endpoints and package route ownership are already in `world/runs/views.py` and `world/runs/urls.py`; this slice only makes their existing test groups easier to locate and run. It does not change the API, route names, response payloads, service calls, database behavior or test assertions.

## Current source and test evidence

At the exact base, `world/runs/tests/test_run_api.py` has 2,774 lines, a 63-method `RunApiBehaviorTests` class and two one-method `TransactionTestCase` classes. It also has the class helper `execute_runtime_command`, which submits a command, runs one worker turn, and reads the command receipt; command-continuation tests depend on it. The other file, `test_run_projection_api.py`, has an 11-method `HotelRunApiTests` class and an identical `create_run` wrapper. The helpers `guest_notice_read_fixture` and `action_decision_for_intention` are notice-experience fixtures. The test imports include deliberate `world.services` and `world.runs.views` patch targets. Keep those target strings and the endpoint implementation files unchanged.

The behavior groups visible in the existing methods are:

1. Run list, creation, saved configuration and readiness: source lines 162-439, 693-998, 1058-1245 and the unknown-scenario creation case at 1367-1376. This includes `RunSandboxSettingsLeaseConcurrencyTests` because lease serialization is part of settings behavior.
2. Run command and continuation: admission/idempotency and stale-owner checks at lines 440-692, provider-work retry at 999-1057, observation-window continuation at 1246-1366, scripted command progression at 2468-2580, and `RunResolveAdmissionConcurrencyTests` at 2581-2697. Move `execute_runtime_command` unchanged into this command test class because it drives these endpoint tests and belongs with their command execution workflow.
3. Notice and knowledge interaction through Run endpoints: source lines 1377-2257, including ordinary-scenario exclusions, board reading, interpretation and provider recovery, owner-scoped learning, activity completion and reported notice distribution.
4. Read-only Run/person state outputs: source lines 2258-2467, covering saved travel-route detail, road-knowledge projection and floor-plan/inventory presentation.

## Planned file ownership

- `test_run_configuration_api.py`: group 1 (24 test methods including `RunSandboxSettingsLeaseConcurrencyTests`).
- `test_run_commands_api.py`: group 2 (20 test methods including `RunResolveAdmissionConcurrencyTests`).
- `test_run_notice_api.py`: group 3 (17 test methods), retaining the Run API integration context for notice and knowledge behavior.
- `test_run_state_projection_api.py`: group 4 (4 test methods).
- `test_run_projection_api.py`: retain its existing 11 `HotelRunApiTests` methods. Replace its duplicate local `create_run` with an import from support.
- `support.py`: move the shared `create_run` test wrapper here because multiple behavior modules use it. Keep the notice-specific fixture helpers with `test_run_notice_api.py`.

Keep the existing tests package and support conventions. Each new module should import only the symbols it uses. Preserve test method names, class base types, decorators, bodies, patch targets and fixture semantics. Preserve the body of `execute_runtime_command` and keep it a class helper on the command tests that call it. The route tests remain in the Run package because they exercise Run HTTP endpoints, even when a Run scenario interacts with notice, person or restaurant domains.

## Acceptance and validation

- A fresh exact-plan review approves this file map before any test-file edits.
- The original 63 behavior test methods and two concurrency test methods from `test_run_api.py` are each present exactly once after the split, and all 11 methods from `test_run_projection_api.py` remain. The package therefore retains 76 behavior tests in these two files. A one-off AST/source audit confirms method bodies and decorators are unchanged, with class base types retained; it also confirms the class helper implementation is unchanged and reachable from its callers. No result file or development receipt is committed.
- The standard Django test runner discovers and passes all 76 tests after the move. Run each new module independently first, then both projection modules together.
- Existing patch targets remain unchanged, especially patches against `world.services.*` and `world.runs.views.*`. There are no production imports, URLconf, route-name, database, migration or model changes.
- Run `git diff --check`, changed-module Ruff and compile checks. Run the full Django suite with `--parallel 4` for the Python test-source change, then fresh exact-head independent review before manager handoff.
- Refresh the JIT and review if the manager PR head changes any target test, fixture, import binding or current responsibility boundary before the final handoff.

## Explicit exclusions

Do not add behavior or change assertions, create new regression tests, edit production modules, alter route names or service patch points, touch the shared parent/knot-map, edit another owner's worktree, or create a separate PR. The batch is delivered to the manager-owned rolling PR #363. No Run, provider/model call or runtime operation is part of this test organization slice.
