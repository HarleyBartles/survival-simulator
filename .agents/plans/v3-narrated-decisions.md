# V3 narrated decisions and personal belief memory

**Status:** Deferred by [ADR-0064](../../docs/decisions/0064-defer-generated-v3-belief-persistence.md). This is not an active implementation plan or acceptance gate; a future belief-state exploration requires a separate user-approved scope and refreshed plan.

> **For agentic workers:** This plan is inactive until the scope is reopened.

**Goal:** Make Qwen narration reliable after prior choices, retain bounded owner-private personal beliefs with explicit uncertainty and source provenance, and deliver those beliefs with the unchanged engine-owned options to later same-person D1 decisions.

**Architecture:** Keep `V3ChoiceRequest` as the frozen decision and scene owner. Add typed personal-belief memory to the frozen packet, backed by append-only belief records that preserve revisions and retractions; commit belief updates atomically with the saved Qwen scene under the existing Run fence. Reuse the existing version-2 `ProviderInvocation` and per-POST `ProviderSubmission` ledger for Qwen and D1. The experimental spike remains read-only evidence and source material; migrations are regenerated from the current branch.

**Tech Stack:** Django, MySQL, Pydantic decision contracts, Qwen through the configured Ollama route, and the existing Run-owned worker and provider-attempt ledger.

**Execution Strategy:** `executing-plans` - packet contracts, saved-scene recovery, belief persistence, and the shared Qwen/D1 invocation form one fenced state machine; the user's sole-owner direction excludes parallel implementation sessions.

**Spec:** [ADR-0061](../../docs/decisions/0061-narrated-v3-decisions.md), [ADR-0063](../../docs/decisions/0063-v3-owner-private-personal-belief-memory.md), [ADR-0057](../../docs/decisions/0057-durable-provider-submission-history-and-ambiguous-recovery.md), and the preserved experimental handoff at `Z:/_agent-scratch/survival-simulator/codex-v3-packet-language-spike/IMPLEMENTATION-GUIDE.md`.

## Global constraints

- Preserve the frozen packet's exact option identities, engine eligibility and outcomes; D1 alone chooses.
- Personal beliefs are subjective, may be mistaken, and never become engine world facts or staff/guest shared knowledge.
- Qwen may return no beliefs. Do not force belief creation from hunger, sleep, staff work or any other packet field.
- Persist only beliefs whose source references resolve to the exact owner-scoped narrator input. Record uncertainty, originating choice, model/prompt version and source-input digest.
- Preserve prior belief records on revision or retraction. A correction supersedes its stated predecessor; it does not rewrite the historical row.
- Keep Qwen and D1 POSTs on one v3 choice invocation with one write-ahead submission each. Never invent v2 attempts or retry an ambiguous POST.
- Preserve historical Runs, studies, evidence and the Django/React shell. Do not edit main or alter experimental worktree custody.
- Keep recent choice and belief context bounded to the same person; use typed contracts end to end.

## Review focus

- Applied history contains typed entries with belief lists; Qwen projection, schema construction and render must use attributes rather than dictionary indexing. The existing prior-choice worker test must fail when one indexing path is deliberately reintroduced.
- An owner sees only their own prior choices and beliefs; a second guest and staff member carry distinct private marker text that must not enter the Qwen or D1 request.
- A saved scene with belief updates is reused after worker recovery exactly once; stale or fenced-out writers cannot persist or revise belief state.
- Belief correction and retraction preserve old rows and update only the named active same-person belief; malformed, foreign or stale source references are rejected.
- A real Qwen-generated belief from a realistic packet is persisted and reaches a later D1 packet for that same person. Empty-belief output remains valid, and provider destination is reported from observed configuration.

---

### Task 1: Repair and prove the typed narrator history path

**Files:** `world/v3/narrator_contract.py`, `world/v3/presentation.py`, `world/v3/tests.py`.

**Interfaces:** `NarratorHistoryEntry` contains a typed `HistoryBelief` list. Both remain Pydantic models until `narrator_payload()` serializes the complete request. Contract validation, source-reference enumeration, schema construction and rendering use typed attributes. The saved model input remains JSON-serializable.

- [ ] Extend a prior-choice test to populate a typed history entry with typed beliefs, build its constrained Qwen schema, validate a provider response, and render the scene.
- [ ] Run the test against a temporary dictionary-indexing regression and confirm it fails with a history model type error.
- [ ] Implement one projection path that creates/retains typed values, derives `entry.id` and nested belief sources through attributes, and serializes only at the HTTP payload/storage boundary.
- [ ] Verify prior applied choices with no saved Qwen scene remain eligible history, option labels are resolved from the applied choice, and other owners are absent.

### Task 2: Define durable personal-belief state and packet semantics

