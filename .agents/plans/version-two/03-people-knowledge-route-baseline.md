# Stage 3 unforced route baseline plan

> **For agentic workers:** Use `executing-plans` only after this plan is reviewed and the source owner has authorized the exact read. Steps use checkbox syntax for tracking.

**Goal:** Determine whether ordinary unforced guest activity produces enough intermediate arrivals at the preselected `corridor-f0` node to justify a separate, controlled owner-scoped board-exposure study.

**Architecture:** Use one source-approved, settled full-target run and one read-only consistent-snapshot SQL extraction over persisted arrival events and their linked activity, person and location records. Return grouped aggregates only. Do not alter a run, generate an exposure event, call a provider or infer attention, reading, trust or action from route opportunity.

**Tech Stack:** MySQL read-only transaction; Django/MySQL persisted v2 event schema; PowerShell and Git for coordination.

**Spec:** `docs/v2/roadmap.md` Stage 3; `docs/v2/simulation-invariants.md`; `docs/v2/codex-and-personal-knowledge-design.md`; prior isolated proposal `jit27-unforced-route-baseline.md` (preserved in the personal-knowledge JIT26 worktree, not an execution source).

**Execution Strategy:** `manual` - the only operation is a narrowly scoped, owner-authorized data read whose exact source and query must be frozen after a current run receipt; there are no independent code tasks to delegate.

## Global Constraints

- Keep candidate exposure, attention, observation, belief and decision separate; a route arrival proves only route opportunity.
- Preserve the fixed candidate `corridor-f0`; do not choose a different node after seeing results.
- Use only an owner-approved, settled full interval `64800..151200` from one identified run.
- Require both database identity and exact run/source/seed/status/endpoint/settlement receipts before reading rows.
- Query only event linkage and route aggregates; do not select decision packets, choices, probabilities, evidence values, names, traits, provider output, credentials or other runs.
- Retain only aggregate output and hashes in the authorized scratch location; do not emit person IDs/codes or person-level histories.
- Do not migrate, start, stop, advance, pause, repair or clear another session's run or database.

## Review Focus

- Missing, cross-run or actor-mismatched event/activity/person/location links; the extraction must expose a nonzero integrity count and stop interpretation.
- Destination versus intermediate classification; classify by whether the linked activity target is the arrived location.
- Cross-activity unique-person overcount; use the all-activity summary row for the gate, never sum per-activity distinct counts.
- Incomplete endpoint or unsettled target boundary; report incomplete and do not run the query.
- Unauthorized or changed database/run identity; stop before selecting run rows.

---

### Task 1: Confirm a queryable source and authorization

**Files:**
- Read: shared coordination card for the current full-day run owner.
- Read: `docs/v2/roadmap.md` and the source tree at the run's recorded commit.

**Interfaces:**
- Consumes: a run-owner source receipt containing database/project identity and port (no credentials), run ID, seed, exact source SHA, status, current simulation time, settled target boundary, and covered interval.
- Produces: either a source-approved receipt for the exact route query, or a recorded incomplete/unauthorized stop. A status report alone is not query authorization.

- [ ] Verify the receipt describes a full target at simulation time `151200`, a settled boundary, and the full interval `64800..151200`.
- [ ] Obtain the run owner's explicit authorization for one read-only aggregate extraction from that exact source.
- [ ] Stop before connecting if any field is absent, the run is incomplete, the owner declines, or the source changed. Do not substitute an unfinished, synthetic or different-seed run under this plan.

**Current source check:** The coordination card read for this session reports `survival_simulator_main_proof_20261213_run6`, run ID `1`, at sim `66799` with one frozen decision and migration `world.0046_shared_party_table_allocation` pending. This does not meet the source gate and is not authorized for query. Refresh the card and source receipt before execution.

### Task 2: Freeze and independently review the exact query

**Files:**
- Create after Task 1: `.agents/plans/version-two/03-people-knowledge-route-baseline.sql`.
- Record exact SQL and output hashes in the Stage 3 session card.

**Interfaces:**
- Consumes: Task 1 source receipt and explicit read authorization.
- Produces: a frozen SQL query that selects only the fixed run, interval and candidate location, plus an independent PASS on query correctness and output grouping.

- [ ] Begin with `SELECT DATABASE()` and require an exact database-name match before issuing the extraction.
- [ ] In one read-only consistent snapshot, count arrival rows in the exact run and interval that have a missing or cross-run activity/person/location link, or whose linked person's code is absent from the event's `actors` list. Require the result to equal zero.
- [ ] For valid `person_arrived` rows at `corridor-f0`, derive person through the linked activity and location through the event. Classify an arrival as `destination` only when `location.id = activity.target_id`; otherwise classify it as `intermediate`.
- [ ] Return activity-detail aggregates grouped by role, location, activity code and position, plus all-activity summary aggregates grouped by role, location and position. Each row contains only run ID, interval, codes, position, arrival count and distinct-person count.
- [ ] Put the exact expected database predicate, run ID, interval, candidate node and actor-link validation in the SQL itself as second fences. Do not include person IDs/codes in output.
- [ ] Obtain independent review of the frozen SQL against the exact current source schema before execution. A plan review of an older SQL hash does not review a changed query.

### Task 3: Execute the authorized read once

**Files:**
- Read only: the exact database authorized in Task 1.
- Write only: aggregate results and identity/integrity receipts to the approved `Z:/_agent-scratch/survival-simulator/` study directory.

**Interfaces:**
- Consumes: Task 1 receipt/authorization and Task 2 reviewed SQL/hash.
- Produces: selected database identity, integrity count, aggregate rows, execution receipt and SHA-256 hashes.

- [ ] Recheck the exact database identity using the same connection that will run the extraction; stop if it does not match.
- [ ] Execute the frozen SQL once in the read-only consistent snapshot. Do not retry after a changed source or query without a new review.
- [ ] Retain the identity receipt, zero-or-nonzero integrity result, aggregate output and SQL/output hashes. Keep credentials out of all receipts and console output.

### Task 4: Audit the route gate and hand off the next slice

**Files:**
- Update: this plan and `Z:/_agent-scratch/survival-simulator/roadmap-coordination/sessions/stage3-people-knowledge-communication.md`.
- Update: `docs/v2/roadmap.md` and `docs/v2/feature-map.md` only when the evidence changes a disposition; preserve source and limitations.

**Interfaces:**
- Consumes: independently reviewed SQL, source receipt, identity/integrity receipts and aggregate output.
- Produces: a pass, fail or incomplete route-gate result and a bounded next-step recommendation.

- [ ] Independently verify the output schema, run/interval scope, integrity count and exact gate row against the reviewed SQL.
- [ ] Pass only if `location_position_summary` for `(guest, corridor-f0, intermediate)` reports at least two distinct guests and the full interval is covered with zero integrity errors.
- [ ] Treat counts as one-run feasibility evidence, not a population-frequency estimate. Do not sum activity-level distinct counts across groups.
- [ ] On pass, prepare a separate refreshed JIT for the owner-scoped board-exposure pilot; the route result does not establish exposure, attention, reading, belief or decision change.
- [ ] On fail or incomplete, preserve the result and stop. Reconsider layout/topology or prepare a separate run JIT; do not switch nodes or add exposure within this plan.
- [ ] Update roadmap/feature-map status only if the result warrants it, then record artifacts, limitations and resource state on the Stage 3 card.
