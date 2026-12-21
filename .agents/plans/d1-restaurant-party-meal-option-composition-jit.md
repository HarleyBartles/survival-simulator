# D1 restaurant party-meal option composition JIT

- Status: Active implementation plan
- Exact starting base: `c1874560f9eb152f689c9e206804c68f3bedb93b`
- Owner slice: Session 3 D1 domain-option composition
- Scope: move party-meal proposal, invitation response and cancellation option composition from `world/rules.py` to the owning `world.restaurant` package without changing packet behavior.

## Goal and acceptance

`world.restaurant` owns the party-meal option constructors and their local state-to-option mapping. `world.rules.build_options` retains its public signature, receives the same already-resolved owner-specific inputs, and appends the same option objects in the same order at the same point in the packet's option sequence. Proposal eligibility remains sourced by `world.restaurant.party_meal_context.party_meal_proposal_context`: guest role, active food intention, owner-scoped check-in roster and meal schedule evidence, actual membership, next eligible service window, and absence of an existing plan. Response and cancellation eligibility remains the service's owner-scoped input; no new query or other-person state is added in the option layer.

The frozen `DecisionPacket` and `DecisionEnvelope` preserve candidate IDs, intention mapping, typed payload fields, provider criteria, and option ordering. Applying a selected option remains owned by the existing restaurant choice/application path. This is an ownership refactor, not a new eligibility rule or packet contract.

Acceptance:

1. The existing `party_meal_proposal_context` remains the authoritative gate for guest role, party membership, `obtain_food` intention, owner-scoped evidence, schedule window and existing-plan checks. The new option mapper only projects a non-null pre-resolved context, with its current guest-role guard retained; it preserves the proposal's service window, opening time, invitee IDs and evidence IDs.
2. Pending owner-scoped invitations yield accept and decline choices; accepted invitations yield withdraw; declined, withdrawn, expired, and cancelled statuses produce no response choice. Malformed unknown status values keep the current enum-validation failure behavior. Cancellable owner-scoped plans yield cancellation choices. Non-guests receive no party-meal choices.
3. The end-to-end restaurant packet/apply tests continue to prove an initiator proposal creates private pending invitations without waking or ordering for invitees, and a recipient makes an independent choice.
4. The option payload and order from `build_options` remain unchanged for proposal, responses and cancellation. The existing D1 freeze/apply path still validates a selected option against the frozen packet and preserves replayable choice ownership.
5. `world/providers/views.py` remains unchanged unless the separate readiness triage below proves a reachable contract issue.

## Source and ownership map

- `world/restaurant/party_meal_context.py::party_meal_proposal_context` already owns data eligibility and derives proposal inputs from the initiator's own check-in evidence plus verified party membership and the Run schedule. Keep its query and policy unchanged.
- `world/services.py::_party_meal_proposal_context` and freeze-time owner-scoped party invitation/cancellable-plan collection are out of scope and remain unchanged.
- `world/rules.py::build_options` currently converts the proposal context and owner-scoped invitation/cancellation rows into `PartyMealProposalOption`, `PartyMealResponseOption`, and `PartyMealCancellationOption` objects. Replace only that contiguous party-meal construction block with one call to the new restaurant option function. Leave imports/types needed by other rules unchanged; do not edit services, engine, decision resolution, provider execution or Run views.
- Add `world/restaurant/decision_options.py` as a dependency-neutral pure option mapper. It may import the existing typed payload/enums from `world.codex`. It must not import `world.rules`, query models, access providers, or resolve eligibility outside the inputs described above.
- Add `world/restaurant/test_decision_options.py` for pure status/owner-role behavior. Preserve the existing end-to-end coverage in `world/restaurant/test_party_meal_plans.py` and packet/composition coverage in `world/test_decision_composition.py` and `world/test_rules.py`.

## Implementation tasks and validation

### Task 1: Freeze a behavior characterization and API

Add focused tests for the package option mapper covering: proposal field preservation, pending accept/decline IDs and labels, accepted withdraw, declined/withdrawn/expired/cancelled statuses produce no response option, cancellation field preservation, and non-guest suppression. Malformed unknown statuses keep current enum-validation failure behavior. Include a frozen packet path assertion using the existing `PartyMealInvitationTests._propose` journey or a focused existing test, asserting the candidate IDs/types remain visible to the recipient only. Avoid testing private implementation shape.

