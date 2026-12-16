# Stage 6d.4: Early longitudinal performance baseline

Status: Complete in PR #69, merged to `codex/version-2-simpy` at `0b1ec5343f3e3133e003bad654973ed08658028c`. Implementation and bounded measurements ran at `b4c10d3e6865def6e9acd4213abb0d05dc93c0d2`, based on `codex/version-2-simpy@389dfe9` after PR #68. This is a diagnostic, not an architecture migration.

## Outcome

Produce a reproducible, bounded comparison of scripted 100-person simulation work over successive logical-time windows and a separately bounded real-Jev sample. Report where wall time, database work, provider waits, memory and durable history go, whether those costs change with run age, and what people actually do. Keep performance claims attached to their seed, ruleset, provider, run duration, and instrumentation limits. Do not change scheduler, persistence or concurrency architecture unless an observed defect blocks this plan's finite exit.

## Current implementation and measurement boundary

- `world.services.advance_run` reloads a run, builds a database-backed SimPy snapshot, advances to the next boundary, and transactionally persists changed people, activities and events. It then freezes person-specific decisions at meaningful boundaries.
- `resolve_decisions` processes decisions sequentially. `JevProvider` can make up to three transport attempts per choice and runs outside the state-application transaction. Provider wait is not logical simulation time.
- The React playback loop calls resolve/advance and then refreshes run detail and the run list. The Django test-client harness measures those endpoint/query costs, response sizes and its own monotonic elapsed rate, but does not include TCP, Vite, browser rendering, animation or the UI's 450/650 ms polling delay. Report harness elapsed and API request time separately; neither is a browser playback rate.
- The database stores relational live state plus boundaries, decisions, evidence, activities, staff tasks, room visits and world events. It does not store full-world JSON snapshots at each boundary. Measure actual table rows and serialized payload bytes instead of describing this as snapshot growth.
- No per-boundary wall, engine, provider, query, memory or storage telemetry currently exists. Keep measurement opt-in and outside normal application requests. Do not add per-run schema fields or a permanent metrics service for this diagnostic.

## Measurement design

Implement an opt-in Django management command in `world/management/commands/profile_longitudinal_run.py`. It creates a dedicated disposable run, drives the same resolve/advance/detail/list request sequence used by playback, and writes profile output only to an explicit scratch output directory. It must not clear or mutate unrelated runs. Give every sample a run ID, provider, seed, scenario, current ruleset identifier, window, boundary sequence and simulated time.

Capture separate monotonic durations for:

- The overall resolve, advance, run-detail and run-list HTTP calls, including status and response bytes. Report API request seconds per simulated minute separately from harness elapsed seconds per simulated minute, which includes bootstrap and measurement work but not UI polling or browser/network time.
- Attribute request, SQL, engine, provider and harness pulse costs to the logical-time window where the pulse starts. Split elapsed simulated seconds across every reporting window crossed by a pulse; attribute boundary counts/gaps and history/memory samples to the pulse's ending window. Report partial-window coverage and suppress per-minute rates for windows with less than one simulated minute of coverage.
- `advance_to_next_boundary` engine execution and the enclosing advance service/request. Treat the difference as persistence and serialization only when instrumentation supports that attribution; otherwise label it residual request time.
- Each `connection.execute_wrapper` database statement duration, statement count, and aggregate SQL time per request/window. Record normalized statement fingerprints and operation types, never parameters, credentials, packet contents or raw Jev request/response data. Make detailed SQL capture optional because wrapper overhead itself can distort small statements.
- Each Jev transport attempt, total choice duration, retry count, provider error category and returned token usage when present. Do not log secrets or full provider payloads. Scripted mode records choice counts and zero provider wait distinctly.
- Process memory at each checkpoint using a documented Windows working-set source if available without a new runtime dependency. Otherwise use Python allocation tracking and label it accurately; never call Python heap size total process memory.
- Run-scoped rows by model and serialized byte totals of JSON fields using consistent, explicit encoding. Measure this outside timed requests and separately record its own duration. Use `information_schema` only as a coarse database-wide context, not as run-attributed storage.

