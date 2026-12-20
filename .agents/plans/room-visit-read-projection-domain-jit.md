# Room-visit read projection domain JIT

## Authority and exact base

This behavior-preserving extraction places the room-visit read projection with the existing housekeeping domain owner. Exact source base is PR #360 head `060607e92d99c8801380c9e7d49f444fffe6a783`, based on current main `a532f7ee73a948fc83c2aeb7ef3d65a41eef188c`. It includes the person-history payload move, Session 2's time-sharing choice extraction, and a disjoint Scenario test-package move. None touches the selected room-visit module or endpoint callers/tests. `world/housekeeping/visits.py` already owns RoomVisitRequest/RoomVisitResponse write operations, and the initialized `world/housekeeping/` package is the agreed home for those operations. Put this separate read projection in `world/housekeeping/visit_projections.py`; do not create a parallel `world/room_visits` package. Keeping read projection in its own module preserves separation from the write transaction logic while retaining one housekeeping owner. Refresh this JIT if main, the rolling accumulation, or the owned source candidate advances before implementation or handoff. The shared decomposition parent is manager-owned and is outside this child-plan edit.

## Source and call map

`world/service_domains/room_visit_projections.py` defines three helpers:

- `_room_visit_latest_outcome(visit)` queries later `WorldEvent` rows for the same Run and a bounded set of terminal/outcome kinds, newest first. It accepts only a payload reference matching the visit code or activity ID and returns the existing `{event_kind, time, outcome}` projection or `None`.
- `_room_visit_requester_payload(visit)` returns the requester's public projection and latest outcome.
- `_room_visit_occupant_payload(response)` returns only the occupant's own response and request summary, including the requester name.

Current direct consumers are `world/people/projections.py`, which selects up to eight sent and eight received records, and `world/runs/people_projection.py`, which maps the single selected request or response already resolved by `world/runs/projections.py`. Their query ownership, status filters, relation loading, ordering, row selection and top-level response assembly remain in those endpoint projections. `world/services.py` re-exports all three helper names at its legacy compatibility surface. Repository-wide tracked-source and test scans show no other direct module imports or tests patching these helper names.

Move the helper module to `world/housekeeping/visit_projections.py`. Update the two endpoint imports and the existing service compatibility import to the new owner. Do not move ORM selection/query loops, alter the helper bodies or signatures, rename payload keys, or add URL routes. Views continue to call Python projection/service interfaces; no local HTTP calls are introduced.

## Observable behavior and privacy contract

Preserve the separate requester and occupant shapes. A requester sees its own request but no recipient response list or guest names. An occupant sees only that person's response and the request summary; another occupant's name/status must not leak. Preserve `latest_outcome` selection by Run, sequence after the causal event, accepted outcome event kinds, matching request/activity references, and newest-first lookup. Keep Run-detail request/response winner selection and People-detail query limits/order exactly with their current owners.

Current response coverage includes `world.runs.tests.test_run_projection_api.HotelRunApiTests.test_room_visit_projection_exposes_only_each_participants_own_response`, which asserts requester/occupant privacy in Run detail and People detail. Persisted latest outcome behavior is covered by `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests.test_all_room_occupants_allow_then_reconstructed_cleaning_completes_once`. Do not add a file/import-shape test. Add behavioral coverage only if source review identifies an actual uncovered contract.

## Validation and handoff

Before edits, obtain a fresh exact-plan review of this JIT and confirm the source map against the owner base. Then move only this room-visit projection module and update its two endpoint imports and service alias. Run the two exact existing room-visit API and latest-outcome behavior test labels above, followed by Ruff on changed files, compile validation, `manage.py check`, `git diff --check`, tracked scans for old `world.service_domains.room_visit_projections` imports and preserved `world.services` bindings. Obtain a fresh exact-diff review and hand off the reviewed owner commit for sequential integration into the manager-owned rolling PR. Keep the broad goal active and continue from the integrated head.

Stop if current tests reveal a recipient privacy or outcome-selection contract that cannot remain behavior-identical, if an additional consumer depends on the old module path, or if changing the query boundary is required. Report the exact dependency and do not widen into room-visit write behavior, model/schema changes, URL behavior, or transaction ownership.
