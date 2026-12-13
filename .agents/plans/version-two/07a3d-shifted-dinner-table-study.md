# JIT: Shifted dinner table inventory and party-sharing study

- Status: the original execution JIT merged in PR #145 and passed independent exact-head review. This amendment preserves its runtime source pin and stop-on-provider-failure rule. It adds a bounded replacement-control procedure after the first control stopped before dinner, and requires the exact model to be resident before a provider-triggering request. It is not executable until it passes fresh independent exact-head review and live preflight.
- Roadmap: Stage 1, restaurant seating and meal service
- Exact source pin: `main@39914209ea727eba183f6636b5edc72b82b00924`, tree `e293fdb172e92e97103585729f39cd5ff8f72978`. All arms use this same detached source, including Stage 2 PR #146's migration 0049/runtime changes. The plan-only merge that carries this JIT may advance `main` without changing the runtime source pin; report code SHA and JIT SHA separately.
- Purpose: compare the current `(2,4)` restaurant inventory with the four user-proposed inventories, and observe whether naturally proposed/accepted party meals use joined two-top tables during the same dinner
- Existing evidence: PR #119's reviewed 45-case synthetic sweep and PR #121's allocator mechanics are prior evidence, not integrated-run results. Preserve the original control stopped before dinner and the four untouched opening runs; their current state is in the Stage 1 coordination card. Preserve the partial seed `112613101` runs, Run 6 and Runs 1-5. Use only fresh worktrees, databases and runs for any replacement.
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

1. **Refresh and preflight.** Stage 3 profile PR #143 and Stage 2 runtime/migration PR #146 are merged. This JIT pins code at `main@39914209ea727eba183f6636b5edc72b82b00924` / tree `e293fdb172e92e97103585729f39cd5ff8f72978`. Current `main@2195b3e0cc64a179a4e17dd60c4f5422b43ebfa1` includes PR #155's additive, read-only `decision_input_signals` in `world/services.py::serialize_run`; it does not change frozen packets, provider calls, engine transitions, persistence or run inputs. The study worktrees remain pinned to 3991420 and do not depend on that later UI signal. Other commits after the pin are documentation or UI changes. Pass fresh independent exact-head review before further provider/run work. Verify the pinned commit is an ancestor of current `main` and inspect later commits; any change to provider behavior/configuration, schema/migrations, decision generation/application or engine state/time transitions after the pin requires refreshing and re-reviewing this JIT. Docs-only and read-only UI/serialization merges do not alter the source pin. Keep the four already-provisioned A-D worktrees and their untouched opening runs. Preserve the original control worktree/database/run in its paused state; never resume or reuse it. Create one new, uniquely named control replacement worktree/database/run detached at the same pinned SHA/tree, using the same seed and schedule. Verify `/api/health/` reports `schema: current`, and each project's database identity is unique. Never reuse, migrate, import or resume an earlier study/proof database. Preserve all run artifacts.
2. **Complete the first paired seed group.** Use the fresh control replacement plus the four untouched A-D runs, all with seed `112613101`, in the order control replacement/A/B/C/D. The replacement path must be unique, for example `C:\Users\hbart\.codex\worktrees\dinner-table-mix-112613101-control-replacement-shifted-dinner-<pinned-sha>\survival-simulator`. Before each provider-capable API operation, verify run detail, schedule, inventory, bootstrap summary and provider readiness for the selected run. If its frozen boundary includes any decision with more than one eligible option, require the exact pinned alias and digest to be resident on `127.0.0.1:11537` before calling `/resolve/`; if it is absent, wait for an ordinary call from another coordinated session and recheck. When every decision has a single option, the normal resolver may apply them without a provider call, but the study must not trigger a cold model load. Before `/advance/`, verify no guest-notice posting or board-read provider work is pending; the pinned `storm_hotel` scenario has no natural Qwen path. If such work appears unexpectedly, stop and preserve rather than allowing a cold Qwen load or hosted fallback. Do not use a synthetic warm-up or manually load/unload either model. Require `fallback_ready=false` and the exact serving profiles. If setup fails, preserve the failed worktree/volume and use a new unique retry path; do not reuse a partial database. During an operation, any eviction, profile drift, failed attempt or unresolved request is an immediate stop.
3. **Live monitoring.** One session-level coordinator owns all five runs. It may keep the isolated APIs available concurrently, but must serialize every provider-capable `/resolve/` and `/advance/` call across the five arms: do not dispatch a provider-capable call for another run until the preceding call has settled and its provider attempts are no longer in flight. Do not use parallel run workers. This makes the session-wide one-outstanding-provider-request limit enforceable while allowing other sessions to share the same resident model under the shared policy. Resolve ordinary frozen decisions through the run API only. At every boundary, inspect packet option counts and decision reasons, provider-attempt outcomes, new engine events, meal plans/invitations, meal orders, active table claims, cook task slots and event times. Reconcile provider attempts and applied outcomes. Keep private packets and raw database contents local; publish only reviewed aggregate summaries.
4. **Checkpoint before another seed.** Once the first five runs settle or stop, release this session's request activity and review the paired results, pathology signals, actual throughput, model contention, and profile. Do not create seeds `112613102` or `112613103` under this JIT without a refreshed, independently reviewed extension based on the first group. Retain the existing partial seed-112613101 pilot separately and unchanged.

