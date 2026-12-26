# Primary Checkout MCP Target Implementation Plan

> For agentic workers: execute this authorized plan inline in the root checkout feature branch, one tested step at a time.

**Goal:** Make the primary `Z:\survival-simulator` checkout the stable, explicitly managed MCP target while preserving its existing database, Runs, and current process safety.

**Architecture:** Add a fail-closed primary-checkout environment profile alongside the generated linked-worktree profile. Validate the root `.env`, an actual `SELECT DATABASE()` result, explicit loopback API port, the live database container's Compose project/service/config-path/working-directory/host-port identity, and process identities. Permit one bounded first-start claim of the legacy root API only when its database environment has no conflicting overrides and its process tree, executable, working directory, command and listener all match; then stop it through recorded identities, apply migrations to the existing volume, and launch the API and dispatcher under the existing lifecycle manager.

**Tech Stack:** Django, Python, `psutil`, Docker Compose, MCP stdio tools, PowerShell Codex configuration.

**Execution Strategy:** `manual` - lifecycle state, configuration and the live root database are coupled; execute serially in the root checkout feature branch with one fresh whole-change review.

**Spec:** [Local MCP Run inspection and boundary control](../specs/v3-local-mcp-run-inspection.md), [ADR-0074](../../docs/decisions/0074-local-mcp-application-control.md)

## Global constraints

- Preserve root `.env`, the existing Compose volume, Run data and `manager-queue.md`.
- Never control a linked worktree or listener outside the one explicitly configured target.
- Keep database identity, migration state and exact process ownership fail-closed.
- Keep the MCP connected while stopping or restarting the managed application.
- Do not expose environment secrets in logs, errors, tests or evidence.

## Review focus

- Root environment selection cannot accidentally match a linked worktree or a similarly named Compose project/container.
- Initial adoption rejects a mismatched process, PID reuse, a foreign listener or an API process with a database override.
- Stale-schema recovery stops only the verified root API before migration and keeps the existing database volume.
- `stop_app` stops the dispatcher/API/database service for the root project and preserves Runs and the volume.
- The configured Codex process actually loads root source and exercises typed lifecycle tools after restart.

## Tasks

### Task 1: Prove primary-checkout environment and database ownership boundaries

**Files:** `tools/worktree_environment.py`, `tools/test_worktree_environment.py`, `world/mcp/lifecycle.py`, `world/test_mcp_lifecycle.py`.

- [x] Add failing tests that accept the exact primary checkout using its existing `.env` and explicit API port, reject a linked worktree without its generated marker, reject a database-name mismatch, and reject a live DB container with a wrong project, service, Compose file/working directory, or published port.
- [x] Run the focused tests and confirm they fail for the missing primary-checkout support.
- [x] Add a root profile helper that verifies the main checkout identity, reads only non-secret identity values from `.env`, validates the loopback API port, resolves the project name from the exact Compose file and validates the live container labels and published port. Keep linked-worktree verification unchanged.
- [x] Verify the root `.env` database connection with `SELECT DATABASE()` before migration and require it to match `survival_simulator_local`.
- [x] Verify focused tests pass and current generated-worktree identity tests remain green.

### Task 2: Add bounded first-start API claim and restart recovery

**Files:** `world/mcp/lifecycle.py`, `world/test_mcp_lifecycle.py`.

- [x] Add failure-first ownership tests for the root's exact legacy Django listener, a foreign listener on the configured port, a command/cwd/executable mismatch, and a root API with any conflicting `DB_NAME`, `DB_HOST`, `DB_PORT`, `DB_USER`, or `DB_PASSWORD` process override. Compare secrets in memory and never include their values in errors.
- [x] Add a failure-first stale-schema start test proving the exact claimed API is stopped before migrations, the root Compose volume is retained, and new API/dispatcher processes are launched only after migration succeeds.
- [x] Implement one-time root-only process discovery and identity recording for the legacy root API. Record PID, creation time, executable, working directory and full command; include only matching Django descendants and safely account for Windows console-host descendants.
- [x] Implement root start ordering: verify exact Compose DB; claim or reject the existing listener; stop an owned stale API when migrations are pending; migrate using the root `.venv` and `.env`; start API and dispatcher; verify database identity and current schema.
- [x] Keep ordinary linked-worktree startup and unmanaged-listener refusal intact; fail without deleting or replacing data on any ownership or migration error.
- [x] Run lifecycle and environment helper tests, then inspect identity/process tests for non-tautological assertions.

### Task 3: Align durable contract and client configuration

**Files:** `docs/decisions/0074-local-mcp-application-control.md`, `.agents/specs/v3-local-mcp-run-inspection.md`, `.agents/runbooks/local-mcp-run-inspection.md`.

- [x] Amend ADR-0074 to permit the narrowly verified primary-checkout first-start claim while retaining fail-closed control for every other unmanaged listener.
- [x] Update the spec and runbook with root-checkout configuration, exact DB/API identity checks, existing-volume migration and restart behavior, and the requirement to reload the Codex MCP client after configuration changes.
- [x] Keep the established generated-worktree instructions and their cleanup procedure unchanged.

### Task 4: Verify the actual configured root target

**Files:** user-local `C:\Users\hbart\.codex\config.toml` (local configuration only; not committed).

- [x] Install the repository's declared requirements into the root `.venv` if MCP/psutil are missing; never print or copy provider credentials.
- [x] Confirm current root state: existing database project/volume and labels, `SELECT DATABASE()` result from the root `.env`, stored Run count, API process tree, pending migration state and exact process database overrides.
- [x] Apply root migrations and restart API/dispatcher only through the verified lifecycle path; preserve the existing database project and volume.
- [ ] Update the local MCP entry to root Python, root cwd, existing DB name and API port. Keep the old MCP and worktree services available until direct root MCP validation succeeds.
- [x] Use a fresh direct MCP client connection to call `get_app_status`, `get_run_setup`, and a non-mutating Run query; use `start_app` to verify idempotent ready state and `stop_app`/`start_app` only if needed to verify exact root service ownership and volume retention.
- [ ] Confirm the running server process loads root source, reports the expected root DB and `schema: current`, and that the next configured Codex MCP restart loads the root tool catalogue. Report that host restart requirement clearly.

## Acceptance

- Root profile resolves only `Z:\survival-simulator` and `survival_simulator_local`, confirms `SELECT DATABASE()` resolves to that name, validates the existing Compose container's project/service/config path/working directory/published port and explicit `127.0.0.1:8011` API endpoint, and does not require or rewrite a linked-worktree marker.
- An exact legacy root API process can be safely claimed and restarted; foreign or changed process identities fail closed without signaling them.
- Root API, dispatcher and DB can be started, inspected and stopped through typed MCP tools; stop preserves the existing database volume and Run records.
- Root migrations reach current schema without replacing the database or its data, and an idempotent MCP start reports the configured target ready.
- Existing linked-worktree MCP lifecycle tests continue to pass; fresh independent review and all required exact-head checks pass before merge.

## Recovery and stop conditions

- If Compose labels, root `.env`, live DB name, listener, process tree or API identity do not agree, do not adopt, migrate, signal or clean the resource.
- If the root API process tree cannot be recorded and validated exactly, leave it running and report the concrete mismatch; do not use a broad process kill.
- If migrations fail, preserve the existing database volume and old MCP target; do not clear Runs or recreate the Compose project.
- Retire the old MCP target only after the configured root MCP connection and typed tools are verified in Codex.
