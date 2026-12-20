# Repository source and test decomposition plan

## Purpose and current base

This is the manager-owned source ownership map for the domain-oriented decomposition. Current base: merged `main@5b5073f0bb10468a47caaa887c6f0dc1d7960b09` (PR #363). The user asked that the sessions pause after their current handoffs so the workflow can be regrouped; no new worker slice is assigned by this plan.

The goal is a single installed Django application organized into Python domain packages. A package owns its domain views, local `urls.py`, services, queries/projections, serializers and behavior-focused tests where those responsibilities exist. `config.urls` composes package URLconfs under stable external prefixes. Internal route construction, including redirects, uses namespaced `reverse()`. Views call domain application interfaces directly. Do not add per-domain Django apps, a central views/URL/service registry, or one catch-all `tests.py`.

This plan is subordinate to the V2 roadmap, accepted ADRs and simulation invariants. It coordinates source ownership and remaining knots; it does not independently authorize behavior, schema, provider, model or runtime changes. Each future behavior change needs the repository-required current-base plan/review and authorization.

## Current domain ownership map

| Concern | Current package owner | Boundary and remaining question |
| --- | --- | --- |
| Run HTTP and projections | `world/runs/` | Run routes, setup/detail projections and focused endpoint tests live together. Run creation and `advance_run` remain transaction, revision/fence, event-sequence and command-receipt coordinators. |
| Person and history | `world/people/`, `world/history/` | Person-facing endpoints, person knowledge and history routes/queries/payloads are package-owned; history and person response composition remain distinct. |
| Scenario setup and bootstrap | `world/scenarios/` plus `world/scenario.py` | Catalog, manifest, bootstrap inputs/state/choices/facts and package endpoints are separated. `world.scenario` retains the transaction-owning constructor and final persistence assembly. The capacity-study matched-seed guest/staff bootstrap boundary is implemented under ADR-0055; this is not study evidence or authorization. |
| Restaurant and kitchen | `world/restaurant/`, `world/kitchen/` | Domain-specific party, table, meal and preparation lifecycle work is separated. Persisted preparation results and slot refill are kitchen-owned; the Run coordinator retains transaction and causal sequencing. |
| Reception and housekeeping | `world/reception/`, `world/housekeeping/` | Inquiry, queue, service, accommodation, visit and demand rules are domain-owned. Coordinator-owned Run transaction and shared advance ordering stay outside them. Housekeeping active-cleaning rollover continuity remains future behavior; pause/release/failure and second-rollover meaning need a separate decision. |
| Staff work and notices | `world/staff_work/`, `world/notices/` | Cross-domain staff eligibility/choice and notice distribution/observation operations are package-owned with explicit caller inputs and compatibility surfaces during migration. |
| Runtime and shared engine | `world/runtime/`, `world/engine.py` | Runtime lifecycle, boundary operations and committed kitchen projection have explicit owners. One Run-owned runtime and one shared SimPy environment remain; the engine process graph is cohesive because domain processes share timing and ordering. |
| Compatibility and orchestration | `world/services.py` | This remains a temporary compatibility facade and the owner of Run/Boundary coordination where its public operations still live. At merged base it is 3,656 lines with 82 top-level functions, down from the historical 9,789-line inventory. Continue by cohesive responsibilities with caller-supplied collaborators, preserving transaction/fence/order and patch compatibility until a reviewed removal slice proves it safe. |

The map records ownership, not a target line count. Keep cohesive files even when large. Source maps, exact-head receipts, review state and test transcripts belong in owner cards or scratch, not in this shared plan.

## Runtime and operation contract

SQL facts remain durable authority. Domain packages define operation meaning and consume explicit inputs. The Run coordinator owns locks, transaction, revision/fence, event sequence, command completion and delivery timing. The single Run-owned `EngineRuntime`/SimPy environment is a disposable projection and can be invalidated and reconstructed from SQL. ADR-0058 governs this direction.

PR #362 delivered typed kitchen preparation projection and idempotent post-commit reconciliation, with conservative invalidation for uncovered transitions. PR #363 delivered owner/fence validation, reception delivery/expiry boundaries, runtime close-on-advance-failure handling and the kitchen delivery follow-up. The two earlier runtime hypotheses were reproduced and addressed: slot-refill-created active preparations could diverge from a warm retained engine, and direct `advance_run` SQL failure could leave an advanced runtime usable. The new capability is covered by warm/rebuild, duplicate-delivery, rollback, delivery-failure, stale-revision/fence and recovery cases. The remaining `stream.close()`-raises-while-preserving-the-original-error case is a potential test coverage gap, not a reproduced behavior defect; it is routed to the retained runtime plan.

Do not remove conservative invalidation or reconstruction based only on successful kitchen delivery. Any future transition must either deliver all committed facts idempotently after commit or preserve invalidation. Keep kitchen preparation attempts/slots/timers distinct from housekeeping demand/visit/activity state; compare concrete lifecycles before proposing shared SimPy infrastructure.

The accepted active-cleaning rollover direction is to carry same-owner cleaning only when its linked service-stage Activity is running at the 06:00 evaluation, preserve its deadline, and avoid generating a duplicate room obligation for that rollover. Completion counts on completion day, exact-boundary completion suppresses replacement, and the following daily evaluation uses existing demand rules. Pause, release, failure, owner change and a second 06:00 while work remains open are unresolved; keep these questions visible in the housekeeping capability plan before implementation expands.

## Remaining decomposition and stop conditions

- `world.services` is still the largest compatibility/coordinator surface. Resume only after the user regroups the sessions; select a substantial capability, not another chain of helper JITs. Preserve real Run/Boundary ownership and align source, behavior tests and package interfaces in one capability-sized plan.
- Keep `world/engine.py` cohesive while SimPy processes share environment time, wakeups, mutable generators and event ordering. Reopen only for a typed boundary that can preserve those shared semantics and has observable behavior/recovery acceptance.
- Model definitions remain in the single `world` Django app. A later `world/models/` package is a serialized repository-wide change because model discovery, app labels, migrations and import identity must move together. No model move is currently authorized.
- Keep stable package-local views and URLconfs. Remove legacy facades only after import, reverse-name, caller and patch-target scans plus affected behavior checks.
- Study execution, provider/model calls, Run creation and preserved evidence remain governed by their own current plans and authorizations; implementation evidence is not study evidence.

## Plan and integration custody

Use one capability-sized tracked plan when the work is substantive. Put helper extraction/test moves inside it. Keep transient source maps, commit/base/head receipts, reviews and test transcripts in the owner card or scratch. The manager owns this parent and refreshes it at meaningful integration/main-cut checkpoints; owners update source and genuinely necessary capability plans.

For the explicitly manager-owned rolling accumulation, owners normally branch from current `main` and deliver clean, independently reviewed commit chains with relevant local evidence. A concrete dependency may justify a branch from the accumulation head. The manager serially integrates and resolves ordinary disjoint conflicts, inspects actual intervening deltas, runs the combined review and hosted gate, then cuts a coherent green checkpoint to `main` without waiting for unrelated batches. A JIT's recorded base alone does not expire valid evidence; changed behavior, contract, ownership or test meaning requires fresh affected review and validation. See the canonical [PR testing and integration policy](../docs/collaboration/pr-testing-and-integration.md).

At a substantive successor checkpoint, classify plans against the exact merged base and full scope. Preserve active, mixed, uncertain and authorized future work. Retire completed artifacts only after durable outcomes are promoted, the base contains both artifacts and promoted content, and all indexes and inbound links are cleaned. Git history preserves provenance; completed helper-sized plans and stale JIT links do not remain as a second status system. The canonical [plan custody policy](README.md) governs.