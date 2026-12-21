# Run Advance Persistence Capability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task.

**Goal:** Move the durable cross-domain projection orchestration for one prepared Run boundary into a typed `world.runs` capability without changing ordering, domain ownership, transaction scope, or observable behavior.

**Architecture:** `world.runs.advance_persistence` receives an immutable, typed projection context and the locked Run from `world.runs.advance_coordinator`. It applies the existing snapshot, ordered event/domain persistence, decision-freeze and runtime-projection preparation sequence inside the caller-owned UOW, then returns a typed persistence result. `world.services.advance_run` remains the compatibility/application entry point and provides call-time service hooks; the coordinator retains locking, revision/fence checks, command receipt, commit, and post-commit runtime disposition.

**Tech Stack:** Python 3.12, Django ORM transactions, typed dataclasses and Protocols, existing RunRuntime and domain packages.

**Spec:** [ADR-0053](../../docs/decisions/0053-run-owned-simpy-runtime.md), [ADR-0058](../../docs/decisions/0058-domain-owned-operations-in-run-simpy-runtime.md), and the current [SimPy operation/runtime plan](simpy-domain-operation-runtime-delivery-design.md).

**Execution Strategy:** `manual` - the single 500-line projection body is tightly ordered, shares one Run transaction and has service-module patch contracts. Keeping one owner in one implementation/review cycle reduces context transfer and makes it easier to compare the exact sequence. A fresh read-only reviewer checks the exact plan before source work and the frozen source diff after validation.

## Global Constraints

- Exact source-audit base: `main@dac261353ea14ed429ebdbff25a192836add77e9`. Main advanced to `57d153db5cc6e9171cda55598f587bc71c67563c` in merged PR #373 with six docs/map files only; the manager confirmed no source overlap, so this branch remains based on dac261. Current rolling integration target is manager-owned draft PR #374.
- Keep Run lock/UOW, revision and lease-fence checks, command receipt, transaction commit, and post-commit runtime disposition in `world.runs.advance_coordinator`.
- Do not edit `_apply_boundary`, domain operation implementations, schema, API, provider transport, runtime delivery policy, the manager parent plan, or shared knot map.
- Preserve every persistence statement's order, event sequence and causal references; retain one Run-owned SimPy runtime and SQL as durable authority.
- Preserve existing `world.services.advance_run` imports and call-time patch targets.
- No live Run, provider, or model work. Owner-isolated bounded Django tests and their exact helper cleanup are in scope.

## Review Focus

- A moved write runs outside the existing coordinator-owned UOW or changes lock, revision, fence, receipt, or commit ordering.
- Event sequence or causal links change when event materialization and later domain projections are moved.
- Call-time patches to `world.services` collaborators stop affecting the projection path.
- Observation-window pause, decision-freeze, meal-start delivery, or reconstruction branches return a changed coordinator disposition.
- The new `world.runs` boundary imports service orchestration or becomes a generic registry/framework instead of a concrete advance capability.

---

## Exact source map and capability boundary

The source base has `world.runs.advance_coordinator.coordinate_prepared_advance`. For a normal boundary, it constructs `RunOperationContext(operation="advance")`, enters `run_unit_of_work`, validates captured revision and the current lease generation under the Run lock, invokes `persist_boundary(current_run)`, writes the command receipt in the same transaction, and then commits. After commit it either invalidates or calls `reconcile_committed_advance_runtime`. Keep this sequence unchanged.

`world.services.advance_run` still owns admission and preparation: provider-attempt/lease/ruleset checks, pending-boundary and action-phase checks, and `prepare_advance_boundary`. Its nested `persist_boundary` spans current source lines 3051-3551 and is the candidate. It reads ten outer values: `outcome` fields, `catalog`, the pre-advance simulation time (`run.simulation_time`), `runtime is not None`, `owner_id`, and `fencing_generation`. `AdvanceBoundaryOutcome` already carries the prepared result, engine snapshot, source revision, notice state, arrivals/activity snapshots, and person locations; do not duplicate those fields in another untyped dictionary.

The persistence order at this base is:

