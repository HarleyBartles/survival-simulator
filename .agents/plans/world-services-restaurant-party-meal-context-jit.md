# Restaurant party-meal proposal context extraction JIT

Status: Exact-plan and owner exact-diff reviews PASS. Candidate is carried into manager PR #362; combined-head review and hosted validation are pending.
Exact owner base: `1ee672848e412ef03b4de5b76ec1dad2518e1df6`.
Current main and PR #362 base: `55b8645a014811a9a1be46b76c33f938f7ee53e7`.
Parent workstream: [Hotel operations service-domain decomposition](hotel-operations-service-domains-workstream-jit.md).

## Objective and source boundary

Move the read-only `_party_meal_proposal_context` function from `world.services` into a restaurant-owned module, `world.restaurant.party_meal_context`, and keep the existing `world.services._party_meal_proposal_context` name as a compatibility wrapper. The context is built from this guest's own check-in Evidence, the guest's current party roster, the run schedule, and whether the next eligible meal-window proposal already exists. It supports both frozen option generation in `freeze_decisions` and stale-answer validation in `world.restaurant.party_meal_choices.apply_party_meal_choice`.

The new helper must preserve the existing signature and exact selection rules: return no proposal unless the owner is a guest with a party and `obtain_food` intention; use only that owner's learned `hotel_checkin_information` party-roster and schedule evidence; reject malformed or incomplete roster facts and require the listed guests to match actual party members; match a published meal interval to the current Run schedule; choose the earliest future non-staff meal opening; and suppress an already-created `(party, window, opening)` plan. Preserve support for the current optional preloaded `evidence_by_owner`, `member_codes_by_party`, and `existing_plan_keys` maps used by decision construction.

## Compatibility and ownership

- Keep `world.services._party_meal_proposal_context` callable with its current name, signature and collaborator lookup semantics. Its wrapper delegates to the restaurant-owned implementation without importing `world.services` from the new module.
- Keep `freeze_decisions` calling the existing service wrapper so option construction and patch lookup remain in place.
- Keep `apply_party_meal_choice` receiving the existing wrapper as its `proposal_context` collaborator; do not move boundary locking, proposal persistence, invitation writes, evidence writes, event sequencing or result mapping.
- Do not change typed options, packet fields, evidence privacy, schedule rules, invitation consent, individual meal choice, order creation, API payloads, schema, or accepted decision semantics. ADR-0039 and ADR-0041 remain unchanged.

## Behavior evidence and validation

The actual callers and existing behavior suite are `freeze_decisions`, `world.restaurant.party_meal_choices.apply_party_meal_choice`, and `world.test_party_meal_plans.PartyMealInvitationTests`. Relevant cases include shifted-schedule same-day proposal timing, proposal from check-in facts, private pending invitations without waking or ordering invitees, invitation expiry, decline/cancellation/withdrawal, and deterministic same-boundary competing proposals.

This is a behavior-preserving move. Do not add an import-shape or change-detector test. Run the complete `PartyMealInvitationTests` class and the applicable adjacent service checks on the exact candidate. Review the wrapper and both real call paths to verify the helper's inputs and result remain unchanged. Use a targeted mutation only if a new behavior assertion is necessary; do not create a test solely to prove the extraction occurred.

## Exclusions and handoff

Do not alter `world/engine.py`, party table allocation, meal order/table-claim persistence, meal preparation, invitation lifecycle semantics, RunRuntime, schema or feature defaults. Do not create an individual PR; hand reviewed owner commits and exact validation to the manager for the rolling accumulation. Refresh the source map and plan to the manager's integrated head before any later operation batch.
