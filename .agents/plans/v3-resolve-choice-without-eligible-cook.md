# V3 Resolve Choice Dispatch Without an Eligible Cook Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make generic v3 Run resolution skip new cook work when no cook is eligible and continue to another due owner choice.

**Architecture:** Keep choice resolution provider-backed and owner-scoped. The worker routes to cook resolution when a current frozen or answered cook choice exists, or when a seated order has an eligible cook; otherwise it leaves the cook domain and resolves due housekeeping work. Cook eligibility and order ownership remain enforced by the existing domain functions.

**Tech Stack:** Django, MySQL, v3 Run worker, typed MCP `resolve_run` command.

**Execution Strategy:** `manual` - one dispatch branch and one integration test are tightly coupled; use inline TDD and a final whole-diff review.

**Spec:** [V3 first-hotel invariants](../../docs/v3/first-hotel-invariants.md), [ADR-0030](../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), [ADR-0075](../../docs/decisions/0075-v3-run-scoped-meal-durations-and-timed-eating.md), and [MCP run inspection specification](../specs/v3-local-mcp-run-inspection.md).

## Global Constraints

- SQL and the fenced Run worker remain authoritative for state and command receipts.
- Provider-selected options do not bypass engine eligibility, access, time, ownership, or outcome validation.
- A cook's scheduled duty and voluntary work remain distinct; no work is forced from employment alone.
- Current frozen or answered owner choices keep their existing resolution path.

## Review Focus

- A seated diner with all cooks unavailable must not make an unrelated valid housekeeping choice fail with `no_eligible_cook`.
- A pending cook choice must still reach cook resolution even if no new cook is currently eligible.
- With no cook choice or eligible kitchen demand, resolution must continue through the existing due-choice dispatch rather than fabricate work.

---

### Task 1: Keep generic resolution aligned with available owner choices

**Files:**
- Modify: `world/run_runtime_worker.py`
- Test: `world/v3/tests.py`
- Update: `.agents/roadmaps/version-three/roadmap.md`

**Interfaces:** Consume the current `Run`, `V3ChoiceRequest` statuses, `eligible_cook_for_run(run)`, and existing `resolve_cook_one` / `resolve_housekeeper_one` functions. Preserve the existing no-payload MCP resolve contract.

- [x] Add `test_generic_resolve_skips_ineligible_cook_for_due_housekeeping_choice`: create a seated order, put all cooks outside the Kitchen, persist an answered housekeeping work choice, submit one generic Resolve command, and assert the command completes and creates the housekeeper's visit.
- [x] Add `test_generic_resolve_keeps_current_pending_cook_choice`: persist a current answered cook choice, then make its cook unavailable while another housekeeping choice is due; assert generic resolution reaches the cook choice and returns its existing `stale_cook_choice` failure rather than silently resolving housekeeping.
- [x] Run both tests and verify the housekeeping case fails with `no_eligible_cook` and the pending-cook case distinguishes rerouting from the cook's stale-eligibility result.
- [x] Route to `resolve_cook_one` only for a current pending cook choice or when seated demand has an eligible cook; otherwise continue to `resolve_housekeeper_one`.
- [x] Re-run the focused test and the relevant cook and housekeeping worker tests.
- [x] Update the roadmap's stage 6 note to record the dispatch correction without claiming live off-duty volunteer acceptance.
- [x] Review the diff against ADR-0030, ADR-0075, the v3 invariants, and the MCP specification; no ADR change is expected.
- [x] Commit the plan and implementation on the fix branch.

**Stop conditions:** Stop if the fix requires changing which person owns a choice, changing cook duty/volunteer eligibility, or resolving an option without an existing provider answer.
