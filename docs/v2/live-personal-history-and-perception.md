# Live personal history and perception

Status: accepted staged design for 7a.2a, refreshed 11 December 2026 against merged provider PR #75 and the implemented evidence identity rule in ADR-0027. This document records bounded owner history only; it does not approve bystander attention, door-state changes, spatial exposure, relationship inference, SLM selection, meal service or outbreak behavior. The implementation plan is [Stage 7a.2a](../../.agents/plans/version-two/07a2a-live-personal-activity-history.md). See the [codex and personal knowledge design](codex-and-personal-knowledge-design.md), [simulation invariants](simulation-invariants.md), and ADRs [0012](../decisions/0012-record-observed-co-presence-as-causal-events.md), [0017](../decisions/0017-structured-jev-state-and-grounded-option-criteria.md), [0019](../decisions/0019-time-bounded-person-evidence.md), [0020](../decisions/0020-person-specific-current-understanding.md), [0023](../decisions/0023-persist-scoped-room-visit-requests.md), [0024](../decisions/0024-shared-spatial-geometry-for-simulation-and-display.md), [0026](../decisions/0026-local-system-one-with-hosted-jev-fallback.md) and [0027](../decisions/0027-event-scoped-personal-evidence-identity.md).

## Goal

Make a person's own completed, failed and interrupted activities available as compact, private, source-linked history at later eligible decisions. Add evidence about interactions only when the existing mechanics show that a person participated or a report was actually delivered to them. The world event records what happened; personal evidence records what that person experienced, observed or was told. Neither is a substitute for the other.

The next proposed slice follows the local System One provider work and precedes meal service. It can cover owner experience without choosing bystander attention or spatial exposure semantics. Meal and reception work should add the actual participants' experience and delivered information alongside those interactions, rather than inventing dialogue or backfilling unmodeled witnesses.

## Evidence and limits

Three 100-person scripted runs on the current staff-shift feature branch produced 12,180-12,549 world events and 1,306-1,328 activities per run, but zero `Evidence` rows learned after live start. These runs reached next-day 09:27-10:07, not lunch or a full day. This supports investigating whether people can retrieve their own recent live outcomes; it does not establish all missing history is useful or that packet growth caused slowdown.

An isolated historical-code spike on v2 commit `3cf6aec` exercised a transaction-integrated hook for ten completed drink activities over two simulated minutes. It produced 59 owner evidence records, including 13 fused synthetic visual/audio records. Cues and attention assumptions were uncalibrated. A precommit process death rolled back the event and evidence in that fixture; one two-process race yielded one commit and one stale-state result without duplicate event/owner pairs. A short replay using saved scripted answers and recorded observations matched selected normalized fields. These tests do not prove general crash recovery, complete-world replay, external-provider recovery or a production observation model. Detailed results and limits are in the source side-chat spike artifacts; the JIT plan must repeat relevant checks on current code.

The scratch prototype also showed unresolved semantics: same-second arrival ordering changed who was present in captured observer snapshots; a synthetic door/sound order changed exposure; the door state was a global non-persisted overlay; and the prototype captured every person's position per event. Ten receipt JSON values occupied 35,837 bytes before database overhead. MySQL JSON changed a float representation in a naive receipt hash. Do not copy this snapshotting, door, attention or serialization approach into production.

## Model vocabulary and responsibility

- **World event:** causal record of actual state change, possibly containing facts no person knows.
- **Cue/exposure:** a bounded visible, audible or delivered aspect and whether it could reach a person. Exposure is not knowledge.
- **Attention outcome:** whether an exposed person noticed, under a future explicit and reproducible policy. Direct participation and delivered reports have their own semantics.
- **Personal evidence:** source-linked experience, observation or delivered report owned by a specific person, with event/effective and learned simulation times, known subject, type, content and visibility rules.
- **Understanding:** a sourced current belief derived from evidence under an explicit rule. Keep unknown, stale, conflicting and corrected distinct. Any model-suggested interpretation remains a hypothesis, never source truth.
- **Decision wake reason:** a meaningful event, activity completion, delivered request or scheduled review. Passive notice alone does not trigger a decision.

