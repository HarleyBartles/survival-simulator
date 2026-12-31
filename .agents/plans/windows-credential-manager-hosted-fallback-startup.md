# Windows Credential Manager Hosted Fallback Startup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task.

**Goal:** Deliver the existing `openrouter:api` credential only to API and durable Run worker child processes that are configured for the OpenRouter route, from both MCP-managed checkouts and linked-worktree startup.

**Architecture:** Extend the existing scrubbed child-environment builder with a Windows Credential Manager lookup at launch time. Keep the MCP stdio process and launcher's own environment free of the credential; do not change process commands, identity records, adoption, shutdown, or route selection. Missing or unreadable credentials remain absent so local System One can continue and readiness marks hosted fallback unavailable.

**Tech Stack:** Python, Windows Credential Manager `CredReadW` through `ctypes`, Django tests, PowerShell metadata-only credential verification.

**Execution Strategy:** `executing-plans` - one shared environment-construction seam serves both supported startup paths, so implement and validate sequentially.

**Spec:** Active goal in Codex thread; repository handoff checkpoint 1 in `D:/survival-simulator-data/working/v3-sidechat-working-queue.md`.

## Global Constraints

- Never put a secret in `.env`, files, logs, command-line arguments, shell history, test output, profilers, browser state, or the agent's own shell environment.
- Preserve explicit `JEV_ROUTE`; only use `openrouter:api` for the OpenRouter route.
- Pass credentials only to `manage.py runserver` and `manage.py run_runtime_worker` child processes.
- Missing credentials must not prevent local System One or application startup.
- Do not create, resume, or advance a simulation Run.
- Keep process identity/adoption and owned-service shutdown behavior intact.

## Review Focus

- Route precedence or a non-OpenRouter route must never receive the OpenRouter secret.
- Missing, malformed, inaccessible, or unavailable Credential Manager entries must not fail local startup or leak secret-bearing errors.
- API and worker must each receive a credential independently; tests, profilers, migration commands, and unrelated commands must not.
- Secret retrieval must not alter MCP stdio, child command lines, process identity, or restart ownership.

---

### Task 1: Specify the child-environment contract

- [x] Add failure-first tests for WCM lookup and route-scoped child injection, including API, durable worker, explicit non-OpenRouter route, missing credential, and unrelated commands.
- [x] Run the new tests and confirm they fail for missing lookup/route behavior.
- [x] Add a Windows-only `CredReadW` helper that decodes the existing UTF-16LE generic credential, frees native buffers, and returns no credential for missing or unusable entries without exposing secret-bearing errors.
- [x] Resolve the stored or caller-provided OpenRouter key only inside the child-environment builder; remove any provider secret from unrelated commands.
- [x] Run the focused worktree environment tests and verify all launch paths remain scrubbed.

### Task 2: Verify MCP lifecycle and worktree launch boundaries

- [x] Add tests proving MCP API and dispatcher launch receive their respective child environments while migrations, API identity probes, and process command lines do not.
- [x] Add tests that lifecycle process records, API adoption, stop, and restart use the same commands and identity contract with no key serialized.
- [x] Run focused lifecycle and launcher tests; repair any failing contract.

### Task 3: Document operation and durable decision

- [x] Update the local simulation operations skill and both local startup/runbooks with the WCM setup, route scope, missing-key behavior, and readiness limits.
- [x] Add ADR-0096 amending ADR-0074 to document child-only WCM delivery for the primary MCP lifecycle and linked-worktree API/worker launchers.
- [x] Keep the implementation plan checked only for tasks completed in this PR.

### Task 4: Live startup verification

- [x] Run failure-first tests (including an invalid case-variant route and unrelated-command environment read), focused lifecycle tests, provider readiness tests, and the full tools pytest suite. The pre-existing primary-checkout test database is incompatible with current migrations, so the database-backed/full Django suite still needs a clean hosted CI result; no test schema or application data was cleared.
- [ ] After Codex reloads this main-checkout MCP code, restart only the managed API and dispatcher, verify API readiness and normal process identity, and verify a missing credential leaves local System One usable through deterministic coverage.
- [ ] Use one explicitly controlled provider-backed worker decision only if needed to verify actual OpenRouter validity and worker delivery; preserve agency, retain no unrelated Run, and clean the controlled Run through the named scoped lifecycle procedure.
- [ ] Confirm no Run state was created or changed outside the controlled verification.
