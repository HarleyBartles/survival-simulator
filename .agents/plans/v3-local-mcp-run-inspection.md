# V3 Local MCP Run Inspection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task once the active first-hotel work reaches a safe checkpoint. Finish this separate capability before v3 cutover; it does not gate the first-hotel acceptance decision.

**Goal:** Add a local MCP adapter for inspecting existing v3 Runs and submitting and observing one existing advance command.

**Architecture:** A local MCP server binds to one explicitly configured local API endpoint and verifies its identity and schema before serving requests. It adapts bounded reads and durable command operations through the existing Django API; SQL command receipts and the fenced worker remain authoritative.

**Tech Stack:** Python/Django API, existing v3 projections and command protocol, local MCP SDK selected after checking repository and runtime support.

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
- Create or update: this plan only if current contracts materially differ; implementation changes belong in a focused MCP package and tests selected from repository conventions.

**Interfaces:** Consume existing list/detail/person/history/advance/command-status HTTP routes and health endpoint. Confirm exact route schemas, identity fields, cursors, idempotency headers, error payloads, and whether command status includes running.

- [ ] Verify the active first-hotel owner's current edits are committed and independently reviewed, the shared worktree is at a clean checkpoint, and no in-flight first-hotel change overlaps the MCP adapter files. Record the exact base and relevant API/OpenAPI contract version in the owner card; first-hotel implementation may continue independently.
- [ ] Map all six tools to current routes and write exact bounded input/output schemas into the implementation plan's refreshed source notes.
- [ ] Choose an MCP SDK and local transport supported by the existing environment; do not install a second web server or worker framework.
- [ ] Set stop condition: if any needed read or command contract does not exist, propose the smallest API contract extension before implementing the adapter.

### Task 2: Implement explicit endpoint binding and read-only tools

**Files:**
- Create: a focused local MCP package and module entry point following the selected SDK convention.
- Modify: dependency and local configuration documentation only as required for the package.
- Test: focused MCP configuration and read-tool tests, placed according to repository test conventions.

**Interfaces:** Configuration names exactly one API base URL and expected worktree identity. Startup checks health, identity, schema currentness, and v3 capability before registering tools. Implement `list_runs`, `get_run`, `get_person`, and `get_history` as read-only adapters over existing routes.

- [ ] Write tests proving no worker startup, provider invocation, Run creation, or revision change during connection and reads.
- [ ] Test empty results, invalid Run/person identity, stale schema, wrong endpoint identity, maximum page size, continuation, and truncated summaries.
- [ ] Implement bounded, typed tool schemas and stable error mappings without returning raw unbounded event payloads.
- [ ] Verify a local MCP client can list tools and inspect an existing Run and person with the configured worktree.

### Task 3: Implement idempotent advance submission and command observation

**Files:**
- Modify: the local MCP tool module from Task 2.
- Test: command submission and status tests in the same focused test area.

**Interfaces:** `advance_run(run_id, idempotency_key, expected_revision?)` returns the API command ID and the actual queued status. `get_command(run_id, command_id)` returns queued, running, complete plus result, or failed plus error. Match the current API exactly after Task 1; do not invent a parallel status machine.

- [ ] Prove invalid Run, stale expected revision, worker rejection, and API error responses are surfaced without false success.
- [ ] Simulate an unknown POST outcome, retry the same idempotency key, and assert one durable command and the same command identity.
- [ ] Verify queued and running states remain incomplete; complete and failed results reflect the saved command receipt.
- [ ] Replace the worker between submission and lookup and verify command observation still returns the SQL-backed result.

### Task 4: Validate operational setup and bounded behavior

**Files:**
- Modify: local MCP setup documentation and repository contributor entrypoint only if needed.
- Test: full MCP package tests and relevant existing API command/projection tests.

- [ ] Document explicit worktree/API binding, schema mismatch recovery, local client configuration, and how to stop the MCP process.
- [ ] Run focused MCP and API tests, API contract validation, and the applicable exact-head CI after implementation review.
- [ ] Run one disposable/local existing-Run inspection and one queued-to-complete advance through MCP; preserve the Run and its evidence under local simulation operations policy.
- [ ] Confirm the process does not launch or supervise the simulation worker and that all history output stays within configured bounds.

## Dependencies and ownership

The v3 Django API, history projections, durable `RunCommand` protocol, and separately supervised worker own persistence, validation, and simulation execution. The MCP adapter owns only transport, configured endpoint identity, bounded schema conversion, and error/status translation. No provider or worker changes are in scope unless Task 1 proves an existing API contract is missing. Coordinate a safe start with the active first-hotel owner; keep the MCP review and validation independently attributable and do not make MCP acceptance a prerequisite for closing first-hotel gates.

## Recovery and stop conditions

- SQL command receipts remain authoritative across MCP, API, or worker restart.
- Preserve the original idempotency key across network retries and query command status before reporting or retrying an ambiguous submission.
- Stop if the selected SDK requires connection-time simulation side effects, if exact Run identity cannot be verified, or if a command response cannot distinguish queued from completed.
- Do not add Run creation, provider choice, direct choice resolution, background worker startup, or cross-worktree discovery to this slice.

