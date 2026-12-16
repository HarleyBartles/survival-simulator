# Stage 7a.2b Local Singleton Choice Handling Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace hosted Jev fallbacks for the observed one-option pressure decisions with a meaningful, recoverable choice that local System One can evaluate.

**Architecture:** Preserve the eligible pressure activity and pair it with a typed purpose-specific deferral to a scheduled review. Store owner-scoped deferral state, let SimPy schedule due reviews, and commit/replay the resulting decision and events through the existing frozen-boundary path. Do not change singleton staff-task, consent or access semantics.

**Tech Stack:** Django, MySQL, Pydantic codex, SimPy, React, local Ollama System One with the existing hosted Jev fallback.

**Spec:** [Singleton pressure decisions](../../../docs/v2/singleton-pressure-decisions.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), [roadmap](../../roadmaps/version-two/roadmap.md), [feature map](../../roadmaps/version-two/feature-map.md), [ADR-0026](../../../docs/decisions/0026-local-system-one-with-hosted-jev-fallback.md), and [ADR-0028](../../../docs/decisions/0028-purposeful-pressure-deferral-for-singleton-choices.md).

**Execution Strategy:** `executing-plans` - the schema, codex, engine and boundary lifecycle are tightly coupled and should be reviewed as one implementation slice.

## Global Constraints

- The engine alone determines eligibility, simulation-time scheduling, and effects.
- Every choice is grounded in the person's pressures, profile and known situation; no generic wait or no-op is allowed.
- A normalized pressure threshold makes an activity eligible but does not force it.
- Frozen requests are person-specific and immutable during provider calls; outcomes, deferrals, events and changed state commit atomically.
- Logical time is independent of provider latency and wall-clock/database delay.
- Repeatable replay reuses stored answers and does not call a provider again.
- Bootstrap remains deterministic, Jev-free, and aligned with live schedules where relevant; this deferral is only live behavior after the 18:00 cutover.

## Review Focus

- Deferral is only offered for the measured one-option pressure-activity case, not as an ungrounded extra option for staff tasks, consent or access.
- An active deferral suppresses the pressure activity across unrelated boundaries until its own review event, without suppressing other independently eligible choices.
- Repeated deferral backoff is bounded and causal; pressure falling below the offer threshold clears the deferral without a bogus decision.
- Restart during an answered boundary preserves the selected deferral and review deadline; no second provider call or duplicate event is introduced.
- The UI distinguishes a local System One deferral choice from the mechanical event that later reopens it.

## File Map

- `world/codex.py`: typed deferral policy, owner state and option; packet semantics and canonical labels.
- `world/models.py` and a Django migration: persist per-person pressure deferrals.
- `world/rules.py`: suppress activity during an active deferral and add the one grounded deferral alternative for a singleton pressure activity.
- `world/engine.py`: schedule due owner review work and emit a typed due event.
- `world/services.py`: freeze the right person, apply or clear deferrals atomically, preserve decision causality, and pass state to packets.
- `world/test_rules.py`, `world/test_engine.py`, `world/test_services.py`, `world/test_decision.py`: falsifiable eligibility, timing, provider and recovery tests.
- `frontend/src/App.jsx`: show the chosen option's label and distinguish decision outcome from review trigger.
- `docs/decisions/0028-purposeful-pressure-deferral-for-singleton-choices.md` and `docs/decisions/README.md`: durable decision and index.
- `.agents/roadmaps/version-two/roadmap.md`, `.agents/roadmaps/version-two/feature-map.md`, and this plan: stage sequencing and evidence.

## Tasks

- [x] **1. Close 7a.2a and baseline provider evidence.** PR #76 merged at `28d43ac` with fresh green review and fast-forward. Its plan is closed. Runs 178 and 179 had 15/141 and 23/128 hosted fallbacks, all for pressure-backed activity singletons; retain the short-run limits.
- [x] **2. Add typed pressure-deferral vocabulary and contract.** Added the canonical codex policy, owner state, typed option and event, packet validation and contract v18; migration `0029_person_pressure_deferrals` persists it. The frozen packet contract requires exactly two choices when it contains a deferral, and provider instructions describe the deferral as preserving current activity/location and scheduling a later reconsideration.
- [x] **3. Generate only the grounded alternative.** Rules generate the purposeful pressure-specific deferral only for one pressure activity. Tests prove multi-activity, staff task, unrelated options, active suppression and review eligibility boundaries.
- [x] **4. Persist and schedule owner review.** The engine schedules review and recovery from persisted owner state; tests cover simultaneous owners, due timing, receding pressure, bounded backoff and unaffected people.
- [x] **5. Apply decisions and outcomes atomically.** Boundary application records deferral or activity choice with causal events and durable owner state. The focused recovery test applies a deferral, advances to its persisted review time, reopens only its owner, and applies the later activity choice. Database transaction and recorded-answer recovery remain within the existing boundary machinery; no external provider call occurs inside the state-commit transaction.
- [x] **6. Make the trace readable.** Person inspection exposes the selected typed option label, current deferral state, local provider attempts and the separate owner-scoped review event/cause. The reviewer found the shared provider instruction framed choices as immediate actions and omitted deferral; the instruction now explicitly explains deferred pressure, unchanged activity/location, and scheduled reconsideration.
- [x] **7. Verify local System One behavior and boundaries.** Backend suite (273 tests), Django checks, migration drift check, frontend lint/build and diff check pass. Three actual local `d1:3b` calls on otherwise matched frozen two-option packets at thirst 0.26, 0.40 and 0.80 selected drink-water each time, with no hosted fallback; inputs were 11,769-11,774 tokens and elapsed times 2.16-6.13 seconds. Activity probabilities were 0.9626, 0.9587 and 0.9679, respectively: this confirms local acceptance/routing but shows no monotonic thirst sensitivity in this tiny sample. After clarifying the provider instruction, a repeated real call on the saved 0.26 packet also selected drink-water (93.7% activity, 6.3% deferral; 11,826 input tokens, 5.93 seconds). The repeated result is not evidence of calibrated choice quality. A scripted boundary test demonstrates both defer/review and later activity choice. These are routing and mechanics results, not calibrated model-quality evidence.
- [x] **8. Close the stage and publish.** Roadmap and feature-map evidence updated; PR #77 merged at `9412aef6dd5075e81349dbc310fb030e5b56a405` after a fresh exact-head Luna review approved it. GitHub reported no configured checks; backend suite (273 tests), Django/migration checks and frontend lint/build passed locally. `codex/version-2-simpy` is fast-forwarded to the merge. Old incompatible test runs were cleared after migration 0029; live diagnostic runs 180-182 are preserved as provider evidence.

## Acceptance

The observed pressure singleton no longer causes a local choice-limit fallback because the frozen Choice packet has two semantically distinct choices. Deferral does not move the person, claim resources, interrupt ongoing work or create a generic waiting activity. The scheduled review happens at simulation time, is stored in the database and exercised through separate engine/database operations, and only reopens the appropriate person. Existing multi-choice provider requests, task offers, room-visit consent and room access are unchanged. A bounded real local-provider run records the actual outcome and limitations. Stage 7a.3 remains next after this PR merges.
