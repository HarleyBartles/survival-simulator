# ADR-0075: Store v3 meal durations per Run and model eating as timed work

- Status: Accepted
- Date: 2026-12-25
- Supersedes: None
- Amends: [ADR-0056](0056-meal-window-duty-and-cooking-takeover.md), [ADR-0068](0068-v3-voluntary-staff-meals.md), and [ADR-0073](0073-v3-daily-meal-service-windows.md)
- Amended by: [ADR-0085](0085-v3-seeded-thirst-profile-and-meal-hydration.md) and [ADR-0097](0097-v3-multi-slot-cooking.md)

## Context

The first-hotel setup currently defaults meal preparation to 900 simulated seconds, while one preserved Run has a different effective preparation setting and top-level Run value. Eating a ready meal applies hunger relief immediately when the diner chooses it. The user selected a five-minute preparation default and a ten-minute eating default, with both exposed as sandbox settings, and these values must remain reproducible for each Run.

Changing global defaults alone would make saved Run behavior depend on the current code. Timed eating also crosses the durable order, table-capacity, hunger, worker-boundary, snapshot, and recovery contracts. The existing order lifecycle can represent it without adding a second worker or clock.

## Options considered

- Change only the global preparation constant and keep immediate eating. This would not meet the requested eating duration or make both values reproducible per Run.
- Store both values only in setup output. This would leave accepted Runs without durable settings for replay and recovery.
- Store both sandbox values on each Run and in effective configuration, then add a durable timed eating phase for new Runs. This preserves old Run behavior and lets the existing Run-owned engine settle the meal once.

## Decision

New v3 first-hotel Runs default to `meal_preparation_seconds=300` and `meal_eating_seconds=600`. The settings are positive integer simulation seconds from 1 through 32767, matching the persisted `PositiveSmallIntegerField` range. They may be overridden in the sandbox when a Run is created, and are saved in the Run's top-level fields and `v3_configuration.effective_settings`. Changing a default affects new Runs only.

The implementation at this decision's acceptance pinned new Runs to bootstrap ruleset `v3.declared_hotel.v3`. Later, [ADR-0071](0071-v3-scheduled-guest-arrival-and-check-in.md) introduced first-hotel definition 6 with ruleset `v3.declared_hotel.v4`, retaining the timed eating and voluntary cook contracts while adding receptionist volunteering. Existing v1 and v2 Run rows keep their saved settings and behavior; they are not backfilled with eating durations or rewritten. A Run without a positive eating duration continues to consume a ready meal immediately under its prior behavior.

For a v3 Run with a positive saved eating duration, choosing a ready meal starts a durable `EATING` restaurant-order state with an absolute `eating_due_at`. The diner remains at the restaurant and retains their table until that time. Eating is the person's active meal activity; no new personal or work choice is generated for that diner before settlement. Starting eating does not reduce hunger or count the meal as consumed.

At the saved deadline, one Run-locked transition runs before any choices are produced at that same simulation time. It marks the meal consumed, applies the existing hunger effect, releases the table, and records a causal meal-consumed event linked to the originating choice. A FIFO waiter can claim the freed table only after this transition. A staff diner begins the existing return journey only after eating completes. A replacement worker reconstructs the original deadline from SQL and cannot apply the outcome twice. Service-window close does not cancel a seated diner who is already eating. During `EATING`, the diner is ineligible for personal, work, and meal-service-wait choices, and their hunger timer stays suspended.

These defaults are sandbox mechanics inputs, not calibrated hotel service-time claims. Menu, food quality, nutrition beyond the existing hunger effect, and interruption/resume during eating remain outside this decision.

## Consequences

- The Run record, setup API, MCP create tool, frontend setup, projections, migration, and tests must carry both durations consistently.
- The restaurant order gains an `EATING` state and absolute due time. Database lifecycle constraints and every shared order-status consumer include the state; table allocation treats an eating order as occupied until settlement.
- Worker scheduling and SQL snapshot reconstruction include eating deadlines. Hunger relief and table release occur once at the same durable boundary.
- Existing Run 1 and all other v1/v2 records remain untouched; live mechanics validation uses a new Run with the new defaults.