1. Persist the SQL snapshot through `world.runtime.advance_persistence.persist_advance_snapshot_state`, then materialize the ordered event projection through `world.runtime.advance_events.materialize_advance_events`.
2. Validate and fill causal references against same-boundary or already-durable event sequences; reconcile door state; bulk-create boundary events; persist exposure candidates, notice distributions and observations; apply staff-room expiries.
3. For observation-window termination, persist pause and coverage/history cursors and return the current invalidate-runtime outcome. Do not freeze decisions on this branch.
4. Persist offer and party-meal transitions, injected reception inquiries, reception arrival/queue/service/response outcomes, notice reads/posts, and Head Chef report evidence in their current order.
5. Persist restaurant meal orders, preparation starts/assignments/completions, housekeeping visit boundary outcomes, and owner activity experiences; repair task causal references and bulk-update tasks.
6. Create/reconcile cook and housekeeping demand, calculate affected owners, freeze the next decision boundary, update history/coverage cursors, count persisted engine events, and prepare the optional committed kitchen projection used by the coordinator.

No-future-work terminalization happens in `world.runtime.advance_completion` through the coordinator's separate callback; it is not part of the moved projection function. Provider work is prepared before this callback and remains outside the SQL boundary transaction.

## Concrete typed interface

Create `world/runs/advance_persistence.py` with:

- Frozen `AdvancePersistenceContext` fields: `outcome: AdvanceBoundaryOutcome`, `domain_catalog: DomainCatalog`, `pre_advance_simulation_time: int`, `has_retained_runtime: bool`, `owner_id: UUID | None`, and `fencing_generation: int | None`.
- `AdvancePersistenceServiceHooks`, a narrowly named `Protocol` for the 22 service-defined collaborators currently called inside the body: `_advance_person_history_watermark`, `_apply_meal_preparation_boundary`, `_eligible_staff_codes`, `_ensure_front_reception_service_task`, `_ensure_housekeeping_work`, `_ensure_meal_work`, `_finalize_physical_candidate_coverage_cursor`, `_finish_staff_room_coallocation`, `_finish_staff_room_time_share`, `_latest_restaurant_entrance_sign_event`, `_meal_occurrence_bounds`, `_persist_manager_notice_distributions`, `_persist_physical_exposure_candidates`, `_queue_staff_room_coallocation`, `_queue_staff_room_time_share`, `_reception_desk_appears_unavailable`, `_record_activity_experiences`, `_record_guest_notice_read_history`, `_record_notice_exposure_candidates`, `_record_typed_notice_observations`, `create_room_visit_request`, and `freeze_decisions`. Give each hook an explicit named member; do not use a string-key registry or dynamic `getattr` dispatcher. Use the narrow callable return types available from current owners and `Any` only where the legacy result is genuinely heterogeneous.
- Frozen `AdvancePersistenceResult` fields equivalent to the current coordinator outcome: response dict, new decision count, meal-preparation-started flag, optional `CommittedKitchenPreparationProjection`, and invalidate-runtime flag. Move the current outcome type from the coordinator into this capability; keep field meanings unchanged.
- `persist_advance_projection(current_run: Run, context: AdvancePersistenceContext, hooks: AdvancePersistenceServiceHooks) -> AdvancePersistenceResult`. It must not open/close a transaction, lock a Run, write the command receipt, commit, call a provider, mutate a retained runtime, or change any domain operation policy.

`world.services.advance_run` constructs the context after preparation and passes a structural view of its own module as `hooks`. Attribute lookup remains against the module at call time, preserving current patched aliases. The current test source has direct service-module patch contracts for `freeze_decisions`, `_record_typed_notice_observations`, `_queue_staff_room_time_share`, and `_finish_staff_room_coallocation`; the `Evidence`/`WorldEvent` patches target the same Django model managers, not service function dispatch. Keep model operations imported from their actual model owner. Functions already owned by a domain/runtime package should be imported from that owner in the capability; do not move their implementations or make the capability import `world.services`.

