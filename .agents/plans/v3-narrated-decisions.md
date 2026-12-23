# V3 narrated decisions and persistent personal belief memory

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Status:** Active on `codex/v3-simpy`, with typed-history and sleep outcomes verified; this slice adds directly experienced housekeeper outcomes to bounded owner history.

**Goal:** Persist optional, source-bound Qwen beliefs as private person state and deliver them with typed history to later same-person Qwen and D1 choices.

**Architecture:** Keep the frozen engine packet and exact options authoritative. Project an allowlisted typed narrator input from one owner's packet and prior applied choices; validate every proposed source against that exact input. Save scene and proposals on the choice, then commit belief rows atomically with the applied choice under the existing Run fence. Later packets contain at most five active same-person beliefs. Qwen may return none. Revisions and retractions preserve history, and no belief changes mechanical facts or outcomes.

**Tech Stack:** Django, MySQL, Pydantic, existing v3 Run worker, SimPy, local Qwen and the shared `ProviderInvocation` / `ProviderSubmission` ledger.

**Spec:** [ADR-0065](../../docs/decisions/0065-persist-optional-v3-personal-beliefs.md), [ADR-0061](../../docs/decisions/0061-narrated-v3-decisions.md), [ADR-0057](../../docs/decisions/0057-durable-provider-submission-history-and-ambiguous-recovery.md), and the preserved [narrator implementation guide](Z:/_agent-scratch/survival-simulator/codex-v3-packet-language-spike/IMPLEMENTATION-GUIDE.md).

**Execution Strategy:** `executing-plans` - packet, narrator, belief persistence, application and recovery form one fenced state machine and the user directed sole ownership.

## Global constraints

- Preserve historical v2 Run, study and provider-attempt reads; do not rewrite or delete stored historical data.
- Do not alter the spike worktree or its uncommitted files; selectively port behavior and regenerate migrations from this branch.
- A belief is subjective person state, may be mistaken, and never becomes `Evidence`, an event, global notice understanding, or a world fact.
- Empty belief output is valid. Do not force proposals from hunger, fatigue, sleep, work, or repeated experience.
- Persist only exact source references supplied in the same owner-scoped narrator input; record uncertainty, input digest, person, Run, source choice, provider submission, model and prompt version.
- Bound narrator history to five earlier applied choices and D1 belief memory to five active beliefs for that same person. Persist older rows for provenance and correction history.
- The engine retains exact option IDs, eligibility, outcomes and packet state. D1 is the only chooser. Raw packet fallback remains available.
- One `ProviderInvocation` has one source choice; Qwen scene and D1 POSTs use separate write-ahead submissions. No synthetic v2 attempts, implicit retry, or request sent from inside a SQL transaction.
- Reject stale Run revision, decision-state version, packet digest, choice status, owner or fence before any durable scene/belief write.
- No private belief text or Qwen input is added to shared Run or public history projections.

## Review focus

- Prior choice entries are typed all the way through schema construction, validation and render; dict indexing must fail a test.
- A second guest and a staff member with distinct marker beliefs never appear in the first guest's narrator or D1 input.
- A Qwen proposal with an invented source, malformed uncertainty, foreign owner or invalid revision target falls back without belief writes.
- Scene recovery reuses a saved result; an ambiguous Qwen or D1 POST is not retried; a stale worker cannot persist a belief or its correction.
- A real Qwen belief is not presumed. Use realistic person situations and continue live exploration until an organic valid proposal reaches a later same-person D1 packet.

---

### Task 1: Make narrator history and belief proposals typed and source-bound

**Files:** `world/v3/narrator_contract.py`, `world/v3/presentation.py`, `world/v3/tests.py`.

**Interfaces:** `NarratorHistoryEntry` carries typed prior belief summaries; `NarratorInput` carries bounded active personal beliefs and source references; `ProposedBelief` carries `claim`, `uncertainty`, `source_ids`, and optional `revision_of`. `NarratorOutput` accepts zero to two proposals and zero to two exact active-belief retractions. `narrator_payload()` is the only JSON serialization boundary.

