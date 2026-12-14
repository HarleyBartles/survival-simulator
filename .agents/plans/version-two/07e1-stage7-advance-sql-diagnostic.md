# Stage 7 bounded advance-path SQL diagnostic implementation plan

> **For agentic workers:** Use `executing-plans` to carry out the approved diagnostic plan task by task. This artifact is plan-only and does not itself authorize execution.

**Goal:** Determine whether the recurring five-table advance-path `SELECT` observed in Runs 213-215 is emitted by the post-engine activity reload in `advance_run`, and whether its current-main execution plan merits a separate performance investigation.

**Architecture:** Add a narrowly gated diagnostic capture at the candidate queryset evaluation and use one fresh scripted run on a separately authorized helper-managed diagnostic worktree/database, after the four-profile project has met its cleanup trigger. Capture only SQL template, bind metadata, duration, returned row count, and explicit capture-site label. Run `EXPLAIN FORMAT=JSON` separately after the timed run window. The diagnostic must not retain parameter values, person data, full request/response packets, or broaden into a general query logger.

**Tech stack:** Django ORM, the existing scripted run profiler/API test client, MySQL `EXPLAIN FORMAT=JSON`, JSONL scratch output.

**Spec:** `Z:\_agent-scratch\survival-simulator\stage7-current-main-profile\advance-path-sql-callsite-mapping.md`.

**Execution strategy:** Sequential, one bounded diagnostic capture with a stop gate. Tests and review precede any separately authorized live diagnostic run.

**Repository base:** Current integration base is `main@108f30ea83ace9b44cb7ce4d0b11c8a0f69b5fa5`; target runtime source remains `main@e78550125c7d2cdc6046098b02346ff9bee670e5`. PR #166 added manager/deputy coverage scenarios and changed bootstrap shift-handoff logic that also applies to default `storm_hotel`. Subsequent PR #167, Stage 5 water-source planning and the Stage 7 provider-permission candidate changed documentation only; the candidate `advance_run` activity-reload source and profiler file are unchanged. The current-main diagnostic must run from the latest full source tree after rechecking those paths at execution. This plan does not change `.agents/plans/version-two/07e-stage7-current-main-profile.md` or authorize work on its four held arms.

At this base, `profile_longitudinal_run.py` SHA256 is `105C9921F57A6FDF52F2F99A4587F160F79BD083A0DA8E96B06C5660E971255C`. It omits a scenario from run creation, so the API selects default `storm_hotel`; its person-count limit is 112, while this diagnostic remains at 100 people and excludes both 112-person management-coverage variants. Confirm migration `0050_management_coverage_catalog` is applied in the fresh diagnostic database before creating the run.

**Evidence/spec:** `Z:\_agent-scratch\survival-simulator\stage7-current-main-profile\advance-path-sql-callsite-mapping.md` (SHA256 `91C70C317D7B33C3FA0035D4C29583CC35456CE000AE3C6FB3BC1820363C8FE2`, independent review PASS). The note maps the recurring five-table family to `world/services.py::advance_run`'s post-engine activity reload as the strongest candidate, not proven attribution. Runs 213-215 are pre-PR #164 and cannot establish current-main performance.

**Out of scope:** No index or query rewrite, concurrency changes, generalized SQL logging, changes to the four-profile JIT, profiling of real providers, hosted calls, or use of another session's DB/run. This is a diagnostic, not an implementation approval for any optimization. Do not start until the Session Manager explicitly opens a separate diagnostic slot after the current four-arm group settles, or gives a revised sequence.

## Files and ownership

- `world/services.py`: add the explicit capture boundary around evaluation of the existing activity reload queryset; preserve the normal queryset and output when capture is disabled.
- `world/management/commands/profile_longitudinal_run.py`: add a bounded opt-in flag/output path only if needed to turn the capture on from the existing in-process test-client harness. Do not change the four-profile command behavior/defaults.
- `world/test_services.py` (or the existing focused profiler-command test module): add reachability, non-match, privacy and cap tests for the capture. Confirm the final test module after source review; do not create a duplicate test home.
- Scratch only: sanitized capture and `EXPLAIN FORMAT=JSON` output under the diagnostic output directory named below. Do not commit run output or development receipts.

## Falsifiable decision

The diagnostic answers: **Does execution of the exact `advance_run` activity-reload queryset emit a `SELECT` over `world_activity`, `world_decisionrequest`, `world_location`, `world_receptioninquiryneed`, and `world_stafftask`, and what does its current-main plan/cardinality look like?**

- **Candidate confirmed:** The capture is taken around evaluation of that exact queryset, emits the five-table family, and records nonzero bind count and result cardinality. Preserve the exact normalized SQL, callsite label, types/counts, duration, and plan. This only confirms source attribution. A separate JIT is required before any optimization proposal.
- **Candidate not confirmed:** The queryset emits a different table set, or no matching statement is captured at the exact site. Stop this diagnostic; do not search all SQL or move the capture to another callsite. Reconcile the trace/parser/candidate hypothesis in a new reviewed plan.
- **No material cost indication:** The exact query is fast at observed cardinalities and its `EXPLAIN FORMAT=JSON` is consistent with the bounded row set/index access. Record “no action from this diagnostic”; do not infer that other queries are inexpensive.
- **Potential follow-up:** The captured statement has unexpectedly broad cardinality, high measured duration, or a plan that warrants investigation. Report evidence and request a separate plan/review before changing query shape or schema.

## Exact resource boundary

