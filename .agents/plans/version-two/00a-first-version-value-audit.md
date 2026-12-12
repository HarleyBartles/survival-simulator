# Plan 00a: Audit v1 value and dispositions for v2

> **For agentic workers:** This is a documentation-only plan. Keep source audit evidence separate from the application implementation.

**Goal:** Turn the v1 code, accepted decisions, designs, measurements and operating experience into a trustworthy feature map and a value-ordered v2 roadmap.

**Sources of record:** V1 `origin/main@33e223691841d72af9505b4cb6a6f27ec11f533d`; v2 integration base `codex/version-2-simpy@89b6b1fb95ec6561742164a9cec314026d0fbc14`. Review files through those refs, not whichever work branch or historical plan happens to be checked out.

**Architecture:** Documentation only. Do not import v1 code or preserve old snapshot formats, version dispatch, or run compatibility. Classify each capability by its evidence: active v1 behavior, inactive/historical implementation, accepted decision, design-only proposal, measured result, or known failure/limit. Then choose a v2 disposition: keep, adapt, defer, reconsider or drop. Keep the existing roadmap order unless audit evidence justifies an explicit change.

**Inputs:** `docs/v2/first-version-audit.md`, `docs/v2/feature-map.md`, `docs/v2/roadmap.md`, `docs/v2/simulation-invariants.md`, v1 ADRs 0001-0016, v1 specifications and historical roadmap, and read-only source audits of v1 code.

## Task 1: Make the v1 audit source-traceable

- [x] Inventory implemented v1 simulation behavior, user-facing tools, operations, decisions, experiments, and future designs with source paths.
- [x] Distinguish the active v18 path from behavior that exists only in earlier versioned modules, especially the disabled child path.
- [x] Record material limits without presenting a test, ADR, design, or one measured run as proof of general behavior.
- [x] Add a disposition for every v1 ADR 0001-0016 without rewriting historical ADR rationale.

## Task 2: Reconcile feature map and roadmap

- [x] Give the feature map an explicit evidence label and a v2 disposition for each capability; use keep, adapt, defer, reconsider or drop consistently.
- [x] Carry forward the reusable contracts (engine feasibility and Jev choice, person-scoped knowledge, seeded history, timed activity, causal records, replay, inspectability) while explicitly rejecting v1's scenario-specific option/offer/duty switches as the v2 framework.
- [x] Include the v1 product surfaces that matter to the operator: run lifecycle and readiness, clock/progress, timeline, person inspection, map playback, boundary trace, pause/stop, replay/fork and announcement workflow.
- [x] Retain deferred family/child, queueing, staff communications, gradual illness, witness responses, escape and social-story work without moving these into the current implementation slice.
- [x] Carry forward isolated profile/history RNG and persisted-generation replay contracts, plus checkpoint and query measurements with workload limits, into the invariants, map and later performance gate.
- [x] Preserve the relationship experiment's concrete comparisons (Noul+Score vs Choice/combined questions; immediate vs deferred outcome interpretation) after the full current roadmap.
- [x] Close Plan 02c.1 now that PR #47 has merged at `89b6b1f`; keep later evidence-belief work pending.

## Task 3: Verify the audit artifact

- [x] Check all referenced file paths against the pinned v1/v2 refs, ADR IDs, PR numbers and current v2 branch.
- [x] Ensure documentation states what the v1 evidence does not establish and that the map informs future JIT plans rather than authorizing all future work.
- [x] Run `git diff --check` and review the resulting audit, map and roadmap changes for internal contradictions.
- [x] Commit and merge the audit artifacts through PR #48 into `codex/version-2-simpy`; the separate review and merge gate was completed before this audit refinement.

## Research and change boundaries

No new software package or architecture decision is required for a source audit. Use external research later when a concrete v2 implementation choice needs it. Any actual v2 architectural choice belongs in an ADR in the PR that introduces it. Do not add a development receipt or test result file.

## Post-merge source corrections

- [x] Recheck choice packet claims against the active v1 services and correct the distinction between structured/versioned dictionaries and schema-typed options.
- [x] Recheck ADR-0004 against the active v18 worker and relationship module; record the bounded Noul-gated Score update as implemented while retaining the future method/timing comparison.
- [x] Reconcile accepted observer/attention semantics with event-specific implementation, including the co-location shortcut for turning.
- [x] Preserve the event attention, travel playback, continuous-need, bootstrap and staff-privacy acceptance constraints in the v2 invariants, feature map and value-ordered roadmap.
- [x] Refresh current v2 evidence through PR #50 without changing the pinned v1 source baseline or claiming broader acceptance than observed.
