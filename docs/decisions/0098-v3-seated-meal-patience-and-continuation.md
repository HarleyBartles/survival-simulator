# ADR-0098: Preserve choice and continue the v3 restaurant meal lifecycle

- Status: Accepted
- Date: 2026-12-31
- Supersedes: None
- Amends: [ADR-0028](0028-purposeful-pressure-deferral-for-singleton-choices.md), [ADR-0029](0029-durable-demand-backed-meal-service.md), [ADR-0031](0031-purposeful-meal-seat-waiting.md), [ADR-0052](0052-schedule-aware-pre-service-meal-wait.md), [ADR-0058](0058-domain-owned-operations-in-run-simpy-runtime.md), [ADR-0073](0073-v3-daily-meal-service-windows.md), [ADR-0075](0075-v3-run-scoped-meal-durations-and-timed-eating.md), [ADR-0086](0086-v3-guest-meal-opportunities.md), and [ADR-0092](0092-v3-restaurant-wait-and-cook-demand-corrections.md)

## Context

Current v3 gives a seated diner no post-order patience choice while a meal has not arrived. Once a meal is ready, the worker creates a one-option packet asking the diner to eat, although the diner already chose the meal order and no new alternative is normally due. When hunger is due outside restaurant service and no meal action is feasible, the guest choice builder can produce only `defer:hunger`, postponing an action that does not exist. The owner-known saved schedule already supports a voluntary travel-and-wait choice within 60 simulated minutes of an opening.

The user directs a first reconsideration 15 simulated minutes after seating, repeat choices at 15-minute intervals after an explicit continue, prepared-meal continuation when no meaningful new decision is due, and an individually scheduled pre-opening hunger reconsideration when the guest knows the schedule. Patience intervals are provisional mechanics, not calibrated psychology.

## Options considered

- Keep the committed order uninterrupted through eating and continue routing singleton consume packets to a provider. This preserves the smallest current lifecycle but leaves long waits without an owner choice and asks for a redundant decision after the meal order.
- Add a timer that forces departure or silently starts eating. This removes prompts but converts patience or activity continuation into engine choice.
- Persist the seated review deadline, offer the owner continue or leave, reuse the order's durable return state for departure, and continue a ready meal from the applied order choice only when no other meaningful choice is due. Derive known pre-opening wake boundaries from persisted owner knowledge and Run inputs. This preserves agency, provenance and worker reconstruction without a new generic timer service.

## Decision

First-hotel definition 23 pins these lifecycle changes to bootstrap ruleset `v3.declared_hotel.v21`. This does not establish a compatibility obligation for older disposable Runs; clear incompatible disposable state through the scoped lifecycle procedure when authorized. Do not add compatibility machinery solely to retain it.

When a valid guest or staff diner receives a seat, save an owner reconsideration deadline at `seated_at + 900`. The review is due while the diner is seated or their order is preparing, until a meal is ready or the order otherwise ends. The frozen packet tells the diner how long they have actually been seated, includes their own patience, and offers a further 900 seconds of waiting or leaving without eating. It contains no cook identity, kitchen capacity, preparation state or coworker information. Continuing resets the durable review deadline from the applied choice time. No prompt occurs before its saved deadline.

If preparation completes at the exact seated-review deadline, the ordered preparation boundary completes first and clears the review deadline before choices are produced. A ready meal retires seated waiting. Leaving during `SEATED` or `PREPARING` releases the table at the applied choice boundary, closes the unconsumed order, cancels its active preparation deadline when present, revalidates and starts the existing durable return route, and allows FIFO waiters to claim the table. A cancelled meal never starts eating and never gives hunger or hydration effects. The cook's other accepted preparations remain independent; any freed slot is reconciled under the existing commitment rules.

When a valid prepared meal remains at the restaurant with its diner and no other meaningful owner choice is due, the engine starts the existing timed eating activity at the preparation completion boundary. It links `eating_started` and later consumption to the applied original meal order choice and does not create a new one-option provider packet. If a genuine eligible alternative is due, the owner receives the ready meal and that alternative together; choosing the alternative does not silently cancel or consume the prepared order. Existing timed eating, table occupancy, completion effects, staff return and exact-once recovery remain authoritative.

When guest hunger is due but restaurant service is closed and no meal action is feasible, omit `defer:hunger`. Keep hunger growth and any other real due choices. If the guest has owner-scoped knowledge of the saved service schedule, derive a person-specific reconsideration boundary during the last 60 simulated minutes before the next opening using the persisted seed, guest identity, saved schedule and applied choice history. This is a durable reconstructible engine boundary, not an in-memory-only timer. At the boundary, revalidate current owner knowledge, opening time, route, access, activity and attention, then offer the existing voluntary pre-service travel-and-wait action only when it is within the configured lead. The engine does not travel or order automatically. If a known schedule or other relevant information becomes available while a due meal action is feasible, the ordinary person decision loop may reconsider earlier. Sleeping and active people receive no interrupt; their next eligible decision boundary can surface the still-relevant opportunity.

Do not generalize these rules into a singleton framework. Other singleton packets and mechanical transitions remain domain-owned and must be classified against their current alternatives and causal records.

## Consequences

- Restaurant orders gain a durable seated reconsideration deadline and a source-linked review choice. The worker and API projection must expose and reconstruct active review state from SQL.
- DecisionPacket's run-wide meal capacity and preparation duration permit explicit null only in a seated-wait packet, so the diner is not given unrelated kitchen configuration. Validation keeps both positive values required in every other packet context.
- A departure uses the order's existing `RETURNING` lifecycle, with a terminal unconsumed order outcome and no table or preparation slot held during travel.
- Prepared meal continuation saves a provider request and call only when the order owner has another real eligible decision; otherwise the original meal choice remains the causal anchor.
- Known pre-opening food opportunities stay owner-scoped and staggered. The 15-minute interval, one-hour lead and attention timing are scenario mechanics inputs, not preference or population-frequency claims.
- Partial meal interruption, proportionate hunger effects, start-time hydration, urgent-need interruption and wider food-source design remain separate future decisions.
