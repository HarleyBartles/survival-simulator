# Stage 7 person-history query comparison

## Evidence pin

- Run: `storm_hotel`, 100 people, seed `20261215`, scripted provider, one simulated day from 64800 through 151200.
- Source snapshot: Stage 7 worktree based on `dba3a9f75275439adc7283875bfa6ef3172072f5` plus its then-uncommitted implementation and JIT diff. This predates the final-review duplicate-interruption suppression and reception-deadline cancellation writer fix.
- Run evidence: 41,369 events total; the version-1 history contract covered `[64800,151200]` through sequence 41,369. This is one run's event reachability, not proof that every producer path is covered.
- The exact original handoff is preserved outside the repository at `stage7-historical-state-20261215/run-1-history-query-report.md` (SHA256 `6A247762FB0FB609A080055E74B197806393E8F92FE9A44A53B1ABE0666DD891`). Its raw query script and JSON explain output remain in that scratch directory.

## Run-triggered history

The run contained 28,784 supported typed person-history rows: 100 initial states, 21,204 departures, 2,898 arrivals, 1,489 activity starts, 53 resumes, 1,356 activity-state changes, 1,065 completions, 491 interruptions, 86 failures, and 42 cancellations. These counts describe only transitions triggered by this seeded run. Producer-path and mutation tests separately exercise source writers; run counts cannot prove writer completeness.

## Same-facts query comparison

Twenty-five warmed repetitions compared the global typed-event scan with a person-filtered query for `guest-001`, using the same run, event kinds, declared coverage interval, and inclusive `(simulation_time, sequence)` cursor. Both paths returned the same 146 projected transitions.

| Query path | Rows returned/read | Median | p95 |
| --- | ---: | ---: | ---: |
| Global stream, then Python filter | 28,784 returned; 36,519 examined by the range scan | 94.620 ms | 131.617 ms |
| Person-filtered | 146 returned; 166 read, then ordered | 1.867 ms | 2.715 ms |

The person-filtered median was about 50.7 times lower in this single local sample. `EXPLAIN ANALYZE` showed the optimizer chose the single-column `person_id` index and sorted the result; it did not choose the composite `(run, person, time, sequence)` index. This observation can inform a later SQL-shape investigation, but does not justify a schema change by itself.

The run stored 3,062,431 bytes of typed payload text. End-of-run table status estimated 11,026,432 data bytes and 13,729,792 index bytes for the entire `world_worldevent` table. No pre-run physical-size baseline or isolated per-run storage delta was captured. No write-latency or general workload/concurrency claim is supported.

## Limits and follow-up

The run and query measurements predate the final implementation review fixes. Duplicate-interruption suppression can reduce rows, and the added late-arrival reception-deadline cancellation writer can add rows. Treat these measurements as historical observations on the pinned snapshot, not performance measurements of the final implementation. The merged implementation has separate producer-path and mutation coverage; that coverage does not refresh these timing results. Any new performance claim requires a separately reviewed current-source workload and must compare identical facts and cursors.

The implementation and its source-coverage limits are recorded in [ADR-0048](../../../docs/decisions/0048-bounded-person-state-history-projection.md); current stage scope and remaining work are in the [Stage 7 roadmap](../../roadmaps/version-two/roadmap.md).
