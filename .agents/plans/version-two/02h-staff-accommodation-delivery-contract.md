# Stage 2 JIT: Staff accommodation request delivery contract

**Roadmap:** Stage 2, staff, rooms and hotel services.
**Status:** Design and interface gate only, based on `main@fe03abc923f9af8c229d7107935f91aef62135dd`. No runtime, schema, migration, ADR, test, run, database, provider, or shared-document change is authorized by this plan. Any implementation requires a separate refreshed and independently reviewed JIT.
**Goal:** Define a private, attributable, non-waking way to deliver a staff room-sharing proposal to every current allocation holder without teaching the requester hidden room, holder, or occupancy facts.
**Governing sources:** [Stage 2 roadmap](../../../docs/v2/roadmap.md), [feature map](../../../docs/v2/feature-map.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), [Stage 2 accommodation design](../../../docs/v2/hotel-accommodation-sleep-and-coverage.md), [ADR-0042](../../../docs/decisions/0042-exclusive-staff-room-allocation-and-sleep.md), [ADR-0044](../../../docs/decisions/0044-voluntary-staff-room-release.md), [ADR-0009](../../../docs/decisions/0009-separate-room-knowledge-and-entry-permission.md), and [ADR-0023](../../../docs/decisions/0023-persist-scoped-room-visit-requests.md).

## Why this design slice is next

The Stage 2 roadmap's remaining co-allocation, late-sleeper and external-wake work requires an attributable path to a particular staff member. The co-allocation plan PR #167 is merged, but it intentionally preserves exclusive grants because the current source has no such general path. This plan addresses that dependency without changing runtime behavior or touching Stage 3's paused route-baseline run and evidence closeout.

The current source has three similar-looking contracts, none of which is a general staff accommodation request channel:

- `StaffWorkOffer` is a persisted, decision-linked offer from a direct supervisor to one direct report for a catalogued task. It is not a peer request, an accommodation consent, or a general inbox.
- `RoomVisitRequest` is created only after a housekeeper reaches a generated guest room during a claimed cleaning task. Its private responses belong to guests physically present, not staff allocation holders.
- `ReceptionServiceRequest` is a guest inquiry queued for a receptionist and a reception-service task. It does not relay a staff request to other staff.

`StaffRoomAllocation` has one owner per run and one owner per room. Room assignment is hidden from other staff; role or supervisor relationships do not disclose allocation, presence, sleep or willingness. Current route filtering suppresses an unreachable staff accommodation request before creation; it does not record an attempted trip or an owner-experienced failure.

## Design boundary and recommendation

Compare only two possible delivery primitives, then recommend one or explicitly defer:

1. **Accommodation-specific private service inbox.** A staff member asks the existing accommodation service to seek a shared place without selecting or learning a hidden room or holder. The service resolves the eligible room/holder set internally and places one private, source-linked proposal in each current holder's decision input at that person's next ordinary decision boundary. It does not wake a sleeper, force an immediate decision, or expose other holders or their replies. It is a new modeled service relay and must be explicitly accepted as such; do not imply a phone, radio, physical visit or generic messaging bus.
2. **Observed physical request.** A requester or designated staff member travels to a known destination and makes an observable, owner-attributable request. This requires a grounded way to learn the destination and holder, physical route and interaction, sound/attention rules, and a no-automatic-wake policy. No existing staff-room path currently supplies these facts; if selected, defer implementation to a separately reviewed Stage 3/4 interface and return to Stage 2 with its exact contract.

Recommended default for discussion: keep current grants exclusive and use no delivery primitive until the user accepts an explicit accommodation-specific service relay or a reviewed physical interaction design supplies an observed path. Do not treat database targeting, an allocation lookup, a reporting link, event presence, or a decision-packet projection by itself as an in-world delivery mechanism. Do not build a generic request bus as a shortcut.

If the service inbox is accepted in a later implementation JIT, its minimum contract must include:

- one immutable proposal source, sender identity and purpose; per-holder private delivery evidence that records what that owner actually received and when;
- private allow/refuse choices from every current holder; silence, sleep, unavailability, timeout, cancellation and undeliverable are not consent;
- no holder identity, room identity, allocation, presence, sleep or individual response exposed to the requester before the agreed disclosure point; return only an aggregate outcome;
- a finite response window grounded in a run setting or later calibration decision, exact-tie behavior at the exclusive observation end, cancellation, late-response rejection and replay semantics;
- versioned consent tied to each current allocation generation, no pending-slot reservation, stable serialization when requests compete, and atomic revalidation of unanimity and sleeping-place capacity at commit;
- no automatic wake, interruption or decision call. If a recipient's next natural decision occurs after expiry, the expired request produces no consent and no decision packet.

Time-sharing, handover, room-service work and charges remain separate. ADR-0044 continues to permit only a rested, awake owner to release their own grant. Consent must not grant entry to another person's property or private state.

## Source and ownership procedure

1. Refresh from current `origin/main` and re-read Stage 2 roadmap/design, the feature-map row, ADRs 0042/0044/0009/0023 and the current Stage 3/4 owner cards before finalizing the proposal.
2. Confirm the three existing paths above against current source: `world/models.py` (`StaffRoomAllocation`, `StaffWorkOffer`, `RoomVisitRequest`/`RoomVisitResponse`, `ReceptionServiceRequest`), `world/services.py` (staff room and request creation, per-person packet construction, room-visit creation/projection, reception task creation), and `world/rules.py` (owner-scoped response options). Do not inspect or query Stage 3's run database or controller.
3. Ask the Session Manager to coordinate the concrete Stage 3/4 message/observation interface before assigning code ownership. Stage 3 owns personal knowledge and communication; Stage 4 owns physical interaction, sound and attention. Do not edit their active JIT, run evidence, source branch or run resources.
4. Present the alternatives and recommended default through the manager's design-question process. If the user does not approve either a service relay or an observed physical path, preserve exclusive room grants and record the dependency as still pending. Do not implement.
5. If a path is accepted, write a new implementation JIT against then-current `main`, identify exact owner knowledge and event semantics, and obtain exact-head independent review before any source edit. No ADR or Stage 2 disposition change is made by this design plan alone.

## Exit criteria

- Evidence-backed source trace distinguishes a real delivery path from internal state lookup and from owner-specific option projection.
- A recommendation states the modeled source, recipient, content, delivery time, private evidence, wake behavior, expiry, cancellation, replay and disclosure boundaries, or explicitly defers delivery because neither candidate is grounded/approved.
- Stage 3/4 shared interface ownership is routed through the Session Manager; no active run, DB, provider, or source worktree is touched.
- The exact plan is independently reviewed. Any implementation follows only after the review and the stated product/interface gate.

## Resources and cleanup

This is a read-only source/design task. No runtime, database, API, provider, Docker, run or other shared resource is required or may be retained.
