# D1 Reception accommodation option ownership JIT

## Goal and exact base

Move the remaining staff accommodation decision-option projection from `world.rules.build_options` into the existing pure Reception option module at exact base `dac261353ea14ed429ebdbff25a192836add77e9`. This is an ownership refactor for the existing D1 mechanics. It adds no room, allocation, consent, event, or service behavior.

The source range is the current contiguous accommodation family in `build_options`: optional time-sharing request, staff accommodation request, owner-scoped exclusive offer accept/decline, holder coallocation accept/decline, owner-scoped time-sharing phase choices and cancellation, and the temporary-room-release suppression/related `StaffRoomReleaseOption`. The latter stays a Reception-owned option because its suppression is a consequence of a live successor-release phase. Preserve its current position at the end of this family. `world.rules` still owns general option composition and `build_packet` still owns frozen packet construction and typed context inclusion.

Current test owners: `world.test_rules.StaffAccommodationAndSleepEligibilityTests` covers staff request premises, a pending offer replacing a duplicate request, and ordinary room-release eligibility; `world.reception.test_service` has real frozen request and exclusive-offer paths; `world.test_staff_room_coallocation` covers recipient-only packet delivery, accept/decline ordering, privacy and aggregate visibility; `world.test_staff_room_time_sharing` covers real frozen holder/requester packets, consent, handover, successor release, expiry and stale-generation behavior. These application tests remain unchanged except for a focused frozen-option ordering assertion if the audited gap below is confirmed.

## Bounded implementation and interface

Extend `world/reception/decision_options.py` with a pure `build_reception_accommodation_options` function. It receives the existing already-resolved values: `PersonState`, simulation time, visible reception location or `None`, reachable location codes, the derived interruption context and request-start eligibility fact, accommodation-policy-known and feature-enabled booleans, optional exclusive-room-offer and coallocation contexts, and the ordered time-sharing contexts. It performs no query and imports neither `world.rules` nor `world.services`.

Return an immutable typed projection with an ordered tuple of Reception-owned accommodation options and the boolean/fact needed by the general composer to suppress an ordinary room release while a `successor_release` context exists. Use explicit output types for accommodation request, time-sharing request, exclusive offer, coallocation, time-sharing phase, and release options. Reuse the existing option/context types and current options' stable IDs/actions/text.

Preserve current order: time-sharing request, accommodation request, exclusive offer accept then decline, coallocation accept then decline, each owner's time-sharing phase options in source order with its cancel option following the phase-specific action(s), then eligible ordinary room release. The room-release output remains suppressed when any matching owner context is `successor_release`. Keep the input collection order; do not sort, deduplicate or combine contexts.

Preserve exact eligibility and snapshot behavior. Requests still require staff/off-shift/profile, threshold fatigue, no personal room, owner-known policy, known/reachable reception, staff access and an interruptible current activity. The time-sharing request additionally requires its per-Run flag and a future next-shift interval. The ordinary accommodation request remains suppressed by an existing offer. Offers and coallocation choices remain visible only to their `owner_id`; offer expiry remains frozen data for downstream application-time validation. Time-sharing choices remain restricted to the matching owner and existing typed phase, generation, allocation-event sequence and deadline facts. Do not infer a room, expose another person's response, or change consent/agency. Qwen supplies only language-level selection over the frozen typed alternatives; eligibility and mechanics remain code-owned D1 rules.

Leave reception choice application modules, `world.services`, provider resolution/attribution, Run advance orchestration, engine, event/evidence persistence, `decision_option_intention` mappings, and frozen packet schema/context inclusion unchanged. No manager parent or knot-map changes.

## Behavior and test coverage

Retain the separate existing request-premise tests for policy knowledge, fatigue threshold, personal allocation, off-shift duty, reachability, and request wording with coallocation disabled/enabled. Retain the pending-exclusive-offer suppression plus its accept/decline pair, and the ordinary room-release live-grant/awake/outside/low-fatigue cases.

Retain real frozen D1 packet/application coverage: `off_shift_staff_may_choose_a_grounded_accommodation_request` in `world.reception.test_service`; owner-only exclusive room offer response, cancellation and exact-deadline staleness cases there; recipient-only holder packet and ordered accept/decline plus private requester aggregate in `world.test_staff_room_coallocation`; and frozen holder/requester packets plus unanimous consent, explicit handover and successor release in `world.test_staff_room_time_sharing`. Keep the existing non-owner/bystander and stale generation/deadline assertions independent because they prove different privacy and revalidation boundaries.

The exact option-order contract currently has a strong frozen-packet assertion for coallocation, but the time-sharing phase packet tests mainly select individual actions. Add a narrow exact ordered-action assertion to the real frozen holder-consent packet test only if source/test inspection confirms it currently offers `holder_accept`, `holder_decline`, then `cancel`. Prove the assertion is sensitive by temporarily moving the cancel option ahead of the consent pair in the new helper, confirm that test fails on the ordered action list, and restore the reviewed implementation. If that exact packet has another valid option ordering or the mutation does not fail for that cause, do not force the assertion; retain existing evidence and record the observed order.

Do not consolidate independent tests that prove different owner visibility, no-room/ineligible, deadline, privacy, consent, replay or stale-generation behavior. Do not add tautological builder-only tests as a substitute for real frozen-packet use. Do not broaden to provider/model calls or operational Runs; Django fixture Runs remain test-database-only.

## Validation and review

Commit this capability JIT before source edits and obtain fresh independent exact-plan PASS at the exact base. Run the focused request and room sharing behavior tests: `world.test_rules.StaffAccommodationAndSleepEligibilityTests`, relevant `world.reception.test_service` request/offer tests, `world.test_staff_room_coallocation`, and `world.test_staff_room_time_sharing`. Include the targeted ordering mutation proof only if the specified assertion is added. Run Python compilation for changed Python files and `git diff --check`. Obtain fresh independent read-only exact-diff review after implementation and resolve findings with relevant validation/review repeated.

## Acceptance and stop conditions

- The existing Reception option module owns the complete bounded staff-accommodation option projection; `world.rules` remains the general composer and packet constructor.
- Owner eligibility, request/offer/consent phases, deadline/generation facts, privacy, option contents and sequence remain unchanged in direct and real frozen packet paths.
- Existing application, persistence, event, Qwen/provider and Run orchestration behavior remains untouched.
- Focused tests pass; any new order assertion is demonstrated red under the planned ordering mutation; exact diff review passes.
- Stop and report if the refactor needs a changed packet contract, service query, application handler, event/persistence move, or unresolved policy choice.

## Plan custody checkpoint

The predecessor `.agents/plans/d1-reception-decision-composition-jit.md` describes the already-promoted Reception inquiry/service-wait option extraction present in this exact base. Its inbound links were audited and none remain. The manager-owned PR #373 checkpoint commit `d897c1a68b7ada8439d7148ae2dbdcc9e21830da` retires that completed JIT; this owner branch does not duplicate the manager's deletion. Preserve `.agents/plans/06e-reception-service-capacity-setting-jit.md`, which is future capacity-setting work and is not promoted by this option-ownership slice.