`world.runs.advance_coordinator` consumes `AdvancePersistenceResult` and retains every current UOW, receipt and runtime call. `world.services.advance_run` keeps a small callback closure to pass the locked `current_run` and the immutable prepared context. Do not add a second callback registry or a general transaction/workflow abstraction.

## Existing behavior evidence

Retain and rerun the behavior tests; do not add import-shape or change-detector tests. Add a test only if the source audit demonstrates a genuine behavior gap. Any new or materially changed negative test must fail under a targeted mutation for the stated behavior, with the mutation restored.

| Contract | Current behavior evidence |
| --- | --- |
| Snapshot/event ordering, causal links and same-time projection | `world.test_services.MealServicePersistenceTests.test_meal_window_close_links_each_waiter_failure_to_shared_close`; `world.test_services.LockedDoorPersistenceTests.test_scenario_lock_sign_and_owner_failure_persist_as_separate_causal_facts`; `world.test_services.BoundaryRecoveryTests.test_same_time_shift_and_pressure_events_queue_one_decision_for_the_person`. |
| Meal persistence, commit delivery, duplicate delivery, rollback/retry and SQL rebuild | `world.test_services.MealServicePersistenceTests.test_completed_preparation_refill_matches_rebuilt_runtime_outcome`, `test_meal_assignment_failure_rolls_back_advance_and_can_retry_once`, `test_preparing_meal_survives_database_boundary_reconstruction`. |
| Reception queue/service/timeout and delivery projection | `world.reception.test_service.ReceptionServiceJourneyTests.test_seeded_inquiry_reaches_queue_service_and_owner_delivery`, `test_patience_deadline_persists_timeout_without_resolving_the_question`, `test_service_completes_at_break_start_before_transition_and_delivers_no_update`. |
| Housekeeping arrival, visit and cleaning outcomes through boundary persistence | `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests.test_simpy_room_arrival_freezes_only_the_present_guests_before_cleaning`, `test_room_visit_boundary_failure_rolls_back_earlier_responses_and_events`, `test_all_room_occupants_allow_then_reconstructed_cleaning_completes_once`. |
| Decision freezing, atomic failure, worker receipt/replay and fence | `world.test_services.StaffWorkOpportunityTests.test_state_and_events_roll_back_when_decision_freezing_fails`; `world.test_run_runtime_commands.RunCommandTests.test_boundary_and_command_receipt_roll_back_together_on_receipt_failure`, `test_worker_ack_failure_after_boundary_commit_does_not_advance_again_on_takeover`; `world.runs.tests.test_run_commands_api.RunCommandApiTests.test_advance_retry_returns_committed_receipt_before_current_state_validation`, `test_stale_advance_owner_does_not_start_notice_provider_work`. |

The plan's focused validation command is the joined list above plus the complete owning classes `world.test_services.MealServicePersistenceTests`, `world.test_services.PhysicalExposureCandidatePersistenceTests`, `world.test_services.EventEvidenceIdentityTests`, `world.test_services.LockedDoorPersistenceTests`, `world.test_services.BoundaryRecoveryTests`, `world.test_services.PersonalActivityExperienceTests`, `world.test_services.StaffWorkOpportunityTests`, `world.reception.test_service.ReceptionServiceJourneyTests`, `world.reception.test_service.ReceptionPersistenceContractTests`, `world.housekeeping.tests.test_room_visit_lifecycle`, `world.housekeeping.tests.test_demand_lifecycle`, `world.test_run_runtime_commands.RunCommandTests`, and `world.runs.tests.test_run_commands_api.RunCommandApiTests`, executed serially with the owner helper and `--keepdb`. Also run Django system check and `git diff --check`. Do not run the full local gate merely for this refactor; manager owns required combined hosted checks on #374.

## Completed-artifact custody at successor start

