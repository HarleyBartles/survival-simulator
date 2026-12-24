# V3 local MCP Run inspection and boundary control

## Purpose and sequencing

Provide a local MCP adapter so an agent can inspect existing v3 Runs, understand one person's current situation, advance one existing simulation boundary, and observe the durable command result. This is a separate follow-on capability that starts when the current in-flight first-hotel work reaches a safe checkpoint. Implement it before v3 cutover, alongside continued v3 work. It is not an acceptance gate for first-hotel completion or cutover.

## First slice

Expose six bounded tools:

1. `list_runs` with bounded filters and pagination.
2. `get_run` with Run identity, status, simulation time, revision, pending decisions, and a concise summary.
3. `get_person` with that person's situation, pressures, activities, and available decisions.
4. `get_history` with bounded pagination over Run events or one person's causal history.
5. `advance_run` to submit one existing advance command and return its command ID and actual queued status.
6. `get_command` to read queued, running, complete, or failed status and the saved result when complete.

Refine exact input and output schemas against the current application routes and projections when implementation starts. Use the existing API validation, durable command receipt, and fenced worker path. The MCP server is a thin adapter and does not implement a second simulation engine.

## Run setup and creation extension

This remains a separate capability with its own acceptance. `get_run_setup` reads the public v3 setup and provider catalogs. `create_run` accepts the declared first-hotel population, provider, start overrides and setting choices, then calls the existing v3 create API. It returns the persisted Run ID, initial state and effective persisted configuration. Creation does not start a worker, advance time, resolve a decision or call a provider. Tool-host approvals and policy remain in force.

Creation requires a stable idempotency key. The API stores the key and canonical effective-payload hash with the Run in one transaction. Matching retries return the same Run; changed input conflicts. A loopback-only lookup validates the effective request payload before reconciling a lost response, so key reuse with changed input cannot be reported as success. If lookup and a safe same-key retry cannot establish the outcome, MCP returns `unknown` without a Run ID; callers must retain the key and payload. API identity reports the idempotency capability so an older configured process fails closed before creation.

Creation acceptance is independent of inspection/advance acceptance: setup is GET-only; valid creation returns the persisted configuration; invalid setup options create nothing; matching retry survives API restart; changed-payload retry conflicts; ambiguous responses reconcile or report unknown; wrong identity/schema/capability fails before mutation; and created Runs have no command, lease, provider invocation, decision or time advancement caused by creation.

## Safety and behavior

- Bind to an explicitly configured worktree/API endpoint. On connection, verify API identity, v3 support, and current schema. Do not discover or silently choose another worktree.
- Connecting or listing tools must not start workers, create Runs, advance time, or call a decision provider.
- The original first slice does not expose direct decision resolution. Existing Run providers and workers continue making simulation decisions. Run creation is supplied only by the separately accepted setup and creation extension above.
- Preserve the existing idempotency key across submission retries. If the submit outcome is unknown, report the ambiguity and reconcile by that key before any retry; do not claim completion from a queued response.
- Return Run identity, simulation time, and revision where available. Bound summaries, page sizes, and serialized output; expose explicit continuation cursors.
- Surface stale schema, API identity mismatch, unavailable Run, revision conflicts, worker failures, and unknown submission outcomes as distinct errors.

## Acceptance

- A configured local MCP client can inspect existing Runs, one person's current situation, and bounded Run or person history without starting a worker or provider.
- Advancing one Run submits through the existing API and returns an honest queued receipt; a separate command lookup observes the eventual durable result across worker replacement.
- Repeating an advance after an ambiguous response does not enqueue duplicate work, and no output labels queued or running work as complete.
- Wrong API identity, stale schema, invalid Run IDs, invalid cursors, oversized requests, and revision conflicts fail clearly without mutating simulation state.
- Tests prove no side effects on connect/read, bounded pagination, idempotent retry, unknown-outcome reconciliation, worker-restart command lookup, and output that distinguishes queued from complete.

