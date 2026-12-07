# Stage 4c: Evolving relationship weights and direct Jev choices

**Status:** Approved implementation plan for PR #11
**Design:** `.agents/specs/jev-evolving-relationship-weights.md`
**Scope:** Replace live context candidate Score ranking with direct compact Choice; add cached directed relationship importance and post-resolution Noul/Score updates. Keep grouped decisions disabled.

## Current-code anchors

- `backend/simulation/jev.py`: live Score-then-Choice pipeline and TypeSafe request validation.
- `backend/simulation/context_candidates.py`: deterministic compact history transformation already evaluated offline.
- `backend/simulation/domain/v5/person_state.py`: Jev scale contract and relationship trust projection.
- `backend/simulation/domain/v5/scheduler.py` and `perception.py`: current decision packet construction.
- `backend/simulation/domain/v4/rules.py`: shared-state action resolution and event generation.
- `backend/simulation/services.py`: transactional moment commit and replay inputs.
- `backend/simulation/worker.py`: concurrent Choice calls and boundary orchestration.
- `backend/simulation/replay.py`: deterministic reconstruction from recorded answers/events.

## Implementation steps

### 1. Version 6 person state and compact direct context

- Add an immutable v6 domain adapter reusing v4 mechanics with v6 scenario, perception, scheduler and replay functions.
- Initialize every generated directed relationship with neutral `importance: 0.5` and stable update metadata. Preserve directional trust as a separate field.
- Add `relationships[].importance` to the normalized semantic contract with its definition and effect; add a new context-semantics ID and a direct-Choice mode.
- Promote the already evaluated compact-history transformation into a deterministic production direct-context projector. Keep the newest 30 records and summarize older same-owner history by kind/outcome/location/provenance with count/time/source-event aggregates. Retain concerns, observations and all actions individually.
- Add a negative test proving every legal option and private ownership survive compaction, and verify representative large requests pass the request-byte guard. Do not add Jev calls to dry-run or unit tests.

### 2. Retire live Jev candidate ranking

- Route v6 direct-Choice requests to one Choice call; do not send context-candidate Scores in the live path.
- Keep the offline comparison commands only if they remain clearly isolated from production; update comments/docs so the old Score funnel is historical evaluation rather than the default architecture.
- Validate v6 context version/semantics/mode before transport, and validate the Choice answer against the complete offered option set.
- Add falsifiable tests that assert one request is sent and no optional context-candidate Score question is present, while retaining existing standalone Score packet tests used by offline research tools.

### 3. Build relationship update packets

- Add a pure, deterministic post-resolution packet builder. Given the frozen pre-state, provisional resolved state, decision answers and event delta, project only the owner's observed actor/outcome pairs and directed edges incident to those actors.
- Include current importance/trust, explicit scale key, source-event IDs, old values and the resolved observed state delta. Exclude hidden facts, unobserved choices and unrelated private context.
- Build one update packet per owner with one Noul and one Score per affected relationship. The Noul asks whether importance materially changes; the Score asks for the new absolute value on ten descriptive levels (`0..9`, normalized as `score / 9`). Use unique stable question IDs and map every answer back to the owner/target pair.
- Validate Noul in `[0,1]`, Score in `[0,9]` and finite; apply Score only at Noul `>=0.7`. A Noul `<=0.3` or in `(0.3,0.7)` leaves the prior weight. Invalid/missing question answers leave only that edge unchanged.
- Add packet-size validation through the existing Jev request guard. Oversize packets become recorded auxiliary failures, not decision failures.

### 4. Integrate the post-resolution update phase

- After every valid Choice answer is durable, resolve the moment against its frozen snapshot to a provisional state and event delta.
- Run owner-specific relationship update requests with bounded provider concurrency and existing retry limits. Do not use grouped requests.
- Persist each update response or failure into that owner's decision evidence under a versioned `relationship_importance_update` structure, including requested edges, evidence IDs, provider/model/usage/attempts, gate results and accepted old/new values.
- Commit physical outcomes, accepted importance changes and explicit `relationship_importance_updated` events atomically. If Jev failed, commit valid decisions with previous weights. Keep lease checks before evidence persistence and commit.
- Keep the version 6 `evolve_moment` pure and deterministic: it applies stored weight-update evidence after ordinary v4 physical resolution and emits matching events. No Jev client is called during replay.
- Update run-worker status/lease duration only if the current bounded second phase requires a materially different lease; preserve cancellation and stop semantics.

### 5. Retire old-path assumptions and update roadmap/ADR

- Update the current context-ranking ADR through a successor ADR; do not rewrite ADR-0002.
- Reclassify stage 4b as historical evidence, set evolving relationship weights as stage 4c, and move the paired full-run grouped-behavior evaluation to a later deferred stage.
- Clarify in the road map and UI/API diagnostics that live decisions use direct Choice; keep current staged group policy disabled.
- Preserve evaluation methodology and evidence while removing dead live-only plumbing if it has no offline caller.

### 6. Verify, review and close out

- Prove new tests can fail for their intended reasons: intentionally remove one option during compaction and require the negative test to fail; intentionally apply a directed weight to the reverse edge and require the causal/replay test to fail; restore implementation and confirm green.
- Verify direct Choice emits exactly one request in a fake-transport test, update Score/Noul parsing, ambiguous-gate behavior, invalid auxiliary response recovery, oversized update recovery, saved-answer replay, and exact state/version alignment.
- Run focused tests, `python manage.py check`, and the regular backend suite serially. Keep the long population integration test out of the default full suite.
- Clear disposable old-version runs if their presence prevents the new version from starting. Do not add an old-run conversion path.
- Update PR #11, obtain a fresh whole-PR subagent review at the exact final head, fix and re-review all findings, and merge only when checks are green and review is clean. Fast-forward main afterwards and leave the checkout clean/current.

## Constraints and risks

- The second Jev phase adds latency only on boundaries where a decision owner observed a relational outcome. It removes the much larger per-person context-candidate Score fan-out from live Choice.
- Each owner gets a separate request so private context remains private. Questions for several of the owner's edges share one state; they are independent and cannot reason over one another's answers.
- Scores are subjective judgments, not facts. Engine-produced event deltas establish the evidence; Jev does not determine what happened.
- The offline compact-context byte estimate showed that newest-30 plus older-history summaries fit every one of 742 recorded direct Choice requests. This is prior exploratory evidence, not a proof for all future runs; retain the explicit provider request guard.
- No live Jev call is needed to implement or test this iteration.
