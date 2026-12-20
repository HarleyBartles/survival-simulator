# Restaurant entrance information and sign reading extraction JIT

Status: JIT for the Session 2 rolling hotel-operations candidate. Exact PR #357 refresh base is `f264478468381c669d686a7a237c0d1cc3ad7966`, based on merged main `7e7441a59a48f7e185e2f8b5e5d453a4c6d57c7c`; the PR-head delta is docs-only. The owner candidate through `e8758a02` contains the reviewed party-meal and meal-wait batches plus this entrance information operation. Fresh exact-plan review of the refreshed parent/JIT and exact-source review are pending. This is the next restaurant information operation within the same workstream; it is not a standalone PR or a new behavior policy.

## Scope

Move the existing restaurant entrance sign information lifecycle into `world.restaurant.entrance_information` while preserving the single installed `world` Django app, current typed option/route, service facade, event order, owner-scoped knowledge, and Run transaction boundary. The lifecycle has three current source seams:

1. `world.runtime.advance_events.materialize_advance_events` derives the public sign event immediately after each validated `restaurant_entrance_secured` or `restaurant_entrance_reopened` source. Move only the stable sign event-kind/payload construction into a domain helper. Keep source event persistence, sequence allocation, causal ordering, notice event persistence, and the surrounding Run transaction in the runtime coordinator.
2. `world.services._latest_restaurant_entrance_sign_event` queries the current public restaurant entrance sign. Move its query to the domain package and retain the same `world.services` compatibility name. `freeze_decisions`, `_apply_boundary`, and the runtime event materializer must continue resolving the existing service callback at call time.
3. The `RestaurantEntranceSignReadOption` application branch in `world.services._apply_boundary` validates the frozen sign against the latest public sign, records the explicit owner read event and owner-scoped Evidence, and returns the same option payload. Move sign-specific validation and source-linked event/Evidence creation to the domain package. Keep `_apply_boundary` ownership of its Run/Boundary unit of work, locks, revision/fence checks, generic event sequence, intention refresh, retry selection, receipt, and commit.

Do not move or alter physical entrance state transitions, locked-route failure/candidate persistence, generic notice distribution, the reception board, restaurant option generation, door policy, or any shared Run coordinator. Do not add a route, schema, API, model, or ADR change.

## Source and behavior contract

- Only a valid secured/reopened restaurant entrance event emits a sign event. The sign uses the configured public restaurant entrance board, the stable sign ID, a strictly increasing version, and exact existing open/closed text. Its event sequence follows the source event immediately and its `causal_event_sequence` identifies that source. First sign is `RESTAURANT_ENTRANCE_SIGN_POSTED`; later transitions are `RESTAURANT_ENTRANCE_SIGN_UPDATED`.
- A frozen read is valid only for a guest or staff member at `corridor-f0`, when the selected sequence still identifies the latest same-Run public sign with a recognized `door_state`. A newer sign between freeze and application makes the selection stale.
- A successful read records one `RESTAURANT_ENTRANCE_SIGN_READ` event at the current boundary sequence, linked to both the exact sign event and the selected decision. It records one Evidence row owned by the reader, keyed by the source sign sequence and using the exact displayed state/text. No bystander Evidence, trip, activity, meal order, seat claim, or implied interpretation is created.
- When the reader's current intention is `HANDLE_NOTICE`, the existing application clears it without an `INTENTION_ABANDONED` event and retries only that person. Preserve this caller-owned behavior and event order.
- Physical exposure candidates remain separate from sign reading and Evidence under ADR-0050. Do not infer reading from presence or a locked-door failure.
- Preserve the call-time patch points: `world.services._latest_restaurant_entrance_sign_event`, `world.services.advance_to_next_boundary`, provider lookup, and the domain's existing `WorldEvent`/`Evidence` model managers.

## Behavior coverage

Move `LockedDoorPersistenceTests.test_explicit_sign_read_is_owner_scoped_and_does_not_start_the_trip` from `world/test_services.py` to `world/restaurant/test_entrance_information.py`, keeping its real freeze/provider/apply/refreeze path and assertions. Keep tests that validate locked-door transition, event order, physical exposure candidates, and atomic rollback in `world/test_services.py`; those exercise the Run advance coordinator rather than the restaurant application.

Add one focused stale-choice behavior test under `world.restaurant`: freeze a valid read option for sign version N, persist a newer public sign before applying the old answer, and verify application rejects the old option without creating a read event or Evidence or changing the owner's intention. Prove the assertion is falsifiable by temporarily removing the latest-sign/selected-sequence comparison, then restore the implementation and rerun the test.

Run the focused restaurant information and locked-door tests, relevant boundary/replay tests, applicable Django checks and migration drift check, and the required full Django suite with `--parallel 4` before handoff. Run static checks on changed modules and `git diff --check`. A test that checks imports or module placement alone is not acceptable.

## Review and handoff

The source implementation began under the prior exact-plan PASS. This refresh is based on PR #357 head `f264478468381c669d686a7a237c0d1cc3ad7966`, whose intervening delta is docs-only; it gates current-base plan/source review, validation and handoff without implying the already authorized edits were premature. Get fresh independent exact-plan review of this refreshed JIT plus parent/workstream routing, then fresh exact-diff review and applicable local validation for the final candidate. Hand the reviewed commits to the manager for sequential integration into PR #357; do not create a separate PR or change the shared integration branch. If PR #357 advances while this batch is in progress, refresh this JIT and source diff against the manager's exact current head before final review and handoff.
