# Stage 6b: Notice-writing skill harness and evaluation

> **For agentic workers:** Use the `executing-plans` skill to implement this plan task by task. Use fresh independent review before merge.

**Goal:** Measure whether a versioned writing skill or examples improve guest-notice wording or request traceability, then exercise only the supported candidate through the injected-report engine scenario.

**Architecture:** The engine owns work eligibility, selected claims, time and causal records; d1 chooses among eligible options; a bounded request builder supplies frozen author-known claims and a selected application skill to Qwen; the reader interpreter receives only posted text and reader-owned context. Controlled prompt comparisons and semantic scoring stay off the simulation hot path. Persist the accepted request snapshot in an append-only task-acceptance event, with a stable event-sequence link on the task.

**Tech Stack:** Python, Django, existing `httpx`, Ollama Qwen3.5:4b, OpenRouter Qwen3.5:9b, local d1:3b, existing MySQL test setup.

**Spec:** [Notice-writing skill harness experiment](../../research/version-two/notice-writing-skill-harness-experiment.md) and [hotel accommodation/communication design](../../../docs/v2/hotel-accommodation-sleep-and-coverage.md).

**Execution Strategy:** `executing-plans` - tasks are sequential because later comparisons use the exact frozen skill text, provider request snapshots and adjudication rubric from earlier tasks. Parallel prompt authorship would contaminate condition independence and label custody.

**Current branch/base:** `codex/notice-skill-harness-eval`, created from accommodation side-branch head `ecfff43` after Stage 6a PR #88 merged. Current v2 head is `1ef6411` (PR #91); no newer v2 commits were present at plan time. The isolated main meal-service checkout is separate and must not be edited or switched.

## Global Constraints

- Preserve the engine's current 24 whitespace-delimited word limit; do not introduce per-request budgets in this slice.
- Preserve source provenance in author knowledge and causal records; guest wording need not repeat it. A false named source remains a defect.
- d1 selects only engine-eligible choices; Qwen writes only the selected message; the engine performs posting and reader interpretation remains owner-scoped.
- Keep credentials out of snapshots, logs and scratch artifacts; resolve secrets only at provider-call time.
- No bootstrap behavior is in scope. The current `BOOTSTRAP_RULESET_ID` is `storm-hotel-bootstrap-v17`; keep it unless implementation changes bootstrap behavior, and prove the explicit legacy-run policy before any compatibility change.
- Record malformed, over-limit and semantically bad outputs. Do not silently truncate, repair, filter mutants or treat a judge score as truth.
- Preserve shared simulation runs and the main meal-service checkout. Django test databases may be created/destroyed by the test runner. Any live engine run must use a new identified disposable database and the local simulation operations runbook.
- No permanent semantic cutoff, held-out population accuracy claim, broad reach claim or v2 integration is implied.

## Review Focus

- The baseline skill must produce the exact same serialized local and hosted provider requests as current direct prompting; an equality test that shares only one builder path is insufficient.
- A skill registry edit after acceptance must not change an owned task's frozen skill, claim text or provider settings; source evidence must still be rechecked before generation.
- A missing or corrupt snapshot must make no provider call and must not expose an endless identical Resume choice; the manager needs an explicit recorded reissue/release path.
- A local structural failure, total provider failure and saved-result replay must preserve the existing one-fallback, owned-task and no-duplicate-post behavior.
- The reader interpreter must never receive the author's hidden intent, source report, skill instructions or d1 judgment context.

---

## Task 1: Pin request contract and implement the isolated comparison harness

