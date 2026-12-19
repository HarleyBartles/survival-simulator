# ADR-0038: Claim provider work for an engine boundary

- Status: Accepted
- Date: 2026-12-12
- Supersedes: None
- Amends: [ADR-0003](0003-record-runs-for-replay-and-intervention.md)
- Amended by: [ADR-0057](0057-durable-provider-submission-history-and-ambiguous-recovery.md)

## Context

`advance_run` computes a deterministic engine boundary and may need external wording generation or interpretation before applying it. Two callers can compute the same completion from the same run revision and both invoke a provider before either wins the revision check. The later transaction prevents duplicate state changes, but it cannot prevent duplicate provider work. A process restart after a provider result has been obtained also needs a durable result to resume application without another call.

## Options considered

- Keep only the run revision check. This preserves existing storage, but duplicate provider work remains possible under overlapping advances.
- Hold a database transaction or row lock while calling the provider. This serializes callers but keeps a transaction open across unbounded external latency.
- Persist a unique per-run, per-source-revision claim and the completed provider-enriched engine result. This adds durable rows and leaves a claim in progress if a process stops during external work, but allows normal retries after the result is stored without repeating that work.

## Decision

For engine boundaries that may generate or interpret guest notices, create a unique provider-work record keyed by `(run, source_revision)` before calling the provider. Keep inference outside database transactions. A concurrent caller for the same revision fails with an in-progress result before calling a provider. After provider work completes, persist the enriched engine result before applying it. A later caller for that same source revision reuses the stored result. Applying the result remains guarded by the existing run revision transaction.

An interrupted claim without a completed result fails closed for that source revision; normal advances must not silently start a second provider call. An operator can authorize a retry with `retry_advance_provider_work` after confirming that no worker remains active. The command records the operator, reason, source revision and possible duplicate-call consequence in run history, then removes the incomplete claim so the next advance can repeat the call. This policy accepts at-least-once provider invocation after explicit recovery because provider calls are bounded wording/interpretation work with no simulation side effects; provider APIs do not share our database transaction.

## Consequences

- Concurrent advances cannot duplicate notice generation or interpretation for one run revision.
- A completed provider-enriched result survives process restart and can be applied without another provider call.
- Provider calls remain outside database transactions, preserving bounded lock duration.
- A process failure while provider work is still claimed requires explicit operator recovery. The operator must stop or confirm the old worker is no longer active. Recovery is auditable and may repeat an ambiguous provider call; automatic claim expiry is not used.
- Provider-work rows add run-scoped storage and need the same retention lifecycle as other run state.
