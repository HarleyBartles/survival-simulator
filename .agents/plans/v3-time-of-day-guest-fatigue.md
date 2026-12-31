# V3 Time-of-Day Seeded Initial Guest Fatigue

**Goal:** Give new first-hotel guests a reproducible, individually varied initial fatigue state tied to their actual Run start or scheduled arrival time, so the first overnight includes natural sleep eligibility without forcing sleep or inventing recorded pre-run events.

**Architecture:** New first-hotel definition 21/ruleset v19 adds one stable seeded wake-clock draw for each guest, from 06:00 through 08:00 in 15-minute steps. At in-house creation or the saved scheduled arrival time, use the person's already seeded fatigue growth rate and sampled wake time to derive initial awake-time fatigue with existing exact fixed-point arithmetic, capped at 14 awake hours. Persist the resulting fatigue and remainder with the person or scheduled profile. Keep the new draw independent of all existing profile streams. Staff initial fatigue is assessed against role schedules and remains unchanged because the first-hotel bootstrap does not persist a prior sleep/work history from which to claim it. Older disposable Runs are not a compatibility target; do not add compatibility machinery solely to retain them.

**Execution Strategy:** Implement inline on the current short-lived feature branch after the Run 26 meal fixes. Use failure-first profile, packet, arrival, versioning and replay tests; then perform the bounded overnight System One observation, independent review and required checks.

**Spec:** [ADR-0093](../../docs/decisions/0093-v3-time-of-day-seeded-initial-guest-fatigue.md)

## Files and responsibilities

- `world/v3/sleep.py`: stable person-specific wake-clock draw and exact derived initial fatigue helper.
- `world/v3/persistence.py`: seed fatigue for in-house guests and persist it in scheduled guest profiles for exact arrival-time materialization.
- `world/scenarios/manifest.py` and first-hotel catalog: definition 21/ruleset v19 capability gate for new Runs.
- `world/v3/test_sleep.py` and scenario/arrival tests: bounds, reproducibility, independent draws, actual start/arrival time and exact first-day crossings.
- `docs/decisions/0093-v3-time-of-day-seeded-initial-guest-fatigue.md`, decision index, v3 roadmap and feature map: durable contract and provisional status.

## Tasks

1. Add failure-first tests proving a definition-21 guest begins with a nonzero, person-varied fatigue state at the ordinary 18:00 start.
2. Derive initial fatigue from a stable wake-clock draw and the actual initial creation time. Bound the pre-run awake-time contribution; do not write fabricated events, sleep history, or prior-day activities.
3. Persist the same initial state in scheduled guest profiles and verify creation at the exact saved arrival boundary uses it once across worker replacement.
4. Prove fixed seed/person yields the same result and that the added draw does not alter hunger, thirst, recreation, gender, name, recovery-duration or another person's profile draws.
5. Preserve existing guest sleep choice, fatigue tolerance, growth, sleep/recovery mechanics, choice agency and causal history. Keep all values explicitly provisional.
6. Assess staff independently against scheduled day and overnight shift timing. Do not add staff initial fatigue without a real prior-work/rest model.
7. Advance one representative definition-21 12-guest System One Run from 18:00 through the first overnight, wake outcomes and breakfast. Do not force sleep choices or claim an unselected option failed. Preserve the Run for the authorized independent side-chat inspection and export sanitized bounded evidence. Clean it only after that observer releases it and the exact cleanup scope is verified.

## Review focus

- The contribution depends on time of day and one person's seed, but does not imply a historical event or synchronize all guests.
- Scheduled guests receive the profile at their actual saved arrival time, not at an unrelated Run boundary.
- Same-seed replay preserves the exact derived value and other profile draws.
- Fatigue growth and sleep episodes remain exact across durable boundaries and worker replacement.
- Overnight staff are not assigned a daytime waking assumption; staff fatigue remains outside this guest-only slice.

## Stop conditions

- No forced sleep, alarm, chronotype, altered fatigue tolerance/rate/recovery duration, staff fatigue policy or population calibration.
- Preserve existing meal-window defaults. Do not maintain older disposable Runs solely for compatibility; if code/ruleset changes make released local Runs incompatible, verify cleanup scope and clear them only with the named authorized procedure.
- If ordinary Run settings cannot produce the provisional first-night crossings without forcing choices, report the measured outcome and revisit the assumption rather than tuning from one seed.

## Validation

- Demonstrate failure-first unit and MySQL persistence tests.
- Run focused v3 sleep, seed, scheduled-arrival and historical projection tests, plus required repository checks and final independent exact-head review.
- Keep live evidence outside MySQL. Retain the observation Run until the independent observer releases it; then use the named cleanup procedure after verifying its complete scope.
