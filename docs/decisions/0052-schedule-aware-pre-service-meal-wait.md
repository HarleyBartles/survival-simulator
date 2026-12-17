# ADR-0052: Let guests choose a wait for a known meal opening

- Status: Accepted
- Date: 2026-12-17
- Supersedes: None
- Amends: [ADR-0029](0029-durable-demand-backed-meal-service.md), [ADR-0031](0031-purposeful-meal-seat-waiting.md), [ADR-0043](0043-per-run-schedules-and-observation-windows.md)

## Context

Meal service begins at a run-scheduled time. A hungry checked-in guest who knows that schedule may reasonably choose to travel to the restaurant before it opens. Existing meal choices are available only while service is open, and the existing seat-wait policy describes a different, uncertain wait after opening and after reaching a full seat queue. The mechanic must preserve voluntary choice and must not create meal demand or claim capacity before service.

## Options considered

- Keep guests from choosing the restaurant until a service window opens. This avoids a new activity but removes a known schedule-based option.
- Let travel implicitly create an order or reserve a seat before opening. This creates demand before service and changes the atomic seat/order boundary in ADR-0029.
- Add a distinct, voluntary travel-and-wait activity ending at the immutable run's scheduled opening. This preserves the existing order boundary and keeps the known opening wait separate from the post-opening seat queue.

## Decision

Allow an eligible guest to choose a typed pre-service action for a known upcoming meal opening when the opening is within that run's configured lead measured from decision time. The route estimate is informational and does not determine eligibility, activity duration, or the wait deadline. The run setting is persisted with the resolved schedule under ADR-0043 and the first-class Run-input lifecycle in ADR-0051.

The action travels to the restaurant and waits there only until the selected opening. If it arrives at or after opening, it completes at arrival. At completion, only the owner is reconsidered and receives a fresh ordinary choice. The engine never selects `eat` automatically. Until the owner subsequently chooses the existing `eat` action, the pre-service activity creates no meal request, order, seat claim, preparation, portion, served event or hunger effect. Its activity claims no scarce resource.

Keep this known-duration wait distinct from ADR-0031's post-opening, uncertain seat wait and patience timeout. Preserve the existing half-open service window and close-before-seat-allocation ordering. The initial schedule-knowledge assumption is that checked-in guests may know meal times from reception; modeling delivery of that knowledge remains out of scope. The supported lead values and default are working experiment settings, not calibrated preferences.

Deterministic mechanics tests do not establish that D1 choices vary with lead, patience or cue strength. Any such comparison requires a separately reviewed and authorized empirical plan. Stage 1 evidence may inform later calibration but is not a dependency for implementing this contract.

## Consequences

- Guests gain a voluntary, schedule-aware route to an upcoming service window without creating premature demand or capacity claims.
- A wait ends at its selected opening, regardless of patience; a fresh choice preserves agency at the service boundary.
- Run-owned schedule settings keep eligibility reproducible and inspectable without changing defaults for existing runs.
- The separate seat-wait timeout remains scoped to its existing uncertain post-opening queue.
- Preference, cue sensitivity and population calibration remain open empirical questions rather than claims of this mechanical decision.
