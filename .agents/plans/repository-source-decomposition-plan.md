# Repository source and test decomposition plan

## Purpose, authority, and audit base

This is a repository-wide investigation plan for future, separately assigned refactors. It does not authorize implementation. The broad inventory was screened against `main@d581b6a3189044ed4da99fa77a459c5ba1fc5446` (2026-12-17), in an isolated worktree. The `world/scenario.py` row was refreshed against exact current `main@0526c092b916fb2f0db2e3ee125437d247b7ff3d` (2026-12-18). Since its previous audit at `6e6f02104d0f715037794ecd3c55c2872f06cd38`, PR #327 changed three Stage 6 planning files only; it did not change scenario source, this parent plan, the product roadmap, feature map or relevant ADRs. The notice/exposure candidate under Priority 1 was separately audited against exact current `main@3847b24c8568679e62bccf1808d7b5357b9a911d` (2026-12-18); that bounded audit does not refresh other inventory rows. Other inventory rows remain screening snapshots and require refresh before implementation. Before any implementation slice, refresh this plan against exact current `main`, current ADRs, tests, imports and callers; obtain a new review for that slice. This plan remains subordinate to the v2 delivery roadmap and the accepted architecture in ADR-0001, ADR-0013, ADR-0018 and ADR-0049.

The aim is to reduce files that combine independently understandable concerns, not to optimize line counts. A large file is only a screening signal. A proposed seam needs at least one additional signal: multiple distinct responsibilities, long orchestration mixed with reusable policy/projection code, materially different dependency sets, multiple independently meaningful test groups, or strong change/fan-in pressure at a public interface. Cohesive files remain whole even if large.

No runtime, schema, API, simulation behavior, dependency, provider, model or resource changes are authorized. No generated documentation or development receipts are requested. Historical migrations are evidence and constraints, not refactor targets.

## Audit method and exclusions

The inventory used tracked source and test files (`git ls-files`) in Python, TypeScript/TSX, JavaScript, HTML/CSS/SCSS and shell/PowerShell/SQL extensions. Files at 250 lines or more were screened; 500+ lines is a strong size signal, while 250-499 lines requires particularly clear responsibility evidence before any split. The resulting appendix lists all 57 screened files. The screen is not a defect list or a commitment to split every row.

Excluded from candidate refactoring: all 68 historical files under `world/migrations/`; lockfiles and other data/configuration; generated bundles, caches, build outputs, vendored dependencies and third-party source; static media; and files below the 250-line screen unless a later ownership/coupling audit identifies a specific boundary. Migration files remain immutable historical records. New model modules, if eventually justified, must preserve Django app registration, model labels and migration graph without schema drift.

For each implementation slice, verify the live inventory and import/caller graph rather than relying on this snapshot. Distinguish direct imports from string references, dynamic imports, test patch targets and public import paths. Do not infer a safe extraction from the ability to import a symbol through a facade: Python monkeypatches bind at the name lookup site, and Django model registration/import order has additional constraints.

## Findings and ranked boundaries

### Priority 1: `world/services.py` and its behavioral tests

`world/services.py` is 9,310 lines and contains 122 top-level functions. This is more than a size outlier: it combines run creation/continuation, decision freezing, snapshots, staff task and meal persistence, reception capacity/service, boundary application, notices/provider work, advancement orchestration, and response projections. Three top-level functions alone are exceptionally large: `freeze_decisions` (711 lines), `_apply_boundary` (2,242), and `advance_run` (1,718). The file imports ORM/transactions and many domain modules. Transaction and `select_for_update()` sites occur in multiple service families, so this is not a safe mechanical move by filename range.

The first extraction candidates, subject to a refreshed dependency map, are cohesive leaf policy/projection areas with low write ownership: serializers/read projections; notice distribution/exposure; and discrete staff-work or meal-preparation helpers. The assigned first read-projection candidate is the person-history payload helper group in [its JIT](world-services-read-projection-extraction-jit.md); its implementation remains gated on current-main refresh and RunRuntime overlap review. The second wave may separate run lifecycle/decision freezing from boundary application and advancement orchestration, but only after each boundary's writes, locks, nested atomic scopes, event order and collaborators are mapped. `freeze_decisions`, `_apply_boundary` and `advance_run` are orchestration roots; do not split their control flow merely to shorten them. Keep each transaction-owning operation visibly atomic and preserve Run/Boundary lock acquisition order, revision fencing, recovery behavior, persistence and event ordering. Do not introduce a generic service framework.

#### Notice and exposure candidate audit (deferred)

