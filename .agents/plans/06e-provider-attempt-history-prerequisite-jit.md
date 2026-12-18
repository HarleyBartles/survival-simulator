# Stage 6 provider attempt history prerequisite JIT

Status: plan-only prerequisite refreshed against exact current `main@a395df1a88d4733991a42bc564b215c41c173353`. PR #339 extracted a pure route helper; PR #340 added versioned scenario identity on new Runs and in create/detail responses; PR #342 updated Stage 3 JITs/tests; PR #343 extracted typed staff schedule-fit checks from rules/services but did not change provider-attempt storage, provider claim/retry logic, or scenario schedule definitions. Scenario-manifest binding is a separate profiler-envelope follow-up in the parent plan. Current persisted evidence still cannot provide complete per-Run attempt counts. This document specifies the missing durable contract for separate product/API/schema review. It authorizes no implementation, migration, Run, study arm, provider/model call, or capacity-study execution.

## Finding and boundary

The [Stage 6 profiler and per-Run evidence interface plan](06e-profiler-evidence-interface-jit.md) requires source-backed provider identity and complete success, error and fallback attempt accounting before any study arm. The preceding [Run provenance and immutable envelope JIT](06e-run-provenance-envelope-jit.md), delivered in PR #338, explicitly deferred this work and says to stop if existing evidence cannot prove the automatic-retry boundary. Source inspection at the exact base confirms that stop condition.

`DecisionRequest` is unique per boundary/person and stores `attempt_count` plus one mutable `provider_evidence` JSON object. `_claim_decision` increments the count before invocation. `_resolve_one` later replaces `provider_evidence` with the current invocation's typed result. A failed request can be resolved again, and an expired `CLAIMED` request can be reclaimed. If a process stops after the external call begins but before result persistence, the row can remain `CLAIMED`; after lease expiry another invocation can replace any prior evidence. Thus `attempt_count` signals that more than one claim occurred, but does not identify each invocation's provider, outcome, fallback position, or completion. The current row cannot distinguish a never-started stale claim from an externally completed call whose result was not persisted.

The normal provider chain emits typed `DecisionProviderEvidence` with ordered `ProviderAttempt` entries and a winner, but this describes only the evidence attached to the current persisted decision. `_provider_success_evidence` can synthesize one success attempt when supplied evidence fails validation; `_provider_failure_evidence` can synthesize one provider failure entry when typed failure evidence is absent. Invalid frozen packets are converted to a failure path before `_choose_provider`, so such a synthetic attempt is not proof of an external invocation. Jev's internal transport retries are summarized by the adapter as one provider-layer attempt and are not an HTTP-send count. These distinctions prevent treating every serialized entry as a complete transport-call ledger.

The current model therefore cannot establish a complete, immutable sequence or prove that an ambiguous provider invocation was not repeated. Do not add profiler-side counting, infer exact calls from `attempt_count`, or count the bounded fallback log/pulse metrics as authoritative. No safe source-only implementation seam exists for the assigned exact reconciliation contract. Stop here pending a separately reviewed history contract.

## Required follow-up contract

Before schema/API implementation, reconcile this prerequisite with ADR-0026's durable attempt/winner requirement, ADR-0038's explicit operator-authorized retry after an ambiguous boundary-provider claim, ADR-0003's replay/recovery rules, and the Stage 6 study's stricter no-automatic-retry rule. ADR-0038 governs advance-boundary provider work and explicitly allows an operator-authorized retry after confirming no worker remains active; Stage 6 must not silently reinterpret that recovery protocol. The user resolved this policy on 2026-12-18: apply ADR-0038, allowing an explicit operator-authorized retry only after confirming no worker remains active, with operator, reason, source revision and possible duplicate-call consequence recorded. Automatic retries remain prohibited. Study-specific protocols may classify an authorized retry as a deviation and must reconcile each invocation separately.

The accepted contract must provide, for every Run and decision invocation:

- A stable invocation identity and monotonic order within the decision, linked to the exact Run and boundary/decision without exporting person identifiers into the external aggregate envelope.
- A durable invocation-start/claim record written before external work, and a terminal outcome record for success, provider error, fallback, timeout, cancellation, or unresolved interruption. A process loss after start remains explicitly `ambiguous`/`incomplete`; it must never disappear or become zero.
- The requested route, each typed provider-layer attempt in order, provider/model identity, outcome, error category, fallback relation, winning route, and whether the result was persisted/applied. Preserve the source distinction between provider-layer attempts and nested HTTP retries; do not claim transport sends unless those are recorded independently.
- Atomic append-only semantics or an equivalent compare-and-set/uniqueness guarantee that prevents a retry from overwriting a previous invocation. Replays read recorded evidence and never call a provider again. Any repeated invocation requires an explicit policy and durable authorization record; ambiguous invocations fail closed by default.
- Run-scoped reconciliation that proves complete coverage of all decision invocations, including decisions with no valid typed evidence. A verified zero requires complete decision coverage and no invocation records. Missing rows, gaps, malformed evidence, duplicate order/identity, nonterminal started records, or mismatched Run links yield `incomplete`/`ambiguous`, never zero.
- An aggregate-only projection suitable for the external envelope: counts by actual provider/model category, success/error/fallback/ambiguous status and coverage. Do not persist or export names, person codes, database IDs, prompts, packets, choices, answers, or raw provider content in that envelope.

