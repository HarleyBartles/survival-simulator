# Stage 2 JIT: Staff accommodation request delivery contract

**Roadmap:** Stage 2, staff, rooms and hotel services.
**Status:** Design and interface gate only, refreshed against `main@108f30ea83ace9b44cb7ce4d0b11c8a0f69b5fa5`. The user has selected a private, attributable staff accommodation relay delivered to each current holder at that holder's next natural decision, without waking them. Room and sleeping-place details remain hidden from the requester until every current holder approves. Each holder sees the named requester and proposed terms; the requester sees only the aggregate outcome until unanimity, then learns the room and sleeping-place details needed to use the grant. This JIT refines the minimum contract; it authorizes no runtime, schema, migration, ADR, test, run, database, or provider change. Any implementation requires a separate refreshed and independently reviewed JIT.
**Goal:** Define a private, attributable, non-waking way to deliver a staff room-sharing proposal to every current allocation holder while keeping room/place details undisclosed to the requester until unanimous approval and keeping holder identities and individual responses private.
**Governing sources:** [Stage 2 roadmap](../../roadmaps/version-two/roadmap.md), [feature map](../../roadmaps/version-two/feature-map.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), [Stage 2 accommodation design](../../../docs/v2/hotel-accommodation-sleep-and-coverage.md), [ADR-0042](../../../docs/decisions/0042-exclusive-staff-room-allocation-and-sleep.md), [ADR-0044](../../../docs/decisions/0044-voluntary-staff-room-release.md), [ADR-0009](../../../docs/decisions/0009-separate-room-knowledge-and-entry-permission.md), and [ADR-0023](../../../docs/decisions/0023-persist-scoped-room-visit-requests.md).

## Why this design slice is next

The Stage 2 roadmap's remaining co-allocation, late-sleeper and external-wake work requires an attributable path to a particular staff member. The co-allocation plan PR #167 is merged, but it intentionally preserves exclusive grants because the current source has no such general path. The user has now selected the high-level relay direction. This plan makes that decision concrete enough for a separately reviewed implementation JIT, without changing runtime behavior or touching Stage 3's active route-baseline run and evidence closeout.

The current source has three similar-looking contracts, none of which is a general staff accommodation request channel:

- `StaffWorkOffer` is a persisted, decision-linked offer from a direct supervisor to one direct report for a catalogued task. It is not a peer request, an accommodation consent, or a general inbox.
- `RoomVisitRequest` is created only after a housekeeper reaches a generated guest room during a claimed cleaning task. Its private responses belong to guests physically present, not staff allocation holders.
- `ReceptionServiceRequest` is a guest inquiry queued for a receptionist and a reception-service task. It does not relay a staff request to other staff.

`StaffRoomAllocation` has one owner per run and one owner per room. Room assignment is hidden from other staff; role or supervisor relationships do not disclose allocation, presence, sleep or willingness. Current route filtering suppresses an unreachable staff accommodation request before creation; it does not record an attempted trip or an owner-experienced failure.

## Selected direction and contract boundary

The selected mechanism is a new **accommodation-specific private service relay**, not a generic inbox, phone, radio, or witnessed physical encounter. A staff member asks the accommodation service to seek a shared place without selecting or learning a hidden room or holder. The service resolves the eligible current holder set internally and delivers one private, source-linked proposal to each holder at that person's next natural decision boundary. Each holder sees the named requester and proposed sharing terms, without learning the other holders or their responses. Delivery does not wake a sleeper or force an immediate decision. A database lookup, allocation lookup, reporting link, event presence, or decision-packet projection alone is not delivery.

Only after unanimous approval does the requester learn the room and sleeping-place details needed to use the grant. The requester never receives individual holder responses or holder identities through this request outcome; all holder proposals and responses remain private. Room grants remain exclusive until a separately reviewed implementation supplies and validates this relay. This JIT does not authorize that implementation. Physical contact is outside this selected path and remains a separate Stage 3/4 design only if later evidence makes it necessary.

The implementation JIT for this selected service relay must include:

