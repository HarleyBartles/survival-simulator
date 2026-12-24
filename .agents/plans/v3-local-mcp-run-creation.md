# Local MCP Run Setup and Creation

## Goal

Extend the existing worktree-bound local MCP so an agent can inspect the exact supported v3 setup contract and create a Run through the existing API. The tool returns the persisted Run identity and effective configuration. Creation must not start a worker, advance simulation time, or call a decision provider.

## Scope and ownership

- Add a bounded `get_run_setup` tool backed by `GET /api/runs/v3/setup/`; return only the declared product start options, bounds, defaults, and provider choices already exposed by the API.
- Add `create_run` with strict input validation matching the API contract for `start`, `settings`, and optional `provider`. It must not accept internal/fixture scenario codes unless the setup contract exposes them.
- Require a stable idempotency key for MCP creation. Persist the key and canonical request hash with the created Run in the same database transaction. Repeating a matching request returns the same Run; reusing the key with different effective input returns a conflict. Runs created outside MCP keep a nullable key.
- Reconcile an ambiguous POST by submitting the same key and payload to a loopback-only read-only validation route. It compares the canonical effective-payload hash, returns the persisted Run only on a match, and reports a key conflict for changed input. A timeout may safely repeat the same idempotent creation POST; if the configured API remains unavailable or the outcome cannot be resolved, report `unknown` with the original key and do not claim a Run ID.
- Continue startup verification against configured loopback API, database identity, and current schema. Keep MCP a thin adapter and retain the API's application validation as the authority.
- Expose effective persisted configuration from the returned Run, not merely echoed request input. Identify the newly created Run and its initial state/time/revision.
- Ensure setup reads and Run creation do not start the worker or provider. Existing worker startup remains a separate operator action.

## Design constraints

The new tool uses the configured API only. It cannot select another worktree, bypass tool approval/policy, submit an advance or resolve command, or choose a provider outside the existing provider catalog. API request validation rejects unsupported fields. The idempotency key is scoped to one local database and is not a simulation identity. API creation remains compatible with existing UI callers that omit the key; only retries that claim idempotency must provide it.

## Acceptance

1. Setup tool results exactly reflect current public setup options and never issue a POST.
2. Valid creation returns a persisted Run ID plus effective configuration and initial execution metadata.
3. Invalid scenario codes/settings/providers fail through the same application contract and create no Run.
4. Repeating a key with the same canonical payload returns the original Run, including after an API restart; same key with changed payload returns a conflict and no second Run.
5. A simulated lost POST response is reconciled only when both key and effective payload match, or safely retried with the identical key/payload. A changed payload returns a conflict; unresolved outcomes return `unknown` without inventing an ID.
6. The Run remains at its creation state with no command, worker lease, provider call, decision, or simulation-time advancement caused by creation.
7. Wrong API identity and stale schema fail before either setup or creation tools can mutate data. Output stays bounded and MCP's existing inspection/advance behavior remains unchanged.

## Implementation and verification order

1. Inspect the current setup schema, v3 creation validation, Run transaction boundary, identity check, and MCP tests.
2. Add failure-first application/API tests for repeated keys, mismatched payloads, transactional creation, and non-start behavior; prove each test can fail for its intended defect before restoring implementation.
3. Implement database-backed idempotency and a local-only lookup by key, keeping the Run and key/hash write atomic.
4. Add the two MCP tools, strict input/output bounds, timeout reconciliation, and tests for successful, rejected, ambiguous, and isolated requests.
5. Run targeted Django tests, migration checks, MCP tests, OpenAPI checks, then the repository-required integration checks on the exact head.
6. Review the final change independently and verify a live configured-worktree creation with a unique key. Confirm persisted effective configuration and no worker/provider/command side effects; preserve the created Run as evidence.

## Stop conditions

Stop before creating a Run if the configured identity or schema is wrong, or if setup metadata cannot describe the accepted input contract. Stop with `unknown` if durable reconciliation is unavailable. Never respond to ambiguity by generating a fresh key automatically.
