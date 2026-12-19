# Room-visit person/API projection extraction JIT

## Status and exact base

Plan-only JIT for a bounded structural extraction from the manager-designated integration branch `codex/repo-decomposition-integration@0b3ff85d5601c8559710b95e0479ed92fe3a3bd6`. The shared branch contains the integrated person-knowledge read adapter at `446dd773` and Session 3's advance-provider-work extraction at `0b3ff85d`. The repository-wide 62-file screen remains pinned to exact main `353674406c05616a59d072d11ce016cc87655b20`; this source map is refreshed independently against the integration head.

The proposed target is `world/service_domains/room_visit_projections.py`, moving only `_room_visit_latest_outcome`, `_room_visit_requester_payload`, and `_room_visit_occupant_payload` from `world/services.py`. Current exact source ranges are 8965-8985, 8988-8992, and 8995-9001. Their service-facing call sites are in `serialize_run` (9056-9275) and `serialize_person` (9282-9433). Inside the group, `_room_visit_requester_payload` calls `_room_visit_latest_outcome`; after extraction that call resolves within the new module. The module will own the same read-only event lookup and the two payload projections. `world.services` retains all three compatibility names and both serializers retain their query selection, ordering, and call-site lookups.

This is a reviewed plan, not source-edit clearance. Session 2's meal-preparation move and Session 3's next lifecycle slice are active in `world/services.py` and its trailing compatibility-import area. Do not change source or tests until both owners hand off, the manager confirms exact hunk ownership, and this JIT is refreshed to the then-current integration head and passes a fresh exact-plan review. Do not modify either owner's worktree or branch.

## Source responsibility and callers

`_room_visit_latest_outcome(visit)` defines the outcome kinds and queries `WorldEvent` for the same Run with `sequence > visit.causal_event.sequence`, ordered by descending sequence. It returns the first event whose payload matches the request through `request_id`, `room_visit_id`, or `str(activity_id) == str(visit.activity_id)`. Its result is `event_kind`, logical `time`, and `outcome` from payload or event kind. Preserve the exact event-kind set: `RoomVisitEventName.DEADLINE_REACHED`, `RoomVisitEventName.CLEANING_STARTED`, `RoomVisitEventName.REFUSED`, `RoomVisitEventName.SKIPPED`, `RoomVisitEventName.KEY_USED`, `RoomVisitEventName.ACCESS_BLOCKED`, `StaffWorkEventName.COMPLETED`, and `StaffWorkEventName.FAILED`. Preserve the filter, descending order, first-match rule, fallback, and `None` result.

`_room_visit_requester_payload(visit)` projects role, request ID/status/purpose, target room ID/name, requested/deadline times, and the latest outcome. It does not expose individual occupant responses. `_room_visit_occupant_payload(response)` projects the requesting staff member's name and only this occupant's response status/time; it does not expose other occupants' names or answers.

Callers remain unchanged:

- `serialize_run` selects pending/expired requests for requesters and pending responses for occupants. It owns `select_related` choices and per-person mapping; the helper returns the payload for each selected row.
- `serialize_person` selects the latest eight sent and received requests, builds the combined list, sorts by `(requested_at, id)`, and adds the established requested-at value. It owns those queries and history ordering.
- `world.views` retains the run/person HTTP route and response boundary. No route, JSON key, API schema, or payload shape changes.

Static source scan at 0b3ff85 finds no additional service-facing call sites or direct patch targets beyond the two serializers and the internal requester-to-outcome helper call. Existing `world.services` lookup names are retained. The helpers are not imported by any other production module.

## Behavior and architecture contracts

- Preserve ADR-0023's participant-specific private room-visit responses. A requester sees request state and the permitted room outcome, not the occupants' response collection or identities. Each occupant sees only their own response, not another guest's answer.
- Preserve the exact event lookup and causal starting point: only later events from the same Run are candidates, and matching accepts the three existing payload reference keys with the existing string conversion on `activity_id`.
- Keep ORM query ownership and related-object selection in the serializers except for the existing latest-outcome query inside `_room_visit_latest_outcome`. The extraction does not add transactions, change locking, write rows, or alter ordering.
- Keep the module dependency one-way: it may depend on `world.models.WorldEvent` and `world.codex` room-visit/staff-work event enums, but must not import `world.services`, views, providers, the engine, or RunRuntime.
- Re-export the three names at `world.services`. Preserve the serializer's global-name lookups so existing service-side call sites remain replaceable. The moved requester helper will resolve `_room_visit_latest_outcome` within its new module; the exact-base scan finds no patch target for that internal helper name.
- Do not change `RoomVisitRequest`, `RoomVisitResponse`, WorldEvent payloads, evidence, routes, schemas, migrations, staff work, consent rules, or simulation behavior. This is not permission to alter the room-visit policy.

The accepted architecture most directly governing this projection is [ADR-0023](../../docs/decisions/0023-persist-scoped-room-visit-requests.md). [ADR-0013](../../docs/decisions/0013-use-exclusively-owned-run-state.md) continues to govern Run ownership; this move is read-only and does not change that ownership.

## Existing behavior coverage and validation after sequencing clears

- `world.test_api.HotelRunApiTests.test_room_visit_projection_exposes_only_each_participants_own_response` exercises the Run-detail role-specific shapes and person-detail room-visit history, including checks that another guest's name and response do not leak.
- `world.test_services.StaffWorkOpportunityTests.test_all_room_occupants_allow_then_cleaning_completes_once` checks that a later matching `STAFF_WORK.COMPLETED` event is selected and that its completion outcome is represented.
- No new test is selected for a pure helper move. Do not add module/import-shape or line-layout tests. If review finds a genuine behavior-testing gap, propose a falsifiable behavior test before adding it.
- After source ownership clears, run the focused existing API/service tests, compare response values before/after on the same fixtures, inspect all imports and exact patch lookup sites, and run repository-required validation through the pre-commit/hosted gates. Obtain fresh exact-diff review on the final integration commit. No source/test validation runs for this candidate are authorized before sequencing clears.

## Stop conditions and acceptance

Stop and return for manager/product review if extraction requires changing room-visit authorization/consent meaning, event matching, payload fields, query ownership/order, transaction or lock scope, compatibility paths, schema/API contracts, or a dependency cycle. Stop if the shared source/import hunk still overlaps either active owner.

Acceptance after the sequencing gate clears:

1. Exactly the three named helper bodies move to the reviewed module without semantic edits.
2. `serialize_run` and `serialize_person` keep their queries, caller ordering, and response assembly; existing `world.services` bindings remain available.
3. Existing participant privacy and latest-outcome behavior tests pass, and any introduced behavior gap is covered with a genuine failure-first test.
4. Review finds no change to API/JSON shape, event/evidence persistence, transactions, locks, schema, routes, consent rules, or Run lifecycle.
5. Fresh exact-plan and exact-diff reviews pass, and the reviewed commit is handed to the manager for shared-branch integration. No separate PR to main is created.
