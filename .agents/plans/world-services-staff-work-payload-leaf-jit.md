# `world.services` staff-work payload leaf JIT

Status: plan-only source audit, exact base `main@353674406c05616a59d072d11ce016cc87655b20` (2026-12-19). This document proposes one conditional, behavior-preserving extraction from the current service projection tail. It authorizes no implementation. The source decomposition parent plan is [repository-source-decomposition-plan.md](repository-source-decomposition-plan.md). The person-history extraction described by the older [person-history JIT](world-services-read-projection-extraction-jit.md) is already integrated by PR #317 and is not this candidate.

## Bounded audit finding

At this base, `world/services.py` has 9,789 lines and 127 top-level functions; `world/test_services.py` has 7,424 lines, 14 top-level classes and 149 direct test methods; `world/test_api.py` has 3,553 lines, 4 top-level classes and 85 direct test methods. These are current audit counts, not targets. A tracked-Python AST scan found 29 modules directly importing `world.services`: 4 production modules (`views.py`, `history_views.py`, `run_runtime_worker.py`, and `profile_longitudinal_run.py`) and 25 test modules: `test_api.py`, `test_bedroom_occupancy.py`, `test_capability_interaction.py`, `test_capacity_study_scenario.py`, `test_decision_input_signals.py`, `test_history_api.py`, `test_management_commands.py`, `test_manager_coverage_scenarios.py`, `test_notice_distribution.py`, `test_notice_exposure_candidates.py`, `test_openapi_contract.py`, `test_party_meal_plans.py`, `test_provider_attempt_history.py`, `test_provider_selection.py`, `test_reception_service.py`, `test_restaurant_tables.py`, `test_room_inventory.py`, `test_run_runtime_commands.py`, `test_runtime_fixtures.py`, `test_services.py`, `test_staff_fixtures.py`, `test_staff_identity.py`, `test_staff_offers.py`, `test_staff_room_coallocation.py`, and `test_staff_room_time_sharing.py`. A literal source scan found 114 `world.services` patch sites. This high fan-in makes retaining the public module surface a requirement for any future extraction.

### Candidate

The only candidate is the pair of adjacent payload mappers at `world/services.py:9752-9780`:

- `_staff_task_payload(task)` maps an already-loaded `StaffTask` into the existing task response dictionary.
- `_staff_work_offer_payload(offer)` maps an already-loaded `StaffWorkOffer` category offer into the existing offer response dictionary.

Both are called by `serialize_run` (`services.py:9380`, call sites around 9401 and 9406, plus nested person projection around 9523) and `serialize_person` (`services.py:9606`, call sites around 9613 and 9616-9620). Those serializers own row selection, prefetch/select-related requirements, filtering, ordering, run/person projections, and response assembly. The helper bodies do not issue explicit QuerySet operations or writes, open transactions, lock rows, call providers or touch a RunRuntime. However, they access related objects such as `task.target`, `task.owner` and offer participants. Those are Django descriptors and can lazily query if the caller has not loaded them. For example, `serialize_person` resolves `person.owned_staff_task` without selecting that reverse one-to-one relation first. The helper pair is therefore a narrow row-to-payload boundary, not a claim of query-free purity. A future extraction must preserve current relation loading and must not move caller selection, filtering, ordering or recipient authorization.

This is a candidate because it isolates a shared row-to-payload responsibility and its vocabulary dependency from two query-heavy aggregate serializers. Its small size and lazy ORM relationship access make the case modest. The proposed implementation remains optional: if fresh review finds the new module would add indirection without a clearer responsibility boundary, or relation loading cannot remain caller-owned without altering current query behavior, retain the functions in `services.py` and close the proposal without extraction. Do not split merely to reduce line count.

### Service transaction and write ownership

The exact source map distinguishes transaction owners from helpers they call. `create_run`, `continue_run`, `create_room_visit_request`, and `freeze_decisions` are decorator-atomic entrypoints; the latter three perform Run/request locks and durable writes. `_claim_decision` opens its own atomic claim; `_resolve_one` has separate atomic claim/result blocks around a provider call that remains outside the transaction. `_apply_boundary` owns the broad Run/Boundary atomic transition and its ORM writes; subordinate meal, staff, reception, visit and event helpers may lock/write without opening an atomic block because they run under this owner. Do not extract those helpers without preserving the existing owner.

Decision and notice provider claims are in short transactions: `_claim_decision` creates the person-decision invocation under the Run/decision fence; `_claim_advance_provider_work` creates the notice-work invocation under the Run/work fence; `_persist_advance_provider_work` terminally saves the provider result under the fence; `_revalidate_advance_provider_owner` checks ownership immediately before provider work. `advance_run` separately owns SQL reconciliation of the retained runtime and the one-boundary commit. Its provider calls run outside SQL transactions; committed SQL state and command receipt remain authoritative.

