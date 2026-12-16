# JIT: One fresh Candidate A dinner arm

- Status: proposed, plan-only. Refreshed against `main@d5d82df95690e74a62a0be9962148a713ac043f8` after PR #190 and earlier PRs #195-#198. PR #190 adds only the Stage 5 pre-service-wait JIT; it changes no runtime, Stage 1 or Stage 7 files. PR #195 changes the opt-in longitudinal-profiler command, its tests, and Stage 6 plans; this Stage 1 run uses the ordinary API path and does not invoke that profiler. No Stage 7 files changed from the earlier `40f54eb` base through this base. Runtime source pin for a future execution is this exact commit/tree `219921e62cc878d3168f18ad95a738576b141780`; refresh if any simulation, scenario, provider-catalog, or schema source changes before execution. A later documentation-only merge may change the checkout commit without changing this runtime pin; record both separately.
- Roadmap: Stage 1, restaurant seating and meal service.
- Related evidence and contracts: [Stage 1 roadmap](../../roadmaps/version-two/roadmap.md), [shifted dinner study](07a3d-shifted-dinner-table-study.md), [cook-start characterization JIT](07a3e-cook-task-next-boundary.md), [Stage 5 pre-service-wait JIT](05c-schedule-aware-pre-service-meal-wait.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), [schedule ADR](../../../docs/decisions/0043-per-run-schedules-and-observation-windows.md), [local simulation operations](../../skills/local-simulation-operations/SKILL.md), and [coordination guide](../../coordination/README.md).

## Decision and study question

The next useful step is one fresh Candidate A run, not a replay or continuation of the preserved Run2 and not a five-arm batch. Candidate A is `[2,2,2,4]` (10 seats). Use one new `Run` with a fresh seed `112613102`, on one new isolated worktree, one managed MySQL project, and one Django API. Do not create multiple environments or additional arms under this JIT.

The bounded question is: under the current dinner schedule and Candidate A inventory, what naturally occurs from the pre-dinner lead-in through dinner close and its short completion tail, including proposals/invitations, actual seating, meal preparation, serving, close outcomes, and release of table claims?

This adds at most one descriptive integrated trajectory. It can show whether a fresh run reaches and closes the planned dinner interval, capture the natural invitation-to-seating funnel if one occurs, and provide a complete service trace for this inventory. It cannot estimate an inventory effect, compare Candidate A with control or Candidates B-D, calibrate demand or choice behavior, establish production inventory, or establish calm-hotel acceptance. One run on a new seed is not a replication set. Do not combine the incomplete Run2 as a completed arm or treat its partial counts as a matched outcome.

The run does not test the proposed known-meal-time travel/wait behavior. That behavior is not implemented in this source pin; no order, seat, portion, or food may be created before service opens. Do not add pre-service waiting, synthetic party plans, invitations, Qwen tasks, or other behavior to create a desired observation. If no natural same-dinner invitation or accepted cohort occurs, record that limit rather than claiming shared-party use.

## Evidence basis and limits

- The owner card reports Candidate A Run2 stopped incomplete at sim `73854` / revision `1199`, with orders and kitchen work still pending. It also reports several earlier orders served, one ready/claimed order, three further pending orders, and a claimed kitchen task with a linked running kitchen activity but no preparation rows at that stop. This was an observation before another engine boundary, not proof that the cook-start path failed. Run2, its project, database and API are preserved and explicitly out of scope: do not open, query, resume, migrate, mutate or remove them.
- PR #196 is merged in `main@4f95bb6` and its characterization test is present in the current source. `MealServicePersistenceTests.test_new_cook_start_assigns_pending_orders_through_advance_run` drives the ordinary `advance_run` path and verifies that a `PREPARATION_STARTED` boundary assigns already-pending seated requests to distinct cook slots with FIFO and causal links. The focused test and 23-case `MealServicePersistenceTests` class passed; bypassing the start-event handler failed at the intended persisted-preparation assertion. PR #196 changes no production runtime behavior. This establishes the service-path characterization, not natural integrated dinner throughput.
- The card reports historical actual provider-attempt totals of Run1 `522` and Run2 `385`, group total `907`, with no Jev or Qwen attempts in those runs. Use `907` only as the latest aggregate planning baseline. Do not query Run2 to refresh it. At execution preflight, use the current owner-card/aggregate receipt; if the total is not reconcilable without touching Run2, stop before creating or advancing the new run.
- The current broad five-arm JIT remains useful as a later inventory-comparison design, but its execution is superseded for the immediate next step by this single-arm JIT. Its remaining arms are not authorized by this document.

