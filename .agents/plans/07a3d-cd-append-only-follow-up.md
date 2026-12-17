# JIT: Append-only Candidate C/D dinner follow-up after wall-cap deviation

- Status: plan-only. This proposes new, separately bounded work after the original five-arm JIT's group wall cap was exceeded. It does not authorize run creation or provider calls until a fresh exact-plan review passes and the Session Manager explicitly clears execution.
- Plan-review base: `main@21892da2cc1ef2cdd6dcc5edadbb4a3e9cdcadd5`.
- Runtime source pin: commit `7105c0eaf328f1474b5f1f1e1e4a3eb9d8cd5952`, tree `3f62a9055805a2776203a12d24c6a44c13af102c`, migrations through `0056`. The existing study project and Run1-3 were created from this exact runtime. Do not move the active project to current main or apply migrations `0057+`.
- Existing reviewed JIT: `C:\Users\hbart\.codex\worktrees\stage1-five-arm-7105\survival-simulator\.agents\plans\version-two\07a3d-shifted-dinner-table-study.md`, SHA256 `6BD22729D88D158CCDF5285EE2EC6484C20BB802FE57FB873383B5D5ABEA94B8`.
- Governing partial aggregate: `Z:\_agent-scratch\survival-simulator\run-controllers\stage1-five-arm-20261217-partial-group-aggregate.md`, SHA256 `B2975A2E1BEDB975ED994ACEF363A3945EA71451531051AC2113F54973DEEEAF`, independent exact-file review PASS.
- Roadmap: Stage 1, restaurant seating and meal service. Preserve the already-captured Control/A/B aggregates and the wall-cap deviation as immutable history.

## Goal and interpretation boundary

Run only the two unobserved inventory configurations as an append-only follow-up in the existing source-pinned project, after the Manager clears this exact plan:

| Arm | New study Run | Table capacities | Seats |
| --- | ---: | --- | ---: |
| C | 4 | `[2,2,2,4,4]` | 14 |
| D | 5 | `[2,2,2,2,4,4]` | 16 |

Use scenario `storm_hotel`, 100 people, seed `112613104`, provider `system_one`, meal-slot capacity 4, preparation 900 seconds, dinner 72000-79200, overnight-cook breaks 79200-82800 and 82800-86400, and exclusive observation end 82800. Verify the persisted full schedule and exact table capacities before any resolve. Do not recreate Control/A/B or touch their state. Create C first; create D only after C has a captured aggregate and all requests/data are reconciled.

This is an exploratory continuation, not a compliant re-run of the original block. The original 1,800-minute group cap was reached at approximately 2026-12-16 22:16 UTC. Arm B nevertheless continued beyond that deadline and reached its dinner-terminal checkpoint at sim79911/rev1530. This is a recorded material procedure deviation. A new follow-up budget cannot erase, reset, or retroactively authorize that overrun. Even if C and D both finish, report five observed ordered single-seed dinner trajectories only; do not claim a completed JIT-compliant five-arm screen, causal or general inventory effect, calibrated demand, natural shared-party uptake, or production default. The arms share a seed and exact runtime but run sequentially with different run-local identifiers, which can affect provider-visible opaque IDs. Any inventory decision still needs a separately designed matched-seed, counterbalanced replication.

Do not access, query, resume, resolve, advance, mutate or clean the preserved historical Run2 project/database/API. Do not operate Control Run1, study Arm A Run2, or Arm B Run3. The study's Run2 name is distinct from the preserved historical Run2.

## Exact source and resource disposition

Current main at the plan-review base contains later changes to `world/engine.py`, `world/services.py`, `world/rules.py`, `world/decision.py`, `world/models.py`, `world/scenario.py`, provider-facing decision composition and migrations `0057` through `0063`. Those are not in the active runtime and are not part of this follow-up. They include material decision/engine/schema changes, so do not silently upgrade the existing study project. Reusing the exact `7105c0e` runtime pin is necessary for source/schema comparability with the saved Control/A/B arms. The runtime pin is an intentional detached source revision, while this plan is reviewed from current main; record these as separate identities.

