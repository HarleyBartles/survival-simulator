# Notice Physical Observation Domain Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give notice physical-observation recording and owner-only projection a cohesive `world.notices` home, and project candidate-backed bystander observation only when its exact persisted source candidate exists.

**Architecture:** Move the implementation currently in `world.notice_observations` and the owner-only observation projection currently in `world.services` into `world.notices.observations`. Keep `world.notice_observations` as a thin import-compatible facade and keep `world.services` adapters as the injected model/patch boundary. In projection, accept a co-present bystander only when a persisted `PhysicalExposureCandidate` exactly matches the Run, owner, arrival source event, location and event time; retain actor identity checks for direct arrival/entrance reads. Move the two notice behavior test modules into `world.notices.tests` without dropping distinct assertions.

**Tech Stack:** Python, Django ORM, Django `TestCase`, typed notice and Evidence contracts.

**Spec:** [`docs/decisions/0012-record-observed-co-presence-as-causal-events.md`](../../docs/decisions/0012-record-observed-co-presence-as-causal-events.md), [`docs/decisions/0027-event-scoped-personal-evidence-identity.md`](../../docs/decisions/0027-event-scoped-personal-evidence-identity.md), [`docs/decisions/0046-owner-scoped-board-candidate-opportunities.md`](../../docs/decisions/0046-owner-scoped-board-candidate-opportunities.md), [`docs/decisions/0050-physical-exposure-candidates.md`](../../docs/decisions/0050-physical-exposure-candidates.md), and [`docs/v2/simulation-invariants.md`](../../docs/v2/simulation-invariants.md).

**Execution Strategy:** `executing-plans` - the domain module, compatibility adapters, and grouped behavior tests share one coupled move and need one owner to preserve their import and transaction boundary together.

## Global Constraints

- Keep `world.runs.advance_persistence` and `world.runtime.advance_completion` transaction, lock, event-sequence, and callback ordering unchanged.
- Keep existing `world.services` names and model/callback injection behavior; `world.notice_observations` remains a compatibility facade.
- Candidate opportunity, physical observation, explicit reading, interpretation, belief, and wakeup remain separate concepts.
- A candidate by itself remains an opportunity, not a projected observation. Bystander packet data requires both the typed owner-scoped notice observation and its exact persisted candidate/source relationship.
- Preserve exact source event identity/order, Run scoping, board/audience eligibility, owner-only Evidence, and idempotent semantic keys.
- Do not change housekeeping, staff work, Run setup/advance behavior, public routes, or simulation behavior.
- Do not call an operational Run, study, provider, or model.

## Review Focus

- A same-advance or later notice post cannot be attached to an earlier arrival; existing sequence-order tests and the new end-to-end journey cover this.
- Co-presence candidate data alone creates no owner observation or wakeup; retain existing negative assertions and verify the real candidate-to-projection journey.
- Candidate, observation, and packet data remain scoped to the correct Run and owner; retain existing cross-Run, role, board, and audience tests.
- Evidence failure rolls back the arrival/candidate/observation path and retry persists once; retain the existing rollback/retry test unchanged.
- Existing service and module import paths remain usable after the move; retain `world.test_services` coverage without editing that Session 1-owned file.

---

## Exact source and ownership map

Base for this plan: `a33d90af59ad47d5aa9a4e0ec40058c746cefcca`.

- `world.notice_observations.py` owns audience checks, source-linked `NOTICE_OBSERVED` event/Evidence writes, guest-read history materialization, physical candidate-to-observation validation, and typed observation trigger matching.
- `world.notices.exposure_candidates.py` already owns the separate notice-arrival candidate writer. It remains in place.
- `world.services._notice_observations_for_people` owns a substantial bounded, owner-scoped, paginated validation and projection of observation Evidence. Move its implementation beside the observation writers, but retain the service name as an adapter that supplies the current service model bindings.
- Current source-backed gap: the projector validates the exact trigger, post, owner, causal payload and semantic key, but rejects a valid candidate-backed bystander because it universally requires the trigger actor list to contain the observation owner for non-board-post triggers. The typed candidate consumer explicitly supports a distinct owner after validating the candidate. The projector must allow this path only after checking the exact persisted candidate tuple, not by weakening source validation for all arrivals.
- `world.services` also owns compatibility wrappers for all notice-observation operations. Keep each wrapper and route it to `world.notices.observations`; preserve injection of `WorldEvent`, `Evidence`, `NoticeBoardPost`, `Person`, `Location`, candidate query, and recorder callbacks where currently used.
- `world.runs.advance_persistence` calls injected guest-read, candidate, and typed-observation hooks within its existing transaction. `world.runtime.advance_completion` calls the typed-observation hook within `run_unit_of_work`. These call sites and their ordering stay unchanged.
- `world/test_notice_distribution.py` contains notice-distribution and observation/read/projection behavior. Move the module intact to `world/notices/tests/test_distribution_and_observations.py`; retain all assertions and existing patch targets.
- `world/test_notice_exposure_candidates.py` contains the five notice-candidate boundary tests. Move it intact to `world/notices/tests/test_exposure_candidates.py`; retain all assertions and the `world.services` adapter call.
- `world/test_services.py` exercises legacy service patch points but is Session 1-owned. Do not edit it; its existing tests must continue to pass.
- `docs/v2/codex-and-personal-knowledge-design.md` describes the current observation owner and test location. Update those paths after the move while preserving its mechanics/evidence qualification.
- `.agents/plans/world-services-run-lifecycle-decision-orchestration-jit.md` records the prior PR #356 move historically and includes the notice callback in a larger lifecycle scope. Retain the historical receipt; update current-owner wording only to distinguish that completed integration from this successor package location.