**Files:** `world/models.py`, new migration from current 0091, `world/codex.py`, `world/v3/choices.py`, `world/v3/narrator_contract.py`, and `world/v3/tests.py`.

**Interfaces:** Add an append-only `V3PersonBelief` record keyed to Run, owner, originating `V3ChoiceRequest`, and originating presentation submission. It stores normalized claim text, bounded uncertainty, validated source-reference IDs, source-input digest, model/prompt code, simulation time, and optional `revision_of`; status distinguishes active, superseded and retracted records. Add a bounded typed `PersonalBeliefMemory` list to `DecisionPacket`; freeze only active same-person beliefs and their uncertainty/provenance into future packets.

- [ ] Add failure-first packet and database tests proving owner mismatch, cross-Run origin, out-of-range uncertainty, source refs outside the saved input, and invalid revision targets are rejected.
- [ ] Add tests proving legacy packets without belief memory parse unchanged and historical Run/study serializers omit private belief rows.
- [ ] Add a clean additive migration after 0091, with ownership/status/time constraints and indexes. Do not copy 0087-0088 or spike migrations.
- [ ] Version the v3 decision contract and packet output schema. Preserve old packet versions and v2 D1 reads.
- [ ] Freeze at most five active owner beliefs into each later D1 packet, with an explicit subjective-belief marker. No other person's identifiers or state are queried into the packet.

### Task 3: Persist optional Qwen beliefs with revision and recovery semantics

**Files:** `world/v3/narrator_contract.py`, `world/v3/presentation.py`, `world/v3/tests.py`, `world/provider_attempt_history.py` only if current gaps are found.

**Interfaces:** `NarratorOutput` accepts zero to two proposed beliefs and zero to two explicit belief retractions. Each proposal has a bounded claim, uncertainty in `[0, 1]`, one to four exact source IDs, and optional exact active belief IDs it supersedes. The scene-ready transaction saves narration and belief changes atomically. Empty beliefs make no belief writes.

- [ ] Prove output schema only allows sources present in the same typed owner input, including typed prior choices and owner belief IDs.
- [ ] Prove a proposal can be mistaken and remains a belief, not an `Evidence`, `WorldEvent`, `Person` need, or global notice interpretation.
- [ ] Under the Run-first lock, recheck choice status/revision/digest/fence, source-person ownership, source IDs and active revision targets; persist origin submission, input digest and prompt/model version with each accepted change.
- [ ] Supersede only explicitly named same-person active beliefs; allow explicit retraction without a replacement; retain prior rows and a correction chain.
- [ ] Bound the prompt/history projection to five earlier applied choices and five active beliefs. Preserve older rows for provenance, but do not send them to Qwen/D1 unless in the bounded selection.
- [ ] Use a two-connection MySQL test to race a belief save with owner takeover and prove the stale owner writes no belief, status, revision or event.
- [ ] Prove a committed scene and its belief updates survive a lost acknowledgement and recovery without another Qwen POST or duplicate belief rows.

### Task 4: Verify shared Qwen/D1 provider ledger and same-person continuity

**Files:** `world/v3/choices.py`, `world/v3/presentation.py`, provider reconciliation tests, and any narrowly required serializer/UI projection.

**Interfaces:** `presentation_for(choice_id, owner_id, generation)` persists one validated scene and typed belief proposal; existing choice apply writers persist those changes only when their saved choice is valid and applied. `freeze_choice()` reads the bounded active same-person belief projection into the raw packet before saving `V3ChoiceRequest`.

- [ ] Verify one `ProviderInvocation` has exactly one `V3ChoiceRequest` source, with separate Qwen scene and D1 submissions bound to it.
- [ ] Prove scene reuse, stale D1 owner rejection, ambiguous scene fallback without Qwen resubmission, ambiguous D1 stop, and exact saved-answer/command receipt behavior on current MySQL paths.
- [ ] Build realistic v3 guest and staff packets and assess whether each semantic claim in the scene is supported by its owner projection. Keep unsupported packet kinds visible and on raw D1 fallback.
- [ ] Run one local Qwen-to-D1 guest choice that produces a belief only when the model supplies a valid, grounded proposal. Freeze a later choice for that same person and show the saved belief in both Qwen input and raw D1 packet. Include a second person's unique marker and prove it is absent.
- [ ] Record actual Qwen model and provider destination from observed configuration and a real response; do not infer from the requested model string.

## Stop conditions

- Stop persistence if provenance cannot be tied to the exact saved owner input and Qwen submission.
- Stop any automatic call after an ambiguous write-ahead submission. No silent retry, v2 attempt fabrication, or scene/D1 ledger split.
- Stop publication if Run revision, decision-state version, packet digest, choice state, owner or fence changes during generation or belief persistence.
- Keep main untouched. The v3 branch remains active until exact-head review, applicable CI, and representative live Qwen/recovery gates pass.
