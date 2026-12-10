# Plan 02c.1: Time-aware, typed personal evidence

> **For agentic workers:** Use the `executing-plans` skill and implement this plan inline. This plan is committed before implementation. Refresh it if merged code changes the listed interfaces.

**Goal:** Ensure every Jev packet and person-detail view contains only owner-scoped evidence learned by that person's current simulation boundary, with typed provenance and explicit evidence terminology.

**Architecture:** Reuse Pydantic and Django/MySQL already in the application. Put shared evidence-kind and subject-kind identifiers in one domain module, validate the evidence envelope at packet boundaries, and query by owner plus logical `learned_at` time using an index. Keep source event, source label, learned time and effective time; do not infer a current belief or rewrite historical packets in this slice.

**Tech Stack:** Python, Django, MySQL, Pydantic, React. No new package.

**Spec:** [Codex and personal knowledge design](../../docs/v2/codex-and-personal-knowledge-design.md), [simulation invariants](../../docs/v2/simulation-invariants.md), and [ADR-0019](../../docs/decisions/0019-time-bounded-person-evidence.md).

**Execution Strategy:** `executing-plans` inline. The tasks are sequential because the same evidence contract feeds persistence, the frozen decision packet, person detail and UI.

## Current evidence and boundaries

- PR #46 merged at `f4c5c76`. `Evidence` already stores owner, subject kind/code, predicate, JSON value, evidence kind, source, `learned_at`, `effective_at` and a source-event FK.
- `project_knowledge` filters by owner but not simulation time. `_knowledge` fetches the latest 30 rows without an as-of filter. The packet and person API call those rows `known_facts`.
- Bootstrap history includes negative simulation times. `learned_at` may therefore be negative and must not be treated as a nonnegative database timestamp.
- `learned_at <= boundary_time` determines whether the person could know an item. Preserve `effective_at` verbatim; it can differ from the learn time and is not the packet visibility cutoff.
- Keep the current 30-item bound and deterministic ordering. Make no claim that these 30 items form a complete belief projection.
- Do not resolve disagreement, infer identity, expire claims, change bootstrap evidence generation, add an RDF/graph package, or alter simulation scheduling in this slice. Those remain 2c.2/2c.3 work.

## Acceptance

- A packet at time `T` excludes evidence with `learned_at > T` and includes evidence with `learned_at == T`; older negative bootstrap times remain valid.
- Evidence is isolated by owner and run. Its source, kind, subject, predicate, effective time and available source-event sequence survive typed serialization.
- Packet and person-detail data use `known_evidence`, not `known_facts`, and the React detail view labels the data as evidence. Historical decision packets remain frozen as stored.
- The codex names evidence kind, learned time, effective time and source attribution in plain terms.
- The database query retains the 30-item bound and stable order and uses an index suitable for `(run, owner, learned_at, id)` filtering/ordering.
- A multi-person decision packet retrieves evidence for all candidate owners in one database query; a test query-count assertion rejects the prior per-person lookup pattern.
- Pydantic and Django persistence use the same canonical evidence-kind and subject-kind identifiers. Unknown values fail clearly.
- `CONTRACT_VERSION` advances once to 5. No compatibility path for packet version 4 is added; disposable local runs may be cleared.
- No choice, movement, activity duration/effect, bootstrap distribution or SimPy event ordering changes.

## Research

W3C PROV-O's entity/activity/agent and derivation concepts fit the existing Evidence/WorldEvent/Person links without requiring RDF. Temporal modeling distinguishes when a claim applies from when it is learned; in this simulation both are logical time, and `learned_at` is not database transaction time. Keep the model deliberately short of full bitemporality. References: [W3C PROV-O](https://www.w3.org/TR/prov-o/), [PROV Primer](https://www.w3.org/TR/prov-primer/), and [Martin Fowler, Bitemporal History](https://martinfowler.com/articles/bitemporal-history.html).

