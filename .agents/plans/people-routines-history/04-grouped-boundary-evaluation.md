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
- Default to offline tests and dry-run preflight. Paid calls require a current provider/model preflight, explicit attempt and spend ceilings, and user approval of the displayed estimate. Never print or persist credentials.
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

- [ ] **Step 1: Add failing v4 projection and v5 CLI acceptance tests**

Add a committed v4 snapshot fixture with one frozen decision. Verify export creates a v5 projection, normalizes the person context, carries the decision contract and top-level metadata, preserves event IDs and offers the exact same options as the v4-derived v5 engine. Verify the stored v4 snapshot/request remains unchanged. Add a CLI test proving the current v5 export is accepted and a mismatched contract is rejected before any transport construction.

- [ ] **Step 2: Run the focused tests and verify the intended failures**

Run from `backend`:

```powershell
Z:\survival-simulator\.venv\Scripts\pytest.exe tests/test_batching_eval_dataset.py tests/test_batching_eval_runner.py -q
```

Expected before implementation: export excludes the v4 fixture and/or the CLI rejects the v5 schema. Confirm the mismatch case fails at the schema/contract gate, not because the provider stub is malformed.

- [ ] **Step 3: Implement the offline-only projection and evaluator validation**

For a v4 snapshot, copy it, stamp version 5 and `hotel-person-state-v2` on the copy, then call the current v5 perceiver. Do not register v4 for runtime dispatch. Recompute available actions through the exact v4 functions reused by v5 and compare stable IDs and labels with saved offered options; exclude and count any mismatch. Rebuild both `request` and `ranked_request` using the projected context so all evaluation arms see identical normalized semantics. Mark the source snapshot version and the projection method in dataset metadata. Reject non-v4/non-v5 inputs and malformed v5 metadata.

- [ ] **Step 4: Re-run focused tests and inspect the dataset contract**

Run the focused command above. Verify no v4 record is silently called a live v5 request and that a current v5 dataset passes the command's validation. Run `git diff --check`.

- [ ] **Step 5: Commit the task**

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

- [ ] **Step 1: Add behavior tests for full-boundary composition and stable mapping**

Build a boundary with two disjoint shared-event groups and unmatched people. Assert every request appears exactly once in each policy, including unmatched singletons; group sizes and event IDs are stable under input shuffling. Use a scripted transport whose concurrent responses finish in reverse order and assert all answers map to the intended request and its offered option. Assert the configured in-flight limit never exceeds the worker's shared limit.

- [ ] **Step 2: Add failure and fallback tests**

Have one grouped Choice response omit or invalidate one member while another group succeeds. Verify no partial answer from the failed group is accepted, that only members of that failed group retry individually, that successful sibling-group answers remain mapped, and that fallback attempts and usage are counted exactly once. Verify unrecoverable individual fallback marks the whole boundary incomplete and it is not included in paired analysis.

- [ ] **Step 3: Run the new tests RED**

Run:

```powershell
Z:\survival-simulator\.venv\Scripts\pytest.exe tests/test_batching_eval_boundary.py -q
```

Expected before implementation: the boundary runner interface does not exist. For each negative test, confirm the failure specifically demonstrates dropped/duplicated decisions, swapped mappings, cap violation, or partial-group acceptance.

- [ ] **Step 4: Implement deterministic partition and concurrent condition execution**

Build disjoint groups only from same-boundary shared observed event IDs using the existing stable group policy. Preserve full personal contexts and options for every member. Reuse the current Score/Choice packet builders and Jev validators. Run independent packets concurrently up to the same limit as `worker.run_once`; include packet construction, concurrency queueing, response validation, retries/fallback and writing the final boundary record in elapsed time. Capture provider request/response usage without credentials. Never call `services.record_answer`.

- [ ] **Step 5: Add a dry-run command and boundary-paired report**

The command selects complete boundaries deterministically across runs, constructs each policy plan twice, randomizes execution order for paid mode, and writes an immutable plan before any transport. Refuse an existing output path. On `--paid`, require route/model, provider-call cap, cost ceiling and explicit current prices; enforce caps against the entire plan before the first provider request. A missing cost price makes the run ineligible for paid mode. Include retries/fallback in call totals. Analysis pairs by boundary, group membership, policy and repeat; report p50/p95 complete-boundary time, game timestamp, provider calls, attempts, token usage/cost, completion/fallback/failure rates and choice divergence against the individual repeat baseline. Do not label offline elapsed time as real game time.

- [ ] **Step 6: Run boundary tests and prove a negative case**

Run:

```powershell
Z:\survival-simulator\.venv\Scripts\pytest.exe tests/test_batching_eval_boundary.py tests/test_batching_eval_dataset.py tests/test_batching_eval_packets.py tests/test_batching_eval_runner.py tests/test_batching_eval_analysis.py -q
```

Temporarily bypass the one-person-one-group assignment or the failed-group fallback and verify its owning test fails for that reason; restore the implementation and rerun green. Run `git diff --check`.

- [ ] **Step 7: Commit the tested runner slice**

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

- [ ] **Step 1: Run the offline exporter against the four current local runs**

Use the existing local MySQL database read-only. Write the dataset and `plan_boundary_trial` output to a new dated scratch folder. Confirm source counts, projection counts, 30-50 groupable full boundaries across at least three runs, exact engine-option equivalence, supported context semantics and no source-row mutation. If the data fails a gate, document the exclusions and use the dry-run only to show what new v5 runs would be needed.

- [ ] **Step 2: Run current-provider preflight without sending requests**

Refresh the TypeSafe System One docs and inspect configured provider/model identity without printing credentials. Run packet-size and call/cost preflight for the selected boundary set and two repeats. Record the model alias/pinned ID, current prices/source, total planned calls, attempt cap and spend ceiling in the scratch plan only. Do not use `--paid` in this PR unless the user approves that displayed estimate.

- [ ] **Step 3: Update stage status and the next JIT handoff**

Record in the spec and roadmap that PR #7 merged, this stage measures complete-boundary throughput and immediate decision divergence, and stage 4b remains a separate paired full-run evaluation after review of this evidence. Keep live grouping disabled. Update this plan's measured interfaces and commands from implementation. Do not commit datasets or receipts.

- [ ] **Step 4: Run regular backend verification and prepare review**

Run the focused evaluation tests, then from `backend` run:

```powershell
Z:\survival-simulator\.venv\Scripts\pytest.exe -q
```

The long population integration test remains deselected from the regular suite. No paid provider calls are made by pytest. Inspect the full diff, run `git diff --check`, commit coherent docs, push, create/update the PR, and obtain a fresh whole-PR subagent review at the exact final head.

## Closeout gates

- The current v5 dataset is accepted by the offline evaluator; stale contracts and unsupported versions fail before transport.
- Reprojecting v4 snapshots does not mutate any stored run and only exports option-equivalent records with explicit provenance.
- Every complete boundary is compared under the same v5 state/options/model and concurrency. All unmatched requests are included; no request is duplicated or omitted.
- Grouped response failures are visible, fallback behavior is included in time/cost, and no partial grouped result is accepted.
- No live worker grouping or database answer writes were introduced.
- The fresh review is clean and the regular backend suite is green before merge.
- Stage 4b remains planned until a human reviews the 4a evidence and its own current paid-call preflight.