Use only the already-owned study resource if a fresh, read-only preflight proves every identity still matches:

- Runtime worktree: `C:\Users\hbart\.codex\worktrees\stage1-five-arm-7105\survival-simulator`.
- Compose project: `survival-simulator-wt-54e1ef17c371bd50`.
- Database: `survival_simulator_wt_54e1ef17c371bd50`, migrations through `0056`.
- API: `127.0.0.1:54613`.
- Existing records: Control Run1, A Run2 and B Run3 only. Run3 remains at sim79911/rev1530 and may report `running` because a separate staff-break task is pending; that task is outside the dinner criterion and must not be advanced.

Before any new Run creation, read the owned worktree, ownership manifest, exact Compose project/container/volume/network, API listener, health/schema, migration graph, run list and provider readiness. Do not bootstrap, create a replacement project/database/listener, or migrate this project. If the existing project is missing, mismatched, dirty, unexpectedly advanced, schema is not exactly 0056, another caller is active, or the exact runtime pin/profile is unavailable, stop and ask the Manager for a new resource plan. Do not infer identity from a port or project name alone.

## Wall and provider budgets

The new follow-up gets a distinct hard wall allowance of 1,600 minutes (26 hours 40 minutes), beginning before the first execution-time resource preflight after Manager clearance. It includes controller setup, run creation, advances/resolves, reconciliation, aggregate capture and review handoff. The old 1,800-minute cap and its overrun remain separately reported; this new allowance applies only to the C/D append-only follow-up.

The wall allowance is based on the observed Arm B interval: Run3 was created at 2026-12-16 15:54:02 UTC and its dinner aggregate was captured at 2026-12-17 01:33 UTC, about 579 minutes. Two comparable arms project to 1,158 minutes. The proposed 1,600-minute follow-up allows 442 minutes (about 38 percent over that two-arm estimate) for variation, preflight/controller overhead and aggregate handoff. This is a planning estimate from one arm, not a completion guarantee. Apply a 750-minute hard wall ceiling to each new run, so one arm cannot silently consume the remaining group allowance. The controller must not create D unless the remaining group wall allowance is at least 750 minutes. Stop all further progression when the group wall cap is reached; capture and classify the existing state without advancing.

Keep the existing actual-provider-attempt limits: 4,500 per new run and 22,500 for the whole reviewed group. The baseline-inclusive group count is 3,180 before C/D, leaving 19,320. Count actual System One, Jev/OpenRouter, retries, and failed attempts; engine singleton answers with empty provider-attempt evidence do not count. Do not reset prior attempts, and stop before a request if the persisted cumulative budget is uncertain or would exceed either ceiling. Report tokens, latency, retries, failures, provider chain and fallback separately for each run and cumulatively.

## Guarded controller and execution protocol

Use one reviewed, bounded controller for one run at a time. The controller may advance automatically through ordinary boundaries; it must not skip or relax per-boundary checks, send concurrent API/provider requests, operate an implicit latest Run, or hide intermediate state. Keep its implementation and append-only secret-free checkpoint log in the existing Stage1 scratch `run-controllers` directory, outside the repository. Before live use, obtain fresh exact-file review of the controller and validate its gates with offline mocked API/provider responses. Behavior-specific negative cases must demonstrate that it refuses to resolve on packet/profile/schema/budget mismatch, refuses to advance with unresolved decisions, stops on failed/ambiguous requests without retry, and stops on an invariant or unexpected provider path. No live Run or provider is used for these controller checks.

For each arm, in order:

1. Verify there is no in-flight request. The controller writes and flushes a checkpoint before an API mutation, then verifies the exact target Run ID, revision, scenario, seed, inventory, schedule, source/schema pin and per-run/group wall and attempt budgets.
2. If there are pending frozen decisions, read the exact packets at the same Run/revision. Record packet hashes and option counts only, not names or packet contents. For every multi-option packet, run the pinned tokenizer and include the output reserve; require each count to fit the exact 32,768-token D1 context. Verify the exact D1 alias/digest/template/tokenizer, configured endpoint and readiness immediately before the ordinary typed resolve. Verify hosted Jev fallback readiness as `true`; D1 remains primary and a configured Jev/OpenRouter fallback is permitted. A cold D1 is allowed to load on the real request; do not synthesize a warm-up. No Qwen task is authorized in this study; stop before any Qwen/generation/notice path.
3. Submit one normal resolve for the current frozen boundary only. After it returns, read back persisted decisions and actual provider evidence; reconcile every request's status, winner, provider-attempt sequence, tokens and latency before another operation. A timeout or ambiguous response is not retried automatically: reconcile read-only and stop if settlement cannot be proven.
4. Only when that Run has no pending, claimed or failed decisions and no active request, issue one guarded advance for that Run. Re-read the same Run immediately, record simulation time/revision, event summary, due work and aggregate order/preparation/claim counts, then begin the next boundary checks. The controller may repeat this sequence without human stepping only while every gate passes.
5. Stop each run after its 20:00 dinner window has closed and all dinner orders/preparations are terminal with all dinner table claims released, or at exclusive sim82800 if work remains. An API `running` status due to unrelated staff-break work does not invalidate dinner completion. Do not advance a dinner-terminal run to finish unrelated work or enter breakfast.
6. Capture a sanitized arm aggregate after reconciliation. Separate dinner orders from staff-break work, activity failures from order failures, cooking time from seat wait, and party plan/invitation/acceptance/join events. Preserve packet fingerprints without raw packets. Include provider attempts, input usage, latency, run ID, exact config, close event count and claim-release evidence.
7. Start D only after C's aggregate is captured and reviewed, all provider requests are settled, there is no shared source/profile/resource pathology, group wall remains below 1,600 minutes with at least 750 minutes remaining, and group attempt budget remains. Otherwise record D as not started with the reason.

Immediately stop the affected run (and the group for shared/systemic issues) on profile/schema/source drift, a context-admission failure, request/run revision mismatch, unresolved or failed decision, exhausted provider chain, unexpected provider path, a provider attempt that cannot be reconciled, concurrent request, invariant violation, impossible event ordering, duplicate/missing dinner-close event, duplicate/partial table claim, cook over-allocation, or reproducible uncovered order despite available eligible cook capacity. A successful configured Jev fallback is an observed provider-chain outcome, not by itself a stop. A high queue or no accepted party is evidence, not automatically a defect. Never mutate stored decisions or run rows to produce a desired result.

## Handoff and cleanup

Produce a C and D aggregate even if the follow-up stops early; mark each arm complete only if its dinner stop criterion was reached. Add an append-only combined aggregate that preserves the original partial aggregate and reports any new procedure deviation, cap stop, unstarted arm or mismatch. Independent review must confirm arithmetic, exact source/resource identity, no double-counting, dinner-versus-staff-break separation, correct attempt totals, and explicit no-causal/no-default interpretation. The follow-up cannot convert the prior overrun into a compliant five-arm execution.

After the C/D aggregate and combined handoff pass independent review and are delivered to the Manager, stop only the exact Stage1 API and remove only the verified Stage1 Compose project/volume using the identity-checked local worktree helper within 24 hours. Verify that exact project's container, volume, network and ports are absent. Do not use broad Docker cleanup or remove the Git worktree/branch or reviewed aggregates under this JIT. Keep historical Run2 and every other session resource untouched.

After this exact plan passes a fresh owner-owned GPT-6 Luna/medium review and the Manager explicitly clears execution, run only C and D as described above. Do not change restaurant behavior, schema, source pin, provider profile, seed, schedule or treatment; do not start a new seed group. If this JIT, the source pin, or the existing resource identity cannot be satisfied, stop and hand off the exact blocker instead of recreating resources or guessing.
