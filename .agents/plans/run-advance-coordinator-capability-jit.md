# Run advance coordinator capability JIT

Status: active implementation slice, refreshed against exact `main@ef0b7f586bb07ee549c91729c43a06e80a55e497`. This JIT owns the Run-level advance phase sequence and its current behavior evidence. The broader [SimPy runtime plan](simpy-domain-operation-runtime-delivery-design.md) remains preserved through this slice; it describes related runtime and domain contracts but its source base and prior test-gap statement are historical. This slice does not edit the manager-owned repository decomposition plan or knot map.

## Goal and boundary

Give the Run domain a named advance coordinator while preserving `world.services.advance_run` as the compatibility/application entry point. The coordinator sequences the existing preflight and boundary preparation, replay/no-future-work outcomes, one SQL-owned persistence callback, and conservative post-commit reconciliation. The SQL persistence callback remains in `world.services` for this slice because it currently owns the explicit cross-domain transaction order and dynamically patched service compatibility names. Do not relocate `_apply_boundary`, domain operation implementations, event/decision policies, provider transport, or SQL row-write routines as part of this coordinator extraction.

Candidate module: `world/runs/advance_coordinator.py`. Keep its interface operation-specific and small. It may accept explicit callbacks for service-owned admission/preparation, no-future-work completion, transactional boundary application, and committed-runtime reconciliation. It must not become a service registry, generic workflow framework, event bus, or second runtime owner. Keep transaction context and its entry ordering visibly in the service-owned persistence callback. Preserve the public and internal `world.services.advance_run` import and all existing service patch targets.

## Current source path and owners

1. `world.run_runtime_worker.RunRuntimeWorker._execute` lazily reconstructs a missing runtime with `world.services.create_run_runtime`, then calls `world.services.advance_run` with command ID, owner, and fencing generation. Worker acknowledgement is outside the boundary transaction; on acknowledgement error it trusts only the exact durable command receipt and does not replay a committed advance.
2. The service entry reloads and checks Run provider-attempt ownership, lease, ruleset, paused/pending-boundary state and same-time action phase. `world.runtime.advance.prepare_advance_boundary` snapshots the warm runtime or SQL, advances one deterministic engine boundary, suppresses already-persisted passage replays, and handles fenced notice provider work outside the boundary transaction. Provider submission ambiguity and retry remain governed by ADR-0038/0057.
3. For a durable boundary, `world.services.advance_run` opens the Run-locked transaction, checks source revision and fence, applies `persist_advance_snapshot_state`, materializes ordered causal event rows, applies domain persistence operations, freezes decisions, and atomically completes the command receipt. The service also owns the explicit cross-domain operation order. `_apply_boundary` and domain operation implementations are out of scope.
4. After commit, `world.runtime.advance_delivery.reconcile_committed_advance_runtime` retains a warm runtime only when committed kitchen preparation facts can be delivered and reconciled. Decisions, preparation starts, revision mismatch, or uncertain delivery invalidate it. Failed pre-commit persistence also invalidates an already-advanced runtime. SQL reconstruction remains authoritative through `world.runtime.lifecycle.create_run_runtime_from_sql` and `world.runtime.snapshot.build_run_snapshot`.

## Contracts to preserve

- One fenced Run owner and one RunRuntime/SimPy environment. Preserve current Run lock, lease generation, source revision, ruleset, and command ID checks and their ordering.
- A committed boundary, ordered causal events, revision, domain SQL facts, and terminal RunCommand receipt remain atomic. Worker acknowledgement recovery reads the command-specific receipt rather than inferring commit from Run revision.
- Provider claims, pre-call checks, external requests, provider-attempt provenance, result writes and ambiguous outcomes retain their current boundaries. Never move provider/model calls into the SQL boundary transaction.
- Preserve event sequence and same-time phase ordering, D1 frozen-batch behavior, observation-window continuation, no-future-work completion, boundary replay suppression, and current service monkeypatch/import lookup contracts.
- Runtime delivery consumes committed SQL-derived kitchen facts only after commit. On failure or uncertainty, invalidate and reconstruct from SQL. Do not broaden delivery to other domains or remove existing invalidation.
- Do not claim process-level concurrency from sequential lease tests or private SimPy queue identity from semantic parity tests.

## Existing acceptance matrix at this base

Review these tests at their real fixture/transaction boundary before deciding whether an addition is needed. Keep them unless a demonstrably redundant assertion is subsumed by stronger behavior evidence. Do not add an import-shape/coordinator-call test.

