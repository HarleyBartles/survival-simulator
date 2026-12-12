# ADR-0028: Purposeful pressure deferral for singleton choices

- Status: Accepted
- Date: 2026-12-11
- Supersedes: None
- Amends: [ADR-0026](0026-local-system-one-with-hosted-jev-fallback.md)

## Context

Local System One requires at least two Choice candidates. The bounded live runs in Stage 7a.2a had 15/141 and 23/128 requests fall back to hosted Jev, all because the frozen packet contained one pressure-backed activity. The engine's `offers_at` threshold makes an activity eligible, not compulsory. Treating a singleton as mandatory would silently convert an ordinary pressure into forced behavior, while removing it would hide a genuine action from the person.

## Options considered

- Have the engine execute a singleton. This avoids a provider call, but misrepresents an eligible voluntary activity as compulsory and can reinforce uniform behavior.
- Drop the singleton and leave the person unchanged. This avoids a hosted call but makes no progress on an expressed pressure and has no recorded person choice.
- Keep the hosted fallback. This preserves a provider choice but routes a no-comparison packet outside the preferred local inference path and still cannot express postponement.
- Add a purpose-specific defer-until-review alternative. This preserves the action, gives the person an explicit way to postpone it, and lets local System One compare real outcomes. It adds durable deferral state and scheduled review work.

## Decision

For the measured singleton pressure-activity case, include a typed option to defer that pressure until a scheduled review. Record the pressure, review time and repeat count in the owner's state, the frozen packet and causal trace. Defer leaves the person's current location and activity unchanged. The deterministic engine schedules and emits an owner-specific review trigger, and local System One chooses again if the activity remains eligible. Do not expose generic wait/no-op choices or fabricate alternatives for staff work, consent, access or other interactions; those require their own grounded semantics. Keep provider failure fallback under ADR-0026 for actual local-provider failure.

Review timing uses one validated codex policy: a 15-minute initial review interval, doubled after each repeated deferral and capped at four simulated hours. These values are provisional and should be revised from observed behavior and decision volume, not treated as calibrated psychology.

## Consequences

The activity remains available without forcing it; local inference can handle the measured pressure singleton without a hosted call. Deferrals add state, migration, scheduling, recovery, replay and UI work. Repeated deferral can add provider calls, so record and measure its frequency and elapsed intervals. The choice does not establish that local and hosted decisions have equal quality, nor does it model a general-purpose wait system.