- [x] Add a failure-first test with a typed history entry containing a typed belief; exercise payload, constrained schema, response validation and rendering. Temporarily change one typed access to dictionary indexing, prove this test fails with `TypeError: 'NarratorHistoryEntry' object is not subscriptable`, restore it and prove the test passes.
- [x] Derive stable source IDs from the actual owner input: current situation, supported evidence, notice interpretations, prior applied choice IDs, and active belief IDs. Unknown packet types still trigger visible raw fallback; do not treat unlisted facts as absent.
- [x] Validate exact source membership, unique IDs, nonempty bounded claims, finite uncertainty in `[0, 1]`, active revision targets, and exact frozen option coverage. Unsupported input kinds keep raw D1 fallback and expose a reason.
- [x] Let an empty belief list validate and render without adding or implying proposal state.
- [x] Keep prior-choice, prior-belief and correction context typed through all Python operations; dump to JSON only for the provider payload and saved choice record.
- [x] Link consumed or unclaimed meal outcomes to the originating choice and make directly experienced outcomes available in that owner's bounded history.
- [x] Link housekeeping DND, access refusal/timeout and completed-cleaning outcomes to the housekeeper's own prior applied work choice.
- [x] Keep source references unique when a belief appears in both active memory and recent owner history. Reject unsupported scene belief claims and current-fact proposals while allowing empty belief output.

**Exit:** A realistic guest and staff packet can narrate, a typed history path is failure-first covered, and malformed or foreign source references cannot render as an accepted scene.

### Task 2: Add durable owner-private beliefs and later packet projection

**Files:** `world/models.py`, next migration after `0091_v3_guest_fatigue_sleep_episode.py`, `world/codex.py`, `world/v3/choices.py`, `world/v3/tests.py`.

**Interfaces:** Add `V3PersonBelief` with Run, owner, originating choice and Qwen submission, ordinal, claim, bounded uncertainty, exact source IDs and input digest, model/prompt version, simulation time, status, and optional `revision_of`. Add a typed `PersonalBeliefMemory` to `DecisionPacket`. Current packets select at most five active same-person rows in deterministic time/ID order.

- [ ] Add tests that reject a cross-Run or cross-person origin, source references absent from the saved input, invalid uncertainty, duplicate ordinal, self/cross-owner/cross-Run revision, and revision of a non-active belief.
- [ ] Prove old packets without personal belief memory still validate and old v2 Run, study and provider projections do not return belief records.
- [x] Generate a forward migration from `0091`, preserve the pre-existing experimental table untouched, and check constraints/indexes for bounded uncertainty and per-choice ordinal. Do not copy spike migrations `0087` or `0088`.
- [x] Bump the decision packet contract version while retaining parser support for recorded prior versions. Freeze active beliefs only by the `Person` owning the current v3 choice, never by caller-supplied IDs.
- [x] Prove a second guest and staff member's marker claims remain in their own packet and recent history, and are absent from another guest's packet, typed memory and recent history.

**Exit:** A same-person active belief is frozen into a later raw D1 packet with uncertainty and provenance, while historical rows remain inaccessible from other owners and public history.

### Task 3: Commit optional beliefs with applied choices and recover under fencing

**Files:** `world/v3/presentation.py`, `world/v3/choices.py`, `world/v3/worker.py`, `world/provider_attempt_history.py` only if its current invariants prove a required gap, `world/v3/tests.py`, new belief recovery tests.

**Interfaces:** A validated scene stores its exact input, digest, typed narration, optional proposals and exact presentation submission identity. One shared helper persists proposals/retractions only inside the SQL transaction that changes an answered choice to `APPLIED`; idempotency is enforced by originating choice and ordinal. Revisions create a new row and supersede only the named same-person active predecessor. Retractions preserve the original row and provenance while changing its status.

- [x] Prove raw fallback cannot persist a belief even when malformed saved narration, a matching answered submission, and current digests are present; prove answered-but-unapplied proposals have no belief row.
- [x] Prove invalid Qwen narration and empty belief output create no rows on live Runs 51 and 53; the separate-connection stale Qwen test also proves no row is written after fencing.
- [x] Prove typed Qwen proposals from guest meal, sleep and staff work contexts can be stored without changing the selected mechanics; sleep and staff tests assert the nap/visit outcome and exact source IDs.
- [x] Prove an explicit correction leaves the old text/source/input digest immutable and links the new row; an explicit retraction preserves the old row. The lifecycle test failed when the supersede transition was disabled, then passed after restoration.
- [x] Prove a valid Qwen-shaped proposal persists with an applied choice and reaches the same person's later frozen packet with its source and uncertainty.
- [x] Extend the saved-scene recovery test to release and reacquire the Run owner, reuse the saved scene without a second Qwen POST, resolve D1 under the successor, and apply exactly one linked belief row.
- [x] Exercise a stale Qwen scene writer on a separate MySQL connection: after successor takeover, it cannot persist the scene, belief, Run revision, status, event or answer. Recovery marks the sole started scene submission ambiguous and does not POST Qwen again. Existing independent D1 and committed-snapshot tests cover separate connections on the decision and snapshot paths.
- [x] Verify one invocation has exactly one `V3ChoiceRequest` source and separate Qwen and D1 submissions. Recovery tests check generation ownership and no repost; persistence checks the current packet digest, exact typed-input digest, private owner metadata and answered Qwen submission before writes.

