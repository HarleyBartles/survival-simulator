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

## Safety and behavior

- Bind to an explicitly configured worktree/API endpoint. On connection, verify API identity, v3 support, and current schema. Do not discover or silently choose another worktree.
- Connecting or listing tools must not start workers, create Runs, advance time, or call a decision provider.
- Do not expose Run creation or direct decision resolution in this first slice. Existing Run providers and workers continue making simulation decisions.
- Preserve the existing idempotency key across submission retries. If the submit outcome is unknown, report the ambiguity and reconcile by that key before any retry; do not claim completion from a queued response.
- Return Run identity, simulation time, and revision where available. Bound summaries, page sizes, and serialized output; expose explicit continuation cursors.
- Surface stale schema, API identity mismatch, unavailable Run, revision conflicts, worker failures, and unknown submission outcomes as distinct errors.

## Acceptance

- A configured local MCP client can inspect existing Runs, one person's current situation, and bounded Run or person history without starting a worker or provider.
- Advancing one Run submits through the existing API and returns an honest queued receipt; a separate command lookup observes the eventual durable result across worker replacement.
- Repeating an advance after an ambiguous response does not enqueue duplicate work, and no output labels queued or running work as complete.
- Wrong API identity, stale schema, invalid Run IDs, invalid cursors, oversized requests, and revision conflicts fail clearly without mutating simulation state.
- Tests prove no side effects on connect/read, bounded pagination, idempotent retry, unknown-outcome reconciliation, worker-restart command lookup, and output that distinguishes queued from complete.

