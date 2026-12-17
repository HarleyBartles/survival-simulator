# Django test parallelism benchmark

## Decision

Use one required GitHub Actions Django job with `python manage.py test --parallel 4`, without test sharding. The user chose this strategy for its substantial wall-time reduction while preserving hosted runner minutes. The required workflow is the operating source; this file records the evidence behind the choice.

## Evidence

Campaign [49777498453](https://github.com/HarleyBartles/survival-simulator/actions/runs/49777498453) compared full-suite-equivalent workloads on `ubuntu-26.04`, Python 3.13.18 and MySQL 8.4.13. Each sample passed 704 tests. The campaign source was head `4fda857022c51b98ef16309c89cd2c84c127110f`, based on `8eb3bc2eeab254f480559fbfec90445064fb1b6e`. The two-shard manifest was exhaustive and disjoint, with 348 and 356 tests.

| Strategy | CI elapsed median (range) | Command wall median (range) | Runner-minutes (median per sample; total for three) |
| --- | ---: | ---: | ---: |
| Serial, 704 tests | 453s (358-496) | 396.130s (292.200-447.440) | 7.550 (21.783) |
| One `--parallel 4`, 704 tests | 228s (215-302) | 183.559s (158.510-253.137) | 3.800 (12.417) |
| Two `--parallel 2` shards, 348+356 tests | pair 202s (185-210) | per-shard | 6.417 (18.850) |

The built-in shard repeat completed in 220s pair wall and used 6.367 runner-minutes. The shard median saved 26s (11.4%) against one parallel-4 job, used 68.9% more median runner-minutes, and had overlapping observed ranges. The repeat did not confirm a reliable wall-time advantage. Given the user's 3,000 hosted runner-minute monthly budget, one parallel-4 job is the better trade. The estimate of about 789 such jobs per month excludes all other workflows and is not a budget guarantee.

## Limits and disposition

The campaign used an older source commit, but the application, test, dependency and test-harness paths were unchanged through the refreshed campaign branch. PR #248 implemented the selected single-job parallel-4 strategy. PR #273 removed the optional benchmark workflow and harness after the decision. These measurements guide that choice; they are not a general Django benchmark or a guarantee for future suite composition.
