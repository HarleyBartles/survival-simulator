# Stage 7a.3c.3: Fresh main proof after current engine fixes

Simulation-behavior baseline for the next proof: `main@60da05fdce6417bb8981f6d48c009744745e521d`, including PR #112's pressure-deferral option-assembly fix and PR #115's same-boundary restaurant-table persistence fix. PR #115 merged after fresh exact-head review; it releases completed cohort claims before persisting newly assigned same-boundary claims while retaining the unique constraint. PR #109 fixed provider serialization for party-meal typed options. PR #100 resolves deterministic singleton choices in the engine without provider calls. PR #104 fixed voluntary-offer application and added warning-only exact-repeat diagnostics. PR #107 fixes the empty-provider-evidence person panel. Record the exact source SHA used by the new run, and re-review if any later change affects simulation behavior or run interpretation.

## Goal

Establish whether current `main` can complete and recover a fresh simulated 24-hour hotel run after PR #104, while recording provider choices, decision patterns and engine outcomes well enough to detect a recurrence or a new pathology. The run is a diagnostic proof, not calm-hotel acceptance or behavioral calibration.

## Frozen findings and non-goals

- The preserved Run 2 (seed `846320131`, old code `d9c9ad7`) reached sim time `151200` but did not settle its last boundary. It remains paused and unchanged as failed/incomplete evidence.
- A fresh post-loop-fix attempt was created on `main@22dc4a36` as isolated Run 2, seed `846320134`, at sim `64800`. Its first boundary failed before application: `build_decision_body` treated a typed `PartyMealProposalOption` as an activity and accessed its missing `setting` field, returning HTTP 500. The run remains preserved at sim `64800`, revision `0`, with 34 answered decisions, 65 pending and one stale claim. Do not resume it or call it a proof. The failed decision reached no provider network request; the API's summed `attempt_count` is resolution claims, not provider HTTP attempts. PR #109 later fixed the serializer defect and merged at `6e0ed75`; Run 5 is the new isolated attempt after the additional PR #112 and #115 fixes. See the [typed option fix plan](07a3c3c-decision-option-provider-contract.md) and [refreshed Run 5 proof JIT](07a3c3-main-proof-rerun.md).
- Run 3 (seed `846320135`) was created in isolated DB `survival_simulator_main_proof_20261213_run3` and Compose project `survival-main-proof-20261213-r3` against `main@f5aadee`. It reached sim `65394`, revision `223`, then packet construction failed with the pressure-deferral exactly-two-choices validator. The failed advance made no state change and produced no provider call. PR #112 now fixes the demonstrated option-ordering class. Run 3 is preserved as failed/incomplete and must never be resumed or reused.
- PR #112 merged at `e02008db4eb87ffe4465db787e9ad3947f188126`. A focused failure-first regression reproduced the packet-validation error before the fix; after the fix the regression and all 51 `DriveDrivenOptionsTests` passed, and an independent exact-head review passed. This corrects the option-construction failure; it does not establish that all Run 3 behavior was pathological or that a fresh 24-hour run will complete.
- Run 4 (seed `846320136`, detached source `e182554`, isolated DB `survival_simulator_main_proof_20261213_run4`) stopped at sim `66300`/18:25, revision `451`, after `advance` returned HTTP 500 with duplicate active table claim `run=1, table-001` (`unique_active_run_restaurant_table_claim`) during `RestaurantTableClaim.get_or_create`. The run is paused and preserved as failed/incomplete; do not resume or reuse it. The failed transaction rolled back, so the exact SimPy event pair is not retained. The traceback, active saved meal claims and the engine's existing same-boundary table release/reuse test strongly support a persistence phase-order defect. The failure-first persistence regression reproduced the unique-claim violation on baseline. PR #115 merged at `60da05fdce6417bb8981f6d48c009744745e521d` after fresh exact-head PASS; its fix releases completed cohort claims before persisting newly assigned same-boundary claims while preserving the unique constraint.
- PR #109 merged at `6e0ed755019beef15f7ffdd7f84cf14e315b5764` after independent exact-head PASS. Its fix has focused test evidence and a documented broader-class run with two unrelated pre-provider/pre-serializer fixture/compatibility failures. The failed Run 2 above remains preserved and is not suitable for retry, even though the source defect is fixed. Use a new unique database, Compose project and run after independently reviewing this refreshed exact-head plan.
- A full read-only audit found 256 repeated same-owner, same-time packet/choice/conflict sequences at the endpoint. PR #104 fixed the confirmed mismatch: a voluntary off-shift offer acceptance was rejected as scheduled duty. The fix merged at `8518898094127efd4b790ff859fa64492e9e32f2`.
- The audit found no other same-person exact-packet loop. Meal closure failures match the half-open service contract; `task_unavailable` conflicts involved competing actors; queue expiries advanced simulated time. These remain monitoring signals, not proven defects.
- Before PR #107, isolated preflight Run 1 (seed `846320133`, 100 people) was created in the old proof DB at sim `64800`, revision 0, with zero provider attempts. Selecting a person reproduced a PersonPanel crash because bootstrap history had an empty `provider_evidence` object without `attempts`. PR #107 fixed the display path and the manual UI check now renders “No provider attempt recorded.” Preserve this unadvanced reproduction run; do not resume or use it as the 24-hour proof.
- PR #100's singleton short-circuit should resolve a single eligible option in the engine without a System One or Jev call. Confirm it in the run's attempt records; do not infer it from a choice result alone.
- Do not resume failed Runs 2, 3 or 4 (seeds `846320131`, `846320134`, `846320135`, `846320136`) or preflight Run 1 (seed `846320133`); do not reuse any of their databases or Compose projects. Do not alter their DBs, mutate owner data, clear any database, or change shared provider settings. No automatic retry or suppression is in scope.

