# JIT: Shifted dinner table inventory and party-sharing study

- Status: revised after the user direct instruction to minimize the study infrastructure. PR #158 merged at main@eefe83f; the plan branch is refreshed through Stage 3 plan-only PR #157 at main@2ac5872. This JIT uses one source-pinned worktree, one managed MySQL database, one Django API and five sequential Run records. It is not executable until this exact head passes fresh independent review and live preflight.
- Roadmap: Stage 1, restaurant seating and meal service
- Exact source pin: `main@39914209ea727eba183f6636b5edc72b82b00924`, tree `e293fdb172e92e97103585729f39cd5ff8f72978`. All arms use this same detached source, including Stage 2 PR #146's migration 0049/runtime changes. The plan-only merge that carries this JIT may advance `main` without changing the runtime source pin; report code SHA and JIT SHA separately.
- Purpose: compare the current `(2,4)` restaurant inventory with the four user-proposed inventories, and observe whether naturally proposed/accepted party meals use joined two-top tables during the same dinner
- Existing evidence: PR #119's reviewed 45-case synthetic sweep and PR #121's allocator mechanics are prior evidence, not integrated-run results. The previous isolated Stage 1 run group produced no dinner comparison: one control stopped before dinner after a local_unavailable attempt and successful retry; the four candidate arms were untouched at their opening boundary. Keep only that aggregate observation, already recorded in the coordination card, as context for the provider gate. No earlier run or database is a required input to this revised study; do not resume, import, or reuse its run state. The partial seed 112613101 pilot, Run 6 and Runs 1-5 are outside this new comparison.
- Supersedes for future runs: the earlier [integrated dinner study JIT](07a3d-integrated-dinner-table-study.md), whose 18:00-20:00 dinner treatment could not test same-dinner invitations. Keep that file as historical context; do not execute its old timing or provider pin.
- Related: [Stage 1 roadmap](../../../docs/v2/roadmap.md), [per-run schedule ADR](../../../docs/decisions/0043-per-run-schedules-and-observation-windows.md), [table-mix synthetic study](07a3d-dinner-table-mix-study.md), [shared-party allocator JIT](07a3d-shared-party-table-allocation.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), [local operations](../../skills/local-simulation-operations/SKILL.md)

## Study question and limits

The control remains `(2,4)`. Compare it with `(2,2,2,4)`, `(2,2,2,2,4)`, `(2,2,2,4,4)`, and `(2,2,2,2,4,4)`. Measure service throughput, waits, utilization, unused capacity, party invitations/responses, accepted cohort seating, and whether three-person parties actually use two joined two-tops. Keep the production default unchanged until repeated integrated evidence distinguishes the candidates.

The prior 18:00 run used dinner 18:00-20:00, so the proposal logic selected next-breakfast plans and could not show opt-in sharing at that dinner. PR #134 now persists run-specific schedules while preserving the 18:00 bootstrap/live handoff. For this study, start at 18:00 and move only dinner to 20:00-22:00. At the live start, dinner is a future service window, allowing the ordinary decision path to propose it. An invitation reaches only its named recipient; do not force a decision or wake the invitee. The recipient can accept or decline at their ordinary next decision before the plan opens at 20:00; unanswered invitations expire at opening. Measure the whole proposal-to-seating funnel. Do not create plans, invitations, meal orders or table claims by direct database mutation. A failure to form a natural accepted cohort is an evidence limitation, not permission to seed one.

This is a shifted-dinner treatment. It does not measure default 18:00 dinner behavior or calibrate natural hotel demand. It does not resume any preserved run, establish calm-hotel acceptance, select a production inventory, or require a 24-hour simulation horizon.

## Inventory arms

| Arm | Table capacities | Total seats |
| --- | --- | ---: |
| Control | `(2,4)` | 6 |
| Candidate A | `(2,2,2,4)` | 10 |
| Candidate B | `(2,2,2,2,4)` | 12 |
| Candidate C | `(2,2,2,4,4)` | 14 |
| Candidate D | `(2,2,2,2,4,4)` | 16 |

The 45-case synthetic sweep supports retaining all four candidates for this integrated comparison. Its mixed-cohort results remain constructed workload evidence and must not be described as observed hotel behavior.

## Single-database design

Each arm is a new Run record created by the existing run API in one fresh, isolated worktree/database. The source stores the schedule and meal settings on Run; table inventory is stored as RestaurantTable rows with a foreign key to that Run, and the run-detail/list API returns its capacities. Do not add a duplicate inventory field or mutate table rows after creation. Verify each returned run ID, its exact inventory and schedule before resolving it, and verify table claims remain scoped to that run. All run operations and aggregate queries must name the selected run ID explicitly; never operate on whichever run is latest.

