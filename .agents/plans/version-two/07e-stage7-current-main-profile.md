# Stage 7 measurement: current-main scripted longitudinal profile

**Goal:** Measure current Stage 7 engine, API-read, SQL, memory and serialized-history costs on fresh isolated scripted runs, then compare the bounded results with the earlier Stage 6d.4 baseline without claiming a causal code-only comparison.

**Base:** `main@2195b3e0cc64a179a4e17dd60c4f5422b43ebfa1`, including the bounded event/person-history APIs, recorded-event playback and PR #155 repeated-input signal. This JIT changes no code.

## Execution disposition

The JIT was independently reviewed and the first profile was run on code revision `c5042af57691405f43b9237753a85a11eadae837`. Run 212 stopped at simulation time 65,963 after 1,163 seconds, with `terminal_reason=run_complete` before the 3,600-second target. Its last advance reported `no_future_work=false`, no events and no new decision boundary, while read-only inspection found future-due active activities. Treat that profile as incomplete and do not count it as one-hour evidence. The remaining three profiles were not started under the stop rule. Findings are preserved outside the repository at `Z:\_agent-scratch\survival-simulator\stage7-current-main-profile\iteration-2-early-completion-investigation.md`. The quiet-progress completion fix is on this unmerged Stage 7 branch, based on `main@7cfb758643964f5c8ee24f0651f9d106c605e974`; it is not yet integrated. Do not execute the remaining profiles from this stale base. After the fix merges, refresh this profile JIT to the merge head, obtain a fresh exact-plan review, and then create replacement runs in new empty output directories. Preserve Run 212.

## Design and fixed inputs

Use the existing `profile_longitudinal_run` Django management command against only this worktree's managed MySQL database. It creates each run through the run API, performs the ordinary scripted resolve/advance and run-detail/run-list refresh sequence, records per-boundary and per-window costs, measures run-owned rows and serialized JSON field bytes outside timed calls, and pauses the owned run at a cap. It does not call a provider.

Run four fresh 100-person `scripted` profiles with the current default scenario and default meal settings (four cook slots, 900-second preparation, as declared by `DEFAULT_MEAL_SLOT_CAPACITY` and `DEFAULT_MEAL_PREPARATION_SECONDS`):

1. Seeds `61501`, `61502`, and `61503`, each with a 3,600-second simulated-time cap, 1,800-second wall cap and `--trace-sql`.
2. A separate extended profile at seed `61501`, with a 50,400-second simulated-time cap (18:00 through the next-day 08:00 target), 5,400-second wall cap and `--trace-sql`.

The repeated seed permits a descriptive comparison with the earlier Stage 6d.4 seed, but code, configuration and measurement details differ; do not treat the comparison as a controlled causal estimate. Each command gets its own empty output directory under `Z:\_agent-scratch\survival-simulator\stage7-current-main-profile\`. The command's configured limits are hard ceilings, not targets; report actual run IDs, terminal reasons, coverage and overruns.

## Measures and interpretation

Report wall time separately from API time, SimPy engine time, SQL time/query count, diagnostic work, process working set, per-endpoint call count/latency/response bytes, decision/event counts, simulation gaps, run-owned model row counts and JSON payload bytes. Compare all three one-hour seeds and the extended run's successive logical-time windows. Review slowest endpoint/query fingerprints and representative decision/activity/event distributions without copying raw packets or credentials into the report.

The command's SQL execute-wrapper adds observer overhead. Mark all traced timings as instrumented and do not infer browser/TCP/rendering cost from its Django test client. `scripted` provider attempts are zero by design, so this study supplies no evidence about local System One latency, Jev fallback usage, shared-model concurrency or provider cost; plan that separately after Stage 1's current cold-start/timeout investigation and a fresh provider-specific JIT. One extended seed is descriptive, not a population or performance guarantee. Do not select architecture or thresholds from this measurement alone.

## Gates, custody and stop rules

- Obtain fresh independent exact-head review of this JIT before creating runs.
- Recheck the coordination cards and shared resource ledger before starting. Do not inspect or use Stage 1's paused runs or any other session's database. Do not use Ollama, Jev, GPU or provider credentials.
- Read the managed worktree environment identity without printing secrets. Confirm the exact worktree Compose project/database and that the database is healthy and isolated. Confirm the migration graph is fully applied and the schema is current before any run creation; do not clear or migrate another worktree database.
- Refuse to start if the scratch output directory exists and is nonempty or if the worktree DB contains any run not created by this JIT. Never call `clear_simulation_runs` in this study.
- Stop starting new profiles if an individual wall cap is reached, the profiler records API/schema/provider anomalies, or host/DB health degrades. Preserve the incomplete owned run and its outputs; do not retry or delete it until the cause and run custody are reviewed.
- Keep the four profiler-created runs and output artifacts isolated until the report and exact-head review are complete. No worktree, container, database or volume cleanup is part of this plan.

## Closeout

Summarize the evidence in scratch with exact code head, profiler SHA, run IDs, input parameters, terminal reasons and limits. Compare with the Stage 6d.4 baseline as descriptive context only. Classify any finding as current Stage 7 work, a later acceptance concern or no action; propose no snapshot, delta, worker, index or concurrency change without a measured bottleneck. If findings justify durable scope changes, update the Stage 7 roadmap/feature map in a separate reviewed PR after coordinating with other owners. Obtain fresh independent review of the final report/disposition before choosing the next JIT.

**Acceptance:** Three one-hour multi-seed traces and one extended trace complete within their caps or are honestly marked incomplete; provider calls remain zero; measured attribution and row/JSON growth are reported with instrumentation limits; all owned runs/output remain identifiable and no other session resource is touched.
