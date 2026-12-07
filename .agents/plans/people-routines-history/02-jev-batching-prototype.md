# Jev batching prototype Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` or `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an offline, reproducible evaluation of grouped Jev decisions against concurrent individual decisions, preserving personal context and reporting quality, latency and cost.

**Architecture:** Export recorded frozen decision requests from committed simulation boundaries into an immutable evaluation dataset. Deterministically group requests by common personally observed event, construct individual, grouped control and grouped shared requests, then run and analyze paired trials using an isolated evaluation command. The live worker and simulation records remain untouched.

**Tech Stack:** Python, Django management commands, MySQL read access, Jev/OpenRouter Decisions API, pytest, JSON/JSONL and Markdown reports.

**Spec:** `.agents/specs/jev-batching-prototype.md`. This provisional plan must be refreshed against the merged purposeful-waiting implementation, the current provider contract and available recorded data before execution.

**Execution Strategy:** `executing-plans` - dataset provenance, packet construction, provider results and analysis share one evolving contract; inline execution reduces repeated context handoffs. Obtain a fresh whole-branch review before publication.

## Global constraints

- Begin only after the purposeful waiting iteration has merged and main is updated. Reconcile the merged code, current provider documentation, model and limits with this plan; if a changed contract invalidates an approved design decision, stop and resolve it before coding.
- Refresh both scratch artifacts against merged main and put them in the repository's adopted spec and in-flight plan locations before execution; do not overwrite the active main chat's work. This scratch plan is a draft, not yet a committed execution artifact.
- Do not modify the live simulation worker, decision barrier, simulation records or application behavior. Evaluation reads stored decisions and writes artifacts outside the repository by default. Never record keys or authorization headers.
- Automated tests use deterministic fixtures and fake transports. Paid provider calls are an explicit evaluation command, with a visible call cap and estimated spend; do not run them in the test suite.
- Use event IDs in each frozen request's personal observations as evidence. A shared event is eligible only when all selected requests at the same committed moment contain that event; same location is not evidence. Exclude and report unsupported records, rather than infer missing perceptions.
- Retain complete individual context, choices and reasons. No hidden world state is inserted into packets; no silent fallback or fabricated provider answer.
- Behavioral tests must cover real gaps. Demonstrate new tests fail for their intended behavior, restore, and rerun; avoid change-detector tests and committed test-result receipts.

## Review focus

1. Same room but different observations, or an event ID from another boundary: never group on location or ambiguous provenance (Task 1).
2. Two similar facts differ in source, time or recipient: do not put them in shared state; preserve each person's full perspective (Task 2).
3. Missing, extra, swapped or invalid answers and retry exhaustion: identify the affected requests without fabricating a result or counting a batch's cost repeatedly (Task 3).
4. Provider version drift, repeated responses, clustered observations and missing cost: do not present unsupported quality or savings claims (Task 4).
5. A recorded boundary contains ungrouped people or an over-budget request: include their individual calls in full boundary timing and cost, rather than report only the successful subset (Tasks 2-4).

## Task 1: Frozen dataset and eligible groups

**Files:** Create `backend/simulation/batching_eval/dataset.py`, `backend/simulation/management/commands/export_batching_dataset.py`, `backend/tests/test_batching_eval_dataset.py`; add package initializer as needed.

**Interfaces:** `export_dataset(run_ids, output_path) -> manifest` reads committed `Moment` and associated `Decision.request` records. `group_boundary(boundary, max_size) -> groups, unmatched` receives one boundary containing unique request IDs and personally observed event IDs and returns deterministic groups with `event_id` and requests, plus unmatched requests and exclusion reasons. Dataset identifies run, moment sequence and game time, full frozen requests, source event IDs, schema version and content digest. It contains no credentials or mutable world snapshot.

- [ ] Inspect merged models, frozen observation schema and committed event linkage. Verify event IDs identify the same recorded event within the run and that requests are complete. Document any unsupported source form in the command's help and exclusion counts; never treat a historical observation as a decision trigger unless the frozen request identifies it as a current observation.
- [ ] Add tests using two committed moments: two people observing the same event group together; a third in the same location without that observation stays unmatched; same-looking IDs from another run or boundary do not merge. Exercise a person with two observed events, reversed input order and more than five participants to prove stable assignment and splitting. Verify export reads saved requests and excludes incomplete or uncommitted boundaries without altering records.
- [ ] Run `..\.venv\Scripts\pytest.exe tests/test_batching_eval_dataset.py -q` from `backend`; demonstrate the intended failing assertions before implementation, then implement and rerun green. Use the repository's actual environment command if the merged setup differs.
- [ ] Implement an explicit run-ID export command with an output path, immutable manifest, source counts and exclusions. Refuse to overwrite an existing dataset. Permit empty exports and state why no groups were selected. Do not create or resume simulation runs.
- [ ] Commit the coherent slice after inspecting its diff; use the repository's normal hook.

