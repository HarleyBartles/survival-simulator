# V3 first-hotel invariants

This is the current contract for the first v3 hotel slice. It replaces v2 execution assumptions where they conflict; historical v2 Runs remain readable.

## Run and recovery

- A v3 Run owns one fenced SimPy runtime. Committed decisions retain that environment during normal work.
- SQL is authoritative. A reconstructed environment comes from one coherent MySQL snapshot with the Run lock acquired first, and is published only after lease, revision, and decision-state version rechecks.
- Simulation time, domain effects, and command receipt commit together. Failed or uncertain commands cannot publish a partially advanced environment.
- V3 writers that change snapshot-visible state acquire the Run row lock before domain rows. Provider and choice changes advance the decision-state version.
- New v3 Runs use provider-attempt contract version 2. A provider invocation has exactly one v3 choice source; narration and D1 POSTs have distinct write-ahead submission rows with owner-generation provenance. Started or ambiguous D1 delivery cannot be automatically resubmitted after owner loss.

## Narrated decisions

- Qwen scene input is a typed, person-scoped projection of the frozen D1 packet and a bounded history of that person's earlier applied choices. D1 receives the scene alongside the unchanged frozen packet; engine options and mechanics remain authoritative.
- Saved scenes are reused across recovery. A possibly delivered scene POST is never repeated; unavailable, invalid or unsupported scene generation uses raw structured D1 fallback.
- Only the same person may receive their own recorded evidence and bounded applied-choice history. Other people and non-applied choices are excluded. Qwen becomes the normal presentation path only after representative semantic grounding and MySQL recovery gates pass.
- Generated personal beliefs are optional branch behavior and later exploration. A real belief proposal, persistence, correction or later D1 continuity is not required for narrator or first-hotel acceptance. Empty belief output is valid, and belief text never changes eligibility or mechanical outcomes.

## Guests and meals

- Each new v3 guest receives a stable seeded fatigue growth rate, tolerance and recovery duration. Fatigue grows only while awake at committed time boundaries with an exact persisted remainder. Crossing personal tolerance offers a choice; it does not force rest.
- Between 20:00 and 05:59, the rest option is natural sleep until refreshed. Between 06:00 and 19:59 it is a nap, capped at 90 minutes or ending when refreshed. The selected mode stays fixed across travel and the frozen option includes an absolute predicted wake time plus readable day/time. No alarm is selected. These global hours, ranges, cap and deferral intervals are provisional.
- During sleep the assigned room door has DND enabled. Housekeeping does not knock; it records the visit as DND blocked/not done, releases the room obligation and moves on. Sleep is not interrupted. The prior DND setting is restored when the episode ends.

