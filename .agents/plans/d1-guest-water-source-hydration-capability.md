# D1 Guest Water-Source Hydration Capability Implementation Plan

> **For agentic workers:** implement this plan task by task and obtain fresh exact-diff review before handoff.

**Goal:** Keep the existing guest-owned hydration journey intact while moving the pure known-water travel option projection and its stale-source eligibility check behind a hydration-domain boundary.

**Architecture:** `world.services` remains the owner of reading persisted owner evidence, current source/access facts and routes, freezing packets, validating and applying selected travel, advancing arrival, and persisting drink outcomes. A small pure module in `world.hydration` receives the existing `CandidateContext` and typed water offerings, produces the existing `DecisionOption` values, and revalidates a frozen option against current typed offering facts. `world.rules` remains the general composer and registers/delegates the provider and eligibility callback without changing packet or application contracts.

**Tech Stack:** Python, Django, Pydantic domain models, unittest/Django test runner.

**Spec:** [ADR-0019](../../docs/decisions/0019-time-bounded-person-evidence.md), [ADR-0020](../../docs/decisions/0020-person-specific-current-understanding.md), [ADR-0024](../../docs/decisions/0024-shared-spatial-geometry-for-simulation-and-display.md), [ADR-0027](../../docs/decisions/0027-event-scoped-personal-evidence-identity.md), [ADR-0035](../../docs/decisions/0035-personal-use-of-assigned-bedrooms.md), [ADR-0049](../../docs/decisions/0049-composable-intention-and-action-decisions.md), and the [simulation invariants](../../docs/v2/simulation-invariants.md). The current water-source disposition is recorded in the Stage 4 / Stage 5 feature-map and roadmap entries.

**Execution Strategy:** One cohesive sequential extraction with focused domain tests and existing frozen-service journey validation.

## Scope and ownership

In scope:

- `world/hydration/decision_options.py`: pure owner-scoped known-water travel option projection and frozen-option/current-offering eligibility check, preserving the current signatures' observable inputs and outputs.
- `world/rules.py`: import/delegate the two functions while keeping the generic D1 catalog, local `drink_water` provider, option registration order, frozen packet and composition ownership unchanged.
- `world/hydration/tests/test_decision_options.py`: domain behavior coverage for water-source projection and stale offering rejection.
- Existing `world/test_services.py` and `world/test_rules.py` water journeys may be run as validation but must not be edited in this slice.

Out of scope:

- Persisted evidence/source-context query, route construction, freeze and packet persistence, selection application, Activity writes, engine travel/arrival, hydration effects, Run/runtime transaction or fencing, staff/housekeeping, provider/model calls, and live Runs.
- New source policies, D1 option semantics, option IDs/order, reason/label wording, route timing, thirst thresholds, drink duration, ADR semantics, or API/schema changes.

## Observable acceptance

1. The same owner and same typed water offerings produce the same typed options, IDs and order as the current `world.rules` implementation.
2. Travel is offered only when the owner has qualifying thirst and owner-linked completed-drink evidence, the source is known, visible and reachable, the route begins at the owner location and ends at the source with positive duration, the source exposes local `drink_water`, the owner has role/room/party access, and the source setting is eligible for that role. Activity-specific due-work precedence, deferral and non-interruptible-activity rules remain unchanged.
3. A different person's source evidence cannot be supplied to or leak through the owner projection. No qualifying source yields no travel option. Unreachable, inaccessible, foreign-party, staff sleeping-room, invalid-setting and invalid-route candidates yield no option.
4. A frozen travel option is eligible only while its exact owner evidence ID, event sequence, target and route still match a current offering. A changed or removed offering is rejected before an Activity or hydration effect is applied by the existing service boundary.
5. Travel remains effect-free for thirst. The existing real service journey still demonstrates a fresh local `drink_water` choice after arrival and thirst changes only when that local drink completes.
6. Existing catalog composition and all non-water option behavior remain unchanged.

## Implementation sequence

1. Add the hydration package and pure domain functions. Move the existing projection and eligibility logic without changing its behavior. Keep dependencies one-way: hydration may import `world.codex`, `world.room_use`, and the shared `CandidateContext`; it must not import `world.rules`, `world.services`, `world.engine`, or persistence models.
2. Change only the `world.rules` imports and callback registration needed to delegate to the package. Preserve `_water_offering_provider` and generic `drink_water` registration unless direct inspection proves one is redundant without changing composition.
3. Add focused tests that invoke the real domain provider with typed owner/context/offering facts and test one condition at each distinct boundary: owner evidence identity, known/reachable/accessibility, route integrity, thirst/deferral/interruption, and exact stale-offering mismatch. Avoid tests that only count source functions or freeze implementation shape.
4. Run focused domain tests, existing rule water cases, and the real `KnownWaterSourceCompositionTests.test_owner_source_knowledge_travels_then_gets_a_fresh_local_drink_choice` plus route/offering/access rejection and foreign-evidence cases. Add no production edit outside the stated scope.
5. Perform an exact diff/ADR review and a targeted mutation against an assertion that owns a real behavior claim. The mutation must make the intended focused test fail for that reason, then be restored. Run `git diff --check` and repository docs/link validation for the new plan.

## Risks and stop conditions

- If `CandidateContext` or typed offering facts cannot express the current seam without reaching into a Run coordinator or introducing a new runtime callback, stop and return the exact proposed interface/call sites for coordination.
- If extraction changes option order, eligibility, packet identity, application behavior, evidence privacy, event causality, or the existing local drink completion contract, restore behavior and revise the plan before proceeding.
- Do not claim the full hydration journey solely from pure projection tests; retain the existing service-level journey as the integration evidence.

## Handoff

Deliver the owner commit chain, exact base/head, focused test outcomes and mutation witness to the manager rolling integration branch. The manager owns combined review and hosted checks. Keep this capability plan through its completing integration; custody and retirement are assessed by a later successor only after promotion to main.