## Task 2: Construct and bound comparable packets

**Files:** Create `backend/simulation/batching_eval/packets.py`, `backend/tests/test_batching_eval_packets.py`.

**Interfaces:** `build_packets(group, mode, byte_limit) -> list[packet]`, with modes `individual`, `grouped_control`, `grouped_shared`. Each packet contains a provider request body and a mapping from unique question IDs to original request IDs and person IDs. Stable question IDs must remain unique even if person IDs or request IDs recur across boundaries. Return deterministic splits and explicit individual overflow errors.

- [ ] Create fixtures with shared observations and two different private reports (including identical text with different source or time). Assert that grouped shared state includes only exactly equivalent structured facts, that different reports remain in their owner's section, and that original contexts can be reconstructed without lost reasons, concerns or options. Assert the control retains complete individual contexts without factoring and every question points to the intended person and exact criteria.
- [ ] Verify option identity and labels, deterministic ordering and group assignment, splitting at the actual serialized UTF-8 budget, and visible failure when a single mandatory packet exceeds it. Include unmatched people as individual packets in all boundary-level comparisons. For provider limits that cannot support a person's existing staged choice path, report the case as excluded from matched batching and retain its individual baseline rather than silently truncate options.
- [ ] Prove the tests fail against an implementation that merges private facts or drops a required option; restore and run `..\.venv\Scripts\pytest.exe tests/test_batching_eval_packets.py -q` from `backend`.
- [ ] Implement the packet builder. Shared extraction uses an explicit allowlist of structured facts with matching source and time; ambiguous or non-identical values stay personal. Each grouped question instructs the provider to use the shared section and the named person's section. Preserve serialized bodies and a digest for evidence, without secrets.
- [ ] Commit the slice after focused tests pass.

## Task 3: Run controlled, recorded trials

**Files:** Create `backend/simulation/batching_eval/runner.py`, `backend/simulation/management/commands/evaluate_jev_batching.py`, `backend/tests/test_batching_eval_runner.py`; reuse safe route, timeout and validation behavior from the merged `backend/simulation/jev.py` without changing live worker behavior.

**Interfaces:** `run_trial(boundary, mode, packets, transport, clock) -> trial_record` stores trial and boundary IDs, randomized order seed, concurrency, each exact sanitized payload, response, question mapping, per-attempt timings, status, model and provider usage. Individual mode follows the current worker's concurrency and batch scheduling. Grouped modes use the same scheduling limit for their requests and include unmatched individual packets.

- [ ] With fake transport and a controllable clock, test correct mapping of responses where question order differs; missing, extra, malformed or wrong-person choices; timeout, retryable failure and exhaustion; mixed model IDs; and a batch with a failed sibling. Ensure no answers are applied to runs and a shared response's usage is recorded once. Prove a broken mapping and a missing-answer case fail before fixing.
- [ ] Add an offline command taking dataset path, output directory, route, explicit model, seed, group sizes, repeats, provider-call cap and estimated cost ceiling. Default to a dry run that reports planned calls and budget without contacting the provider. The paid mode must be explicitly selected, stop before the configured cap, and record unfinished trials as incomplete. Calculate a cost estimate from an explicitly supplied current price and measured request size assumptions, labeling it as an estimate; unknown cost is unknown, not zero.
- [ ] Alternate or seeded-randomize condition order per boundary; record actual ordering. Use the same recorded boundary and options in each mode. Repeat each individual and grouped condition at least twice for a specified subset, chosen and recorded before calls, so both baselines are measurable. Preserve result and attempt records in the output directory, never repository test fixtures or simulation tables.
- [ ] Run `..\.venv\Scripts\pytest.exe tests/test_batching_eval_runner.py -q` from `backend`, first with intentionally broken behavior to confirm meaningful failures, then restored. Confirm the dry run does not access the network.
- [ ] Commit the slice. Live paid evaluation is separate from tests and requires the configured budget and usable source dataset.

