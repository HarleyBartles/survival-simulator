# Scoped Django Test Schema Refresh Implementation Plan

> **For agentic workers:** Use the executing-plans skill to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Safely refresh only stale retained parallel MySQL test clones from the migrated Django test base, without touching the application database or unrelated schemas.

**Architecture:** Add a read-only `--check` and explicit `--apply` maintenance command that derives test base and numeric clone names from Django's active database backend. Protect both the command and every standard Django test run with the same MySQL advisory lock; validate the local managed environment, exact clone identities, and active connections before applying Django migrations to the test base and refreshing stale clones through Django's clone lifecycle. If the test base itself cannot migrate forward, an additional explicit `--recreate-base --apply` path may recreate only that exact test schema through Django's own test database API.

**Tech Stack:** Python 3.12, Django 6.1.4, MySQL 8.4, Django `DiscoverRunner`, pytest for tooling tests.

**Execution Strategy:** `executing-plans` - the command, runner lock, unit coverage, and operational guidance are tightly coupled and need one integrated review.

**Spec:** `D:/survival-simulator-data/working/v3-sidechat-working-queue.md`, checkpoint 1, "Scoped Django test-schema refresh" (working notes; confirm all behavior against current source and installed Django).

## Global Constraints

- Preserve the application schema and its Runs, all unrelated and sibling schemas, active services, Compose projects, volumes, and grants.
- Derive every candidate name from the active Django connection and MySQL backend; do not accept arbitrary schema names.
- Reject an application/test-name collision, non-local or mismatched connection identity, invalid identifier, active test-schema connections, or unavailable advisory lock.
- Preview missing base migrations and stale clone migrations without writes; during apply, migrate only the exact test base before refreshing stale clones.
- Recreate a stale test base only when the caller explicitly selects `--recreate-base --apply`; never fall back to dropping it silently after a migration error.
- Refresh only existing stale clones among the explicit numeric `--parallel` range; absent and current clones are untouched.
- Do not use wildcard SQL, broad database privileges, or permanent test receipts.

## Review Focus

- Explicit `TEST.NAME` equals the application DB or produces a clone collision: test the fail-closed behavior before any clone operation.
- A concurrent normal `manage.py test` starts during refresh: both paths must contend on the same server-scoped advisory lock.
- The base test schema lacks current migrations: `--check` must be read-only, while `--apply` must migrate only the exact test base before clone work.
- Forward migration of the test base fails: `--apply` must stop without dropping it; `--recreate-base --apply` is the explicit recovery choice.
- A refresh is interrupted after dropping a clone: a later invocation must identify and safely rebuild that exact stale clone from the verified base.
- Other names share a textual prefix: only Django-derived exact clone names may be inspected or passed to clone lifecycle APIs.

---

### Task 1: Add guarded test-schema inventory and recovery

**Files:**
- Create: `tools/test_schema_refresh.py`
- Create: `tools/refresh_test_schemas.py`
- Create: `tools/test_test_schema_refresh.py`
- Modify: `tools/worktree_environment.py`
- Modify: `tools/test_worktree_environment.py`
- Modify: `config/settings.py`

**Interfaces:**
- `inspect_target(connection, parallel: int) -> RefreshPlan` derives the exact base and clone schemas, confirms local managed identity and current base migrations, and returns existing stale clone names with reasons.
- `schema_operation_lock(connection)` obtains and releases one MySQL advisory lock on a dedicated copied connection, so Django may close and retarget its normal connection during setup without dropping the lock.
- `LockedDiscoverRunner.run_tests(...)` holds that same lock around setup, tests, and teardown.
- `python tools/refresh_test_schemas.py --check --parallel N` previews exact server identity, base and candidates without schema writes; `--apply` refreshes existing stale clones only.

- [x] Add failure-first tests for an app/test name collision, clone-name derivation, no mutation in check mode, busy lock, active test-schema connection, migration-before-clone order, explicit-only base recreation, and idempotent apply selection.
- [x] Run the focused tooling tests and verify the new contract tests fail for their intended reasons; the application/test collision test was deliberately mutated and failed because the required refusal disappeared.
- [x] Implement exact name and local environment validation, migration comparison, primary Compose container identity, process-list guard, advisory lock, test-base migration/recreation, Django clone refresh, and post-refresh verification.
- [x] Configure the repository's normal Django test runner to hold the shared lock for every standard test invocation, including parallel runs with and without `--keepdb`.
- [x] Run focused tooling tests and prove the preview/apply refusal cases stay green.

### Task 2: Verify real MySQL recovery and route the procedure

**Files:**
- Modify: `.agents/skills/local-simulation-operations/SKILL.md`
- Modify: `.agents/runbooks/local-simulation-schema-and-runs.md`
- Modify: `.agents/plans/v3-sleep-nap.md`
- Modify: `.agents/plans/v3-retire-v2-longitudinal-profiler.md`
- Modify: this plan

- [x] Verify current main checkout, managed Compose/database identity, exact test schema names, migration state, and absence of other test runners before apply.
- [x] Use the retained disposable parallel clones to reproduce stale migration state, verify `--check` is read-only, apply the scoped refresh, and verify the clones match the migrated base while application and unrelated schema sentinels remain unchanged.
- [x] Verify a concurrent standard Django runner blocks refresh through the advisory lock, and verify unsupported or ambiguous identity refuses before schema writes.
- [x] Run the full Django suite with the repository's supported parallel configuration using both the explicit repeated-run `--keepdb` path and the default clean create-and-teardown path; both passed, and the clean path removed its test schemas afterward.
- [x] Route the named check/apply recovery, lock behavior, no-`--keepdb` default, explicit retention tradeoff, and fail-closed stop conditions through the operations skill and runbook; remove routine `--keepdb` from the two still-routed plan validation command sets.
- [x] Update this plan's implementation and verification checkboxes with work completed in this PR; final review, hosted checks, and merge remain PR gates.
