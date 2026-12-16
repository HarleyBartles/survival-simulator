# Stage 7 slice: Bounded person-history reads

**Goal:** Let the operator inspect older decisions, activities and actor-linked world events through bounded reads, while keeping current knowledge and observed facts distinct and preserving existing API consumers.

**Base:** `main@7b70077e` (includes PR #129 and Stage 2 PR #130's offer-expiry JIT clarification; no runtime change in PR #130).

**Current worktree:** `Z:\_agent-worktrees\survival-simulator\codex\stage7-bounded-person-history`  
**Branch:** `codex/stage7-bounded-person-history`

## Why this slice

`serialize_person` currently serializes every decision, activity and run event whose actor list contains the selected person. It returns up to 30 owner evidence records, while current-understanding claims are a separate projection. The person panel renders only recent decisions, activities, staff-offer/pressure-deferral events and evidence, but still downloads the unbounded history arrays. Stage 7 calls for bounded person-history reads after the bounded run-event endpoint in PR #129.

This slice is an inspection contract, not a state-reconstruction feature. A decision packet is not exposed. An activity row reports its persisted record/status and does not prove the person observed another event. An actor-linked `WorldEvent` is not automatically a personal observation or belief. Owner evidence and current-understanding projections remain separate and retain their existing semantics.

## Invariants and references

- Read `docs/v2/simulation-invariants.md`, Stage 7 of `.agents/roadmaps/version-two/roadmap.md`, the person-history and recording rows in `.agents/roadmaps/version-two/feature-map.md`, ADR-0003, ADR-0012, ADR-0019, ADR-0020 and ADR-0027.
- Preserve run/person ownership. Every query is constrained by both the selected run and person; a cursor is never authorization to inspect another owner.
- Preserve the existing default `person-detail` response for callers that do not request bounded history.
- Use persisted decisions, activities and actor-linked events only. Do not infer that a person noticed, understood or believed a world event from its actor list.
- Keep owner evidence and current-understanding out of the actor-event stream. Do not include decision packets, provider prompts, other owners' evidence, or unrelated run events.
- Cap rows returned and materialized with `limit + 1`, stable keyset ordering and exclusive cursors. Do not fetch all matching rows and truncate in Python or use an unbounded count query to detect older rows. A SQL limit does not bound rows examined: actor membership is stored in JSON and existing decision indexes may not match these filters. Do not claim database work is bounded or performance improved without measured query-plan and workload evidence; add no index in this correctness/UI slice.
- No simulation mechanics, state, schema, provider, run, or replay changes. Do not claim historical world-state reconstruction or complete event sourcing.

## Proposed API and UI behavior

Add an explicit bounded mode to person detail (for example `?history=bounded`) that returns the same current person fields and the latest 50 records for `decision_history`, `activities` and actor-linked `events`, plus per-stream `has_older` metadata. The default request remains byte/shape-compatible with current behavior. The bounded response keeps existing decision/activity projections and ordering. Its event projection contains only sequence, time, kind and causal identifiers, plus typed display flags already used by the person panel; it omits `payload` entirely.

Add a read-only endpoint under the run/person route for one of three named streams: decisions, activities, or actor-linked events. Pages default to 50 and accept 1-100 rows. Use exclusive keyset cursors matching persisted ordering: decision primary key; activity `(created_sequence, primary key)`; event sequence. The response includes the selected page, `has_older`, the next exclusive cursor and the requested limit. Fetch at most `limit + 1` matching rows in SQL and return selected rows in ascending order. This bounds returned/materialized rows, not necessarily rows examined by MySQL; JSON actor filtering and the decision join may scan substantial history until evidence justifies an index change. Invalid stream, limit or cursor returns the existing API error shape; missing run/person returns 404.

The person panel will use bounded mode and offer a separate “Load older” action for each stream that has older rows. It appends older rows without duplicates, scopes requests to the selected run/person, and ignores stale responses after selection changes. Label actor-linked rows as recorded events involving the person; do not title them as observed events. Show only event kind, time, causal identifiers and typed display flags: no raw or allowlisted event payload is returned in this slice. Adapt the existing staff-offer/pressure-deferral cards to this payload-free projection. Keep the existing Play/Pause controls unrelated.

Do not page `known_evidence` or `known_understanding` in this slice: evidence is already bounded to the newest 30 records, and understanding is a current source-linked projection rather than an event-history list. Record any observed payload amplification or query cost that justifies a later knowledge-projection slice; do not assert those collections are universally small.

## Source scope and coordination

Likely files:

- `world/services.py`: add bounded history projection without changing the default response; preserve deterministic ordering and existing privacy projections.
- `world/views.py` or a focused `world/person_history_views.py`: parse the opt-in mode and add the run/person/stream endpoint.
- `config/urls.py`: add one route.
- `world/test_person_history_api.py` (or existing API test module): contract, owner isolation, bounded SQL and cursor tests.
- `frontend/src/App.jsx`: request bounded mode, append pages per stream and reset on run/person change.
- This JIT only. Roadmap/feature-map changes are a separately coordinated docs slice after delivery evidence.

Stage 1 has active schedule work in `world/services.py`, `world/engine.py` and model/bootstrap paths. Before editing shared source, confirm the exact live ownership and agree on ordering with that session. Keep changes to `serialize_person` limited to the history projection seam; do not rebase or edit another session's worktree. Stage 2 offer-expiry source implementation is waiting on Stage 1 integration; preserve its contract. Stage 3 consumes the existing run-detail API and does not call person-detail; leave run-detail unchanged.

## Acceptance and verification

- Default person detail retains its existing payload and unbounded collection semantics for legacy callers.
- Bounded mode returns at most the documented preview per stream, in the same ascending order as current detail, and exposes truthful older-page metadata.
- Each stream endpoint is run/person scoped, returns no duplicates across exclusive keyset pages, maintains deterministic ordering, and never returns more than `limit` rows.
- SQL evidence proves each result query requests at most `limit + 1` rows and older detection issues no `COUNT(*)`; it does not claim that the database examines at most that many rows. A read-only `EXPLAIN` at representative fixture volume records the current access path and its limitation; any index/performance proposal is a later evidence-gated slice. A test with interleaved foreign-run events and another person's records fails if the owner/run predicate is removed.
- Response tests prove no decision packet/provider prompt, no foreign owner evidence, and no event payload fields (including `people_ahead`, `recipient_id`, or arbitrary multi-actor data) are exposed by bounded mode/pages. An actor-linked event is never serialized as personal knowledge.
- Frontend tests or focused component validation prove explicit bounded requests, append-without-duplicates, run/person reset and stale-response rejection; the rendered wording distinguishes actor-linked recorded events from personal observations.
- No generated database rows remain after focused API tests. No simulation run, external provider, inference endpoint, shared DB or other session resource is used.
- Run the focused API suite against this worktree's verified isolated database, frontend lint/build, and `git diff --check`. Do not run the repository full gate locally; the pre-commit hook owns it.
- Obtain a fresh independent exact-head review and required CI before merge. Do not edit the shared roadmap/feature-map until the Stage 1 roadmap owner confirms the docs merge order.

## JIT sequence and gates

1. Independently review this plan against current `main`, current serializer/API consumers, the active Stage 1 diff and privacy/history ADRs. Resolve findings before source edits.
2. Get a direct source-ownership acknowledgement from Stage 1. If the exact `serialize_person` seam overlaps live work, defer only the overlapping edit until that owner supplies a safe integration point; do not start a competing patch.
3. Add failing API tests for per-stream owner/run filtering, exclusive pagination, SQL limit and response privacy. Demonstrate each negative test fails for the intended mutation, then restore and implement.
4. Implement the opt-in bounded serializer, endpoint and person-panel paging only. Keep default person-detail, run-detail, simulation time and engine behavior unchanged.
5. Review the exact diff, validate focused tests and frontend, and verify the worktree's own DB/process identity before use. Keep the generated Compose project available only while this slice needs it; remove only through the repository worktree command after tests and process checks.
6. Request fresh exact-head independent review, publish a focused PR to `main`, and merge only after a green review and required checks. Coordinate any roadmap/feature-map status update as a separate follow-up if another session owns those files.
7. After merge, refresh main and write the next Stage 7 JIT from measured evidence. Do not expand this slice into historical state playback, decision-loop alerts, event sourcing, snapshots/deltas, workers, or performance architecture.

## Known limitations

- This bounds records returned and materialized per request for three persisted streams; it does not make the default legacy detail endpoint bounded or guarantee a bounded database scan.
- Existing `known_evidence` and `known_understanding` projections are outside this slice. Their semantics and size need separate evidence before changing them.
- Actor membership is not proof of exposure, attention, observation or belief.
- There is no claim of measured performance improvement until representative response/query measurements exist.
