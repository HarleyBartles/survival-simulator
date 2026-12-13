# Stage 7 measurement: current-main scripted longitudinal profile

**Goal:** Measure current Stage 7 engine, API-read, SQL, memory and serialized-history costs on fresh isolated scripted runs, then compare the bounded results with the earlier Stage 6d.4 baseline without claiming a causal code-only comparison.

**Base:** `main@184dd0b0725eb35eb243700912bb14180d1097c4`, including the bounded event/person-history APIs, recorded-event playback, repeated-input signal, the quiet-progress completion fix merged in PR #162, and the current run/coordination operations guidance. This JIT changes no simulation code.

## Execution disposition

The original JIT was independently reviewed and its first profile was run on code revision `c5042af57691405f43b9237753a85a11eadae837`. Run 212 stopped at simulation time 65,963 after 1,163 seconds, with `terminal_reason=run_complete` before the 3,600-second target. Its last advance reported `no_future_work=false`, no events and no new decision boundary, while read-only inspection found future-due active activities. Treat that profile as incomplete and do not count it as one-hour evidence. The remaining three profiles were not started under the stop rule. Findings are preserved outside the repository at `Z:\_agent-scratch\survival-simulator\stage7-current-main-profile\iteration-2-early-completion-investigation.md`. The completion fix was independently reviewed and merged in PR #162 at `e2890f1d69513f167c33b52c7c957b4e53fe7ef8`. This refreshed JIT is based on current main after the coordination-guidance update at `184dd0b0725eb35eb243700912bb14180d1097c4`. The only attempted profile ended incomplete and the other three never started, so all four planned profiles remain required as replacements. Keep Run 212 and its existing `seed-61501-1h` output untouched.

## Design and fixed inputs

Use the existing `profile_longitudinal_run` Django management command against only this worktree's managed MySQL database. The command source at the base has SHA256 `1C812704440913868CA20336C09F0A9A1D47DF5C221D7BF4B04EE98E500699FF`. It creates each run through the run API, performs the ordinary scripted resolve/advance and run-detail/run-list refresh sequence, records per-boundary and per-window costs, measures run-owned rows and serialized JSON field bytes outside timed calls, and pauses the owned run at a cap. It does not call a provider.

Run four fresh 100-person `scripted` profiles sequentially with the current default scenario and default meal settings (four cook slots, 900-second preparation, as declared by `DEFAULT_MEAL_SLOT_CAPACITY` and `DEFAULT_MEAL_PREPARATION_SECONDS`):

1. Seeds `61501`, `61502`, and `61503`, each with a 3,600-second simulated-time cap, 1,800-second wall cap and `--trace-sql`.
2. A separate extended profile at seed `61501`, with a 50,400-second simulated-time cap (18:00 through the next-day 08:00 target), 5,400-second wall cap and `--trace-sql`.

The repeated seed permits a descriptive comparison with the earlier Stage 6d.4 seed, but code, configuration and measurement details differ; do not treat the comparison as a controlled causal estimate. Use four new, uniquely named empty output directories under `Z:\_agent-scratch\survival-simulator\stage7-current-main-profile\post-fix-e2890f1\`, one per profile. Do not overwrite or reuse `seed-61501-1h`, which contains Run 212 evidence. The command's configured limits are hard ceilings, not targets; report actual run IDs, terminal reasons, coverage and overruns. If a profile completes before its simulation cap, reaches its wall cap, or reports a provider/API/schema anomaly, preserve that run/output and stop starting later profiles until the result is reviewed. Do not retry or repair a partial run.

## Measures and interpretation

Report wall time separately from API time, SimPy engine time, SQL time/query count, diagnostic work, process working set, per-endpoint call count/latency/response bytes, decision/event counts, simulation gaps, run-owned model row counts and JSON payload bytes. Compare all three one-hour seeds and the extended run's successive logical-time windows. Review slowest endpoint/query fingerprints and representative decision/activity/event distributions without copying raw packets or credentials into the report.

The command's SQL execute-wrapper adds observer overhead. Mark all traced timings as instrumented and do not infer browser/TCP/rendering cost from its Django test client. `scripted` provider attempts are zero by design, so this study supplies no evidence about local System One latency, Jev fallback usage, shared-model concurrency or provider cost; plan that separately after Stage 1's current cold-start/timeout investigation and a fresh provider-specific JIT. One extended seed is descriptive, not a population or performance guarantee. Do not select architecture or thresholds from this measurement alone.

## Gates, custody and stop rules

- Obtain fresh independent exact-head review of this refreshed JIT against `main@e2890f1d69513f167c33b52c7c957b4e53fe7ef8` before creating runs. The review must confirm the merged completion behavior is included and the four profiles remain warranted.
- Recheck the coordination cards and shared resource ledger before starting. Do not inspect or use Stage 1's paused runs or any other session's database. Do not use Ollama, Jev, GPU or provider credentials.
- Read the managed worktree environment identity without printing secrets. Confirm the exact worktree Compose project/database and that the database is healthy and isolated. Confirm the migration graph is fully applied and the schema is current before any run creation; do not clear or migrate another worktree database.
- Inventory existing run IDs read-only before the batch. Preserve Run 212 and stop if any run is unrecognized or belongs to another task. Do not resume, mutate, or repair Run 212. Check that all four new output directories are absent or empty before each corresponding command. Never call `clear_simulation_runs` in this study.
- Stop starting new profiles if an individual wall cap is reached, the profiler records API/schema/provider anomalies, or host/DB health degrades. Preserve the incomplete owned run and its outputs; do not retry or delete it until the cause and run custody are reviewed.
- Keep all four new profiler-created runs, Run 212 and output artifacts isolated until the report and exact-head review are complete. After the final profile/report PR is reviewed and merged, preserve the concise summary and raw profiler summaries under the scratch root, verify no API/profiler process is active, then remove only the exact owned project, database volume, network and worktree via `tools/run.py worktree-remove --check/--apply` within 24 hours. Do not remove other projects or runs.

## Closeout

Summarize the evidence in scratch with exact code head, profiler SHA, run IDs, input parameters, terminal reasons and limits. Compare with the Stage 6d.4 baseline as descriptive context only. Classify any finding as current Stage 7 work, a later acceptance concern or no action; propose no snapshot, delta, worker, index or concurrency change without a measured bottleneck. Keep the profiler report distinct from the merged lifecycle fix PR; submit any report/roadmap/feature-map disposition in a focused follow-up PR. Obtain fresh independent review of the final report/disposition before choosing the next JIT.

**Acceptance:** Three one-hour multi-seed traces and one extended trace complete within their caps or are honestly marked incomplete; provider calls remain zero; measured attribution and row/JSON growth are reported with instrumentation limits; all owned runs/output remain identifiable and no other session resource is touched.
