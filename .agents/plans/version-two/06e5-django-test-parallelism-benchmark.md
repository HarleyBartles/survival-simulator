# JIT: Measure Django test parallelism in hosted CI

**Base:** `main@bbbea4dec1d023be29ec9d732e43da875d91867e` (PR #245 merge, after PR #246).

## Goal

Add an opt-in, reproducible hosted benchmark for the full Django suite at serial, two-worker and four-worker settings. Measure on the same exact PR-head source revision, runner label/image class (`ubuntu-26.04`) and MySQL service version (`mysql:8.4`). Repeat the parallel setting that appears faster once. Preserve the normal Django test database create/clone/destroy lifecycle. Report measured timings and worker database setup/count. The benchmark is evidence for a later gate decision; it does not change the required PR test gate from serial.

## Baseline and scope

- First green serial hosted baseline: PR #246 head `7928cc7e0540d26a4de7c0008d1256b73987e213`; 695 tests, test command duration 402.437 seconds, database setup 12.765 seconds, Django job 7m54s, Ubuntu 26.04 and MySQL 8.4.
- Current main includes PR #246's required CI workflow and PR #245's worktree-only credential forwarding. PR #245 changed no workflow path; its integration is recorded here so the benchmark branch stays on the exact latest main.
- Keep the normal required `Django tests` job serial and unchanged in behavior. Add only the explicit-label opt-in benchmark path, isolated in a separate workflow from pull-request and merge-group required gates.
- Use the same full `manage.py test` suite and standard Django runner for each measurement. Serial means omitting `--parallel`; parallel arms pass `--parallel 2` and `--parallel 4`. Do not use `--keepdb`, a custom test database lifecycle, test skipping, or altered test selection.
- All three arms in the first measurement use the same PR head SHA and hosted runner label, with identical Python/dependency setup, MySQL 8.4 service, environment, and test command apart from `--parallel`. The repeat checks out the same PR head SHA and uses the same runner/service configuration.

## Measurement design

- Add a separate benchmark workflow with two explicit labels: `django-benchmark-compare` starts serial/2/4 and automatically repeats the faster parallel arm; `django-benchmark-diagnose-serial` runs serial after a parallel-only failure. A `pull_request` head-synchronize event automatically starts a fresh compare when the compare label remains present. GitHub `workflow_dispatch` is not suitable before merge because its workflow file must exist on default branch. Keep the existing required PR/merge-group workflow and check names/conditions unchanged.
- Check out the event's `pull_request.head.sha`, not the event merge SHA. Record both PR head SHA and base SHA. All three compare arms and any repeat must report identical head and base SHAs. Immediately before the repeat, query the PR through the read-only pull-request API and require both current `head.sha` and current `base.sha` to equal the event's `pull_request.head.sha` and `pull_request.base.sha`; otherwise fail with a rerun instruction. Query again after the repeat and apply the same two equality checks so either a head or base update during the test cannot be reported as comparable. A head-synchronize trigger starts a fresh comparison at the current head; a base update requires a fresh compare-label event.
- Each compare arm runs in a clean hosted job with the same explicit runner class and a fresh MySQL 8.4 service. Let Django create, clone and destroy its own test schemas with the ordinary runner. The repeat job downloads the three compare summaries, verifies their head/base SHAs, runner label, actual OS image/version, Python version, MySQL version, positive test count and success agree, chooses the faster successful parallel arm, verifies the checkout and actual repeat environment against those summaries before testing, then repeats it. Afterward, verify the PR head stayed fixed and the repeat test count equals the compared count; fail without treating the result as comparable on any mismatch. Use labels only as the opt-in selector; do not make the benchmark a required check.
- Preserve full command output and a structured summary per arm. Record exact source SHA, OS image/version, MySQL version, Python version, test count, exit status, total command wall time, Django's native `--timing` database-setup and total-run durations, base test DB creation message count, worker clone message count, and the observed create/clone message total. Label these as observed Django lifecycle messages, not a live database inventory. Parse Django's native setup timing; if absent, report unknown rather than estimate from unrelated output markers.
- Use the same timing flags across arms (including current CI `--timing --durations=20`). Upload raw logs and machine-readable summaries even when an arm fails. A failure is recorded as a failed comparison, not a speed result.
- Compare full test-command time and separately report setup time. State run-to-run variability and test count. Repeat the fastest parallel arm once under the same source/runner/service configuration. Do not claim a general speedup from one result; report the measured sample and limits.

## Acceptance

1. Normal PR and merge-group events still run the required serial Django job unchanged. The separate benchmark workflow runs only after one of its documented labels is added and never becomes a required check.
2. Adding the compare label produces exactly three full-suite arms, all reporting the same PR head/base SHA, Ubuntu 26.04 runner image class/version, Python version, MySQL 8.4, positive test count, and timing fields. A compare-labeled PR head update automatically starts a new comparison. The serial command omits `--parallel`; parallel commands use exactly 2 and 4.
3. Django runs the standard create/clone/destroy lifecycle. The report counts create/clone messages observed in Django output and does not mislabel them as a database inventory. No app DB, `--keepdb`, shared DB, or live simulation run is used.
4. Raw output and structured summaries are downloadable for successful and failed arms. Missing timing markers produce an explicit unknown setup duration.
5. After three successful and metadata-consistent compare arms, the workflow chooses the lower wall-time successful parallel arm, confirms its checkout SHA equals all compare SHAs, verifies its base and actual runner/Python/MySQL metadata, verifies the PR still has that head and base before and after the repeat, and runs exactly one repeat. The repeat count must match the comparison. A changed head or base fails the repeat as non-comparable; a head synchronize trigger starts a new comparison, while a base update requires a fresh compare-label event. If any parallel-only failure occurs, the repeat is skipped; adding the serial-diagnosis label reruns the same PR head serially before treating the parallel result as benchmark evidence.
6. Keep the required serial gate unchanged in this slice. Any proposal to change the required gate needs repeated evidence and a separately reviewed decision/change.

## Validation and review

- Unit-test the benchmark summary/DB-lifecycle log parsing with representative serial and parallel output, including missing markers and failed commands; prove the clone-count assertion detects a changed/missing clone event rather than only reflecting the requested worker input.
- Validate workflow syntax and dispatch conditions. Run only focused harness tests locally; full Django benchmark execution is hosted so runner class and database service match the target.
- Add the compare label to the draft PR on the frozen implementation head. Preserve links to all three hosted job runs, the automatic repeat job and their artifact summaries. If a parallel arm fails, use the serial-diagnosis label on the unchanged head.
- Obtain a fresh independent GPT-6 Luna/medium exact-head review. Fix and re-review any findings. Keep the PR draft until the manager sequences integration.

## Boundaries

- No changes to required test selection or gate mode unless separately justified and reviewed.
- No production simulation behavior, database migrations, live Run, provider/model use, or other session resources.
- Keep baseline and benchmark observations separate; a benchmark does not assert capacity, functional correctness beyond the suite, or future runner performance.