## Exact run definition

Create exactly one fresh run record with:

```json
{
  "scenario": "storm_hotel",
  "person_count": 100,
  "seed": 112613102,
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

Breakfast and lunch use normal defaults. Bootstrap/live handoff remains 18:00 (`64800`); dinner is 20:00-22:00 (`72000`-`79200`); the early overnight cook break begins at dinner close; the observation end is an exclusive 23:00 boundary (`82800`). Run operations must name this exact run ID. Verify the returned seed, scenario, inventory, schedule, slot capacity and observation end before any resolve or advance. Do not mutate the run configuration, table rows, requests, decisions, or provider evidence after creation.

Use one new identity-verified worktree/project/database/API for this run only. The prior Stage1 project holding Run2 is not the project for this run. Do not create a second API, test database, arm, seed, or replacement run. Apply the repository's named worktree bootstrap/migration workflow and verify `schema: current` before run creation. Do not use broad Docker cleanup.

## Provider and readiness policy

Use the configured ordinary local-first provider path. Local D1/System One is primary for typed decisions; configured Jev fallback is allowed when the actual decision call needs it. A successful fallback is not by itself a stop condition. For every actual attempt, record provider/model, outcome, winner, duration and token usage when available; count failed attempts and internal retries. Reconcile persisted provider evidence before another run operation. Do not retry a request whose outcome is uncertain.

For any naturally required language task, local Qwen and its configured OpenRouter fallback are allowed under the repository's standing authorization. This scenario has no injected breakfast-report notice task on the inspected current source; do not synthesize one. If a Qwen task appears, verify its real task provenance and report those attempts separately from D1/Jev. Do not combine task classes into a generic provider count.

Immediately before each provider-capable resolve, verify the same run/revision and frozen request, exact packet fingerprint, tokenizer count plus the one-token reserve within the current effective context, schema health, exact approved model/profile/template/tokenizer, provider readiness, and current caller/maintenance status. The pinned System One profile is `d1:3b-v2-32768`, digest `b914d2c69dc5c8ab442dc7ebbdd53c3d0abaa2fdc8a1b8a4c4248be33c250ffa`, Ollama `0.40.21`, template SHA256 `b47201d762e02dcc447fe22f76d7375deb341d3f52714f2689b4c70e1de67a7e`, tokenizer revision `da1fe36a861f24690f27f622dca1d8688503d113`, tokenizer SHA256 `8096ecb9f54599d756c8de728a598a340bc1e43c0deb77ddd62456c38349fcee`, effective context `32768`, and output reserve `1`. System One must use the dedicated endpoint `http://127.0.0.1:11537` via the effective `SYSTEM_ONE_OLLAMA_BASE_URL`; verify the environment-resolved URL and readiness/profile at that exact endpoint before requests, and record the effective URL in the run receipt. If the URL is missing or differs, stop before any request rather than silently routing to another endpoint. Qwen remains on the separate `OLLAMA_BASE_URL` setting (current default `http://127.0.0.1:11434`); do not route System One through that Qwen endpoint. A cold model may load through its ordinary planned request; no synthetic warmup or special load lease is required. Allow one in-flight inference request from this session. Shared model use by another session is not itself a stop condition; stop for profile/model maintenance, endpoint failure, or a concrete request conflict. Do not change model aliases, endpoints, profiles, timeouts, or server settings as part of this run.

## Observation, success and stop boundaries

Advance/resolve normally from 18:00 and observe dinner 20:00-22:00. At each settled boundary reconcile run state, pending decisions, actual provider attempts, active orders/claims/preparations, slot ownership, arrivals, invitations and service events before the next operation.

The run meets its dinner-coverage objective only if it reaches the 22:00 service close and records terminal outcomes for all created dinner orders with no active table claim. Continue after 22:00 only for already-created dinner work and required claim release. Stop earlier once that work is terminal and all claims are released. If dinner work remains at the exclusive 23:00 observation cap, pause there and report an incomplete arm; do not continue past the cap under this JIT. If the run ends before sim `79200`, report no full dinner-window coverage even if the engine labels the run complete. Do not create a replacement run after any stop.

Stop the run immediately and preserve its evidence if any of these occur:

