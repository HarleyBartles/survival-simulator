# Run and person API projection responsibility split JIT

## Status and exact base

- Status: implementation underway under this reviewed JIT; it applies the approved `world/api/` package layout and clarifies knowledge/evidence ownership. The exact-base plan review passed before source edits.
- Target: manager-owned `codex/repo-decomposition-integration`; owner changes stay in an isolated worktree and are handed off as reviewed commits for sequential integration through PR #356.
- Exact shared integration base: `55836e2271d642746eeaebd50c06dc5da23ab8b7`.
- The preceding read-projection extraction is present at this base in `world/api_projections.py`; owner commit `7c9acf5cbd8ed9f601011e0c123dcff37f611bd9` is integrated at shared commit `954ed8b`. Since then, PR #356 added Session 1's `world.hotel_layout_specs` extraction and Session 2's housekeeping room-visit extraction. The latter updates `world/services.py` imports and the parent plan but does not change `world/api_projections.py` or its behavior tests. PR #356 is OPEN/DRAFT at base `2648aba5995ad6828b96e39504544260c376008b` / head `55836e2271d642746eeaebd50c06dc5da23ab8b7`; Frontend is PASS and Django is IN_PROGRESS on run `50546984702`. Preserve the completing JITs through that PR.
- This successor changes module ownership only. Preserve all JSON response contracts, query filters/order/limits, ownership/privacy, history and event/evidence provenance, public service imports, and route behavior. No model, migration, API, schema, simulation, transaction, runtime, provider or dependency changes.

## Evidence for the seam

`world/api_projections.py` contains two separately callable projections with distinct responsibility and dependency sets, not one algorithm split for line count. The approved package layout groups these read projections under `world/api/projections/` without moving Django transport handlers:

- `serialize_run` (current lines 101-320) constructs the Run-wide snapshot: run-level people/location/task/offer/decision/event/service summaries, geometry and connection state. It owns Run-scoped queryset construction, relation loading, aggregation and response assembly. `_latest_applied_decisions` and `_decision_input_signals` (lines 49-98) are its adjacent Run decision-signal projection helpers.
- `serialize_person` (lines 323-468) constructs one person's detail view, including owner-scoped evidence, knowledge, bounded/unbounded histories, activities, room visits, staff and reception history. Its queries are person/requester scoped and its output has a different privacy boundary.
- Static AST dependency audit: the Run projection uniquely needs aggregation (`Count`, `Counter`), run schedule/map/connection/location, scenario manifest, capacity-study summary and decision-claim projection. The person projection uniquely needs person-history payloads, current evidence/knowledge, understanding projection and owner-scoped history. They share only a small set of typed activity/meal/task and already-extracted payload modules. Keep shared helpers in their current canonical modules; do not duplicate or route through the sibling serializer.
- Callers are separated by transport purpose: `world.views` uses `serialize_run` for Run list/detail/settings handlers (current lines 320, 334, 388) and `serialize_person` for person detail (line 403). Existing behavior tests are likewise separate: `HotelRunApiTests`, `PersonHistoryApiTests`, `RunEventHistoryApiTests`, `PersonStateAtApiTests`, `DecisionInputSignalTests`, and selected serializer-calling service tests.
- Repository-wide Python search at this base finds `world.services` as the only importer of `world.api_projections`; tests and views import the established names from `world.services`. No direct patch target of `world.api_projections` was found. The module was introduced only in the still-open PR #356, so it has no pre-existing released compatibility contract.
- Knowledge/evidence ownership remains layered. `world/service_domains/person_knowledge_reads.py` performs owner-scoped ORM reads and validates source-linked notice interpretations; production consumers also include decision freezing, staff evidence, and notice workflows in `world.services`, so moving it into an API package would make service code depend on a transport-oriented package. `world/knowledge.py` owns evidence/claim types, while `world/knowledge_projection.py` owns the pure knowledge projection used by both API and simulation rules. `serialize_person` may assemble their existing outputs but must not absorb their query, validation, or domain ownership.
- Django transport remains in `world/views.py`: URL handlers own authorization, request parsing, status/error responses, and `JsonResponse`; `urls.py` binds those established view names. These endpoints include Run creation/settings/commands and readiness/contract responses as well as the two serializers, so moving all of `views.py` would broaden this bounded read-projection slice and disturb transport/import seams without improving projection cohesion. Keep `world.views` and route ownership unchanged; any later transport package move needs its own call/patch map.

