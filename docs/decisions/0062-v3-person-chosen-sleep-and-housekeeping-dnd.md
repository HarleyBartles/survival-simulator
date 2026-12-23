# ADR-0062: Model v3 guest sleep as a person-chosen sustained activity

- Status: Accepted, amended by [ADR-0067](0067-v3-off-shift-staff-sleep.md)
- Date: 2026-12-22
- Supersedes: None
- Amends: [ADR-0036](0036-seeded-live-guest-sleep.md), [ADR-0053](0053-run-owned-simpy-runtime.md), and [ADR-0060](0060-v3-run-owned-simpy-recovery.md)

## Context

ADR-0036 defines seeded sustained sleep for v2. V3 has person-specific hunger and a retained Run-owned SimPy environment, but guests have no fatigue growth, fatigue tolerance, or sleep choice. Copying v2's fixed sleep duration and recovery constants would not honor each guest's fatigue or the new decision boundary. Sleep also affects restaurant choices, room access, housekeeping and reconstruction after a worker restart.

The sleep and nap prototype has exercised a few scripted Runs and one small local Qwen/D1 Run over several simulated days. That evidence is useful for selecting an initial model candidate, but it is too small to establish a calibrated population distribution. Previous exploratory alarm and generic interruption variants are not adopted.

## Options considered

- Keep sleep outside v3 until a complete needs model exists. Guests then cannot choose a response to accumulated fatigue.
- Reuse v2's fixed sleep activity and let its compatibility machinery decide timing. That conflicts with v3's individual pressure profiles and Run-owned state.
- Add bounded, stable seeded fatigue attributes and a v3-native optional sleep choice whose durable timed episode belongs to the Run.

## Decision

For newly created v3 guests, persist a deterministic per-Run, per-person fatigue growth rate, tolerance, full-meter recovery duration and exact growth remainder. The current provisional ranges are 0.045-0.055 fatigue per awake simulated hour, 0.800-0.950 tolerance, and 5-10 hours for full-meter recovery, drawn from a triangular distribution with mode 9 hours. These values are model candidates, not population calibration. Existing v2 and earlier v3 people with null profile values remain readable and are not backfilled.

Fatigue grows only across committed awake simulation time. Growth uses integer remainder arithmetic so splitting a time interval across durable boundaries gives the same result as one long interval. Crossing a person's own tolerance creates an optional D1 decision. At 20:00 through 05:59, the person may choose natural overnight sleep until refreshed. At 06:00 through 19:59, the person may choose a nap that ends on refresh or after the provisional 90-minute cap. A chosen mode does not change at a clock boundary. There is no chosen overnight alarm. The frozen option contains an absolute predicted wake time and readable day/time; it is a forecast, not a guarantee.

When hunger and fatigue are both due, one typed competing decision presents the eligible meal, rest and deferral alternatives. It does not force a person to eat or rest. Hunger continues to grow while the person sleeps, but it does not wake them or create a choice until sleep ends. The one-hour fatigue-only deferral and two-hour reconsideration after a capped nap that leaves fatigue at or above tolerance are provisional. Hunger deferral keeps its existing v3 policy.

Each applied sleep choice owns one durable sleep episode and absolute arrival/wake deadlines. The worker advances the retained Run SimPy environment through those boundaries. At the natural wake or nap cap boundary, SQL commits fatigue recovery, episode outcome, person event, Run revision and command receipt together. A reconstructed environment derives active episode timers from a coherent Run-locked snapshot. Recovery never re-applies already committed awake growth or sleep recovery. Ordinary boundaries retain the environment.

During a sleeping episode, the assigned room door has DND enabled. A due room remains selectable until the housekeeper has made one visit for that obligation. At arrival the housekeeper checks the sign and does not knock; the visit is recorded as not done because of DND, and the room obligation is released. That obligation is then excluded from eligible work while DND remains enabled, so the housekeeper can move to other due rooms without repeatedly returning to the same door. It becomes eligible again when DND clears. This does not wake or interrupt the guest. The guest's prior DND setting is restored when the sleep episode ends. Staff sleep is outside this capability.

## Consequences

- V3 decision packet contract version 42 introduces the competing pressure phase and typed predicted wake metadata. Historical packet versions and v2 execution remain readable.
- Every writer that changes fatigue, sleep episode, DND or timer-visible state follows the Run-first lock and fencing protocol in ADR-0060. Timer deadlines are persisted before worker publication.
- A capped nap can leave residual fatigue; if the guest remains above their own tolerance, a later fatigue decision is scheduled rather than forcing another nap.
- The person detail projection shows the owner's fatigue profile and latest sleep episode. Historical Runs retain their existing projections and data.
- The provisional hours and numeric ranges require broader scripted cohorts and representative live runs before calibration claims or policy broadening.
