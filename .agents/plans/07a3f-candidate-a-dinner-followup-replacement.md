# JIT: Replacement Candidate A dinner follow-up

- Status: historical execution completed. A separately assigned and reviewed run used this plan's frozen definition and runtime pin. The reviewed aggregate records a dinner-terminal stop at sim `80760`: 20/20 dinner orders served, preparations complete, and dinner table claims released; one separate staff-break order is excluded. It reports no accepted or joined shared party. This one descriptive Candidate A result is not part of the ordered five-arm block and does not establish an inventory effect, calibration, production default, or shared-party uptake. Aggregate handoff: `Z:\_agent-scratch\survival-simulator\run-controllers\candidate-a-replacement-20261215-aggregate.md`, SHA256 `53696DABCDA90D23F531681617216CD2E670380D46EA733F8B6389151743E2FC`, independently reviewed PASS. This document is retained as historical provenance; its setup, execution, or cleanup steps are not current authority and do not authorize another Run.
- Exact plan base: `main@e1723a82f4c859309b184ad6ef3ea402dcedc0df`; tree `1aa9220a4173afb93b7aa956193f9f1be21a16fb`.
- Runtime source pin for the proposed run: the same exact commit and tree above. Refresh and re-review if simulation, scenario, provider-catalog, schema, or relevant schedule source changes before execution. Record any documentation-only later main commit separately from the runtime source pin.
- Base refresh audit: since the prior plan base `35b491d2`, main added the Stage 3 notice-read observation JIT (PR #200), refreshed the Stage 4C housekeeping JIT, and added one test to `world/test_services.py` (PR #219). The only changed file under `world/` is that test file; no production runtime source, schedule, provider profile, Stage 1 behavior, or dinner contract changed. The Stage 3 plan and Stage 4 test/JIT do not alter this run's task mix, provider path, or observation criteria.
- Roadmap: Stage 1, restaurant seating and meal service.
- Related contracts: [Stage 1 roadmap](../roadmaps/version-two/roadmap.md), [shifted dinner study](07a3d-shifted-dinner-table-study.md), the merged cook-start cutoff in [PR #239](https://github.com/HarleyBartles/survival-simulator/pull/239), [PR #214](https://github.com/HarleyBartles/survival-simulator/pull/214), [simulation invariants](../../docs/v2/simulation-invariants.md), [schedule ADR](../../docs/decisions/0043-per-run-schedules-and-observation-windows.md), [local simulation operations](../skills/local-simulation-operations/SKILL.md), and [coordination guide](../coordination/README.md).

## Question and scope

Run exactly one fresh Candidate A trajectory to observe the normal pre-dinner lead-in, the complete 20:00-22:00 dinner window, and terminal outcomes for dinner work already created. Inventory is `[2,2,2,4]`. Use one isolated worktree, one Compose/MySQL project, one Django API, and one fresh Run record. Do not create parallel arms or reuse prior run state.

The preceding Candidate A Run1 (seed `112613102`) reached only sim `70910` / revision `882`, before the dinner opening at `72000`, and was closed incomplete when its 360-minute setup-to-closeout cap expired. Its handoff reports 323 actual System One attempts, 3,713,283 input tokens, one local-unavailable attempt followed by a successful local retry, no Jev fallback, and zero dinner orders, preparations, or table claims. Its disposable project and volume were removed and absence verified. This run therefore contributes no dinner-window evidence. The replacement uses seed `112613103` and starts from a fresh run record.

The earlier Candidate A Run2 remains explicitly out of scope. Do not open, query, resume, migrate, mutate, inspect its API, or remove its project, database, API, or volume. Do not use its partial outcome to satisfy this JIT or recalculate its attempt count. Use only the latest authorized aggregate receipt/card total for group-budget preflight; if that aggregate cannot be reconciled without touching Run2, stop before provisioning.

This is one descriptive trajectory. It can establish whether this fresh run reaches the dinner window, what naturally occurs for Candidate A through dinner close, and whether each created dinner order reaches a terminal outcome with its table claim released. It cannot estimate an inventory effect, compare Candidate A with control or Candidates B-D, calibrate choice or demand, recommend a production inventory, establish calm-hotel acceptance, or establish a shared-party effect unless a natural accepted cohort is actually seated and served. It does not test known-meal-time travel/wait behavior, which is not implemented at this source pin. Do not create pre-service orders, seats, portions, synthetic party plans, invitations, or model tasks to force an outcome.

## Run definition

Create exactly one fresh run with this immutable configuration:

```json
{
  "scenario": "storm_hotel",
  "person_count": 100,
  "seed": 112613103,
  "provider": "system_one",
  "meal_slot_capacity": 4,
  "meal_preparation_seconds": 900,
  "restaurant_table_capacities": [2, 2, 2, 4],
  "schedule": {
    "meal_windows": {
      "dinner": {"start_seconds": 72000, "end_seconds": 79200}
    },
    "staff_breaks": {
      "overnight_cook_early": {"start_seconds": 79200, "end_seconds": 82800},
      "overnight_cook_late": {"start_seconds": 82800, "end_seconds": 86400}
    }
  },
  "observation_end_seconds": 82800
}
```

Breakfast and lunch use normal defaults. Bootstrap/live handoff is sim `64800` (18:00). Dinner opens at `72000` (20:00), closes at `79200` (22:00), and the exclusive observation end is `82800` (23:00). Verify the returned run ID, seed, scenario, inventory, schedule, slot capacity, observation end, source and schema before advancing. Do not modify the run configuration, table rows, requests, decisions, or provider evidence after creation.

Use only one isolated worktree/project/database/API for the run. Provision and migrate using the named repository worktree helper and local simulation operations workflow. Record exact project, DB/API ports, run ID, source/tree/schema pin, start time, and cleanup deadline in the owner card and resource ledger before run operations. Never create per-arm worktrees, databases, APIs, or networks.

## Provider and request policy

Use the ordinary local-first provider configuration. System One uses the dedicated endpoint `http://127.0.0.1:11537` through `SYSTEM_ONE_OLLAMA_BASE_URL`; the pinned profile is `d1:3b-v2-32768`, digest `b914d2c69dc5c8ab442dc7ebbdd53c3d0abaa2fdc8a1b8a4c4248be33c250ffa`, Ollama `0.40.21`, nested System One template SHA256 `b47201d762e02dcc447fe22f76d7375deb341d3f52714f2689b4c70e1de67a7e`, tokenizer revision `da1fe36a861f24690f27f622dca1d8688503d113`, tokenizer SHA256 `8096ecb9f54599d756c8de728a598a340bc1e43c0deb77ddd62456c38349fcee`, context `32768`, output reserve `1`. Verify the effective endpoint and profile at that endpoint immediately before provider-capable requests. A cold model may load on the ordinary real request; do not use synthetic warmups or require a lease.

Configured Jev fallback is allowed after a local failure. Local Qwen and its configured OpenRouter fallback are allowed only for a naturally required task; do not synthesize Qwen tasks. Keep each actual attempt, provider, task class, outcome, winner, latency, and token usage separate. Count failed attempts and retries. Engine sole-option resolutions with no provider attempt do not count as provider calls. Reconcile persisted provider evidence before another run operation. Do not retry an uncertain request.

Immediately before each provider-capable resolve, verify the same run/revision and frozen request, packet fingerprint, tokenizer count plus reserve within effective context, schema health, exact model/profile/template/tokenizer, provider readiness, and that there is no concrete conflicting maintenance operation. Allow at most one in-flight request from this session. Stop for profile drift, endpoint failure, unresolved provider-chain failure, context violation, or uncertain outcome. Shared model residency alone is neither required nor a stop condition.

## Observation and falsifiable completion

Advance and resolve normally from sim `64800`. At each settled boundary reconcile run status/revision, pending decisions, actual provider attempts, active dinner orders, claims, preparations, kitchen task/activity links, table occupancy, service events, and any invitation/cohort funnel before the next operation.

The dinner coverage criterion passes only if all of the following are true:

1. The run reaches and processes the dinner close at sim `79200`.
2. Every dinner order created during the run has a persisted terminal outcome by the stop boundary.
3. No table claim remains active after its associated meal work is terminal.
4. No unresolved decision, activity, or claim remains that can still create or alter a dinner order, preparation, service outcome, close evidence, or table-claim result. Report unrelated pending choices but do not resolve them solely to prolong this dinner run.
5. The persisted close-event graph is consistent with the observed waiters: if one or more per-person `meal_window_closed` failures occur, exactly one dinner `meal_service_window_closed` event exists at that boundary, every such failure links through `causal_event_sequence` to it, and each person's `ACTIVITY_OUTCOME` evidence still refers to their own failure event. If no qualifying waiter/failure exists, zero shared close events is consistent with the engine path. Any emitted dinner close event must be unique, and no successfully served guest may be failed by the close. PR #214 defines the causal link when the shared close is emitted.

Zero dinner orders can still satisfy window observation if simulation reaches and processes sim `79200` and the other terminality checks hold; the engine may emit no shared close event when nobody is waiting. Report zero throughput explicitly. If the run stops before sim `79200`, classify the arm as incomplete even if the engine status says complete. If work remains at exclusive sim `82800`, pause there and classify incomplete. Continue after `79200` only to finish dinner work already created and release its claims; stop sooner when that work is terminal. Do not continue past `82800` or create a replacement run under this JIT.

Stop and preserve evidence on source/schema/profile/config drift, wrong run identity, malformed or stale request, context violation, uncertain provider result, repeated same-owner input without relevant state change, stuck/no-progress boundary, order/claim/cohort inconsistency, duplicate/partial assignment, task-slot over-allocation, claimed kitchen task without its linked activity, duplicate preparation, or a terminal meal claim that remains active. A pending order is an assignment anomaly only after a suitable same-location cook task's `PREPARATION_STARTED` boundary has settled, `advance_run` has handled that boundary, and that task had a free slot; earlier pending demand or unavailable capacity is expected transitional/capacity waiting under PR #196's characterization. Also stop if there is more than one dinner close event, if a failure cannot link to the single shared close as specified, or if the close causal graph conflicts in run, time, window, actors, or sequence. Do not create a duplicate close event to repair missing evidence.

A high wait, unanswered invitation, no eligible invitation, no accepted cohort, or no joined party alone is an observation, not automatically a defect. Do not force a cohort. Report the actual funnel and limit any shared-party claim to a naturally accepted cohort with persisted seating and meal outcomes.

## Hard budgets and wall-cap rationale

- Maximum actual provider attempts for this run: `4,500` across System One, Jev, Qwen, OpenRouter, failures and internal retries.
- Maximum Stage 1 attempt group: `22,500` including all prior and stopped runs. Latest handoff aggregate in the plan context is `1,230` attempts, leaving `21,270`; execution preflight must refresh from authorized aggregate receipts only, never by querying Run2. Use the smaller of the per-run cap and reconciled group remainder. If the aggregate is inconsistent, stop before provisioning.
- Maximum simulated time: exclusive sim `82800`.
- Maximum wall time: `1,200 minutes` (20 hours), starting when isolated project setup begins and ending after aggregate capture/review. This includes setup, migrations, normal provider latency/queues, recovery, pauses, aggregate review, and handoff. No extension or replacement arm is allowed by this JIT.

The previous run advanced from sim `64800` to `70910` before its 360-minute setup-to-closeout cap, a net 6,110 simulated seconds or roughly 17 simulated seconds per wall minute. Linear extrapolation from that observed, end-to-end rate estimates about 848 wall minutes to dinner close (`14,400 / 17`) and about 1,059 minutes to the exclusive 23:00 cap (`18,000 / 17`). The 1,200-minute ceiling is therefore 2h21 beyond the estimated time to sim `82800`; unlike the prior 360-minute ceiling, it budgets for reaching dinner and for terminal work after close. This rate is a single-run planning estimate, not a performance guarantee. Runtime pace may vary with decisions, provider latency, restarts, and work volume. If this run does not meet the falsifiable criterion before any hard limit or stop condition, report an incomplete arm; do not extend the wall cap or claim success from simulated-time progress alone.

Whichever hard limit or stop condition occurs first ends the arm. Report actual attempt counts from persisted provider evidence, not decision claim counters. API operations are reported separately from provider attempts.

## Aggregate handoff and cleanup

Keep the public/reviewable handoff aggregate-only. Record the exact run/source/tree/schema/seed/inventory/schedule receipt, observed simulation interval, wall duration, final run status, decision and actual provider-attempt totals by provider/task class, orders by terminal outcome, proposal/invitation/response/cohort funnel, table claims and occupancy, wait durations, preparation/slot/serve counts and duration, cook-task/activity links, close-event count and causal links, claim releases, stop conditions, and whether each completion criterion passed. Do not copy raw packets, person identifiers, or private Evidence into public notes.

After reviewed aggregate handoff, stop the exact owned API and remove only this run's identity-verified Compose project and named volume within 24 hours using the repository helper. Verify the exact project containers, volume, network, and ports are absent. Preserve unrelated projects and the excluded Run2 resources. Do not retain the disposable project for future reference.

This JIT is not execution authorization. Execution requires this exact plan to pass fresh owner-owned review, merge through the manager's PR queue, and a separate manager-issued execution goal. Before setup, refresh source/schema/profile pins and the attempt aggregate from permitted handoff receipts. If relevant source changed, stop and refresh/review the JIT first. No source or behavior implementation is part of this plan.
