# JIT: Measure Django test parallelism in hosted CI

**Base:** `main@db56ca6375b33d15797e48ec336b65de539195f8` (PR #246 merge). Refresh this plan to current `origin/main` before implementation/review if main advances.

## Goal

Add an opt-in, reproducible hosted benchmark for the full Django suite at serial, two-worker and four-worker settings. Measure on the same exact source revision, runner label/image class (`ubuntu-26.04`) and MySQL service version (`mysql:8.4`). Repeat the parallel setting that appears faster once. Preserve the normal Django test database create/clone/destroy lifecycle. Report measured timings and worker database setup/count. The benchmark is evidence for a later gate decision; it does not change the required PR test gate from serial.

## Baseline and scope

- First green serial hosted baseline: PR #246 head `7928cc7e0540d26a4de7c0008d1256b73987e213`; 695 tests, test command duration 402.437 seconds, database setup 12.765 seconds, Django job 7m54s, Ubuntu 26.04 and MySQL 8.4.
- Current main at plan start is `db56ca6375b33d15797e48ec336b65de539195f8`; it includes PR #246's required CI workflow and PR #245 is being checked against this main. Re-read both exact changes before editing the workflow.
- Keep the normal required `Django tests` job serial and unchanged in behavior. Add only a manually dispatched opt-in benchmark path, isolated from pull-request and merge-group gates.
- Use the same full `manage.py test` suite and standard Django runner for each measurement. Serial means omitting `--parallel`; parallel arms pass `--parallel 2` and `--parallel 4`. Do not use `--keepdb`, a custom test database lifecycle, test skipping, or altered test selection.
- All three arms in the first measurement use the same workflow commit SHA and hosted runner label, with identical Python/dependency setup, MySQL 8.4 service, environment, and test command apart from `--parallel`. The repeat uses the same source SHA and runner/service configuration.

## Measurement design

- Provide an explicit `workflow_dispatch` benchmark path. The first invocation runs serial, 2-worker and 4-worker arms. A second invocation selects one worker setting to repeat after the first run identifies the apparent faster parallel mode. Preserve the required PR/merge-group jobs and their triggers/conditions.
- Each arm runs in a clean hosted job with the same explicit runner class and a fresh MySQL 8.4 service. Let Django create, clone and destroy its own test schemas with the ordinary runner.
- Preserve full command output and a structured summary per arm. Record exact source SHA, OS image/version, MySQL version, Python version, test count, exit status, total test-command wall time, test DB setup wall time, base test DB creation count, clone count and total observed test DB count. Count actual Django create/clone lifecycle messages; do not infer worker count from the requested flag. Measure setup from the first database creation/clone announcement to the first post-setup check/test-run marker, document the exact markers, and report unavailable rather than fabricate a number if the log does not expose a reliable boundary.
- Use the same timing flags across arms (including current CI `--timing --durations=20`). Upload raw logs and machine-readable summaries even when an arm fails. A failure is recorded as a failed comparison, not a speed result.
- Compare full test-command time and separately report setup time. State run-to-run variability and test count. Repeat the fastest parallel arm once under the same source/runner/service configuration. Do not claim a general speedup from one result; report the measured sample and limits.

## Acceptance

1. Normal PR and merge-group events still run the required serial Django job; an unrequested workflow-dispatch does not affect required checks.
2. A first manual benchmark dispatch produces exactly three full-suite arms, all reporting the same source SHA, Ubuntu 26.04 runner image class, MySQL 8.4, test count, and setup/timing fields. The serial command omits `--parallel`; parallel commands use exactly 2 and 4.
3. Django creates and destroys the base test DB and the actual parallel clones through its standard lifecycle; the report's DB count agrees with observed create/clone output. No app DB, `--keepdb`, shared DB, or live simulation run is used.
4. Raw output and structured summaries are downloadable for successful and failed arms. Missing timing markers produce an explicit unknown setup duration.
5. Repeating the apparent faster parallel setting uses the same exact commit and runner/service class and produces a fourth report row/run. If any parallel-only failure occurs, rerun that failing mode serially for diagnosis before treating it as a benchmark result.
6. Keep the required serial gate unchanged in this slice. Any proposal to change the required gate needs repeated evidence and a separately reviewed decision/change.

## Validation and review

- Unit-test the benchmark summary/DB-lifecycle log parsing with representative serial and parallel output, including missing markers and failed commands; prove the clone-count assertion detects a changed/missing clone event rather than only reflecting the requested worker input.
- Validate workflow syntax and dispatch conditions. Run only focused harness tests locally; full Django benchmark execution is hosted so runner class and database service match the target.
- Dispatch the benchmark on the frozen implementation commit. Preserve links to all four hosted job runs and artifact summaries; if an arm fails, diagnose it serially and repeat the corrected measurement.
- Obtain a fresh independent GPT-6 Luna/medium exact-head review. Fix and re-review any findings. Keep the PR draft until the manager sequences integration.

## Boundaries

- No changes to required test selection or gate mode unless separately justified and reviewed.
- No production simulation behavior, database migrations, live Run, provider/model use, or other session resources.
- Keep baseline and benchmark observations separate; a benchmark does not assert capacity, functional correctness beyond the suite, or future runner performance.