- Each guest receives a persisted stable seeded hunger growth rate in `[0.04000, 0.07000]` per simulated hour and tolerance in `[0.250, 0.550]`.
- Hunger grows only with committed simulation time, using a persisted exact remainder. A tolerance crossing makes a D1 opportunity available; it does not force the guest to eat. The guest's packet uses their persisted tolerance and growth rate in both personal context and the hunger pressure definition, with no conflicting shared threshold.
- Definitions 3 and 4 retain the all-day standard restaurant meal. Definitions 5 and 6 save breakfast 07:00-09:00, lunch 12:00-14:00 and dinner 18:00-22:00 as half-open simulation-local windows; v2 `Run.schedule` remains unchanged. The meal remains one standard meal; the engine owns eligibility against each Run's saved versioned windows.
- Hunger tolerance remains a voluntary choice boundary. For definition 5, in-house guests know the saved service windows as an initial scenario fact; a later arrival learns them only through completed check-in. A receptionist can communicate only their own known schedule fact. Qwen receives an owner's schedule fact only when relevant, with reported facts kept distinct from verified world state. No other person's private state or internal Run configuration substitutes for owner knowledge.
- During closed service, a person who knows their schedule may choose durable travel-and-wait only if the next opening is no more than 60 simulated minutes away at choice time. Travel reaches the restaurant; a person arriving before opening remains there until the opening, and a person arriving after opening receives a fresh owner choice on arrival. The wait creates no restaurant order, seat claim, preparation, served event, or hunger relief. A closed period outside the one-hour bound leaves eligible alternatives, including hunger deferral.
- At an exact definition-5 close, unseated travel and table waits close before seating. A diner already at the restaurant returns durably to their saved room or work location before reconsidering; a diner still outbound remains at their origin. Seated orders continue through the existing durable preparation and meal lifecycle after close. The service-close and pre-service travel-and-wait rules are recorded in [ADR-0073](../decisions/0073-v3-daily-meal-service-windows.md).
- Meal choices remain individual. V3 D1 packets do not expose party-meal terms or infer parties from shared arrival time or room occupancy.
- New v3 first-hotel Runs default to 300 simulated seconds for preparation and 600 simulated seconds for eating. Both are run-scoped sandbox settings saved on the Run and in effective configuration; defaults are not calibration claims.
- For v3 Runs, choosing a ready meal begins a durable eating phase. The diner keeps their table, receives no choice, and gains no hunger relief until the saved deadline. Deadline settlement applies the meal once and only then releases the table and starts any staff return journey. Existing v1 and v2 Run behavior is preserved, including immediate meal consumption.
- Restaurant and housekeeping transitions append person-scoped `WorldEvent` records in the same transaction as state changes. Events include choice, actor, location, deadline and outcome facts. The cook's accepted kitchen work links to the cook's D1 request. A guest's housekeeping response explicitly links to the housekeeper's access-request event even though the request and response are scoped to different people; consented cleaning start links to that response.
- New definition-6 v3 Runs pin `v3.declared_hotel.v4` for voluntary receptionist help; definitions 3-5 retain scheduled-only reception service. Definition-6 Runs retain optional off-duty cook help and timed eating. An off-duty receptionist, or one on an optional break, may choose real queued check-in work as voluntary service while physically in the lobby and free of conflicting activity. Scheduled service pauses at shift end or break start and requires a new explicit resume choice; voluntary service may finish past shift end while its owner remains present and able. Departure or conflicting activity pauses either commitment durably. Existing personal pressure choices remain available alongside volunteer work. Queue order, patience, private decisions, communicated room knowledge, and worker recovery retain their existing contracts. V2 Runs retain their prior cook eligibility and immediate eating behavior, and historical v1-pinned Runs keep their original eligibility.
- Room assignment is durable and is the guest's home location for the meal journey. A guest travels to restaurant seating, chooses the meal, and waits for a qualified cook's choice and preparation.
- At the original preparation due time, absence of the responsible cook burns the meal. A diner who left after preparation began does not cause a burn; the attended meal is discarded if unclaimed and no retry is made.

## Staff and housekeeping

- Cook coverage is continuous across 24 hours, with qualified cooks and explicit breaks.
- A housekeeper chooses the guest-room cleaning category. The engine selects a demanded room by overdue priority, then proximity among equal-priority reachable rooms, then stable room code.
- An active staff sleep episode is non-interruptible. Housekeeping work cannot be offered, accepted, or started until the persisted wake boundary completes; due room demand remains available and is reconsidered after wake.
- Room access remains private and consent-controlled. Housekeeping does not bypass DND or enter without required permission. Occupants can answer visible requests from the existing person panel.
- A sleeping guest's assigned room has DND. The housekeeper may select a due obligation once, checks the sign on arrival, does not knock, records the visit as not done, and moves on. That obligation is excluded from further eligibility while DND remains enabled and is reconsidered after DND clears.
- A guest may ask an active cleaner to stop. The cleaner remains physically in the room until a durable exit boundary, then moves out and the unfinished obligation becomes available again. Recovery reconstructs that exit timer from SQL.

The first-hotel capability is delivered on `codex/v3-simpy`. Its live-run, recovery, review, and CI evidence, plus the operator-facing cutover inventory, are tracked in the [version-three roadmap](../../.agents/roadmaps/version-three/roadmap.md). This contract continues to govern the delivered first-hotel behavior.
