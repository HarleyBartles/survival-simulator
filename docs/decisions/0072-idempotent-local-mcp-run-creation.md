# ADR-0072: Create local v3 Runs with durable MCP idempotency

- Status: Accepted, amended by [ADR-0076](0076-api-owned-v3-run-creation-defaults.md)
- Date: 2026-12-24
- Supersedes: None
- Amends: None

## Context

The local MCP already supports bounded Run inspection and advance-command submission. Agents also need to create a v3 Run through the configured worktree API. A network timeout after a create request leaves the caller unable to tell whether the database committed the Run. Silently issuing a new request could create duplicates. MCP must not become a second creation path or implicitly start simulation work.

## Decision

Add `get_run_setup` and `create_run` as a separate MCP capability. The setup tool reads the current v3 setup and provider catalogs. The creation tool submits caller intent to the existing v3 API, whose application validation is authoritative. ADR-0076 amends the default-resolution and replay details.

For keyed creation, the API canonicalizes the validated effective configuration and stores a unique key and its payload hash with the Run inside one database transaction. A matching replay returns the original persisted Run. Reusing the key with a different effective configuration returns a conflict. A loopback-only reconciliation route accepts the same request payload, validates it through the same application contract, and returns the Run only when its canonical hash matches the key. If reconciliation is unavailable, the adapter may replay only the same key and payload; unresolved outcomes are reported as `unknown` without a Run ID.

The local MCP identity includes a versioned creation-idempotency capability. The adapter verifies API identity, current schema, and that capability before mutation. The API operation creates only persisted initial Run state. It does not start a worker, call a provider, advance time, resolve decisions, or submit a command. MCP calls remain subject to the host's normal tool approval and policy.

## Consequences

- Runs created without an idempotency key through existing callers retain their prior behavior.
- A key is unique within one configured database. Callers must retain the original key and effective configuration when reconciling uncertainty; key-only lookup is insufficient to prove a match.
- The receipt reports the real persisted Run identity, initial status, simulation time, revision, worker lease observation, and effective configuration.
- Setup and creation have acceptance separate from inspection and advance-command behavior.
