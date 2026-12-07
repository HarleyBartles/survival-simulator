# Grouped Boundary Evaluation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make grouped-decision evaluation consume current v5 semantics and measure complete decision-boundary latency, cost and decision differences under the same concurrency as the live worker, without enabling live grouping.

**Architecture:** Reproject committed v4 boundary snapshots into a v5 decision-context copy inside the offline dataset exporter only. Version 5 reuses the v4 deterministic hotel rules; verify that each recorded option set matches the v5 engine before exporting. Add a boundary-level trial runner that constructs disjoint groups and unmatched individual decisions, executes each experimental phase concurrently with the live worker's shared concurrency limit, validates every person/option mapping, records fallback and usage, and persists results only to a new scratch output directory. Existing run snapshots and answers remain untouched.

**Tech Stack:** Python, Django, MySQL read-only run evidence, TypeSafe Jev `Score` and `Choice`, pytest, JSON/JSONL, existing packet builders and evaluation analysis.

**Spec:** `.agents/specs/jev-grouped-decision-efficiency.md`.

**Execution Strategy:** `executing-plans` (Native inline). The projection, group partition, concurrent phase scheduling and evidence schema share one boundary contract. Use a fresh whole-branch subagent review before publication.

## Global Constraints

- Base is merged PR #7 at `b6908c7`; current runtime version is v5 and old v4 runs are not resumable.
- A v4-to-v5 conversion is an evaluation-only projection of a frozen snapshot. Never update, resume, replay, or relabel the stored v4 run or its historical answer.
- Every comparison arm receives the same v5-projected state, semantics descriptor, engine-generated options, model and event-based group membership.
- The live worker remains individual. Evaluation answers are never sent to `services.record_answer` or written to `Decision` rows.
- Use the worker's shared maximum of eight concurrent provider operations. Each person maps to at most one group at a boundary; unmatched people remain individual.
- Grouping may change choices. Do not treat agreement with individual answers as a quality gate or ground truth.
- Preserve person-specific information in named sections and never infer observation from relationship, location, or hidden state.
- Default to offline tests and dry-run preflight. Paid calls require a current provider/model preflight, an explicit attempt cap and estimated-cost guard, and user approval of the displayed estimate. The estimate guard is not a hard provider-side spend cap. Never print or persist credentials.
- Keep datasets, provider requests/responses, trial output and reports outside Git, under a new directory in `Z:\_agent-scratch\survival-simulator\`.
- Follow the repository's negative-testing guidance. Demonstrate each new behavior test can fail for the intended reason; avoid change-detector and test-result receipt files.

## Review Focus

1. A v4 snapshot fails the explicit v4-to-v5 projection or uses different options under v5 mechanics: exclude the boundary and count the reason; test a changed offered option.
2. A current v5 export is rejected by evaluation input validation, or a stale/mixed dataset enters paid planning: reject it before transport; test a malformed version/contract.
3. Multiple shared events or overlapping candidate groups duplicate a person or silently drop unmatched people: stable, disjoint membership and full-boundary accounting; test overlapping and unmatched participants.
4. Concurrent phase completion reorders answers or corrupts person mappings: map by stable request/question IDs, never completion order; test responses completing in reverse order.
5. A grouped response is incomplete or invalid: retry members of that group individually, record the fallback cost, and never accept a partial group; test one invalid member alongside valid sibling groups.

---

## Task 1: Align the offline dataset and evaluator on v5 semantics

**Files:**
- Modify: `backend/simulation/batching_eval/dataset.py`
- Modify: `backend/simulation/management/commands/evaluate_jev_batching.py`
- Test: `backend/tests/test_batching_eval_dataset.py`
- Test: `backend/tests/test_batching_eval_runner.py`

**Interfaces:**
- `export_dataset(run_ids)` emits schema 2 with `context_schema='v5-normalized-person-state'` for v5 snapshots and v4 snapshots that pass the evaluation projection.
- The exporter rebuilds both trial request forms from the same projected v5 context and saved engine options; it retains the source version as provenance. Historical answers are labelled as source evidence and are never treated as a new v5 Jev answer.
- The evaluator accepts only this v5 evaluation schema and validates each request's simulation version, semantics identifier, mode and descriptor before building any paid plan.

- [x] **Step 1: Add failing v4 projection and v5 CLI acceptance tests**

Add a committed v4 snapshot fixture with one frozen decision. Verify export creates a v5 projection, normalizes the person context, carries the decision contract and top-level metadata, preserves event IDs and offers the exact same options as the v4-derived v5 engine. Verify the stored v4 snapshot/request remains unchanged. Add a CLI test proving the current v5 export is accepted and a mismatched contract is rejected before any transport construction.

- [x] **Step 2: Run the focused tests and verify the intended failures**

Run from `backend`:

```powershell
Z:\survival-simulator\.venv\Scripts\pytest.exe tests/test_batching_eval_dataset.py tests/test_batching_eval_runner.py -q
```

Expected before implementation: export excludes the v4 fixture and/or the CLI rejects the v5 schema. Confirm the mismatch case fails at the schema/contract gate, not because the provider stub is malformed.

- [x] **Step 3: Implement the offline-only projection and evaluator validation**

For a v4 snapshot, copy it, stamp version 5 and `hotel-person-state-v2` on the copy, then call the current v5 perceiver. Do not register v4 for runtime dispatch. Recompute available actions through the exact v4 functions reused by v5 and compare stable IDs and labels with saved offered options; exclude and count any mismatch. Rebuild both `request` and `ranked_request` using the projected context so all evaluation arms see identical normalized semantics. Mark the source snapshot version and the projection method in dataset metadata. Reject non-v4/non-v5 inputs and malformed v5 metadata.

- [x] **Step 4: Re-run focused tests and inspect the dataset contract**

Run the focused command above. Verify no v4 record is silently called a live v5 request and that a current v5 dataset passes the command's validation. Run `git diff --check`.

- [x] **Step 5: Commit the task**

```powershell
git add backend/simulation/batching_eval/dataset.py backend/simulation/management/commands/evaluate_jev_batching.py backend/tests/test_batching_eval_dataset.py backend/tests/test_batching_eval_runner.py
git commit -m "fix: project boundary evaluation onto v5 contexts"
```

## Task 2: Execute complete boundaries under live concurrency

**Files:**
- Create: `backend/simulation/batching_eval/boundary_runner.py`
- Create: `backend/tests/test_batching_eval_boundary.py`
- Modify: `backend/simulation/worker.py` only if needed to expose a shared concurrency constant without changing worker behavior
- Modify: `backend/simulation/batching_eval/analysis.py`
- Create: `backend/simulation/management/commands/evaluate_jev_boundary_efficiency.py`

**Interfaces:**
- `run_boundary_trial(boundary, policy, client, *, group_size, concurrency, clock)` returns one record with run/moment IDs, policy, group/member mappings, per-person answers, attempts, usage, fallbacks, errors, and whole-boundary elapsed time.
- Policies are `individual`, `grouped_score_individual_choice`, `individual_score_grouped_choice`, and `grouped_score_grouped_choice`. Shared-fact factoring stays out of scope.
- `plan_boundary_trial(...)` builds the same packets without network access and returns call counts, request-byte sizes and estimated input tokens for cost preflight.
- The command is dry-run by default, requires a new output directory, and never mutates runs.

- [x] **Step 1: Add behavior tests for full-boundary composition and stable mapping**

Build a boundary with two disjoint shared-event groups and unmatched people. Assert every request appears exactly once in each policy, including unmatched singletons; group sizes and event IDs are stable under input shuffling. Use a scripted transport whose concurrent responses finish in reverse order and assert all answers map to the intended request and its offered option. Assert the configured in-flight limit never exceeds the worker's shared limit.

- [x] **Step 2: Add failure and fallback tests**

Have one grouped Choice response omit or invalidate one member while another group succeeds. Verify no partial answer from the failed group is accepted, that only members of that failed group retry individually, that successful sibling-group answers remain mapped, and that fallback attempts and usage are counted exactly once. Verify unrecoverable individual fallback marks the whole boundary incomplete and it is not included in paired analysis.

- [x] **Step 3: Run the new tests RED**

Run:

```powershell
Z:\survival-simulator\.venv\Scripts\pytest.exe tests/test_batching_eval_boundary.py -q
```

Expected before implementation: the boundary runner interface does not exist. For each negative test, confirm the failure specifically demonstrates dropped/duplicated decisions, swapped mappings, cap violation, or partial-group acceptance.

- [x] **Step 4: Implement deterministic partition and concurrent condition execution**

Build disjoint groups only from same-boundary shared observed event IDs using the existing stable group policy. Preserve full personal contexts and options for every member. Reuse the current Score/Choice packet builders and Jev validators. Run independent packets concurrently up to the same limit as `worker.run_once`; include packet construction, concurrency queueing, response validation, retries/fallback and writing the final boundary record in elapsed time. Capture provider request/response usage without credentials. Never call `services.record_answer`.

- [x] **Step 5: Add a dry-run command and boundary-paired report**

The command selects complete boundaries deterministically across runs, constructs each policy plan twice, randomizes execution order for paid mode, and writes an immutable plan before any transport. Refuse an existing output path. On `--paid`, require route/model, provider-call cap, estimated-cost guard and explicit current prices; check the whole-plan estimate before the first provider request. A missing cost price makes the run ineligible for paid mode. Include retries/fallback in call totals. During execution, reconcile provider-reported usage after each complete boundary and use request-byte estimates when usage is incomplete; this stops later requests when tracked cost reaches the guard, but cannot prevent one boundary or already in-flight requests from exceeding an estimate. Name the CLI option `--estimated-cost-ceiling-usd` and describe the limit accordingly. Analysis pairs by boundary, group membership, policy and repeat; report p50/p95 complete-boundary time, game timestamp, provider calls, attempts, token usage/cost, completion/fallback/failure rates and choice divergence against the individual repeat baseline. Do not label offline elapsed time as real game time.

- [x] **Step 6: Run boundary tests and prove a negative case**

Run:

```powershell
Z:\survival-simulator\.venv\Scripts\pytest.exe tests/test_batching_eval_boundary.py tests/test_batching_eval_dataset.py tests/test_batching_eval_packets.py tests/test_batching_eval_runner.py tests/test_batching_eval_analysis.py -q
```

Temporarily bypassed failed-group fallback; `test_invalid_grouped_choice_retries_only_that_groups_members` failed because the boundary became incomplete instead of complete. Restored fallback and reran green. The input-shuffling group assignment contract is covered by the existing dataset test. `git diff --check` is clean.

- [x] **Step 7: Commit the tested runner slice**

```powershell
git add backend/simulation/batching_eval backend/simulation/management/commands/evaluate_jev_boundary_efficiency.py backend/simulation/worker.py backend/tests/test_batching_eval_boundary.py
git commit -m "feat: benchmark grouped decisions at boundaries"
```

## Task 3: Reconcile the spec, roadmap and local evidence

**Files:**
- Modify: `.agents/specs/jev-grouped-decision-efficiency.md`
- Modify: `.agents/plans/people-routines-history/roadmap.md`
- Modify: this plan
- Modify: `README.md` only if the evaluation command or data contract is user-facing

- [x] **Step 1: Run the offline exporter against the four current local runs**

Used the existing local MySQL database in a read-only transaction. Exported 1,787 decisions from four stopped v4 runs with 156 committed boundaries. The v5 projection had no invalid requests, incomplete moments, non-equivalent options or uncommitted moments. It found 54 groupable full boundaries across all four runs. The deterministic 30-boundary selection identified 24 plannable boundaries across three runs; six boundaries from one run were excluded because one person's individual Score context exceeded the eight-packet limit (9-11 packets). No source rows changed. Dataset and final plan are in `Z:\_agent-scratch\survival-simulator\jev-boundary-eval-20261207-6pp363dy\` and are not committed.

- [x] **Step 2: Run current-provider preflight without sending requests**

Refreshed the [System One API](https://docs.typesafe.ai/api/system-one), [model list](https://docs.typesafe.ai/api/list-models) and [pricing](https://typesafe.ai/pricing). The configured account lists `jev-latest` (release date 2026-10-22) and `jev-preview`; no paid call was made, so the actual returned model version is unknown. Current list price is $0.042 per million input tokens and output tokens are free. For group size 5 and two repeats, the 24 plannable boundaries require 22,916 logical calls, up to 68,748 attempts at three tries each, with a $53.25 conservative estimated-cost guard. The no-retry estimate is $17.75. This assumes request bytes / 3 for billable input tokens and includes grouped-Choice fallback requests. It is not a hard spend cap; the runtime reconciles reported usage after each complete boundary, but an in-flight boundary can exceed its estimate. The selected plan does not meet the 30-plannable-boundary paid-study minimum; no paid call was made or approved.

- [x] **Step 3: Update stage status and the next JIT handoff**

Recorded the complete-boundary tool and preflight findings in the spec and roadmap. Live grouping remains disabled. The next stage is a compact structured-candidate comparison before a full-run study: the dry-run shows Score dominates request bytes, and the generic candidate builder retains thousands of facts. Update Stage 4b/4c JIT plans after this PR closes. Keep datasets and provider data out of Git.

- [ ] **Step 4: Run regular backend verification and prepare review**

Run the focused evaluation tests, then from `backend` run:

```powershell
Z:\survival-simulator\.venv\Scripts\pytest.exe -q
```

The long population integration test remains deselected from the regular suite. No paid provider calls are made by pytest. Inspect the full diff, run `git diff --check`, commit coherent docs, push, create/update the PR, and obtain a fresh whole-PR subagent review at the exact final head.

The first exact-head review found duplicate individual fallbacks when multiple packets from one group failed, plus ambiguous wording that presented the byte-based estimate guard as a hard spend cap. Added a negative test that failed with duplicate fallback records and calls, then fixed retries to deduplicate group members. The paid runner now reconciles complete provider usage after each boundary, uses request-byte estimates when usage is incomplete, and labels its budget as an estimate guard with in-flight and boundary overshoot limitations. Review again at the updated final head.

The second exact-head review confirmed both fixes and found that negative integers or booleans were accepted as token counts. Added a negative-usage test that failed before the validation change. Usage counts now require nonnegative integers excluding booleans; invalid counts are excluded from totals and make usage incomplete, so cost falls back to the request estimate. Re-ran the regular backend suite serially: 305 passed, one long population integration test deselected.

The third exact-head review confirmed usage validation and raised a reporting concern: aggregate token totals could appear complete even when malformed usage was filtered. The per-policy report now shows how many trials have incomplete usage and warns that token totals may be partial. Focused tests pass, and the regular backend suite passes with 306 passed and one long population integration test deselected.

## Closeout gates

- The current v5 dataset is accepted by the offline evaluator; stale contracts and unsupported versions fail before transport.
- Reprojecting v4 snapshots does not mutate any stored run and only exports option-equivalent records with explicit provenance.
- The runner constructs every arm from the same v5 boundary/options/model and includes all unmatched requests. Behavior tests cover stable request mapping, reverse completion, shared concurrency, fallback and incomplete boundaries.
- Grouped response failures are visible, fallback behavior is included in time/cost, and no partial grouped result is accepted.
- No live worker grouping or database answer writes were introduced.
- The fresh review is clean and the regular backend suite is green before merge.
- Stage 4b compact context candidates is the next JIT stage approved by the user. Stage 4c paired full-run behavior remains planned. Any paid Jev evaluation waits for explicit approval of its concrete current preflight estimate.
