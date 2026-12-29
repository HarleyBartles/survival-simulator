# ADR-0036: Model live guest sleep as a seeded sustained activity

- Status: Accepted; staff sleep application amended by [ADR-0042](0042-exclusive-staff-room-allocation-and-sleep.md)
- Date: 2026-12-11
- Supersedes: None
- Amends: [ADR-0022](0022-record-engine-owned-activity-outcomes.md)
- Amended by: [ADR-0085](0085-v3-seeded-thirst-profile-and-meal-hydration.md)

## Context

The live hotel starts at 18:00, but its fatigue activity `rest` lasts only 20 minutes. Bootstrap already produces overnight sleep history with a seeded 6-9 hour interval and a fatigue recovery rate of 0.072 per simulated hour. Treating the live short rest as sleep leaves guests awake through the night and gives no truthful live sleep lifecycle. Guests now have assigned bedrooms, while staff bedroom grants, room occupancy claims and delivered urgent wake requests remain future work.

## Options considered

- Keep the short rest activity as the only fatigue response. This avoids new mechanics but cannot represent overnight sleep or preserve the bootstrap/live handoff meaning.
- Make every rest activity a fixed-length sleep. This conflates short recovery with sleep and applies long intervals to staff break rest.
- Add a distinct guest sleep activity with a seeded 6-9 hour duration, the existing bootstrap fatigue recovery rate, and the existing durable activity completion path. Routine pressures continue to accrue; introducing a separate wake channel is deferred until a real message or request can be delivered.
- Wake sleepers whenever any ordinary pressure crosses its current offer threshold. This provides frequent reconsideration but conflicts with bootstrap sleep, makes ordinary modeled pressure thresholds act as unsupported sensory stimuli, and may fragment sleep into repeated short periods.

## Decision

Keep `rest` as the existing short activity. Add a separate live `sleep` activity available to guests only in the guest's currently assigned bedroom, using ADR-0035's personal-use authorization. The engine samples a duration from 6 through 9 simulated hours using a dedicated deterministic key derived from run seed, owner identity and simulation time. The exact duration is part of the frozen decision option and is reused on application and retries. It does not consume a shared scenario or bootstrap random stream.

While sleep is in its running service phase, fatigue changes at the bootstrap recovery rate of -0.072 per hour in addition to baseline pressure growth; completion applies no extra fatigue bonus. Hunger, thirst and recreation continue to accrue, but their thresholds do not wake a sleeping guest. The activity completes at its persisted sampled wake time, after which current pressures can ground the guest's next decision. No fixed bedtime, job-based override, staff sleeping permission, room-occupancy claim, or new wake channel is introduced. A future urgent event may interrupt sleep only when an explicit modeled delivery reaches that guest.

## Consequences

- Live guest sleep and bootstrap history share a duration range and fatigue recovery meaning without requiring the same generation path.
- The sampled duration is inspectable before choice and survives decision retries and activity persistence.
- Ordinary needs may be above their thresholds when a guest wakes. That behavior remains visible to the person and is not silently resolved while asleep.
- External wake behavior, staff sleep, room-sharing, capacity enforcement and calibration of rates or duration remain separate decisions and evaluations.
- Tests must show the option is grounded in fatigue and assigned-room access, non-fatigued or unauthorized guests cannot sleep, ordinary thresholds do not interrupt sleep, sampled time and pressure are correct, and completion is replayable.
