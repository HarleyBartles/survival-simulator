# Reception service history projection JIT

## Authority and exact base

This is the next source-backed slice in Session 4's active People/history API decomposition goal. The owner branch is `codex/s4-staff-profile-reads-pr360` at `e8096b3f7dc055e398b2b4397a806e4a52a911d2`, based on exact current `origin/main@9ca062fbc5092b74cb126509557bb93deccf4618`. The owner branch already contains the reviewed staff-profile/schedule and roster-validation domain moves. Refresh this JIT and its source map if the owner base or current main advances before the source candidate is frozen.

The latest owner-scoped source audit found the earlier person-knowledge read move already present in `world/people/knowledge_reads.py`; its old `service_domains` path has no tracked Python imports. No repeat migration is proposed for that completed boundary.

## Source map and responsibility

`world/people/projections.py::serialize_person` owns the person-detail composition and its person lookup. Its reception-history section currently imports `ReceptionServiceRequest`, queries only requests whose `run` is the current Run and whose inquiry requester is the selected Person, selects `inquiry`, causal/source/response event relations, orders by descending request sequence, limits to the newest 12, then reverses the bounded rows for chronological output. It shapes each request's status, timing, queue observations, delivered-only response and linked event sequence fields into `reception_service_history`.

Reception already owns the domain package at `world/reception/` and its request choices and service queue modules. Move only this read query and payload projection into `world/reception/projections.py`, as `reception_service_history_for_person(run, person)`. Keep the person serializer responsible for composing the returned list under the existing `reception_service_history` key. This gives reception ownership of its persisted request projection without relocating the People endpoint or making local HTTP calls.

The only production caller is `world/people/projections.py`. The existing `world/runs/tests/test_run_projection_api.py::HotelRunApiTests::test_reception_projection_shows_capacity_and_delivered_answer_only_to_requester` is a cross-domain HTTP contract test: it exercises both `runs:detail` and `people:detail`, plus requester-only evidence/event visibility. Keep it under the Run API integration-test owner as directed by the package plan. Add one focused assertion case there for the newest-12 chronological contract, which the existing five-status/privacy fixture does not currently distinguish. No route, URL name, reverse caller, service, transaction or `world.services` compatibility hunk is needed.

## Scope

- Extract the query and row-to-payload projection unchanged into `world/reception/projections.py`.
- Replace the inline block in `serialize_person` with a call to `reception_service_history_for_person(run, person)` and remove its now-unused `ReceptionServiceRequest` import.
- Extend the existing public API behavior tests with more than twelve requests and assert that the newest twelve are returned in ascending sequence order. Keep the existing status-specific redaction and requester privacy assertions unchanged.
- Do not change models, migrations, app registration, request lifecycle, response schema, query filters, related-object loading, logical-time calculation, API paths/statuses, knowledge exposure, or Run transaction ownership.
- Keep the helper private to the reception domain unless a real caller requires an export. Do not create a facade or generic projection registry.

## Acceptance and validation

- Existing reception history API test continues to cover queued remaining time, non-queued null remaining time, delivered-only response, source/causal/response event sequence values, ordering across status types, and requester-only visibility.
- The new cap case fails if the `[:12]` bound is removed and proves the returned twelve are the newest requests in chronological order.
- Verify the public `people:detail` path still exposes the identical `reception_service_history` payload shape and the Run detail reception capacity contract remains intact.
- Run focused Run/People API tests and the applicable Django checks for the changed Python source. Run `manage.py check`, compileall, targeted Ruff, and `git diff --check`. Compare any whole-file `world/people/projections.py` Ruff finding with exact-base output.
- Obtain fresh exact-plan review before source/test edits. Obtain fresh independent exact-diff review on the frozen implementation candidate and address findings before handoff.

## Boundaries and stop conditions

The source is a read-only projection. Stop and refresh the plan if extracting it requires changing request-state semantics, owner privacy, query or ordering behavior, database transaction boundaries, response shape, or API routing. No database/schema change is expected. Do not edit the manager-owned common parent or shared rolling PR branch; hand the reviewed owner commit to the manager for sequential integration into the current rolling target. Do not create a separate per-batch PR.
