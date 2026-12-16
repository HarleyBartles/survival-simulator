# JIT: Measure Django CI parallelism and sharding

**Base:** `main@8eb3bc2eeab254f480559fbfec90445064fb1b6e`.
**PR:** #248, existing OPEN/DRAFT benchmark PR. Refresh its branch to this base before implementation or measurement.
**Purpose:** Compare repeated serial execution, repeated single-job `--parallel=4`, and two-job CI sharding against a single `--parallel=4` job. This is a measurement-only study. Keep the required Django gate serial and unchanged.

## Current source and prior evidence

- `config/settings.py:51-60` installs `world` plus Django contrib apps. The ordinary `manage.py test` default suite is discovered from installed apps; the `tools.test_ci_parallelism_benchmark` harness tests are run separately by the opt-in workflow and are not part of the full-suite test count.
- `.github/workflows/pull-request-tests.yml:108-109` runs `python manage.py test --timing --durations=20` as the required serial check. Do not edit this job, its selection, name, or event conditions.
- The PR #248 workflow, harness and earlier JIT are isolated in this PR branch. The current-main delta from the former base `bbbea4dec1d023be29ec9d732e43da875d91867e` includes PRs #249-#254 and #251's room test fixture adjustment. PR #253 changes only coordination guidance. PR #254 adds history projection tests and changes `world/test_room_inventory.py`, so default-suite membership/count and timings must be rediscovered on this exact base; no old campaign count is reusable as current evidence. The required test command and benchmark harness interface remain unchanged. The next campaign must use one fixed current PR head and base throughout.
- Historical evidence is exploratory only and is not pooled with the new samples. On old PR #248 head `70c916e2` / base `bbbea4de`, run `49676303808` reported 695 tests per arm: serial command wall 352.391s, 2 workers 266.528s, 4 workers 251.435s, and a 4-worker repeat 163.354s. The large within-setting variation is why this JIT requires repeated samples on one exact new source head.

## Experiment contract

Use one opt-in GitHub Actions workflow run triggered by an explicit `django-benchmark-study` PR label. At trigger time, freeze the event's PR head SHA and base SHA. Every arm checks out that exact head, runs the same benchmark code and `requirements.txt`, and records the same `ubuntu-26.04` runner label/image, Python version, and MySQL 8.4 version. Query the live PR head and base before the campaign and after all jobs complete; if either changed, report the campaign as non-comparable and do not recommend a winner. Include the study label in the `synchronize` event condition while the label remains present, so a head update starts a fresh full campaign. A base update without a head update requires removing and reapplying the study label to start a new campaign. Keep this workflow separate from required checks.

The optional workflow needs `actions: read` to retrieve job `started_at` and `completed_at` values for measured runner-minutes and shard-pair intervals. Keep that permission scoped to `.github/workflows/django-parallelism-benchmark.yml`; do not add it to or otherwise change the required serial workflow.

Run three independent hosted samples for each strategy:

1. **Serial:** full `python manage.py test --timing --durations=20`, with no `--parallel` flag.
2. **Single four-worker job:** the same full command with `--parallel 4`.
3. **Two-job sharding:** three paired repetitions. Each pair runs two disjoint test-class partitions in independent hosted jobs, each using the standard Django runner with `--parallel 2`. The union must equal the default full suite exactly. Compare each pair's elapsed interval with the three single-four-worker samples. Report the pair's elapsed wall interval and the sum of both shard jobs' runner time; do not claim sharding is faster from one shard's individual duration.

Use `max-parallel: 4` or another explicitly recorded concurrency cap. Matrix jobs must have unique artifact names and share the same frozen head/base. Capture each job's `started_at` and `completed_at` from GitHub Actions to calculate measured runner-minutes by strategy. Report both command wall-time and runner-minutes because sharding spends two runners per paired sample.

After the initial samples, choose the faster valid parallel strategy by the lower median elapsed wall time: compare the three full-suite `--parallel 4` jobs with the three two-job shard-pair wall intervals. Run one confirmatory repeat of that selected strategy on the same frozen head/base and environment. For a four-worker selection, repeat one full suite with `--parallel 4`; for a sharding selection, repeat both exact class partitions with `--parallel 2`, require the same manifest hash and per-shard/full-suite counts, and report the pair interval plus the two jobs' combined runner-minutes. If shard preflight or any shard sample fails its proof/count/pass gate, mark sharding inconclusive and do not select it; still report valid serial/four-worker measurements and repeat the faster valid parallel strategy. Verify live PR head/base before and after the repeat.

