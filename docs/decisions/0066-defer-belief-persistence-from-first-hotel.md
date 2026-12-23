# ADR-0066: Defer generated belief persistence from first-hotel acceptance

- Status: Accepted
- Date: 2026-12-23
- Supersedes: [ADR-0065](0065-persist-optional-v3-personal-beliefs.md)
- Amends: [ADR-0061](0061-narrated-v3-decisions.md)

## Context

The current capability is delivering person-scoped Qwen narration alongside an unchanged frozen D1 packet. Typed prior-choice history, option identity, raw fallback, saved-scene recovery, privacy and provider fencing establish that capability without persistent generated beliefs. The user has redirected the work: generated beliefs are optional later exploration and are not an implementation or acceptance gate for narration, sleep or the first hotel. The branch already contains an optional belief prototype from the earlier direction; its presence and existing evidence do not expand the current acceptance scope.

## Options considered

- Continue promoting belief persistence as part of first-hotel delivery. This adds long-lived model, packet, correction and recovery contracts without being necessary to validate narrated choices.
- Treat the existing branch code as optional exploratory behavior, stop expanding it in this capability, and accept narration with empty belief output. A future belief effort can be scoped after a concrete benefit is established.

## Decision

Generated belief continuity, correction and retraction are not required for this capability or the first-hotel acceptance gate. Do not require a real Qwen belief to persist or reach a later D1 request. Empty belief output remains valid. Keep the frozen engine packet and engine-owned options authoritative, and retain the typed same-person applied-choice history used by narration.

The optional belief implementation and its branch-local schema remain exploratory code from the earlier accepted direction. Do not expand, promote or claim it as a first-hotel product contract in this workstream. Preserve the branch's data and provenance; any later promotion, removal or migration decision must consider existing Run data and receive its own scoped review. Belief text never changes eligibility or mechanical outcomes.

## Consequences

- Narrator acceptance is based on person-scoped grounded scenes, unchanged option identity, raw-packet fallback, saved-scene recovery and honest provider-attempt handling.
- Representative live Qwen-to-D1 evidence does not depend on a model spontaneously generating a belief.
- No new belief-memory work belongs in the active narrator or first-hotel plan. Existing prototype checks may run while that code remains, but they are not evidence that the broader v3 capability is complete.
- A future belief exploration must demonstrate a concrete benefit and define privacy, provenance, persistence and recovery scope before the prototype is promoted or removed.