## Task 4: Analyze paired results and perspective checks

**Files:** Create `backend/simulation/batching_eval/analysis.py`, `backend/simulation/management/commands/report_jev_batching.py`, `backend/tests/test_batching_eval_analysis.py`; add controlled scenario fixtures under `backend/tests/fixtures/batching_eval/` without provider results.

**Interfaces:** `analyze(trials, dataset, seed) -> report` pairs only the same run, boundary, person, options and returned model version. It calculates selected-choice disagreement, total variation distance over matching option IDs, repeated-individual and repeated-group baselines, boundary-level wall time and cost, and exclusions. `render_report(report) -> str` writes an inspectable Markdown report plus structured JSON.

- [ ] Create controlled perspective packets where one person knows a road report and another does not; swap knowledge, reorder people and add a third person with conflicting knowledge. Preserve available options and identify expected distinctions. Run the same transformations in individual and grouped modes; record outputs for human inspection, not as fixed expected model choices.
- [ ] Test analysis with synthetic results whose disagreements, total variation distances and shared usage costs can be calculated independently. Cover mismatched option sets and model versions, absent usage/cost, retries, incomplete boundaries, ungroupable people, and a large individual baseline. Bootstrap paired differences by boundary with a recorded seed and 95% interval; when too few complete boundaries exist to estimate an interval, report inconclusive. Group repeatability is reported alongside the individual baseline.
- [ ] Implement the quality gate: no invalid/missing answers, no unresolved reproducible perspective leak, and grouped disagreement no more than five percentage points above repeated-individual disagreement. Inspect every sensitive-scenario discrepancy and each suspected leak; absent review makes the gate inconclusive. If the interval overlaps the difference threshold, the gate is inconclusive. Report total variation distributions separately without inventing a numerical pass threshold.
- [ ] Implement the benefit gate only after quality passes: at least 20% lower end-to-end boundary wall time, or 20% lower actual cost without materially increasing wall time. Define the latter conservatively as no more than 5% higher median boundary time, and report uncertainty; if timing or actual cost is unavailable or the interval makes the conclusion uncertain, mark it inconclusive. Split results by size and scenario and show failures, retries, exclusions, first-attempt and total timings/costs. Never treat shared batch usage as per-person usage.
- [ ] Produce a report recommending adoption, revision, or continued individual calls, or stating inconclusive when evidence is insufficient. Include dataset coverage, exact provider/model, seed, scope, limitations, perspective-case inspection and request construction differences. Do not auto-enable batching or modify simulation behavior.
- [ ] Prove synthetic tests fail under incorrect cost multiplication and probability comparison; restore and run `..\.venv\Scripts\pytest.exe tests/test_batching_eval_analysis.py -q` from `backend`. Commit the slice.

## Task 5: Bounded evaluation, documentation and handoff

**Files:** Modify `README.md` and the people/routines roadmap as appropriate after main's current iteration merges; retain the approved spec and active plan in the repository's adopted locations. Keep raw datasets and trial outputs in an explicitly named scratch directory, never in Git.

- [ ] Run the complete focused evaluation test suite: `..\.venv\Scripts\pytest.exe tests/test_batching_eval_dataset.py tests/test_batching_eval_packets.py tests/test_batching_eval_runner.py tests/test_batching_eval_analysis.py -q` from `backend`. Run any other relevant repository checks required by current guidance; the regular suite must not perform paid calls.
- [ ] Export eligible committed boundaries from available runs and report source counts and exclusions. Target 30-50 boundaries spanning the scenarios in the spec; if data are insufficient, report the missing categories and an inconclusive result. Do not start a run or invent observations merely to make a dataset appear complete.
- [ ] Verify current provider model, limits and pricing, select an explicit call cap and cost ceiling, run the dry-run estimate, then execute the bounded evaluation if within the authorized scope and budget. If actual cost data are absent or provider/model availability prevents a fair comparison, retain evidence and report inconclusive; do not assume missing cost is zero.
- [ ] Inspect sensitive discrepancies and perspective cases, generate the report, and include a recommendation supported by coverage, uncertainty and actual data. Record whether any grouping sizes or scenarios were unavailable.
- [ ] Document commands, local output custody and limitations in README; update the roadmap without marking worker integration complete. Review the branch against the spec and this plan, obtain a fresh whole-branch review, address material findings, and publish according to the user's instructions at execution time. Do not commit raw personal decision packets, provider responses or test-result receipts.
