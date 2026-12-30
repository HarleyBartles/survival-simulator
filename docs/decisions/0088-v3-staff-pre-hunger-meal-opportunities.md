# ADR-0088: Offer staff voluntary meals before hunger is due

- Status: Accepted
- Date: 2026-12-30
- Supersedes: None
- Amends: [ADR-0054](0054-curated-versioned-scenario-definitions.md), [ADR-0068](0068-v3-voluntary-staff-meals.md), [ADR-0073](0073-v3-daily-meal-service-windows.md)

## Context

ADR-0068 lets staff choose a standard meal only after their own hunger reaches tolerance during an eligible break or off-shift period. The existing decision packet does not expose meal hours to most staff, so a staff member cannot make an informed choice to eat during service before hunger becomes due. The user's direction is to seed the saved schedule for staff and offer this choice at their existing personal decision boundaries.

## Options considered

- Keep the hunger-only gate. This preserves current behavior but does not let staff make an informed voluntary meal choice at an eligible personal boundary.
- Broadcast meal-service opening to all staff. This creates synchronized attention unrelated to an individual staff member's schedule or decision boundary.
- Add an owner-scoped, pre-hunger opportunity at a staff member's own eligible break or off-shift personal decision boundary while saved meal service is open.

## Decision

First-hotel definition 17/ruleset v15 seeds each staff member with owner-scoped knowledge of the Run's saved meal-service hours. At a staff member's existing personal decision boundary, the engine may offer the standard restaurant meal when the staff member is on break or off shift, knows the schedule, and service is open, even when hunger is below tolerance. Break and shift-end transitions that occur during an open service window are eligible personal boundaries. Other existing personal boundaries during an open service window may include the same opportunity.

The choice is voluntary. The staff member may pass or choose another eligible personal option. Applied choice history suppresses repeated meal opportunities for that person during the same service window, including after worker recovery. Acceptance revalidates schedule knowledge, current break/off-shift eligibility, service state and the existing restaurant access and route prerequisites. Existing demand-backed work, accepted work and active journeys are not interrupted. Definitions 1-16 retain their prior knowledge and meal-choice behavior.

## Consequences

- Staff can make an informed meal choice before hunger is due without a hotel-wide service-opening prompt or automatic meal.
- Staff meal opportunities reuse the existing typed choice, restaurant order, travel, seating, preparation, eating, return and recovery lifecycle.
- The new behavior requires a new first-hotel definition and bootstrap ruleset identity; history from prior definitions remains stable.
- Timing and any resulting choice frequency are not calibrated by this decision.
