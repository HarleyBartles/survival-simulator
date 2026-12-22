# Retire the v2 longitudinal profiler

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task.

**Goal:** Remove the v2-only longitudinal profiling command and its coupled tests from the active v3 product surface while preserving historical Runs, study results and the Django/React shell.

**Architecture:** New Runs execute through `world.v3`. The management command `profile_longitudinal_run` creates and advances Runs through v2 services and cannot produce evidence about v3 behavior. Remove that command and its exclusive tests after confirming no current operational caller. Keep existing records and outputs untouched. Do not remove `world.services` or v2 engine modules in this slice: source tracing shows extensive remaining package test consumers and their broader replacement requires a separate capability plan.

**Tech Stack:** Django management command, Django tests, existing v3 Run API and fenced worker.

**Spec:** [V3 fresh-branch implementation brief](Z:/_agent-scratch/survival-simulator/v3-new-session-implementation-brief.md), [V3 implementation clearance map](v3-clearance-map.md), [ADR-0060](../../docs/decisions/0060-v3-durable-run-runtime-and-guest-pressure.md), and [V3 first-hotel plan](v3-first-hotel-foundation.md).

## Scope and stop conditions

- Preserve the Django/React shell, API routes, authentication, migrations, historical Run/study/event/person projections and all saved data.
- Remove only the profiler command and tests whose purpose is to exercise that command. Preserve provider, Run-command, model and historical projection tests.
- Leave existing profiler output directories and files untouched.
- Do not claim the profiler’s v2 samples validate v3. Name a v3 first-hotel cohort profiler as future work, designed around declared v3 Runs and the fenced worker.
- Stop if a current production caller, scheduled automation or documented supported user workflow depends on this command; report the exact dependency and preserve it until replaced.

## Task 1: Verify callers and data custody

- [ ] Search production source, scripts, workflow files, docs and frontend for the command and its CLI options.
- [ ] Inspect `world/test_profile_longitudinal_run.py` and classify tests that prove command behavior versus shared/historical contracts.
- [ ] Confirm any output paths are external scratch and are not included in the deletion scope.
- [ ] Trace historical study, Run, event and person reads independently from the profiler.
- **Exit:** No current production or operational caller; the removal set contains only command implementation and exclusive command tests.

## Task 2: Remove the obsolete profiling surface

- [ ] Delete `world/management/commands/profile_longitudinal_run.py` and its exclusive test module.
- [ ] Remove current documentation that presents the profiler as v3 tooling. Preserve historical plans and study evidence as provenance, clearly marked as v2 where current wording would otherwise mislead.
- [ ] Update the v3 clearance map to mark profiler removal and retain the old v2 execution modules as a separate unresolved boundary.
- [ ] Record a v3 first-hotel cohort/performance runner follow-on with provider destination, seed, workload, and owner-fenced execution evidence requirements.
- **Exit:** No shipped command can create/advance a v2 Run for profiling, and historical evidence remains available.

## Task 3: Verify preserved behavior and exact head

- [ ] Prove the profiler test module previously exercised command-only v2 paths and its removal cannot hide a current v3/historical contract.
- [ ] Run focused v3 worker, provider-ledger, historical projection and study read tests on MySQL.
- [ ] Run Django checks, migration-state check, applicable frontend/API schema validation and repository CI on the exact branch head.
- [ ] Review the diff against ADR-0060 and this plan; do not merge to `main` as part of this slice.
- **Exit:** v3 execution and historical reads remain green, command references are accurate, exact-head CI passes.

## Validation commands

- Caller search: `rg -n "profile_longitudinal_run|profile-longitudinal-run" .`
- V3 tests: `python tools/run.py worktree-python -- manage.py test world.v3 --keepdb`
- Historical reads: `python tools/run.py worktree-python -- manage.py test world.runs.tests world.history.tests world.scenarios.tests --keepdb`
- Schema: `python tools/run.py worktree-python -- manage.py check` and `python tools/run.py worktree-python -- manage.py makemigrations --check --dry-run`
