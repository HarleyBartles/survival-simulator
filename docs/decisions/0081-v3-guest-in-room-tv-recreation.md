# ADR-0081: Offer voluntary guest TV recreation in assigned rooms

- Status: Accepted
- Date: 2026-12-26
- Supersedes: None
- Amends: [ADR-0060](0060-v3-durable-run-runtime-and-guest-pressure.md)
- Amended by: [ADR-0083](0083-v3-guest-recreation-pressure-growth.md) and [ADR-0084](0084-v3-voluntary-guest-reading.md)

## Context

The first-hotel layout already has private rooms and the codex already defines a bounded TV activity with a recreation effect. V3 stores recreation as a person need, but has no recreation growth, decision, or activity lifecycle. A guest otherwise has no v3 leisure choice. The accepted Run-owned runtime contract requires timers and outcomes to remain durable across worker loss, and guest room access is personal state tied to the assignment.

## Options considered

- Leave guest TV as a location declaration without a v3 choice. This avoids a new behavior but leaves the existing room offering unused by guests.
- Add continuous recreation profiles and growth, then schedule thresholds. This introduces a new ongoing pressure model and calibration surface beyond the bounded first activity.
- Add a provisional, versioned starting recreation pressure and a voluntary, durable room-TV activity. This exposes one choice without claiming a calibrated growth process.

## Decision

First-hotel definition 11, ruleset `v3.declared_hotel.v9`, declares TV in each guest room with one personal-use capacity. Its guests begin at the existing codex recreation threshold of 0.45. This is a provisional scenario starting condition only; it does not assert ongoing recreation growth or a calibrated population distribution. Definitions 2 through 10 and their saved Runs retain their previous room offerings and pressure behavior.

When recreation is due, an eligible guest may choose TV in their own assigned room, including feasible travel there, or wait and reconsider under the existing pressure-deferral policy. The engine revalidates the assignment, room offering, guest access, saved route, current choice revision, and competing personal journeys. The choice creates one SQL-owned episode with persisted arrival and watch deadlines. Arrival and completion settle once at their saved simulated times. The existing typed 1,800-second duration and `-0.3` recreation effect apply at completion only. If the guest responds to an in-room housekeeping permission choice while watching, the episode is interrupted, the guest's response proceeds under the existing room-access contract, and no recreation relief is applied. The episode, choice link, owner-person event and read projection preserve the causal history and support worker reconstruction.

This decision does not add lounge TV, group viewing, social interaction, or continuous recreation growth.

## Consequences

- New behavior is gated by the persisted scenario definition and bootstrap ruleset; prior Runs do not acquire a new choice through a code update.
- A guest can decline TV by using a finite reconsideration choice. Watching never starts from a room declaration or pressure alone.
- Travel and activity deadlines are durable SQL facts, not transient worker timers. Recreation relief is applied once after the activity completes.
- An in-room housekeeping response interrupts active TV and records that outcome for the guest; it does not apply the completion effect.
- The initial pressure, duration and effect are provisional. Mechanics tests establish implementation and recovery, not natural frequency, preference, or calibration.
- Later recreation growth or additional leisure settings require their own evidence and design; they are not implied by this slice.
