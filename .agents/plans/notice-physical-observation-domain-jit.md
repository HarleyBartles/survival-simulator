# Notice Physical Observation Domain Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the existing notice physical-observation and owner-only projection implementation a cohesive `world.notices` home while preserving behavior and legacy service hooks.

**Architecture:** Move the existing notice-observation implementation and owner-only projection into `world.notices.observations` without changing executable behavior. Keep `world.notice_observations` as a thin import-compatible facade and `world.services` adapters as the injected model/patch boundary. Move the two notice behavior test modules into `world.notices.tests` without dropping assertions. Preserve the current distinction between candidate opportunity, typed observation, and packet projection; add no observation production, Evidence semantics, or candidate-backed packet projection.

**Tech Stack:** Python, Django ORM, Django `TestCase`, typed notice and Evidence contracts.

**Spec:** [`docs/decisions/0012-record-observed-co-presence-as-causal-events.md`](../../docs/decisions/0012-record-observed-co-presence-as-causal-events.md), [`docs/decisions/0027-event-scoped-personal-evidence-identity.md`](../../docs/decisions/0027-event-scoped-personal-evidence-identity.md), [`docs/decisions/0046-owner-scoped-board-candidate-opportunities.md`](../../docs/decisions/0046-owner-scoped-board-candidate-opportunities.md), [`docs/decisions/0050-physical-exposure-candidates.md`](../../docs/decisions/0050-physical-exposure-candidates.md), and [`docs/v2/simulation-invariants.md`](../../docs/v2/simulation-invariants.md).

**Execution Strategy:** `executing-plans` - the domain module, compatibility adapters, and grouped behavior tests share one coupled move and need one owner to preserve their import and transaction boundary together.

## Global Constraints

- Keep `world.runs.advance_persistence` and `world.runtime.advance_completion` transaction, lock, event-sequence, and callback ordering unchanged.
- Keep existing `world.services` names and model/callback injection behavior; `world.notice_observations` remains a compatibility facade.
- Candidate opportunity, physical observation, explicit reading, interpretation, belief, and wakeup remain separate concepts.
- Candidate opportunity, typed observation, and packet projection remain separate. Preserve existing behavior without adding candidate-backed bystander packet projection or observation production.
- Preserve exact source event identity/order, Run scoping, board/audience eligibility, owner-only Evidence, and idempotent semantic keys.
- Do not change housekeeping, staff work, Run setup/advance behavior, public routes, or simulation behavior.
- Do not call an operational Run, study, provider, or model.

## Review Focus

- Existing notice source ordering, owner scoping, and audience validation remain unchanged; retain the existing tests that cover those contracts.
- The existing physical-candidate adapter is a separate, currently implemented path. This slice moves no behavior across it, adds no test or acceptance claim for a candidate-to-observation or candidate-to-packet transition, and does not treat that transition as newly approved.
- Candidate, observation, and packet data remain scoped to the correct Run and owner in the existing tested paths; retain existing cross-Run, role, board, and audience tests.
- Evidence failure rolls back the arrival/candidate/observation path and retry persists once; retain the existing rollback/retry test unchanged.
- Existing service and module import paths remain usable after the move; retain `world.test_services` coverage without editing that Session 1-owned file.

---

## Exact source and ownership map

Base for this plan: `a33d90af59ad47d5aa9a4e0ec40058c746cefcca`.

- `world.notice_observations.py` owns audience checks, source-linked `NOTICE_OBSERVED` event/Evidence writes, guest-read history materialization, the existing physical-candidate adapter, and typed observation trigger matching. Move these definitions unchanged; this slice does not expand or newly authorize the candidate adapter's Evidence behavior.
- `world.notices.exposure_candidates.py` already owns the separate notice-arrival candidate writer. It remains in place.
- `world.services._notice_observations_for_people` owns a substantial bounded, owner-scoped, paginated validation and projection of observation Evidence. Move its implementation beside the observation writers, but retain the service name as an adapter that supplies the current service model bindings.
- Source-backed retain/defer: the existing typed path calls `record_candidate_notice_observations`, which can pass a validated arrival candidate to the existing observation writer, while the packet projector may reject the resulting observation when its owner is not the trigger actor. ADR-0046 and ADR-0050 do not authorize candidate-backed Evidence or packet semantics, and no later decision was found. Preserve all current functions and call paths byte-for-byte in behavior for this package move; do not add, remove, or expand candidate-backed observation/Evidence production, packet projection, or tests asserting that transition. Keep the known boundary unresolved for a later reviewed product/architecture decision.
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
- Preserve the accepted ADRs and simulation invariants listed above; make no behavior change. The candidate-backed bystander discrepancy remains deferred and is outside this package move's acceptance.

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