**Exit:** Applied optional beliefs are durable exactly once under the current fence, and interrupted/stale providers cannot create or revise them.

### Task 4: Prove live same-person Qwen-to-D1 continuity and review

**Files:** `world/v3/tests.py`, `world/v3/test_beliefs.py`, ADR/index, this plan, only necessary schema/API tests.

- [x] Assess realistic guest and staff scene claims against each owner's evidence, uncertainty and options. Run 51 shows unsupported 4B belief fallback; Run 53 shows a grounded 9B scene with no forced beliefs and both choices, followed by a real D1 answer. Run 50 shows correct 4B supervisor direction. Keep unsupported claims and raw fallback visible.
- [x] On local MySQL Run 44, Qwen `qwen3.5:9b` naturally proposed and persisted a situation-sourced hunger appraisal for `guest-001` with uncertainty 0.6; the same person's later frozen D1 packet and typed Qwen input included the active claim. No proposal was injected.
- [x] Record observed Qwen model/destination and D1 provider/destination from actual submissions: Qwen 9B via local Ollama; System One `d1:3b-v2-32768` via local System One. One belief-rich Qwen response fell back on `invalid_response`; later belief-rich scenes succeeded and their D1 submissions answered. No hosted Jev fallback was used in these observations.
- [x] Repeat live same-person generated-belief continuity after the current private owner and exact typed-input digest fences. Run 58's post-fence Qwen 4B scene saved an optional guest belief with exact source, owner, input digest and answered submission provenance; after worker interruption and sleep recovery, the same owner's later Qwen input and frozen D1 packet both carried that belief, and local System One answered the choice.
- [x] Run the focused v3, sleep and provider-attempt MySQL suite (100 tests), Django checks and migration check. Exact-head CI on `cdcd102f` passed full Django/MySQL tests, OpenAPI validation, migration check, frontend checks, Vitest and tools pytest. The first Vitest attempt timed out in two `appShell` tests; rerunning that job passed.
- [ ] Obtain the remaining whole-diff review and repeat live belief continuity under the current owner/input fences. Keep the PR unmerged and the broader v3 goal active until the brief's remaining review and live-run gates pass.

**Exit:** Real generated belief continuity, saved-scene recovery, privacy boundaries, two-connection fencing and applicable exact-head gates have direct current evidence.

### Latest local evidence

On fresh owner-isolated MySQL Run 44 (seed 20261237), Qwen `qwen3.5:9b` used local Ollama and System One `d1:3b-v2-32768` used local System One. Guest choice 486 used the v5 prompt with three typed prior history entries; Qwen proposed “The hunger pressure is significant enough to warrant immediate attention.” from `situation` with uncertainty 0.6. Applying the choice persisted an active owner belief. The same guest's later choice 489 carried that exact claim and uncertainty in both the raw frozen D1 packet and typed narrator input; System One answered `sleep:nap`, while Qwen fell back on an invalid response. Later Qwen scenes 491 (v5) and 492 (v6) successfully received the same typed belief with prior history and produced answered System One decisions. Choice 491 referred to the belief as the guest's own thought and the renderer emitted it once without a duplicate structured line; choice 492 likewise referred to it as the guest's thought and rendered it without duplicate belief lines. No hosted Jev fallback was used. A prior exploratory Run 43's factual availability statement was rejected from acceptance. Run 43 also survived a worker stop/restart with an active nap and settled once at the persisted wake time. These are owner-isolated local Runs plus separate-connection tests on the worktree MySQL database; they do not replace hosted-provider runs or the final review gate.

On local MySQL Run 49 (seed 1222), Qwen `qwen3.5:4b` received guest choice 497 through the v9 prompt after the owner had accumulated choice history. It proposed an unsupported “situation report” despite the prompt constraint; the typed semantic guard rejected it as `unsupported_report_claim`, and the saved presentation retained the raw-D1 fallback state. System One `d1:3b-v2-32768` answered the unchanged frozen packet (`meal:standard`); no hosted Jev fallback was used. This demonstrates the negative path on a live guest choice, not successful v9 narration or staff-direction coverage. The independent contract test for a reversed supervisor report passes, and disabling that guard made the test fail before the guard was restored. Run 49's first worker advance also persisted a hunger boundary without changing the provider packet's ownership or mechanics. The user clarified that sleeping occupants display DND: the housekeeper does not knock, records `not_done_dnd`, and moves to another due room. Existing v3 implementation and worker journey tests assert no knock, no consent, and next-room progression.

