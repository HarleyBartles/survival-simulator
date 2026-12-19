# Paginated person-history API projection JIT

## Goal and exact base

This is the next bounded read-side slice under the active people, knowledge, and API projections decomposition goal. Current exact integration base: `50ac97d80a5b7782c34875df10659ae62a57a313`. It includes the person-state reducer extraction from `world.history_views` to `world.api.projections.person_state` and Session 3's Run lifecycle/RunUnitOfWork integration. Comparing the selected source files from `4ac1b01b` to `50ac97d8` confirms no changes to `world/history_views.py`, `world/api/projections/people.py`, their tests, or routes; the Run lifecycle integration is source-disjoint from this slice.

Move the paginated person-history data query and output assembly from `world.history_views.person_history` into `world.api.projections.people`. This is a behavior-preserving read/projection extraction. Keep the request/HTTP view in `history_views` and keep existing public URL names and behavior.

## Source map and ownership

Current `world.history_views.person_history(request, run_id, person_code, stream)` performs two kinds of work:

- Transport responsibilities to retain in `history_views`: the allowed stream check, GET view binding, parsing and validation of `limit` and stream-specific cursor query parameters through `_query_integer`, rejection of unsupported query names, HTTP 400 error mapping, `JsonResponse` creation, and HTTP 404 mapping when the projection reports no matching person.
- Read/projection responsibilities to move together into a helper in `world.api.projections.people`: the run-scoped person lookup, stream-specific owner-scoped decision/activity/event queryset construction, cursor filters, stable order, `limit + 1` page selection, reversal to response order, `has_older` and `next_cursor` calculation, and the existing payload mapping calls.

The helper should accept only validated values (`run_id`, `person_code`, `stream`, `limit`, and a normalized cursor) and return `None` when the run/person pair has no matching person, otherwise the existing response dictionary. The view retains status-code mapping and wraps that dictionary in `JsonResponse`. The helper may use Django ORM models and the existing private payload projection functions already imported by `world.api.projections.people`; it must not import request/response types or call back into `history_views` or `world.services`.

Current route ownership is `config/urls.py`: `person-history` points to `history_views.person_history`. Existing tests exercise the endpoint through that route in `world.test_person_history_api.PersonHistoryApiTests`. `world.api.projections.people.serialize_person` separately owns full person detail and its bounded-history preview. Do not consolidate or alter the detail preview as part of this extraction; its distinct response keys and preview contract remain untouched. No direct callers or monkeypatch targets of the view's local query names were found in the current source/test scan; preserve the view and URL symbol regardless.

## Contracts to preserve

- Preserve the stream allowlist (`decisions`, `activities`, `events`), accepted query names, duplicated/missing/mixed cursor errors, integer bounds, and 400 response bodies.
- Preserve run/person scoping. Decisions remain scoped through `boundary__run_id`; activities remain scoped by run and person; events remain actor-filtered for the requested person.
- Preserve stable pagination semantics: decisions by descending `id`, activities by descending `(created_sequence, id)`, events by descending sequence for selection and ascending order in the returned page; retain exclusive cursors and `limit + 1` detection.
- Preserve existing payload projection calls and privacy behavior. Decision and activity payloads include identifiers on this paginated endpoint; event payloads omit `payload`. Never expose other people's private event details or infer identity from actor/timestamp overlap.
- Preserve existing response keys and JSON value shapes: `stream`, `records`, `has_older`, `next_cursor`, and `limit`.
- Keep `run_event_history`, `person_state_at`, `_query_integer`, event payload mapping, history coverage logic and their current transport/query ownership unchanged.
- No changes to schema, models, migrations, URLs, authorization, status behavior, event meaning/order, or Run/service lifecycle.

## Validation

The implementation was completed on base `4ac1b01b` and is being rebased onto `50ac97d8`. The exact diff must remain limited to the paginated person-history read/projection helper, its view call, this JIT, and the parent-plan status update. Reconfirm source equivalence, tests, privacy, compatibility, and current-main review on the refreshed exact head before handoff.

Run `world.test_person_history_api.PersonHistoryApiTests` and the directly affected `world.test_history_api` endpoint tests, including cursor validation, run/person scoping, event privacy, and the separate person-state and run-event-history endpoints. Confirm the `person-history` route still invokes the original view symbol. Verify any source tests that patch payload helper lookup sites; if one exists, preserve it at the lookup site or map the necessary compatibility name explicitly.

Acceptance requires the existing endpoint tests to pass, no response/status/query/privacy regression in the exact diff, `git diff --check` and Ruff clean on affected Python files, and a fresh exact-head independent review. If the current API module cannot own this query without introducing a cycle or changing privacy/transaction semantics, stop and revise the JIT rather than moving work to views or adding a generic framework.

## Explicit exclusions

Do not move person-state-at coverage/cursor queries, run-wide event-history pagination, URL routing, request parsing, or Django response/status mapping. Do not unify the endpoint with `serialize_person(bounded_history=True)` in this slice. No live Run, provider/model, or shared runtime resources are needed.