Django 6.1 supports filtering supported window expressions, and its built-in MySQL backend supports them; MySQL 8.4 documents `ROW_NUMBER()` and composite-index left-prefix lookup. Use a bounded per-owner row number in one query for a decision batch, and a simple indexed `LIMIT 30` query for one-person detail. This avoids an N+1 evidence lookup without loading unbounded histories. References: [Django 6.1 window expressions](https://docs.djangoproject.com/en/6.1/ref/models/expressions/#window-functions), [MySQL 8.4 ROW_NUMBER](https://dev.mysql.com/doc/refman/8.4/en/window-function-descriptions.html), [MySQL multiple-column indexes](https://dev.mysql.com/doc/refman/8.4/en/multiple-column-indexes.html).

## Task 1: Project evidence as of a simulation boundary

**Files:** `world/test_rules.py`, `world/test_decision.py`, `world/test_api.py`.

- [x] Add a `project_knowledge` test with an owner-matching row learned before, at and after the boundary. Assert only before/at are returned; retain a negative bootstrap time and a differing `effective_at`.
- [x] Keep an explicit different-owner row and prove it never enters the projection, even when its source/effective time is more recent.
- [x] Run the focused test before implementation and observe the missing as-of filter fail. The exact-boundary case also failed when the cutoff was deliberately changed from `<=` to `<`; behavior was restored and the test passed.

## Task 2: Define one validated evidence envelope

**Files:** Add `world/knowledge.py`; modify `world/codex.py`, `world/models.py`, `world/scenario.py`, `world/test_rules.py`.

- [x] Define canonical `EvidenceKind` and `EvidenceSubjectKind` identifiers plus strict Pydantic models for owner-scoped persisted evidence and owner-filtered packet evidence. Preserve JSON `value` as typed payload data because bootstrap event payloads vary by event.
- [x] Generate Django `Evidence.kind` and `subject_kind` choices from the same identifiers; remove duplicated category lists without altering existing persisted identifiers.
- [x] Include source event sequence when present; do not leak owner IDs in the person-scoped Jev projection.
- [x] Keep simulation times as signed strict integers so seeded prehistory before Day 1 remains representable.
- [x] Add canonical packet terms for the evidence envelope and the distinction between when learned and what time the claim describes.
- [x] Prove the provider wire state contains `known_evidence` with kind, source and effective time and no misleading `known_facts` alias.

## Task 3: Apply the time boundary in database, packet, API and UI projections

**Files:** Modify `world/rules.py`, `world/services.py`, `world/codex.py`, `world/views.py`, `world/test_rules.py`, `world/test_decision.py`, `world/test_api.py`, `frontend/src/App.jsx`.

- [x] Require `as_of` in `project_knowledge`; validate evidence records, enforce owner isolation and `learned_at <= as_of`, then sort stably and retain the 30-row limit.
- [x] Query by run and owner, filter `learned_at__lte=as_of`, retrieve at most 30 rows, and select the source event for its stable sequence. Preserve effective time independently.
- [x] For a decision batch, retrieve each candidate owner's latest 30 rows in one query using `ROW_NUMBER()` partitioned by owner; keep person detail on the indexed single-owner query. Verify owner partitions and assert the multi-person read uses one query. A deliberate per-person lookup mutation failed the query-count assertion (2 queries observed for 2 people), then the batch implementation was restored.
- [x] Add a person-detail API case with a future-learned row and a boundary-time row; assert the future row is absent.
- [x] Add the composite evidence index `(run, owner, learned_at, id)` through a Django migration and inspect `sqlmigrate` output. Do not add indexes for unproven future predicates.
- [x] Rename `DecisionPacket.known_facts` to typed `known_evidence`, serialize it as JSON in the frozen request, and use the same projection in person detail.
- [x] Update the person panel wording/rendering so it calls these sourced records evidence and shows both learned and effective times clearly.
- [x] Bump packet contract version from 4 to 5 in the one source constant; reject version 4. Do not add data compatibility or rewrite historical frozen requests.

## Task 4: Close documentation and verify

**Files:** Update the ADR index if needed, this plan, `docs/v2/codex-and-personal-knowledge-design.md`, `docs/v2/feature-map.md`, and `docs/v2/roadmap.md`.

- [x] Mark stage 2c.1 complete in this PR after its tests pass; keep correction, stale/conflict projection and identity beliefs in their later roadmap slices.
- [x] Update the feature map from implementation, noting that stored/frozen evidence is time-aware while derived current understanding is still future work.
- [x] Run focused knowledge, provider packet and person API tests, then backend `manage.py test world --keepdb`, frontend lint and production build.
- [x] Run `git diff --check`; confirm no generated DB, output, cache or environment files are staged.
- [x] Commit the implementation/docs, publish PR #47 into `codex/version-2-simpy`, obtain a fresh independent Luna review of the exact final head, merge with no configured checks after its review was green, and fast-forward v2 to `89b6b1f`.
