# V3 recreation and competing guest choices

**Status:** Active

## Goal

Keep one guest's durable recreation episode exclusive to its owner while preserving the existing voluntary housekeeping response. When an active reading or TV episode and an in-room housekeeping response overlap, the response packet must contain only the applicable housekeeping choices. It must not offer a pressure action that can start another personal journey before recreation ends.

## Contract and scope

- Apply to current first-hotel recreation episodes in `TRAVELLING`, `WATCHING`, or `READING` state.
- Preserve the supported housekeeping response during stationary watching or reading.
- Suppress ordinary hunger, thirst, sleep, and recreation actions while a housekeeping response is available during active recreation. Those pressures remain unchanged and can be reconsidered after the episode ends.
- Revalidate water admission so a previously feasible or tampered option cannot start water travel or drinking during active recreation.
- Keep earlier scenario definitions and unrelated housekeeping behavior unchanged. No activity interruption or priority policy is introduced beyond the accepted existing housekeeping response.

## Acceptance

- A due thirst pressure plus a stationary reading episode and active housekeeping visit offers only the guest's housekeeping responses.
- A water option captured while feasible is rejected by current admission if recreation has since started.
- The guest can still choose to stop or allow housekeeping; the recreation episode records its existing interruption/completion behavior exactly once.
- Ordinary water choice becomes eligible again after recreation ends.
- Existing worker recovery, owner-scoped history and unrelated-person dispatch remain intact.

## Implementation sequence

1. Add failure-first coverage for an active reading episode, due thirst and a pending housekeeping response. Assert the packet contains no water or other ordinary action; separately assert the water validator rejects a previously feasible option during active recreation.
2. Filter the active-recreation response packet to its existing housekeeping response options and add the water admission guard.
3. Run focused recreation, water and housekeeping tests, then the required Django suite. Review the result against ADR-0060, ADR-0077 and ADR-0084 and the v3 invariants.
4. Obtain fresh independent review, satisfy exact-head hosted checks, integrate to main and confirm the MCP target remains ready with current schema.

## Stop conditions

- Stop if an ordinary pressure action must interrupt recreation to preserve an accepted contract; that would require a separate activity-interruption decision.
- Do not alter existing TV or reading durations, effects, role access, housekeeping permissions, or provider preferences.