The candidate was reviewed on exact `main@3847b24c8568679e62bccf1808d7b5357b9a911d`. No safe cohesive move is selected yet. The notice/exposure functions are not a low-write leaf family: `_record_notice_observation` allocates the next run event sequence and writes both `WorldEvent` and owner-scoped `Evidence`; `_record_candidate_notice_observations` and `_record_typed_notice_observations` derive evidence from event-time recipient/source metadata; `_persist_physical_exposure_candidates` validates provider-result metadata and updates the run's certified coverage cursor; and `_persist_manager_notice_distributions` locks the applied request, source event and existing posts before persisting posts and causal events. These are coupled persistence operations, not independent projections.

The commit owner is `_apply_boundary` at `world/services.py:3988`, which starts `transaction.atomic()` and locks the Run at line 3994; the normal advance path invokes physical-exposure persistence, notice distribution persistence and typed observation recording inside that boundary transaction at lines 7938-7945. The no-future-work completion path has a separate atomic block and Run lock at lines 7356-7357 before persisting distributions and observations. `advance_run` additionally owns runtime lease/revision reconciliation and provider-work recovery around these commits. Moving these writers without moving or weakening those owners risks transaction, fencing, recovery and causal-order changes.

Existing behavior coverage is concentrated in `world/test_services.py`: `PhysicalExposureCandidatePersistenceTests` covers event-linked candidate metadata, legacy provider replay, coverage cursor chronology, invalid recipients/contracts and rollback with the Run boundary at lines 1538-1788. Existing tests also patch `_advance_has_notice_provider_work` through `world.services` at lines 1658 and 1728. The narrow pure helper `_notice_audience_allows_owner` is not a cohesive module boundary by itself, while extracting the persistence family would require preserving caller injection and patch interception across both completion paths. Therefore defer the move; no JIT or roadmap change is warranted for this candidate yet.

Reopen only after the RunRuntime boundary-parity/recovery work is integrated and a fresh exact-main call/lock map identifies one end-to-end notice or exposure behavior whose decision inputs, transactional writer and recovery path can remain within the existing Run-owned boundary. The proposed module must have a one-way dependency map, retain all `world.services` patch targets or prove an explicit injected seam, and map each existing behavioral test to a falsifiable acceptance condition without moving transaction ownership. If that evidence is still absent, retain the current layout.

Production callers include HTTP views, history views and management commands. `world.views` imports `advance_run`, `clock_label`, `continue_run`, `create_run`, `resolve_decisions`, `serialize_person` and `serialize_run`; the routes and request/response contract remain at the existing view boundary. A literal `world.services` scan finds 23 Python files: three production modules (`world/views.py`, `world/history_views.py`, and `profile_longitudinal_run.py`) and 20 test modules. This is a conservative reference count, not a complete dynamic-import graph; recheck imports and string references before every move. The `world.services` module path is a high-fan-in compatibility interface.

`world/test_services.py` (7,051 lines, 143 test methods across 12 classes) covers meal persistence, physical exposure, event evidence, locked doors, recovery, personal activity, staff work, sleeping-place offers, intent/action, and water composition. This is real responsibility spread. Split tests by those behavioral concerns only alongside the corresponding implementation slice; move shared fixture/mixin code once into a deliberate test-support module. Before moving code, inventory every `patch("world.services.*")` target across tests and production. Current targets include `advance_to_next_boundary`, `provider_for`, `freeze_decisions`, `_advance_has_notice_provider_work`, `build_options`, notice interpretation/generation and others. Either preserve lookup indirection or retarget tests in the same reviewed slice, proving the behavior and patch interception still occur. Avoid a facade that makes patches silently ineffective.

### Priority 2: central shared contracts and decision orchestration

`world/codex.py` (2,772 lines, 145 top-level declarations, referenced by 52 files) contains stable enums/event vocabulary, catalog definitions and typed decision packet/option models. It has high fan-in and externally meaningful serialized values. If a later assignment demonstrates a useful concern boundary, group vocabularies by domain in internal modules and keep `world.codex` as a compatibility export surface. Preserve enum values, Pydantic fields/serialization, catalog IDs, provider-facing meaning and contract-version policy in ADR-0018. No broad rename or schema change is part of this plan.

#### Focused `world.codex` follow-up (2026-12-17)

Audited the assigned exact base `main@535e42b44b9849634f6e964380c8fee94bdd325b`, then refreshed the plan branch onto current `main@5052e9f830e8dcededb863fc5fe9a732aa0d6b72`. The intervening PR #318 changes only the HotelMap presentation component and its plan/test files; the codex source, ADR, Django models, provider catalog, and relevant adapter test are unchanged. On the audited source, `world/codex.py` remains 2,772 lines and has 145 top-level declarations; an AST scan found 53 tracked Python files importing it (the prior inventory's 52-file count is stale). The module is not a single catalog: it combines stable `StrEnum` identifiers, Pydantic base/definition models and catalog serialization, scheduling helpers, person state, and option/packet payloads. `DecisionPacket` alone spans lines 2256-2763 and validates across these families.