### Shard partition proof

Before enabling any shard test jobs, add a no-database preflight using Django's `DiscoverRunner` on the exact source. Enumerate the full default suite's canonical test IDs, group IDs by fully qualified test-class label (do not split methods within a class), and deterministically assign sorted classes to the currently smaller shard, breaking ties by shard A. Write a manifest containing the source SHA, sorted class labels, sorted test IDs per shard, counts and a SHA256 over canonical JSON.

The preflight must rebuild each shard through Django's normal label loader and prove:

- every default-suite test ID appears exactly once across the two shards;
- shard ID sets are disjoint and their union exactly equals the full default-suite IDs;
- each class label resolves back to the same test IDs and the same manifest hash is generated on repeated preflight at that source SHA;
- both shards are nonempty and their discovered test counts differ by no more than 10% of the full suite count.

If the runner cannot resolve a test class label, IDs are duplicated/unmappable, the exact-set checks fail, or the balance threshold is missed, fail closed and do not run or report a sharding speed result. Do not use hand-maintained module lists or assume that a path glob proves default discovery. In every shard job, regenerate/verify the manifest against the frozen source SHA before passing its exact class labels to `manage.py test`. Keep normal test selection, assertions and Django database create/clone/destroy lifecycle unchanged.

## Measurements and analysis

For each individual command, retain raw output and a machine-readable summary with exact head/base, strategy, repetition, shard manifest/hash where applicable, exit status, discovered/passed test count, command wall seconds, Django-native database setup and total-run seconds, observed create/clone/destroy messages, runner label/image/version, Python and MySQL versions. Extend the benchmark parser to report the elapsed window from the first Django `Destroying test database` message to process exit as a teardown-window measure; label it as an observed lifecycle interval, not pure MySQL server execution time. Missing Django timing or teardown markers are `unknown`, not estimates.

For each strategy report all three samples, median and range. For the sharded strategy, report both per-shard timings and pair wall interval (earliest shard start to latest shard completion), plus combined runner-minutes and setup/teardown totals. Use GitHub job timestamps for runner-minutes and pair intervals; do not infer them from test-command time. Require all serial and single-four-worker runs to pass with the same discovered test count. For each sharded pair, require both jobs to pass and their counts to sum to the full suite count with the preflight exact-set proof. Any failed/missing arm or metadata mismatch makes that comparison inconclusive, not a speed result.

Compare medians and run-to-run ranges for command wall time, pair wall interval and runner-minutes. Report the selected strategy's confirmatory repeat separately from its three initial samples, with its matching count, environment and shard manifest where applicable. State the limited sample size and any runner-image or environment drift. The prior PR #248 samples are not part of the current comparison. This measurement does not establish capacity or prove a future runner class will behave the same. Keep the required serial gate in place unless a later separately reviewed change uses this evidence and repeated validation.

The shard preflight invokes the harness as `python tools/benchmark_django_parallelism.py`; discovery must explicitly make the repository root importable just as `manage.py` does, and must be exercised through this script invocation. Preflight/aggregate CLI failures that have no `--results-dir` must report the original failure without a secondary reporting exception. Fetch workflow job timestamps using a supported Actions endpoint for the current run attempt; do not interpolate an absent attempt value into the URL. The first refreshed campaign on base `dfb3dbe9` / head `a2cd6ea6` exposed all three issues: shard discovery could not import `config`, its error handler masked that failure, and the timestamp lookup requested `/attempts//jobs`. Those samples are partial only and cannot select a strategy; rerun a complete campaign after fixing and reviewing the harness/workflow.

## Completed prior campaign, superseded by the main advance

