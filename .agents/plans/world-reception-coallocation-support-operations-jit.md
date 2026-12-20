# Reception staff-room co-allocation support operations JIT

Status: fresh independent exact-plan review PASS on exact owner base `c01cc589e3080ef1cbdb90872a9e2d9164517487`; source edits may proceed within this boundary.
Exact owner base: `c01cc589e3080ef1cbdb90872a9e2d9164517487` (the Session 2 owner branch includes the integrated #363 candidate at `4313e956578069a2aaf3d18d2608273028a4d974` plus the reviewed staff-room time-sharing support extraction).

## Objective and boundary

Move the existing staff-room co-allocation support operations from `world.services` into `world.reception.coallocation`. Keep the historical `world.services` function names as compatibility wrappers. `world.reception.coallocation_choices` remains the owner of the holder's frozen accept/decline choice and finalization after its generic causal event.

The bounded operation family is:

- `_coallocation_holders_match`: compare the captured holder/allocation identities with the current room holder set, including Run identity for every holder and source allocation event.
- `_coallocation_requester_is_eligible`: confirm the requester remains same-Run staff, the opt-in six-room contract still applies, and no allocation already exists.
- `_record_staff_room_coallocation_update`: persist the requester or delivered-holder-private aggregate status row with room/entitlement details only for an approved requester update.
- `_finish_staff_room_coallocation`: lock the pending proposal and recipients, cancel or mark stale only pending/delivered responses, persist the terminal status, and create the appropriate requester/delivered-holder updates.
- `_queue_staff_room_coallocation`: after the persisted reception completion, select a one-holder designated room by pending proposal count and stable room code, persist the proposal/recipient and the requester's private pending update.

Do not change ADR-0045 unanimous consent, privacy, six-room opt-in, non-reserving proposal, deadline or atomic revalidation semantics. Do not change exclusive allocation, time-sharing, Run transaction/lock/sequence ownership, event or decision-receipt behavior. No schema, API, provider, SimPy or behavior changes are included.

## Source and compatibility evidence

At the exact base, the five helpers are contiguous in `world/services.py` around lines 1731-1850. `world.reception.coallocation_choices` invokes holder validation, requester eligibility and terminal cleanup through callbacks supplied by the `world.services` coordinator. Service callsites also use these helpers while assembling private context, validating response delivery, expiring requests, processing reception completion and finalizing decisions.

Keep every callsite and lookup target unchanged. Service wrappers must pass collaborators at call time, including `record_staff_room_coallocation_update` into finish/queue operations, so service-level replacement/patch behavior remains in place. The new module must not import `world.services`. Keep each existing query order, select-for-update scope, update audience, status and privacy condition. Do not add or remove transaction scopes, locks, event writes or sequence changes; callers continue to own the existing Run transaction.

## Existing behavior coverage

`world.test_staff_room_coallocation` covers private named-holder packet and requester aggregate projections, decline privacy, unanimous consent and grant creation, exact delivered-response expiry, observation-cap resume, changed holder generations before and after delivery, cross-Run event identity, ratio-run exclusion and run-completion cleanup. The existing service tests call the legacy names in `world.services`; keep their function names and call-time delegation intact. Do not add a change-detector test for module placement. Add a behavior test only if exact review finds a concrete existing contract gap.

ADR-0045 defines the accepted co-allocation contract and amends ADR-0042; ADR-0047 defines a separate temporary one-slot handover. ADR-0010/0030 keep role work, room access and consent distinct. ADR-0053/0058 keep one Run-owned runtime and SQL authority; this slice only relocates existing support operations.

## Review and validation

Obtain fresh independent exact-plan PASS on this file and exact owner base before source edits. Then move only the five named helper bodies and add the service compatibility wrappers. Run the complete `world.test_staff_room_coallocation` suite, Django system checks, migration drift, compileall and diff validation in the owner worktree. Obtain fresh exact-diff review before handing the JIT and source commit to the manager for serial integration. Do not edit the manager integration branch or create a per-batch PR.

If an exact source review shows the shared helper belongs to the time-sharing operation or moving it would change Run ownership or ADR-0045 behavior, retain that helper and report the concrete source boundary instead of widening the change.