**Files:**
- Create: `world/notice_skills.py`
- Modify: `world/communication.py`
- Test: `world/test_communication.py`
- Create scratch-only: case set, generation scripts, manifest and raw results under `Z:\_agent-scratch\survival-simulator\notice-skill-harness-stage6b\`

**Interfaces:**
- `NoticeSkillSnapshot` contains `skill_id`, `version`, exact instruction text, exact examples (empty for no-example conditions), and SHA-256 of canonical UTF-8 content.
- `NoticeProviderProfile` contains provider order, local/hosted model IDs, endpoint URLs, temperatures, token caps, local `think`, hosted reasoning setting, fixed 24-word budget, and a stable profile ID. It never contains an API key.
- `build_notice_prompt(claims, skill_snapshot, *, audience="guests", word_limit=24)` returns deterministic prompt text. With the baseline skill and `audience="guests"`, it must be byte-for-byte equivalent to the current `notice_prompt(claims)`.
- Conditions are A current direct prompt, B baseline skill producing the same request, C concise skill, and D concise skill plus selected examples. The typed renderer is a separate deterministic control.

- [x] **Step 1: Add behavior tests for the prompt and provider-body boundary.** Capture actual `httpx` requests with `MockTransport` for A and B. Assert byte-for-byte prompt and complete JSON body equality for local Ollama, default hosted Qwen3.5:9b, and an alternate hosted model. Assert the default hosted model keeps `reasoning_effort="none"` and the alternate model omits it. Assert empty claims fail before any request.
- [x] **Step 2: Prove the tests detect meaningful differences.** Temporarily mutate the baseline skill instruction, local token cap, hosted reasoning field and alternate-model branch one at a time; run the relevant test and observe failure; restore each mutation and rerun. Do not add a test that only checks that a helper calls itself.
- [x] **Step 3: Implement immutable skill definitions and deterministic request construction.** Define baseline, concise and concise-with-examples versions as explicit application-owned constants; do not discover arbitrary files or let the model select tools/skills. Hash exact content. Keep the current direct function as the baseline compatibility path.
- [x] **Step 4: Verify focused unit tests.** Run `python manage.py test world.test_communication`. Confirm reader interpretation prompt construction and provider behavior remain unchanged.
- [x] **Step 5: Commit the bounded request-builder change.** Stage only `world/notice_skills.py`, `world/communication.py`, and `world/test_communication.py`.

## Task 2: Freeze and run the paired local/hosted comparison

**Files:**
- Modify scratch-only: `cases.json`, condition runner, manifest and outputs under `Z:\_agent-scratch\survival-simulator\notice-skill-harness-stage6b\`
- No raw generations, provider payloads or secrets are committed to Git.

**Interfaces:**
- Each case has an ID, source facts, intended reader message, explicit selected claims, audience, fixed `word_limit=24`, and structural expectation. The 12 cases are new and are not H/U examples or demonstrations shown to skill conditions.
- Condition order uses recorded seed `20261212`; calls are serial and interleaved to reduce resource-order effects. Each local condition/case receives three attempts (144 attempted calls total). The matched hosted subset is frozen before outputs as N02 (qualified time), N04 (scope), N06 (unknown timing), and N10 (urgent warning), each across four conditions once (16 attempted calls).
- Local profile: Qwen3.5:4b, temperature 0.7, `think=false`, `num_predict=80`. Hosted profile: `qwen/qwen3.5-9b`, temperature 0.7, `max_tokens=80`, `reasoning_effort=none`. The production local-first fallback is tested separately; a failed local provider sample is not replaced by hosted output in the paired provider comparison.

- [x] **Step 1: Freeze the 12 case inputs, skill texts, request profiles and rubric.** Avoid H/U scenario reuse and skill-example overlap. Use guest audience in all 12 cases except N11, a staff-audience prompt-construction probe. Extend the direct prompt's audience parameter while keeping the default guest prompt byte-for-byte unchanged; this probe is synthetic and does not change the engine's fixed guest audience. Hash each file and record model/runtime versions before any generation call.
- [x] **Step 2: Select the hosted subset and interleaving before seeing outputs.** Retain the N02/N04/N06/N10 mapping; write the complete per-case condition order to the manifest from seed `20261212`.
- [x] **Step 3: Run all 144 local attempts, 16 hosted attempts and 12 typed-renderer outputs.** Preserve every success, empty response, over-limit draft, transport failure and fallback result. Record exact request/body hash, model/profile/digest where available, runtime version, usage and cost if reported, elapsed time, attempt number and word count. Do not restart and overwrite partial output.
- [x] **Step 4: Verify the manifest and request equivalence.** Recompute hashes and confirm A/B body equivalence for every frozen case. Record renderer word-limit failures separately. Compare only paired case outputs and repeats; do not treat repeats as independent scenarios.
- [x] **Step 5: Preserve raw results and a concise summary in scratch.** Do not commit raw model output to the repository.

## Task 3: Adjudicate wording and compare d1 without a permanent gate

**Files:**
- Create scratch-only masked adjudication worksheet and separate condition/provider key in the Stage 6b scratch directory.
- Update: `.agents/research/version-two/notice-writing-skill-harness-experiment.md` only after labels and scores are recorded.

- [x] **Step 1: Prepare the fixed human-review sample.** Masked 76 first-repeat outputs were prepared; exact duplicates were collapsed for adjudication while preserving all references, and structural failures were retained separately.
- [x] **Step 2: Adjudicate against source facts and intended reader messages.** Assistant-proposed judgments covered 63 unique wordings / 71 valid references. The user approved the recommendations. Labels permit compression and provenance omission, and preserve ambiguity, scope changes, unsupported additions and plausible misunderstandings.
- [x] **Step 3: Freeze adjudications before revealing provider/condition labels or d1 scores.** The user-approved adjudications were frozen before condition-key reveal and d1 scoring. The 14 H/U labels were not reused.
- [x] **Step 4: Score the same adjudicated outputs with local d1 broad and atomic questions.** All 126 requests completed; 5 structural over-limit outputs received no semantic label. Broad false accepts/rejects at .50/.75/.90 were 6/0, 4/1 and 1/9; atomic were 6/1, 5/1 and 1/10. No threshold was selected.
- [x] **Step 5: Compare A/B request equivalence and C/D paired outcomes.** Exact A/B request bodies matched. B tied direct on all 12 local first-repeat cases; C was worse on 2 and tied on 10; D was worse on 3 and tied on 9. Full repetition, provider, structural, latency, token and cost records remain in scratch.

## Task 4: Integrate only the supported request path and prove it in the engine

**Files, only if the Stage 6b decision selects the harness or a skill:**
- Modify: `world/communication.py`, `world/services.py`, `world/models.py`, and relevant `world/rules.py` / `world/decision.py` only if the typed task contract requires it.
- Create migration from the current graph, whose leaf is `0036_merge_notice_and_accommodation_meal_slots`.
- Test: `world/test_communication.py`, `world/test_services.py`, `world/test_rules.py`, and `world/test_engine.py` for the changed contracts.

**Acceptance snapshot contract:** At the initial task acceptance, store an append-only acceptance event containing task/run/owner, selected intent and claim IDs, exact selected claim text, audience, board, fixed word cap, skill ID/version/full content/hash, provider profile/settings without credentials, and a hash of the canonical snapshot. Mark every new acceptance event and the `StaffTask` row with `notice_snapshot_schema_version=1` in the same transaction. The migration gives existing tasks schema version `0`; accepting a legacy task moves it to `1`. Store a nullable acceptance-event sequence on `StaffTask`; do not use the mutable `causal_event` pointer as the only lookup. At completion, load the snapshot by run plus sequence, verify run/task/owner/event identity and both schema markers and hashes, recheck the manager's source evidence, then generate from the frozen claim text and skill. Carry the same link across pause/resume. Record exact effective request settings and attempts. Resolve credentials at call time and never persist authorization headers. If a frozen model/profile is unavailable, preserve the failed attempt and use only the already-frozen hosted fallback; never silently substitute another profile.

**Legacy and corruption policy:** Treat a task as legacy only when its migration-backed schema version is `0` and every matching `OFFER_ACCEPTED` event for its task code lacks the schema marker. Do not reconstruct a generation request or select one historical acceptance when an old task has zero or multiple matching acceptance events. Make no provider call; record `legacy_reaccept_required` plus all matching event sequences, keep the task owned and paused, suppress Resume and Defer, and expose the existing Release action with “release for a new wording request” semantics. The manager can then accept the available task again; that new acceptance freezes the request under schema version 1. This explicit reacceptance preserves old tasks/events without inventing their acceptance-time provider profile and also resolves ambiguous legacy event histories. Any mismatch between task/event schema versions, or any version-1 task with a missing link, snapshot or hash, is corruption: make no provider call and use the same explicit release/reaccept path. If no source event supports the needed claims, record a terminal failure, release ownership, and do not reissue the notice task.

- [ ] **Step 1: Add regression-gap tests before implementation.** Cover snapshot persistence and both schema markers at acceptance, immutable behavior after registry changes, exact accepted claims despite a changed claim-text registry, evidence recheck, model/profile freezing, secret exclusion, legacy reaccept-required behavior including multiple old acceptance events, corrupt-snapshot no-call behavior, explicit release/reaccept, provider fallback/total failure, task ownership/resume and saved-result replay without another provider call. Reuse existing coverage where it already exercises a contract.
- [ ] **Step 2: Prove each new critical test can fail.** Mutate away the stable snapshot link, classify a schema-v1 task with a missing pointer as legacy, reload skill by current version, skip hash validation, omit source recheck, offer Resume for a corrupt snapshot, and duplicate the provider call on replay; observe the corresponding targeted failures and restore each mutation before running the final focused suite.
- [ ] **Step 3: Implement the acceptance event snapshot and stable task link.** Add a forward migration for the schema-version marker and nullable acceptance-event sequence; default existing tasks to legacy version 0. Set event and task markers to 1 with the acceptance snapshot in one transaction. Do not rewrite existing migrations. Preserve `causal_event` as the latest lifecycle event. Keep source-evidence validation and network calls outside the persistence transaction with existing revision/idempotency checks.
- [ ] **Step 4: Implement the explicit legacy and corruption behavior.** Prove a missing link with a new event schema marker cannot be mistaken for a legacy task. No current registry or environment change may silently reinterpret a task accepted under a different snapshot. Preserve the original evidence and record release/reissue events.
- [ ] **Step 5: Run focused tests and migration checks.** Run `python manage.py test world.test_communication world.test_services world.test_rules world.test_engine`; run `python manage.py check`, `python manage.py makemigrations --check --dry-run`, and `git diff --check`. Test runner-created databases must self-destroy. For any live run, follow `.agents/skills/local-simulation-operations/SKILL.md` and `.agents/runbooks/local-simulation-schema-and-runs.md`; never clear the shared app database.
- [ ] **Step 6: Run the existing opt-in injected-report scenario on a fresh isolated database.** Trace source report, owner evidence, d1 choice, accepted snapshot, skill/hash, Qwen output, posting, actual reader and owner-scoped interpretation. Use one forced eligible read for reachability and an unforced run when practical; report them separately. Exercise local Qwen and one controlled hosted fallback. Do not claim population reach or semantic quality from a forced reader.
- [x] **Step 7: Keep or remove conditional runtime integration from the evidence.** No candidate beat direct prompting. Removed `world/notice_skills.py` and the temporary skill/audience arguments from `world/communication.py`; retained the direct path. Stage 6a remains the real-engine baseline, with no Stage 6b engine integration.

## Task 5: Close the slice and reconcile the roadmap

**Files:**
- Update: `.agents/research/version-two/notice-writing-skill-harness-experiment.md`, `.agents/roadmaps/version-two/feature-map.md`, and this plan. The stage roadmap was retired after its durable scope was consolidated into the master roadmap.
- No change to `.agents/roadmaps/version-two/roadmap.md` unless evidence supports a separate v2 disposition.

- [x] Update evidence with exact case counts, adjudication coverage, score mismatches, cost/latency, model/settings and limits. All calls completed; five over-limit outputs are structural failures. Raw outputs remain in scratch, and synthetic labels are identified as assistant-proposed/user-approved rather than independent truth.
- [x] Run `git diff --check`; run applicable repository hooks through normal commit. `git diff --check` passed for the final PR range. Commits completed without invoking a blocking local full gate; the plan does not authorize running the full gate locally.
- [x] Obtain a fresh independent review of the exact final head, verify the current side-branch base, PR checks and protection/ruleset state. Whole-branch review at `6730632` found documentation issues; they were corrected, and the exact-head fix review was green at `ad9197e`. PR #93 merged to `codex/hotel-accommodation-coverage` at `fb97526`; GitHub reported no checks, the target was unprotected and no rulesets were returned.
- [x] Mark Stage 6b's observed disposition and keep Stage 2/3b dependencies, Stage 6c manager/deputy coverage and later notice lifecycle distinct. Fetched upstream before the next slice: `codex/version-2-simpy` remained `1ef6411`; merged side branch was `fb97526`, based on that exact v2 head.

## Stage exit

Stage 6b exits when the frozen paired comparison and its adjudication status are accurately reported; A/B equivalence and chosen disposition are established; a supported candidate is either proved through the existing engine path or explicitly rejected with the direct path retained; all remaining gates, human-review gaps and limitations are recorded; and final-head review/PR integration follow the accommodation workflow. No permanent threshold or v2 integration is a success criterion.