No bounded first extraction is recommended from this audit. The apparent simple-enum seam is coupled to Django model choice/check definitions in `world/models.py`, Pydantic annotations and validators in the same module, and serialized values consumed by the API/provider path. The compatibility surface also carries class identity: `world/provider_catalog.py` subclasses `TypedModel`, and the decision-composition registry/tests key adapters by the exact option classes exported from `world.codex`. `world/test_decision_composition.py` imports the module and asserts the registry's exact compatibility payload classes; the source/test scan found no `patch()` target against `world.codex`. Splitting the central packet/option family would therefore require an explicit dependency-direction and compatibility design, not a mechanical move. ADR-0018 requires stable identifiers, shared validated catalog serialization, and a provider contract-version change when supplied catalog meaning or shape changes. `requirements.txt` pins Django 6.1.4 and Pydantic 2.14.4; the current models use Pydantic v2 validators and `model_validate`/`model_dump` serialization. No migration currently imports `world.codex`, but Django model choices and constraints use its values, so a moved enum still needs migration-state and `makemigrations --check --dry-run` evidence in a future implementation slice. A focused child JIT is not justified until a smaller cohesive family can be demonstrated without changing serialized identifiers, Pydantic schema, provider meaning, or broad import ownership.

Disposition for this candidate: **retain/defer**. Keep `world.codex` as the authoritative compatibility module. A future assignment may reopen the candidate with a specific cohesive family and a dependency map that proves its independent ownership; do not create a generic `codex_types.py` extraction or divide the file by line ranges. This plan-only audit changes no code, schema, API, migrations, tests, or runtime behavior.

Sequence: no `world.codex` child slice enters the implementation queue from this audit. The candidate remains behind the active service and other already-ranked boundaries until a concrete low-coupling family is demonstrated.

`world/rules.py` (1,667 lines, 18 top-level declarations) combines catalogs/providers, knowledge/understanding projection, option eligibility and packet composition. `build_options` spans roughly lines 550-1477 in the audited version. ADR-0049 requires registered/composable domain behavior and prohibits domain-specific branches in central phase orchestration. The focused audit at current main `43e31069401c23eb6448e3121fa24aee08ca1d2a` recommends one first projection slice, specified in [the knowledge projection extraction JIT](world-rules-knowledge-projection-extraction-jit.md), while retaining option-family extraction until a family-specific context, behavior test boundary and option-order proof are identified. Preserve option eligibility/order and deterministic packet assembly; do not create a generic policy framework.

`world/decision.py` (683 lines) and `world/decision_composition.py` (415) are adjacent concerns but should not be merged or split by assumption. Audit their imports and decision phase ownership together before any later change; maintain ADR-0049's intention/action lifecycle, run-lock/revision fences and legacy packet compatibility.

#### Focused decision boundary audit (2026-12-17)

Audited both modules on exact current main `8d9f6230ebf2def9d9f061aa3153253348e1bd74` after PR #322 merged. ADR-0049 and the v2 invariants remain the governing contracts. `world.rules.build_packet` owns legacy-versus-phase-aware packet construction and deterministic packet validation; `world.decision_composition.DomainCatalog` derives and composes typed candidates; `world.decision` turns the frozen packet into provider input and handles provider transports/fallback. Persistence and phase sequencing remain in `world.services`: `freeze_decisions` snapshots under the Run transaction/lock, `_apply_boundary` persists selected choices, and `advance_run` opens the follow-up action phase only from the latest applied intention choice before advancing the engine under its revision fence. Keep these ownership boundaries intact.

**`world/decision.py`: retain/defer; no child JIT.** Its 683 lines are above the screening threshold and it contains a request-body/criteria builder plus Scripted, Jev, System One, and local-to-hosted fallback providers, so a prompt-builder extraction is superficially plausible. However, `build_decision_body` is used by both request-transport providers and is directly imported by the memory-evaluation request helper; provider classes, `DecisionError`, and provider diagnostics also have stable imports and test patch targets at `world.decision`. In particular, tests patch the provider factories and diagnostic scheduler at that lookup path. Moving the body builder would add a module/error compatibility boundary and new patch/import obligations without showing independent ownership or reducing the central provider boundary. Preserve `world.decision` as-is. Reopen only when prompt/criteria construction gains a distinct owner or evolves independently of provider transport/fallback, and a refreshed caller/test map shows a cohesive dependency set that can move while preserving the `world.decision` import and patch surfaces.

