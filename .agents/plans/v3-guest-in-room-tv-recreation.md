# V3 Guest In-Room TV Recreation

## Goal

For newly created first-hotel Runs, make guest recreation a durable pressure that can lead an eligible guest to voluntarily watch TV in their own assigned room. Keep the existing room TV offering and current room-access contract. A guest may choose TV locally or travel by a feasible route to their assigned room. Watching is a bounded timed activity with the existing provisional catalogued duration and effect, an owner-scoped causal outcome, and restart-safe settlement. If the guest responds to an in-room housekeeping request, the TV episode is interrupted and applies no relief. Existing Runs retain their prior definition behavior. Lounge TV, group viewing, and social interaction are out of scope.

## Current evidence and model choice

Guest rooms already declare `watch_tv` and capacity in `world/hotel_layout_specs.py`. The typed activity definition currently specifies a 1,800-second activity and a `-0.3` recreation effect. Recreation already has a typed meaning, a provisional shared growth rate of 0.05/hour, and choice threshold of 0.45 in the codex, but v3 does not persist a recreation growth profile/remainder, schedule a recreation threshold, expose a v3 TV choice, or settle a durable TV activity. Definition-10/ruleset-v8 Runs are gated in the scenario manifest and v3 choice paths.

For definition 11/ruleset v9, make one minimal scenario choice: guests begin at the existing codex recreation threshold (0.45), which creates an immediate optional first leisure decision without claiming that recreation accrues naturally over time. A guest may choose in-room TV or wait and reconsider after the existing finite pressure-deferral interval. This is a provisional starting condition, not a calibrated need distribution. Reuse the typed TV duration/effect (1,800 seconds and -0.3) and version the behavior so existing Runs remain unchanged. Future recreation growth is outside this slice.

## Acceptance

1. Definition 11 starts with persisted recreation pressure state and profile/ruleset identity; earlier definitions and historical fixtures keep their prior behavior.
2. Only definition-11 guests receive the documented provisional starting recreation pressure; historical definitions remain unchanged, and no ongoing recreation growth is implied.
3. A guest receives a TV option only when recreation is due, the guest has an assigned room, the room declares TV, room access permits the assigned guest, the route is feasible, and no conflicting active journey/activity exists. Local choice does not invent travel. A remote choice contains the actual route and duration.
4. Applying a frozen option revalidates guest assignment, room offer/access, route, room availability, current state revision, and conflicting activities. A stale or infeasible choice cannot start an episode or apply recreation relief.
5. A successful choice creates one durable episode linked to the choice. Travel arrival and TV completion settle once at persisted deadlines, apply the typed effect only at completion, record source-linked owner history, and survive worker reconstruction without duplicate pressure or outcome application.
6. A guest who is watching TV can still answer an in-room housekeeping permission choice. That response interrupts the TV episode, preserves the guest's room-access choice, records the interruption under the guest, and applies no recreation relief.
7. Guest choices remain voluntary. Existing meal, sleep, water, housekeeping, and room-access behavior remains available according to its existing eligibility. No lounge/group/social behavior is added.
8. A new behavior test is shown to fail under a targeted mutation, then passes after restoration. Focused tests, required repository gates, exact-head independent review, and hosted PR checks pass.

## Ownership seams and implementation sequence

1. Trace packet composition, room route/access checks, person history, presentation and current ruleset gates. Add definition-11/ruleset-v9 identity and seed the documented starting pressure for in-house and scheduled guests.
2. Add owner-grounded local/route TV option generation and atomic apply revalidation. Use the existing typed activity definition for time/effect and an existing finite pressure deferral for waiting.
3. Add durable TV episode travel/service state, runtime due scheduling, settlement, event causality, owner history/detail projection, and worker recovery reconstruction. Keep guest room assignment and access rules authoritative.
4. Add focused behavior, stale-choice, no-offering/access, competing-choice, exact-deadline, duplicate-settlement, and worker-replacement tests. Demonstrate a meaningful mutation failure before restoring behavior.
5. Update feature map and v3 roadmap. Review ADR-0060, ADR-0062 and ADR-0022 alignment; add/amend an ADR only if the durable contract adds a reusable architecture decision. Run required verification, request fresh exact-head independent review, fix and re-review findings, then PR and integrate.

## Stop conditions

Stop before adding recreation if v3 pressure timing cannot be made additive without changing unrelated hunger/fatigue/thirst semantics or if the room access contract cannot distinguish personal guest use from staff access. Do not add an abstract activity framework, lounge/group mechanics, tuning study, or live-provider acceptance requirement as part of this slice.