## Preconditions

Confirm the simulation-behavior baseline above remains current, current main includes PRs #100, #104, #107, #109, #112 and #115, the checkout is clean, and no later behavior or schema change alters run creation or interpretation. Obtain a fresh independent review of this exact refreshed plan before starting. If main has advanced with behavior, provider-contract, run-schema or recovery changes, update and re-review this plan against that exact head before creating a run.

Read [V2 invariants](../../../docs/v2/simulation-invariants.md), [current feature map](../../../docs/v2/feature-map.md), [roadmap](../../../docs/v2/roadmap.md), [local simulation operations](../../skills/local-simulation-operations/SKILL.md), and the [schema/run lifecycle](../../runbooks/local-simulation-schema-and-runs.md). Apply migrations before using the UI and require API health `schema: current`.

Create a uniquely named disposable DB and isolated Compose project for this run: planned DB `survival_simulator_main_proof_20261213_run5`, Compose project `survival-main-proof-20261213-r5`, DB host port `33358`, API `8017`, and UI `5180`. Verify each port is free and the names are unused before startup; choose documented replacements if any collide. Never reuse any prior proof DB/Compose project, including Run 1-4; they contain preserved evidence. Verify new database name, container, API/UI ports and checkout identity before startup. Enumerate existing databases/containers only to verify separation; preserve every prior proof DB/run and all owner DBs, containers, runs, worktrees and scratch artifacts. Check the coordination resource card and provider state immediately before inference; no overlapping local-model lease is allowed. Record exact provider/model/template/tokenizer/context and fallback readiness without printing secrets. Do not change shared model settings to satisfy preflight.

## Live monitoring protocol

Keep the run visible in the UI and follow server/provider logs and the saved run history throughout the advance. Record periodic checkpoints outside the repository: wall-clock interval, logical time, boundary/revision counts, pending decisions, provider attempts and fallback, engine failures/conflicts, activity starts/completions, meal queue joins/expiries/served counts, and selected representative person paths. Inspect the exact frozen packet and resulting event for anomalies, rather than interpreting counters alone. Keep packet contents and private knowledge out of shared logs and receipts.

Specifically compare:

1. **Same-time repeat warning:** identify owner, logical time, prior choice, outcome and next frozen packet. The warning is diagnostic only. If it accompanies a repeated conflict/no-progress outcome and the next packet is still the same, pause before resolving that next request, preserve the run, and inspect. Do not let a confirmed cascade run for hundreds of calls.
2. **Offer acceptance:** verify eligible voluntary off-shift offers either apply under the frozen commitment or produce a changed, explained outcome; check ownership, activity and causal event.
3. **Provider routing:** singleton choices have no provider attempts; multi-option decisions record exact attempts and fallback; distinguish local `choice_limit` followed by Jev success from repeated failures.
4. **Meal service:** follow repeated queue expiry and rejoin over advancing logical time, service throughput and meal-window close outcomes. Check whether the next choice changes with pressure, location, schedule or available service. These may expose service-flow limitations without being same-time loops.
5. **Contention and failures:** inspect `task_unavailable` with all competing actors and verify ownership/release. For meal-window-close failures, inspect the frozen service window and subsequent person decision against the half-open rule.

Stop advancing and preserve a checkpoint if a same-owner same-time packet/conflict cascade is confirmed, a frozen choice cannot be applied with a causal explanation, deterministic state is inconsistent after restart, or recovery would require an unreviewed data repair. A single repeated-packet warning, queue expiry, singleton resolution or expected close failure is not by itself proof of a bug; inspect the linked state and outcome.

## Proof sequence

1. Record exact source SHA, run ID/seed, schema, provider identity, machine/container resource allocation, readiness and initial run state. Use new Run 5 with unique seed `846320137` (or a documented collision replacement) in the planned fresh database/Compose project above. Never reuse any prior proof DB, Compose project or Run 1-4. Confirm the initialized simulation time is exactly `64800` (18:00); if the bootstrap starts elsewhere, stop and refresh the JIT rather than silently changing the target.
2. Advance from `64800` to `151200`, exactly `86400` simulated seconds, with continuous monitoring and checkpointed observations. Keep all provider attempts and state/event history attached to the isolated run.
3. Confirm the final same-time boundary settles without a repeated no-progress cascade. If it does not, stop under the rule above and classify the run failed/incomplete.
4. Inspect UI run selection, run detail and representative people, decisions, activity, location and causal history.
5. In the same isolated disposable database, create a separate scripted recovery fixture using the repository runbook. Before restarting Django, record that the fixture has at least one active timed activity and a frozen decision batch with a saved provider answer and an expired claim. If the setup cannot produce all three states, do not claim a recovery pass; stop and revise the fixture plan.
6. Restart Django only, leaving the isolated DB running. Verify API schema health and inspect the recovery fixture. Confirm the simulation time/revision and active activity are unchanged, the saved answer retains its attempt count and is reused without another provider call, and the expired claim follows ordinary recovery. Confirm the run does not advance past the unresolved decision boundary and that the timed activity receives one terminal outcome without duplication. Do not restart Ollama or alter model state.
7. Preserve the 24-hour run and off-repository monitoring notes. Update this plan, roadmap and feature map with exact evidence and limits. Do not call one successful seed hotel acceptance.

## Exit criteria

- Fresh isolated current-main run starts at sim `64800`, reaches `151200` (elapsed `86400` seconds), and settles its final boundary.
- No confirmed repeated same-owner same-time no-progress cascade; any warnings are traced to their outcome and next packet.
- Provider attempt records demonstrate engine-resolved singletons and bounded, attributable multi-option attempts/fallback.
- A separate scripted recovery fixture proves an active timed activity, pending boundary, saved answer and expired claim survive Django restart and recover without data repair, duplicate state/provider calls or lost history.
- Worktree, owner DBs/runs and the old failed proof remain unchanged.
- Fresh exact-head independent review is green; report that GitHub currently has no configured status checks if still true.

Passing this gate supports the next calm-hotel acceptance work. It does not by itself demonstrate believable demand, meal-service calibration, full hotel-day quality across seeds, or performance acceptance.

## Status

- [x] Confirm the simulation-behavior baseline at `main@60da05f` contains PR #115.
- [x] Verify isolation, schema, provider lease/readiness and fresh DB identity for Run 4.
- [x] Run and monitor Run 4 until a confirmed persistence failure at sim66300; pause and preserve it as failed/incomplete.
- [x] Refresh this plan against merged PR #115, including the new Run5 DB/container/port allocation.
- [ ] Obtain independent exact-head review of this refreshed plan, then verify isolation and monitor fresh Run 5 through the 24-hour proof.
- [ ] Complete UI and Django restart/recovery checks.
- [ ] Record outcome and independent closeout review.
