# Open-Moment Lookup Performance Fix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove the measured full primary-key scan from open-moment lookups by adding and verifying a run/status/id index.

**Architecture:** Keep the existing run-scoped lookup semantics and add a composite database index that matches its filter and ordering. Declare the index in Django model state and a migration so new and existing databases stay aligned. Do not change moment ownership, locking, ordering or lifecycle behavior.

**Tech Stack:** Django ORM, Django migrations, MySQL, pytest.

**Spec:** `.agents/plans/people-routines-history/roadmap.md`, stage 6c.10 and stage 6g query follow-ups.

**Execution Strategy:** `executing-plans` - this is a single, tightly coupled model/migration change whose correctness is validated by applying the real MySQL migration and inspecting the application query plan.

## Global Constraints

- Keep MySQL as the application database and use the repository's migration workflow.
- Preserve run ownership, open status filtering, ascending primary-key ordering and row locking.
- Do not retain profile logs, copied databases, or performance receipts in Git.
- Do not add a schema-shape-only test; verify the query plan against MySQL and run existing lifecycle/API behavior coverage.

## Review Focus

- The ORM query must use `(run_id, status, id)` as an index range/covering lookup for both the worker's locked open-moment lookup and the run-detail lookup; confirm from `EXPLAIN ANALYZE` after migration.
- The migration must preserve the existing unique `(run_id, sequence)` constraint and the open-moment result semantics; run lifecycle coverage and migration checks.

---

### Task 1: Add the query-matching Django index

**Files:**
- Modify: `backend/simulation/models.py` (`Moment.Meta`)
- Create: `backend/simulation/migrations/0007_moment_open_lookup_index.py`

**Interfaces:**
- Consumes: existing `Moment` filter `run_id`, `status`, ordered by `id` in `services._open_moment` and `api.run_detail`.
- Produces: Django index named `moment_run_status_id_idx` over `run_id`, `status`, and `id`.

- [ ] Add `models.Index(fields=['run', 'status', 'id'], name='moment_run_status_id_idx')` to `Moment.Meta.indexes`, retaining the existing unique constraint.
- [ ] Create a migration dependent on `0006_moment_commit_timing` that adds the same index.
- [ ] Run `python manage.py makemigrations --check --dry-run` and verify no model/migration drift remains.
- [ ] Run the existing focused run lifecycle tests to confirm open/commit behavior is unchanged.

### Task 2: Verify the migrated MySQL execution plan

**Files:**
- No additional files; record concise findings in this plan and roadmap only.

**Interfaces:**
- Consumes: migration `0007_moment_open_lookup_index` applied to the local application MySQL database.
- Produces: MySQL evidence for the production ORM query shape in both `_open_moment` and run detail.

- [ ] Apply migrations to the configured local MySQL database.
- [ ] Inspect `SHOW INDEX FROM simulation_moment` and confirm `moment_run_status_id_idx` has ordered columns `run_id`, `status`, `id`.
- [ ] Run `EXPLAIN ANALYZE` for the exact ORM lookup shape: `WHERE run_id = <existing run> AND status = 'open' ORDER BY id LIMIT 1`; confirm MySQL chooses the composite index and does not scan the primary-key range filtering unrelated runs.
- [ ] Exercise the locked service query and run-detail query in the existing test suite; verify both retain run-scoped behavior.
- [ ] Record query-plan summary, MySQL version, and limitations here without saving raw profile output or user data.

### Task 3: Close the bounded performance fix

- [ ] Update the roadmap row with migration/query-plan evidence and mark 6c.10 complete.
- [ ] Keep the secondary playback checkpoint and person-history query improvements under stage 6g until refreshed measurement justifies implementation.
- [ ] Obtain a fresh exact-head subagent review, address findings, publish the PR, merge only after a clean green review, and fast-forward the checkout to merged `main`.

## Acceptance

- Django model state and migration agree, and the migration applies successfully to MySQL.
- MySQL selects the composite run/status/id index for the open-moment query shape used by both service and API code.
- Existing run lifecycle tests confirm behavior and ownership semantics remain intact.
- The roadmap retains the secondary query concerns as measured follow-up risks rather than claiming they are fixed or promoting them to a production architecture decision.
