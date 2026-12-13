# JIT: Shifted dinner table inventory and party-sharing study

- Status: Provider-path amendment pending independent review; PR #136's prior plan review passed, but this revision is not executable until the provider profile gate below is resolved and this plan is refreshed and re-reviewed
- Roadmap: Stage 1, restaurant seating and meal service
- Provisional code candidate: `main@4dfc928463c76758c5026c7c6cb88e0c4db961b3`, tree `af67ec63090305aad166518c127a00b6271b3490`; this is not the execution pin. After the provider-profile PR merges, refresh this JIT and record one exact reviewed source SHA and tree for all arms.
- Purpose: compare the current `(2,4)` restaurant inventory with the four user-proposed inventories, and observe whether naturally proposed/accepted party meals use joined two-top tables during the same dinner
- Existing evidence: PR #119's reviewed 45-case synthetic sweep and PR #121's allocator mechanics are prior evidence, not integrated-run results. The partial seed `112613101` runs, Run 6 and Runs 1-5 remain preserved. Use only fresh worktrees, databases and runs.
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

The 23:00 observation end is exclusive. At the cap, the engine pauses without stepping events due exactly at 23:00. Advance through the 20:00 service opening and 22:00 close even if demand is zero; after the window opens, finish earlier only when all dinner work is terminal and no table claim remains. If the cap is reached with outstanding dinner work, preserve the paused run and report it incomplete; do not advance into the next breakfast as part of this comparison. Explicit continuation remains available through the API but is outside this study's run horizon.

## Design and execution stages

1. **Refresh and preflight.** After the provider-profile PR merges, refresh this JIT against one exact `main` commit/tree and pass fresh independent review. Record that SHA/tree in the JIT before provisioning. Create all five source worktrees detached at that exact reviewed SHA; verify each reports the same code SHA/tree. If `main` or the runtime source changes between arms, stop before another provider request and refresh/review the code pin. Read the shared resource ledger and owner cards, and inspect each worktree's health/schema and unique project/database identity. Use a new worktree/database/Compose project per run. Never reuse, migrate, import or resume an earlier study/proof database. Preserve all new run artifacts after execution.
2. **First paired seed group.** Create one fresh run for each of the five arms using seed `112613101`, in the order control/A/B/C/D. Use unique worktree paths matching `C:\Users\hbart\.codex\worktrees\dinner-table-mix-112613101-<arm>-shifted-dinner-<pinned-sha>\survival-simulator`. In each worktree, run `python tools/run.py install-deps --apply`, then `python tools/run.py worktree-setup --apply`; retain its generated `.env` and ownership marker. Verify `/api/health/` reports `schema: current` and the expected project/database identity before creating a run. Before any provider call, verify run detail, schedule, inventory, bootstrap summary and provider readiness for all five. Start no inference until the unresolved profile gate below is satisfied. If setup fails, preserve the failed worktree/volume and use a new unique retry path; do not reuse a partial database.
3. **Live monitoring.** Resolve ordinary frozen decisions through the run API only. At every boundary, inspect packet option counts and decision reasons, provider-attempt outcomes, new engine events, meal plans/invitations, meal orders, active table claims, cook task slots and event times. Reconcile provider attempts and applied outcomes. Keep private packets and raw database contents local; publish only reviewed aggregate summaries.
4. **Checkpoint before another seed.** Once the first five runs settle or stop, release this session's request activity and review the paired results, pathology signals, actual throughput, model contention, and profile. Do not create seeds `112613102` or `112613103` under this JIT without a refreshed, independently reviewed extension based on the first group. Retain the existing partial seed-112613101 pilot separately and unchanged.

## Provider gate

The previous integrated JIT pins `d1:3b` at context 16,384. Stage 3 has identified one 16,620-token choice that exceeds that profile and is integrating a `d1:3b-v2-32768` profile. This study must not infer from an over-limit or unreviewed profile. The code candidate above has no provider-catalog change. Before execution, refresh this plan after the profile decision reaches main and record the exact current System One identity: endpoint, Ollama version, model alias and digest, template, effective context, tokenizer path and SHA, request/parallelism settings, fallback readiness, and measured packet-token preflight. Require the profile to fit the largest expected dinner packet; no generic warm-up request is allowed. The first ordinary `/v1/systemone` request may load the model only under the shared resource policy.

Run advances can invoke a second local provider path when a guest-notice posting or board-read activity completes. `world.services.advance_run` calls `generate_notice` or `interpret_notice`; `world.communication._generate_with_fallback` sends these requests to the configured `OLLAMA_BASE_URL` using `qwen3.5:4b` via `/api/generate`. On local failure that helper can attempt OpenRouter. The System One `fallback_ready=false` check does not disable notice-provider fallback. Stage 3's profile integration changes only the System One catalog/profile; it leaves `OLLAMA_BASE_URL`, `world/communication.py` and notice behavior unchanged. Stage 3's run configuration pins System One to endpoint `11537`; this dinner JIT must independently pin that endpoint and record the actual `OLLAMA_BASE_URL` used for notices. The refreshed JIT must also pin and preflight the notice path: exact endpoint/version/model digest and local generation settings, plus verification that the run process has no OpenRouter credential or other route to hosted fallback. Count notice-provider attempts and outcomes separately from System One decisions. A failure, unexpected model/provider, or unreviewed profile stops and preserves the affected run. Do not send a synthetic notice request just to warm Qwen; before a genuine notice request, use a matching resident model if present and permit a load only through the ordinary request under the shared model policy. The study must not create notice tasks or board reads to force this path.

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

The previous partial run rate was approximately 12.3 decision attempts per simulated minute and 16.2 per wall-clock minute. The 18:00-23:00 interval is 300 simulated minutes, or about 3,690 attempts/run at that earlier rate. Set a hard cap of 4,500 provider attempts per run and 22,500 for the first five-arm group. Set a 1,800-minute wall-clock cap for that group, including provider queueing. These are bounded operational limits derived from one partial run, not completion guarantees. Stop and preserve if a cap is reached. Measure actual throughput and revise budgets before any later seed group.

Stop the affected run immediately and preserve it on:

- provider failure, context/choice-limit failure, invalid response, fallback attempt, profile drift, timeout or unresolved request;
- repeated same-owner decisions with no decision-relevant state change, a stuck frozen boundary or another concrete no-progress pathology;
- a meal order without its valid active table claim, duplicate/partial cohort claim, nonmember seating, claim not released after all cohort EAT activities terminate, or incorrect inventory;
- cook-task capacity over-allocation, a claimed kitchen task without its linked activity, or an uncovered pending order despite available same-location cook capacity;
- a paused/capped run that crosses 23:00, applies an exact-end event before continuation, duplicates an event on continuation, or produces an event timestamp inconsistent with its activity;
- database/project identity mismatch, schema drift, replay/recovery mismatch, another session needing the shared resource, or any uncertainty about provider or run custody.

Stop early to investigate a concrete pathology; do not keep running merely to reach the cap. A high wait or expiration count alone is an observation, not automatically an engine failure. Preserve the run before code changes and classify its evidence. Never edit frozen decisions or mutate database rows to create a desired party or outcome.

## Not authorized by this plan

This document is an execution-plan draft, not run authorization. It does not authorize a provider request until the provider gate is resolved and the exact refreshed plan passes independent review. It does not authorize modifying the default schedule or restaurant inventory, using preserved runs/databases, inference during profile maintenance, a second seed group, or hosted fallback.
