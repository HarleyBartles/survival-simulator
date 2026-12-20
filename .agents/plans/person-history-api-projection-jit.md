# Person history API projection JIT

## Scope and exact base

The exact shared base is `d08b3dc70dc865a3a5955392f899726f777c4cf7`, which includes the reviewed Run-detail person projection at `world/api/projections/run_people.py` and Session 2's staff-category offer-choice extraction in `world/staff_work_category_offer_choices.py`. The intervening Session 3 change updates notice-read/history work in `world/notice_observations.py` and its `world.services` adapter; it is disjoint from the person-history projection and its callers. Continue Session 4's active people/knowledge/API projections goal with the behavior-preserving history extraction.

Move the history read/projection responsibility currently embedded in `world/api/projections/people.py` into `world/api/projections/person_history.py`: full or bounded histories returned by `serialize_person`, plus the paginated history stream projection currently named `_person_history_page`. Keep `serialize_person` responsible for person lookup, non-history person/knowledge/offer/meal/reception/room-visit state, and top-level person-detail response assembly. Keep `world.history_views` responsible for HTTP request validation, cursor parsing, Run/person 404 mapping and `JsonResponse`.

The history projection extraction is delivered in PR #356 at `7e7441a59a48f7e185e2f8b5e5d453a4c6d57c7c`. The current follow-on moves the history HTTP cohort into its domain package through rolling manager PR #357. Preserve the row/query/privacy contracts documented here while moving the endpoint family; do not change history coverage, event writers, payload fields, query scope, ordering, limits, cursors, response shape or OpenAPI.

## Source and caller map

At exact base `d08b3dc7`:

- `serialize_person(run, code, bounded_history=False)` in `world/api/projections/people.py` resolves an owner-scoped Person and assembles its current detail. Its history concern consists of `decision_history`, `activities`, `events`, plus `history_has_older` only for explicitly bounded mode. Default mode remains unbounded and keeps event payloads; bounded mode keeps the newest 50 rows, strips event payload, and returns the three per-stream `has_older` booleans.
- Preserve each existing query's actual scope, related loading, `.defer("payload")` only in bounded event history, ordering, reverse-to-chronological presentation and the 50-row `limit + 1` probe. Bounded decision history filters `boundary__run_id=run.pk`; default unbounded decision history currently uses the person's relation without that Run filter. Bounded activity history filters by both `run_id=run.pk` and the person relation; default unbounded activity history uses the person's relation without a Run filter. Event history is scoped by both Run and actor in both modes. Keep these distinctions unchanged in this behavior-preserving extraction; do not describe default decision or activity history as Run-filtered or silently add filters here. Do not infer historical state from current Person or Activity rows.
- `_person_history_page` serves `history_views.person_history` for decisions, activities and events. `history_views.py` validates stream-specific query/cursor names and integer bounds, maps a missing person to 404, and returns the projection page as JSON. Keep all HTTP behavior there.
- Decision and activity event row mapping reuse `_person_decision_history_payload`, `_person_activity_history_payload`, and `_person_event_history_payload` from `world/person_history_payloads.py`. Preserve `include_id` and `include_payload` choices. Do not edit those established row mappers in this slice.
- `world/test_person_history_api.py::PersonHistoryApiTests` covers full/default versus bounded detail, latest-window behavior, `history_has_older`, exclusive decision cursors, activity `(created_sequence, id)` tie-break, actor-event scope and payload privacy, bounded SQL-limit/query shape, invalid stream/cursor requests, and missing Run/person responses.
- `world.views.person_detail` continues to call `serialize_person` and `world.history_views.person_history` remains the dedicated paginated HTTP endpoint. No view or route changes are planned.

## Domain-first placement

The target is Django-style domain packages inside the installed `world` app. Each domain owns its `views.py`, `urls.py`, services, serializers/projections, and applicable tests; the root URLconf composes package URLconfs, and each package defines its own route names. Use namespaced `reverse()` for route construction, with no HTTP calls between local views and no permanent centralized views, URLs, serializer, or service registry. The current `world/api/projections/person_history.py` is transitional; the active #357 package batch moves the history route/handler/projection/test cohort under `world/history/`. Keep the existing row/query/privacy contracts. Preserve legacy `world.history_views` only while current callers require it, and remove it after exact import, string, reverse-name and patch-target scans plus focused endpoint tests. Map remaining mixed transport families in `world/views.py` to their domain packages in subsequent cohesive batches.

## Extraction boundary and invariants

Create `world/api/projections/person_history.py` with two private helpers: one that returns the history fields for the person-detail response for full/bounded mode, and one that performs the existing paginated stream query/projection. `people.py::serialize_person` calls the history helper using the already-resolved `run`, `person`, and bounded-mode flag, then includes its returned fields in the existing response. Update `history_views.py` to import the page helper from the new module. Preserve the current helper contract only if an exact current consumer or patch target is found; otherwise remove the old private definition/import.

The new module may own only read-only history query/projection work and payload-mapper calls. It must not change current-state owner query, HTTP request parsing/not-found behavior, event history coverage semantics, person knowledge, meal/reception/room-visit projections or write/runtime ownership. Keep imports acyclic: `person_history.py` may import the existing payload helpers and models; `people.py` and `history_views.py` may import its helpers; it must not import either caller.

## Validation and review

1. Run the complete class on the exact reviewed base after extraction and after any shared-head refresh. Preserve its assertions for default/unbounded compatibility, bounded newest-window flags, cursor exclusivity and ordering, cross-run/person isolation, payload privacy, SQL limits and invalid-request HTTP behavior.
2. Review coverage for response and query contracts. Add a behavior test only if the source audit finds a real untested contract gap; do not add module-shape/change-detector assertions.
3. Prove at least one meaningful existing history assertion fails when its behavior is temporarily broken (for example, reversing event chronology or including event payload in bounded mode), restore the implementation and rerun the class. Do not commit mutation receipts.
4. Run Ruff on changed production files, `py_compile` where useful and `git diff --check`. Get a fresh exact-diff review and hand the reviewed owner commit to the manager for sequential integration into rolling accumulation PR #357.

## Stop conditions

Stop if the extraction would require changing history coverage, causal interpretation, any existing query-scope distinction, privacy semantics, default versus bounded semantics, page cursor/ordering or HTTP contracts. Do not bundle serializer redesign, query optimization or writer/coverage changes.