For the selected payload candidate, `serialize_run` queries active task rows with related target/owner/offered-by/offered-to selected and separately queries pending category offers with participants selected. `serialize_person` resolves the owner's reverse `owned_staff_task` relation, which may issue a lazy query; received task and category offers are selected with related participants. These details are part of the caller map, not helper-module responsibilities. A candidate implementation must keep query locations and lazy-load behavior unchanged.

The AST/literal patch inventory found 18 unique lookup names across the 114 sites: `Evidence`, `WorldEvent`, `_advance_has_notice_provider_work`, `_interrupt_sleep_for_direct_offer`, `_prepare_completed_notice_generation`, `_queue_staff_room_time_share`, `_require_current_ruleset`, `_scenario_event_schedule`, `_selected_intentions_requiring_action`, `advance_to_next_boundary`, `build_options`, `create_run_runtime`, `freeze_decisions`, `generate_notice`, `generate_notice_distribution`, `interpret_notice`, `logger`, and `provider_for`. None names the proposed payload pair. A move of any other service function must refresh where the patched name is looked up; a facade export alone does not guarantee monkeypatch interception if the implementation resolves globals in a different module.

Relevant behavior groups in `world/test_services.py` include `MealServicePersistenceTests`, `PhysicalExposureCandidatePersistenceTests`, `EventEvidenceIdentityTests`, `LockedDoorPersistenceTests`, `BoundaryRecoveryTests`, `PersonalActivityExperienceTests`, `StaffWorkOpportunityTests`, `DirectSupervisorSleepOfferWakeTests`, `StaffRoomReleasePersistenceTests`, `SharedIntentActionPhaseTests`, `KnownWaterSourceCompositionTests`, `RestaurantPassageReplayTests`, and `RunRuntimeRevisionReconciliationTests`. The selected projection behavior belongs to `world/test_api.py::HotelRunApiTests` methods listed above. Provider/fencing ownership is independently covered in `world/test_provider_attempt_history.py` (`ProviderAttemptHistoryPersistenceTests`, `DecisionProviderAttemptPersistenceTests`) and `world/test_run_runtime_commands.py` (`RunCommandTakeoverDecisionTests`, `RunRuntimeDispatcherTests`, `RunRuntimeDispatcherIntegrationTests`, `RunRuntimeLeaseTests`, `RunCommandTests`); these are boundary evidence and are out of scope for this candidate.

### Rejected adjacent seam

Do not include `_room_visit_latest_outcome` or `_room_visit_requester_payload`. The former issues an ordered `WorldEvent` query after the causal event and matches event payload identifiers; extracting it would move query and causal-source selection, not just mapping. Keep those functions with current projection ownership.

## Caller, data, and compatibility contract

Production entrypoints remain `world.views` and `world.history_views`; `world.run_runtime_worker` and `profile_longitudinal_run` also depend directly on `world.services` symbols for their runtime/diagnostic work. The exact direct-import and patch-target inventories must be refreshed immediately before an implementation slice. None of the current patch targets names either candidate helper. Even so, keep both names available as attributes of `world.services` after a move because that module is a high-fan-in compatibility boundary and external callers may use it.

The mappers depend on `StaffWorkName` and `STAFF_WORK_DEFINITIONS` from `world.codex`. `world.models` already imports the codex catalog for its field choices, while `world.services` imports both modules. A future `world/staff_work_payloads.py` may import only the catalog values it needs; it must not import `world.services` or `world.models`. It may receive model instances through its arguments, but must leave all relation loading to the service callers. `world.services` can re-export/import the helper functions after its existing catalog imports. Verify Django app initialization and Python import order on the implementation branch; no model registration or migration edit is part of the proposal.

Preserve every response key, value, nullability, status literal, definition lookup and conditional related-object access exactly. Keep serializer queries and all filtering/ordering in their existing locations. Do not alter API schema, routes, error behavior, model fields, catalog identifiers, provider packets, simulation behavior, event order, or Run persistence.

Existing observable behavior coverage:

- `world.test_api.HotelRunApiTests.test_run_projection_shows_work_schedule_and_only_owners_task_in_person_detail` (`test_api.py:1539`) checks run task projection and owner-only person task visibility.
- `world.test_api.HotelRunApiTests.test_staff_offer_projection_is_visible_to_operators_and_only_its_recipient` (`test_api.py:1611`) checks offer fields, recipient visibility, and absence for another staff member.

