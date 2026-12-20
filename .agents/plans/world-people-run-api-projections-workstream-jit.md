# People and Run API read projections workstream JIT

## Status and exact base

- Status: first read-projection extraction delivered at shared PR #356 head `954ed8b189d95fe6f967368649f3746918b401a9`; retain this plan through PR merge under Completed Artifact Custody. The plan is no longer authorization for additional source edits; the current follow-on boundary is `.agents/plans/world-api-projections-responsibility-split-jit.md`.
- Target: manager-owned `codex/repo-decomposition-integration`; owner changes remain in an isolated worktree and are handed off as reviewed commits for sequential integration.
- Original exact audit base: `be5a5b963e36afa60dc541d30eb28d722a9cc471`; implementation commit `7c9acf5cbd8ed9f601011e0c123dcff37f611bd9` is integrated as `954ed8b` on PR #356.
- This is a behavior-preserving decomposition of the person-detail and Run API read/projection boundary. It adds no route, response field, model, migration, API contract, or simulation behavior.
- This workstream plan supersedes the unstarted, narrower reception-history mapper JIT. Its five-status acceptance and requester/privacy requirements are carried forward below.

## Target boundary

Move `serialize_person` and `serialize_run` together with the read-only ORM selection, relation loading, response assembly, and projection-only support they require into a cohesive API read-projection module, tentatively `world/api_projections.py`. Keep the existing `world.services.serialize_person` and `world.services.serialize_run` names as compatibility imports so existing views, tests, and callers continue to work. `world.views` retains route, authorization, request parsing, and response-wrapper ownership.

The exact dependency audit identifies three support seams that are shared by API projection and non-API service code and therefore must not become upward imports from the new API module back into `world.services`:

- `_location_state` is used by API projection and decision/service operations. Move the read-only location snapshot to `world/location_projections.py` and retain the historical service lookup.
- `_connection_door_identity`, `_connection_lock_source_map`, and `_connection_state_snapshot` form one connection snapshot/provenance group. The identity helper is also used by service lifecycle code, while the lock-source map is only used by the snapshot. Move the cohesive group to `world/connection_projections.py` and retain historical service lookups.
- `clock_label` is used by Run projections and by views/history views. Move the pure time-label helper to `world/time_format.py` and preserve its existing service import path.

Move `_latest_applied_decisions` and `_decision_input_signals` with the Run API projection because the former is used only by the latter and serializer tests. Keep every shared helper's current behavior and public/private compatibility name. Move the shared `OPEN_ACTIVITY_STATUSES` tuple unchanged into `world/activity_status.py`; both the API projection and services import that canonical tuple, avoiding an upward service import or duplicated status policy.

`_decision_input_signals` also uses `_decision_packet_fingerprint`, which is shared with service-side decision application. Move that pure canonicalization helper unchanged into `world/decision_packet_fingerprint.py`; import it from both the API projection and services, retaining the `world.services._decision_packet_fingerprint` compatibility name. Its exact request-id exclusion and JSON/SHA-256 encoding are behavior contracts, not part of this refactor to revise.

Import supporting functions directly from their existing owner modules where they are already extracted: `world.person_history_payloads`, `world.service_domains.person_knowledge_reads`, `world.service_domains.room_visit_projections`, `world.service_domains.staff_profile_projections`, `world.staff_work_payloads`, `world.knowledge_projection`, `world.scenario_manifest`, `world.run_schedule`, `world.map_layout`, and typed constants from `world.codex` / `world.models`. The serializers do not depend on `world.kitchen.preparations`; that persistence module stays outside this read boundary. The new projection module must not import `world.services`, views, engine, RunRuntime, provider or writer modules.

## Exact source and caller map

At exact base `be5a5b963e36afa60dc541d30eb28d722a9cc471`:

- `world/services.py::serialize_run` is at lines 8358-8577 and owns Run read queries and assembly for people, locations, staff tasks/offers, room visits, decisions/signals, events, meals, reception counts, tables, connections, and state/geometry views.
- `world/services.py::_latest_applied_decisions` and `_decision_input_signals` are at lines 8306-8356. The signal tests import `_latest_applied_decisions` and `serialize_run` through `world.services`.
- `world/services.py::serialize_person` is at lines 8584-8729. It owns requester-scoped meal, reception, room-visit and evidence/history queries, bounded/unbounded history behavior, and person-detail assembly. The reception mapper currently builds fifteen response fields inline.
- Shared support definitions are `_location_state` at line 885; `_connection_door_identity`, `_connection_lock_source_map`, and `_connection_state_snapshot` at lines 1055-1097; and `clock_label` at line 386. Their non-API service/view callers are part of the compatibility map and must remain valid.
- `_decision_packet_fingerprint` is at line 361 and is used by service-side decision application as well as `_decision_input_signals`; its shared use requires a neutral support module rather than an API-to-services import.
- `world.views` imports and calls the two serializers for Run list/detail/settings and person detail (`world/views.py:320,334,388,403`). The views keep route, access checks, and `JsonResponse` ownership.
- Existing behavior coverage is distributed across `world/test_api.py::HotelRunApiTests`, `world/test_person_history_api.py::PersonHistoryApiTests`, `world/test_history_api.py::RunEventHistoryApiTests` and `PersonStateAtApiTests`, `world/test_decision_input_signals.py::DecisionInputSignalTests`, and targeted `world/test_services.py` cases that exercise serializer output. Preserve these tests through the historical imports; no test-only import-shape or exact-code-shape assertions.
- No direct `patch()` target for `world.services.serialize_person`, `serialize_run`, `_location_state`, `_connection_state_snapshot`, or `_decision_input_signals` was found in the initial tracked Python scan. Re-run the exact-name scan at implementation time, including test modules and external callers in the repository.

