# ADR-0085: Seed per-person thirst and hydrate completed standard meals

- Status: Accepted
- Date: 2026-12-29
- Amended by: [ADR-0086](0086-v3-guest-meal-opportunities.md)
- Supersedes: None
- Amends: [ADR-0036](0036-seeded-live-guest-sleep.md), [ADR-0054](0054-curated-versioned-scenario-definitions.md), [ADR-0060](0060-v3-durable-run-runtime-and-guest-pressure.md), and [ADR-0075](0075-v3-run-scoped-meal-durations-and-timed-eating.md)

## Context

First-hotel definitions 2 through 13 use a fixed thirst growth rate of 0.06000 per hour, a shared water-choice threshold of 0.250, and zero starting thirst. A completed standard meal applies its existing hunger effect but provides no hydration. The user selected a modest person-specific thirst profile and a drink included with each completed standard meal. The new values and outcome must remain seeded, exact, durable and restricted to new Runs so saved Run meaning does not change.

## Options considered

- Change the fixed profile and meal outcome for every saved first-hotel definition. This would reinterpret existing Runs and their persisted pressure histories.
- Add seeded thirst rates but retain one shared threshold. This would vary growth without representing each person's chosen tolerance.
- Add a versioned person profile and apply the meal drink at the same durable completion boundary as the existing hunger effect. This preserves older definitions and makes unfinished meals provide no benefit.

## Decision

First-hotel definition 14 uses bootstrap ruleset `v3.declared_hotel.v12`. It inherits definition 13 behavior and adds a seeded thirst profile for every supported guest and staff member. Stable, person- and purpose-scoped draws persist:

- thirst growth from 0.03500 through 0.04500 per simulated hour in 0.00001 steps;
- a personal water-choice tolerance from 0.220 through 0.320 in 0.001 steps;
- initial thirst from 0.000 through 0.050 in 0.001 steps.

These are provisional scenario values. Initial thirst variation is small relative to the lowest choice tolerance. Profile generation uses independent stable draw purposes so it does not perturb hunger, fatigue, recreation or other seeded facts. It uses the same person occurrence convention as other pressure profiles: `initial-guest` for guests and `initial-staff` for staff. Persist the rate, tolerance, current pressure and exact growth remainder on each person. Only definition 14 uses this profile; definitions 2 through 13 retain their fixed 0.06000 rate, 0.250 threshold and existing initial state. Earlier or unversioned Runs retain their saved behavior.

Thirst grows over every committed second, including while a person is asleep or doing another activity, using persisted integer remainder arithmetic. Sleep suppresses the ordinary thirst decision timer but does not suppress growth or wake a sleeper. At the saved sleep completion boundary, current thirst can ground the person's next ordinary choice. A water action remains voluntary and eligible when effective thirst reaches that person's persisted tolerance and existing local/source knowledge, access and route conditions pass. A completed five-second standalone water action continues to clear thirst under its existing contract.

In definition 14, consuming a ready standard meal includes one drink. The existing standard-meal choice and positive saved eating duration remain unchanged. Neither meal choice, order, preparation, nor eating start clears thirst. At the saved eating deadline, the Run-locked meal-consumed transition applies the existing hunger effect and clears thirst and its fractional remainder in the same transaction that marks the meal consumed and releases the table. An unseated, discarded, abandoned or otherwise unconsumed meal provides no drink. Staff and guest standard-meal diners use the same completion rule. The causal meal-consumed event records that the completed meal included a drink without exposing the person's numeric thirst value.

The desired exploratory range is roughly three or four completed drinks per person over a day, counting meal drinks and standalone water together. It is not a quota, deterministic assertion, calibrated estimate or reason to force a choice. Rates, tolerances and initial values remain provisional. Urgent thirst or hunger interruption of recreation or sleep, wake-water-return-to-sleep journeys, and environmental effects such as hot kitchens remain deferred.

## Consequences

- Definition 14 and ruleset v12 preserve the full prior first-hotel feature chain while making the new thirst profile and meal hydration reproducible.
- Setup and current scenario projections identify definition 14; old definitions and historical Runs remain unchanged.
- The thirst timer and choice packet must use the same person's tolerance and saved rate. Sleep continues to accrue thirst without a wake timer.
- Meal hydration shares the existing exact eating deadline and transaction. Recovery cannot apply the meal drink twice or apply it before consumption.
- The implementation needs an additive migration for the nullable personal tolerance and updated supported-rate constraints; prior rows keep null tolerance and their existing fixed rate.
- A bounded live observation can inspect whether voluntary meal and water choices look plausible. It cannot establish population frequency or calibration.
