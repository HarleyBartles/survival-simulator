# Stage 7 slice: visible repeated-input signal

**Goal:** Make the existing exact repeated-packet diagnostic visible in the selected run, while keeping it a presentation signal only. Do not pause, suppress, remove, or alter any person decision.

**Base:** `origin/main@4315f5277370ad245db18e388117c61e42492415` (includes Stage 7 bounded event/person-history, fallback diagnostics, constructed-only offline decision-loop study and read-only recorded-event playback PR #148; Stage 2 offer-expiry closeout PR #147, reception-accessibility plan PR #150 and proposed staff-room release ADR/JIT PR #152; Stage 3 route-baseline JIT/review closeouts #144/#151 and route-baseline evidence PR #154).

**Roadmap:** Stage 7 in [the v2 roadmap](../../roadmaps/version-two/roadmap.md). Related signal semantics are in [decision-loop observability](../../research/version-two/decision-loop-observability.md); preserve the [simulation invariants](../../../docs/v2/simulation-invariants.md), especially frozen-decision and causal-history requirements.

## Current source evidence

- `world.services._decision_packet_fingerprint` canonicalizes the packet while removing only the generated top-level `request_id` before hashing.
- During `freeze_decisions`, the engine compares each newly frozen candidate with that person's latest applied decision at the same simulation time. An exact packet match emits a backend logger warning. This identifies repeated provider-visible presentation only; it does not inspect mechanical effects, pause a run, or suppress the next request.
- `serialize_run` already loads the latest boundary and exposes all of its current `pending_decisions`, including their frozen packets and status. It currently has no operator-visible repeat signal. The run detail response can add an optional field without changing decision packets, stored events, or the simulation engine.
- `Boundary` has per-run sequence, simulation time and status. `DecisionRequest` has owner, boundary, packet, answer and status. A read-only signal can compare latest-boundary decisions only with the latest prior applied decision for the same owner and same logical time.
- The main simulation UI uses `run.pending_decisions` for status and resolve controls; the repeated-input signal must not remove or disable those options. Stage 7 playback is already a separate loaded-event control and is not part of this change.
- Stage 1 confirmed no planned `App.jsx`, frontend or provider-diagnostics edits. Stage 2 has begun its ADR-0044 release implementation on an isolated branch, currently scoped to `world/codex.py`, `world/rules.py`, `world/decision.py` and decision/rules tests; its owner confirms there is no `serialize_run` or frontend overlap and will refresh before service integration. The planned release implementation avoids `serialize_run`, `App.jsx` and `index.css`; Stage 2 is waiting for this Stage 7 source PR to merge before refreshing/reviewing its service hunk. Stage 3 PRs #144/#151 are route-baseline JIT/review closeouts; PR #154 adds route-baseline evidence and documentation only. Recheck the live coordination cards and source ownership before implementation and before any shared documentation edit.

## Intended signal contract

Add `decision_input_signals` to the run-detail response. For the latest non-applied boundary only, consider current `DecisionRequest` rows whose status is not `APPLIED`. Include one signal only when that current request's packet matches the owner's most recent `APPLIED` request at the same simulation time in a strictly earlier boundary (`previous.boundary.sequence < latest_boundary.sequence`), using `_decision_packet_fingerprint`. A partly applied latest boundary must never compare a request against another request in that same boundary.

Each signal contains only fixed typed fields needed for operator inspection: a fixed `signal_code`, run simulation time, current boundary sequence, owner code/name, current decision ID and previous applied decision ID. Do not expose an occurrence total; the signal identifies only the current/prior comparison pair and does not count all earlier matches. It must not contain the packet, option text, private evidence, prompt, raw hash/digest, provider output or a classification of progress.

UI copy must say that an identical provider-visible decision input followed an applied choice at the same logical time. State that this compares presentation only and does not establish whether the previous choice changed the world or whether the current choice is futile. Show the owner and the two decision identifiers. Use a non-urgent status presentation.

The signal is derived from persisted decisions on each run-detail read and applies only to the current latest non-applied boundary. It is not durable alert state, a history of all repeats, an automatic pause, or an acknowledgement workflow. The operator still receives the complete pending-decision set and can resolve it through existing controls. Do not infer `no_progress_supported` from this signal.

## Query and privacy limits

- Reuse the exact current packet fingerprint semantics; do not normalize away option ordering, source references, wording, contract version or other packet content.
- Fetch previous applied requests only for owners with non-applied decisions in the latest boundary, in the same run/time and strictly earlier boundary. The database query must return at most one prior applied row per current owner (for example, with a correlated latest-row subquery or a partitioned row-number window); do not materialize the complete same-time history and reduce it in Python. Verify the supported test and MySQL backends, selected prior-row cardinality, latest-prior ordering and absence of one query per person.
- Do not add a model, migration, world event, logger output, file, API route, poller or persistent diagnostic store.
- Keep the run-detail addition read-only. No decision status, answer, boundary, run status, event, activity or provider request may change because a signal is computed or rendered.
- No saved runs or session databases may be inspected or mutated. Django may create and destroy its ordinary test database for focused tests.

## Files and responsibilities

- `world/services.py`: bounded read-only signal projection adjacent to `serialize_run`; use the existing fingerprint function.
- A focused backend test module (prefer the existing API/serializer contract suite) for same-time/same-owner exact matches, changed inputs, other-owner/time/status exclusions, field redaction, pending-decision preservation and query boundedness.
- `frontend/src/App.jsx` and `frontend/src/index.css`: render the non-urgent status panel only when signals exist; preserve run controls and the full pending-decision list.
- Optional scratch artifacts only. Do not change roadmap/feature-map until implementation is merged; coordinate a Stage 7-only closeout afterward.

## Test and evidence plan

1. Add behavior tests first. The exact-match case must differ only by generated request ID; mutation of any other provider-visible field must remove the signal. Verify no signal for a different owner, different simulation time, unapplied prior decision, an applied current request, a same-boundary applied request, no-current boundary, or no prior decision. Give one owner multiple prior applied requests and prove only the latest strictly earlier one is selected.
2. Prove the tests can fail by mutating fingerprint comparison to ignore a meaningful packet field and by removing the same-time/applied-owner guards; run each targeted test and restore the mutation. Also prove the preservation test fails if signaled decisions are filtered from `pending_decisions`.
3. Test that the response signal has only its fixed public fields, contains no packet/hash/provider data, and that run/boundary/decision statuses and event counts are unchanged by serialization.
4. Exercise query count and selected-row cardinality for the signal projection with small and larger latest-boundary owner sets and multiple same-time historical decisions per owner. Confirm the SQL projection returns no more than one prior row per eligible owner, selects the latest strictly earlier applied row, and does not grow one query per owner. Record exact query count and local fixture size without setting a production performance threshold.
5. Run focused Django tests on the worktree's normal test database, frontend lint/build and `git diff --check`. Do not run simulation or full-day tests for this derived read-only signal.
6. Run a mocked browser smoke with a visibly constructed signal plus pending decision: the message is visible, all pending options remain listed, the existing resolve control remains enabled, and displaying the signal makes no POST or advance/resolve/pause/resume request. Keep the mock independent of Django and providers.
7. Obtain fresh independent exact-plan review before implementation and exact-head source review before PR. Refresh from current `origin/main` before review/PR; resolve any overlapping code or docs owner changes first.

## Acceptance

- Only a non-applied request in the latest non-applied boundary with an exact same-owner, same-time packet match against that owner's latest applied decision in a strictly earlier boundary generates the signal. The prior-row query returns at most one row per eligible owner.
- The response and UI state that it is repeated presentation, not proof of no progress, failure, or a loop.
- The signal reveals no packet, option text, private evidence, provider output, prompt or packet digest.
- Every current pending decision remains present and the existing resolve path remains enabled; no simulation state or causal record changes.
- No N+1 query pattern; query count is bounded by the projection, independent of owner count in the current boundary.
- Backend/frontend checks and exact-head independent review pass; no saved run, worktree database contents, provider or shared resource is used.
