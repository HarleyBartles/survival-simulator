# ADR-0027: Enforce event-scoped personal evidence identity

- Status: Accepted
- Date: 2026-12-11
- Supersedes: None
- Amends: [ADR-0019](0019-time-bounded-person-evidence.md), [ADR-0020](0020-person-specific-current-understanding.md)

## Context

The Evidence ledger records immutable, owner-scoped facts and may link each fact to the WorldEvent that caused the person to acquire it. Boundary retries and replay must not append the same fact twice for the same owner and source event. Application-level duplicate checks alone can race and do not protect the durable ledger from other writers.

Bootstrap and generated history may contain evidence with no live WorldEvent. Those source-less records remain valid and do not share an event-scoped idempotency identity. A partial unique index would express event-only uniqueness directly, but MySQL does not support conditional indexes. A regular unique key with a nullable event supports the required distinction because MySQL permits multiple NULL values in unique indexes.

## Options considered

- Check for duplicates in application code only. This is portable but cannot prevent concurrent writers from committing the same event-scoped fact.
- Put the evidence value or source label in the identity. This allows conflicting duplicate facts for one event, owner and predicate, weakening retry idempotency.
- Use a conditional unique constraint for non-null events. This expresses the intended scope but is not supported by the MySQL backend used by this project.
- Use a regular composite unique constraint over event, owner, subject kind, subject code and predicate, leaving event nullable. This enforces source-event identity in MySQL while permitting source-less history rows.

## Decision

For evidence with a source event, enforce uniqueness on `(event, owner, subject_kind, subject_code, predicate)`. A source event may therefore establish at most one value for a given fact key for a given owner; a second write for that identity fails at the database boundary even if its value or source differs. A different predicate or a different owner remains a distinct fact.

Keep `event` nullable. MySQL's unique-key semantics permit multiple rows with NULL in a key column, so this constraint intentionally does not deduplicate source-less bootstrap or generated evidence. Keep the evidence `run` field consistent with the event and owner through the existing transactional service checks; the composite key is not a substitute for cross-row run-scope validation.

Persist the constraint in Django model state and migrations. Keep the database as the final idempotency guard and test duplicate rejection against the actual configured MySQL backend, including preservation of the original row, allowance for a distinct fact on the same event, and allowance for repeated source-less history.

## Consequences

- Reprocessing an event cannot silently create multiple identical owner fact identities, including when concurrent writers race.
- The unique key prevents changing a fact's value in place by retry; correction remains a new explicitly linked evidence row under ADR-0020.
- Source-less evidence is not globally unique and requires any future deduplication policy to define its own identity.
- The constraint is backend-sensitive. Revisit the schema if the datastore changes or MySQL's nullable unique-key behavior changes; do not replace it with an application-only check without a new decision.

## References

- [MySQL 8.4 CREATE INDEX](https://dev.mysql.com/doc/refman/8.4/en/create-index.html) documents that a UNIQUE index permits multiple NULL values.
- [Django model constraints](https://docs.djangoproject.com/en/6.0/ref/models/constraints/) documents database-backed `UniqueConstraint` behavior.
- [Django model indexes](https://docs.djangoproject.com/en/6.0/ref/models/indexes/) documents that conditional indexes are ignored on MySQL and MariaDB.
- [Stage 7a.2a implementation plan](../../.agents/plans/version-two/07a2a-live-personal-activity-history.md) records the implementation and verification scope.