For every boundary, record simulated-time gap (including zero and one-second gaps), decision count by person/reason, offered-option count, event count by kind, query count/time, engine and overall wall time, provider work and current cumulative history counts. Summarize by windows 00:00-00:15, 00:15-00:30, 00:30-01:00, then 01:00-02:00, 02:00-04:00 and later windows up to the bounded run endpoint. Use actual logical seconds, not wall time, to assign windows; report zero-time boundaries separately.

For a resolve pulse, attribute choices, statuses, selected options and reasons to the frozen decision boundary that was current before the provider call. A successful resolve may freeze a later boundary before returning; that new boundary is not the batch just answered.

Check the simulated-time threshold before every API action so no Jev decisions are requested after it; an advance already underway may land at the next scheduled boundary beyond the threshold, and the actual duration/overrun must be reported. At the threshold, pause before resolving choices on a boundary reached beyond it.

Record each successful decision outcome once by stable decision ID, even if the provider batch retries. Preserve failed-to-answered/applied status transitions and provider attempts separately so retry work remains measurable without inflating distinct choice counts.

## Task 1: Build the opt-in profiler and prove attribution

**Files:**
- Add: `world/management/commands/profile_longitudinal_run.py`
- Add focused tests only for reusable aggregation or command safety behavior if the implementation contains nontrivial logic that can be falsified cheaply; do not commit a telemetry result or a development receipt.

- [x] Verify the current model, provider, API and playback polling contract before implementation; identify exact call boundaries to wrap without changing simulation behavior. The harness uses Django's loopback test client, so it omits TCP, Vite and browser rendering.
- [x] Require explicit person count, provider, seed, simulated-time threshold, wall-time limit and output directory. Default each 100-person scripted run to a 30-minute wall cap; run three seeds through the 60-minute logical window, then extend one seed to later hours with a 90-minute total wall cap. Bound the real-Jev sample to 12 people, a 15-minute simulated-time threshold, 60 choice requests and 15 minutes wall time. Check the simulated threshold before every API action so no Jev decisions are requested after it; an advance already underway may land at the next scheduled boundary beyond the threshold, and the actual duration/overrun must be reported. A single provider request can overrun the wall cap by at most its configured transport timeout and retry envelope. Refuse destructive cleanup and refuse to overwrite an existing result file.
- [x] Create the run through the API, and drive the ordinary resolve/advance loop. Mirror UI detail and run-list refreshes after each pulse. Stop between requests at the wall, decision or simulation cap, then pause the owned run.
- [x] Instrument API/service, engine, SQL and provider layers separately. Avoid changing application schemas, persistent run formats, provider packet contents or execution concurrency.
- [x] Measure process working set on Windows via `GetProcessMemoryInfo`; use Python allocation tracking only as a labeled fallback. SQL capture records operation/count/timing and slowest query durations without retaining SQL text or parameters; its wrapper overhead is disclosed.
- [x] Emit per-boundary JSONL plus a compact window summary in the selected scratch directory, with no raw secrets, personal provider bodies or committed run results.
- [x] Exercise short 12-person scripted runs and demonstrate that counters reconcile to API boundaries, engine calls, decisions, provider calls and database statements. These are tooling validation, not evidence of 100-person throughput.

## Task 2: Measure the bounded scripted baseline