## Exact ownership map at the base

- `world/api_projections.py`: `_latest_applied_decisions`, `_decision_input_signals`, `serialize_run`, and `serialize_person`; this transitional module is the only proposed source to split.
- New `world/api/projections/runs.py` owns the Run serializer and its two decision-signal helpers. New `world/api/projections/people.py` owns the person serializer. Add minimal `__init__.py` files with no re-export/service-locator behavior.
- `world/services.py`: the EOF compatibility import block currently imports those four names from `world.api_projections` (current line near 8104, after Session 2's housekeeping extraction). Replace this binding with imports from the two package modules. Session 3 owns write-side RunUnitOfWork regions; keep all transaction/write/lifecycle bodies untouched and coordinate only the concrete EOF import hunk if its branch changes before implementation.
- `world/service_domains/person_knowledge_reads.py`, `world/knowledge.py`, and `world/knowledge_projection.py`: retain current query, validation, typed-evidence, and pure knowledge-projection ownership. Consume them from the person API projection where currently used; do not move or duplicate them.
- `world/views.py`: route, authorization, request parsing and `JsonResponse` ownership stay unchanged.
- Existing serializers' ORM query bodies and data assembly stay together with their respective functions. No query moves into views or a generic context/framework.

## Bounded implementation

1. Create the minimal `world/api/` and `world/api/projections/` package markers; do not add package-level re-exports.
2. Move `serialize_run`, `_latest_applied_decisions`, and `_decision_input_signals` unchanged into `world/api/projections/runs.py`. Keep the two decision-signal helpers beside the Run response that consumes them.
3. Move `serialize_person` unchanged into `world/api/projections/people.py`.
4. Separate imports by actual use. Neither module imports `world.services`, the other serializer, `world.views`, engine, runtime, provider or writer modules. Existing canonical knowledge/evidence modules remain lower-level dependencies.
5. Update `world.services` to import the same historical names from their new owners, preserving all existing `world.services` lookup/import behavior. Delete `world/api_projections.py` only after a full repository search confirms no other consumers. Do not retain an unused intermediate facade: this module is introduced within PR #356 and is not an established public path.
6. Keep the existing behavior tests as the acceptance surface. Add no import-shape or file-layout test. Add a behavior test only if exact review finds a real uncovered response contract or a failure-first test demonstrates a gap.

## Acceptance and validation

- The Run and person endpoint/service behavior suites pass against the split modules while callers still import through `world.services`; `world.views`, URL routes, authorization, request/error handling and response wrappers remain unchanged.
- Preserve all existing response keys and nested shapes, chronology, nullable values, event redaction, owner evidence scope, history caps and query/relation selection. No new `api_projections` import remains after removal.
- Re-run `HotelRunApiTests`, `PersonHistoryApiTests`, `RunEventHistoryApiTests`, `PersonStateAtApiTests`, `DecisionInputSignalTests`, and the already-identified serializer-calling service tests. Use an owner-local isolated test helper; do not use Runs/providers/models beyond tests.
- Run Ruff on the new modules and inspect baseline diagnostics in compatibility files; validate links and `git diff --check`.
- Obtain a fresh independent exact-diff review after implementation. Hand off the reviewed commit to the manager for sequential integration through PR #356; no separate PR to main.

## Custody and stop conditions

PR #356 remains the completing PR for `.agents/plans/world-people-run-api-projections-workstream-jit.md` and the superseded reception-history JIT. Keep both tracked until #356 merges. The successor base `954ed8b` contains the workstream JIT and its durable boundary/privacy requirements are promoted in the repository decomposition parent. After #356 merges, retire the completed workstream and superseded reception JIT only in the first substantive successor commit, after confirming full delivery and removing their inbound links. Preserve the mixed-scope parent plan and this active JIT.

Stop and return for manager/product triage if the split needs a response/query/privacy/causality change, a new shared projection context or generic framework, a dependency cycle, changes to another owner's explicit source hunk, or if the source map discovers a current caller/patch target that requires preserving `world.api_projections`. Do not alter the separate write-side foundation or any model/runtime/provider behavior.