| Required behavior | Current evidence |
| --- | --- |
| Successful persisted boundary plus post-commit delivery, duplicate delivery idempotency, rebuilt parity, and delivery-failure invalidation | `world.test_services.MealServicePersistenceTests.test_completed_preparation_refill_matches_rebuilt_runtime_outcome` exercises SQL-created slot refill, duplicate projection delivery, warm/rebuilt outcome parity, conflict rejection, and post-commit delivery failure/recovery. |
| Direct engine-advanced transaction rollback, runtime invalidation, and one successful reconstruction/retry | `world.test_services.MealServicePersistenceTests.test_meal_assignment_failure_rolls_back_advance_and_can_retry_once` reaches real meal assignment through `advance_run`, verifies SQL rollback and invalidated warm state, then reconstructs and retries once. |
| Worker transaction rollback of boundary and receipt together | `world.test_run_runtime_commands.RunCommandTests.test_boundary_and_command_receipt_roll_back_together_on_receipt_failure`. |
| Durable first receipt, lost post-commit acknowledgement, lease takeover, and a distinct queued command advancing from SQL reconstruction exactly once | `world.test_run_runtime_commands.RunCommandTests.test_worker_ack_failure_after_boundary_commit_does_not_advance_again_on_takeover`. On this base it already enqueues two commands and asserts the replacement worker's new generation, second revision/time/events, second receipt, and completion of the persisted second Activity. This supersedes the older plan's claim that the journey lacked resumed reconstruction. |
| Idempotent command admission/replay and payload conflict | `world.runs.tests.test_run_commands_api.RunCommandApiTests.test_advance_retry_returns_committed_receipt_before_current_state_validation`, `RunCommandApiTests.test_advance_endpoint_enqueues_idempotent_command_for_worker`, and `world.test_run_runtime_commands.RunCommandTests.test_duplicate_key_returns_one_durable_command_and_payload_mismatch_conflicts`. |
| Stale owner/fence rejection before provider work or SQL result persistence | `world.runs.tests.test_run_commands_api.RunCommandApiTests.test_stale_advance_owner_does_not_start_notice_provider_work`, `test_stale_owner_cannot_persist_advance_provider_result`, and command lease takeover/reclamation cases in `world.test_run_runtime_commands.RunCommandTests`. |
| Same-time ordering and event causality | `world.test_engine.ReconstructedSimPyTests.test_same_time_events_keep_simpy_queue_order` and `test_same_time_ordering_preserves_actor_and_destination_contracts_without_false_cycle` cover engine ordering; `world.test_services.MealServicePersistenceTests.test_same_time_shift_and_pressure_events_queue_one_decision_for_the_person` covers service projection of a same-time boundary. These are distinct synthetic-engine and SQL/service contracts. |
| SQL snapshot reconstruction parity and durable preparation continuation | `world.test_services.MealServicePersistenceTests.test_preparing_meal_survives_database_boundary_reconstruction` plus the post-commit refill journey above; engine-only reconstruction cases remain labeled as in-memory. |

## Implementation sequence and acceptance

1. Add `world/runs/advance_coordinator.py` with an explicit, typed, operation-specific coordination result and the smallest callback contract that represents the phases above. Keep callback exceptions and early outcomes observable. Capture the pre-prepare engine state and preserve the current rule: invalidate only if failed preparation advanced/closed the retained stream; invalidate after an attempted persistence failure; always discard after committed no-future-work completion; call reconciliation only after the persistence callback returns from its committed transaction.
2. Keep `world.services.advance_run` as the composition facade. Adapt its existing admission/preparation, no-future completion, transaction body and post-commit reconciliation into the coordinator contract without moving domain persistence or changing callback lookup/patch sites. Preserve existing keyword signature and response dictionaries. Make no schema, API, model, provider, event, decision or runtime-delivery behavior changes.
3. Use the current acceptance matrix as the required behavior check. Add or materially change a behavior test only if exact source/test review finds an uncovered requirement; name the gap in this plan and prove the test fails under a narrow mutation that reaches its intended assertion. Restore and verify the mutation is absent. If no genuine gap exists, add no test and report the existing evidence instead.
4. Run the focused command/advance/runtime persistence group and the repository hook's applicable validation. Before handoff, obtain fresh exact-diff review and run `git diff --check`. A test setup or dependency failure is not behavior evidence.

## Stop conditions and review focus

Stop and report the exact caller, patch target, or call order if a coordinator seam requires moving another owner's domain contract, changing Run lock/transaction scope, changing receipt/provider boundaries, or adding a generic callback framework. Do not change same-time semantics to ease extraction. No live Run, provider/model request, product behavior change, migration, or work in `world/services.py::_apply_boundary` is authorized here.

Review focus:

- The service facade and worker still traverse precisely one prepare/commit/reconcile path, including replay and no-future-work exits.
- The transaction callback cannot return a “committed” coordination result before the atomic boundary and command receipt transaction exits successfully.
- A persistence exception cannot leave an advanced retained runtime marked current; a failed preflight that did not advance it must not discard a valid runtime unnecessarily.
- Runtime delivery and duplicate replay remain post-commit, fenced, and idempotent; uncertain delivery keeps the conservative rebuild path.
- Current tests continue to exercise real SQL/service/worker paths where claimed; no new test is tautological or coupled only to the coordinator's call shape.

Execution strategy: native inline implementation and exact focused review. The interface and service callback are tightly coupled and must be reviewed as one change; splitting helper-sized tasks across agents would add context transfer without independent acceptance value.