At `f045763d`, exact-head CI passed Django, frontend lint/build, Vitest and tools pytest. Follow-on local validation added the applied belief correction and retraction lifecycle test; the v3, sleep and provider-attempt suites then passed 95 tests, Django checks passed and migration check reported no changes. The correction test was failure-first validated by removing the prior belief's `SUPERSEDED` transition, which produced an assertion failure; the transition was restored.

On current local edits after `a334c140`, applied belief persistence requires `state=ready`, `source=qwen`, an exact packet digest, an exact typed-input digest, private `owner_person_id` metadata matching the choice owner, and an answered presentation submission tied to the same choice. The typed Qwen input itself remains free of person IDs. Failure-first mutations removing the source, input-digest, and owner checks each caused the negative test to fail with an incorrectly persisted belief. The guards were restored. The raw-fallback test exercises the actual applied-choice transaction, and the continuity test proves no belief is written while the choice is merely answered.

Live Run 50 exposed two 4B grounding issues and a custody detail: Qwen v10 produced a correct staff scene naming the Hotel manager as supervisor, while the sole eligible housekeeping option was answered by the engine without a D1 POST. On a later guest choice with two options, Qwen proposed the option reason as a personal belief; the scene and actual System One D1 answer were recorded, but the updated validator now rejects that belief as a current fact. The narrator input intentionally contains no person ID, so the owner fence uses private `owner_person_id` presentation metadata that is not part of the prompt. On v11 Run 51, Qwen 4B again proposed the same current option fact; the real Qwen submission was marked invalid, raw D1 fallback preserved the exact packet, System One answered `meal:standard`, and no belief row was created. This verifies the required failure path with distinct local Qwen and System One submissions.

Prompt construction is now conditional: a guest with no reported evidence receives no report-related instruction, while a staff member receives the direct-supervisor direction sentence. Focused tests inspect both generated prompts, ensure the private owner metadata is absent, and reject a proposed belief that exactly restates an option reason. The v3/sleep/provider-attempt suite passes 100 tests on current local edits; Django checks and migration check pass. Full exact-head CI for these edits remains pending.

Current v11 live evidence: owner-isolated MySQL Run 53, guest choice 503, Qwen `qwen3.5:9b` via local Ollama, and System One `d1:3b-v2-32768` via local System One. Qwen returned a grounded second-person scene with an empty belief list, preserving both frozen choices. D1 submitted and selected `meal:standard`; the applied choice persisted owner metadata with no belief rows. This is one successful live scene and is not calibration evidence. Run 51 with Qwen 4B generated a current-option belief and correctly fell back to the unchanged D1 packet. The worktree `.env` was restored to `qwen3.5:4b` after the bounded 9B run, and its worker was stopped.

On owner-isolated local MySQL Run 54 (seed 20261223), Qwen `qwen3.5:4b` on the first guest choice proposed a current option fact; the guard rejected it and local System One `d1:3b-v2-32768` chose `meal:standard`. A later 4B scene received one same-person prior choice and fell back for the same `belief_is_current_fact` reason, not a history-type error. The guest then completed the meal and, with two prior choices in its saved input, Qwen `qwen3.5:9b` produced a valid scene and local System One chose `sleep:natural` from two eligible options. After the worker was stopped while the guest was sleeping, a successor worker reconstructed Run 54 from SQL and settled the natural sleep once at its durable wake time, 97328; DND cleared with the completed episode. Later Qwen 9B scenes received three and four same-person prior choices and remained valid; the four-choice input included the sleep choice, and the model returned no beliefs. The generated prose repeated some history that the renderer also appended, and meal outcomes could render a duplicate terminal period. Punctuation-aware rendering now avoids duplicate terminal punctuation and its test failed before the fix. Completed natural sleep and capped-nap outcomes are now projected into later same-person history as experienced outcomes; both behavior paths have checks, and the natural-wake projection test failed before its addition. Run 54 produced no beliefs, so current live belief continuity remains open. The Run remains in the owner-isolated database for this goal; all workers started for it are stopped.

On owner-isolated local MySQL Run 55 (seed 20261224), post-fence Qwen `qwen3.5:9b` accepted live guest choices with same-person meal, meal-consumption, and sleep history. After an intentional worker stop while the guest slept, a successor reconstructed the active sleep from SQL and committed its wake once at 112789. The same guest's next Qwen input included the completed natural-sleep experience alongside earlier meal choices; Qwen returned a grounded scene with no beliefs, and System One `d1:3b-v2-32768` chose the meal option. No belief rows were created. This confirms live typed-history and post-fence recovery paths while leaving natural belief generation open.