The follow-up design review must compare storage and transaction approaches against existing models, Run lifecycle, claim/fencing behavior, replay and cleanup, and prove concurrency/recovery semantics. Candidate mechanisms may include a dedicated append-only attempt model or an equivalent immutable invocation ledger; selection belongs to that reviewed design, not this prerequisite. Do not extend `DecisionRequest.provider_evidence` as a mutable list without demonstrating concurrent append, uniqueness, and atomic crash behavior.

## Evidence to collect in the implementation JIT after decision

After the resolved retry policy and storage contract are accepted, a new implementation JIT must refresh from exact main and inspect current provider adapters, `DecisionRequest` claim/retry paths, RunRuntime lease/fencing, serializers/privacy boundaries, migrations, migrations tests, and the focused provider/service/API tests. It must define a finite implementation slice and acceptance tests that prove behavior rather than code shape:

1. Success and typed provider fallback create ordered invocation/attempt evidence; aggregate projection reports each category and identifies the winner.
2. Provider error and process interruption after invocation start remain visible as error or ambiguous; interruption cannot be reported as success, missing, or zero.
3. A repeated resolve cannot erase earlier evidence. Any permitted retry is explicitly authorized and separately represented; an ambiguous unresolved invocation is not retried automatically.
4. Concurrent claims produce one provider invocation, or a clear fail-closed result before any duplicate external work.
5. Reconciliation rejects wrong-Run, duplicate, missing, malformed, nonterminal, and inconsistent invocation evidence; verified zero requires complete source coverage.
6. Reconciliation and saved envelope output contain only aggregate categories and no person identity or private decision/provider payload.
7. Replay consumes persisted answers and attempt history without a provider/model call.

Tests must include transaction/concurrency and crash-window behavior where supported by the project's test backend, plus a red-before-fix behavioral proof for the exact overwrite/ambiguity gap. Synthetic fixtures are sufficient for profiler aggregation; no study Run or provider/model execution is authorized by this plan.

## Sequence, dependencies, and stop gates

1. Carry the resolved ADR-0038 retry policy into a fresh exact-main implementation JIT before changing schema or retry behavior.
2. Write a fresh exact-main implementation JIT for the accepted storage and retry contract and obtain independent plan review.
3. Implement durable append-only attempt history and truthful reconciliation as its own reviewed source/schema slice. Keep provider identity expectation separate from verified runtime identity; current typed evidence does not establish server/model/tokenizer runtime pins by itself.
4. Only after the history contract is merged, deliver the profiler's aggregate-only per-Run provider/attempt receipt and verify that incomplete coverage blocks the external envelope.
5. Aggregate meal/housekeeping artifact linkage remains a separate Stage 6 slice. No prerequisite here clears Reception, source-pin, profile identity, outcome, budget, or other gates.

Stop and return for product/ADR triage if the required history cannot be made durable without an unreviewed contract change, or if implementation evidence conflicts with the resolved ADR-0038 policy. Preserve all current Run/API/domain semantics until the implementation contract is accepted.

## Source and decision references

- [Stage 6 profiler and per-Run evidence interface plan](06e-profiler-evidence-interface-jit.md), [roster-first capacity study plan](06e-roster-first-capacity-study-jit.md), [Run provenance and immutable envelope JIT](06e-run-provenance-envelope-jit.md), and [Stage 6 roadmap](../roadmaps/version-two/roadmap.md).
- [ADR index](../../docs/decisions/README.md), [ADR-0003](../../docs/decisions/0003-record-runs-for-replay-and-intervention.md), [ADR-0026](../../docs/decisions/0026-local-system-one-with-hosted-jev-fallback.md), and [ADR-0038](../../docs/decisions/0038-idempotent-boundary-provider-work.md).
- Exact-base source reviewed: `world/models.py::DecisionRequest` and `Run.scenario_manifest`, `world/provider_catalog.py::DecisionProviderEvidence`/`ProviderAttempt`, `world/services.py::_claim_decision`, `_provider_success_evidence`, `_provider_failure_evidence`, `_resolve_one`, `resolve_decisions`, `serialize_run`, `world/provider_diagnostics.py`, `world/scenario_manifest.py`, and the Stage 6 profiler/parent plans at `a395df1a88d4733991a42bc564b215c41c173353`. PR #343 changes staff schedule-fit call sites only, with no relevant provider-attempt storage/claim impact.
