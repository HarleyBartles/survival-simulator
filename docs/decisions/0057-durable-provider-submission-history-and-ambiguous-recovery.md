# ADR-0057: Persist provider submissions and stop on ambiguous delivery

- Status: Accepted
- Date: 2026-12-19
- Supersedes: None
- Amends: [ADR-0003](0003-record-runs-for-replay-and-intervention.md), [ADR-0026](0026-local-system-one-with-hosted-jev-fallback.md), and [ADR-0038](0038-idempotent-boundary-provider-work.md)

## Context

Decision answers and boundary-work results are durable after they return, but the application cannot currently distinguish a provider request that was never started from one whose response was lost after possible delivery. Retrying an ambiguous local decision can duplicate the request and then send the same decision to hosted Jev. Notice boundary work has an explicit operator retry path, but its old claim is replaced, leaving no relational submission ledger for the possible duplicate. Stage 6 needs a source-backed application-side count and recovery status without storing prompts or provider content.

No application transaction can guarantee exactly-once delivery across an external HTTP request and the Run database. Provider-side idempotency keys and receipts are not consistently available. The application therefore needs a conservative write-ahead record that preserves uncertainty and supports replay from the saved application result.

## Options considered

- Keep the current mutable answer evidence and boundary result only. This preserves the existing schema but cannot account for every inference POST or identify a lost-response window.
- Store request and response bodies. This gives more debugging detail but expands privacy exposure, duplicates durable simulation evidence and still cannot prove remote receipt when a response is lost.
- Persist an allowlisted invocation and one write-ahead submission row per inference POST. This adds relational history and leaves conservative ambiguous rows after crashes, while keeping raw content out of the ledger.

## Decision

For v2 Runs created under provider-attempt contract version 1, persist one `ProviderInvocation` for each logical person-decision claim or notice boundary-work claim, and one `ProviderSubmission` for each inference HTTP POST. For v3 Runs created under contract version 2, use the same tables with exactly one `V3ChoiceRequest` source per invocation. A v3 choice invocation can contain a separately recorded person-presentation POST and D1 POST; both remain outside database transactions and each starts before its HTTP send. Each submission records its fenced owner generation. Historical Runs remain unversioned; do not infer complete attempt coverage from mutable provider evidence. A Run's version is assigned only after every applicable inference writer for that execution version uses this protocol.

Commit the invocation with the fenced source claim. Before each inference POST, commit a uniquely ordered `started` submission row. Keep network/model work outside database transactions. After a response or transport error, use the current RunRuntime fencing generation and source revision to compare-and-set the submission's terminal state. Persist a decision answer or provider-enriched boundary result in its existing authoritative transaction. If the owner is stale or a write fails, do not bypass the fence; leave the durable start unresolved for reconciliation.

Store only allowlisted task/provider/model codes, status, bounded error category, timestamps, elapsed time and bounded token usage. Never put prompts, packets, answers, raw responses, raw exception text, endpoints, headers, credentials or person identifiers in the attempt ledger or its aggregate. Keep requested provider separate from observed submission routes. The read-only profiler projection contains only allowlisted counts and aggregate usage; Run detail and person-history serializers do not expose submission rows. Replay consumes the saved decision answer or boundary result and makes no provider request.

The Run contract-version field accepts null (historical/unversioned), version 1 for v2 provider claims, or version 2 for v3 choice invocations. Version 1 sources are restricted to `DecisionRequest` and `AdvanceProviderWork`; version 2 sources are restricted to `V3ChoiceRequest`. A v3 invocation can move to a successor fence only before any D1 submission exists. A started scene send becomes ambiguous at takeover and is never repeated; a saved scene is reused. Once a D1 POST has started, the choice cannot be automatically resubmitted after owner loss. Foreign keys from attempt history restrict independent deletion of a source claim, invocation, submission, fallback link or retry authorization event. The existing full-run cleanup remains responsible for clearing these rows with their source Runs.

A received terminal HTTP response or received invalid content is known application evidence. Existing bounded retry or fallback may proceed after such a terminal response, with each POST recorded separately and hosted fallback linked to the known terminal local submission. A timeout, reset or other transport error after an inference POST may have reached the provider: record `ambiguous` and stop the automatic chain. Do not retry System One or Jev after an ambiguous decision POST, and do not fall back to Jev after an ambiguous local decision POST. Apply the same stop rule to notice generation and interpretation. A possible-delivery notice error fails the boundary-work claim rather than being saved as a completed paused result, so the existing ADR-0038 operator recovery remains available; known terminal notice failures may still produce the existing paused result.

Decision-call ambiguity has no automatic recovery in this decision. It remains failed and blocks another provider submission for that decision until a separately reviewed recovery design exists. For notice boundary work, preserve the prior failed claim and all submissions on an explicit ADR-0038 retry. After confirming that no worker remains active, the operator records their identity, reason, source revision and possible duplicate-call consequence. The retry creates a new source revision and invocation linked relationally to the prior invocation and authorization event. Count every prior and replacement POST; a reconciled authorized retry is reported as a protocol deviation. Never erase or reuse the old claim or its submission ordinals.

The reconciler is read-only. Missing, gapped, duplicate, malformed, stale-owner, inconsistent or unauthorized ambiguous history cannot yield verified coverage or a verified zero. A valid explicit boundary-work retry may yield `complete_with_deviation`; unresolved decision ambiguity remains `ambiguous`. The ledger is provenance and reconciliation evidence, not replay input and not proof of provider-side billing or receipt.

## Consequences

- A lost response conservatively counts as a possible submission and cannot silently cause another local or hosted call.
- Fencing protects write-ahead rows, terminal updates, and source answer/result persistence from stale RunRuntime owners.
- Provider attempts and ambiguity can be aggregated without publishing per-person keys or raw model content.
- Historical Runs retain null contract version and remain explicitly unversioned.
- An authorized ADR-0038 retry preserves an auditable chain but accepts possible duplicate notice work and requires all such calls to count against study budgets.
- The new tables and nullable Run version field are additive. Rollback stops creating version-1 Runs and interpreting their coverage, but retains attempt history for audit and recovery.
