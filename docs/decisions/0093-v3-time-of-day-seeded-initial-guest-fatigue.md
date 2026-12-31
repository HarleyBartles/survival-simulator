# ADR-0093: Seed time-of-day initial fatigue for first-hotel guests

- Status: Accepted
- Date: 2026-12-31
- Amends: [ADR-0054](0054-curated-versioned-scenario-definitions.md) and [ADR-0062](0062-v3-person-chosen-sleep-and-housekeeping-dnd.md)

## Context

In first-hotel definition 20, a Run starts at 18:00 with seeded per-person fatigue growth and tolerance but new guests start at zero fatigue. In a representative Run 26 no guest was offered sleep before breakfast; the first offers followed the predicted next-day threshold crossings. The current profile supports voluntary sleep mechanics, but its initial state omits the part of an ordinary waking day already elapsed at Run start.

## Options considered

- Keep zero initial fatigue and accept that first-night sleep may not become eligible. This preserves a clean start but does not reflect ordinary prior awake time.
- Add pre-run sleep/work events. This would invent historical activity and outcomes that the Run did not simulate.
- Seed a small per-person waking-clock assumption and derive initial pressure at the actual creation boundary. This represents an initial condition only, keeps the history honest, and uses the existing exact fatigue arithmetic.

## Decision

First-hotel definition 21/ruleset v19 adds an independent, deterministic per-guest wake-clock draw between 06:00 and 08:00 in 15-minute steps. New guests' initial fatigue is the existing seeded fatigue growth rate applied through existing fixed-point arithmetic to awake time from that wake clock to the guest's actual creation time, capped at 14 hours. In-house guests use the saved Run start time. Scheduled guests persist their derived initial state with their profile and receive it at their exact scheduled arrival. No past sleep, work, or other pre-Run event is created.

The wake-clock and resulting initial fatigue are provisional scenario assumptions, not recorded history or a calibrated human sleep model. Existing sleep threshold, duration, nap cap, recovery, person choice, and waking rules remain unchanged for the current supported definition. The new seeded purpose does not perturb other current profile draws. Historical disposable Runs are not a compatibility target; do not add compatibility machinery solely to retain them.

This slice does not seed staff initial fatigue. Existing role schedules alone do not establish prior sleep or work: in particular, a person starting an overnight shift must not inherit a daytime awake assumption. A future staff model needs an explicit supported relationship between pre-Run rest, prior duty and the saved shift.

## Consequences

- New first-hotel guests can naturally cross their personal sleep tolerance during the first evening or overnight under ordinary choices.
- Arrival-time profiles are deterministic and reconstructable without fabricating historical evidence.
- One live overnight sample can verify mechanics and plausible opportunity timing, not calibration, sleep preference, or population frequency.
