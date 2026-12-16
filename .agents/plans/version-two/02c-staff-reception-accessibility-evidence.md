# Stage 2c: staff reception accessibility evidence JIT

**Roadmap:** Stage 2, staff, rooms and hotel services.
**Branch:** `codex/stage2-accessibility-outcomes`.
**Base:** `main@35c78f59278f59e51db36ac43f961ac7b8397be6` (refreshed after Stage 1 PR #145, Stage 7 PRs #148/#149, and offer-expiry PRs #146/#147).
**Status:** Plan-only investigation. No source, test, migration, run, database or provider changes are authorized by this plan.
**Scope:** Evaluate the roadmap gap for owner-visible handling when reception is unreachable. Do not disclose engine-only topology as personal knowledge. Decide from current route, option and event contracts whether a code change is grounded; if not, keep the behavior unchanged and record the dependency on a modeled, owner-experienced route failure.

## Purpose and current evidence

Stage 2 now records a route-less accommodation request as ineligible before creation. The missing question is whether the requester should receive a personal explanation or alternative when they cannot reach the desk.

Current source evidence on the plan base:

- `world/services.py::_reachable_locations` returns locations with a route from the person's current location through the world graph. This is engine-computed reachability, not a persisted observation that the person tried and failed to travel.
- `world/services.py::freeze_decisions` passes reachable locations to `world/rules.py::build_options`; only reachable locations are included in the person's visible location list.
- `world/rules.py::build_options` offers `StaffAccommodationRequestOption` only when the person is off shift, fatigued, unallocated, knows the accommodation policy, knows reception, can reach it, and staff access is allowed. With no route, there is no accommodation option and no event or evidence.
- `world/services.py::_apply_boundary` rechecks route and current eligibility before it records an accommodation request. A successful choice creates a reception inquiry and a travel activity. It cannot represent a failed trip when no route existed.
- `world/engine.py` has no staff accommodation route-failure event. The existing `task_unreachable` work-conflict value concerns task claims and does not represent a person's attempted journey to reception.
- `world/test_rules.py::StaffAccommodationAndSleepEligibilityTests::test_accommodation_request_requires_policy_knowledge_and_all_current_premises` already proves that a no-route case suppresses the request option. Its packet assertion confirms the option is absent, not that the owner learned why.

## Read-only trace result

On `main@35c78f59`, the no-route case does not start a travel attempt: the option is absent at packet construction and stale application independently rejects a selected request without a route. There is no event or owner-scoped evidence that the person tried to reach reception. The route is derived from the world graph; no per-person observation records that a path is unavailable. Adding a private explanation at freeze time would therefore expose engine topology as owner knowledge.

**Recommendation:** keep current option suppression. Defer any owner-visible inaccessible-reception outcome until a modeled travel attempt can produce an attributable route-failure event and owner-specific experience. This JIT adds no code or test. A future Stage 4 route/interaction slice may provide that contract; Stage 2 should then refresh its own JIT and verify that the event reaches only the person who experienced it.

## Design boundary

Do not create an owner-visible "reception is unreachable" event or evidence solely because the engine's current route search returned no path. That would tell the person about hidden route state without an observed attempt or other supported source. A current location known to the person does not establish that every route in the simulation graph is known to them.

The investigation must determine whether an existing person-owned event can support this outcome. If the answer is no, do not add an option, synthetic decision reason, passive wakeup, generic wait, service inquiry, or failed activity. Retain current suppression and identify the smallest future route/observation contract needed before owner-visible handling can be modeled. Do not add a new failed-travel subsystem in this slice.

## Files and interfaces to inspect

- `world/services.py`: `_reachable_locations`, `freeze_decisions`, and the `StaffAccommodationRequestOption` application branch in `_apply_boundary`.
- `world/rules.py`: accommodation request eligibility in `build_options`.
- `world/codex.py`: `PersonState`, `StaffAccommodationRequestOption`, and owner-scoped evidence contracts.
- `world/engine.py`: travel activity outcomes and any existing attributable route-failure event.
- `world/test_rules.py`: `StaffAccommodationAndSleepEligibilityTests`.
- `world/test_reception_service.py`: inquiry arrival and travel persistence coverage.
- `docs/v2/simulation-invariants.md`, Stage 2 in `.agents/roadmaps/version-two/roadmap.md`, the Stage 2 row in `.agents/roadmaps/version-two/feature-map.md`, ADR-0042 and the Stage 2 accommodation design.

## Procedure and exit

1. Reconfirm current `origin/main`, active Session 1 source hunks and review state before any source change. Session 1's Stage 1 work may share `world/services.py`, `world/engine.py` or `world/rules.py`. This plan authorizes no source edits while that overlap is unresolved.
2. Trace whether a staff member can currently begin a reception journey that later fails for an attributable reason. Separate location knowledge, map reachability, physical access and a person's own observed route evidence. **Completed:** no such journey or owner-experienced event exists in the current accommodation path.
3. Validate the existing no-route suppression test against the traced contract. Do not add a tautological test or assert that the engine's current code shape remains unchanged. **Completed:** the test proves suppression and does not claim owner experience.
4. **Completed recommendation:** no grounded path exists. Defer owner-visible outcome until route/travel work persists a real failed attempt; keep service inquiry and current option behavior unchanged. The required future interface is an attributable failed-trip event plus owner-specific experience.
5. Finish as a plan-only evidence PR and leave implementation deferred. If a new route-failure contract is required, stop before implementing it; create a separate reviewed design/ADR and coordinate its scope with the Stage 4 owner.

## Coordination and resources

- Session 1's Stage 1 dinner/observation-window plan is current through PR #145 on main; its live scope may still touch shared `world/services.py`, `world/engine.py` and `world/rules.py`. Keep this branch plan-only until a fresh exact-main check and explicit hunk-level coordination clear any source overlap.
- Session 4's Stage 3 provider work and Session 7's playback UI are separate. This plan uses no provider, model, run, database, API or frontend resources.
- The owned Stage 2 offer-expiry database remains outside scope. Do not inspect or alter it for this plan.

## Review gates

- Obtain fresh independent exact-plan review against the exact main base before publishing this JIT.
- Reconfirm `origin/main` and Session 1 scope before a later source implementation plan or source edit.
- If the investigation concludes that no owner-experienced route-failure path exists, do not implement a hidden-state explanation merely to close the roadmap row.

## Checklist

- [x] Confirm Stage 2 offer expiry merged in PR #146 at `39914209`; roadmap/design status closeout merged in PR #147 at `aeede656`.
- [x] Refresh the planning branch to current main after Stage 1 PR #145, Stage 7 PRs #148/#149, and offer-expiry PRs #146/#147 at `35c78f59`.
- [x] Trace current route, request-option and request-application behavior from source.
- [x] Complete the no-route evidence review and recommend deferral pending a real owner-experienced failed-trip event.
- [ ] Obtain fresh independent exact-plan review and publish this plan-only PR.
