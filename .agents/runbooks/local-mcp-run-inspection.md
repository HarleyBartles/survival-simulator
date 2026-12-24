# Local MCP Run inspection

This runbook configures the stdio MCP adapter for one local Survival Simulator worktree. The adapter only connects to an API that listens on loopback and reports the expected worktree database identity. It does not start Django, a worker, or a decision provider. The `create_run` tool can create a persisted but unstarted Run through the existing API.

## Requirements

- Install the worktree requirements, including the pinned MCP Python SDK.
- Start that worktree's Django API separately and verify `GET /api/health/` reports `schema: current`.
- Read `DJANGO_PORT` and `DB_NAME` from that worktree's ignored `.env` file. Do not copy values from another checkout.

## Configure an MCP client

Register a stdio server with the worktree's Python and working directory. Supply these two explicit environment values:

```text
SURVIVAL_MCP_API_BASE_URL=http://127.0.0.1:<DJANGO_PORT>
SURVIVAL_MCP_EXPECTED_DATABASE_NAME=<DB_NAME>
```

Launch `python -m world.mcp` from the worktree root. The server checks API health and then calls the loopback-only identity endpoint. It exits with an error on a wrong database, stale schema, or unavailable API. The API origin must not use credentials, a URL path, or a non-loopback host.

## Tools

- `list_runs`: concise newest-first bounded filters and `before_id` cursor, at most 50 rows.
- `get_run`: concise status, simulation time, revision, pending decisions, and bounded current summary.
- `get_person`: one person's situation, pressures, recent activities, and frozen available D1 options, if one exists. `decision_options_status` distinguishes options that are frozen from none frozen. `run_choice_boundary_available` reports a Run-level boundary signal; it does not identify a person or cause a provider call.
- `get_history`: one Run event page or one person's event, activity, or decision page, at most 25 rows per request.
- `advance_run`: submit one existing advance command with a stable idempotency key. A queued or running result is incomplete.
- `get_command`: read a durable command receipt and its result after completion.
- `get_run_setup`: read the current supported v3 scenario, setup defaults and setting choices, plus provider options.
- `create_run`: create a persisted v3 Run with the required stable idempotency key. Supply the supported guest count and optional setup/provider overrides. The returned receipt contains the real Run ID and effective persisted configuration. Creation does not start execution or invoke a provider.

The MCP host's normal tool approvals and policy still apply. Do not substitute MCP when a tool call is denied. If `create_run` returns `unknown`, retain the same key and effective request. The adapter first reconciles by that key and only repeats the identical API POST under the database-backed idempotency contract. Never generate a new key to resolve an ambiguous response.

If an advance POST times out, the adapter queries the durable receipt by the same idempotency key. If the lookup also cannot determine the result, it returns `status: unknown`; retry only with that same key. The application rejects a conflicting payload for a reused key.

## Stop and recovery

Exit the MCP client/server process to stop the adapter. It owns no worker, Run, or database resource. If a command was queued before shutdown, query it through `get_command` after reconnecting; the SQL receipt survives MCP and worker restart. Do not infer completion from a lost response or a queued receipt.

