# JIT: Use four Django workers in the required PR test gate

**Base:** `main@cac2eabc78b8f6f1a4980148793fd8740bb6e4c2`.
**Branch/PR:** Refresh the existing `codex/django-ci-parallelism-benchmark` branch and draft PR #248 to this base.
**Decision:** The user selected one GitHub Actions job running `python manage.py test --parallel 4`, with no test sharding. This decision supersedes the earlier proposal to pilot two shards at `--parallel 4`. Do not launch another benchmark campaign.

## Evidence for the selected setting

Campaign [49777498453](https://github.com/HarleyBartles/survival-simulator/actions/runs/49777498453) is valid on base `8eb3bc2eeab254f480559fbfec90445064fb1b6e` and head/source `4fda857022c51b98ef16309c89cd2c84c127110f`. Each full-suite equivalent passed 704 tests on `ubuntu-26.04`, Ubuntu 26.04.1 (`ubuntu26 20261129.15.1`), Python 3.13.18 and MySQL 8.4.13. The shard manifest was SHA256 `5a3c037ce94c0cc123050d35beeb3eb3ca4f0aa36383daa66e4c05a18c6ed9e9`, with exhaustive disjoint shards of 348 and 356 tests.

| Strategy | CI elapsed median (range) | command wall median (range) | Runner-minutes (median per sample; total for three) |
| --- | ---: | ---: | ---: |
| Serial, 704 tests | 453s (358-496) | 396.130s (292.200-447.440) | 7.550 (21.783) |
| One `--parallel 4`, 704 tests | 228s (215-302) | 183.559s (158.510-253.137) | 3.800 (12.417) |
| Two `--parallel 2` shards, 348+356 tests | pair 202s (185-210) | per-shard in report | 6.417 (18.850) |

The built-in `--parallel 2` shard repeat passed at 220s pair wall and 6.367 runner-minutes. The p2 shard median saved 26s (11.4%) against one p4 job, but required 68.9% more median runner-minutes and the observed ranges overlap. The repeat's 220s pair did not confirm a reliable wall-time advantage. Under the user's 3,000 hosted runner-minute monthly budget, select one p4 job rather than sharding. At the measured median, 3,000 minutes would cover about 789 such jobs before accounting for all other workflows. This is a planning estimate, not a budget guarantee.

The refreshed branch adds PR #255's collaboration-document delta. The exact application, test, dependency and benchmark-harness paths compared between campaign head `4fda857022c51b98ef16309c89cd2c84c127110f` and the refreshed branch are unchanged. The comparison is therefore relevant to the exact test workload, while its Git commit and base refs differ from this refreshed PR.

## Current CI contract

`.github/workflows/pull-request-tests.yml` defines the required check names `Django tests` and `Frontend checks`. Live main branch protection currently requires exactly those two contexts with strict up-to-date branches. Preserve both names so the configured contexts remain aligned.

Both jobs currently run for `merge_group`; for `pull_request`, they run only when `draft == false`. Keep those event and condition rules, including `converted_to_draft`, and keep the frontend job unchanged. A ready PR and its merge-group commit must run the Django suite. Draft PRs must continue to skip both jobs. Do not make the benchmark workflow a required check.

## Implementation boundary

Change only the final Django test command in the required workflow to `python manage.py test --parallel 4 --timing --durations=20`. Preserve the existing one-job MySQL service, runner label, setup/check/migration steps, timeout and job name. Django's standard test runner must own database creation, four worker clones, and destruction; do not add a wrapper or alter database setup semantics. Do not change `world` code, test selection, assertions, branch protection, frontend configuration or other workflows. The optional benchmark workflow and its harness remain opt-in and are not triggered during this implementation.

## Acceptance and verification

1. The required workflow contains one `django-tests` job named `Django tests`; its only suite command includes `manage.py test --parallel 4`, timing, and durations. There is no matrix, sharding, or second Django job.
2. The `frontend-checks` job named `Frontend checks` is byte-for-byte unchanged. Both existing job conditions still allow `merge_group` and skip `pull_request` events whose PR is draft.
3. The workflow still includes the existing MySQL service and standard environment. The test runner performs its usual database create/clone/destroy lifecycle.
4. Local validation parses the changed YAML and runs `git diff --check`. No local database-backed full suite is required; campaign 497774 supplies hosted full-suite evidence for the selected p4 command.
5. Keep PR #248 draft until the exact final diff has a fresh independent Luna/medium review and local checks pass. Then mark it ready, verify `Django tests` and `Frontend checks` pass on the exact PR head, and wait for the manager's serialized queue. The merge-group commit must run both checks. Merge only after those exact checks pass; confirm main fast-forward and preserve the measurements in the PR body.

Keep the required status-check names unchanged. No further benchmark run is part of this slice.
