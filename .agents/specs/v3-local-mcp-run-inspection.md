# V3 local MCP Run inspection and boundary control

## Purpose and sequencing

Provide a local MCP adapter so an agent can inspect existing v3 Runs, understand one person's current situation, advance one existing simulation boundary, and observe the durable command result. This is a separate follow-on capability that starts when the current in-flight first-hotel work reaches a safe checkpoint. Implement it before v3 cutover, alongside continued v3 work. It is not an acceptance gate for first-hotel completion or cutover.

## First slice

Expose six bounded tools:

1. `list_runs` with bounded filters and pagination.
2. `get_run` with Run identity, status, simulation time, the Run revision and decision-state version from one coherent locked projection, pending decisions, and a concise summary.
3. `get_person` with that person's situation, pressures, activities, available decisions, and active room visit when they are an occupant or the housekeeper. An occupant may see only their own access/cleaning response. Do not expose another occupant's request or response.
4. `get_history` with bounded pagination over Run events or one person's causal history.
5. `advance_run` to submit one existing advance command and return its command ID and actual queued status.
6. `get_command` to read queued, running, complete, or failed status and the saved result when complete.

Refine exact input and output schemas against the current application routes and projections when implementation starts. Use the existing API validation, durable command receipt, and fenced worker path. The MCP server is a thin adapter and does not implement a second simulation engine.

## Run setup and creation extension

This remains a separate capability with its own acceptance. `get_run_setup` reads the public v3 setup and provider catalogs. `create_run` accepts the declared first-hotel population, provider, start overrides and setting choices, then calls the existing v3 create API. It returns the persisted Run ID, initial state and effective persisted configuration. Creation does not start a worker, advance time, resolve a decision or call a provider. Tool-host approvals and policy remain in force.

Creation requires a stable idempotency key. The API stores the key and canonical effective-payload hash with the Run in one transaction. Matching retries return the same Run; changed input conflicts. A loopback-only lookup validates the effective request payload before reconciling a lost response, so key reuse with changed input cannot be reported as success. If lookup and a safe same-key retry cannot establish the outcome, MCP returns `unknown` without a Run ID; callers must retain the key and payload. API identity reports the idempotency capability so an older configured process fails closed before creation.

Creation acceptance is independent of inspection/advance acceptance: setup is GET-only; valid creation returns the persisted configuration; invalid setup options create nothing; matching retry survives API restart; changed-payload retry conflicts; ambiguous responses reconcile or report unknown; wrong identity/schema/capability fails before mutation; and created Runs have no command, lease, provider invocation, decision or time advancement caused by creation.

## Application lifecycle control extension

The MCP is the agent-facing control surface for one explicitly configured local worktree. Add these typed tools:

1. `get_app_status` reports the configured worktree root, database container state, API process and readiness, dispatcher process state, API database identity, schema state, and an aggregate `ready` flag.
2. `start_app` starts the exact worktree's isolated database, applies its pending migrations, starts Django on its configured loopback port, and starts the durable Run dispatcher. It is idempotent when the same managed services are already running. It returns component-level outcomes and reports ready only after health, expected database identity, and current schema are confirmed.
3. `stop_app` stops only the exact worktree's managed dispatcher, API and database container. It preserves the database volume and all Run records. The stdio MCP server remains available so the agent can inspect status or start the app again.

MCP startup validates only its explicit local configuration and checkout path; it does not require a running API. Generated linked worktrees use their generated marker and isolated Compose project. The non-linked primary checkout can use its existing `.env`, Compose project, and database volume with an explicit loopback API port, without a generated marker. It verifies the live Compose project/service/config path/working directory/port and the database reached through `.env` before migration or process control. It may claim only the exact legacy API process tree rooted in that checkout, with matching executable, command, listener and database environment. Root API and dispatcher descendants may use the exact base interpreter reported by the root `.venv`; every other interpreter and unmanaged listener remains unclaimable. Each existing API-backed tool independently verifies current schema and expected database identity before use. Lifecycle tools remain usable while the API is stopped. A wrong database identity or stale schema is reported distinctly and never accepted as ready.