**`world/decision_composition.py`: retain/defer; no child JIT.** The 415-line module is a cohesive typed catalog protocol: definitions and candidate context feed registration/validation, provider-backed eligibility, exact-type compatibility adaptation, intention/action composition, action application, and completion/continuation. Its exact class-identity adapter keys and mixed registered/compatibility payload behavior are part of the boundary. `world.rules` owns the production catalog and packet caller; `world.services` supplies the run-scoped context and applies/continues choices. The 16 focused tests cover local capability projection, registration and validation, provider-vs-compatibility collision, candidate deduplication, phase behavior, and typed compatibility families. Splitting definitions/validation from derivation/composition/application would divide one protocol and create more implicit coupling; this file is below the strong size signal. Reopen only if a catalog subprotocol gains independent callers/change ownership and can retain exact payload class identity, deterministic ordering, and ADR-0049 eligibility/continuation semantics.

Candidate and packet ordering are observable contracts in either future slice: grouped intention codes and each intention's action IDs are sorted, while action candidates for an already-active intention retain source order. ADR-0049 requires one run-locked, revision-fenced persisted intention choice before a separate action packet; singleton intention selection still follows that persisted path, zero-candidate phases create no request, and v36-39 joint packets retain their original meaning. A future extraction must leave those semantics and service-owned lock/revision transactions unchanged. No source, behavior, test, schema, API, provider/model or runtime changes were made in this audit.

### Priority 3: engine and scenario/bootstrap orchestration

`world/engine.py` (1,677 lines) has one principal `advance_to_next_boundary` function (lines 182-end) and small scheduler/resource helpers. Its size mostly reflects a cohesive discrete-event scheduling operation. It is a candidate for extracting pure event scheduling/outcome helpers only if the extraction clarifies deterministic mechanics. Keep ORM/web concerns out, preserve one run-owned mutable SimPy Runtime, event ordering, interruptions, shared-resource queue ordering, replay/rebuild parity and ADR-0001/0013 contracts. No extra scheduler or runtime owner.

`world/bootstrap.py` (1,321 lines) has only eight top-level definitions, with `simulate_bootstrap_day` containing nearly all remaining lines. This may be one ordered pipeline, so do not divide it solely by size. First map phases and side effects; extract named deterministic phases only if they are independently testable without changing seed consumption, entity creation order, event chronology or initial state.

`world/scenario.py` (944 lines, 10 top-level class/function declarations and 21 imports at the refreshed audit base) contains a cohesive pure staff-roster subprotocol beside population checks, ratio-roster adaptation, supervisor-first ordering, bootstrap event construction/order, and one transaction-owning run constructor. The 2026-12-18 audit found a safe narrow extraction candidate: `StaffRosterMember`, the built-in and management-coverage roster definitions/constants, `staff_roster_for_scenario`, and `validate_staff_roster`. These values and validation depend on typed job/schedule catalogs and scenario service-coverage windows; they do not depend on ORM, bootstrap state, random streams, or the constructor. Existing behavior tests directly cover roster composition, job/schedule compatibility, supervisor graph validity, and scenario-selected roster use. Route this candidate through [the scenario roster extraction JIT](stage7-world-scenario-roster-extraction-jit.md). Keep `validate_scenario_population`, `_ratio_roster_members`, `_supervisor_first_roster`, `_scenario_rng`, `_event`, `_ordered_event_specs`, and `create_storm_hotel_run` in `scenario.py`: they respectively own population bounds, an adapter coupled to `world.roster_validation`, persisted creation order, isolated random streams, causal event materialization/order, and the atomic bootstrap/run-construction boundary. Preserve `world.scenario` imports as compatibility exports so existing callers and test patch targets do not move. The JIT changes no scenario selection, seed consumption, generated roster/order, bootstrap state, event sequence, persistence, or public behavior. This is a structural implementation candidate only; it changes no product roadmap disposition or ADR.

#### First-class scenario model audit (2026-12-18)

This source-backed product/model audit first examined UI, API/OpenAPI, Run, creation/resolution, seeded construction, roster/bootstrap paths and behavior tests at `main@6e6f02104d0f715037794ecd3c55c2872f06cd38`. PRs #327 and #328 add planning documents only; they do not change those implementation paths. At the refreshed main `357e13a8309b6453e3a9cb10949a1533ab4de7d2`, the `ScenarioName` enum still has nine accepted codes while the ordinary UI endpoint advertises six; profiler-only `capacity_study` remains separately declared, and the bootstrap factory still encodes scenario-specific construction branches. `Run.scenario` still has no definition version; seed, bootstrap ruleset, typed Sandbox settings, schedule, roster rows and generated history persist at separate boundaries. The same seed uses scenario-independent named random streams, while generated inputs/history are persisted for replay.

