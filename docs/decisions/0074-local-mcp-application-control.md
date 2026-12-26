# ADR-0074: Control a local Survival Simulator worktree through MCP

- Status: Accepted
- Date: 2026-12-25
- Supersedes: None
- Amends: [ADR-0072](0072-idempotent-local-mcp-run-creation.md)

## Context

The local MCP already exposes typed Run inspection, setup, creation, advance, and durable command lookup. Agents still need separate command calls to start and stop the database, Django API, and Run dispatcher. This fragments the agent workflow and makes the MCP unable to operate when the API is stopped because server startup currently verifies the API.

The user chose the MCP as the agent-facing local application control surface. Existing API identity, schema, Run idempotency, durable command, and fenced worker contracts remain authoritative.

## Options considered

- Keep MCP as an API-only adapter and require shell commands for app lifecycle. This preserves the original narrow adapter but leaves the requested typed control workflow incomplete.
- Add typed, worktree-bound lifecycle tools to the existing stdio MCP. This keeps startup, status, stop, Run creation, advance, and query in one agent interface, at the cost of process identity tracking and a larger local control boundary.

## Decision

The local MCP exposes `get_app_status`, `start_app`, and `stop_app` for the one explicitly configured Survival Simulator checkout. A generated linked worktree uses its generated ownership marker and isolated Compose project. The non-linked primary checkout may use its existing `.env`, Compose project, database volume, and explicit loopback API port without creating a generated-worktree marker. Its first managed start may claim and restart a legacy API only after verifying the exact root executable, command, working directory, process tree, listener, and absence of conflicting database overrides. For root API and dispatcher descendants, the only additional allowed executable is the base interpreter reported by the root `.venv`; unrelated interpreters remain unclaimable. It verifies `SELECT DATABASE()` against the configured name and checks the live container's Compose project, service, config path, working directory, and published port before managing it. Any mismatch fails closed. `start_app` starts the exact database, applies migrations to the existing volume, and starts the Django API and durable Run dispatcher. It reports ready only after the API confirms expected database identity and current schema. `stop_app` stops only those checkout-owned services and preserves the database volume and Run records. The stdio MCP process remains available while the app is stopped.

Process control is fail-closed. Before signaling a saved process, compare PID, process creation time, executable, full command line, and working directory. Do not signal a process after PID reuse, claim any listener beyond the one verified legacy API in the primary checkout, or control another checkout's Compose project. Startup failure does not remove database data.

The MCP does not manage the browser frontend or call a decision provider directly. It exposes `resolve_run` as a durable command submission to the existing API. The API and Run worker select and apply an eligible frozen owner choice through the Run's configured provider. The MCP accepts no option, decision packet, action, or provider override for this command. The tool uses the same stable idempotency key and command reconciliation behavior as `advance_run`, and a queued or running receipt remains incomplete. Existing API-backed tools continue to verify API identity and schema at call time and use the existing application contracts. ADR-0072's rule that Run creation itself does not start a worker remains in force; an agent may separately call the explicit application lifecycle tool.

## Consequences

- Agents can bring the configured local app up or down and manage Runs through typed tools while keeping one MCP connection.
- Agents can submit an existing provider-backed owner-choice resolution through the same durable command boundary as advance, without choosing a simulation option themselves.
- The MCP must have explicit worktree root and expected database identity configuration and a process identity dependency.
- The primary checkout is the stable local MCP target; a Codex host restart or supported MCP reload is required after changing the client configuration so its tool process loads the new target.
- Process records and lifecycle startup need recovery behavior for stale PIDs, partial startup, and API/database identity mismatch.
- Stopping the application preserves local Run data and SQL command receipts for later restart and inspection.
- Local tool policy remains governed by the MCP host; application lifecycle is no longer delegated to ad hoc agent command calls.
