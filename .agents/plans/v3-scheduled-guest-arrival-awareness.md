# V3 Scheduled Guest-Arrival Awareness Implementation Plan

> One bounded Stage 7 capability, including scenario versioning, persistence, owner-visible history, recovery and final integration.

**Goal:** Let a physically present person sometimes notice a scheduled guest entering the lobby and retain only the witnessed guest, place and time as owner-scoped, source-linked Evidence for later relevant choices and personal history.

**Architecture:** Reuse ADR-0012's event-time co-presence and seeded-attention contract. In the fenced boundary transaction, snapshot the pre-boundary physically present lobby population and active-activity state before same-time movement. Each newly persisted `v3.guest.arrived` event draws attention independently for those eligible people using stable Run seed, source sequence and observer identity. Persist selected observer codes on the source event for replay, but redact that private selection from run-wide and other-person history projections. Write one owner Evidence fact and one owner-only history event per selected observer, plus a private batch marker even when nobody notices. Reuse `Evidence`, `WorldEvent`, and `KnownEvidence`; do not introduce another observation table or interaction.

**Provisional attention policy:** Pin the initial scenario values to first-hotel definition 9 and ruleset `v3.declared_hotel.v7`: arrival salience 8,000 basis points; a person with a running `Activity`, or either participant in an active lobby check-in service, has 5,000 basis points of attention available and others have 10,000; divide by the number of eligible pre-boundary observers (minimum one); an observer notices when their deterministic 0-9,999 draw is below the integer threshold `min(10,000, salience * available_attention // (10,000 * eligible_count))`. There is no relevance boost in this slice because no guest-arrival expectation or concern is established. These values are scenario mechanics for the first hotel, not calibrated rates.

**Tech stack:** Django transaction and ORM, current fenced v3 boundary, typed knowledge contracts, saved scenario manifest/effective settings, owner history and frozen D1 packets.

**Existing contracts:** [ADR-0012](../../docs/decisions/0012-record-observed-co-presence-as-causal-events.md), [ADR-0019](../../docs/decisions/0019-time-bounded-person-evidence.md), [ADR-0027](../../docs/decisions/0027-event-scoped-personal-evidence-identity.md), [ADR-0048](../../docs/decisions/0048-bounded-person-state-history-projection.md), [ADR-0071](../../docs/decisions/0071-v3-scheduled-guest-arrival-and-check-in.md), [ADR-0077](../../docs/decisions/0077-v3-no-response-housekeeping-entry.md), [ADR-0078](../../docs/decisions/0078-v3-manager-directed-demand-work.md).

## Scope and boundaries

- Only scheduled first-hotel arrival events in definition 9/ruleset v7 get this attention policy. Existing definitions 1-8 and all unrelated scenarios retain their saved behavior.
- Candidates are people already physically located in the lobby at the start of the fenced boundary, excluding the arriving guest and anyone whose durable journey still marks them travelling. The stored origin location of a traveler is not physical co-presence.
- Same-boundary arrivals use one frozen pre-boundary observer snapshot. They cannot notice one another merely because the event loop created the first arrival before the second.
- Notice is passive: no pending choice, interruption, wakeup, interaction, relationship change, or person-location mutation.
- Evidence describes only the public arrival source event, arriving person's code, lobby and simulation time. Never copy the scheduled-arrival profile, age, needs, room, or private state.
- Only the selected observer receives Evidence and a private history event. The source event's selected-observer list and private batch markers are redacted from public and non-owner history projections. Run-wide history continues to show the arrival itself.
- The arriving person's later reception choice receives their own eligible owner-scoped arrival observations, if any. A later choice by another guest receives only that guest's own as-of facts. Do not change the packet version or make unrelated choices carry arrival evidence.
- No schema migration is expected: use existing event, Evidence and JSON configuration storage. Verify the migration check rather than assuming it.

## Plan

