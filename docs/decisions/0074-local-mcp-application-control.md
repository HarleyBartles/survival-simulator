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

The local MCP exposes `get_app_status`, `start_app`, and `stop_app` for the one explicitly configured, registered worktree. `start_app` starts the isolated database, applies migrations, and starts the Django API and durable Run dispatcher. It reports ready only after the API confirms expected database identity and current schema. `stop_app` stops only those worktree-owned services and preserves the database volume and Run records. The stdio MCP process remains available while the app is stopped.

Process control is fail-closed. Before signaling a saved process, compare PID, process creation time, executable, full command line, and working directory. Do not signal a process after PID reuse, adopt an unmanaged listener, or control another worktree's Compose project. Startup failure does not remove database data.

The MCP does not manage the browser frontend or start/call a decision provider directly. Existing API-backed tools continue to verify API identity and schema at call time and use the existing application contracts. ADR-0072's rule that Run creation itself does not start a worker remains in force; an agent may separately call the explicit application lifecycle tool.

## Consequences

- Agents can bring the configured local app up or down and manage Runs through typed tools while keeping one MCP connection.
- The MCP must have explicit worktree root and expected database identity configuration and a process identity dependency.
- Process records and lifecycle startup need recovery behavior for stale PIDs, partial startup, and API/database identity mismatch.
- Stopping the application preserves local Run data and SQL command receipts for later restart and inspection.
- Local tool policy remains governed by the MCP host; application lifecycle is no longer delegated to ad hoc agent command calls.
