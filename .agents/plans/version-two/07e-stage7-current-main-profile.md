# Stage 7 measurement: current-main scripted longitudinal profile

**Goal:** Measure current Stage 7 engine, API-read, SQL, memory and serialized-history costs on fresh isolated scripted runs, then compare the bounded results with the earlier Stage 6d.4 baseline without claiming a causal code-only comparison.

**Base:** `main@e78550125c7d2cdc6046098b02346ff9bee670e5` (PR #166 merge), including the Stage 7 quiet-progress completion fix, bounded event/person-history APIs, recorded-event playback, repeated-input signal, Stage 1 run schedules/observation windows, Stage 2 physical bedroom occupancy enforcement, and opt-in manager/deputy coverage scenarios. PR #166 changes runtime source: bootstrap shift-handoff events now affect the default `storm_hotel` bootstrap too, so the prior pin `57919192` cannot supply current-base evidence. All four profiles must use `main@e785501`; this JIT changes no simulation code.

The prior exact JIT review at `899ea2eb` covered `main@ba7983be` and does not approve this refreshed source. Obtain fresh exact-head review before any profile. No arm on this refreshed pin has started.

## Execution disposition

The original JIT was independently reviewed and its first profile was run on code revision `c5042af57691405f43b9237753a85a11eadae837`. Run 212 stopped at simulation time 65,963 after 1,163 seconds, with `terminal_reason=run_complete` before the 3,600-second target. Its last advance reported `no_future_work=false`, no events and no new decision boundary, while read-only inspection found future-due active activities. Treat that profile as incomplete and do not count it as one-hour evidence. Findings are preserved outside the repository at `Z:\_agent-scratch\survival-simulator\stage7-current-main-profile\iteration-2-early-completion-investigation.md`. The completion fix was independently reviewed and merged in PR #162 at `e2890f1d69513f167c33b52c7c957b4e53fe7ef8`.

Historical Run 213 (seed `61501`, 100 people, scripted, current default settings) ran on code revision `e6681c639858c05e804b8afcd7d6c93666e1d5ed`, based on `main@9dbee4bca5a4aa111cf70949c0825997ec61c2a7`. It reached `terminal_reason=simulation_limit` and final status `paused` at sim time `68,405` (3,605 seconds after the 18:00 bootstrap), five seconds past the 3,600-second cap. It took 495.282 wall seconds across 541 recorded pulses; provider attempts were zero. It reached the one-hour target with a reported five-second boundary overrun. Summary metrics: 1,627 requests; 96,275 traced SQL queries / 197.103 seconds SQL time; 543 run-detail reads / 150,836,418 response bytes. The JSONL and summary are preserved at `Z:\_agent-scratch\survival-simulator\stage7-current-main-profile\post-fix-e2890f1\seed-61501-1h\` (summary SHA256 `11BD806912EB0F52EC15592051E5860AEC9C2847842064BAFCB1F05F150C5410`; trace SHA256 `F18B95C26DA37140EEE5D497356A416CEDD901D8EE1F89C602537F1072BF2429`). Run 212 and its old output remain untouched and excluded.

Historical Run 214 (seed `61502`, same 100-person scripted configuration) ran on profile/JIT commit `85300d0983c4a9e5c6ef7d813662f9b1f3094c21`, based on `main@4c4043b9a228846d9e0b4b0800947fe3c88e8c5d`. It reached `simulation_limit`, paused at sim `68,405` (3,605 seconds after bootstrap, five-second boundary overrun), in 403.078 wall seconds across 529 recorded pulses. Provider/choice requests remained zero. It recorded 1,591 requests, 96,327 traced SQL queries / 140.689 SQL seconds, 5,338 writes, and 531 run-detail reads / 147,605,961 response bytes. The final sample measured 9,596 run-owned rows, 13,164,753 serialized JSON bytes, and a 162,729,984-byte process working set. Outputs are at `Z:\_agent-scratch\survival-simulator\stage7-current-main-profile\post-fix-e2890f1\seed-61502-1h\` (summary SHA256 `0b708f5f8ed88994f0de1e5a9a21e00f9bd92cfd1f2bd58af0fb433a69376e5c`; trace SHA256 `ad80ef603eaba78624014c426ac92bcb86ec2de7fca555694cc4fe55c1be4d85`).
Historical Run 215 (seed `61503`) ran on JIT commit `59711b1c7bc10abd798d1d5a301c2d9cacee1698`, on the same pre-PR #164 simulation source. It reached `simulation_limit`, paused at sim `68,405` (3,605 seconds from bootstrap, +5-second boundary overrun), in 415.860 wall seconds across 538 recorded pulses. Provider/choice requests were zero. It recorded 1,618 requests, 97,431 traced SQL queries / 137.917 SQL seconds, 5,501 writes, and 540 run-detail reads / 150,520,460 response bytes. The final sample measured 9,720 run-owned rows, 13,814,409 serialized JSON bytes, and a 161,837,056-byte process working set. Outputs are at `Z:\_agent-scratch\survival-simulator\stage7-current-main-profile\post-fix-e2890f1\seed-61503-1h\` (summary SHA256 `2a5adce265233da5f56262392972c94a1855b18bbf7fdfb3d7a316e87181991f`; trace SHA256 `3cac23d471506ccd454e7314030bffc72cffb9987891d0a7d1fafbf9c67f3f4f`).

Runs 213-215 are complete, preserved historical profiles on the earlier `4c4043b9` source pin. They remain valid measurements of that source and are not current-main evidence after PR #164. PR #164 changes `world/engine.py`, `world/services.py` and the bedroom failure vocabulary to enforce physical bedroom occupancy and deterministic same-time admissions. Because bedroom arrivals and occupancy can affect the overnight profile, do not mix the prior three runs with a new extended run. The Session Manager directed a fresh four-profile group on this JIT's exact base: seeds `61501`, `61502`, `61503` for one-hour runs, followed by seed `61501` for the extended run. Retain old evidence and use new run records and output directories for all four current-main profiles.

## Interim three-seed reading

Prior pinned-source group (Runs 213-215, `4c4043b9`): all three one-hour profiles reached the planned cap with a five-second boundary overrun and zero provider attempts. Across seeds 61501/61502/61503, wall time was 495.282/403.078/415.860 seconds; each advanced 3,605 seconds after bootstrap. Recorded total SQL queries were 96,275/96,327/97,431, with traced SQL time 197.103/140.689/137.917 seconds. These remain historical measurements and will not be pooled with the fresh current-main group. They used SQL instrumentation and do not measure browser rendering, network transport or real-provider cost.

The slowest-query lists repeatedly include a `SELECT` table family spanning activities, decision requests, locations, reception inquiry needs and staff tasks on the advance path. The maximum listed durations for that broad family were 1.437s, 0.754s and 0.233s across the three seeds; fingerprints vary across runs and the summary does not preserve SQL text or an execution plan. This makes the due-work read path a bounded candidate for a later SQL diagnostic, not a justified index/query rewrite: the present evidence cannot identify an exact query or show a stable database bottleneck. Do not change indexes, query shape or concurrency from these traces. If a targeted follow-up is commissioned, capture exact normalized SQL, parameter cardinality and `EXPLAIN` for this advance-path family against the disposable profile data before proposing a change.

## Design and fixed inputs

Use the existing `profile_longitudinal_run` Django management command against only this worktree's managed MySQL database. At `main@e785501`, its source SHA256 is `105C9921F57A6FDF52F2F99A4587F160F79BD083A0DA8E96B06C5660E971255C`. PR #166 updates the profiler's supported person-count ceiling from 100 to 112; the planned 100-person profile remains valid. The command creates each run through the run API without supplying a scenario, so the API's default remains `storm_hotel`; it performs the ordinary scripted resolve/advance and run-detail/run-list refresh sequence, records per-boundary and per-window costs, measures run-owned rows and serialized JSON field bytes outside timed calls, and pauses the owned run at a cap. It does not call a provider. Verify the command source digest again before launch.

The existing owned environment to reuse is worktree `Z:\_agent-worktrees\survival-simulator\codex\stage7-bounded-person-history`, Compose project `survival-simulator-wt-b5f5b37a4b94b293`, database `survival_simulator_wt_b5f5b37a4b94b293`, and host port `55541`. These are recorded ownership identifiers, not substitutes for a fresh live check. Immediately before execution, use the named worktree helper in check mode to confirm the exact path/project/database/port and healthy DB; do not provision a replacement project, print environment secrets, or touch any other project. PR #166 adds migration `0050_management_coverage_catalog`; verify the full migration graph, including 0050, is applied and schema is current before creating runs.

Run four fresh 100-person `scripted` profiles sequentially with the default `storm_hotel` scenario and default meal settings (four cook slots, 900-second preparation, as declared by `DEFAULT_MEAL_SLOT_CAPACITY` and `DEFAULT_MEAL_PREPARATION_SECONDS`). The new management-coverage scenarios are intentionally excluded: they require 112 total people and use different manager/deputy rosters. The default 100-person scenario retains its 11-person staff roster, but the new bootstrap handoff logic is part of this source pin and may change the state at the 18:00 start. Use fresh run records in the existing isolated worktree/database; do not continue or mutate Runs 212-215. The new group is:

1. One-hour profile, seed `61501`, 3,600-second simulated-time cap, 3,600-second wall cap and `--trace-sql`.
2. One-hour profile, seed `61502`, same caps and settings.
3. One-hour profile, seed `61503`, same caps and settings.
4. Extended profile, seed `61501`, 50,400-second simulated-time cap (18:00 through next-day 08:00 target), 28,800-second wall cap and `--trace-sql`.

Prior profiles on older sources reached one-hour caps in 403-495 wall seconds, but are not guaranteed rates for this source or host. Use the above conservative wall ceilings and the profiler's maximum 28,800 seconds (8 hours) for the extended run; if a ceiling is reached, preserve and report the incomplete run rather than repeat it. Keep each arm in a distinct, initially absent output directory under `Z:\_agent-scratch\survival-simulator\stage7-current-main-profile\post-management-coverage-e785501\` so previous evidence cannot be overwritten. The command requires each output directory to be empty. Report actual run IDs, terminal reasons, coverage and overruns. If a profile completes before its simulation cap, reaches its wall cap, or reports a provider/API/schema anomaly, preserve that run/output and stop further execution until the result is reviewed. Do not retry or repair a partial run.

## Exact invocation sequence

Run from this worktree root using its managed virtual environment. Execute exactly one arm at a time. Do not paste/run the four command blocks together. After each command, inspect that arm's summary and JSONL before deciding whether to start the next arm. The profile command creates a fresh run record; do not wrap any invocation in an automatic retry. Before each command, verify its output directory does not exist or is empty.

Set these PowerShell variables once:

```powershell
$profilePython = '.\\.venv\\Scripts\\python.exe'
$profileRoot = 'Z:\\_agent-scratch\\survival-simulator\\stage7-current-main-profile\\post-management-coverage-e785501'
```

Run arm 1:

```powershell
& $profilePython manage.py profile_longitudinal_run --person-count 100 --provider scripted --seed 61501 --meal-slot-capacity 4 --meal-preparation-seconds 900 --max-simulation-seconds 3600 --wall-seconds 3600 --output-dir "$profileRoot\\seed-61501-1h" --trace-sql
```

Only after reviewing arm 1 and confirming `terminal_reason=simulation_limit`, `actual_simulation_seconds >= 3600`, zero `choice_requests_issued`, and zero provider attempts in every pulse, run arm 2:

```powershell
& $profilePython manage.py profile_longitudinal_run --person-count 100 --provider scripted --seed 61502 --meal-slot-capacity 4 --meal-preparation-seconds 900 --max-simulation-seconds 3600 --wall-seconds 3600 --output-dir "$profileRoot\\seed-61502-1h" --trace-sql
```

Apply the same summary/JSONL gate before arm 3:

```powershell
& $profilePython manage.py profile_longitudinal_run --person-count 100 --provider scripted --seed 61503 --meal-slot-capacity 4 --meal-preparation-seconds 900 --max-simulation-seconds 3600 --wall-seconds 3600 --output-dir "$profileRoot\\seed-61503-1h" --trace-sql
```

Before the extended arm, require all three one-hour summaries to be accepted and the manager's quiet slot to remain open. For the extended summary, require `terminal_reason=simulation_limit`, `actual_simulation_seconds >= 50400`, zero `choice_requests_issued`, and zero provider attempts in every pulse:

```powershell
& $profilePython manage.py profile_longitudinal_run --person-count 100 --provider scripted --seed 61501 --meal-slot-capacity 4 --meal-preparation-seconds 900 --max-simulation-seconds 50400 --wall-seconds 28800 --output-dir "$profileRoot\\seed-61501-14h" --trace-sql
```

A zero shell exit code is insufficient: wall-cap and other incomplete summaries may also exit zero. If `terminal_reason` is not `simulation_limit`, the simulation target is short, any choice/provider attempt is nonzero, or API/schema/host anomalies appear, preserve that run and outputs and stop before the next arm. Do not retry or repair it. `choice_requests_issued` is in the summary; provider attempts are recorded per pulse in the JSONL `provider_attempts` field, not as one top-level provider total.
## Measures and interpretation

Report wall time separately from API time, SimPy engine time, SQL time/query count, diagnostic work, process working set, per-endpoint call count/latency/response bytes, decision/event counts, simulation gaps, run-owned model row counts and JSON payload bytes. Compare the three one-hour current-main seeds and the extended run's successive logical-time windows. Include aggregate bedroom-related event and failure counts where available from profiler output or a bounded run-scoped read-only query; do not include person names, raw packets or credentials. Review slowest endpoint/query fingerprints and representative activity/event distributions.

The command's SQL execute-wrapper adds observer overhead. Mark all traced timings as instrumented and do not infer browser/TCP/rendering cost from its Django test client. `scripted` provider attempts are zero by design, so this study supplies no evidence about local System One latency, Jev fallback usage, shared-model concurrency or provider cost; plan that separately after Stage 1's current cold-start/timeout investigation and a fresh provider-specific JIT. One extended seed is descriptive, not a population or performance guarantee. Do not select architecture or thresholds from this measurement alone.

## Gates, custody and stop rules

- Obtain fresh independent exact-head review of this refreshed JIT against `main@e78550125c7d2cdc6046098b02346ff9bee670e5` before creating any of the four runs. The review must confirm PR #166's bootstrap shift-handoff change is included in the source pin, the ordinary API default still selects 100-person `storm_hotel`, the 112-person management-coverage variants are excluded, migration `0050_management_coverage_catalog` is included in the schema preflight, Runs 213-215 remain a separate pinned-source group, all four new profiles use fresh run records/output paths, the SQL-family interpretation stays provisional, and the extended profile remains warranted.
- Follow the Session Manager's scheduling direction: do not start any profile workload until Stage 1 and Stage 3 windows settle or stop and the manager explicitly opens a resource slot. Then repeat the live card/ledger, process, endpoint and DB preflight immediately before launch. This hold protects wall-time/latency measurements from overlapping host workload; it does not reserve or change shared model state.
- Recheck the coordination cards and shared resource ledger before starting. Do not inspect or use Stage 1's paused runs or any other session's database. Do not use Ollama, Jev, GPU or provider credentials.
- Reconfirm the recorded exact worktree/project/database/port above with the managed worktree helper without printing secrets. Confirm that the database is healthy and isolated, the migration graph is fully applied, and the schema is current before any run creation; do not provision, clear or migrate another worktree database.
- Inventory existing run IDs read-only before the first new profile. Preserve Run 212 as incomplete and Runs 213-215 as completed historical one-hour profiles; stop if any other run is unrecognized or belongs to another task. Do not resume, mutate, or repair Runs 212-215. Check each new output directory is absent or empty before its command. Never call `clear_simulation_runs` in this study.
- Stop starting new profiles if an individual wall cap is reached, the profiler records API/schema/provider anomalies, or host/DB health degrades. Preserve the incomplete owned run and its outputs; do not retry or delete it until the cause and run custody are reviewed.
- Keep the four new current-main profiles, historical Runs 212-215 and their artifacts distinguishable until arm 4 completes or is stopped and the reviewed profile summary/required row aggregates are saved and verified in scratch. Then meet the manager's hard resource release trigger: within 24 hours stop only the owned API/profiler and remove the exact worktree project/container/database volume/network using `tools/run.py worktree-remove --check/--apply`. Do not retain this DB for the later SQL diagnostic or wait for the report PR to merge; the diagnostic plan requires a separate new resource after this one is released. Preserve the reviewed summary and raw profiler files in scratch. This removes Runs 212-215 from the disposable database as part of volume deletion; do not delete or clear them separately before the trigger. Do not remove other projects or runs.

## Closeout

Summarize the evidence in scratch with exact code head, profiler SHA, run IDs, input parameters, terminal reasons and limits. Before the hard cleanup trigger, extract and verify all required row/JSON aggregates so the database is no longer needed. Compare the fresh four-profile group with the Stage 6d.4 baseline as descriptive context only; keep Runs 213-215 as a separately labeled prior-source group. Classify findings as current Stage 7 work, a later acceptance concern or no action; propose no snapshot, delta, worker, index or concurrency change without a measured bottleneck. Include the refreshed JIT, roadmap/feature-map disposition and concise measured report in the substantive PR, keeping the report distinct from the already merged lifecycle-fix PR. Obtain fresh independent review of the exact final PR head and required checks before the manager's merge slot.

**Acceptance:** Four fresh current-main scripted traces (three one-hour seeds and one extended seed) complete within their caps or are honestly marked incomplete; provider calls remain zero; bedroom occupancy effects are reported as aggregate counts; measured attribution and row/JSON growth are reported with instrumentation limits; all owned runs/output remain identifiable and no other session resource is touched.
