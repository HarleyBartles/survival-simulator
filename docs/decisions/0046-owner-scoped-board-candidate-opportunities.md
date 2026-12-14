# ADR-0046: Persist owner-scoped board candidate opportunities separately from evidence

- Status: Accepted
- Date: 2026-12-14
- Supersedes: None
- Amends: None

## Context

A persisted notice and a later guest arrival at the notice-board location establish a possible opportunity for exposure. They do not establish line of sight, attention, observation, reading or understanding. Reconstructing candidate opportunities later from current state would lose the exact source events and could grant a person an unsupported knowledge claim. Candidate processing must also be safe to retry with its boundary events.

## Options considered

- Derive candidates on demand from notice and arrival history. This avoids a new table, but makes the candidate depend on later reconstruction and does not give the boundary transaction an idempotent persisted result.
- Store candidate opportunities as personal `Evidence`. This reuses the knowledge ledger but conflates possible exposure with a fact the person observed, read or learned.
- Emit another general `WorldEvent` for each candidate. This preserves a timeline record but duplicates the source events and risks making opportunity bookkeeping look like a new in-world occurrence or decision signal.
- Store a separate owner-attributed candidate row with exact notice-post and arrival event links and a database uniqueness key. This adds a migration and index, while keeping the candidate distinct from personal knowledge and preserving replay provenance.

## Decision

For the configured reception information board, capture the event-sequence watermark at the start of an advance and select the latest already-persisted guest-audience post at or below that watermark. When a guest later has a persisted arrival at reception in the same run, store one candidate row linking that post and arrival. Persist candidate rows in the same boundary transaction after the source arrival event is stored and before decision freezing.

Identify a candidate by `(run, recipient, board_id, posted_notice_event)`. Enforce that identity with a database uniqueness constraint and retain the first qualifying arrival on replay. Validate that the recipient is a guest in the run, the post and arrival belong to the run, the post is for the configured board and guest audience, the arrival is at reception, and the post sequence precedes the arrival.

A candidate row is only an opportunity record. It is not a `WorldEvent`, `Evidence`, notice-read result, attention or observation record. Do not add its content to personal history or decision packets, do not wake a person because of candidate creation, and do not infer that the guest could see or noticed the board. Later attention, observation, reading and belief mechanisms require their own source-grounded decisions.

## Consequences

- Later perception work can refer to a durable candidate tied to the exact post and arrival instead of reconstructing it from current state.
- Retry and replay preserve one candidate per guest, board and post while retaining the first qualifying arrival.
- The model, foreign keys, uniqueness constraint and owner-time index add storage and require a forward migration; source rows remain protected from deletion while candidates reference them.
- Candidate counts measure recorded opportunities only. They do not measure visibility, actual exposure, reading, comprehension or notice effects.
- Candidate rows must remain outside personal Evidence, decision-packet projection and decision-wakeup paths unless a later reviewed architecture decision defines those transitions.

## References

- [ADR-0003: Record runs for replay and intervention](0003-record-runs-for-replay-and-intervention.md)
- [ADR-0012: Record visible co-presence as person-specific event observations](0012-record-observed-co-presence-as-causal-events.md)
- [Stage 3 owner-scoped board candidate exposure JIT](../../.agents/plans/version-two/03c-owner-scoped-board-candidate-exposure.md)
- [Stage 3 knowledge design](../v2/codex-and-personal-knowledge-design.md)
