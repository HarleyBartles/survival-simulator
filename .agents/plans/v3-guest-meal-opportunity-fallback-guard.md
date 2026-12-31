# V3 Guest Meal Opportunity Fallback Guard

## Goal

Make a due definition-15 guest meal opportunity visible to the Run choice projection and advance guard, so the worker resolves it instead of advancing past the scheduled attention boundary.

## Evidence

- A live Run on `v3.first_hotel.v15` advanced beyond breakfast's scheduled guest attention times without producing a meal choice.
- For guest-006 at its saved deterministic breakfast attention time, `_guest_meal_opportunity_due` returned true while `next_choice_available` returned false.
- The bounded evidence export is outside the repository at `D:/survival-simulator-data/evidence/runs/guest-meal-opportunity-fallback-guard-run18-20261229.json` on the local Windows workstation.

## Acceptance

- Before a quiet guest's attention time, this fallback alone does not make a choice available.
- At the attention time, the guest's meal opportunity makes `next_choice_available` true and the normal advance guard prevents the Run from crossing the due choice.
- Existing sleep, active-activity, schedule-knowledge, location, and same-window pass suppression rules remain authoritative.
- No choice or meal outcome is forced; the provider still chooses among eligible intentions/actions.

## Implementation

1. Add a failure-first behavior test in `world/v3/test_guest_meal_opportunity.py` that checks the pre-boundary and due-boundary `next_choice_available` results with unrelated staff choices isolated.
2. Confirm the new test fails against the current guard.
3. Include `_guest_meal_opportunity_due` in the guest choice-availability predicate used by the Run projection and advance guard.
4. Run the focused meal-opportunity coverage and relevant local checks; obtain fresh independent exact-head review and all four required hosted checks before integration.
5. After integration, refresh the configured app, verify definition 15, discard disposable Runs through the named command, and rerun the authorized System One observation.

## Architecture and scope

This aligns implementation with ADR-0086 and the existing person-scoped opportunity contract. No new product behavior, schema, ADR, staff meal policy, or provider fallback is introduced.

## Stop conditions

- If a sleeping or active guest becomes choice-available from this guard, stop and preserve the existing interruption boundary.
- If another due condition masks the meal fallback in the failure-first test, isolate that condition without weakening the production predicate.