- The currently owned profile worktree is `Z:\_agent-worktrees\survival-simulator\codex\stage7-bounded-person-history`, project `survival-simulator-wt-b5f5b37a4b94b293`, database `survival_simulator_wt_b5f5b37a4b94b293`, port `55541`. It contains preserved Runs 212-215 and is authorized only for the separate four-profile JIT. Do not create the diagnostic run there.
- The manager's earlier hard cleanup instruction remains in force: after profile 4 completes or is stopped, save the reviewed profile summary and remove that exact project/container/network/volume within 24 hours. Do not delay that removal for this diagnostic or retain the profile DB for future reference. If the diagnostic cannot use a separate resource, it waits until after profile cleanup.
- Proposed diagnostic-only worktree: `Z:\_agent-worktrees\survival-simulator\codex\stage7-advance-sql-diagnostic`, branch `codex/stage7-advance-sql-diagnostic`, freshly based on current `main@108f30e`. Its Compose project, database, port and volume must be generated and recorded from the repository worktree helper after separate manager authorization; none exists or is authorized yet. Do not guess/reuse the current project's identity.
- Create one fresh 100-person `storm_hotel` scripted diagnostic run only after an implementation branch passes exact-head review and the manager authorizes this exact diagnostic worktree/resource. Exclude both 112-person management-coverage variants. Runtime code remains `e785501`; use a distinct output directory under `Z:\_agent-scratch\survival-simulator\stage7-current-main-profile\advance-sql-diagnostic-e785501\`. Preserve the exact generated resource identity in the diagnostic card before provisioning. Do not touch other sessions' resources or Runs 212-215.
- Cleanup: within 24 hours after the diagnostic evidence is reviewed and the diagnostic is merged or explicitly closed, verify no API/profiler is active and remove only the exact helper-generated diagnostic project/database volume/network/worktree. Preserve the diagnostic note and sanitized capture in scratch. Do not remove Runs 212-215 until their separate closeout permits it.

## Just-in-time execution steps

1. Refresh from the latest integration `main`, confirm the runtime pin and inspect the exact `advance_run` queryset and profiler/capture seams. Resolve any source drift before editing.
2. Add a small opt-in capture isolated to evaluation of the candidate queryset. Default behavior must be inert. The capture writes one bounded record per matching execution: run ID hash or pseudonymous identifier, source revision, capture-site label, normalized SQL template, parameter count and type sequence, elapsed time, result row count, and wall-clock-independent request revision. Never record bind values or person identifiers. Cap records and total output bytes; fail closed to “capture incomplete” if limits are exceeded.
3. Add focused tests that falsify the intended guarantees: a real test fixture reaches the exact queryset capture path; a mismatched statement is not recorded; sentinel secret/person values passed as bind values do not appear in serialized output; cap overflow is explicit. Use a narrow query capture, not a test that only asserts today's code structure.
4. Obtain independent exact-head review and required checks before any live diagnostic run. This implementation review must verify the opt-in is off by default, the capture cannot emit parameter values, the target callsite is the only capture site, and no profile/other session resource is accessed.
5. After this plan's review, any implementation must use a short-lived branch from refreshed `main` and pass fresh exact-head source review/checks. Wait for explicit manager authorization for the separate diagnostic slot and a fresh diagnostic-only worktree/database. First confirm that the four-profile project's 24-hour cleanup trigger is being met independently. Preflight the helper-generated diagnostic resource, current schema, empty run inventory, output-directory absence, process/API ownership, and current source head. Use only the scripted provider; do not call local or hosted models.
6. Run one bounded fresh current-main scripted diagnostic under ordinary run APIs with the capture enabled. Limit observation to one or a small fixed number of advance calls; stop when the target query is captured once at the exact site or a small cap of three matching attempts is reached. Do not retry provider/API failures or continue after an anomaly.
7. Outside the timed run interval, execute parameterized `EXPLAIN FORMAT=JSON` against the same disposable database using the captured statement's bind values transiently in process, or synthetic values with the same types/cardinality if exact values are not needed for the plan. Never interpolate values into command text, print them, or serialize them; retain only the SQL template, bind count/type metadata, row cardinality, and sanitized plan JSON. If the database/driver requires logging or persistence of bind values, stop and redesign this step. Do not run `EXPLAIN ANALYZE` during the profile/diagnostic window. If placeholder count materially varies across captured advances, capture one low and one high observed cardinality; otherwise one is sufficient.
8. Review output for secrets/person data, independently check the evidence against the falsifiable decision table, record exact source/run/query counts and limits in scratch, then disable/remove the opt-in instrumentation unless separately accepted. Keep the original four-profile JIT and results unchanged.

## Validation and stop conditions

- Static and focused test validation must establish that the exact capture site is reachable and output contains no input values; see task 3. Do not add unrelated tests.
- One captured statement is sufficient to confirm the candidate source attribution, but not to establish a stable bottleneck or justify an optimization. Three misses at the exact candidate site are sufficient to stop and reject this callsite hypothesis for the observed family.
- Stop and preserve evidence on schema mismatch, unexpected existing run/resource, output-cap overflow, statement mismatch, person/secret leakage, API failure, current source drift, or any nonzero provider attempt. Do not broaden capture or retry in the same run.
- Final report must say whether attribution was confirmed, give safe bind-count/type/cardinality/duration/plan evidence, distinguish empty/slow observations from performance conclusions, and state “no optimization selected” unless a separate reviewed JIT establishes one.

## Handoff

This is a plan-only artifact. The current task ends at exact-head independent review of this plan. No code, DB, API, run, provider, model, Docker, or profile activity is authorized by this document alone. Any execution requires fresh exact-head source review/checks, creation of a distinct helper-managed worktree/database after the profile project is released, and a separate explicit Session Manager slot.
