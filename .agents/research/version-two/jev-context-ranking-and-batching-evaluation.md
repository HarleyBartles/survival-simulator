# Jev context ranking and batching evaluation

**Disposition:** Completed V1 evaluation; keep live grouped decisions disabled. The executable work plan is retired from the working tree after its implementation, tests, controlled evaluation, and handoff completed. This note preserves the reusable result; the plan and its full delivery history remain in Git.

**Source record:** `.agents/plans/people-routines-history/02-jev-batching-prototype.md` at `origin/main` blob `e8b18ff75c731382ea86b42d8a232c7d56ad3480` (local planning artifact SHA256 `B32E7890641ADC41596ED76B4CDFE62A487191176450413071BBEE74688B2E24`; last plan update commit `839a57ca`). Raw packets, provider responses and detailed trial outputs remain outside Git at `Z:\_agent-scratch\survival-simulator\jev-stage2-eval-20261207`.

## Evaluation result

The refreshed schema-2 dataset contained 156 committed boundaries from four runs. The factorial preflight selected 30 boundaries; one over-cap boundary cluster was excluded as a whole and a two-boundary top-up was separately preflighted and executed. Final analysis used 30 independent boundary clusters (31 completed group units plus one excluded cluster), 124 fully paired person/repeat decisions, and no offered-option or model mismatches. Sampling was skewed (22 clusters from the historical run, then 5, 2, and 1 from three fresh runs); the fresh runs covered only the opening storm-shelter period. The sample does not establish broad scenario behavior, full-run outcomes, or production concurrency benefit.

- Individual repeated-choice variability was 17.7%.
- Grouped Score with individual Choice changed selections by 21.0%; its excess-divergence interval overlapped zero, so the standalone Score comparison was inconclusive.
- Grouped Choice with individual Score changed selections by 47.6%, with excess divergence 13.3 to 45.0 percentage points.
- Grouping both changed selections by 46.8%, with excess divergence 15.0 to 42.5 points.
- The numeric quality gate failed, primarily due to grouped Choice divergence. Grouped Choice is the dominant divergence source; grouped Score alone was inconclusive.
- The provider reported token usage for 2,234 attempts; estimated cost from the preflight price was $1.3557. This is not an invoice.

Controlled owner-knowledge cases showed a choice difference when one person held an open-road report and others did not. This is a perspective-sensitive outcome, not proof of privacy isolation. The automated report separately requires linked human perspective review; the recorded inspection does not satisfy that general gate.

## Current use and limits

The study does not establish that grouped decisions improve behavior, privacy, throughput or cost. Do not enable live batching or apply these results to current V2 behavior. The [first-version audit](first-version-audit.md) records the V2 disposition, and the [grouped-decision design](../../specs/jev-grouped-decision-efficiency.md) remains a historical evaluation contract. Reopen only with a fresh source-specific JIT, a concrete measured question, current provider/context contracts, and independent review. Individual direct Choice remains the active V2 decision path.