This is a semantic/data-model audit, separate from the [scenario roster extraction JIT](stage7-world-scenario-roster-extraction-jit.md), which moves one existing pure structural subprotocol without changing scenario selection or construction. The product JIT recommends a code-authored typed and versioned definition/resolver, with explicit purpose/visibility, fixed facts, treatment factors, seeded variation, resolved per-Run identity and a separate study-arm concept. It keeps `world.scenario` compatibility and defers arbitrary composition until product decisions are made. Preserve both the parent decomposition plan and the structural child JIT: the broader service, model, engine, frontend and test boundaries remain mixed-scope and incomplete, and neither artifact is retired or superseded by this product-model audit.

### Priority 4: persistence model declarations

`world/models.py` (1,361 lines) declares 35 Django models spanning Run/person/world, staff accommodation/work, meals, room visits/reception, boundaries/provider work, decision/evidence/events, notices/exposure and party meals. The domain aggregates suggest possible internal modules, but all currently live in one Django app and model relations/imports are coupled. Do not move models during service extraction. Any later model-module slice must verify app registry discovery, model labels, reverse relations, string references, admin/serializer imports, migration autodetection and a clean `makemigrations --check --dry-run` result. Preserve migration ownership and never rewrite or consolidate existing migration files. Historical migrations may import `world.models` (for example 0015), while most operations use historical app models; keep a stable `world.models` export boundary if modules move. No schema change is authorized here.

### Priority 5: frontend component and transport boundaries

The current frontend is already React/TypeScript, with React Router, TanStack Query, styled-components, Vitest and RTL. Earlier architecture plans describing JSX/Node tests are stale for this base.

`frontend/src/App.tsx` (503 lines) owns the persistent simulation shell, run/session state and sole playback controller across `/` and `/dashboard`. Its length does not justify scattering this state. Keep the route shell mounted and exactly one playback controller/timer; extract only cohesive screen-independent controls if a demonstrated boundary requires it.

`frontend/src/pages/SimulationPage.tsx` was 888 lines before PR #318 extracted `HotelMap` to `frontend/src/features/simulation/HotelMap.tsx`. PR #346 then extracted the historical person-state playback display into `PlaybackPersonStatePanel` while preserving its controller in the page. At exact main `fdf7ec3e5d0976f8167cc324b3c68b56d06c5e3e`, the next candidate is the combined person-detail view under `PersonPanel`'s `detail-scroll`: meal and reception history, current understanding/evidence, and paginated decision/activity/event history. The refreshed [JIT](stage7-simulation-page-person-history-details-extraction-jit.md) moves only that typed, presentational subtree into the simulation feature. `App` retains the selected-person detail query; `PersonPanel` retains history page queries, cursor and loading/error state, request fencing, merge/update behavior, and callback ownership. Keep `PlaybackPersonState` separate. Preserve accessibility, user-visible behavior and route state; add RTL coverage only for the missing page-level detail/pagination rendering contract described by the JIT.

`frontend/src/app/simulationApi.ts` (368 lines, 56 definitions) combines request functions and runtime validation for run/person/history/provider/scenario payloads. Consider a later split only if it produces a clearer API boundary, such as runtime contract validators plus endpoint clients, while preserving manual boundary guards and HTTP behavior. Do not generate clients or alter OpenAPI as a side effect; schema generation is a separate roadmap item. `SimulationPage.styles.ts` (215 lines) and `simulationTypes.ts` (213) are below the size screen and are not current split targets.

The current Vite dependency-integrity scripts and tests under `frontend/scripts/` are new on this audit base but each is below 250 lines (154, 134, 12, 25 and 36 lines respectively). They have narrow install-integrity and lock-change responsibilities, so retain them; their addition does not introduce another oversized candidate.

### Priority 6: developer tooling and evaluation helpers

`tools/worktree_environment.py` (850 lines, 37 declarations) and `tools/test_worktree_environment.py` (616 lines, 21 tests) cover one named worktree/environment lifecycle, including identity, ports, manifest and cleanup. The tests are similarly lifecycle-focused. Keep them intact unless a later audit finds independent ownership boundaries; if split, preserve one manifest/resource owner, exact identity checks and named cleanup behavior.

`tools/roadmap_dashboard.py` (604 lines, 16 declarations) is a local read-only dashboard with parsing, snapshot construction, rendering and server lifecycle. It appears cohesive; retain it absent a demonstrated boundary. Keep shared coordination data read-only.

