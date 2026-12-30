# ADR-0086: Offer voluntary guest meal opportunities before hunger is due

- Status: Accepted
- Date: 2026-12-30
- Supersedes: None
- Amends: [ADR-0049](0049-composable-intention-and-action-decisions.md), [ADR-0054](0054-curated-versioned-scenario-definitions.md), [ADR-0060](0060-v3-durable-run-runtime-and-guest-pressure.md), [ADR-0061](0061-narrated-v3-decisions.md), [ADR-0073](0073-v3-daily-meal-service-windows.md), [ADR-0080](0080-v3-direct-guest-reception-communication.md), and [ADR-0085](0085-v3-seeded-thirst-profile-and-meal-hydration.md); amended by [ADR-0087](0087-v3-public-origin-guest-meal-journeys.md)

## Context

In first-hotel definition 14, hunger crossing a person's tolerance creates the only ordinary guest meal opportunity. The saved breakfast window can open and close before a guest becomes hungry enough to see it. The user wants guests to consider breakfast earlier, with the facts they know and without changing starting hunger or making a meal automatic.

## Options considered

- Keep tolerance as the meal-opportunity gate. This preserves current behavior but leaves an open service window invisible to guests whose hunger is still below tolerance.
- Offer breakfast to all guests at the exact opening. This creates a synchronized hotel-wide prompt and disregards sleep and ongoing activity.
- Offer the opportunity at existing person-scoped decision boundaries, with a bounded staggered reconsideration for otherwise idle guests. This fits existing choice ownership, preserves personal timing, and gives sleeping or occupied guests a later natural opportunity.

## Decision

First-hotel definition 15 uses bootstrap ruleset `v3.declared_hotel.v13` and inherits definition 14. During an open saved standard-meal window, a guest who personally knows the meal schedule may consider the meal at an otherwise eligible personal decision. An additional fallback gives each guest one deterministic seeded reconsideration instant within the first hour of each service window. The draw is scoped to Run seed, person, service day, and window. It is a provisional timing mechanism, not a calibrated attention or meal-preference model.

The opportunity does not interrupt sleep, a timed activity, water travel/drinking, check-in, or an active restaurant journey. If its individual reconsideration time passes while the guest is occupied or asleep, it can be considered at the next ordinary eligible decision while that same meal window remains open. A meaningful existing pressure decision may also include the meal earlier. No exact opening-time event prompts every guest.

The choice packet uses the guest's current effective hunger and only that guest's known saved service schedule. It names the current opening and closing, the next scheduled service, and the existing standard meal's conditional effects: hunger falls by 0.75 and, for the inherited definition-14 meal-drink behavior, thirst clears only after the meal is served and eaten. This is an expected mechanical effect of completed consumption, not a prediction that the guest will be seated or served before close. The guest can pass the opportunity; choosing a different intention also counts as considering it. A choice to obtain food proceeds to the existing meal/pass action choice.

Applied frozen choices are the durable record of a considered window. A pass or a non-food choice does not repeat within that same service window after worker recovery. A later meal window is a new opportunity. If hunger independently reaches its tolerance later in the same service window, the existing hunger-driven meal decision may appear again under its existing deferral rules. At resolution, the engine rechecks the named window is still open, owner schedule knowledge remains, and the existing restaurant journey prerequisites pass. Service close still precedes seating; seated meals finish through the existing durable lifecycle.

Definitions 1 through 14 retain their current choice and timing behavior. Staff meal opportunities, hunger initialization, sleep interruption, restaurant access outside existing eligibility, meal quality and satiety are outside this decision.

## Consequences

- Definition 15 pins one new guest meal-opportunity behavior without changing the saved meaning of earlier Runs or the current hunger profile.
- Worker reconstruction needs no new table: saved packet time, options and applied answer identify a considered meal window and distinguish an intention choice from its later action choice.
- New choice packets use the existing typed service-window field and a typed pass option. The provider and narrator receive only owner-known schedule facts and conditional meal effects.
- Deterministic staggered reconsideration creates mechanics coverage, not evidence about natural breakfast frequency, preferences, or a calibrated attention rate.
