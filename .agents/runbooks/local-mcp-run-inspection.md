# Local MCP Run inspection

This runbook configures the stdio MCP server as an agent control surface for one local Survival Simulator checkout. The stable local target is the non-linked primary checkout at `Z:\survival-simulator`; generated linked worktrees remain available for isolated sessions. The MCP can manage the selected checkout's database, Django API, durable Run dispatcher, and persisted Runs. It does not manage the Vite browser frontend or start a decision provider directly.

## Requirements

- Install the worktree requirements, including the pinned MCP SDK and `psutil` process identity dependency.
- For a generated worktree, bootstrap it once through its standard environment setup so its generated `.env`, ownership marker, virtual environment, and database project exist.
- For the primary checkout, use the existing `.env`, `.venv`, Compose project, and database volume. The MCP validates the exact Compose labels/config path/working directory/host port and checks `SELECT DATABASE()` through that environment before migrations. It does not create a generated-worktree marker.
- Read `DB_NAME` and `DB_PORT` from the selected checkout's ignored `.env` file. The API port is an explicit MCP setting; the primary checkout currently uses `8011`. Never copy values from another checkout.

## Configure an MCP client

Register a stdio server with the selected checkout's Python and working directory. Supply these three explicit environment values:

```text
SURVIVAL_MCP_API_BASE_URL=http://127.0.0.1:<DJANGO_PORT>
SURVIVAL_MCP_EXPECTED_DATABASE_NAME=<DB_NAME>
SURVIVAL_MCP_WORKTREE_ROOT=<absolute-checkout-root>
```

Launch `python -m world.mcp` from the selected checkout root. MCP startup validates the explicit loopback API origin, checkout root, and expected database name without requiring Django to be running. For a primary-checkout migration, first-start API adoption is limited to a process tree whose executable, command, working directory, listener and database environment match the root configuration. Root API and dispatcher descendants may use the exact base interpreter reported by the root `.venv`; unrelated interpreters are rejected. The API origin must not use credentials, a URL path, or a non-loopback host. Keep the stdio server connected while using lifecycle tools. After changing the Codex MCP entry, restart Codex or use a supported MCP reload so the client launches the configured checkout's server and refreshes its tool catalogue.

## Provider credentials at startup

Keep provider keys out of MCP client environment configuration and both primary and generated-worktree `.env` files. Store the OpenRouter fallback credential in the current Windows user's Credential Manager as the generic target `openrouter:api`. The existing lifecycle launcher reads that target only while constructing the environment for the API (`manage.py runserver`) and durable Run dispatcher (`manage.py run_runtime_worker`), and only when `JEV_ROUTE` selects `openrouter` or is unset. It does not add a wrapper process, change the API or worker command line, or include the credential in the MCP stdio process environment. Tests, profilers, migrations, identity checks and unrelated commands remain scrubbed. A non-OpenRouter route does not receive the OpenRouter credential.

If the target is absent or unavailable, `start_app` still starts the database, API and worker. Local System One remains available; hosted fallback reports unavailable. Check API provider setup with `/api/decision-providers/`; `fallback_ready` reports only whether the API has a configured key. It does not prove key validity or worker delivery. The worker is given a separate child environment at launch, and a restart is required for either child to pick up a credential change. Never inspect or print the secret to verify it; a real provider-backed request is the validity check when one is explicitly authorized.

## Tools

- `list_runs`: concise newest-first bounded filters and `before_id` cursor, at most 50 rows.
- `get_run`: concise status, simulation time, `revision`, `decision_state_version`, pending decisions, and bounded current summary. Those two versions and `available_person_choice` come from one locked snapshot.
- `get_person`: one person's situation, pressures, recent activities, frozen available D1 options, if one exists, and the active room visit when the person is its occupant or housekeeper. An occupant receives only their own consent/permission response; other occupants' requests and responses are not included. `decision_options_status` distinguishes options that are frozen from none frozen. `run_choice_boundary_available` reports a Run-level boundary signal; it does not identify a person or cause a provider call.
- `get_history`: one Run event page or one person's event, activity, or decision page, at most 25 rows per request.
- `advance_run`: submit one existing advance command with a stable idempotency key. A queued or running result is incomplete.
- `resolve_run`: submit one provider-backed owner-choice resolution with a stable idempotency key. Optionally pass both `expected_revision` and `expected_decision_state_version` exactly as returned by one `get_run`. The API compares them while holding the Run lock before accepting a new command. A result with `status: stale_snapshot` and `refresh_required: true` means no command was created; refresh `get_run` and submit a new intent with its returned pair. The API and Run worker select from the frozen eligible choice using the Run's configured provider; the MCP accepts no option, packet, action, or provider override. A queued or running result is incomplete.
- `get_command`: read a durable command receipt and its result after completion.
- `get_run_setup`: read the current supported v3 scenario, setup defaults and setting choices, plus provider options.
- `create_run`: create a persisted v3 Run with the required stable idempotency key. Supply the supported guest count and optional setup/provider overrides. The returned receipt contains the real Run ID and effective persisted configuration. Creation does not start execution or invoke a provider.
- `get_app_status`: report the exact configured worktree's database, Django API, Run dispatcher, API identity, schema and aggregate readiness.
- `start_app`: start the worktree database, apply migrations, then start Django and the durable Run dispatcher. Repeating it for already running managed services is safe. It returns ready only after Django reports the expected database identity and current schema.
- `stop_app`: stop the worktree-owned dispatcher and API, then stop that worktree's Compose database service. The database volume and Run records remain available for the next `start_app`; the MCP stdio server stays connected.

Lifecycle tools operate only on the configured registered worktree. They refuse to control a listener whose saved process identity does not match, and refuse to stop a process that has reused a recorded PID. Status can report an unmanaged listener but does not adopt it. If `start_app` encounters a wrong database identity or stale schema, it reports the failure and does not report the app ready. `stop_app` preserves the database volume and Run data. If `create_run` returns `unknown`, retain the same key and effective request. The adapter first reconciles by that key and only repeats the identical API POST under the database-backed idempotency contract. Never generate a new key to resolve an ambiguous response.

If an advance or resolve POST times out, the adapter queries the durable receipt by the same idempotency key and confirms its command kind before reporting reconciliation. If the lookup also cannot determine a matching receipt, it returns `status: unknown`; retry only with that same key and identical request, including the same snapshot pair for a token-bound resolve. An accepted command returns its original receipt even if the Run has since changed. The application rejects a conflicting payload for a reused key. A definite `stale_snapshot` response is not ambiguous: refresh the snapshot, then submit the new intent with a new idempotency key.

## Stop and recovery

Use `stop_app` to stop the API, dispatcher and database container while preserving data. Keep MCP connected to call `get_app_status` or `start_app` again. Exiting the MCP client/server stops only the adapter; services remain in their last state. If a command was queued before service shutdown, query it through `get_command` after restarting the app; the SQL receipt survives MCP and worker restart. Do not infer completion from a lost response or a queued receipt.

