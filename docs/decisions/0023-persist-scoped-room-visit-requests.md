# ADR-0023: Persist scoped room-visit requests and private responses

- Status: Accepted
- Date: 2026-12-10
- Supersedes: None
- Amends: [ADR-0010](0010-shared-staff-tasks-and-housekeeping-entry.md)
- Amended by: [ADR-0077](0077-v3-no-response-housekeeping-entry.md)

## Context

Housekeeping needs a durable request-and-response interval between reaching an occupied room and entering or leaving. An immutable event can explain that a knock happened, but it cannot represent whether each resident has answered or whether the request is still pending. The application rebuilds SimPy environments at boundaries, so live SimPy event, timeout and process objects cannot be the persisted source of request state.

Shared rooms also require independent consent. One person's answer must not become another resident's knowledge, and the housekeeper must not learn actual occupancy or another guest's answer before observing it.

## Options considered

- Infer pending requests and answers from narrative event payloads. This avoids tables but makes current request status dependent on interpreting and scanning history.
- Store one mutable request JSON value on the staff task. This is compact but mixes request lifecycle with task state and cannot enforce one response per occupant or support person-scoped queries cleanly.
- Persist a typed request linked to its task, activity, requester and room, with one response row per guest who is physically present. This adds relational state and migration work but makes ownership, deadlines and private answers addressable.

## Decision

Represent each room visit as durable semantic state separate from immutable WorldEvent records. A request is linked to the claimed work task, the visit activity, the requester, target room, purpose, request time, response deadline, status and causal request event. Only one request per task may be pending at a time.

At the knock boundary, create a private response record for each guest physically present. Freeze each guest's own request prompt and allow, refuse or ignore options in that person's decision packet. Do not include other residents' identities or responses in the packet. A silent or ignored response remains unresolved until the request deadline; it is not consent or evidence that the room is empty.

Persist selected responses with the decision that caused them and an immutable response event. Use stored semantic state to reconstruct any later SimPy timeout; never persist SimPy event objects. Keep housekeeper knowledge of occupancy separate from actual occupancy and expose it only after the housekeeper makes an observation at the room.

If the response window ends without full permission, the requester receives only the fact that entry permission was not granted. Do not report that nobody responded or reveal individual answers; a shared room can contain a mix of allowed and unanswered responses.

The task and request must remain within one run and hotel. A pending-task reference with a database uniqueness constraint enforces one active request per task on MySQL, where partial unique constraints are unsupported. Other cross-row run and person-scope checks belong in the transactional service.

## Consequences

- Pending request state survives boundary reconstruction and can be queried without interpreting the full event history.
- Shared-room consent remains independent and private; any later access outcome must wait for the policy defined in ADR-0010 and the current implementation plan.
- Request creation, each person's response, timeout and resulting entry or departure need explicit causal links and atomic transitions.
- The relational model has more rows and lifecycle rules than a task payload. Keep it limited to this hotel interaction and reuse the shared staff-task and activity lifecycle rather than introducing a general request bus.