## Custody classification

At this successor slice's first substantive commit, classify these related artifacts against the exact base:

- Preserve `.agents/plans/03h-stage3-notice-uptake-descriptive-study-jit.md`: it is a future descriptive study with provider-attempt, execution, budget, and evidence gates beyond this behavior-preserving package move.
- Preserve `.agents/plans/07e3-stage7-notice-interpretation-safe-projections.md` and `.agents/plans/07e4-stage7-notice-generation-safe-projections.md`: these remain future Stage 7 capabilities; physical observation ownership does not complete interpretation or generation safety scope.
- Preserve `.agents/plans/07e2-per-run-provider-permissions.md`: provider permissions and raw/prompt evidence work are separate future scope.
- Preserve `.agents/plans/world-services-run-lifecycle-decision-orchestration-jit.md`: it covers multiple lifecycle operations and retains a durable notice writer/read-history ownership summary; this slice does not complete the whole plan.
- Preserve `.agents/plans/repository-source-decomposition-plan.md` and its shared map: manager-owned broad decomposition authority is live and outside this task's edit scope.
- Preserve the accepted ADRs and simulation invariants listed above; the only behavior correction is to project an already persisted, exact candidate-backed observation to its own owner. No durable concept or public contract changes.

No related artifact is retired in this slice. None is fully completed or explicitly abandoned by this package extraction, and the future study/provider plans retain independent acceptance work.

## Task 1: Move observation implementation behind the notices domain package

**Files:**
- Create: `world/notices/observations.py`
- Modify: `world/notice_observations.py`
- Modify: `world/services.py`
- Modify: `docs/v2/codex-and-personal-knowledge-design.md`
- Modify: `.agents/plans/world-services-run-lifecycle-decision-orchestration-jit.md` only to clarify current ownership after the package move, without changing its historical PR receipt or broader lifecycle scope.
- Modify: `world/notices/__init__.py` only if package initialization requires a public export; otherwise leave it inert.

**Interfaces:**
- `world.notices.observations` owns the current behavior of `notice_audience_allows_owner`, `record_notice_observation`, `record_guest_notice_read_history`, `physical_exposure_candidate_inputs_for_run`, `record_candidate_notice_observations`, `record_typed_notice_observations`, and the moved owner-only `notice_observations_for_people` implementation.
- `world.notice_observations` re-exports the existing public helper names without new behavior.
- Existing `world.services` wrappers keep their names/signatures and pass the same model bindings/callbacks that they pass at this base.
- The moved projection receives model dependencies explicitly through its service adapter, retaining current owner and Run filters, 30-item paging/cursor ordering, provenance validation, and typed output.