Run the package test labels and relevant packet/composition labels before extraction. Record the exact baseline result in the owner card only.

### Task 2: Move only option mapping

Implement one pure function in `world/restaurant/decision_options.py` that accepts the current proposal context, `is_guest`, invitation rows and cancellable-plan rows, and returns an immutable tuple of the three existing typed option families in the existing order. Copy current strings, stable ID formats, enum handling, fields and zero duration exactly. In `world/rules.py`, replace the existing party-meal block at its current position with a call using the same inputs and role flag. Keep the `build_options` signature and return list contract unchanged.

Run focused tests:

```powershell
python manage.py test world.restaurant.test_decision_options world.restaurant.test_party_meal_plans world.test_rules world.test_decision_composition
```

### Task 3: Prove test sensitivity and preserve the end-to-end path

For each new or materially changed negative assertion, temporarily remove the rule it protects and run the narrow test, confirming a failure for that assertion; restore the source immediately, verify the diff, and rerun the narrow test green. At minimum, prove that making the option mapper ignore the non-guest guard makes the non-guest test fail, and that mapping an accepted invitation as pending makes the accepted-withdraw test fail. Do not retain mutation edits or test-result receipts in the repository.

Run the party-meal end-to-end suite plus decision packet/composition tests, `python -m compileall world/restaurant/decision_options.py world/rules.py`, and `git diff --check`. Existing D1 provider/frozen-packet behavior stays covered without provider/model calls. No full local gate is required; the repository pre-commit hook runs its configured gate.

## Provider readiness passthrough triage

At this base, `world.providers.views.decision_provider_catalog` calls `decision_provider_readiness()` directly and merges its result into the System One catalog item. The current reachable function calls `probe_system_one()`, whose all return branches use the fixed `_result` builder, then overwrites `fallback_ready`; `_result` emits the fixed keys `status`, `version`, `model`, expected/output context lengths, `action`, `fallback_ready`, and optionally `loaded_context_tokens`. The view does not accept request-supplied diagnostic keys. The existing API test's mock also returns the intended fixed shape.

Initial disposition: retain/defer the allowlist change because arbitrary key forwarding has not yet been shown reachable from the production builder. Reopen if the readiness builder begins returning vendor JSON, diagnostic dictionaries, plugin output, or any other untrusted/dynamic mapping, or if a reachable catalog caller supplies such a mapping. If that is confirmed during the source audit, update this plan before editing provider code and add a failure-sensitive API test with sentinel unknown keys. Do not change credentials, readiness probing or provider execution in this slice.

## Review focus and exclusions

- Compare serialized option dumps and candidate order on the same packet before and after extraction.
- Verify no data-loading/query work moved out of the service's owner-scoped projection.
- Verify decision packet D1 composition still includes each option ID and action-to-intention mapping and selected IDs remain valid against the stored frozen packet.
- Verify invitation response privacy remains per-recipient and a proposal does not imply another guest's consent or meal choice.
- Verify provider attempt provenance and replay behavior are unaffected because no provider, answer application, event or replay code is changed.

No edits to `world/engine.py`, `world/services.py`, housekeeping, Run views, decision resolution/provider execution, credentials, schema, API contracts or studies. No simulation Run and no provider/model call.

## Execution strategy

Use a native, single-owner implementation with independent read-only reviews at the plan and final-diff gates. The two source changes are tightly coupled (one new pure package mapper and its single compatibility callsite), and the existing end-to-end restaurant suite supplies the integrated path proof; separate implementer tasks would add context handoffs without separating the transaction or packet contract. A separate reviewer is retained because exact-plan and exact-diff independence are required.

## Handoff evidence

Deliver exact base and owner commit/head, changed and retained test map, mutation witnesses and restored green results, focused test/compile/diff-check results, provider-readiness disposition and reopen trigger, fresh exact-plan and final-diff review outcomes, and confirmation that no helper or other runtime resource remains active.
