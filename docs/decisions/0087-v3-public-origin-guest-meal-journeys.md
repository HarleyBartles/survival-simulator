# ADR-0087: Allow guest meal opportunities from accessible public locations

- Status: Accepted
- Date: 2026-12-30
- Supersedes: None
- Amends: [ADR-0054](0054-curated-versioned-scenario-definitions.md) and [ADR-0086](0086-v3-guest-meal-opportunities.md)

## Context

ADR-0086 lets a guest consider a known, open meal window at an eligible person-scoped decision. Its initial origin check allows only the guest's assigned room or the restaurant. In a hotel, an idle guest in a public lobby or lounge can still consider a known meal and choose whether to travel. Location should determine whether the guest can access the origin, whether a route is open, and how long that route takes.

ADR-0054 requires versioned definitions to preserve existing Run meanings. Broadening definition 15 in place would silently reinterpret historical Runs.

## Options considered

- Keep the assigned-room-or-restaurant boundary. This preserves current behavior but excludes a guest based only on being in another public hotel space.
- Allow every current location. This would expose private rooms and role-restricted spaces as meal origins and ignore physical feasibility.
- Allow the assigned room, restaurant, and accessible public locations with a live route to the restaurant, under a new scenario and ruleset identity. This represents the requested hotel journey while preserving previous Runs.

## Decision

First-hotel definition 16 uses bootstrap ruleset `v3.declared_hotel.v14` and inherits definition 15 / ruleset v13 behavior. During a known open meal window, an otherwise eligible guest may consider the existing voluntary meal opportunity while in their assigned room, the restaurant, or a public location that is known to guests, has no role restriction, is not an assigned private guest room, and has an open route to the restaurant.

The frozen meal option reports the route's current travel duration. At acceptance, the engine rechecks the guest's schedule knowledge, service window, current origin access and route. It persists the route and actual arrival deadline, then uses the existing restaurant arrival, seating, preparation and eating lifecycle. No meal pressure effect applies before the existing meal completion point.

Definition 15 and earlier definitions keep their existing meal-origin rules. The opportunity remains voluntary and person-scoped; it does not interrupt sleep or an ongoing activity. Service close, table allocation, FIFO, meal effects and recovery retain their existing contracts.

## Consequences

- Guests in accessible public areas can consider a known meal without being moved or automatically sent to the restaurant.
- Public-origin choices account for actual route length and fail closed if access or the route changes before acceptance.
- Historical definition-15 Runs retain the original origin boundary.
- This does not define staff meal opportunities, private-room entry, lounge dining, restaurant seating behavior outside existing rules, or new hotel locations.