The narrow reception behavior test remains a meaningful gap: `HotelRunApiTests.test_reception_projection_shows_capacity_and_delivered_answer_only_to_requester` currently asserts only selected fields. Strengthen its behavior assertions to cover the complete fifteen-field row for all five typed request statuses (`queued`, `in_service`, `delivered`, `abandoned`, `timed_out`) in chronological sequence. Fixtures must satisfy current model/database constraints: `in_service` has a valid task and start time; closed statuses have required closure times; only delivered has a response and response event. Assert requester-only history and retain existing other-person Evidence/WorldEvent privacy checks. Do not weaken model constraints to reach mapper branches.

## Contracts and exclusions

- Preserve every existing response key, nested object/array shape, ordering, truncation, nullable value, privacy filter, scenario-specific summary, and event payload redaction. In particular, public Run event projections continue to omit private `people_ahead` details where currently required.
- Preserve query scope, filters, relation loading, ordering and limits, including person-owned history, current-evidence owner scoping, latest decision-signal selection, and event chronology. Keep these read queries beside their API projection owner rather than leaving the selected query in `world.services`.
- Keep transaction, lock, write, Run/Boundary, simulation progression, provider, and runtime ownership in existing service modules. No query moved here may write, acquire a behavior lock, advance time, call providers, or mutate persisted state.
- Preserve existing extracted helper modules and their one-way dependency direction. Do not fold person knowledge projection algorithms, staff-work mappers, kitchen persistence, room-visit lifecycle, staff schedule policy, or notice writers into the new API module.
- Do not move `_water_source_contexts_for_people`, notice observation/audience validation or writers, or whole transport views. Preserve historical `world.services` import compatibility for moved names that repository tests/callers already use.
- No API schema, auth, model, migration, ADR, behavior, or feature-map disposition change is part of this structural workstream. ADR-0013, ADR-0019/0020/0023/0027/0037/0042 and existing simulation invariants remain the behavior boundary; ADR-0037 remains Proposed.

## Implementation sequence and validation

1. Recheck the exact integration base and source/test import graph. Confirm no cross-workstream dependency has changed the selected serializer/support contracts. Move the existing `OPEN_ACTIVITY_STATUSES` tuple and `_decision_packet_fingerprint` body unchanged to `world/activity_status.py` and `world/decision_packet_fingerprint.py`, and verify that services and API projections import those canonical definitions. Preserve each helper's established behavior in `world/location_projections.py`, `world/connection_projections.py`, and `world/time_format.py`.
2. Extract shared location, connection-snapshot, and time-label helpers to dependency-neutral modules; update existing service/view imports as compatibility aliases without changing behavior.
3. Move both serializers and their read-query/response-assembly dependency set together to `world/api_projections.py`. Move `_latest_applied_decisions` and `_decision_input_signals` with that API boundary. Keep historical service names imported from the new modules; remove only duplicate definitions/imports.
4. Expand the existing reception endpoint behavior test to full-row coverage for all five valid statuses, preserving owner and evidence/event privacy checks. Keep existing serializer behavior tests on historical imports to prove compatibility is exercised by consumers.
5. Run focused `HotelRunApiTests`, `PersonHistoryApiTests`, `RunEventHistoryApiTests`, `PersonStateAtApiTests`, `DecisionInputSignalTests`, and the directly affected service test classes. Add other focused tests only where the changed shared state support has a real uncovered behavior contract. Use a failure-first mutation for the expanded status/response assertion or a changed projection branch, restore it, and rerun.
6. Run Ruff on changed modules, link/diff checks, then a fresh independent exact-diff review. Address findings within this active goal. Commit a cohesive reviewed batch on the owner branch for the manager's sequential shared-branch integration; no separate PR to main.

## Stop conditions

Stop and return for manager/product triage if the refactor requires changing any response contract, owner/privacy boundary, event/evidence provenance, query ordering/limit, compatibility behavior, transaction/write/lock semantics, or if the existing helpers cannot be arranged in a one-way dependency graph without pulling transport, provider, runtime, or writer behavior into the read-projection modules. Resolve real cross-workstream source conflicts through branch integration, not by changing the behavior scope.
