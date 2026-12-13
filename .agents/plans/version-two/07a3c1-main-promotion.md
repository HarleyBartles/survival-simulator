# Stage 7a.3c.1: Promote v2 to main Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Keep each checkbox current and preserve the named owner databases and local runs.

**Goal:** Promote the reviewed v2 application to `main` and prove it can run from `main` with an isolated fresh database, without disturbing active owner data.

**Architecture:** Merge the reviewed `codex/version-2-simpy` history into `main` with a normal fast-forwardable pull request. Run the promoted checkout against a new, uniquely named MySQL Compose project, database, API port and UI port. Existing v2 and owner databases remain preserved until their owners finish and authorize any later cleanup.

**Tech Stack:** Git/GitHub, PowerShell, Docker Compose, MySQL 8.4, Django, React/Vite, local System One provider.

**Spec:** `docs/v2/roadmap.md` Stage 7a.3c.1; `docs/v2/simulation-invariants.md`; `docs/v2/feature-map.md`; `.agents/skills/local-simulation-operations/SKILL.md`; `.agents/runbooks/local-simulation-schema-and-runs.md`.

**Execution Strategy:** `executing-plans` inline. The source change, PR review and exact-head merge are ordered dependencies, followed by one isolated database/UI/run proof whose environment and custody need continuous context. SDD would add reconstruction overhead without independent implementation tracks.

## Frozen baseline and custody

- `main` starts at `33e223691841d72af9505b4cb6a6f27ec11f533d` and is the default branch.
- Reviewed v2 head is `4b99456380b4f78ed9d4e1544d4523f4d35d3367` on `codex/version-2-simpy`, including PRs #95 and #96. `main` is its merge-base, so the promotion is a normal fast-forwardable history merge.
- The promotion worktree is `C:\Users\hbart\.codex\worktrees\v2-main-promotion\survival-simulator`, branch `codex/v2-main-promotion`. Root `main` has an unrelated untracked `.playwright-cli/` directory; preserve it.
- The shared v2 MySQL container contains accommodation and spike databases. Preserve the whole container, volume, runs and active v2 API. Memory Relevance separately owns container `survival-memory-eval-v2-run` on `127.0.0.1:33350`; preserve runs 1-5 and its database. Preserve the adapter databases on ports 33391 and 33392 and the accommodation database. Do not stop, clear, replace, or delete these resources.
- Old main MySQL and SimPy prototype MySQL containers are already stopped. Their volumes remain preserved. No cleanup of other databases or volumes is part of this plan.
- Use an isolated Compose project `survival-simulator-main-promotion`, fresh DB `survival_simulator_main_20261212`, DB port `33338`, API port `8012`, and Vite port `5174`. Check all four are available immediately before startup. Never print `.env` secrets.
- Existing local System One inference is shared. Check the live owner cards, Ollama `/api/ps`, and GPU immediately before a real-provider run. Do not unload the model, change shared settings, or overlap another owner's inference. If the lease is occupied, continue only independent Git/PR work and resume provider validation at the next safe checkpoint.

## Files and responsibilities

