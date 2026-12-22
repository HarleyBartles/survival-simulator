# V3 first-hotel invariants

This is the current contract for the first v3 hotel slice. It replaces v2 execution assumptions where they conflict; historical v2 Runs remain readable.

## Run and recovery

- A v3 Run owns one fenced SimPy runtime. Committed decisions retain that environment during normal work.
- SQL is authoritative. A reconstructed environment comes from one coherent MySQL snapshot with the Run lock acquired first, and is published only after lease, revision, and decision-state version rechecks.
- Simulation time, domain effects, and command receipt commit together. Failed or uncertain commands cannot publish a partially advanced environment.
- V3 writers that change snapshot-visible state acquire the Run row lock before domain rows. Provider and choice changes advance the decision-state version.
- New v3 Runs use provider-attempt contract version 2. A provider invocation has exactly one v3 choice source; narration and D1 POSTs have distinct write-ahead submission rows with owner-generation provenance. Started or ambiguous D1 delivery cannot be automatically resubmitted after owner loss.

## Narrated decisions and personal beliefs

- Qwen scene input is a typed, person-scoped projection of the frozen D1 packet and a bounded history of that person's earlier applied choices. D1 receives the scene alongside the unchanged frozen packet; engine options and mechanics remain authoritative.
- Saved scenes are reused across recovery. A possibly delivered scene POST is never repeated; unavailable, invalid or unsupported scene generation uses raw structured D1 fallback.
- Qwen may produce no personal belief. When it proposes one, persist it as subjective owner-private state only with exact input/source provenance and uncertainty, and only with application of the originating choice. Preserve corrections and retractions. Keep beliefs distinct from evidence and world facts, and project at most five active same-person beliefs into later Qwen and raw D1 packets. See [ADR-0065](../decisions/0065-persist-optional-v3-personal-beliefs.md).
- Only the same person may receive their own recorded evidence and applied-choice history. Other people and non-applied choices are excluded. Qwen becomes the normal presentation path only after representative semantic grounding and MySQL recovery gates pass.

## Guests and meals

- Each new v3 guest receives a stable seeded fatigue growth rate, tolerance and recovery duration. Fatigue grows only while awake at committed time boundaries with an exact persisted remainder. Crossing personal tolerance offers a choice; it does not force rest.
- Between 20:00 and 05:59, the rest option is natural sleep until refreshed. Between 06:00 and 19:59 it is a nap, capped at 90 minutes or ending when refreshed. The selected mode stays fixed across travel and the frozen option includes an absolute predicted wake time plus readable day/time. No alarm is selected. These global hours, ranges, cap and deferral intervals are provisional.
- During sleep the assigned room door has DND enabled. Housekeeping does not knock; it records the visit as DND blocked/not done, releases the room obligation and moves on. Sleep is not interrupted. The prior DND setting is restored when the episode ends.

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
- A sleeping guest's assigned room has DND. The housekeeper may select a due obligation once, checks the sign on arrival, does not knock, records the visit as not done, and moves on. That obligation is excluded from further eligibility while DND remains enabled and is reconsidered after DND clears.
- A guest may ask an active cleaner to stop. The cleaner remains physically in the room until a durable exit boundary, then moves out and the unfinished obligation becomes available again. Recovery reconstructs that exit timer from SQL.

The first-hotel scope is still in implementation. Completion requires person-driven housekeeping choice, access and cleaning outcomes, interruption recovery, representative live-run evidence, full CI, and independent final review.
