# Person-history payloads domain-package JIT

## Authority and exact base

This is a behavior-preserving package move of pure person-history payload functions. Exact source base is current main `a532f7ee73a948fc83c2aeb7ef3d65a41eef188c`; PR #359 is merged. Its test-package move changes one validation label, and its Run snapshot extraction adds a disjoint import and removes the old `_snapshot` body from `world/services.py`. Refresh this JIT if main advances before final handoff.

## Exact source and caller map

`world/person_history_payloads.py` is a 71-line, pure projection module. It defines the staff-task offer event-name set plus four row-to-dict helpers: meal history, decision history, activity history, and event history. The helpers do no ORM lookup, list selection, cursor/ordering, privacy filtering, or HTTP work; they serialize already-selected rows.

Current production imports are limited to:

- `world/history/person_history.py` imports the decision, activity, and event payload helpers for detail history and cursor-paged history.
- `world/people/projections.py` imports the meal payload helper for person detail.
- `world/services.py` imports the set and all four helpers at the historical service compatibility surface. PR #359's snapshot import is at the top of the file and does not overlap this compatibility block.

The package-local history handlers/projections are in `world/history/`; person detail remains in `world/people/`. No direct test, patch target, or other tracked production import uses `world.person_history_payloads` or the helper symbols outside those caller modules. Keep `world.services` aliases and the public person/run/history payloads unchanged.

## Bounded change

Move the pure module to `world/history/person_payloads.py`. Update the two domain imports to that owner. Change the `world.services` compatibility import to the new module while retaining each existing alias, including `STAFF_TASK_OFFER_EVENT_NAMES`. Do not change helper bodies, signatures, imports from `world.codex`, data selection, query count/order, event payload inclusion, privacy filtering, route behavior, or response assembly. Do not move `_person_history_page`, `_person_detail_history_projection`, or their ORM queries.

The history package is the owner because three payload helpers format history records and the fourth formats the meal history embedded in person detail; `world.people.projections` can use that Python interface without routing through HTTP. Do not create a generic serializer registry or move the person-detail projection out of `world/people/`.

## Existing behavior coverage and validation

At exact main `a532f7ee`, the moved functions are exercised through the actual response paths in `world.history.tests.test_history_api`, `world.history.tests.test_person_history_api`, `world.people.tests.test_person_detail`, `world.runs.tests.test_run_api`, and `world.runs.tests.test_run_projection_api` (the `HotelRunApiTests` class). Preserve their ordering, cursor, payload-omission, ownership, response-shape and private-history assertions. No new test is proposed for this file move alone; add behavior coverage only if the exact source review finds a real contract gap.

Run the listed history/person/Run API suites by their exact-main dotted labels. Run Ruff on changed Python files, Python compile validation, `git diff --check`, and an exact tracked-source scan for stale `world.person_history_payloads` imports. Verify the retained `world.services` bindings resolve to the moved helpers and that no public route, response, query, transaction, schema, migration, provider, Run or simulation behavior changes.

The reviewed move is now implemented in the owner worktree. Obtain a fresh exact-diff review and applicable validation on the final candidate, then hand the reviewed owner commit to the manager for sequential integration into the rolling accumulation branch; do not open a per-batch PR.

## Stop boundary

Stop if an unlisted consumer relies on `world.person_history_payloads` as a public module, if changing the compatibility import alters a `world.services` patch path, or if the helper bodies require behavior/query changes. Report the exact dependency and keep the code in place until the boundary is reviewed.