## Provider gate

Stage 3 profile PR #143 merged the verified serving profile and endpoint split. The exact System One defaults in the pinned source are `SYSTEM_ONE_OLLAMA_BASE_URL=http://127.0.0.1:11537`, Ollama `0.40.21`, model `d1:3b-v2-32768`, digest `b914d2c69dc5c8ab442dc7ebbdd53c3d0abaa2fdc8a1b8a4c4248be33c250ffa`, System One template SHA256 `b47201d762e02dcc447fe22f76d7375deb341d3f52714f2689b4c70e1de67a7e`, tokenizer revision `da1fe36a861f24690f27f622dca1d8688503d113`, tokenizer SHA256 `8096ecb9f54599d756c8de728a598a340bc1e43c0deb77ddd62456c38349fcee`, context `32768`, output reserve `1` (usable prompt maximum `32767`), 10-second per-attempt timeout, and at most two attempts. This JIT does not change that provider profile. Before any request, verify these exact values from live metadata/readiness, including tokenizer file SHA, and record the actual per-run settings and largest dinner packet token count. Require the largest expected dinner packet to fit the usable prompt maximum. The original control's first cold-load attempt produced `local_unavailable` before a retry answered; the run was stopped and preserved. Therefore, immediately before each provider-capable `/resolve/` operation, require the exact alias and digest to be resident on `11537`. If not resident, wait for another coordinated session's ordinary request and recheck. If eviction or profile drift is observed, stop and preserve; do not perform model maintenance while provider requests may be active. Do not let this study trigger a cold load. No generic warm-up request is allowed. The exact source pin remains mandatory.

Run advances can invoke a second local provider path when a guest-notice posting or board-read activity completes. `world.services.advance_run` calls `generate_notice` or `interpret_notice`; `world.communication._generate_with_fallback` sends these requests to generic `OLLAMA_BASE_URL` using `qwen3.5:4b` via `/api/generate`. The System One path is separate: typed choice requests and readiness use `SYSTEM_ONE_OLLAMA_BASE_URL` (default `http://127.0.0.1:11537`). Local Qwen failure can attempt OpenRouter; `fallback_ready=false` for System One does not disable notice fallback. Before a run, pin the actual Qwen endpoint/version/model digest and generation settings, and verify the run process has no OpenRouter credential or other route to hosted fallback. Count notice-provider attempts/outcomes separately from System One decisions. A failure, unexpected model/provider, or unreviewed profile stops and preserves the affected run. Do not send a synthetic Qwen request to warm the model. The `storm_hotel` study path has no natural Qwen notice activity; if any appears unexpectedly, stop before advancing rather than allowing a cold Qwen load or hosted fallback. Do not create notice tasks or board reads to force this path.

Concurrent sessions may share resident models under the shared policy: no global request lock, at most one provider-triggering request in flight per active session, one temporary load owner per model only if neither endpoint has that exact model resident, and no profile/server changes while requests may be active. Verify both endpoints, both relevant model identities/residency states, hosted-key absence and current resource ownership immediately before the first request. No hosted fallback, explicit reload/unload, endpoint switch, context change or tokenizer change is authorized during a seed group. Any such change stops the group and requires a fresh profile/JIT review.

## Evidence and comparison

For each run, record the run/seed/arm, code and schema revisions, exact resolved schedule, table rows, bootstrap meal outcomes, aggregate 18:00 guest needs and locations, System One and notice-provider identities/readiness, per-provider call/fallback counts, simulation interval, wall duration and persisted row counts.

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

This document is an execution-plan draft, not run authorization. It does not authorize a provider request until the exact refreshed plan passes independent review and live preflight confirms the pinned source/profile, exact model residency, no hosted fallback, current resource ownership, and run configurations. It does not authorize resuming the stopped control, using any stopped run as a replacement, changing the provider timeout or other profile setting, modifying the default schedule or restaurant inventory, inference during profile maintenance, a second seed group, or hosted fallback. If the replacement control or any A-D arm stops, preserve it and stop the group; do not make another replacement without a separately reviewed plan update.
