# V3 Guest TV Choice Reachability Fix Implementation Plan

> **For agentic workers:** Follow this plan task by task. Keep each change within the defect acceptance below.

**Goal:** Ensure the v3 worker resolves an eligible voluntary guest TV recreation choice whenever the public Run boundary reports that choice available.

**Architecture:** Share the existing recreation eligibility predicate between `next_choice_available` and the worker's guest due-choice scan. Keep choice freezing, provider selection, application, and TV mechanics in their current owners.

**Tech Stack:** Django, Python, MySQL-backed transaction tests, v3 Run worker.

**Execution Strategy:** `manual` - one narrow independent defect with one focused behavior test.

**Spec:** [ADR-0081](../../docs/decisions/0081-v3-guest-in-room-tv-recreation.md)

## Global Constraints

- Keep the guest's TV choice voluntary and owner-grounded.
- Preserve meal, sleep, water, housekeeping, check-in, staff work, and room-access eligibility.
- Preserve scenario definition 11/ruleset v9 gating and existing Run history.
- Keep provider choice separate from engine eligibility and mechanics.

## Review Focus

- A recreation-due guest at 18:00 must reach the guest worker path even when no housekeeper is on shift.
- Missing room TV, assigned-room access, route, pressure, or due review time must continue to suppress the TV choice.
- Existing meal, sleep, and water choices must remain eligible through the same worker path.
- The live observation Run must retain its saved definition and pressure state while this fix is applied.

## Tasks

- [x] Add a focused worker-level test at 18:00 with one recreation-due guest, no other eligible choices, and no due housekeeping work. Assert the worker reaches a provider choice and persists the selected TV episode; first confirm the test fails with `no_eligible_housekeeper`.
- [x] Extract the recreation due predicate in `world/v3/choices.py` and use it from both `next_choice_available` and `world/v3/worker.py::_guest_choice_due`.
- [x] Run the focused test and relevant v3 choice tests. Demonstrate the new test fails when the worker predicate is deliberately removed, restore the implementation, and confirm it passes.
- [x] Update the Stage 5 feature disposition with the resolver reachability fix and keep the mechanics evidence distinct from natural choice frequency or calibration.
- [ ] Review the final diff against ADR-0081 and ADR-0060; request fresh independent exact-head review and run the required checks before integration.

## Stop Conditions

- Stop if correcting reachability requires changing recreation pressure, TV options, staff schedules, or unrelated competing-choice policy.
- Stop if the shared predicate changes the eligibility boundary for existing Runs or non-TV choices.