The `tools/memory_eval/` package is already organized by runner, selectors, manifest, scoring and contracts. Its test file (1,199 lines, 45 tests) spans those behaviors and could be grouped later alongside those existing modules if test navigation is demonstrably costly; no production split is proposed. Other screened finite tools (decision-loop observability and restaurant-table sweep) appear purpose-specific and are retained pending evidence.

## Target architecture and compatibility rules

Use existing package boundaries before inventing a repository-wide architecture. For Django, prefer small internal concern modules under `world` with explicit dependency direction: domain/pure helpers -> persistence-specific domain operations -> run lifecycle orchestration -> HTTP views/commands. A safe incremental destination to evaluate is `world/service_domains/` while `world/services.py` remains a compatibility façade; this avoids an immediate module/package name collision. Candidate modules such as run lifecycle, decision freezing, boundary application, meals, staff work, notices and projections are hypotheses, not a committed file map. Select one only after mapping its imports, writes and patch points. Keep `world/views.py` and URL routing as transport boundaries. Preserve import compatibility at `world.services`, `world.models` and `world.codex` for current callers during incremental migration, but document that compatibility and separately test patch resolution at each moved symbol. Do not make a facade another hidden service locator.

Do not move the ORM into the simulation engine. Keep persistence/transaction owners distinct from pure rules/catalog contracts, and keep API serialization at explicit read/write boundaries. Model and event contracts stay stable unless separately decided through ADR review. Maintain one database/run owner for mutable state and one playback/runtime owner per simulation.

For frontend work, retain the established `app/`, `pages/`, `features/` and `shared/` direction. Keep the persistent App shell and single playback controller above routes. Let `SimulationPage` compose typed, presentational simulation components; keep the manual API transport and runtime payload validation at the network boundary.

For tests, organize by behavior and ownership, not by mirroring every production file. Shared fixture modules should be explicit and small. Every move must preserve discovery, DB transaction semantics, factories/fixtures, patch interception, failure assertions and suite grouping. No tests should assert only that a particular file or import string exists.

## Staged implementation sequence

Each stage is a separate future goal/PR, refreshed against exact current `main`, with a fresh JIT and independent review. A stage may be skipped if the refreshed evidence no longer supports it. No stage authorizes behavior changes.

1. **Service boundary map and first leaf extraction.** Refresh service callers, transaction/lock spans, writes, patch targets and test classes. Choose one cohesive low-risk projection or leaf domain (serializers/read projections are a candidate) and move only that boundary. Acceptance: identical API payload/error semantics; imports through legacy path work; current callers and tests discover; no behavioral diff; transaction and lock ownership unchanged. Checks: focused tests, import/patch-target tests, full Django suite, migration check if model imports move, hosted required checks. Stop if extraction requires circular imports or patch semantics cannot be preserved locally.
2. **Discrete service domains.** Extract one domain at a time (candidate order: notice/exposure, meal preparation, staff work) after each dependency map. Keep writes and atomic scopes with their owning operation. Split matching `test_services.py` classes and shared fixtures only in the same slice. Acceptance includes event/persistence parity, retry/recovery and lock ordering for affected operations. Stop/rollback the slice if event order, DB write set or lock behavior changes.
3. **Run orchestration separation.** Only after leaf domains are stable, reduce `freeze_decisions`, `_apply_boundary` and `advance_run` by delegating coherent operations, not by fragmenting sequential control flow. Keep orchestration roots and their transaction/revision/lock owner explicit. Acceptance includes boundary replay/rebuild, interruption, recovery and exact event/persistence ordering. Stop if the proposed split duplicates mutable state ownership or obscures atomicity.
4. **Shared decision contracts and rules projections.** Keep broad `world.codex` extraction deferred under its focused audit. The first narrow `world.rules.py` candidate is the pure knowledge projection in [its child JIT](world-rules-knowledge-projection-extraction-jit.md); separate providers/projections only after a concrete caller need and domain-local boundary are demonstrated. Validate enum/string IDs, Pydantic schema/serialized packets, provider contract version, deterministic option order and ADR-0049 registration behavior. Stop if a move changes a supplied contract or centralizes domain policy.
5. **Engine/bootstrap/scenario only on proven cohesion seams.** Run exact ownership/phase map first. Extract pure scheduler helpers or independent bootstrap/scenario phases only where seed order, event order, mutable Runtime ownership and replay parity remain unchanged. A cohesive large operation can remain large.
6. **Model declarations, only with explicit app-registry proof.** Treat as a separate architecture decision/slice after service boundaries settle. Preserve app labels, relation metadata and migration graph; no historical migration edits. Stop if Django discovers duplicate/unregistered models or migration autodetection proposes schema changes.
7. **Frontend presentation extraction.** Move one local `SimulationPage.tsx` component at a time, preserving one shell/controller and API contracts. Acceptance: RTL covers user-visible map/person/history behavior and navigation without duplicate playback. Keep App state centralized. The API client split is optional and must be justified independently.
8. **Tool/test files by behavior only.** Keep cohesive worktree lifecycle and dashboard modules intact. Split test files only when it improves behavioral ownership or setup cost; do not split by line-count target.