- [x] Run three comparable 100-person scripted seeds through the 60-minute window, capped at 30 minutes wall time per seed. Use fixed explicit seeds and identical ruleset/settings; record generated run IDs and exact code commit in scratch metadata. Runs 160-162, seeds 61501-61503, exact head `b4c10d3`, each reached 19:00 with full window coverage.
- [x] Extend one of the same scripted seeds through later hours and overnight where practical, capped at 90 minutes total wall time for that run, with a clean between-boundary stop. Run 163, seed 61501, reached 08:00 the next morning (14 simulated hours) in 26m24s, well within the 90-minute cap.
- [x] Report wall seconds per simulated minute and per boundary by logical-time window; boundary gap distribution, zero/one-second share and decisions per boundary; event/decision reasons, option counts, engine/API/SQL time, query counts, memory metric, cumulative rows and JSON payload bytes.
- [x] Inspect the slowest boundaries and representative guest/staff paths, including their actual activity, intention, pressures, decision reasons, options, choice and outcome. The slowest advance request was 0.924s at elapsed sim 06:53:45, including 0.187s SQL and 0.012s engine. At 18:10:27 the request was 0.390s (0.072s SQL, 0.0066s engine), and the reproduced 12-second stall did not recur. Across the 14-hour scripted record, 1,198 distinct outcomes for 100 people had 1-12 eligible options (mean 3.37); guest and staff choices included eating, drinking water, recreation and rest. These are ScriptedProvider paths, not calibrated human behavior.
- [x] Identify the measured critical path per window. Do not infer memory, serialization, query or scheduler cost from total wall time without the corresponding timing evidence.

## Task 3: Measure a separate bounded real-Jev sample

- [x] Confirm a usable Jev route and credentials are configured without printing or persisting secrets. If unavailable or provider failure prevents the cap, report that blocker accurately and do not substitute scripted measurements as real-provider evidence.
- [x] Run a separate 12-person real-Jev scenario with a 15 simulated-minute cap, a 60-choice-request cap and a 15-minute wall-time cap. Keep it operationally separate from the scripted 100-person comparison and clear it when complete. Run 159 reached 18:15 in 15.3 wall seconds with 24 choices applied, 24 unique decision IDs and 24 provider attempts; no cap overrun or provider error.
- [x] Record total request latency, transport-attempt count, retry/failure category and available token usage; separate provider wait from engine and database work. Exclude packet bodies, credentials and sensitive response content from output. The real-Jev run's attempt latency median was 0.346s, p95 0.428s, maximum 0.797s; each of 24 choices used one attempt, with no provider errors and 8.86s aggregate provider wait. Returned usage summed to 200,687 input and 3,454 output tokens, with provider-reported cost 0.00843. Route/model and usage are recorded in scratch summary only; no packet content or credentials were saved.
- [x] State that this smaller run characterizes provider behavior only; do not treat it as a throughput comparison with scripted 100-person runs.

## Task 4: Interpret, update roadmap and close finitely

- [x] Summarize supported findings, unresolved limits and the precise point(s) where costs grow; compare successive windows and seeds rather than selecting only the fastest run.
- [x] Set practical speed and storage targets only where measurements support stable targets. If baseline variance is too high, specify the bounded follow-up needed instead of inventing a pass threshold. These data establish a comparison baseline, not a pass threshold.
- [x] Classify each finding as “blocks this stage,” “blocks cutover,” or “after cutover.” Bring forward only a concrete measured blocker; do not fold generic optimization or new infrastructure into 6d.4.
- [x] Update `.agents/roadmaps/version-two/roadmap.md` with Stage 6d.3 PR #68 merged evidence, link this JIT plan, record 6d.4 evidence and limits, and keep 7a next unless a justified blocker changes the sequence.
- [x] Update the performance row in `.agents/roadmaps/version-two/feature-map.md` with the actual baseline, its scope and limitations, and links to the roadmap/JIT plan.
- [x] Clear only the profiler-created disposable runs through `clear_simulation_runs` if needed and only when no unrelated user runs exist; never run blanket cleanup without checking current run inventory. Verify health/schema and leave no profiler run presented as a production run.
- [x] Run focused profiler checks, Django/migration checks as relevant, and frontend checks only if UI changed. Keep manual long-running or live-provider profiling outside the regular test path. The exact-head profiler was exercised with bounded short and long runs; `manage.py check`, `makemigrations --check --dry-run`, health/schema and empty-run inventory all pass. No UI changed.
- [x] Obtain fresh exact-head independent code and plan reviews. Resolve findings, merge only after green review and required checks, and fast-forward the v2 checkout. Fresh Luna review of final PR head `0131ecb4a65141c6ac59ab749c240ba5841e5617` was green with no blockers. PR #69 merged to the v2 branch at `0b1ec5343f3e3133e003bad654973ed08658028c`.

