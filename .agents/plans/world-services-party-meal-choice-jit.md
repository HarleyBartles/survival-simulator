# Party meal decision application extraction JIT

Status: implementation began under the prior fresh exact-plan PASS at shared head `6e09ec4dee51e38591afb8b26733b178cddff4c9`. The party-meal source was reviewed and implemented on the `7e7441a59a48f7e185e2f8b5e5d453a4c6d57c7c` main base. Manager-owned PR #357 has since advanced to exact head `f264478468381c669d686a7a237c0d1cc3ad7966`; that delta is docs-only. The source extraction was replayed onto that exact head in candidate `98177776`, preserving the same source behavior and lookup boundary. Refresh review and final validation on the #357 candidate are pending.

## Objective and boundary

Move the `PartyMealProposalOption`, `PartyMealResponseOption`, and `PartyMealCancellationOption` application branches from `world.services._apply_boundary` into `world.restaurant.party_meal_choices`. The three branches form one restaurant operation family: propose a party meal, respond to a direct invitation, or cancel a pending plan. Keep the call inside `_apply_boundary`'s existing Run/Boundary unit of work. Do not move the transaction, locks, boundary status, decision application, generic `decision_applied` event, activity-history projection, event sequence initialization, final boundary save, revision update, receipt, freeze or refresh behavior.

The new module must not import `world.services`. Keep the call-time lookup of `_party_meal_proposal_context` injectable from `world.services`, because the saved roster and schedule evidence are revalidated at application time and service callers/tests may patch that lookup. Keep all ORM effects on the current transaction. The helper returns only the updated event sequence, operation event kind and option-payload additions needed by the existing coordinator; it does not commit or own generic history.

## Current source evidence

At the reviewed source base, `_apply_boundary` contains about 230 lines across these adjacent cases:

- Proposal: detects an earlier same-boundary proposal for the same party/window and records a superseded outcome, otherwise rechecks owner-scoped roster/schedule evidence through `_party_meal_proposal_context`, locks the evidence and invitees, creates a plan and ordered invitation events/rows, and delivers owner-scoped reported Evidence.
- Response: locks the recipient's invitation and its plan/causal events, validates the frozen owner-specific invitation context, records a causal superseded response when a prior same-boundary cancellation wins, otherwise applies ACCEPT/DECLINE/WITHDRAW and creates an experienced response Evidence row.
- Cancellation: locks only the initiating owner's still-pending pre-opening plan, creates the cancellation event, cancels pending invitation rows, and emits ordered participant-specific notices and reported Evidence for each pending or accepted recipient.

The operation is cohesive under existing `world.restaurant` and ADR-0039/0041. The transaction and event-sequence owner remains `_apply_boundary`, because same-boundary proposal/cancellation ordering is observable and a plan cancellation may supersede another answered decision in that same boundary. Models stay in `world.models`; no migration, API shape, option schema, provider input, time policy, table allocation or restaurant runtime change is included.

## Compatibility and dependencies

Retain `world.services._apply_boundary` as the only dispatch entry point. Preserve the current service lookup for `_party_meal_proposal_context` by passing it as a collaborator. Other dependencies should be imported directly from their owners (`world.models`, `world.codex`, and standard-library `uuid`). Do not import the service module or move the context reader in this slice. Repository search before editing must confirm all party-meal application branches and any test patch targets; preserve those lookup surfaces.

## Acceptance

- Existing party-meal behavior tests continue to exercise proposal creation, invitation delivery and owner-scoped Evidence, accept/decline/withdraw responses, plan cancellation and participant notification, same-boundary supersession, opening/expiry behavior, accepted cohort snapshot and downstream table joining.
- Preserve exact event kinds, sequence order, actors, location, causal decision/event links, payload keys and Evidence privacy/source/learned/effective times.
- A stale or mismatched frozen proposal/invitation/cancellation raises the same `DecisionError` and rolls the entire boundary back as before.
- Concurrently answered party operations retain deterministic request order from `_apply_boundary`; a same-boundary cancellation or proposal does not acquire a second transaction or change the existing supersession rule.
- No schema, migration, public API, serialized option, scheduling, service or restaurant behavior change.
- Fresh exact-diff review confirms the module is a one-way domain dependency and no Run/Boundary orchestration has moved.

## Validation

Run `world.test_party_meal_plans.PartyMealInvitationTests` and adjacent affected `_apply_boundary` tests first, then the required Django `--parallel 4` suite for source changes. Run Django checks, migration drift check, Ruff for changed Python files, compileall and `git diff --check`. Existing behavior coverage appears extensive, so add no test solely to assert module placement. If a genuine uncovered external behavior is found and a test is added, prove it fails under a targeted behavior mutation, restore the implementation, and rerun it.

## Handoff

Commit the reviewed JIT/parent route and implementation separately on the owner branch, then hand exact commits and validation to the manager for sequential cherry-pick into PR #356. Do not change the shared integration branch or create a separate PR to `main`. Refresh this JIT and exact review if the shared source head advances before handoff.
