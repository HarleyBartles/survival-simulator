# V3 first-hotel invariants

This is the current contract for the first v3 hotel slice. It replaces v2 execution assumptions where they conflict; historical v2 Runs remain readable.

## Run and recovery

- A v3 Run owns one fenced SimPy runtime. Committed decisions retain that environment during normal work.
- SQL is authoritative. A reconstructed environment comes from one coherent MySQL snapshot with the Run lock acquired first, and is published only after lease, revision, and decision-state version rechecks.
- Simulation time, domain effects, and command receipt commit together. Failed or uncertain commands cannot publish a partially advanced environment.
- V3 writers that change snapshot-visible state acquire the Run row lock before domain rows. Provider and choice changes advance the decision-state version.

## Guests and meals

- Each guest receives a persisted stable seeded hunger growth rate in `[0.04000, 0.07000]` per simulated hour and tolerance in `[0.250, 0.550]`.
- Hunger grows only with committed simulation time, using a persisted exact remainder. A tolerance crossing makes a D1 opportunity available; it does not force the guest to eat. The guest's packet uses their persisted tolerance and growth rate in both personal context and the hunger pressure definition, with no conflicting shared threshold.
- A hungry guest can choose the all-day standard restaurant meal or defer and reconsider after a scheduled interval. Tolerance and current hunger are part of the guest's decision context. V3 D1 packets omit v2 meal-service schedules, meal windows, and party-meal terms; the standard restaurant has no service-window eligibility rule.
- Eating a ready meal reduces hunger. Starting or completing preparation does not.
- Restaurant and housekeeping transitions append person-scoped `WorldEvent` records in the same transaction as state changes. Events include choice, actor, location, deadline and outcome facts. The cook's accepted kitchen work links to the cook's D1 request. A guest's housekeeping response explicitly links to the housekeeper's access-request event even though the request and response are scoped to different people; consented cleaning start links to that response.
- Room assignment is durable and is the guest's home location for the meal journey. A guest travels to restaurant seating, chooses the meal, and waits for a qualified cook's choice and preparation.
- At the original preparation due time, absence of the responsible cook burns the meal. A diner who left after preparation began does not cause a burn; the attended meal is discarded if unclaimed and no retry is made.

## Staff and housekeeping

- Cook coverage is continuous across 24 hours, with qualified cooks and explicit breaks.
- A housekeeper chooses the guest-room cleaning category. The engine selects a demanded room by overdue priority, then proximity among equal-priority reachable rooms, then stable room code.
- Room access remains private and consent-controlled. Housekeeping does not bypass DND or enter without required permission. Occupants can answer visible requests from the existing person panel.
- A guest may ask an active cleaner to stop. The cleaner remains physically in the room until a durable exit boundary, then moves out and the unfinished obligation becomes available again. Recovery reconstructs that exit timer from SQL.

The first-hotel scope is still in implementation. Completion requires person-driven housekeeping choice, access and cleaning outcomes, interruption recovery, representative live-run evidence, full CI, and independent final review.