## Measured findings (exact head `b4c10d3`)

- Three 100-person scripted seeds reached exactly 19:00. Harness elapsed time ranged 208-244s per simulated hour. In 00:00-00:15, rates were 4.29-5.09 harness seconds per simulated minute; in 00:15-00:30, 2.15-2.67; and in 00:30-01:00, 3.65-4.40. The early recreation/need wave and later event/decision activity vary by seed; these measurements do not show monotonic slowdown within the first hour.
- The extended seed reached next-day 08:00 (14h simulated) in 1,584s wall time with 3,717 advance requests. Later windows ranged from 0.99 to 2.75 harness seconds per simulated minute. The profile records 1,198 distinct decision outcomes across those windows; this is separate from the advance-boundary count.
- The 14-hour profile recorded 1-12 eligible options per decision (mean 3.37) and a range of chosen activity/location combinations across guests and staff. Scripted choices are useful for checking eligibility and engine paths, not for calibrating population behavior or Jev quality.
- At 18:10:27, the advance request took 0.390s (0.072s SQL, 0.0066s SimPy engine). The slowest advance took 0.924s (0.187s SQL, 0.0117s engine). No recurrence of the previously reported ~12s 18:10:30 stall was observed. This single run cannot prove that every cold-I/O or lock-related stall is fixed.
- Over 14h, run-scoped serialized JSON field payloads grew from 5.55 MB / 7,788 rows at 15 simulated minutes to 37.83 MB / 16,905 rows at 14h. `DecisionRequest` JSON grew from 2.89 MB to 34.36 MB and dominated the measured JSON-field total. Process working set grew from 126.6 MB to 215.2 MB. These are row/serialized-field and process working-set measurements, not MySQL on-disk size or a measurement of full-world snapshots.
- The Django test-client harness issued 4,574 run-detail GETs during the 14h run. Their cumulative response bodies were 1.04 GB, with 0.064s mean and 0.116s p95 endpoint time; run detail repeatedly includes the latest 150 event payloads. Advance calls totaled 1,179.6s across 3,717 requests (0.447s p95); their SQL time totaled 210.9s. This is a measurable read-amplification lead for Stage 8a, not browser/TCP performance and not proof that this alone caused any slowdown.
- Run 159 used real Jev for 12 people over exactly 15 simulated minutes. It applied 24 decisions with one attempt each, no errors and no overrun. The sample characterizes provider latency only and is too small for throughput or behavioral claims.
- Finding disposition: **blocks this stage**: none after the bounded report and instrumentation. **Blocks cutover**: none demonstrated by this early baseline; the full-day multi-seed gate and repeat measurements remain Stage 8b. **After cutover / later evidence**: bounded/lazy event playback reads belong in Stage 8a; compare history/checkpoint strategies in 8c after 8b; repeat baseline after meal and reception services in 7c. No architecture or speed target is selected here.

## Exit conditions

Stage 6d.4 closes with a repeatable opt-in profiler whose bounded 12-person run reconciles its instrumentation, a comparative 100-person scripted report through at least 60 simulated minutes across multiple seeds, later-hour/overnight evidence where the explicit wall cap permits, and a separate bounded real-Jev report or a clearly documented credential/provider blocker. The report identifies measured critical-path components and behavior with honest observer and sample limits; it changes no architecture by assumption. Roadmap and feature map are current, disposable data is handled safely, and exact-head review is green. It does not claim a full-day acceptance run, calibrated behavior, universally fixed performance or an adopted scheduler/database architecture.
