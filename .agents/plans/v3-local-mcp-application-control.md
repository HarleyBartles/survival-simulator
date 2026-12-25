# Local MCP Application Control Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let agents manage one configured worktree's database, Django API, Run dispatcher and v3 Runs through typed local MCP tools.

**Architecture:** The stdio MCP server starts without requiring the API to be running. A local lifecycle controller verifies the exact registered Git worktree and its generated environment, manages only that worktree's Compose database and Django/dispatcher processes, and reports explicit component state. Existing inspection, creation, advance and command tools continue using the loopback API and existing durable application contracts.

**Tech Stack:** Python 3.12, Django, MCP Python SDK, httpx, psutil, Docker Compose, MySQL.

**Execution Strategy:** `executing-plans` - the lifecycle and existing API tools share one server and configured worktree boundary, so implement and verify the coupled capability in one session.

**Spec:** `.agents/specs/v3-local-mcp-run-inspection.md`

## Global Constraints

- MCP controls only its explicitly configured registered worktree and its generated environment.
- App startup starts the database, applies migrations, then starts Django API and the durable Run dispatcher.
- App shutdown stops the dispatcher, API and database container while preserving database volume and Run records.
- The MCP stdio process remains available while the application is stopped.
- Existing Run tools continue to use the API, durable receipts and fenced worker path.
- Never terminate a process unless PID, creation time, executable, command line and working directory match the saved worktree process identity.
- Do not start a provider process or call a provider as part of lifecycle control.

## Review Focus

- API listener port belongs to another worktree or unmanaged process; refuse to claim or stop it.
- A process recorded by a prior MCP host has exited or its PID was reused; report stopped or ownership conflict without signaling the new process.
- API is available but reports the wrong database or stale schema; app status reports the mismatch and simulation mutations fail closed.
- Database starts but migration or process launch fails; return component-level partial state and leave database data intact for recovery.
- MCP is already running while API is down; lifecycle tools remain callable and existing API-backed tools return a distinct unavailable error.

---

### Task 1: Specify and record the application-control contract

**Files:**
- Modify: `.agents/specs/v3-local-mcp-run-inspection.md`
- Modify: `.agents/runbooks/local-mcp-run-inspection.md`
- Create: `docs/decisions/0074-local-mcp-application-control.md`
- Modify: `docs/decisions/README.md`
- Modify: `.agents/roadmaps/version-three/roadmap.md`

- [ ] Add `get_app_status`, `start_app` and `stop_app` tool contracts, including component states, worktree identity, schema/API readiness, safe idempotent repeats and recovery after partial start/stop.
- [ ] Define `stop_app` as stopping only worktree-owned API/dispatcher processes and the exact Compose database service, preserving database volume and Run records.
- [ ] Update the runbook for MCP-managed startup/shutdown, configure-once stdio operation, the expanded tool set and recovery; delete the unrelated prohibition on using MCP after command-call denial.
- [ ] Record the user's selected durable architecture as ADR-0074 and update the ADR index and v3 roadmap.
- [ ] Check spec, ADR, roadmap and runbook agree on lifecycle boundaries and do not claim the UI is managed.

### Task 2: Implement worktree-scoped lifecycle manager

**Files:**
- Create: `world/mcp/lifecycle.py`
- Modify: `requirements.txt`
- Test: `world/test_mcp_lifecycle.py`

**Interfaces:**
- Produces `ApplicationLifecycle(worktree_root: Path, expected_database_name: str)` with `status() -> dict`, `start() -> dict`, and `stop() -> dict`.
- Status returns `worktree_root`, `database`, `api`, `dispatcher`, `schema`, and `ready`; component states use `stopped`, `starting`, `running`, `stopping`, `error`, or `identity_mismatch`.

- [ ] Write failure-first tests for registered-worktree/marker/database mismatch, unowned listener refusal, process PID reuse, idempotent start/stop, component-level partial failure and database-volume preservation.
- [ ] Prove the ownership and failure tests fail for their intended reason before implementing lifecycle behavior.
- [ ] Add pinned psutil dependency for durable cross-host process identity inspection and signaling.
- [ ] Implement manifest-backed process identities with PID, creation time, executable, command line and cwd; verify all fields before signaling an existing process.
- [ ] Implement startup by validating the configured worktree, invoking the repository's verified idempotent environment setup/migration path, and launching `manage.py runserver 127.0.0.1:<DJANGO_PORT> --noreload` plus `manage.py run_runtime_worker` with the worktree environment.
- [ ] Implement graceful stop with bounded wait, then terminate only a still-matching owned process; stop only the exact worktree Compose `db` service and preserve volumes.
- [ ] Verify lifecycle tests and relevant worktree-environment tests pass.

### Task 3: Expose typed MCP lifecycle tools while API is down

**Files:**
- Modify: `world/mcp/server.py`
- Modify: `world/mcp/api.py` if needed for status readiness reporting
- Test: `world/test_mcp_server.py`
- Test: `world/test_mcp_api.py`

- [ ] Add a lifecycle dependency to `create_server` and register `get_app_status`, `start_app` and `stop_app` with typed schemas and bounded structured results.
- [ ] Remove mandatory API verification from `run_local_server` startup; retain identity/schema verification before API-backed calls and after `start_app`.
- [ ] Add failure-first tests proving MCP tool registration succeeds while API is unavailable and lifecycle tools remain callable in that state.
- [ ] Add tests proving start returns ready only after health, identity and current-schema checks succeed; wrong worktree/database/schema fails closed.
- [ ] Preserve current read/create/advance/receipt tool schemas and verify they still call the existing API contract.

### Task 4: Verify full MCP app-control journey and close records

**Files:**
- Modify: `.agents/specs/v3-local-mcp-run-inspection.md`
- Modify: `.agents/runbooks/local-mcp-run-inspection.md`
- Modify: `docs/decisions/0074-local-mcp-application-control.md`

- [ ] Run focused MCP/lifecycle tests and migration/OpenAPI checks; run the repository integration gate on the exact head before handoff.
- [ ] Verify a live journey through MCP: status while down, start to schema-current API plus dispatcher, get setup/create/query/advance/command tools, then stop and confirm API/dispatcher/database container stop while the volume and Run remain.
- [ ] Confirm MCP stays connected after `stop_app` and can start the same worktree again.
- [ ] Perform a fresh independent review of the exact final diff, address findings and repeat review as needed.
- [ ] Update the installed Codex MCP entry to the completed branch's venv, worktree root and exact generated database identity; report that Codex must reload/restart MCP configuration to expose the new tool catalog.
- [ ] Preserve unrelated off-duty cook changes in their existing worktree; do not mix them into this capability.

## Stop Conditions

- Stop lifecycle mutation when the worktree root is not a registered worktree or its generated environment does not match its ownership marker.
- Do not stop an API or dispatcher whose saved process identity no longer matches the live process.
- Do not report app ready until API health, expected database identity and current schema are confirmed.
- Never remove the database volume as part of `stop_app`.
- If local process launch, database control or final review cannot establish these conditions, report the specific blocked component without claiming success.
