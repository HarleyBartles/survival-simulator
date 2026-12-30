# V3 Meal Opportunity Provider Contract Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development or executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ensure a definition-15 guest meal opportunity packet can be sent to the shared decision provider without losing its voluntary pass option.

**Architecture:** Keep the existing typed `MealOpportunityDeclineOption` and shared `build_decision_body` seam. Add provider criteria for that option that communicate the named service window and the no-order/no-pressure-effect consequence of passing. Do not change eligibility, scheduling, packet ownership, meal mechanics, or older Run behavior.

**Tech Stack:** Django `SimpleTestCase`, Pydantic `DecisionPacket`, System One provider adapter with `httpx.MockTransport`.

**Execution Strategy:** `manual` - one provider-contract seam and one focused test file.

**Spec:** Accepted [ADR-0086](../../docs/decisions/0086-v3-guest-meal-opportunities.md) requires the guest to be able to pass the current window and says the provider receives owner-known schedule facts and conditional meal effects. The live observation showed the shared provider builder raises `unsupported_option_contract` on the typed pass option before inference.

## Global Constraints

- Preserve definition-15 option IDs and voluntary choice semantics.
- Keep the shared provider body free of unrelated guest, staff, or Run-private state.
- A pass describes only declining this named opportunity; it starts no order and does not change hunger or thirst.
- Keep meal opportunity eligibility, saved schedule context, recovery, and restaurant outcome mechanics unchanged.
- No schema, migration, provider fallback, or ADR change is needed for this code-contract fix.

## Review Focus

- A real System One adapter call with both standard-meal and pass options reaches `/v1/systemone` and sends exactly the frozen option IDs.
- The pass criterion names the service window and does not imply that food was ordered or consumed.
- Existing shared criteria for standard meal behavior and earlier contract versions remain unchanged.

### Task 1: Prove and fix the provider mapping

**Files:**
- Modify: `world/test_decision.py`
- Modify: `world/decision.py`

**Interfaces:** `build_decision_body` gains a criteria branch for `MealOpportunityDeclineOption`; System One and Jev continue to use the same shared builder.

- [x] Add a failure-first `SystemOneProvider.choose` test using a breakfast standard-meal option and typed breakfast pass option; assert one inference POST and both exact offered IDs.
- [x] Run the focused test before the implementation and verify it fails with `unsupported_option_contract` before inference.
- [x] Add the minimal pass-option criteria mapping using the packet's saved breakfast window; state that passing has no order or need effect.
- [x] Run the focused test and adjacent provider-builder tests; inspect existing v14/v15 choice coverage and old-version provider behavior.

## Stop Conditions

- Stop if the typed option cannot be described from the saved packet without adding unrelated Run state or changing its product meaning.
- Stop if fixing this provider seam requires changing fallback credentials, provider lifecycle, meal eligibility, or saved scenario contracts.