- [ ] **Step 1: Move the current implementation into the notices package.** Move `world.notice_observations.py` definitions unchanged into `world/notices/observations.py`. Move `_notice_observations_for_people` unchanged from `world.services`; pass its current model bindings and audience helper as explicit dependencies so its service patch point remains intact. Preserve every source, owner, audience, Run, causal, as-of and paging check exactly; do not fix or expand candidate-backed bystander projection.
- [ ] **Step 2: Preserve compatibility and dependency injection.** Reduce `world.notice_observations.py` to aliases/re-exports. Keep existing `world.services` wrapper names/signatures, model bindings and callback injection behavior. Do not edit either advance-persistence caller.
- [ ] **Step 3: Update current ownership references.** Update current-owner paths in the Stage 3 design note and broad lifecycle JIT while retaining historical receipts and broader scope. Do not state that this package move approves a candidate-to-observation/projection transition.
- [ ] **Step 4: Run existing observation and compatibility tests.** Run `world.notices.tests.test_distribution_and_observations`, `world.notices.tests.test_exposure_candidates`, and `world.test_services.PhysicalExposureCandidatePersistenceTests`; confirm test outcomes and legacy service names, injected Evidence patch, and callback lookup remain unchanged.
- [ ] **Step 5: Commit the observation-domain move.** Commit only the moved implementation, compatibility facade/service adapters and current-owner documentation paths after focused validation passes.

## Task 2: Group the existing notice behavior tests under `world.notices`

**Files:**
- Create: `world/notices/tests/__init__.py`
- Move: `world/test_notice_distribution.py` to `world/notices/tests/test_distribution_and_observations.py`
- Move: `world/test_notice_exposure_candidates.py` to `world/notices/tests/test_exposure_candidates.py`

**Interfaces:**
- Preserve all current test class/method names and assertion content. No new or replacement behavior test is introduced in this behavior-preserving package move.
- Keep patch paths to `world.services` where they intentionally prove compatibility and injection.
- Do not move or edit `world/test_services.py`; it is owned by another session.

- [ ] **Step 1: Search references before moving.** Search tracked Python, Markdown, and workflow files for both current test paths and any `world.notice_observations` import. Update only active-path references required by this move; retain historical plan statements as historical or update active assertions to the new package path.
- [ ] **Step 2: Move both test modules without reducing assertions.** Preserve the distribution configuration, privacy, read/history, source/audience, no-wakeup, rollback/retry, replay/idempotency, and Run-scoping coverage in the new domain test package.
- [ ] **Step 3: Run exact package and compatibility suites.** Run `python tools/run.py worktree-python -- manage.py test world.notices.tests world.test_services.PhysicalExposureCandidatePersistenceTests --parallel 1` and verify discovery includes the moved classes.
- [ ] **Step 4: Validate changes and commit.** Run `git diff --check`, inspect the full rename-aware diff, and commit the test ownership move separately from Task 1.

## Acceptance and completion boundary

- Retain the existing public entrance -> owner observation -> owner-only packet journey and its exact assertions; this contract is unchanged.
- Retain all existing candidate opportunity, audience/source/Run rejection, no-wakeup, event identity/order, idempotency/replay, and rollback/retry tests unchanged. They continue to characterize existing behavior, not to approve a new candidate-to-Evidence/packet transition.
- Existing `world.services` import/patch behavior and `world.notice_observations` imports continue to work. `world.runs.advance_persistence` and `world.runtime.advance_completion` remain unchanged.
- Distribution configuration coverage and tests for exact board-set persistence remain intact; no test is removed solely to reduce method/file size.
- No new ADR or roadmap change is required for a behavior-preserving ownership move. ADR-0046/0050 remain authoritative; candidate-backed bystander projection and any new Evidence/knowledge semantics are explicitly deferred, not repaired or approved here.
- Run relevant Django tests and repository lint/static checks prescribed for changed Python. Obtain a fresh independent exact-diff review after the final commit, verify no operational Run/provider/model activity occurred, and provide the clean owner commit/base/head and helper cleanup receipt. Close the active goal after that handoff.

## Stop conditions

- Stop the move if preserving service injection/patch points requires changing transaction ownership, event sequence timing, public API, or ADR behavior.
- Stop test consolidation if a method has an independent contract not proved by the routed journey; retain it rather than combining by outcome alone.
- Stop and report if package-local test discovery or the compatibility facade creates an import cycle that cannot be resolved without moving another owner's surface.
