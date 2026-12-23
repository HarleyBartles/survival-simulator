# V3 Local MCP Run Inspection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task once the active first-hotel work reaches a safe checkpoint. Finish this separate capability before v3 cutover; it does not gate the first-hotel acceptance decision.

**Goal:** Add a local MCP adapter for inspecting existing v3 Runs and submitting and observing one existing advance command.

**Architecture:** A local MCP server binds to one explicitly configured local API endpoint and verifies its identity and schema before serving requests. It adapts bounded reads and durable command operations through the existing Django API; SQL command receipts and the fenced worker remain authoritative.

**Tech Stack:** Python 3.12, Django API, existing v3 projections and command protocol, official MCP Python SDK 2.4.1 over stdio.

**Execution Strategy:** `executing-plans` - one focused capability with sequential ownership of API discovery, read tools, command tools, and recovery validation.

**Spec:** [.agents/specs/v3-local-mcp-run-inspection.md](../specs/v3-local-mcp-run-inspection.md)

## Global Constraints

- Start once the current in-flight first-hotel work reaches a safe checkpoint; continue it alongside v3 work and complete it before v3 cutover. This capability is not a first-hotel acceptance gate.
- Use an explicitly configured worktree/API endpoint and verify API identity and schema.
- Use existing API validation, durable commands, and fenced workers. Do not add a simulation engine or direct database mutation path.
- Do not expose Run creation or direct decision resolution in the first slice.
- Connection and read tools do not start workers, create Runs, advance time, or call providers.
- Preserve idempotent retry and unknown-outcome reconciliation. A queued response must never be reported as completed.
- Bound each request and response; paginate event and person history.
- Respect ADR-0053's SQL/worker ownership and durable command boundary, superseded for v3 by ADR-0060, plus ADR-0057's idempotent independent provider-submission and ambiguous-recovery rules where applicable.

## Review Focus

- A stale or wrong worktree endpoint must be rejected before any mutating operation; test identity and schema mismatch.
- A timed-out submit may already be durable; test retry with the same idempotency key and prove one command exists.
- A queued command is not a completed action; test every status mapping, including failed and worker-recovered completion.
- A large history must remain bounded with stable continuation; test page boundaries and invalid cursors.
- A connection or read must have no runtime side effects; test that no worker, provider call, or Run mutation is created.

---

## Implementation tasks

### Task 1: Confirm the current API and MCP seams

**Files:**
- Inspect: `config/urls.py`, `world/runs/urls.py`, `world/runs/views.py`, `world/v3/projections.py`, and history API modules.
- Inspect: `world/run_runtime_commands.py`, `world/run_runtime_worker.py`, `world/models.py`, and project dependency metadata.
- Create: `world/mcp/` adapter and `world/mcp_identity.py` local-only API identity view.
- Modify: Run list, bounded MCP summary, identity, and command lookup routes plus `docs/api/openapi.yaml` where the existing API lacks bounded filtering, concise person/run data, identity, or ambiguity reconciliation.
- Test: `world/test_mcp_api.py`, `world/test_mcp_server.py`, and `world/test_openapi_contract.py`.

**Interfaces:** Consume existing list/detail/person/history/advance/command-status HTTP routes and health endpoint. Confirm exact route schemas, identity fields, cursors, idempotency headers, error payloads, and whether command status includes running.

- [x] Verify the active first-hotel owner's current edits are committed and independently reviewed, the shared worktree is at a clean checkpoint, and no in-flight first-hotel change overlaps the MCP adapter files. First-hotel implementation may continue independently.
- [x] Map all six tools to existing routes and identified the minimal gaps: bounded Run list filters/cursors, loopback database identity, concise Run/person summaries with frozen person decision options, and receipt lookup by idempotency key.
- [x] Use the official MCP Python SDK 2.4.1 with stdio transport; the current worktree uses Python 3.12.
- [x] Keep API extensions to those four read/receipt seams. The adapter remains HTTP-only and does not add worker or provider code.

### Task 2: Implement explicit endpoint binding and read-only tools

**Files:**
- Create: a focused local MCP package and module entry point following the selected SDK convention.
- Modify: dependency and local configuration documentation only as required for the package.
- Test: focused MCP configuration and read-tool tests, placed according to repository test conventions.

**Interfaces:** Configuration names exactly one loopback API base URL and expected database identity. Startup checks health, identity, and schema currentness before registering tools. Implement `list_runs`, `get_run`, `get_person`, and `get_history` as read-only adapters over existing routes.

- [x] Write tests proving connection and inspection use GET-only routes and do not submit worker or provider commands.
- [x] Test empty results, stale schema, wrong endpoint identity, maximum page size, continuation, and truncated summaries.
- [x] Implement bounded, typed tool schemas and stable error mappings without returning raw unbounded event payloads.
- [x] Verify a local MCP client can list tools and inspect an existing Run and person with the configured worktree.

### Task 3: Implement idempotent advance submission and command observation

**Files:**
- Modify: the local MCP tool module from Task 2.
- Test: command submission and status tests in the same focused test area.

**Interfaces:** `advance_run(run_id, idempotency_key)` returns the API command ID and the actual queued status. `get_command(run_id, command_id)` returns queued, running, complete plus result, or failed plus error. Match the current API exactly after Task 1; do not invent a parallel status machine.

- [x] Verify invalid tool inputs and domain/API conflicts are surfaced without false command success.
- [x] Simulate an unknown POST outcome and reconcile by the same idempotency key to the same command identity without a second POST.
- [x] Verify queued/running states remain incomplete; complete and failed results reflect the saved command receipt.
- [x] Replace the worker between submission and lookup and verify command observation still returns the SQL-backed result.

### Task 4: Validate operational setup and bounded behavior

**Files:**
- Modify: local MCP setup documentation and repository contributor entrypoint only if needed.
- Test: full MCP package tests and relevant existing API command/projection tests.

- [x] Document explicit worktree/API binding, schema mismatch recovery, local client configuration, and how to stop the MCP process in `.agents/runbooks/local-mcp-run-inspection.md`.
- [x] Run focused MCP and API tests, API contract validation, and the broader v3/decision behavior suite; exact-head hosted CI passed on the pushed implementation and contract-test head.
- [x] Run one local existing-Run inspection and one queued-to-complete advance through MCP; preserve the Run and its evidence under local simulation operations policy.
- [x] Confirm the process does not launch or supervise the simulation worker and that all history output stays within configured bounds.

## Dependencies and ownership

The v3 Django API, history projections, durable `RunCommand` protocol, and separately supervised worker own persistence, validation, and simulation execution. The MCP adapter owns only transport, configured endpoint identity, bounded schema conversion, and error/status translation. No provider or worker changes are in scope unless Task 1 proves an existing API contract is missing. Coordinate a safe start with the active first-hotel owner; keep the MCP review and validation independently attributable and do not make MCP acceptance a prerequisite for closing first-hotel gates.

## Recovery and stop conditions

- SQL command receipts remain authoritative across MCP, API, or worker restart.
- Preserve the original idempotency key across network retries and query command status before reporting or retrying an ambiguous submission.
- Stop if the selected SDK requires connection-time simulation side effects, if exact Run identity cannot be verified, or if a command response cannot distinguish queued from completed.
- Do not add Run creation, provider choice, direct choice resolution, background worker startup, or cross-worktree discovery to this slice.