On owner-isolated local MySQL Run 56 (seed 20261225), the API and fenced worker drove one guest through housekeeping access, a restaurant order, cook preparation, meal consumption, fatigue deferral and natural sleep. The first Qwen `qwen3.5:4b` guest scene fell back because it proposed a current option fact (`belief_is_current_fact`); System One answered the unchanged frozen packet. After switching this worktree's local scene model to `qwen3.5:9b`, post-fence Qwen scenes for the same guest were valid with one, two, three, four and five prior-choice entries. The two- and three-entry choices also received real System One D1 answers. The five-entry meal-consumption scene included both an earlier consumed-meal outcome and the later natural-sleep outcome, and Qwen returned a valid scene. No Qwen 9B scene in this Run proposed a belief, so this is direct evidence against a general typed-history fallback claim but not live generated-belief continuity. The recorded 4B fallback reason was semantic current-fact rejection, not history parsing. Run 56 remains in the owner-isolated database with no command queued; the worktree `.env` scene model is restored to Qwen 4B.

Run 57 (seed 20261226) exercised two occupied guest rooms and real housekeeper visits through local Qwen 9B. Choice 529 followed the housekeeper's first applied work choice and was valid with one prior-choice entry. Guest choice 530 later exposed a semantic gap: Qwen put “The standard meal is available at the restaurant as a response to hunger.” in the belief field, and the existing exact-match guard persisted it as subjective memory. It is an offered-option fact and is not valid belief continuity. A failure-first test for this exact generated wording failed before the guard was broadened; the current validator rejects the saved proposal as `belief_is_current_fact`, and the prompt now calls out this example. Run 57's pre-fix belief row remains preserved with its original source, uncertainty, and submission provenance; it is excluded from acceptance. The current branch also projects completed housekeeper visit outcomes into that housekeeper's later typed history through the work-accepted choice link and durable visit status. Failure-first MySQL behavior tests first demonstrated the missing DND outcome, then passed for both `not_done_dnd` without a knock and completed cleaning. Refusal and timeout map to bounded outcomes as well; guest ownership and existing privacy boundaries are unchanged. Run 57 remains in the owner-isolated database with no command queued.

On owner-isolated local MySQL Run 58 (seed 20261227), Qwen 4B generated and persisted a grounded optional belief for guest 2: “You might feel more rested after sleeping.” It cited `situation`, uncertainty `0.8`, and the exact Qwen `ProviderSubmission`. The same live choice received a real local System One answer selecting natural sleep. A second guest also received a separate Qwen belief; both remained owner-private. The worker was stopped while both guests slept. After lease expiry, its successor reconstructed SQL timers and settled guest 2's natural wake exactly once at 110005. Guest 2's next choice carried their claim and uncertainty in both the frozen D1 packet and Qwen input; Qwen returned a valid scene and did not create a duplicate row, and local System One answered `meal:standard`. The later choice's history included the earlier consumed meal and sleep outcome. This is direct post-fence, post-recovery generated-belief continuity; no hosted provider was used. Run 58 remains in the owner-isolated database with no command queued.

Exact-head workflow 51212354464 passed on `cdcd102f`: the full Django suite including MySQL and OpenAPI/migration checks, frontend lint/build, Vitest and tools pytest. Vitest's first attempt timed out in `src/appShell.test.tsx`; the failed job was rerun and passed. A prior retry of the 068e workflow also passed the full Django suite after an ECR data-limit pull failure. The current PR remains draft with no independent review recorded.
The saved-scene recovery test now carries a typed belief through a committed Qwen scene, successor owner recovery and D1 resolution, then applies it once with the original Qwen submission as provenance. Removing the saved narration caused the test to fail because the belief row was absent; the code was restored. New context tests apply typed Qwen-shaped beliefs through a guest meal deferral, daytime nap and staff room-cleaning choice, and assert the expected mechanical outcome and source IDs. Removing the sleep or housekeeper application hook made the respective test fail because no belief row was created; both hooks were restored. These are behavioral test fixtures, not claims that live Qwen proposed beliefs in each context.

## Stop conditions

- Stop persistence if the belief source cannot be tied to the exact saved owner input and Qwen submission.
- Stop any automatic provider call after an ambiguous write-ahead submission.
- Stop publication if a stale worker can write belief state or if cross-person/private markers enter another owner's packet.
- Do not claim grounding or reliability from a handful of live scenes; report actual destination, sample size and unsupported coverage.