The second test also follows the offer's causal event through person detail; this candidate must not move event projection or recipient query policy. Reuse these behavioral tests. Do not add a module-shape or import-location test. Add no regression test unless implementation review demonstrates a specific uncovered response behavior; any such test must have a meaningful failing mutation and must verify the user-visible gap rather than code structure.

## Transaction, lock, provider, and RunRuntime boundary map

The candidate is downstream of query and orchestration owners. These current-main boundaries are not extraction targets:

| Service owner | Current responsibility and boundary |
| --- | --- |
| `create_run` (`services.py:1523-1550`) | Atomic Run creation and initial persisted state. |
| `continue_run` (`1580-1637`) | Atomic Run lock, fence/revision checks, observation-window/status writes and optional command receipt. |
| `create_room_visit_request` (`1641-1772`) | Atomic request workflow with multiple row locks and causal writes. |
| `freeze_decisions` (`1776-2511`) | Atomic Run-locked decision boundary, frozen inputs and persisted requests/offers; no external provider call inside the transaction. |
| `_claim_decision` (`3645-3693`) | Atomic Run/decision ownership claim and durable invocation creation under the current RunRuntime generation. |
| `_resolve_one` (`3838-3911`) | Provider request outside SQL transactions, recorder context around the call, then separately fenced atomic answer/failure persistence. |
| `_apply_boundary` (`4114-6413`) | Atomic Run/Boundary-owned transition, locks and domain writes; the broadest persisted behavior boundary. |
| Provider-work claim/persist/revalidate (`6999-7091`) | Short atomic claim, result, and pre-call ownership checks for notice work. Calls remain outside SQL transactions. |
| `advance_run` (`7451-9286`) | RunRuntime/revision/fence orchestration, bounded one-boundary SimPy advance, provider-work recovery and commit/rebuild lifecycle. |

`RunRuntime` in `world/run_runtime.py` validates Run ID, committed revision, owner ID and fencing generation before advancing. `run_runtime_commands.py` serializes lease, idempotent command submission/claim and fenced completion using short SQL transactions. `run_runtime_worker.py` dispatches each Run's commands serially. These contracts follow ADR-0001, ADR-0013 and ADR-0053; no helper move may alter them.

For provider work, `ProviderAttemptRecorder` is installed via `bind_provider_attempt_recorder` only around the decision (`_resolve_one`) or notice provider calls. Invocation creation and each submission's write-ahead/terminal update are fenced through `provider_attempt_history.py`; SQL remains authoritative under ADR-0057. The candidate does not participate in those call paths. No provider, Run, database helper, test resource or live environment is needed for this plan-only audit.

## Proposed future implementation batches

This is a proposal for a separately assigned implementation goal, not permission to start it.

1. **Extract the row-to-payload pair only, if the module boundary remains clear.** Add `world/staff_work_payloads.py` with the two mapper bodies. Keep all querysets, `select_related`, filtering, ordering and call sites in `services.py`; import/re-export both names there. No other helper, serializer, test class, model, migration or API contract moves.
2. **Verify existing behavior and query ownership.** Run the two existing API behavior tests above and the applicable focused service/API suite. Confirm the output fields and recipient ownership assertions pass. Compare relevant query behavior before/after, particularly the `serialize_person` reverse `owned_staff_task` access, to ensure extraction did not add relation loads or move selection. Run Django system/app import checks and migration drift check if module import changes could affect app initialization; no schema change should result. Add no change-detector test.
3. **Review and rollback.** Fresh independent exact-diff review must confirm only the two pure mappings moved, the services facade remains importable, row selection/query ownership is unchanged, and all response semantics remain covered. If import cycles, new model registration, changed query behavior, or patch interception issues appear, revert this isolated extraction and keep the helpers in `services.py`.

No second batch should be inferred. Any broader serializer, staff-work domain, query or test extraction needs its own refreshed dependency map and JIT.

## ADR and scope assessment

No ADR change is indicated. The proposal preserves ADR-0001's separation of HTTP and worker processes; ADR-0013's detached projections and exclusively owned mutable Run state; ADR-0018's stable typed catalog definitions; ADR-0049's registered decision behavior; ADR-0053's fenced RunRuntime and SQL boundary ownership; and ADR-0057's provider-attempt history/fencing. The older decomposition JIT's person-history move already landed and remains historical evidence only.

## Validation for this plan-only audit

Validate links, Markdown/plan conventions and `git diff --check`. Do not run application tests for this documentation proposal. Before handoff, refresh exact `origin/main`, obtain fresh independent read-only review of the final docs diff, and record the exact base/head and JIT hash. The manager owns any decision to add an implementation batch to the shared decomposition integration branch.
