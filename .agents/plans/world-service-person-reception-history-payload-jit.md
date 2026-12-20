# Superseded: person reception-history payload extraction JIT

## Status and exact base

- Status: superseded as an execution plan by `.agents/plans/world-people-run-api-projections-workstream-jit.md`. The workstream carries forward the five-status acceptance below. Do not implement this narrow plan independently. Preserve it through successor delivery; then apply Completed Artifact Custody to promote the durable reception contract and retire this artifact.
- Target: manager-owned integration branch `codex/repo-decomposition-integration`.
- Audit base: `be5a5b963e36afa60dc541d30eb28d722a9cc471`.
- This is a behavior-preserving extraction of one requester-scoped person-detail API row mapper. It adds no API fields, route, model, migration, reception behavior, or decision semantics.

## Selected boundary

Move only the inline `ReceptionServiceRequest` history-row mapping from `serialize_person` in `world/services.py` to `world/person_history_payloads.py` as `_person_reception_history_payload(item, simulation_time)`. Keep query construction and response ownership in `serialize_person`. The helper maps these fifteen existing keys:

- `id` (request code), `question_code`, and `status`
- `queued_at`, `deadline_at`, and `remaining_seconds`
- `observed_busy`, `observed_queue_ahead`, and `service_started_at`
- `response_delivered_at` and `closed_at`
- `response`, `source_event_sequence`, `causal_event_sequence`, and `response_event_sequence`

Use the existing typed `ReceptionServiceRequestStatusName` values for the queued and delivered conditions. Compute remaining time as `max(0, deadline_at - simulation_time)` only for queued requests; all other statuses retain `None`. Include the stored response only for delivered requests; queued, in-service, abandoned, and timed-out rows retain `None`. Keep nullable source and response event sequences null when their optional related rows are absent. Do not reconstruct or synthesize event, evidence, response, or timing data.

Keep the current person-owned query in `serialize_person`: `run=run` and `inquiry__requester=person`, selecting `inquiry`, `causal_event`, `source_evidence__event`, and `response_event`, ordering by descending request sequence, limiting to 12 rows, and reversing to chronological order. Keep the call site and `reception_service_history` response key. Add the helper to the existing `world.services` compatibility import block. The history module must remain one-way and must not import `world.services`, views, the engine, RunRuntime, or providers.

## Exact source, caller, and behavior map

At exact integration base `be5a5b963e36afa60dc541d30eb28d722a9cc471`:

- `world/services.py::serialize_person` starts at line 8584; the `ReceptionServiceRequest` query is at lines 8647-8651 and its inline fifteen-field mapper is at lines 8652-8670.
- The serializer's `run` argument supplies current `simulation_time`; person lookup and all ORM query/relation ownership remain in the serializer.
- `world/person_history_payloads.py` owns the existing person decision, activity, event, and meal-history payload helpers. `world.services` imports those helpers in its tail compatibility block at lines 8737-8745.
- `world/views.py:403` calls `serialize_person` for person detail. Route, authorization, and response wrapper remain unchanged.
- `world/test_api.py::HotelRunApiTests.test_reception_projection_shows_capacity_and_delivered_answer_only_to_requester` starts at line 1161. It already constructs delivered reception Evidence and events, requests owner and other-person details, and verifies evidence/event privacy. Its row assertion currently checks only selected fields, so it must be strengthened to assert the complete delivered row and a queued row with a positive remaining interval, null optional links, and no response.

The endpoint assertion must exercise both delivered and queued statuses in chronological request order. Preserve the existing assertion that another person's reception history is empty, plus its known-evidence and event privacy assertions. Do not add a file/import shape test. The assertion must fail if a mapped field is omitted, if a queued response is exposed, if a non-queued row gets remaining time, or if a source/causal/response event sequence is changed.

## Contracts and exclusions

- Preserve requester-only visibility. The response stays within the requester's own `ReceptionInquiryNeed` rows; do not expose another person’s query, queue observation, answer, or evidence.
- Preserve the distinction between an observed queue snapshot and live/global reception state. Do not infer busyness, queue order, delivery, or current road truth from mutable state.
- Preserve delivered response provenance and the exact nullable source, causal, and response event links. Do not change Evidence ownership, effective/learned times, event history, inquiry/request lifecycle, or replay.
- Keep history detached and read-only. Do not add writes, transactions, locks, migrations, model/API/schema changes, or another endpoint.
- Do not move the serializer, queryset, person lookup, reception service summary, service-start/completion logic, notice observations/writers, or `serialize_run` fields.
- ADR-0013 requires detached API snapshots. ADR-0019/0020/0027 govern time-bounded owner evidence and event identity; ADR-0037 remains Proposed and its capacity/service questions are out of scope; ADR-0042 governs existing staff-accommodation use of reception. This structural move changes no ADR status or feature-map disposition.

## Validation and acceptance carried forward to the workstream

1. The pure helper maps exactly the fifteen existing keys and preserves the queued/delivered/null conditions.
2. The existing endpoint behavior test asserts full delivered and queued row values, chronological order, requester-only history, and the existing other-person evidence/event privacy.
3. Prove the expanded assertion fails under a temporary mapped-field or condition mutation, restore it, and rerun the focused `HotelRunApiTests` class.
4. Run Ruff for the helper and inspect baseline findings for touched compatibility files; run `git diff --check` and changed-document relative-link validation.
5. Obtain a fresh exact-plan review before source/test edits and a fresh independent exact-diff review after implementation. Commit on the owner branch for sequential manager integration; do not create a separate PR to main.

## Stop conditions

Stop and report to the manager if the extraction requires changing the JSON shape, requester scope, query/relation loading, sequence order/limit, queued/delivered semantics, causal or Evidence links, source provenance, transaction/lifecycle behavior, model/schema, route authorization, or another owner's source/test hunk. Do not reinterpret Proposed ADR-0037 as permission to change capacity or service behavior.
