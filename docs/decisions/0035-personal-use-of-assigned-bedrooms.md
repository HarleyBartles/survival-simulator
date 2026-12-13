# ADR-0035: Restrict personal use of bedrooms to assigned guests

- Status: Accepted; staff personal use amended by [ADR-0042](0042-exclusive-staff-room-allocation-and-sleep.md)
- Date: 2026-12-11
- Supersedes: None
- Amends: [ADR-0009](0009-separate-room-knowledge-and-entry-permission.md)

## Context

The accommodation slice creates a persisted bedroom for each guest party and also creates vacant bedroom inventory. Location knowledge and physical access do not decide whether someone may use a room's personal amenities. An empty assignment must not turn a bedroom into a public leisure space, and staff access for a work task must not imply that staff may rest, read, watch television or drink water there as a personal activity. The engine reconstructs both live choices and bootstrap choices from scenario state, so the same rule must govern both paths. Existing runs predate the bedroom marker and cannot be safely reinterpreted from a null value.

## Options considered

- Treat bedrooms with no current party assignment as generally available. This makes spare rooms useful immediately, but invents a permission grant from missing assignment state.
- Infer personal access from location knowledge, reachability, generic role access or staff work access. This conflates distinct facts and can leak private amenities to people who only know a route or have a scoped task.
- Require a nonempty assignment matching the guest's party for personal bedroom use; give staff no personal bedroom grant until a later explicit accommodation assignment exists. Keep work-scoped and visit-scoped entry governed by their existing rules. This limits current behavior but gives vacancies an unambiguous meaning and preserves separate permission systems.

## Decision

For new current-ruleset runs, a guest may choose personal activities in a bedroom only when the bedroom has a nonempty party assignment equal to the guest's own party. A vacant bedroom and another party's bedroom are ineligible for those choices. Staff receive no personal bedroom-use grant in this slice, even when they know or can reach the room; an explicit later staff-room assignment may grant that use.

Apply this personal-use rule to both live decision generation and the deterministic bootstrap through the shared option eligibility function. Recheck it when applying a saved personal choice and immediately before a traveler crosses into its bedroom destination. If assignment changed, preserve the saved answer as history, invalidate its boundary, freeze a fresh decision from current state and do not create the activity or a false arrival. A failed travel attempt releases its activity token and creates a causal activity failure. Leaving a room remains possible.

Personal use does not change room-location knowledge, physical reachability, guest visit consent, staff work access or housekeeping task eligibility. Do not put other parties' allocation state into a decision owner's packet. Runs with an older bootstrap ruleset remain readable, but state-changing decision or advancement operations reject them; do not infer old bedroom identity from the new nullable marker.

## Consequences

- Vacant rooms are inventory, not implicitly public amenity spaces.
- Personal use, route knowledge, work access and visit consent remain separate facts.
- Room assignment changes can invalidate a previously eligible choice, so apply and arrival both require current-state checks.
- Bootstrap and live option generation depend on the shared rule; any future alternate decision path must use the same rule.
- Staff sleeping arrangements require a later explicit allocation policy, and legacy ruleset runs need an intentional migration or reset policy before they can be changed safely.
