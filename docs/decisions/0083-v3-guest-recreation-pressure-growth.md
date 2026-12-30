# ADR-0083: Grow guest recreation pressure over awake time

- Status: Accepted
- Date: 2026-12-29
- Supersedes: None
- Amends: [ADR-0060](0060-v3-durable-run-runtime-and-guest-pressure.md) and [ADR-0081](0081-v3-guest-in-room-tv-recreation.md)
- Amended by: [ADR-0084](0084-v3-voluntary-guest-reading.md) and [ADR-0091](0091-v3-staff-boredom-and-voluntary-reading.md)

## Context

First-hotel definition 11 offers a guest voluntary TV recreation from a provisional starting recreation pressure. The typed TV activity reduces that pressure on completion, but there is no ongoing recreation growth, so a guest who watched TV cannot later become eligible for the same choice through ordinary time passage. The user chose to treat recreation pressure as boredom and to grow it per guest while awake, with TV reducing it. Growth is provisional and must not be described as a calibrated population model.

The v3 Run runtime applies pressure only at committed boundaries and rebuilds timers from a coherent SQL snapshot. Guest sleep is a durable person-chosen episode with saved start and wake deadlines. The new growth must preserve exact arithmetic across boundary partitioning and worker replacement, and must exclude sleeping time without making TV or another activity automatic.

## Options considered

- Keep the one-time starting pressure and completed-TV effect. This preserves the small existing feature but does not let guests become recreation-eligible again through time.
- Grow recreation at one shared rate. This is simple but does not reflect the requested per-person variable pressure profile.
- Add a narrow seeded per-guest rate around the existing provisional codex rate, persist a fractional remainder, and grow only across committed awake seconds. This adds persisted state and a scenario ruleset while keeping the mechanics deterministic and bounded.

## Decision

First-hotel definition 12/ruleset `v3.declared_hotel.v10` enables guest recreation pressure growth. Each supported guest receives a stable seed- and person-scoped rate between 0.04500 and 0.05500 pressure per awake hour in 0.00001 increments, centered on the existing provisional 0.05 codex value. The rate is provisional. Definition 11/ruleset v9 and earlier Runs keep their saved recreation behavior.

At each committed v3 time boundary, the engine accrues growth only for elapsed seconds when that guest is awake. Time travelling to sleep remains awake time. Overlap with a persisted sleeping episode is excluded, including a boundary that settles the wake deadline. Pressure and an exact integer remainder are stored on the person in the same transaction as the Run clock and boundary command receipt. The first committed threshold crossing appends one owner-scoped event; recovery does not apply the same interval or event twice.

When the guest reaches the existing 0.45 offer threshold, the existing eligibility rules may expose a voluntary assigned-room TV choice and its finite deferral option. Growth does not select the option or override other eligible needs. The existing TV episode remains responsible for its saved travel/watch deadlines and completion-only recreation reduction.

This slice applies only to guests. It does not define staff recreation or shift-duty behavior. Reading may reduce the same pressure when implemented as a modeled activity; ADR-0084 sets the first bounded reading behavior. Lounge TV, group viewing, and social interaction remain out of scope. No choice frequency or population calibration is claimed.

## Consequences

- Pressure can make a previously completed TV activity eligible again after enough awake time, while individual seeded rates create small reproducible variation.
- Persisted remainders and sleep boundaries make pressure values independent of how committed time is partitioned and support worker replacement.
- The new growth behavior requires a schema field and is restricted to definition 12/ruleset v10 so saved earlier Runs retain their prior behavior.
- The rate band, existing threshold, and TV effect remain provisional. Deterministic mechanics and recovery tests do not establish natural choice frequency or calibrated guest behavior.
- Staff recreation requires a separate design that honors demand-backed on-duty obligations.