Process ownership is durable across MCP host restarts. Before signaling a saved process, compare its PID, creation time, executable, full command line, and working directory. A PID reuse or changed identity is an ownership conflict; do not signal it. A listener on the configured port that is not recorded as a matching managed process is unmanaged and must not be stopped or adopted, except for the narrowly verified one-time legacy root API claim described above. Database lifecycle uses only the ownership-verified manifest and the exact generated-worktree or primary-checkout Compose project. Startup failure returns component state without deleting a database volume.

The MCP controls database, API, dispatcher, Run creation, provider-backed choice resolution, advance, and inspection. `resolve_run` submits one durable owner-choice resolution command to the existing API; the API and Run worker use the Run's configured provider and eligible frozen choice. The tool does not accept a selected option, choice packet, action, or provider override. It does not call the provider directly. The dispatcher processes durable commands already accepted by the application.

## Safety and behavior

- Bind to an explicitly configured checkout and loopback API endpoint. MCP startup validates local configuration without requiring the API; every API-backed tool verifies identity, v3 support, and current schema. Do not discover or silently choose another checkout.
- Connecting or listing tools must not start the app, create Runs, advance time, or call a decision provider.
- `resolve_run` submits provider-backed owner-choice resolution with a stable idempotency key. It does not select a choice or invoke a provider directly. Existing API validation, Run ownership, provider and worker contracts remain authoritative. Callers may supply both `expected_revision` and `expected_decision_state_version` from one `get_run` response. The API compares the pair under its locked Run row before admitting a new command; a mismatch returns `stale_snapshot` without creating a command, and the MCP reports `refresh_required: true`.
- If either expected snapshot field is supplied, both must be non-negative integers. Omitting both preserves the legacy resolve request contract.
- Preserve the existing idempotency key across submission retries. If the submit outcome is unknown, reconcile by that key and verify the saved command kind before reporting a match; do not claim completion from a queued response or treat another command kind as the requested action.
- For a stale snapshot result, refresh `get_run` and submit the new intent with its current version pair. A stale response is a definite rejection and creates no command. After a transport timeout or unknown outcome, keep the original idempotency key and exact version pair while reconciling or retrying; an already accepted command returns its original receipt before snapshot validation.
- Return Run identity, simulation time, and revision where available. Bound summaries, page sizes, and serialized output; expose explicit continuation cursors.
- Surface stale schema, API identity mismatch, unavailable Run, revision conflicts, worker failures, and unknown submission outcomes as distinct errors.
- Application controls are explicitly exposed as typed MCP tools and remain callable while Django is unavailable. They target only the configured registered worktree and preserve database data on stop.
- For the primary checkout, preserve its database volume and Runs while applying pending migrations. Reject a changed Compose identity, a different SQL database, or an unverified process tree before mutation. After changing the Codex MCP entry, restart or reload the Codex MCP client before relying on its tool catalogue.

## Acceptance

- A configured local MCP client can inspect existing Runs, one person's current situation and person-scoped room visit, and bounded Run or person history without starting a worker or provider.
- Advancing one Run submits through the existing API and returns an honest queued receipt; a separate command lookup observes the eventual durable result across worker replacement.
- Resolving a due owner choice submits through the existing API with no caller-selected option and returns an honest queued receipt; the durable command lookup observes its result after worker processing or replacement.
- Repeating an advance after an ambiguous response does not enqueue duplicate work, and no output labels queued or running work as complete.
- A coherent `get_run` pair detects a decision-state-only change even when Run revision is unchanged; a stale resolve returns a typed refresh result without enqueuing, and a matching pair with no available choice returns `no_pending_boundary`.
- A resolve retry with the accepted command's original idempotency key returns its original receipt after Run or decision-state versions change. A concurrent Run-first writer cannot produce a mixed `get_run` version/availability snapshot.
- Wrong API identity, stale schema, invalid Run IDs, invalid cursors, oversized requests, and revision conflicts fail clearly without mutating simulation state.
- Status/start/stop operate on the configured worktree only; stopping preserves the database volume, and the MCP remains connected for restart.
- Tests prove no side effects on connect/read, bounded pagination, idempotent retry, unknown-outcome reconciliation, worker-restart command lookup, and output that distinguishes queued from complete.