## Cross-stage gates and rollback

For every source slice: capture behavior baseline from focused existing tests before moving; use a falsifiable behavioral test only for a real uncovered contract, not a change detector. Review imports/cycles and public interfaces; run focused suite, then required full backend/frontend gates for changed source, migration check when Django model import/registration is touched, lint/typecheck/build where applicable, and hosted checks. Compare serialized/API outputs and event sequence where affected. Obtain fresh exact-head review before handoff and integrate only through the repository's serialized PR process.

Stop and return to the manager/product owner if evidence requires an API/schema/domain behavior change, a new persisted contract, an ADR conflict, migration rewrite, a generic framework, a second scheduler/runtime owner, or a broad unrelated cleanup. Roll back only the active slice by reverting its isolated commit/PR; do not combine multiple refactors into a single all-repository move. Preserve compatibility exports until callers are intentionally migrated and an assigned removal slice proves no dependency remains.

## Candidate inventory (all tracked code/test files at least 250 lines)

Line counts are from the audit base. `Strong` is a size screen plus evidenced responsibility seams; `screen` means inspected but no split is currently recommended; `defer` means plausible boundary needs an assigned deeper audit. Counts do not imply quality defects.

### Backend and repository tooling production files

| File | Lines | Evidence / disposition |
| --- | ---: | --- |
| `world/services.py` | 9310 | Strong: many service domains, transaction owners, 3 oversized orchestration functions; staged extraction |
| `world/codex.py` | 2772 | Retain/defer after focused audit on current main `5052e9f`: 145 declarations, 53 Python importers; enum/model-choice values, Pydantic schemas, provider serialization, and adapter class identity are coupled; no safe first extraction demonstrated |
| `world/engine.py` | 1677 | Screen: one central deterministic scheduler operation; pure helper extraction only if proven |
| `world/rules.py` | 1667 | Defer: catalogs, knowledge projection and option/packet composition |
| `world/models.py` | 1362 | Defer: 35 Django models; registry/migration risk |
| `world/bootstrap.py` | 1321 | Screen: one ordered bootstrap pipeline; phase split only with seed/order proof |
| `world/management/commands/profile_longitudinal_run.py` | 1029 | Screen: one profiling command with helpers; separate analysis only if concrete ownership seam appears |
| `world/scenario.py` | 944 | Candidate: built-in staff-roster definitions/validation only; routed to `stage7-world-scenario-roster-extraction-jit.md`. Keep population validation, ratio adaptation, ordered creation, event schedule/materialization and atomic constructor |
| `frontend/src/pages/SimulationPage.tsx` | 708 | Follow-up: one typed person-detail history/understanding presentation boundary; HotelMap and PlaybackPersonStatePanel already extracted |
| `tools/worktree_environment.py` | 850 | Screen: one cohesive identity/environment lifecycle |
| `world/decision.py` | 683 | Retain/defer after focused audit: provider/request boundary is cohesive; reopen if prompt construction gains independent ownership and a lower-coupling dependency/patch map |
| `tools/roadmap_dashboard.py` | 604 | Screen: one local read-only dashboard lifecycle |
| `tools/memory_eval/context_admission.py` | 532 | Screen: one existing memory-evaluation pipeline concern |
| `world/communication.py` | 511 | Defer: notice/composition functions; inspect call graph before boundary choice |
| `frontend/src/App.tsx` | 503 | Screen: persistent shell and sole playback owner; preserve cohesion |
| `world/views.py` | 475 | Screen: HTTP/controller boundary; preserve route and response ownership |
| `world/provider_diagnostics.py` | 442 | Screen: diagnostics concern; keep unless distinct independent phases justify split |
| `world/management/commands/aggregate_housekeeping_cohorts.py` | 438 | Screen: one bounded read-only aggregate command; retain ownership boundary |
| `world/decision_composition.py` | 415 | Retain/defer after focused audit: one typed catalog protocol; reopen if a subprotocol gains independent callers/change ownership without breaking type identity or ordering |
| `tools/memory_eval/runner.py` | 389 | Screen: package already modular by pipeline concern |
| `world/history_views.py` | 378 | Screen: HTTP history boundary; preserve route/response contract |
| `frontend/src/app/simulationApi.ts` | 368 | Defer: optional validators/transport separation; preserve guards |
| `tools/memory_eval/selectors.py` | 356 | Screen: existing package concern module |
| `world/roster_validation.py` | 344 | Screen: dedicated validation purpose |
| `tools/decision_loop_observability.py` | 329 | Screen: finite observability purpose |
| `tools/memory_eval/run_manifest.py` | 326 | Screen: existing package concern module |
| `tools/restaurant_table_mix_sweep.py` | 321 | Screen: finite sweep purpose |
| `tools/memory_eval/scoring.py` | 309 | Screen: existing package concern module |
| `tools/memory_eval/contracts.py` | 307 | Screen: existing package concern module |

