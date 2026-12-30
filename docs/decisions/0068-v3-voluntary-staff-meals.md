# ADR-0068: Support voluntary staff meals in v3

- Status: Accepted
- Date: 2026-12-23
- Supersedes: None
- Amends: [ADR-0067](0067-v3-off-shift-staff-sleep.md); amended by [ADR-0070](0070-v3-decision-scoped-supervisor-context.md) and [ADR-0088](0088-v3-staff-pre-hunger-meal-opportunities.md)

## Context

ADR-0067 added individual staff hunger and fatigue profiles while leaving voluntary meals for a later slice. Without a meal response, staff who cross their own hunger tolerance cannot choose food. Reusing the guest restaurant lifecycle must also preserve staff schedules, work eligibility, return locations, and the fenced Run recovery model.

## Options considered

- Defer staff meals until a broader staff needs model exists. This leaves a modeled due hunger pressure without an available response.
- Start staff meals automatically at break time. This treats a schedule window as a command and can pull staff away from unrelated state without a personal choice.
- Offer a voluntary standard meal only when personal hunger is due and the canonical schedule allows a meal, then use the existing restaurant lifecycle.

## Decision

Staff may choose the standard restaurant meal when their persisted hunger profile reaches its tolerance and `staff_duty_context` reports `BREAK_AVAILABLE` or `OFF_SHIFT`. A break only makes the choice eligible; it does not force staff to eat or interrupt accepted work. On-shift hunger remains pressure without a meal option until a later eligible window.

The meal uses the shared restaurant travel, seat, wait, cook, preparation, and ready-meal lifecycle. Each staff order persists the person's originating hotel location before travel. Consuming a prepared meal or choosing to leave a full-table queue starts a durable return journey to that location. The staff member remains at the restaurant until the route's original deadline commits; work eligibility then derives from the restored location.

Staff pressure and restaurant timers are captured in the Run-locked SQL projection and reconstructed into the existing Run-owned SimPy environment. Staff restaurant-choice eligibility begins at contract version 46; later packet changes may use a higher centralized contract version.

## Consequences

- Voluntary staff meals share the guest restaurant and kitchen mechanics without introducing another worker, clock, table system, or automatic meal rule.
- Restaurant orders now carry an optional durable return location. New staff orders require it; historical guest rows continue to derive their destination from the guest room assignment.
- Staff return travel after eating is a recoverable `RETURNING` restaurant order with a consumed meal outcome. The existing order timer projection reconstructs its absolute deadline.
- Staff meal profiles and pressure ranges remain provisional model candidates. Representative live-run and restart evidence is required before first-hotel acceptance.
