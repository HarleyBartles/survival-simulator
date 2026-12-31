# ADR-0076: Keep v3 Run creation defaults and validation in the API

- Status: Accepted
- Date: 2026-12-25
- Supersedes: None
- Amends: [ADR-0072](0072-idempotent-local-mcp-run-creation.md)
- Amended by: [ADR-0097](0097-v3-multi-slot-cooking.md)

## Context

The browser and local MCP both create the same v3 Run through the API. Requiring complete effective settings makes each caller resolve defaults and validate against a separate setup response. That duplicates product policy, makes callers drift when defaults change, and complicates retries after a lost response. A retry must return the original Run and its saved effective settings even if current defaults have changed.

## Options considered

- Keep full effective configuration in every request and require each adapter to resolve setup defaults. This keeps the API payload complete but duplicates default policy and validation across clients.
- Accept partial caller intent and resolve defaults in the API. This centralizes policy and lets the API persist the effective configuration, while requiring idempotency to distinguish intent from resolved values.

## Decision

The v3 creation API accepts optional start, settings, and provider overrides. It validates explicit values, resolves omitted values from API-owned defaults, persists the effective configuration, and returns it. The browser may display setup defaults but sends only explicit overrides. MCP creation sends typed optional arguments through without fetching setup catalogs or independently resolving defaults.

For keyed requests, the API fingerprints normalized explicit intent with a versioned domain separator so new intent fingerprints cannot be mistaken for legacy effective-configuration fingerprints. It checks an existing key against that intent before consulting current defaults. A matching retry returns the original persisted Run and effective configuration; changed intent conflicts. Omitted seed values generate a seed once, which is stored on the Run. Existing keys with the prior unversioned effective-configuration fingerprint remain matchable using their persisted configuration. Reconciliation uses the same matching rule.

Run creation persists initial state only. It does not start or advance a Run, resolve decisions, or call a provider. The response includes the persisted Run identity and effective configuration.

## Consequences

- Default changes do not cause a same-intent retry to create a duplicate Run or silently change its configuration.
- API callers can provide only the values they intend to override, while the API remains the source of validation and defaults.
- The API retains compatibility for existing idempotency keys using the previous effective-configuration fingerprint.
- Setup remains useful for UI presentation, but callers do not need a setup round trip to create a Run.
- New settings and start inputs must be added to the API contract and catalog; client schemas can remain stable when defaults change.
