# V3 Restaurant Wait and Cook Demand Corrections

**Goal:** Preserve diner agency at a full restaurant, prevent a cook from accepting their own meal as kitchen demand, and explain pressure-deferral timing accurately.

**Architecture:** Definition 21/ruleset v19 versions these first-hotel corrections. Reuse the existing durable `V3RestaurantOrder` and `V3ChoiceRequest` lifecycle. An expired waiting order returns to the existing `WAIT_CHOICE` state with its prior wait choice ID retained; that durable link distinguishes a first wait choice from a post-expiry reconsideration. Continue keeps FIFO position and renews the ten-minute patience deadline. Leave uses the saved owner return location and current route. Cook demand excludes only the current cook's own order. At return arrival, stale departed diner demand becomes terminal `LEFT` with no actionable task claim. Older disposable Runs are not a compatibility target; do not add compatibility machinery solely to retain them.

**Execution Strategy:** Implement inline on a short-lived branch; add failure-first domain/worker tests, verify persistence and recovery, then obtain fresh independent review and required exact-head checks.

**Spec:** [ADR-0092](../../docs/decisions/0092-v3-restaurant-wait-and-cook-demand-corrections.md)

## Files and responsibilities

- `world/v3/restaurant.py`: expiry transition, continue/leave state changes, self-diner departure reconciliation, close-before-seating compatibility.
- `world/v3/choices.py`: accurate first-wait and expiry options, acceptance-time state checks, readable exact deferral intervals.
- `world/v3/worker.py`, `world/v3/persistence.py`, and `world/v3/restaurant_runtime.py`: freeze expiry choices and retain a coherent recoverable choice boundary.
- `world/v3/test_restaurant_wait_expiry.py` and focused v3 cook tests: live state transitions, stale snapshots, FIFO, timing and recovery.
- `docs/decisions/0092-v3-restaurant-wait-and-cook-demand-corrections.md`, decision index, v3 roadmap and feature map: accepted contract and delivery disposition.

## Tasks

1. Add failure-first tests proving a ten-minute wait no longer returns a diner automatically at expiry, that the persisted order instead exposes continue and leave choices, and that the original transition fails before implementation.
2. Reuse the durable waiting order for a post-expiry owner choice. Continuing renews ten minutes while preserving arrival order; leaving starts the current feasible route to the saved return location. Service close still closes unseated orders before allocation and does not offer continuing a closed service.
3. State the actual ten-minute expiry outcome in the initial wait option. Include the current service window and closing time in the post-expiry choice reason. Do not repeat choices at unrelated clock boundaries.
4. Exclude a cook's own restaurant order from that cook's offered kitchen work, while leaving it available to other qualified cooks. Prevent kitchen work from starting while a cook has an active personal meal journey, including revalidation of a work offer frozen before the meal began. Do not add a forced or incomplete meal interruption policy. On return arrival, reconcile a diner who left with `LEFT`, clear their table and report no remaining actionable demand.
5. Replace vague “short interval” pressure-deferral language with a readable duration derived from the exact saved `review_interval_seconds`; test short and multi-hour durations in guest and staff packets.
6. Verify retry/idempotency, active state reconstruction after worker replacement, same-time seat allocation versus expiry, explicit-decline paths, and no duplicate events. Run focused tests, checks and exact-head review.

## Review focus

- A seat freed exactly at the patience deadline is allocated before expiry; a still-full table produces exactly one reconsideration choice.
- Expiry choice accepts only the original order, current owner and current state; duplicate accepted commands return their original receipt.
- Continuing the wait does not jump ahead of earlier orders or create a repeated choice at the same timestamp.
- Service close wins before seating and suppresses continued waiting when the saved window is closed.
- A cook cannot be offered their own order, but another cook can accept it. If the diner leaves during accepted return travel, no stale `SEATED` order or false `task_available` result remains.
- A cook cannot start offered work while their own meal is active, even if an accept response was frozen before the meal began; no preparation or travel journey overlaps the meal.
- Deferral wording and persisted review boundary agree for both short and four-hour reviews.

## Stop conditions

- Preserve meal-window defaults and the service-close-before-seating contract.
- Keep restaurant access, timed meal interruption, hydration timing and broader staff meal policy out of scope.
- Do not infer a wait preference from a one-seed live observation.

## Validation

- Prove each new negative test fails for the intended missing behavior before applying its fix.
- Run focused v3 restaurant, staff-meal, provider/decision and recovery tests; run repository-required checks and final exact-head independent review.
- Keep Run 26 evidence outside MySQL and clean its disposable Run with the named command.