Keep existing engine-owned eligibility and deterministic outcomes. A decision provider selects only among eligible options from the owner's frozen context. Do not expose an actor identity, intention, destination, need or internal foreign key merely because it exists on a world event.

## Bounded first slice

Record the owner's own existing activity outcome when an activity completes, fails or is interrupted. Include only information the owner could know: activity meaning, personally known target or setting, status, simulation time and source event. A completed drink is the actor's experience; it does not tell bystanders about the actor's thirst. Do not create an experience for every travel segment by default.

For existing room-visit requests/responses, include only the participants for whom request delivery or response is actually modeled and observed by the relevant owner. An attempted request is not a delivered message. Silence is not a response or proof of vacancy. Do not invent conversation content or witnesses.

The guest's explicit `allow`, `refuse`, or `ignore` selection is their own recorded response; `ignore` is not consent. A response that remains unanswered when its deadline passes creates no guest response evidence. The housekeeper receives only the aggregate fact that permission was not granted, with no disclosure of which occupant answered. An all-occupants-allowed result is recorded only from the existing event that explicitly establishes it.

The slice should reuse the existing owner/time Evidence and understanding interface. Define bounded retrieval and inspect its serialized packet cost against the active provider context budget. ADR-0026 requires exact frozen packets and forbids silent truncation, summarization or repacking. If useful history cannot fit, surface that as a contract/admission design problem for a later decision; do not quietly discard history or alter frozen requests.

## Atomicity, ordering and privacy

Commit the source outcome/event, its owner evidence, idempotency identity and any resulting wake reason atomically with the owning run boundary, or freeze complete immutable event-time inputs and use an idempotent recoverable materialization before any affected decision freezes. Never reconstruct past observers later from mutable current locations. Keep provider network calls outside database transactions and preserve run revision/ownership fencing.

Before adding bystander evidence or danger reactions, separately decide stable same-time phases for movement, persistent door state, cue emission/exposure, state effects, observations and frozen decisions. Define simultaneous arrival and door-change semantics rather than inheriting SimPy callback insertion order. This ordering decision is not required to record an actor's own completed activity.

Use stable event/cue/owner identity with database-enforced idempotency. Specify how multiple modalities fuse and how staggered cues are represented. Canonicalize numeric and serialized inputs before hashing or comparing; a raw MySQL JSON round trip is not a canonical fingerprint. Record only event-time inputs needed for replay, not every person's position for every event. Passive observations must not wake everyone.

For the implemented Evidence ledger, ADR-0027 specifies event-scoped identity on `(event, owner, subject_kind, subject_code, predicate)`. Its nullable event deliberately leaves source-less generated history outside that uniqueness rule; transactional service checks still enforce run scope.

## Validation and open questions

The JIT plan should provide genuine negative tests for owner privacy, not observed/undelivered facts, future evidence, failure versus interruption, and duplicate retry behavior. Prove evidence and event rollback on a failed boundary; restart during timed work and a partially answered decision batch; race boundary ownership; reuse persisted answers and recorded evidence during replay without calling an external model. Compare source events, evidence, frozen packets, choices, causal links, schedules and deterministic state at a clearly bounded scope.

Evaluate multiple seeded 100-person windows, later hours and overnight where practical. Separate scripted engine behavior from local and hosted provider behavior. Measure per-boundary work, evidence counts/bytes, retrieval time, packet size, wake reasons, persistence writes and memory. Inspect people and causes; do not optimize for forced diversity.

Keep full bystander perception, calibrated sight/sound, spatial geometry and persistent door state in Stage 8d unless a specific calm-hotel gate is demonstrably blocked. Keep infection encounters in Stage 9. SLM context selection/compression and relationship inference remain future experiments pending useful real histories, evaluation labels and packet-budget evidence. Same-time observer semantics, attention policy, evidence retention, canonical serialization and precise participant mappings remain open until their JIT stage.