- [ ] **Step 1: Add a routed candidate-to-packet acceptance assertion.** Extend `test_advance_consumes_persisted_candidate_for_co_present_bystander` to freeze a later decision packet after the persisted arrival and assert that the exact post text/sequence appears only for the bystander owner, not the traveler or an unrelated guest. Keep its current candidate identity, causal source, and idempotency assertions.
- [ ] **Step 2: Verify the exact gap on unchanged source before Task 2.** Run `python tools/run.py worktree-python -- manage.py test world.test_notice_distribution.ManagerNoticeDistributionTests.test_advance_consumes_persisted_candidate_for_co_present_bystander --parallel 1`. Expected result: failure at the packet assertion although the exact candidate row and owner Evidence exist, because projection discards a valid bystander trigger. This is the intended baseline defect, not setup failure. After Task 2, use the package path for focused reruns.
- [ ] **Step 3: Implement exact candidate-backed projection validation and the module move.** For each non-actor `person_arrived` observation, require a same-Run `PhysicalExposureCandidate` matching observation owner, exact trigger event, trigger location and candidate time. Batch candidate lookup for the current projection page rather than adding an unbounded query per Evidence row. Continue requiring direct actor identity for non-board-post triggers that are not candidate-backed. Keep role/audience, exact post, causal sequence, semantic key, as-of, and owner privacy validation unchanged. Move the implementation into `world/notices/observations.py`, reduce `world.notice_observations.py` to aliases/re-exports, and preserve existing `world.services` adapters/model bindings. Do not edit either advance-persistence caller.
- [ ] **Step 4: Prove the new assertion is sensitive after the fix.** Temporarily mutate candidate-backed projection to reject the exact candidate/owner pair, rerun the package-path focused test, and confirm it fails at the owner packet assertion while candidate/Evidence persistence assertions still pass. Restore source exactly and rerun green. Do not commit the mutation.
- [ ] **Step 5: Update the current ownership references.** Update current-owner paths in the design note and broad lifecycle JIT while retaining historical receipts and broader lifecycle scope.
- [ ] **Step 6: Run the observation and existing compatibility tests before moving their files.** Run the two root notice modules and `world.test_services.PhysicalExposureCandidatePersistenceTests`. Confirm the legacy service names, injected Evidence patch and callback lookup still work.
- [ ] **Step 7: Commit the observation-domain implementation.** Commit only the moved domain implementation, facade, service adapters and routed acceptance test after focused checks pass.

## Task 2: Group the existing notice behavior tests under `world.notices`

**Files:**
- Create: `world/notices/tests/__init__.py`
- Move: `world/test_notice_distribution.py` to `world/notices/tests/test_distribution_and_observations.py`
- Move: `world/test_notice_exposure_candidates.py` to `world/notices/tests/test_exposure_candidates.py`

**Interfaces:**
- Preserve all current test class/method names and assertion content except the focused end-to-end packet assertion from Task 1.
- Keep patch paths to `world.services` where they intentionally prove compatibility and injection.
- Do not move or edit `world/test_services.py`; it is owned by another session.

- [ ] **Step 1: Search references before moving.** Search tracked Python, Markdown, and workflow files for both current test paths and any `world.notice_observations` import. Update only active-path references required by this move; retain historical plan statements as historical or update active assertions to the new package path.
- [ ] **Step 2: Move both test modules without reducing assertions.** Preserve the distribution configuration, privacy, read/history, source/audience, no-wakeup, rollback/retry, replay/idempotency, and Run-scoping coverage in the new domain test package.
- [ ] **Step 3: Run exact package and compatibility suites.** Run `python tools/run.py worktree-python -- manage.py test world.notices.tests world.test_services.PhysicalExposureCandidatePersistenceTests --parallel 1` and verify discovery includes the moved classes.
- [ ] **Step 4: Validate changes and commit.** Run `git diff --check`, inspect the full rename-aware diff, and commit the test ownership move separately from Task 1.

## Acceptance and completion boundary

- The exact owner journey proves a qualifying persisted arrival creates a source-linked candidate, the typed path writes an observation for its co-present owner, and the later packet exposes the exact prior public post only to that owner. Traveler and unrelated guest do not receive it.
- Distinct existing tests still prove direct public entrance attempts, staff-only board eligibility, wrong audience/source/Run rejection, candidate-only no-wakeup, exact event source identity, post-before-arrival ordering, idempotency/replay, and rollback with successful retry.
- Existing `world.services` import/patch behavior and `world.notice_observations` imports continue to work. `world.runs.advance_persistence` and `world.runtime.advance_completion` remain unchanged.
- Distribution configuration coverage and tests for exact board-set persistence remain intact; no test is removed solely to reduce method/file size.
- No new ADR or roadmap change is required because candidate-backed observations and their owner-only projection are already accepted contracts; this slice repairs their current end-to-end projection and changes module/test ownership without changing the contract or evidence status.
- Run relevant Django tests and repository lint/static checks prescribed for changed Python. Obtain a fresh independent exact-diff review after the final commit, verify no operational Run/provider/model activity occurred, and provide the clean owner commit/base/head and helper cleanup receipt. Close the active goal after that handoff.

## Stop conditions

- Stop the move if preserving service injection/patch points requires changing transaction ownership, event sequence timing, public API, or ADR behavior.
- Stop test consolidation if a method has an independent contract not proved by the routed journey; retain it rather than combining by outcome alone.
- Stop and report if package-local test discovery or the compatibility facade creates an import cycle that cannot be resolved without moving another owner's surface.