| Artifact | Exact-base evidence and disposition |
| --- | --- |
| `.agents/plans/run-advance-coordinator-capability-jit.md` | Its coordinator scope is implemented in the `dac261...` source base, and `git grep` finds no inbound references there. Manager commit `d897c1a68b7ada8439d7148ae2dbdcc9e21830da` deleted it on rolling PR #373, now merged at `57d153db`. Treat that manager-owned deletion as the retirement; do not duplicate or revert it in this owner branch. |
| `.agents/plans/simpy-domain-operation-runtime-delivery-design.md` | Retain. It is the current capability-sized architecture/test-evidence plan for the shared Run runtime and has ongoing broader scope beyond durable projection orchestration. |
| `.agents/plans/world-runtime-committed-kitchen-delivery-jit.md` | The successor manager checkpoint retires this completed slice after promoting its kitchen delivery, failure-close and recovery constraints into the SimPy capability plan and confirming there are no inbound links. The advance-persistence extraction preserves those contracts and remains on the same owner branch. |
| `.agents/plans/stage7-long-lived-runruntime.md` and `.agents/plans/07f-simpy-shared-resource-mapping-sequence.md` | Retain as historical/forward planning inputs; this projection boundary does not complete their full scope or remove their useful roadmap context. |

The manager-owned `repository-source-decomposition-plan.md` and shared knot map are not part of this owner diff. No other completed plan is retired unless its entire scope, durable promotion, and inbound-link cleanup are verified in this successor review.

## Execution tasks

### Task 1: Review and preserve the current cross-domain contract

**Files:** Read `world/services.py::advance_run`, `world/runs/advance_coordinator.py`, all direct domain/runtime callees named above, and the listed test classes. Modify only `.agents/plans/run-advance-persistence-capability-jit.md` before source edits.

- [ ] Confirm callback boundaries, the 22 service-owned hooks, exact current test patch targets, and the six persistence phases against `dac261...`.
- [ ] Confirm the custody table and links against base, including the manager-owned deletion at `d897c1a`.
- [ ] Obtain fresh exact-plan review before changing production source; fix all findings and re-review the corrected plan.

### Task 2: Move the orchestration behind the typed Run capability

**Files:** Create `world/runs/advance_persistence.py`; modify `world/services.py` and `world/runs/advance_coordinator.py`. Do not edit domain operation implementations.

- [ ] Move the existing outcome data type into `world.runs.advance_persistence` as `AdvancePersistenceResult`, preserving all values and meanings.
- [ ] Move the nested projection body without reordering any statement. Replace its closure reads with the explicit context fields and service-owned callback reads with named protocol fields. Keep direct domain/runtime operations at their current owning package imports.
- [ ] Replace the nested body's work in `world.services.advance_run` with construction of the immutable context and a small callback that invokes the package capability for the coordinator's locked Run.
- [ ] Update the coordinator to consume the moved result type only; keep its UOW, locking, revision/fence checks, command-receipt write, transaction exit and post-commit runtime disposition unchanged.
- [ ] Run the exact targeted patch-contract cases first, then the listed owning classes. Stop and restore if ordering, call-time patches, transaction scope or returned disposition changes.

### Task 3: Final exact-diff validation and handoff

**Files:** No scope expansion. Keep the manager parent/map unchanged.

- [ ] Run the joined current-base behavior command listed above with one top-level runner and the exact owner helper; record test count and outcome in the owner card, not the JIT.
- [ ] Run Django system check, compile checks for changed modules, and `git diff --check`; inspect every changed path and the complete ordered projection diff.
- [ ] Obtain fresh read-only exact-diff review; fix and re-review if needed. Commit the JIT and source separately or in a tightly ordered chain on the exact `dac261...` base.
- [ ] Verify helper cleanup and exact project/resource/port/process absence. Hand the manager the exact base/head, commit chain, review result, local validation, any evidence limits, and cleanup state for cherry-pick into PR #374.

## Stop conditions

Stop before source edits if the typed context cannot carry the prepared facts without reconstructing or rereading mutable state, if preserving service patch targets requires a generic string registry, if the new `world.runs` module would need to own domain-specific eligibility/completion rules, or if extracting the body would move any write outside the coordinator's existing UOW. Report the exact source/call-site and the smallest safer boundary. A test setup failure is not behavior evidence; a reliable unsupported concurrency proof is not required because this plan preserves serial command processing.
