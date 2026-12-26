# ADR-0077: Handle unanswered v3 housekeeping knocks with private in-room permission

- Status: Accepted
- Date: 2026-12-25
- Supersedes: None
- Amends: [ADR-0010](0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0023](0023-persist-scoped-room-visit-requests.md)

## Context

V3 persists one private room-entry response per person present when a housekeeper knocks. When every response is ignored or unanswered, the current implementation expires the request and releases the room obligation. The housekeeper can immediately claim that same obligation and knock again, producing repeated visits without progress. ADR-0010 already permits work-key entry after no answer, while ADR-0023 leaves the later access outcome to the applicable policy. A work-key entry must not turn silence into evidence that a room is vacant or consent to cleaning.

## Options considered

- Keep releasing work after an unanswered request. This preserves the current permission boundary but repeats the same knock and never uses the accepted work-key path.
- Treat silence as permission to clean. This stops repeated knocks but removes an occupant's chance to decline cleaning after the housekeeper enters.
- Use the work key after a fully unanswered request, then ask every person still present for private permission before cleaning. This adds a durable entry decision phase and recovery boundary, while retaining explicit guest control over cleaning.

## Decision

For new first-hotel definition-7 Runs, the engine uses the housekeeper's work key after the initial response deadline only when nobody answered the knock. There is no separate housekeeper choice at this timeout. This clarifies and replaces ADR-0010's work-key choice step for this versioned case. A saved explicit refusal blocks entry. In a shared room, any explicit refusal blocks entry, and a mix of an allowed response with an unanswered response does not qualify as total silence. Do not expose which person answered or how any other person responded.

If Do Not Disturb is enabled at arrival or by the initial response deadline, the housekeeper does not enter. The DND visit is recorded as not done and the obligation is released under the existing sleep contract. If DND becomes enabled after key entry but before cleaning has been allowed, the housekeeper leaves through the durable exit boundary without starting cleaning. The visit remains DND-blocked and the obligation can be reconsidered when DND clears.

After work-key entry, every guest still physically present receives their own private choice to allow cleaning or ask the housekeeper to leave. Cleaning does not begin until each current occupant has allowed it. A request to leave, an unanswered second response window with an occupant still present, or DND becoming active before permission sends the housekeeper through the existing durable exit boundary and releases the unfinished obligation. If no occupant remains when the second response window ends, cleaning may begin. The second response window uses the existing 60-second room-visit interval. All-occupant consent remains required where multiple guests are present.

For definition-7 Runs, an initial refusal, partial response without full permission, or a post-entry refusal/timeout ends that daily room obligation's attempt. The same obligation is not immediately selected for another knock. A later daily obligation for that room is reconsidered normally. A DND-blocked visit, including DND that begins during the post-entry permission phase, remains reconsiderable when DND clears, as under the existing sleep contract.

Record key entry as a work-key event caused by the unanswered request deadline. It establishes the housekeeper's physical entry and does not establish vacancy or permission. Keep initial responses, post-entry responses, guest observations, and the `handle_room_visit` intention lifecycle in owner-scoped projections. Do not expose one run-wide event per occupant: shared history filters those private records, dense public sequences and causal links are computed within each visible scope, and run-wide counts and intention previews omit the private lifecycle. Other intention history remains unchanged. Aggregate visit events may describe the resulting work or exit state, but do not include a response reason, occupant identity, response value, or per-occupant correlation. Shared exit events coalesce permission and DND exit kinds, and shared visit status does not expose the DND-specific exit phase; the owner-scoped person view retains its exact visit status. A guest learns only their own request and response, the housekeeper's visible entry, and the outcome they experience. The housekeeper's request and timeout records do not reveal occupant identities or individual responses.

Pin the initial policy to first-hotel definition 7 and `v3.declared_hotel.v5`. Definition 8/ruleset v6 and definition 9/ruleset v7 retain the same behavior. Definitions 3 through 6, v1 and v2 keep their saved housekeeping behavior. Do not rewrite historical Runs.

## Consequences

- Definitions 7 through 9 use the durable post-entry permission phase with its own per-occupant response rows and deadline. SQL remains authoritative; worker replacement restores the original deadline and cannot duplicate entry, cleaning, refusal or exit outcomes.
- The worker must expose owner-scoped guest choices at key entry and settle the all-occupant permission rule atomically under the Run lock. Explicit refusal and DND remain stronger than work-key entry. Failed permission for a daily obligation suppresses an immediate retry; the next daily obligation is the reconsideration point. DND remains dynamically reconsiderable when its sign clears.
- V3 projections and decision packets distinguish a pending post-entry permission choice from active cleaning. Existing guest stop/continue behavior remains available after cleaning starts.
- Tests must cover fully unanswered, mixed shared-room responses, explicit refusal, DND, owner-scoped choice packets, no cleaning before all permissions, timeout exit, and SQL reconstruction. A live provider observation may demonstrate the interaction but does not replace deterministic permission and recovery coverage.
- The extra response rows and boundary increase persistence and choice-dispatch work, but avoid an unbounded retry loop and keep consent meaningful.
