# JIT: Consent for staff co-allocation

**Roadmap:** Stage 2, staff, rooms and hotel services.
**Status:** Plan-only design slice from `main@e78550125c7d2cdc6046098b02346ff9bee670e5`; no source, schema, run, database, provider, or resource changes are authorized here. Obtain exact independent plan review before any follow-on implementation.
**Goal:** Define whether and how an unrelated staff member may request a sleeping place in a room with an existing staff personal-room allocation, preserving each current holder's consent, privacy, capacity and agency. Keep time-sharing and handover out of this slice unless the design review proves they are necessary to the co-allocation contract.
**Governing sources:** [Stage 2 roadmap](../../roadmaps/version-two/roadmap.md), [feature map](../../roadmaps/version-two/feature-map.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), [Stage 2 accommodation design](../../../docs/v2/hotel-accommodation-sleep-and-coverage.md), [ADR-0042](../../../docs/decisions/0042-exclusive-staff-room-allocation-and-sleep.md), [ADR-0044](../../../docs/decisions/0044-voluntary-staff-room-release.md), [ADR-0009](../../../docs/decisions/0009-separate-room-knowledge-and-entry-permission.md), [ADR-0023](../../../docs/decisions/0023-persist-scoped-room-visit-requests.md).

## Current contract and gap

- ADR-0042 grants one whole room exclusively to one staff member for the run. It explicitly defers sharing, time-sharing and handover pending separate decisions. ADR-0044 allows an awake, rested owner to release their own grant; it does not authorize transfer or sharing.
- `StaffRoomAllocation` is unique by `(run, person)` and `(run, room)`. Sleep eligibility and personal room use derive from that exclusive grant. Any co-allocation design changes a central invariant and likely needs new grant/consent persistence and a migration.
- `RoomVisitRequest` and `RoomVisitResponse` are scoped to a task visit. ADR-0023 concerns guests physically present during a visit. These contracts do not grant a continuing sleeping place or permission to share a staff allocation.
- The existing staff reception path reaches only the requester and receptionist. No current modeled staff-to-staff delivery path or attributable wake stimulus reaches another holder. A reporting relationship, room allocation, current engine presence, or a created request alone must not be treated as delivery or knowledge.
- Stage 2 design proposes unanimous consent from all current valid allocation holders; each response remains private and the requester receives only the aggregate result. Absence, sleep, unavailability, silence or timeout is not consent. Pending asks do not reserve a sleeping place unless an explicit reservation contract is separately chosen.

## Proposed design boundary

1. Preserve distinct concepts: bedroom physical occupancy, personal entry permission, sleeping-place capacity, a continuing personal grant, consent to add another holder, and the current physical occupant. Capacity does not imply consent; a sleeping place is not an activity resource.
2. Define a request as an explicit proposal from a staff requester to add that person to a particular room's personal allocation. Before consent is considered, the requester must have a grounded reason and a known, reachable contact path. Do not reveal hidden room assignment, allocation, current occupant, health, sleep or availability to select or pressure recipients.
3. Require a separate informed allow/refuse decision from every current grant holder. Responses are owner-private. The requester learns only `approved`, `declined`, or `not completed` (silence, timeout, cancellation or undeliverable remain distinguishable in the internal record without disclosing individual responses). No holder response is inferred from presence, sleep, shift, role, relationship or a prior visit permission.
4. The design must resolve delivery before proposing an implementation. A valid contract needs a persisted, attributable event that reaches each recipient, owner-scoped evidence of what that recipient actually received, finite response timing, cancellation/replay semantics, and no automatic wakeup. If those require a new communications or wake capability, defer co-allocation implementation until that capability has its own reviewed design/JIT; do not disguise it as room sharing.
5. On unanimous approval, acceptance must atomically recheck all consent records, each current grant generation, room capacity, every current holder and the requester's eligibility. Concurrent requests for the final sleeping place can produce at most one committed grant; losers retain their own grant and get a private aggregate conflict outcome. A pending request consumes no capacity unless a separately reviewed reservation policy says otherwise.
6. A new holder's permissions must be explicit and limited. Sharing a bedroom does not grant access to another person's property, identity/health/sleep state, private evidence, or authority to release another holder's allocation. Each holder may release only their own grant under ADR-0044. Define what happens when one holder releases while others remain and when the last holder releases.
7. Keep time-sharing/handover separate. If the investigation finds that co-allocation cannot be specified without transferring a sleeping place between time windows, stop and create a distinct design decision rather than implementing a broad room lifecycle.

## Questions this plan must settle

- Which actor can initiate the proposal: requester to each holder, or requester through staffed reception? What does each actor know, and what minimum fact can be conveyed without exposing hidden occupancy/allocation?
- What existing or separately approved delivery mechanism can reach off-duty/asleep holders? The present contract has none. A blocked delivery must not silently count as refusal/approval or wake the recipient.
- What finite response window and expiry/cancellation outcomes are compatible with the per-run observation cap and frozen decisions? Do not choose a numeric duration without product/evidence grounding; retain an explicit unset value for later owner decision.
- Does the proposal have an expiry tied to the allocation generation, and how are late responses or stale consent prevented from applying after a grant changes?
- How are simultaneous valid proposals serialized deterministically without leaking who else asked or reserving a slot implicitly?
- What exact newcomer room-use scope is granted, and what personal belongings or private spaces remain excluded?
- How does owner release affect remaining holders and a new request? No silent transfer or automatic removal is presumed.

## Review procedure and exit criteria

- Reconfirm exact main and inspect current `world/models.py`, `world/services.py`, `world/rules.py`, `world/engine.py`, migrations and tests read-only. Identify exact interfaces that would change and any active owners before proposing implementation.
- Trace current reception request delivery, room offer/accept, allocations, sleep permission, owner release and visit-consent lifecycle. Prove which actor receives each event/evidence; source code comments or role/reporting links are not evidence of delivery.
- Review current Stage 2 invariants/design and ADR conflicts. Reuse room-visit response infrastructure only if its recipient, duration, permission and persistence contract truly matches; do not overload it by name.
- Produce a design recommendation with explicit options, privacy and race boundaries, and a list of implementation dependencies. If no grounded delivery path exists, the decision is to defer runtime co-allocation, identify the prerequisite communication contract, and preserve exclusive allocation unchanged.
- Obtain fresh independent exact-head plan review. This plan does not authorize code, migration, tests, runtime/database setup, provider calls, roadmap disposition changes, or a new ADR. After review, send the recommendation and exact paths to the Session Manager for a separate scope decision. Any implementation JIT must refresh from then-current main and be reviewed separately.

## Resources

No run, database, API, model/provider, or shared resource is needed for this design trace. No resource may be retained for this plan.
