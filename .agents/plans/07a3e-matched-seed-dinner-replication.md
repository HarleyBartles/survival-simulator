# JIT: Matched-seed Stage 1 dinner inventory replication

- Status: planning proposal only. This document authorizes no project/resource use, Run creation or advancement, or provider/model request. Execution requires a new implementation goal, exact-main source and resource pins, fresh exact-plan review, and explicit manager clearance.
- Plan review base: `main@43f73fc6fa62ecca81023ba3ce90a15322cf770a` (refresh again before implementation planning). The intervening PR #295 adds a separate OpenAPI documentation plan only; it changes no Stage 1 contract or runtime code and does not alter this plan's scope.
- Runtime source: intentionally unpinned until the separate implementation JIT. The implementation owner must select and review one exact main commit, schema/migration head, serving profile, tokenizer and provider configuration for every arm. Do not reuse or alter the cleaned C/D project.
- Evidence basis: independently reviewed aggregate-only ordered Control/A/B/C/D comparison captured 2026-12-17 at `Z:\_agent-scratch\survival-simulator\run-controllers\stage1-cd-20261217-combined-exploratory-comparison.md` (SHA256 `928115001FAE6B98C02F7F8B9BC7234BE4CB370DA59A5DA2BDD349B9E567D334`).
- Related records: [Stage 1 roadmap](../roadmaps/version-two/roadmap.md), [feature map](../roadmaps/version-two/feature-map.md), [simulation invariants](../../docs/v2/simulation-invariants.md), [meal-service ADRs 0029/0031/0034](../../docs/decisions/README.md#records), [party meal ADRs 0039/0041](../../docs/decisions/README.md#records), [schedule ADR-0043](../../docs/decisions/0043-per-run-schedules-and-observation-windows.md), and [pre-service wait ADR-0052](../../docs/decisions/0052-schedule-aware-pre-service-meal-wait.md).

## Question and limits

The ordered one-seed block served 10, 20, 25, 25 and 30 dinner orders across Control `[2,4]`, A `[2,2,2,4]`, B `[2,2,2,2,4]`, C `[2,2,2,4,4]`, and D `[2,2,2,2,4,4]`. It recommends matched-seed replication before an inventory conclusion. It is descriptive evidence only: the original group exceeded its 1,800-minute wall cap during B, later C/D work does not cure that deviation, and common seed/runtime do not remove sequential-order, opaque run/activity ID, provider-context or stochastic differences. No result from it establishes causal/general effects, calibrated demand, natural shared-party uptake, production defaults, or replication.

This follow-up asks whether arm outcome patterns recur within matched seeds and remain stable when arm order is counterbalanced. It is an exploratory multi-seed comparison of this scenario, schedule, provider profile and source pin. It does not claim population-wide behavior or causal effects. Any changed runtime behavior/configuration requires a new plan and cannot be pooled silently with prior evidence.

## Arms, seeds and order

Use the same five inventories as above. Use five predeclared matched seeds `112613201` through `112613205`; each seed runs all five arms exactly once. Do not reuse prior seed `112613104` as a replication seed. Use one independent, exact-source project/database for all 25 fresh Run records, sequentially, provided the implementation JIT proves all relevant mutable state and inputs are Run-scoped. No arm is run concurrently.

Counterbalance each arm's ordinal position across the five seed blocks with this cyclic order (arm codes are Control, A, B, C, D):

| Seed | Run order |
|---:|---|
| 112613201 | Control, A, B, C, D |
| 112613202 | A, B, C, D, Control |
| 112613203 | B, C, D, Control, A |
| 112613204 | C, D, Control, A, B |
| 112613205 | D, Control, A, B, C |

Each inventory occupies every run-order position once. Preserve and publish the order receipt and per-run opaque-ID/packet-fingerprint summaries; do not publish raw packets or person identifiers. If an arm stops, stop the block and do not silently substitute, reorder or replace its run. A later continuation requires an amended reviewed plan.

Use common resolved settings across arms: `storm_hotel`, 100 people, System One D1 choice profile, meal-slot capacity 4, preparation duration 900 seconds, dinner 72000-79200, the reviewed overnight-cook breaks 79200-82800 and 82800-86400, and exclusive observation end 82800. These match the prior comparison's intended schedule and service settings; verify exact current-main API support and every persisted setting in the implementation JIT before execution. Do not mutate tables, schedules, requests or outcomes directly.

## Outcomes and analysis

Capture arm-by-seed aggregates with explicit denominators and missingness. Separate guest dinner service from staff-break meals. Report at least:

- Guests checked in/eligible for dinner; guests with pre-service waits, restaurant choices, created dinner orders, preparations started/completed, served, failed, cancelled or still active at close and exclusive observation end.
- Order-to-ready, ready-to-served and total service intervals; seat-queue entries and measured wait durations; meal-window close outcomes; active claims and claim occupancy, utilization and unoccupied capacity over the observed window.
- Party proposal, invitation, response, accepted cohort, arrival, table allocation, joined two-top use and served outcomes. Report funnel stages separately. No accepted cohort or no join is a result, not permission to construct one.
- Staff meal orders and outcomes, cook task ownership/availability, preparation-slot use and work outcomes, separately from guest counts.
- Simulated interval, wall minutes, API boundaries, decisions, actual provider attempts by provider/task/result, retries/failures/fallback, tokens and latency. Count persisted actual attempts, not decision count; include failed attempts and retries.

Predeclare within-seed arm contrasts and report all five seed-level values plus aggregate summaries and uncertainty intervals appropriate to the observed sample. Treat intervals as descriptive for these five seeds; do not imply that five seeds calibrate the model or establish population effects. Report order-position patterns and any packet fingerprint/option-count differences. If run-local IDs cause materially different provider-visible packets, flag the limitation and do not label the comparison a clean matched-input replication. The guest dinner served count is primary descriptive throughput; order-level completion, wait/service intervals, table use, party funnel and staff outcomes are secondary descriptive measures. Do not select or change production defaults from this plan alone.

## Finite budgets and stop/recovery gates

Budgets below include setup, preflight, all runs, reconciliation, aggregate review and handoff. They are ceilings, not targets:

- 300 wall minutes maximum per Run, measured from its creation request through its dinner aggregate capture. Stop that Run at the first hard limit; no retry or replacement Run.
- 8,000 wall minutes maximum for the full project, starting before resource setup. This allows at most 7,500 minutes for 25 Run ceilings and 500 minutes for setup and handoff. A simple projection from the roughly 280 minutes observed across only C and D is about 3,500 minutes for 25 arms; this extrapolation from two runs is highly uncertain and is not a completion guarantee. Do not extend either ceiling.
- 600 actual provider attempts maximum per Run and 15,000 across the new 25-run block. Also enforce the inherited baseline-inclusive ceiling of 22,500 actual attempts, using the authorized prior aggregate receipts plus new evidence; the prior block's reported 4,146 leaves 18,354, so the stricter 15,000 new-attempt cap applies. If the baseline or ledger cannot be reconciled without querying excluded historical Run2, stop. Count all providers, task classes, failures and retries. No retry of ambiguous outcomes.
- Observation is bounded at exclusive simulation time 82800. Each arm must process dinner close at 79200 and may continue only to terminal dinner work/claim release or the exclusive observation cap. Do not advance unrelated work to make the API status terminal.

The implementation JIT must refresh the exact source/schema/profile/config and aggregate baseline; confirm no active caller/request and no conflicting resource lease; verify the prior overrun remains recorded; and review a controller with offline negative gates before any run operation. At each boundary reconcile exact Run identity/revision/config, pending/claimed/failed decisions, in-flight requests, provider attempts, dinner orders/preparations/claims and wall/attempt budgets before the next operation. Stop and preserve state on identity/source/schema/profile drift, cap uncertainty/exhaustion, failed or ambiguous provider outcome, active claim/in-flight request at an unsafe boundary, malformed/stale packet, invariant or causal-link mismatch, unexpected provider/task path, no-progress/stuck boundary, or any arm failing the dinner coverage criteria. Do not retry uncertain requests, mutate frozen decisions, recreate a Run, or continue to another arm after a stop.

At closeout, require a processed dinner-close boundary, reconciliation of every dinner order to a terminal outcome or an explicit incomplete classification, no active dinner table claims, and reconciled provider evidence. Pending unrelated non-dinner requests may remain untouched and must be described separately. If any arm-seed cell is incomplete, analyze completed cells only as partial descriptive evidence, label missing cells, do not impute or substitute, and make no matched-seed replication recommendation or inventory comparison conclusion from the unbalanced block.

## Review, handoff and cleanup

The implementation/evidence owner must obtain fresh independent exact-plan review before execution, then separately authorized implementation-goal clearance. The aggregate handoff is reviewed and aggregate-only. Preserve the ordered one-seed evidence and the 1,800-minute procedure deviation. State that this new block is not itself proof of causal/general inventory effects or production calibration. Recommend further work only from the predeclared within-seed patterns and limits.

After reviewed aggregate handoff, stop the exact owned API and clean only the exact disposable project/resources named by the implementation JIT; verify their absence. Never access, query, resume, migrate, mutate or clean historical Run2 or another session's resources. The plan-only goal does not authorize those operations; implementation requires a separate reviewed goal and live resource plan.

No ADR change is proposed: this evaluates inventory within already accepted service, table, schedule and agency contracts. Update roadmap/feature-map status only after the reviewable plan and later evidence establish a durable disposition change.