Campaign [49773071360](https://github.com/HarleyBartles/survival-simulator/actions/runs/49773071360) completed valid on base `dfb3dbe9c96d1068aae8910ebe3576f864f94ade` and head `e11898ce3eac1e74a8581217b007ab6151a9f5ec`. Live refs were unchanged at completion. All arms ran on `ubuntu-26.04` / Ubuntu 26.04.1 image `ubuntu26 20261129.15.1`, Python 3.13.18, MySQL 8.4.13, and each full-suite equivalent passed 695 tests. Shard manifest SHA256 was `56ad307344ef266c9659a7e734fe780a09ed4bcf79463acff8f5288a66f64ce6`; its two exact disjoint shards contained 352 and 343 tests.

Initial repeated medians and ranges:

| Strategy | CI elapsed median (range) | command-wall median (range) | Runner-minutes per sample (median; total for three) | Django DB setup / teardown observations |
| --- | ---: | ---: | ---: | --- |
| Serial, 695 tests | 380s (330-456) | 331.336s (277.631-401.944) | 6.333 (19.433) | setup 13.933-18.554s; teardown window 0.383-0.557s |
| One `--parallel 4`, 695 tests | 249s (230-272) | 199.861s (182.440-222.017) | 4.150 (12.517) | 4 worker clones; setup 16.702-34.278s; teardown 1.618-3.130s |
| Two `--parallel 2` shards, 352+343 tests | pair 244s (241-260) | shard commands separately in report | 6.300 (19.100) | per-shard setup 15.443-25.328s; teardown 0.992-1.220s |

By the JIT's CI elapsed metric, sharding's median initial pair was 5s (about 2%) below the full `--parallel 4` job median, so the workflow selected sharding for its repeat. The confirmatory two-shard pair passed with 352+343=695 tests, the same manifest SHA and environment, a 176s pair interval and 5.150 combined runner-minutes. Its command times were 129.796s and 80.718s, setup 13.725s and 16.691s, and teardown windows 0.856s and 1.074s.

Interpret this as a small, noisy wall-time edge for sharding, not a reliable win: the initial `--parallel 4` and sharded-pair elapsed ranges overlap, the selected repeat has no same-run `--parallel 4` control, and each initial sharded pair used more runner-minutes than one four-worker job (median 6.300 versus 4.150). Keep the required serial check unchanged. Treat the workflow as optional evidence collection; this sample does not justify changing a required gate or asserting a stable CI improvement. The older, incomplete run `49769673611` and all pre-refresh samples remain excluded. This campaign is tied to its recorded dfb3/e118 refs and is superseded for the refreshed 8eb3 base because PR #254 changes the suite; run a new complete campaign before making the final recommendation.

## Workflow and implementation scope

- Add an opt-in `django-benchmark-study` label path to the separate benchmark workflow. Include the label in both `labeled` and `synchronize` job conditions while it remains attached. It runs three serial jobs, three `--parallel 4` jobs, a no-database shard-manifest preflight, and three pairs of `--parallel 2` shard jobs. After those finish, gate one repeat job on the successful comparable evidence, select the faster valid parallel strategy by median wall time, and repeat either one full `--parallel 4` run or one complete two-job shard pair as specified above. Upload each arm's raw log and JSON summary even on failure, plus the manifest and an aggregate comparison summary. Grant only the optional workflow the read permission required to query Actions job timestamps; retain existing least-privilege permissions for PR metadata and contents.
- Preserve the existing compare/serial-diagnosis labels if still useful. Do not modify `.github/workflows/pull-request-tests.yml` or make any benchmark job required.
- Extend the benchmark harness to accept exact test-class labels for a shard, record teardown-window timing, and preserve its existing normal-runner behavior. Add falsifiable unit tests for command construction, manifest determinism, class-label reconstruction, exhaustive/disjoint assignment, balance rejection, missing lifecycle markers, and summary metadata. Mutation-prove the critical partition check by omitting a test ID or duplicating one across shards; it must fail at the exact-set assertion.
- Keep all sample runs on the same final PR head/base. Freeze the implementation before labeling/running the study. Do not update the PR head or base during the campaign; any ref change invalidates the evidence and requires a fresh complete campaign.

## Validation and handoff

Run focused harness tests and workflow/YAML/static checks locally. The full-suite comparisons must run in GitHub Actions on the stated hosted runner class. Use only an identity-checked worktree helper for any local database-backed focused validation; record its exact project/database/ports/deadline before the first query and remove/verify only that project after validation. No simulation Run, API, provider/model, Run2 or Stage7 resource is in scope.

After the final code diff is frozen, obtain a fresh owner-owned GPT-6 Luna/medium exact-head review. Fix and re-review in this goal until PASS. Update the existing PR #248 body with current exact base/head, paths/hashes, review, local checks, links to every hosted job/artifact, full timing/count/environment table, runner-minute calculation, shard proof and recommendation. Keep the PR OPEN/DRAFT and the required gate serial. Hand off the exact refs and resource cleanup evidence; do not merge.