The source audit at main@eefe83f, with these runtime paths unchanged through main@2ac5872, found no cross-run state coupling in scenario creation, run-scoped table allocation or persistence. Bootstrap randomness derives from the supplied seed and named/person-specific streams, not database primary keys. One comparability limitation remains: numeric Activity primary keys appear as opaque activity_id values in provider-visible decision packets, so sequential runs in one database will not have byte-identical packets even when seed and schedule match. Record arm creation/execution order, packet fingerprints and option counts without retaining packet contents. This one-seed group is exploratory; do not present it as a clean causal estimate. Any later paired seed extension should counterbalance arm order and assess ID/contention sensitivity.

## Run configuration

Use the run-creation API's persisted partial schedule override. Keep breakfast and lunch at their normal defaults; keep bootstrap and live handoff at 18:00; override dinner and the two overnight cooks' breaks as follows:

```json
{
  "scenario": "storm_hotel",
  "person_count": 100,
  "seed": 112613101,
  "provider": "system_one",
  "meal_slot_capacity": 4,
  "meal_preparation_seconds": 900,
  "restaurant_table_capacities": [2, 4],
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

Change only the seed and table list by arm. The resolved run detail must show dinner 20:00-22:00, cook breaks 22:00-23:00 and 23:00-24:00, observation end 23:00, four meal slots, 900-second prep and the exact inventory. Abort before decisions if any run differs. Confirm both overnight cooks are on shift through dinner and neither break overlaps service. The default schedule for all other runs remains unchanged.

The 23:00 observation end is exclusive. At the cap, the engine pauses without stepping events due exactly at 23:00. Unless an immediate stop condition or hard budget cap takes precedence, every run must process the 20:00 service opening and the 22:00 close, even if demand is zero or all dinner work became terminal earlier. Any run interrupted before processing the close must be preserved and reported incomplete; it does not satisfy the dinner-window coverage requirement. After processing the close, stop if all dinner work is terminal and no table claim remains; otherwise continue only until work is terminal or the exclusive 23:00 cap. If the cap is reached with outstanding dinner work, preserve the paused run and report it incomplete; do not advance into the next breakfast as part of this comparison. Explicit continuation remains available through the API but is outside this study's run horizon.

## Design and execution stages

1. **Refresh and provision one environment.** The runtime source is pinned to main@39914209ea727eba183f6636b5edc72b82b00924 / tree e293fdb172e92e97103585729f39cd5ff8f72978. Current main@2ac587295d6bbece9977461fb4059be8856409b9 includes Stage 3 plan-only PR #157, plan-only PR #158 and the additive read-only decision_input_signals from PR #155; these do not change run inputs, frozen packets, provider calls, engine transitions or persistence. Inspect later runtime commits; a change to provider behavior/configuration, schema/migrations, decision generation/application or engine state/time transitions requires refreshing and re-reviewing the source pin. Provision exactly one new study worktree at C:\Users\hbart\.codex\worktrees\dinner-table-mix-112613101-single-db-39914209\survival-simulator, one managed project-scoped MySQL database and one Django API from the pinned source using tools/run.py. Start with no Run records and schema current through migration 0049. Do not use five per-arm worktrees, APIs, databases, Compose projects, networks or volumes. The earlier setup attempt at the control-replacement path created no container, volume, network or run and is not a study database; do not mistake its starting marker for a ready environment. Before provisioning this study, retire only the superseded Stage 1 dinner-project databases after the coordination owner verifies no process/request or other active owner; use the managed helper and remove their exact owned volumes. The aggregate cold-timeout observation remains in the coordination card, so no prior run data is needed. Leave unrelated Run 1-6 and other-session projects untouched. Do not reuse any earlier Stage 1 database or run state.
2. **Create and run the five arms sequentially.** In the one API/database, create one run through POST /api/runs/, verify the returned run ID and persisted configuration, then resolve/advance only that ID until the JIT dinner stop condition. Use fixed order Control, A, B, C, D; do not create a later arm until the previous run has reached the close/terminal state or stopped incomplete and its aggregate has been captured. For every arm use seed 112613101, scenario storm_hotel, 100 people, System One, four meal slots, 900-second prep, the common schedule from Run configuration and that arm's table list. The inventories are Control (2,4); A (2,2,2,4); B (2,2,2,2,4); C (2,2,2,4,4); D (2,2,2,2,4,4). Verify the run-detail inventory array and RestaurantTable rows keyed by its run ID; no direct database writes. Before each provider-capable operation verify selected run detail, schedule, inventory, bootstrap summary and provider readiness. For a multi-option frozen boundary require the exact pinned alias and digest resident on 127.0.0.1:11537; if absent, wait for an ordinary coordinated request and recheck. Never warm-load with a synthetic request. If an unexpected notice/Qwen path appears, stop and preserve rather than allowing Qwen load or hosted fallback. Require fallback_ready=false, pinned profiles and hosted-key absence. Any failed attempt, unresolved request, eviction or profile drift stops the group.
3. **Live monitoring.** One session-level coordinator owns the single API and five run IDs. Only one run is advanced at a time; serialize every provider-capable /resolve/ and /advance/ operation, and wait until its requests settle before the next operation. Other sessions may share the resident model under the shared policy; no global request lock is required. At each boundary inspect option counts and decision reasons, provider-attempt outcomes, engine events, meal plans/invitations, orders, claims, cook slots and event times. Reconcile attempts with applied outcomes. Keep private packets and raw rows local; publish reviewed aggregates only.
4. **Close the group and clean up promptly.** After each arm reaches the 22:00 close with terminal dinner work, or stops incomplete, capture its run ID and aggregate evidence outside the database. Do not create another seed under this JIT. After all five arms are terminal/stopped and paired review is complete, stop the single API and remove only the exact verified study Compose project and named DB volume using the managed worktree helper, no later than 24 hours after group closeout. Retain the reviewed aggregate summary, arm order, source/profile metadata and limitations in the scratch study folder and coordination card; do not retain packet contents or leave the run DB indefinitely for future reference. If a concrete pathology is found, preserve it long enough to classify and capture the needed aggregate, then clean it under the same 24-hour limit.

## Provider gate

Stage 3 profile PR #143 merged the verified serving profile and endpoint split. The exact System One defaults in the pinned source are `SYSTEM_ONE_OLLAMA_BASE_URL=http://127.0.0.1:11537`, Ollama `0.40.21`, model `d1:3b-v2-32768`, digest `b914d2c69dc5c8ab442dc7ebbdd53c3d0abaa2fdc8a1b8a4c4248be33c250ffa`, System One template SHA256 `b47201d762e02dcc447fe22f76d7375deb341d3f52714f2689b4c70e1de67a7e`, tokenizer revision `da1fe36a861f24690f27f622dca1d8688503d113`, tokenizer SHA256 `8096ecb9f54599d756c8de728a598a340bc1e43c0deb77ddd62456c38349fcee`, context `32768`, output reserve `1` (usable prompt maximum `32767`), 10-second per-attempt timeout, and at most two attempts. This JIT does not change that provider profile. Before any request, verify these exact values from live metadata/readiness, including tokenizer file SHA, and record the actual per-run settings and largest dinner packet token count. Require the largest expected dinner packet to fit the usable prompt maximum. The original control's first cold-load attempt produced `local_unavailable` before a retry answered; the run was stopped and preserved. Therefore, immediately before each provider-capable `/resolve/` operation, require the exact alias and digest to be resident on `11537`. If not resident, wait for another coordinated session's ordinary request and recheck. If eviction or profile drift is observed, stop and preserve; do not perform model maintenance while provider requests may be active. Do not let this study trigger a cold load. No generic warm-up request is allowed. The exact source pin remains mandatory.