- schema/source/profile drift, unexpected runtime configuration, malformed or stale frozen request, context-limit violation, uncertain provider outcome, or an unresolved provider chain;
- a repeated same-owner decision with no decision-relevant state change, a stuck boundary, or other concrete no-progress pathology;
- an order without its valid active table/cohort claim, duplicate/partial cohort claim, nonmember seating, incorrect table inventory, or a claim that remains after its meal work is terminal;
- a claimed kitchen task without its linked activity, task/slot over-allocation, or duplicate preparation/assignment. A pending order is an assignment anomaly only if it remains uncovered after a suitable cook task's persisted `PREPARATION_STARTED` boundary has settled, `advance_run` has handled that event, and that task had a free same-location cook slot; pending demand before the boundary or without free slot capacity is expected transitional/capacity waiting, as characterized by PR #196;
- activity, assignment, preparation, serve, failure, close, or claim-release records that disagree on causal links or time. If the known shared-close causal link is still absent, record that traceability limitation without creating a duplicate close event; its absence alone is not a behavior failure;
- a request/provider failure that leaves the decision unresolved, fallback-chain failure, profile/settings change, resource exhaustion, process/data identity mismatch, or any hard attempt/wall/simulation-time budget.

A D1 transient failure followed by a successful configured Jev fallback is recorded as two provider attempts and may continue after reconciliation. A high wait or unanswered invitation alone is an observation, not automatically a defect. Preserve the arm and classify evidence before proposing any source change.

## Hard cost and time limits

- Maximum actual provider attempts for this run: `4,500`, including D1, Jev, Qwen, OpenRouter, failed requests and internal retries. Engine sole-option decisions with no provider attempt are not counted as provider calls. Report API operations separately.
- Maximum Stage1 dinner-study attempt group: `22,500`, including previously recorded stopped-run attempts. The latest card aggregate is `907`, leaving `21,593`; at the preflight, recompute only from authorized aggregate/card receipts and use the smaller of the per-run cap and reconciled group remainder. Do not query Run2 to recalculate.
- Maximum wall time: `360 minutes` from start of this run's isolated project setup through aggregate evidence capture and review. This is one fifth of the prior five-arm JIT's `1,800-minute` group limit. Provider queue time, restarts and closeout are included; no extension or replacement arm is allowed under this JIT.
- Maximum simulated observation: exclusive end `82800` (23:00). No explicit continuation beyond it under this JIT.

Whichever hard limit or stop condition is reached first ends this arm. These budgets bound the observation; they do not guarantee it will complete dinner. Stop and classify as incomplete rather than relaxing a limit.

## Aggregate evidence to retain

Keep the reviewable handoff aggregate-only. Record the exact run/source/schema/seed/inventory/schedule receipt, simulation interval, wall duration, end status, decision and provider-attempt totals by provider/task class, orders by terminal outcome, invitation/proposal/response/cohort counts, table claims and occupancy, wait durations, preparation/slot/serve counts and durations, cook-task links, service-close outcomes, claim releases, invariant/pathology stops, and whether the dinner-coverage objective passed. Keep raw packets, person identifiers and private evidence inside the owned run project only; do not copy them into the roadmap or public study report.

Separate individual dining from accepted shared-party evidence. Count a shared-party result only when a naturally formed accepted cohort reaches recorded seating and meal outcomes. If the run naturally presents no eligible proposal/recipient or no accepted cohort, report that actual funnel and do not force one. An arm with no cohort can still describe individual capacity/service behavior, but it cannot establish joined-two-top use.

## Dependency, cleanup and handoff

This plan PR is not run authorization. Next work clears only after this exact JIT passes fresh owner-owned review and merges through the manager's queue, followed by a separate manager-issued execution goal. Before that goal provisions its single project, refresh the runtime source/profile/schema pin against current main and re-review if any simulation/provider/schema source changed. If the later base changes only documentation, keep the pinned runtime tree explicit and report the new plan commit separately.

At the stop boundary, capture and review the aggregate while the owned project is available. After aggregate handoff, stop the owned API and remove only this run's identity-verified worktree Compose project and named volume within 24 hours using the repository helper; verify no matching project containers or volumes remain. Do not touch the preserved Run2 project, database, API or volume. Do not retain a disposable run project for future reference.

After the one-arm handoff, the manager must choose the next step. A full inventory conclusion needs a separately reviewed comparison plan that reconciles the control and candidates B-D, any incomplete arms, order effects and the seed strategy. PR #190's Stage 5 JIT now requires a merged, reviewed Stage 1 dinner/service contract and owner-reported Stage 1 closeout, plus Stage 3 owner confirmation of the packet seam, before its implementation. This proposed arm may contribute aggregate dinner/service evidence but cannot by itself claim Stage 1 closeout or clear Stage 5 implementation. It does not implement or evaluate the known-meal travel/wait mechanic.