- one immutable proposal source, sender identity and purpose; per-holder private delivery evidence that records what that owner actually received and when;
- private allow/refuse choices from every current holder; silence, sleep, unavailability, timeout, cancellation and undeliverable are not consent;
- no holder identity or individual response exposed to the requester; return only aggregate request status, and disclose room/sleeping-place details only after unanimous approval;
- a finite response window grounded in a run setting or later calibration decision, exact-tie behavior at the exclusive observation end, cancellation, late-response rejection and replay semantics;
- versioned consent tied to each current allocation generation, no pending-slot reservation, stable serialization when requests compete, and atomic revalidation of unanimity and sleeping-place capacity at commit;
- no automatic wake, interruption or decision call. If a recipient's next natural decision occurs after expiry, the expired request produces no consent and no decision packet.

## First controlled occupancy variant

For the first opt-in co-allocation experiment, retain the existing 100-guest/12-staff roster used by the manager/deputy variants and configure six staff rooms, with at most two staff allocations per room. This allows up to six shared pairs. Persist the exact integer `staff_room_count` in immutable per-Run/scenario configuration at run creation, set to 6 in this variant. Report rooms per staff as a derived ratio (`staff_room_count / staff_count`), not as a float-only setting; do not allow mid-run mutation. Leave the ordinary scenario's current default and behavior unchanged. This is a controlled experiment, not a permanent hotel population or room ratio. Carry comparisons of other guest/staff/room ratios to Stage 6. This decision does not reserve space for pending proposals or authorize implementation; room capacity, atomic approval and allocation-generation checks remain as specified above and require a separate reviewed implementation JIT.

Time-sharing, handover, room-service work and charges remain separate. ADR-0044 continues to permit only a rested, awake owner to release their own grant. Consent must not grant entry to another person's property or private state.

## Source and ownership procedure

1. Refresh from current `origin/main` and re-read Stage 2 roadmap/design, the feature-map row, ADRs 0042/0044/0009/0023 and the current Stage 3/4 owner cards before finalizing the proposal.
2. Confirm the three existing contracts above against current source: `world/models.py` (`StaffRoomAllocation`, `StaffWorkOffer`, `RoomVisitRequest`/`RoomVisitResponse`, `ReceptionServiceRequest`), `world/services.py` (staff room and request creation, per-person packet construction, room-visit creation/projection, reception task creation), and `world/rules.py` (owner-scoped response options). Do not inspect or query Stage 3's run database or controller. The prior co-allocation JIT's open delivery-choice question is superseded by the direction recorded on current main; its requester-knowledge, persistence and implementation gates remain distinct.
3. Ask the Session Manager to coordinate the concrete Stage 3 communication/owner-knowledge interface before assigning code ownership. Stage 3 owns personal knowledge and communication. Stage 4's physical-interaction, sound and attention work is not required by the selected relay. Do not edit another session's active JIT, run evidence, source branch or run resources.
4. Treat the user's relay choice as the high-level product decision, not approval of a database-only implementation. Resolve the exact requester knowledge, recipient evidence, lifecycle and replay contracts in the implementation JIT. Keep existing exclusive grants until that implementation is reviewed and merged.
5. Write a new implementation JIT against then-current `main`, identify exact owner knowledge and event semantics, and obtain exact-head independent review before any source edit. No ADR or Stage 2 implementation disposition change is made by this design plan alone.

## Exit criteria

- Evidence-backed source trace distinguishes a real delivery path from internal state lookup and from owner-specific option projection.
- The selected relay contract states the modeled source, recipient, content, delivery time, private evidence, wake behavior, expiry, cancellation, replay and disclosure boundaries.
- Stage 3 communication-interface ownership is routed through the Session Manager; no active run, DB, provider, or another session's source worktree is touched.
- The exact plan is independently reviewed. Any implementation follows only after the review and the stated product/interface gate.

## Resources and cleanup

This is a read-only source/design task. No runtime, database, API, provider, Docker, run or other shared resource is required or may be retained.
