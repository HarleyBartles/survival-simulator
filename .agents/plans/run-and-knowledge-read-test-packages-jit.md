# Run and knowledge read test package JIT

## Authority and exact base

This is a behavior-preserving test ownership move in the existing `world` Django app. Exact PR #358 base: `96c3074b16867afb180bd6b8b31c085d4602f5ee`, based on main `7e30c03e1e3d757a15df103131e4acf73b0486d8`. The remaining endpoint-domain package batch is integrated at this base, so the Run/People/History and other endpoint namespaces are current. Since 45da, Session 1 integrated the bedroom admission coordinator in `world/engine_bedroom_admission.py`, updated `world/engine.py`, and refreshed the related JIT and parent plan. The intervening diff does not change `world/test_api.py`, the selected Run/People/History/service-domain test modules, endpoint views, projections or route callers. The API test ownership map below remains valid at 96c. PR #358 remains the sole delivery target; do not create a per-batch PR. No production source or test behavior changes are in scope.

## Exact source and test audit

At exact base 96c, `world/test_api.py` contains 999 lines, two `TestCase` classes and 14 test methods. It has no production consumers or cross-module test imports. The grouped tests exercise two different existing read boundaries:

| Current test group | Exact behavior under test | Owning package destination |
| --- | --- | --- |
| `NoticeInterpretationProjectionTests` (five tests) | Owner-scoped knowledge projection from evidence, validation against notice-read event and posted source, multi-owner query batching, exclusion of staff/foreign/malformed evidence, and empty staff packet projection. The primary read adapter is `world.service_domains.person_knowledge_reads._notice_interpretations_for_people`; the packet boundary is retained in `world.services`. | `world/service_domains/tests/test_person_knowledge_reads.py` |
| `HotelRunApiTests` (nine tests) | Read contracts for `runs:detail` and `people:detail`, including reception, meal, room-visit, staff schedule, task and offer projections. The HTTP/query/response owner is the Run or People package; this suite deliberately verifies the composite endpoint response. | `world/runs/tests/test_run_projection_api.py` |

`create_run()` is used only by `HotelRunApiTests`; it wraps `world.scenario.create_run` and clears `provider_attempt_contract_version` for its legacy direct-service fixtures. Move that helper with the Run projection tests unchanged. `guest_notice_read_fixture`, `action_decision_for_intention` and `MINIMUM_MARKER_CLEARANCE` have no call sites in this module or elsewhere; the equivalent helpers in `world/runs/tests/test_run_api.py` are separate and have real callers. Remove only these unreferenced duplicate definitions when deleting the old module. Keep test assertions, model setup, direct-service fixture semantics, query measurement and response routes unchanged.

The current notice implementation boundary is intentionally not moved: the read adapter remains `world.service_domains.person_knowledge_reads`, with `world.services` compatibility imports and its current Run packet call. The Run and People production projections remain in `world.runs.projections` and `world.people.projections`. This slice relocates tests to those existing owners; it does not relocate or rename production functions.

## Exact consumers, imports and behavior

- `NoticeInterpretationProjectionTests` currently imports `_notice_interpretations_for_people` through `world.services`. Keep that lookup path in the moved test so service compatibility remains exercised. Its packet test continues calling `freeze_decisions` through `world.services` and asserts an empty staff projection.
- `HotelRunApiTests` calls `reverse("runs:detail", ...)` and `reverse("people:detail", ...)`. Keep those named routes and all public requests, response fields, privacy assertions and fixtures unchanged.
- Exact-base `rg` finds no imports of `world.test_api` or class-qualified references elsewhere. Current Django test discovery includes `world.runs.tests`; discovery for `world.service_domains.tests` must be verified after creating its package and module as described below.
- The exact base has `world/service_domains/__init__.py` but no `world/service_domains/tests/` package. Create `world/service_domains/tests/__init__.py` and the notice-read module, then verify Django discovers and runs it by the `world.service_domains.tests.test_person_knowledge_reads` label. Do not create a generic test registry or alter installed Django apps.
- Other files such as `world/test_openapi_contract.py` remain cross-domain contract suites. This slice does not move them.

## Implementation and validation

1. Keep the complete notice-read class and only its required imports in the service-domain read test module.
2. Keep the complete Run projection class and only its required imports plus `create_run()` in the Run API projection test module.
3. Delete `world/test_api.py` after both classes and the used helper are accounted for. Remove only the three unreferenced duplicate helper/constant definitions called out above.
4. Update the parent decomposition plan's test inventory: record the two history test files as already package-local at base 45da, and replace the stale `world/test_api.py` disposition with this exact class/helper map.
5. Run both moved test modules by their new dotted labels (including `world.service_domains.tests.test_person_knowledge_reads`) plus relevant Run/People history API contract tests. Run Ruff, compile and `git diff --check`; include an exact search for old `world.test_api` references.
6. Obtain a fresh exact-plan review before the test move and fresh exact-diff review after it. Hand off a reviewed owner commit for sequential integration into PR #358, refreshed to the then-current head.

## Stop boundary

Stop and report a concrete ownership conflict if either class depends on a shared fixture or test interception that cannot remain stable under package-local discovery. Do not change production source, route names, payloads, queries, transaction behavior, notice semantics, provider execution, database schema or runtime behavior. Preserve `world.services` and existing serializer compatibility paths. Do not broaden into a generic service-domain test reorganization.