1. **Version and document the capability.** Add first-hotel definition 9 and ruleset v7 with saved effective attention settings. Extend all current first-hotel capability gates so v9 retains definitions 8's hydration, arrivals/check-in, meal windows, housekeeping entry, receptionist volunteering, cook volunteering, manager and deputy creation, and manager-directed work. Preserve each older definition/ruleset pair. Amend ADR-0077 and ADR-0078 only to state that v9/v7 retains their existing behaviors; ADR-0012 already contains the arrival attention policy. Retire the completed check-in-awareness plan and point Stage 7 at this arrival plan while retaining the merged #415 behavior in the roadmap note.
2. **Prove the missing behavior first.** Add a real fenced boundary test with a due scheduled arrival, physically present lobby people, a persisted travel-origin person and a same-boundary second arrival. Assert that selected owners get source-linked Evidence. Run that focused test before implementation and capture its expected failure; do not weaken the assertion to make setup pass.
3. **Resolve attention deterministically from frozen state.** Add a small, namespaced seeded draw helper with stable serialization and no global RNG. Snapshot eligible lobby people and their running generic activities or active check-in service at transaction entry. Apply saved v9 settings per arrival source sequence, persist selected observer codes on the source event, and freeze an empty batch as well as a non-empty one.
4. **Persist owner knowledge atomically.** For each selected owner, create an observed Evidence fact and one private causal history event. Add the arrival-observation predicate and private history filters. The arrival event, selected codes, owner Evidence/history, batch marker and arrival row must remain in the same boundary transaction.
5. **Project only relevant owner facts.** Validate source event, run, predicate, owner, event-scoped subject identity, timestamp, location and minimal value before projecting to an arriving guest's frozen reception packet. Verify owner person detail/history, a second guest's exclusion, participant/non-observer exclusion and public-run-history redaction.
6. **Exercise replay and failure paths.** Verify repeated processing after a worker-owner replacement does not duplicate selected Evidence/history or recalculate an empty observer set; same seed and same event sequence select the same owners, while a different source sequence can differ. Inject failure after an owner write and assert the source arrival, new person, scheduled-arrival transition, Evidence, owner history and batch marker all roll back.
7. **Validate and integrate.** Run focused arrival and awareness tests, all `world.v3` and `world.history` tests with four workers, Django checks, and the no-migration check. Review every definition/ruleset gate and privacy projection. Obtain a fresh independent review of the exact final diff, resolve findings, verify exact-head required CI, merge the PR to `main`, then fast-forward the root checkout without disturbing its pre-existing untracked `manager-queue.md`.

## Acceptance criteria

- A definition-9/ruleset-v7 due arrival can produce a deterministic subset of physically present lobby observers; no candidates outside the frozen population are considered.
- Two arrivals due at the same boundary cannot observe each other through loop order. Persisted travellers are excluded even when `Person.location` still names the lobby.
- Only selected owners retain an `observed` Evidence fact linked to the exact arrival event and one owner-private causal history entry. The event-time value has only guest identity, lobby and time/source provenance.
- Arrival evidence reaches only an eligible, relevant, owner-matched, as-of frozen reception packet. It does not change available options. Other guests, run history and public projections cannot inspect an owner's witness selection.
- Same source replay and worker replacement are idempotent, including a source with zero selected observers. A later lobby arrival does not become a retroactive witness.
- Injected failure leaves no partial arrival or observation state.
- Definition 8/ruleset v6 behavior remains intact and definition 9/ruleset v7 inherits all supported first-hotel capabilities, including deputy creation and manager offers. Generic running activities and active lobby check-in service both use the engaged attention fraction. No historical Run is rewritten and no schema migration is introduced.

## Recovery and stop conditions

- The per-Run lock and transaction are the authoritative serialization and atomicity boundary. Existing Evidence event-owner identity and a batch marker prevent both duplicate writes and recalculation when the selected set was empty.
- If any API or person projection exposes the source event's selected-observer list or private marker, fix the shared projection before integration.
- If observer eligibility cannot be derived from the frozen boundary state, stop and refine the state snapshot instead of inferring witnesses from post-boundary locations.
- If definition 9 cannot preserve an older first-hotel contract by extending its explicit version/ruleset gate, do not silently mutate the older gate; amend the exact dependent contracts and tests.
- Keep broader expectations, family relationships, purposeful interruptions, conversation, announcements, beliefs and calibrated attention rates out of this slice.