Run advances can invoke a second local provider path when a guest-notice posting or board-read activity completes. `world.services.advance_run` calls `generate_notice` or `interpret_notice`; `world.communication._generate_with_fallback` sends these requests to generic `OLLAMA_BASE_URL` using `qwen3.5:4b` via `/api/generate`. The System One path is separate: typed choice requests and readiness use `SYSTEM_ONE_OLLAMA_BASE_URL` (default `http://127.0.0.1:11537`). Local Qwen failure can attempt OpenRouter; `fallback_ready=false` for System One does not disable notice fallback. Before a run, pin the actual Qwen endpoint/version/model digest and generation settings, and verify the run process has no OpenRouter credential or other route to hosted fallback. Count notice-provider attempts/outcomes separately from System One decisions. A failure, unexpected model/provider, or unreviewed profile stops and preserves the affected run. Do not send a synthetic Qwen request to warm the model. The `storm_hotel` study path has no natural Qwen notice activity; if any appears unexpectedly, stop before advancing rather than allowing a cold Qwen load or hosted fallback. Do not create notice tasks or board reads to force this path.

Concurrent sessions may share resident models under the shared policy: no global request lock, at most one provider-triggering request in flight per active session, one temporary load owner per model only if neither endpoint has that exact model resident, and no profile/server changes while requests may be active. Verify both endpoints, both relevant model identities/residency states, hosted-key absence and current resource ownership immediately before the first request. No hosted fallback, explicit reload/unload, endpoint switch, context change or tokenizer change is authorized during a seed group. Any such change stops the group and requires a fresh profile/JIT review.