- `AGENTS.md`: make `main` the active integration target after promotion.
- `README.md`: explain the promoted v2 local development setup and loopback-only ports.
- `frontend/vite.config.js`: allow a per-process local API proxy override while preserving port 8011 as the default.
- `.env.example`, `README.md`, and `.agents/runbooks/local-simulation-schema-and-runs.md`: document hosted Jev fallback setup without tracking credentials.
- `docs/v2/roadmap.md`: update the current source head and Stage 7a.3c.1 status as evidence is earned; never claim promotion before merge or acceptance before run/UI/recovery evidence.
- `docs/v2/feature-map.md`: keep the v1 audit baseline distinct from the promoted v2 baseline and update the promotion disposition only after verified evidence.
- `.agents/plans/version-two/07a3c1-main-promotion.md`: this execution checklist and evidence limits.
- Off-repository evidence: keep provider receipts, run summaries, profiler output and screenshots under `Z:\_agent-scratch\survival-simulator\main-promotion-20261212\`; do not commit credentials or raw provider output.

## Work plan

### A. Prepare and review the promotion change

- [ ] Update branch-target guidance, setup documentation, roadmap baseline and feature-map pending state to name PR #96's `4b99456` v2 head and `main@33e2236` as the current promotion base; document and implement an isolated Vite proxy override and hosted fallback readiness for the main proof.
- [x] Record the live container/volume/process inventory and preserve owner custody. Do not run reset/clear commands or remove volumes.
- [ ] Review the complete promotion diff against `main`; confirm v1 remains in Git history, v2 is the sole active app tree, required v2 docs/workflows are present, and no local secrets, run databases or scratch artifacts are included.
- [ ] Run whitespace and repository-level static inspection on changed files only. Do not add or run tests for this documentation/history promotion.
- [ ] Commit, push, open a draft PR targeting `main`, attach it to this task, and obtain a fresh independent exact-head review plus all configured checks. Keep draft status until the review and checks are green.
- [ ] Merge through the normal PR flow only after the exact-head review and required checks are green; fetch and fast-forward the local `main` checkout without overwriting `.playwright-cli/`.

### B. Prove the promoted checkout on isolated local resources

- [ ] Create the uniquely named Compose project and fresh database on loopback port `33338`; confirm it is a distinct container and volume before migrating.
- [ ] From the promoted `main` checkout, apply migrations using the local operations runbook. Start Django only on `127.0.0.1:8012`; set `$env:VITE_API_TARGET='http://127.0.0.1:8012'` and start Vite only on `127.0.0.1:5174`. Verify `/api/health/` reports `schema: current` and run list/detail load in the UI; confirm Vite's proxy target is the isolated API before any UI mutation.
- [ ] After a fresh provider/card/GPU check, `fallback_ready: true`, and no competing inference lease, create one fresh run from the promoted UI and advance it to 24 simulated hours with adequate wall time. Preserve provider identity, fallback/errors, run ID, endpoint and output hashes. If another owner has the local inference lease, defer this step rather than overlap it.
- [ ] Verify the run can be selected and inspected after a Django restart using the runbook; verify saved state and simulation time are intact. Do not restart MySQL or touch any existing run/database.
- [ ] Independently review the final exact source/evidence changes. Update the roadmap, feature map and this plan with the real `main` SHA, run outcome and limitations; publish a small follow-up PR to `main` if the verification occurred after the promotion PR merge.
- [ ] Confirm other active branches remain untouched and tell their owners only the verified cutover SHA; no rebases, refreshes or cleanup without owner agreement.

## Acceptance and limits

The Stage is complete only when the promoted `main` SHA is recorded, the isolated main DB is migrated and healthy, one fresh 24-hour run is preserved, the UI can select/inspect it, Django restart preserves it, review/checks are green, and all owner databases/runs remain unchanged. Repository promotion does not establish calm-hotel acceptance, calibrated demand, safe public deployment, or authorization to clean old volumes.

## Current execution checkpoint

Historical promotion outcome: PR #97 promoted v2 to `main@ca735b6`. The first isolated 24-hour attempt (Run 2, seed `846320131`) reached sim time `151200` but failed to settle its final boundary. It remains paused and preserved, and does not satisfy this plan's 24-hour/recovery completion gate. A full read-only audit found 256 exact same-time repetitions caused by an off-shift voluntary offer being rejected as scheduled duty. PR #104 fixed that mismatch and merged at `8518898094127efd4b790ff859fa64492e9e32f2`. No further code pathology was proven by the audit. A fresh current-main run is pending the separate [rerun JIT](07a3c3-main-proof-rerun.md), isolation check and live-monitoring protocol. Do not resume, repair, or repurpose the old run as acceptance evidence.

The checklist below records the original promotion work and is retained as historical execution evidence. The fresh run gate is tracked in the rerun JIT above.

- [x] Confirmed the default `main` branch is current at `33e2236`; root worktree contains only the preserved untracked `.playwright-cli/` directory.
- [x] Confirmed PRs #95/#96 are merged and v2 head `4b99456` descends from `main` without a merge-base conflict.
- [x] Read the local simulation operations skill/runbook and inspected current owner resource ledger. No tests, provider calls, database writes, run changes or container mutations have been made in this promotion turn.
- [x] Corrected the fixed Vite 8011 proxy and documented hosted fallback setup; completed the promotion PR's exact-head review.
- [x] Merged the promotion PR, PR #97, at `main@ca735b6`.
- [ ] Complete a fresh isolated main proof; Run 2 is failed/incomplete and does not satisfy the gate. See the rerun JIT.