### Backend/frontend test files

| File | Lines | Evidence / disposition |
| --- | ---: | --- |
| `world/test_services.py` | 7051 | Strong: 143 tests/12 classes across multiple service domains; split alongside implementations |
| `world/test_api.py` | 2912 | Defer: 68 tests, 63 API tests in one class; inspect endpoint/contract groups and shared fixtures |
| `world/test_engine.py` | 2674 | Defer: 79 tests/2 classes; align only if engine seam is demonstrated |
| `world/test_reception_service.py` | 2620 | Screen: 55 tests/7 classes, cohesive reception domain |
| `world/test_rules.py` | 1963 | Defer: 93 tests/9 classes; align with future rules concern extraction |
| `world/test_decision.py` | 1355 | Defer: 55 tests/1 class; inspect scenario/phase groupings |
| `tools/test_memory_eval.py` | 1199 | Defer: 45 tests/3 classes cover already modular package pipeline |
| `world/test_bootstrap.py` | 1015 | Screen: 34 tests/1 class; one seeded bootstrap pipeline |
| `world/test_staff_offers.py` | 894 | Screen: 22 tests/2 classes; cohesive staff offer behavior |
| `world/test_notice_distribution.py` | 808 | Screen: 13 tests/1 class; cohesive notice distribution |
| `world/test_provider_diagnostics.py` | 690 | Screen: 17 tests/3 classes, cohesive diagnostics |
| `world/test_staff_room_time_sharing.py` | 673 | Screen: 12 tests/1 class, cohesive accommodation behavior |
| `tools/test_worktree_environment.py` | 616 | Screen: 21 tests; lifecycle matches one production helper |
| `world/test_decision_composition.py` | 587 | Defer: 16 tests/2 classes; align with decision composition if extracted |
| `world/test_staff_room_coallocation.py` | 543 | Screen: 11 tests/3 classes, cohesive accommodation behavior |
| `world/test_party_meal_plans.py` | 528 | Screen: 12 tests/1 class, cohesive party meal behavior |
| `world/test_room_inventory.py` | 493 | Screen: 15 tests/2 classes, cohesive inventory behavior |
| `world/test_management_commands.py` | 442 | Candidate: 16 tests/2 unrelated command classes; split only when the corresponding command ownership needs it |
| `world/test_communication.py` | 425 | Screen: 20 tests/2 related notice composition/generation classes |
| `world/test_manager_coverage_scenarios.py` | 416 | Defer: 12 tests/4 classes span management, reception obstruction and API; validate boundaries before any split |
| `world/test_staff_roster_coverage.py` | 363 | Screen: 18 tests/2 classes, cohesive roster coverage |
| `world/test_openapi_contract.py` | 384 | Screen: 11 tests/3 classes, one API contract purpose |
| `world/test_profile_longitudinal_run.py` | 343 | Screen: 9 tests/1 class, one profiling command |
| `world/test_person_history_api.py` | 328 | Screen: 6 tests/1 class, one endpoint contract |
| `world/test_bedroom_occupancy.py` | 299 | Screen: 8 tests/2 classes, related occupancy behavior |
| `world/test_history_api.py` | 283 | Screen: 11 tests/2 classes, related history endpoint behavior |
| `world/test_capacity_study_scenario.py` | 272 | Screen: 5 tests/2 classes, study scenario contract |
| `tools/test_roadmap_dashboard.py` | 255 | Screen: 8 tests/1 class, one dashboard purpose |

## Review checklist

- Does every proposed seam have responsibility/coupling evidence beyond line count?
- Are all public import paths, URL/CLI boundaries and patch targets identified?
- Are Django transaction/lock and migration ownership explicit?
- Are seed use, event order, persisted contracts and replay/runtime ownership preserved?
- Are frontend shell/playback/API guards kept at their current owner boundaries?
- Are cohesive files explicitly retained rather than split to meet arbitrary sizes?
- Are all 57 screened files accounted for and generated/vendor/history files excluded for the right reasons?
- Does each future stage have a bounded dependency, acceptance, validation and stop/rollback rule?
- Is this still a plan only, with no implied authorization to change source or runtime behavior?