## Evidence and comparison

For each run, record the run ID, seed and arm, code and schema revisions, creation/execution order, exact resolved schedule and RestaurantTable rows, bootstrap meal outcomes, aggregate 18:00 guest needs and locations, System One and notice-provider identities/readiness, per-provider call/fallback counts, simulation interval, wall duration, packet fingerprints/option counts, Activity ID ranges and persisted row counts. Keep raw packets and person-identifying rows inside the active DB only.

Report by arm and pair:

- meal orders admitted, prepared, served, cancelled, failed, and still active at 22:00 and 23:00;
- guests/parties seated, unseated or expired; mean/p95/max seat wait and meal-preparation wait;
- diner-seat utilization and table-count utilization separately, per-table occupied time, claims and release time;
- free capacity that could not fit each waiting cohort, without counting unused seats inside an occupied table as stranded;
- party plans proposed, invitations sent, accepted, declined, unanswered, frozen cohorts, three-person joins, and actual joined-two-top use;
- provider calls, engine sole-option outcomes, fallbacks, failures, context checks, repeated/no-progress symptoms and any stop reason.

Invitation/response/cohort metrics are actual same-dinner evidence only when they lead to a frozen accepted cohort and recorded seating/meal outcomes. Keep unaccepted proposals, next-window invitations, synthetic cohort cases, and individual dining distinct. A no-join result can still inform inventory capacity but cannot establish that mixed-size parties use joined two-tops.

## Budgets and stop conditions

The previous partial run rate was approximately 12.3 System One decision attempts per simulated minute and 16.2 per wall-clock minute. The 18:00-23:00 interval is 300 simulated minutes, or about 3,690 System One decision attempts/run at that earlier rate. Set a hard cap of 4,500 provider attempts per run and 22,500 for this five-arm group. Count every actual provider attempt, including internal retries and failed attempts, against both caps; separately report API operations and attempts. Include attempts from the stopped original control in the group total. Count each Qwen notice generation or interpretation attempt once; no hosted fallback is allowed, and any attempted fallback is an immediate stop condition. Keep System One and Qwen counts reported separately. Set a 1,800-minute wall-clock cap for the group, including provider queueing and replacement setup. These are bounded operational limits derived from one partial decision run, not completion guarantees. Stop and preserve if a cap is reached. Measure actual throughput and revise budgets before any later seed group.

Stop the affected run immediately and preserve it on:

- any failed provider attempt, even when a later internal retry answers; context/choice-limit failure, invalid response, fallback attempt, profile drift, timeout or unresolved request;
- repeated same-owner decisions with no decision-relevant state change, a stuck frozen boundary or another concrete no-progress pathology;
- a meal order without its valid active table claim, duplicate/partial cohort claim, nonmember seating, claim not released after all cohort EAT activities terminate, or incorrect inventory;
- cook-task capacity over-allocation, a claimed kitchen task without its linked activity, or an uncovered pending order despite available same-location cook capacity;
- a paused/capped run that crosses 23:00, applies an exact-end event before continuation, duplicates an event on continuation, or produces an event timestamp inconsistent with its activity;
- database/project identity mismatch, schema drift, replay/recovery mismatch, a request/load conflict within this session, unexpected model eviction or duplicate load, profile/settings drift, or measured VRAM exhaustion; another session using the same resident model under the shared request policy is not a stop condition.

Stop early to investigate a concrete pathology; do not keep running merely to reach the cap. A high wait or expiration count alone is an observation, not automatically an engine failure. Preserve the run before code changes and classify its evidence. Never edit frozen decisions or mutate database rows to create a desired party or outcome.

## Not authorized by this plan

This document is an execution-plan draft, not run authorization. It does not authorize a provider request until this exact revision passes independent review and live preflight confirms the pinned source/profile, exact model residency, no hosted fallback, current resource ownership and one-DB run configuration. It does not authorize resuming, importing or reusing any prior run/database; creating more than the five planned Run records; a second seed group; changing provider timeout/profile, default schedules or production inventory; inference during profile maintenance; or hosted fallback. If any of the five fresh runs stops, capture the bounded evidence and stop the group; do not replace that arm or continue to another seed without a separately reviewed JIT.
