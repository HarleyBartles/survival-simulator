# ADR-0082: Bind v3 MCP choice resolution to a coherent snapshot

- Status: Accepted
- Date: 2026-12-29
- Supersedes: None
- Amends: [ADR-0060](0060-v3-durable-run-runtime-and-guest-pressure.md) and [ADR-0074](0074-local-mcp-application-control.md)

## Context

The local MCP exposes a bounded Run projection and submits provider-backed choice resolution through the existing durable command API. The projection reported the Run revision and current choice availability, but not `decision_state_version`. Frozen and answered choice changes can increment the decision-state version without incrementing the Run revision. A caller therefore could not distinguish a choice change after inspection from a resolve request made against an unchanged no-choice state using the exposed revision alone.

The MCP summary endpoint already holds the Run row lock while it assembles the projection. ADR-0060 requires v3 writers of snapshot state to lock Run first and identifies Run revision and decision-state version as separate freshness tokens. A pair read in that existing transaction can identify the choice-availability snapshot coherently.

## Options considered

- Keep the existing precondition only. It safely prevents an invalid command from being accepted, but reports `no_pending_boundary` for both an unchanged no-choice snapshot and a caller that inspected stale state.
- Compare only Run revision. This misses choice-state transitions that increment `decision_state_version` alone.
- Add both coherent versions to `get_run` and an optional expected pair to resolve admission. This distinguishes stale inspection from an unchanged no-choice state while preserving clients that do not send a token.

## Decision

The MCP `get_run` projection returns `revision` and `decision_state_version` under the existing locked snapshot transaction, alongside `available_person_choice`. MCP callers may submit both values as `expected_revision` and `expected_decision_state_version` when resolving the next generic owner choice. Supplying only one, or a value that is not a non-negative integer, is invalid.

For a new token-bound generic resolve, the API compares both values against the Run row after acquiring the existing Run lock and before checking choice availability or creating a command. A mismatch returns HTTP 409 `stale_snapshot`; no durable command is created. A matching pair with no available owner choice retains the existing `no_pending_boundary` result. Existing clients may omit both fields and keep the existing locked availability check.

The expected pair is an admission precondition, not durable command payload. Generic resolve commands keep their empty payload so worker dispatch is unchanged. Command lookup by idempotency key occurs before validation: an accepted retry returns its original receipt after state changes. If transport outcome is ambiguous, clients keep the original key and exact token pair while the adapter reconciles. After a definite stale rejection, the caller refreshes `get_run` and may submit the new intent with a new key.

## Consequences

MCP clients can distinguish a stale snapshot from a coherent snapshot with no current choice and can ask the API to enforce the inspected boundary atomically. Legacy MCP and UI callers remain compatible. No migration or durable token storage is required.

The version pair is meaningful only because the projection and all relevant writers follow the Run-first locking protocol. Any future snapshot field used for admission must be returned from the same coherent projection and validated under the same lock. The token does not freeze simulation state beyond command admission and does not replace provider or worker fencing.
