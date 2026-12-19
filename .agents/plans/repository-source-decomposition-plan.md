# Repository source and test decomposition plan

## Purpose, authority, and audit base

This is a repository-wide investigation plan for separately assigned refactors. It does not authorize implementation. The inventory and broad architectural dispositions were refreshed in an isolated worktree against exact `origin/main@353674406c05616a59d072d11ce016cc87655b20` on 2026-12-19. The manager integration branch is now `0b3ff85d5601c8559710b95e0479ed92fe3a3bd6`; source-specific child JITs refresh from its head when it differs from main. PR #315's original 57-file screen and earlier rows are historical inputs, not current counts. This refresh accounts for the merged person-history projection and rules projection extractions (#317 and #325), the restaurant seating package boundary (#334), the Scenario catalog/manifest and Run version work (#329/#340), RunRuntime and boundary-parity integration (#330), person-history detail presentation (#347), matched bootstrap history (#352), cooking timer takeover (#353), durable provider-attempt history (#354), the integrated staff-work payload mapper (`world.staff_work_payloads`), scenario bootstrap event assembler (`world.scenario_bootstrap_events`), and person-knowledge read adapter (`world.service_domains.person_knowledge_reads`). Current source/ADR evidence is summarized below; every implementation still needs a fresh exact-base JIT and source-specific review.

The aim is to reduce files that combine independently understandable concerns, not to optimize line counts. A large file is only a screening signal. A proposed seam needs at least one additional signal: multiple distinct responsibilities, long orchestration mixed with reusable policy/projection code, materially different dependency sets, multiple independently meaningful test groups, or strong change/fan-in pressure at a public interface. Cohesive files remain whole even if large.

The plan is subordinate to the v2 delivery roadmap and accepted architecture, especially ADR-0001, ADR-0013, ADR-0018, ADR-0049, ADR-0053, ADR-0054, ADR-0055, ADR-0056 and ADR-0057. No source, runtime, schema, API, behavior, dependency, provider, model or resource changes are authorized by this audit. Historical migrations are evidence and constraints, not refactor targets.

Completed Artifact Custody at this successor refresh retires only the completed child JITs for PR #317 person-history payloads, PR #325 knowledge projection and PR #347 person-history detail presentation. Their durable module/component and behavior-test outcomes are in the current base and summarized in this parent. The scenario-roster JIT remains through the manager's combined integration PR: its pure extraction is committed on integration commit 42241dd9 but is not yet part of main; the parent remains because its repository-wide scope is mixed and incomplete.

## Audit method and exclusions

The inventory uses `git ls-files` and tracked `.py`, `.ts`, `.tsx`, `.js`, `.jsx`, `.html`, `.css`, `.scss`, `.sh`, `.ps1` and `.sql` files. The current eligible inventory contains 245 tracked files: 73 historical `world/migrations/` files, 55 backend production files, 24 frontend production files, 20 tooling production files, 67 test files and 6 other repository support files. The 73 migrations are excluded from refactoring and remain immutable. Generated/vendor/build/cache/media and lock/config/data files are excluded. Files below 250 lines remain outside the screen unless a later ownership audit identifies a specific boundary.

The current screen contains 62 files at 250+ lines, including 36 at 500+ and 17 at 1,000+. A 500-line count is a strong screen signal; 250-499 lines needs especially clear responsibility evidence. The complete screen is grouped by backend, frontend, tooling and tests below. It is a current inventory, not a defect list or commitment to split every file. Current counts and dispositions are broad-screen results; an assigned JIT must refresh imports, callers, string/dynamic references, patch targets, test behavior groups and transaction/lock ownership against its exact base.

For each implementation, distinguish imports from string references, dynamic imports, test patch targets and public paths. Python monkeypatches bind at the name lookup site; a facade alone does not preserve patches. Django model registration/import order, persisted event order, seeded generation and RunRuntime ownership impose additional constraints.

## Findings and ranked boundaries

### Priority 1: `world/services.py`, RunRuntime boundaries and behavioral tests

At integration base `446dd773`, before the provider-work extraction, `world/services.py` was 9,563 lines with 119 top-level functions. At current integration head `0b3ff85d5601c8559710b95e0479ed92fe3a3bd6`, after that extraction, it is 9,459 lines with 115 top-level functions. Its largest operations remain `_apply_boundary`, `advance_run` and `freeze_decisions`. It combines Run lifecycle and decision freezing, boundary application, meal/reception/staff persistence, notices/exposure, provider orchestration, and read projections. This is the repository's highest architectural-value decomposition target, and also its most coupled. No source move is selected from the line count alone. Broad-screen inventory counts below remain pinned to the exact-main audit base `35367440` and are not recast as integration-branch counts.

Current architecture materially changes the old service map. ADR-0053 and PR #330 put one mutable SimPy runtime behind Run ownership, fencing, persisted commands and SQL boundary commits; `world/run_runtime.py` is a thin RunRuntime interface, while `world/run_runtime_worker.py` owns the worker/dispatcher boundary. ADR-0057 and PR #354 add a durable invocation/submission ledger in `world/provider_attempt_history.py`, with write-ahead submission rows, RunRuntime generation fencing, ambiguity stop rules, and a read-only reconciler. Provider network work stays outside DB transactions. ADR-0056/#353 also changes cooking timers, meal-window duty and takeover semantics. Any service extraction must preserve Run/Boundary lock order, revision/lease checks, runtime invalidation/rebuild, provider attempt recording and causal/persistence ordering as well as prior meal, staff and notice contracts.

The row-to-payload leaf `_staff_task_payload` and `_staff_work_offer_payload` is integrated in `world.staff_work_payloads` at shared-branch commit `157988b3`. `world.services` keeps their names as compatibility imports; queryset selection, relation loading, authorization and recipient filtering remain in the serializers. The source move was validated under its own JIT. Other service families need separate exact-target seams and should serialize around edits to `world/services.py`.

The previously selected person-history payload helper extraction is complete in PR #317 (`world/person_history_payloads.py`); its implementation JIT was retired at integration commit 6f26c67f after its durable module and behavior tests were verified in the base. `serialize_run` and `serialize_person` remain read-only API projections in `world/services.py`, but both call overlapping service-local helpers for task, staff, schedule, room-visit, decision-signal, location and current-evidence views. `world.views` calls them for run list/detail/settings and person detail. Their 364 combined lines are not yet a clean move: extracting them alone changes helper name-lookup and patch behavior, while moving their dependency subgraph may blur the transport/projection boundary. Defer a serializer module until an exact helper/caller/patch map shows a cohesive one-way dependency seam.

#### Person knowledge read-projection extraction (integrated)

The integration at `446dd773` moved the bounded read-only helper group from `world/services.py` to `world/service_domains/person_knowledge_reads.py`: `_knowledge`, `_knowledge_for_people`, `_current_evidence_for_people`, `_evidence_record`, `_notice_interpretations_for_people` and `_validated_notice_interpretation`. Together they adapt source-linked Evidence rows into raw owner knowledge, current-claim inputs and validated notice beliefs. They use materially different ORM/type dependencies from central Run orchestration and have separate behavior coverage for owner scoping, logical-time filtering, query counts, correction provenance, malformed notice evidence and guest-only visibility. The [person knowledge read-projections JIT](world-service-person-knowledge-read-projections-jit.md) records its exact source/acceptance map.

The module is a persistence-specific adapter below orchestration and separate from the pure `world.knowledge_projection` functions. All six names remain imported by `world.services`, so existing tests and callers resolve their imports there. `freeze_decisions` and the person/reception projections retain their existing transaction, lock, query caller and response assembly. Session 3's lifecycle import remains near the top of services; Session 4's six-name compatibility import is at the tail. Those are distinct hunks.

Do not include `_water_source_contexts_for_people`, whose route/capability logic belongs to domain context; `_notice_observations_for_people` or `_notice_audience_allows_owner`, which cross the privacy validation and writer boundary; any notice/evidence writer; or whole API serializers. This is a small staged extraction, not a new generic projection framework.

#### Room-visit person/API projection candidate (plan refreshed at 0b3ff85d)

At exact integration head `0b3ff85d5601c8559710b95e0479ed92fe3a3bd6`, `world/services.py` has a bounded three-helper read/projection seam: `_room_visit_latest_outcome` (lines 8965-8985), `_room_visit_requester_payload` (8988-8992), and `_room_visit_occupant_payload` (8995-9001). The only service-facing call sites are in `serialize_run` (lines 9056-9275) and `serialize_person` (9282-9433); within the helper group, `_room_visit_requester_payload` calls `_room_visit_latest_outcome`. The outcome reader queries later same-Run `WorldEvent` rows after the request's causal event, orders newest first, and matches the request by `request_id`, `room_visit_id`, or stringified `activity_id`. Keep this exact filter, ordering and first-match behavior.

`world/test_api.py::HotelRunApiTests.test_room_visit_projection_exposes_only_each_participants_own_response` checks requester/occupant role shapes, pending versus allowed responses, absence of response lists on requester payloads, and guest-name privacy in both Run detail and person detail. `world.test_services.StaffWorkOpportunityTests.test_all_room_occupants_allow_then_cleaning_completes_once` checks that the latest matching completed staff-work event and its completion outcome appear in person history. The repository scan finds no other helper callers or direct `world.services` patch targets. ADR-0023 requires independent private responses for each physically present guest and prevents exposing another participant's answer. Keep requester and occupant projections scoped as they are.

The candidate target is `world/service_domains/room_visit_projections.py`, a persistence-backed read/projection module with no dependency on `world.services`; `world.services` keeps compatibility bindings and both serializers retain their queryset selection, list ordering, and call-site ownership. The exact import/export hunk must be coordinated with Session 2's meal-preparation move and Session 3's active lifecycle work. This is a plan-only candidate: do not edit source or tests until those owners hand off, the manager confirms the exact hunk, and this JIT is refreshed to the then-current integration head and passes exact-plan review. Do not extract either serializer, move queries from its callers, alter response fields, add migrations, or change room-visit model/event semantics. Existing behavior tests cover the selected contract; add tests only if the post-move audit finds a real uncovered behavior gap.

#### Notice and exposure candidate audit (deferred)

The notice/exposure family remains deferred. `_record_notice_observation` writes sequenced `WorldEvent` and owner-scoped `Evidence`; candidate and typed observation functions consume event-time recipient/source metadata; `_persist_physical_exposure_candidates` advances certified coverage; `_persist_manager_notice_distributions` locks and writes request/source/post/event state. These are persistence operations, not independent projections. They are invoked inside Run-owned boundary/completion commit paths in `world.services`; `advance_run` also performs runtime lease/revision reconciliation and provider-work recovery. Extracting the family risks transaction, fencing, recovery and causal-order changes. The 2026-12-18 audit at `3847b24` was refreshed against the current source names and new provider/runtime protocols; the disposition remains defer. Reopen only after a fresh exact-main call/lock/write map defines one end-to-end behavior within the existing owner transaction, preserves recorder/fencing behavior and identifies falsifiable tests. No current JIT is selected for this writer family.

The commit owner remains the Run boundary path: `_apply_boundary` owns transactional application and Run locking; completion has a separate atomic/locked path for notice outcomes. `advance_run` additionally owns RunRuntime lease/revision reconciliation and provider-work recovery around these commits. Moving these writers without moving or weakening those owners risks transaction, fencing, recovery and causal-order changes.

Existing behavior coverage is concentrated in `world/test_services.py`: `PhysicalExposureCandidatePersistenceTests` covers event-linked candidate metadata, legacy provider replay, coverage cursor chronology, invalid recipients/contracts and rollback with the Run boundary at lines 1538-1788. Existing tests also patch `_advance_has_notice_provider_work` through `world.services` at lines 1658 and 1728. The narrow pure helper `_notice_audience_allows_owner` is not a cohesive module boundary by itself, while extracting the persistence family would require preserving caller injection and patch interception across both completion paths. Therefore defer the move; no JIT or roadmap change is warranted for this candidate yet.

#### Run lifecycle and decision-orchestration decomposition (active JIT sequence)

At integration head `446dd773007de0ffb5fd1fc82b8aaa1e7e2384ec`, the first mapped orchestration seam is the adjacent advance provider-work lifecycle in `world/services.py`: `_lock_advance_provider_owner`, `_claim_advance_provider_work`, `_persist_advance_provider_work` and `_revalidate_advance_provider_owner` at lines 6764-6872. They form one database-backed claim/persist/fence unit and call no service-layer function. The current JIT is [Run lifecycle and decision orchestration](world-services-run-lifecycle-decision-orchestration-jit.md). Its first slice moves only these helpers to `world/advance_provider_work.py`, keeps their lookup names imported in `world.services`, and leaves `advance_run`, notice detection, provider orchestration, Run transaction ownership and event flow in services. The top-level module remains under `world`; the separate `world/service_domains/` package is not required for this family.

The imported helper names at the top of `world/services.py` are separate from Session 4's person-knowledge re-export at the file tail. The source slice passed focused tests and exact review at `c54e03bf`; the refreshed plan and source diff on `446dd773` are awaiting fresh exact-head review before handoff. Later decision resolve/freeze, boundary application and Run lifecycle/runtime slices each need fresh source maps and exact JIT reviews. Preserve `world/run_runtime_commands.py` as durable command/fence owner, `world/run_runtime_worker.py` as worker dispatcher, and `world/run_runtime.py` as the per-Run in-memory Runtime contract. Keep provider transport in `world.decision`/`world.communication`, and keep SQL boundary commits in their current Run owners until a complete transaction protocol is separately mapped.

Reopen only after a fresh exact-main call/lock/write map identifies one end-to-end notice or exposure behavior whose decision inputs, transactional writer and recovery path remain within the existing Run-owned boundary. The proposed module must have a one-way dependency map, retain all `world.services` patch targets or prove an explicit injected seam, and map each existing behavioral test to a falsifiable acceptance condition without moving transaction ownership. If that evidence is still absent, retain the current layout.

Current call-site evidence: AST import scanning finds `world.services` in 29 other Python files: four production modules (`world/views.py`, `world/history_views.py`, `world/run_runtime_worker.py`, and `profile_longitudinal_run.py`) and 25 test modules. Literal patch scanning finds 113 `patch("world.services.*")` sites. This remains a high-fan-in compatibility and test-interception surface. Recheck the exact patch names for any chosen move; do not turn `world.services` into a hidden service locator.

`world/views.py` is 551 lines with 22 top-level view/helper functions; the largest, `run_list`, is 146 lines. `config/urls.py` explicitly maps run lifecycle, scenario configuration, person detail and command status routes to this HTTP module, while the event/person-history page endpoints are owned by `world/history_views.py`. `views.py` imports run creation and serializers from `world.services`, scenario/catalog validators, provider readiness and command submission. It remains a transport boundary, not a second service layer. Preserve URL names, methods, validation/error responses and response projection semantics. `world/history_views.py` (378 lines, six top-level functions) groups event history, as-of state reduction and paginated person history; keep it as a privacy-safe read endpoint boundary. Current tests patch named view globals in `world.test_api`, `test_openapi_contract`, `test_provider_selection` and runtime command tests, so patches must stay at their call-site lookup.

`world/test_services.py` is 7,424 lines with 149 test methods across 14 classes. It spans meal persistence, exposure/evidence, locked doors, boundary recovery and RunRuntime revision reconciliation, personal activity, staff work, offers/accommodation, intent/action and water composition. This is real behavior-group spread, but classes and shared fixtures must move only with the corresponding source slice. `world/test_api.py` is 3,553 lines / 85 tests across four classes; `world/test_engine.py` is 3,051 / 87 tests across two classes. The API and engine suites each include one broad owner class and should not be split by line count. Test ownership and test split order follow the production seam; keep patch interception meaningful.

### Priority 2: central shared contracts and decision orchestration

`world/codex.py` (2,779 lines, 145 top-level declarations, directly imported by 56 tracked Python files at this base) contains stable enums/event vocabulary, catalog definitions and typed decision packet/option models. It has high fan-in and externally meaningful serialized values. Preserve it as a compatibility surface unless a later exact-main audit demonstrates one concern family with independent ownership. Preserve enum values, Pydantic fields/serialization, catalog IDs, provider-facing meaning and ADR-0018 contract-version policy. No broad rename or schema change is selected.

#### Focused `world.codex` follow-up (2026-12-17)

Audited the assigned exact base `main@535e42b44b9849634f6e964380c8fee94bdd325b`, then refreshed the plan branch onto current `main@5052e9f830e8dcededb863fc5fe9a732aa0d6b72`. The intervening PR #318 changes only the HotelMap presentation component and its plan/test files; the codex source, ADR, Django models, provider catalog, and relevant adapter test are unchanged. On the audited source, `world/codex.py` remains 2,772 lines and has 145 top-level declarations; an AST scan found 53 tracked Python files importing it (the prior inventory's 52-file count is stale). The module is not a single catalog: it combines stable `StrEnum` identifiers, Pydantic base/definition models and catalog serialization, scheduling helpers, person state, and option/packet payloads. `DecisionPacket` alone spans lines 2256-2763 and validates across these families.

No bounded first extraction is recommended from this audit. The apparent simple-enum seam is coupled to Django model choice/check definitions in `world/models.py`, Pydantic annotations and validators in the same module, and serialized values consumed by the API/provider path. The compatibility surface also carries class identity: `world/provider_catalog.py` subclasses `TypedModel`, and the decision-composition registry/tests key adapters by the exact option classes exported from `world.codex`. `world/test_decision_composition.py` imports the module and asserts the registry's exact compatibility payload classes; the source/test scan found no `patch()` target against `world.codex`. Splitting the central packet/option family would therefore require an explicit dependency-direction and compatibility design, not a mechanical move. ADR-0018 requires stable identifiers, shared validated catalog serialization, and a provider contract-version change when supplied catalog meaning or shape changes. `requirements.txt` pins Django 6.1.4 and Pydantic 2.14.4; the current models use Pydantic v2 validators and `model_validate`/`model_dump` serialization. No migration currently imports `world.codex`, but Django model choices and constraints use its values, so a moved enum still needs migration-state and `makemigrations --check --dry-run` evidence in a future implementation slice. A focused child JIT is not justified until a smaller cohesive family can be demonstrated without changing serialized identifiers, Pydantic schema, provider meaning, or broad import ownership.

Disposition for this candidate: **retain/defer**. Keep `world.codex` as the authoritative compatibility module. A future assignment may reopen the candidate with a specific cohesive family and a dependency map that proves its independent ownership; do not create a generic `codex_types.py` extraction or divide the file by line ranges. This plan-only audit changes no code, schema, API, migrations, tests, or runtime behavior.

Sequence: no `world.codex` child slice enters the implementation queue from this audit. The candidate remains behind the active service and other already-ranked boundaries until a concrete low-coupling family is demonstrated.

`world/rules.py` is 1,598 lines at this base. The pure knowledge projection moved to `world/knowledge_projection.py` in PR #325, preserving the `world.rules` compatibility exports; that child JIT was retired at integration commit 6f26c67f after its durable module and behavior tests were verified in the base. The remaining module combines catalogs, provider selection, option eligibility and packet composition, with `build_options` retaining the central phase boundary. Under ADR-0049, no option-family extraction is selected: first show a domain-local context/test boundary and prove deterministic candidate/order and registration behavior. Keep provider/domain composition out of a generic central policy framework.

`world/decision.py` (683 lines) and `world/decision_composition.py` (415) are adjacent concerns but should not be merged or split by assumption. Audit their imports and decision phase ownership together before any later change; maintain ADR-0049's intention/action lifecycle, run-lock/revision fences and legacy packet compatibility.

#### Focused decision boundary audit (2026-12-17)

Audited both modules on exact current main `8d9f6230ebf2def9d9f061aa3153253348e1bd74` after PR #322 merged. ADR-0049 and the v2 invariants remain the governing contracts. `world.rules.build_packet` owns legacy-versus-phase-aware packet construction and deterministic packet validation; `world.decision_composition.DomainCatalog` derives and composes typed candidates; `world.decision` turns the frozen packet into provider input and handles provider transports/fallback. Persistence and phase sequencing remain in `world.services`: `freeze_decisions` snapshots under the Run transaction/lock, `_apply_boundary` persists selected choices, and `advance_run` opens the follow-up action phase only from the latest applied intention choice before advancing the engine under its revision fence. Keep these ownership boundaries intact.

**`world/decision.py`: retain/defer; no child JIT.** Its current 792 lines contain a request-body/criteria builder plus Scripted, Jev, System One, and local-to-hosted fallback providers. ADR-0057 now also couples the provider call chain to the durable invocation/submission recorder and ambiguity rules. `build_decision_body` is used by request-transport providers and the memory-evaluation helper; provider classes, `DecisionError`, diagnostics and patch targets retain the `world.decision` import surface. Moving the body builder would add a compatibility boundary without proving independent ownership. Reopen only when prompt/criteria construction gains a distinct owner and evolves independently of transport, fallback and attempt recording; preserve the import and patch paths.

**`world/decision_composition.py`: retain/defer; no child JIT.** The 415-line module is a cohesive typed catalog protocol: definitions and candidate context feed registration/validation, provider-backed eligibility, exact-type compatibility adaptation, intention/action composition, action application, and completion/continuation. Its exact class-identity adapter keys and mixed registered/compatibility payload behavior are part of the boundary. `world.rules` owns the production catalog and packet caller; `world.services` supplies the run-scoped context and applies/continues choices. The 16 focused tests cover local capability projection, registration and validation, provider-vs-compatibility collision, candidate deduplication, phase behavior, and typed compatibility families. Splitting definitions/validation from derivation/composition/application would divide one protocol and create more implicit coupling; this file is below the strong size signal. Reopen only if a catalog subprotocol gains independent callers/change ownership and can retain exact payload class identity, deterministic ordering, and ADR-0049 eligibility/continuation semantics.

Candidate and packet ordering are observable contracts in either future slice: grouped intention codes and each intention's action IDs are sorted, while action candidates for an already-active intention retain source order. ADR-0049 requires one run-locked, revision-fenced persisted intention choice before a separate action packet; singleton intention selection still follows that persisted path, zero-candidate phases create no request, and v36-39 joint packets retain their original meaning. A future extraction must leave those semantics and service-owned lock/revision transactions unchanged. No source, behavior, test, schema, API, provider/model or runtime changes were made in this audit.

### Priority 3: engine, scenario and bootstrap boundaries

`world/engine.py` is 1,999 lines. Its principal `_engine_boundary_stream` is 1,721 lines; `EngineRuntime` wraps that generator and `advance_to_next_boundary` remains a small compatibility entrypoint. This is one ordered SimPy boundary operation, not a set of independent handlers selected by line range. ADR-0053 assigns mutable environment/resource state to one fenced RunRuntime and SQL commit/reconstruction to the application boundary. Keep the engine free of ORM/HTTP ownership and retain event ordering, interruption/resource queue behavior, replay/rebuild parity and one runtime owner. Only extract a pure helper after a specific behavior has independent inputs/tests and the RunRuntime caller contract stays unchanged.

`world/bootstrap.py` is 1,321 lines, of which `simulate_bootstrap_day` is 1,117. It remains one seeded ordered pipeline; no phase extraction is selected. Any future phase must preserve RNG stream/draw order, person creation, initial history, causal events and bootstrap ruleset identity.

`world/scenario.py` is 948 lines after the pure roster module moved. Typed scenario resolution/version persistence and matched guest/staff bootstrap lanes remain under ADR-0054/0055, alongside population validation, ratio adaptation, deterministic creation order, event materialization and the transaction-owning constructor. The pure staff-roster group (`StaffRosterMember`, roster definitions/constants, `staff_roster_for_scenario` and `validate_staff_roster`) is extracted to `world/scenario_rosters.py` in Session 2 commit `069046f1205194685f07abb6e6a9411561fad931`, integrated on this branch as `42241dd96ebb6b7769549f0881dd5868567d7a55`. Existing imports remain available through `world.scenario`. Keep population/ratio adaptation, scenario resolution, seeded construction, bootstrap merge/remapping, event order and `create_storm_hotel_run` in `world.scenario`. The next selected structural slice is the separately reviewed [scenario bootstrap event assembly JIT](stage7-scenario-bootstrap-event-assembly-extraction-jit.md), which moves only lane-key remapping/merge, causal event ordering and unsaved `WorldEvent` projection; `create_storm_hotel_run` retains transaction and persistence ownership. Do not treat either extraction as approval for scenario composition or product semantics changes.

#### First-class scenario model audit (historical design boundary)

This source-backed product/model audit first examined UI, API/OpenAPI, Run, creation/resolution, seeded construction, roster/bootstrap paths and behavior tests at `main@6e6f02104d0f715037794ecd3c55c2872f06cd38`. Its later exact-source base `357e13a8309b6453e3a9cb10949a1533ab4de7d2` predates PR #340 scenario-version persistence and #352 matched bootstrap history. Accepted ADR-0054 defines curated, typed, code-authored versioned presets; ADR-0055 defines matched guest histories for the capacity study. PR #340 persists scenario identity for new Runs, and PR #352 separates capacity-study guest/staff bootstrap lanes. These shipped decisions supersede the audit's older statement that `Run.scenario` has no definition version and that the guest lanes were unresolved.

This is a semantic/data-model audit, separate from the [scenario roster extraction JIT](stage7-world-scenario-roster-extraction-jit.md), which moves one existing pure structural subprotocol without changing scenario selection or construction. The product JIT recommends a code-authored typed and versioned definition/resolver, with explicit purpose/visibility, fixed facts, treatment factors, seeded variation, resolved per-Run identity and a separate study-arm concept. It keeps `world.scenario` compatibility and defers arbitrary composition until product decisions are made. Preserve both the parent decomposition plan and the structural child JIT: the broader service, model, engine, frontend and test boundaries remain mixed-scope and incomplete, and neither artifact is retired or superseded by this product-model audit.

### Priority 4: persistence model declarations

`world/models.py` is 1,546 lines with 42 Django model classes spanning Run/person/world, staff accommodation/work, meals, reception, boundaries/provider work, decision/evidence/events, notices/exposure and party meals. The domain aggregates suggest possible internal modules, but all currently live in one Django app and model relations/imports are coupled. Do not move models during service extraction. Any later model-module slice must verify app registry discovery, model labels, reverse relations, string references, admin/serializer imports, migration autodetection and a clean `makemigrations --check --dry-run` result. Preserve migration ownership and never rewrite or consolidate the 73 historical migration files. Keep a stable `world.models` export boundary if modules move. No schema change is authorized here.

### Priority 5: frontend component and transport boundaries

The frontend is React/TypeScript with React Router, TanStack Query, styled-components, Vitest and RTL.

`frontend/src/App.tsx` (505 lines) owns the persistent shell, run/session state and single playback controller across `/` and `/dashboard`; retain that owner.

`frontend/src/pages/SimulationPage.tsx` is 562 lines after the behavior-preserving HotelMap, PlaybackPersonStatePanel and PersonHistoryDetails extractions (#318/#346/#347). The page still owns interaction/query orchestration; no next presentational component is selected from the current screen. Reopen only after a current props/state/test/style audit finds a distinct local presentation contract. Do not move App state, route ownership, API transport, playback, or simulation behavior.

`frontend/src/app/simulationApi.ts` is 440 lines and its behavior tests are 349 lines. It combines endpoint calls and runtime response validation, but no safe split is selected: network checks are a manual boundary contract and OpenAPI changes are independent. Preserve transport behavior and typed guards unless a focused exact-main audit demonstrates that a split improves ownership without duplicated validation. The current screen includes only App, SimulationPage and this API client; the other frontend source files remain below threshold.

The current Vite dependency-integrity scripts and tests under `frontend/scripts/` are new on this audit base but each is below 250 lines (154, 134, 12, 25 and 36 lines respectively). They have narrow install-integrity and lock-change responsibilities, so retain them; their addition does not introduce another oversized candidate.

### Priority 6: developer tooling and evaluation helpers

`tools/worktree_environment.py` (861 lines) and `tools/test_worktree_environment.py` (676 lines) cover one named worktree/environment lifecycle, including identity, ports, manifest and cleanup. Keep them intact; if a later audit identifies independently owned behavior, preserve one manifest/resource owner, exact identity checks and named cleanup.

`tools/roadmap_dashboard.py` (857 lines) is a local read-only dashboard with parsing, snapshot construction, rendering and server lifecycle. It remains cohesive; keep shared coordination data read-only.

The `tools/memory_eval/` package is already organized by runner, selectors, manifest, scoring and contracts. `context_admission.py` is one pipeline step; its 1,199-line test file spans package behaviors, but no measured navigation/setup problem justifies splitting it independently of a future package change. `decision_loop_observability.py` and `restaurant_table_mix_sweep.py` are finite analysis tools and remain cohesive. No tooling source candidate is selected.

## Target architecture and compatibility rules

Use existing package boundaries before inventing a repository-wide architecture. For Django, prefer small internal concern modules under `world` with explicit dependency direction: domain/pure helpers -> persistence-specific domain operations -> run lifecycle orchestration -> HTTP views/commands. A safe incremental destination to evaluate is `world/service_domains/` while `world/services.py` remains a compatibility façade; this avoids an immediate module/package name collision. Candidate modules such as run lifecycle, decision freezing, boundary application, meals, staff work, notices and projections are hypotheses, not a committed file map. Select one only after mapping its imports, writes and patch points. Keep `world/views.py` and URL routing as transport boundaries. Preserve import compatibility at `world.services`, `world.models` and `world.codex` for current callers during incremental migration, but document that compatibility and separately test patch resolution at each moved symbol. Do not make a facade another hidden service locator.

Do not move the ORM into the simulation engine. Keep persistence/transaction owners distinct from pure rules/catalog contracts, and keep API serialization at explicit read/write boundaries. Model and event contracts stay stable unless separately decided through ADR review. Maintain one database/run owner for mutable state and one playback/runtime owner per simulation.

For frontend work, retain the established `app/`, `pages/`, `features/` and `shared/` direction. Keep the persistent App shell and single playback controller above routes. Let `SimulationPage` compose typed, presentational simulation components; keep the manual API transport and runtime payload validation at the network boundary.

For tests, organize by behavior and ownership, not by mirroring every production file. Shared fixture modules should be explicit and small. Every move must preserve discovery, DB transaction semantics, factories/fixtures, patch interception, failure assertions and suite grouping. No tests should assert only that a particular file or import string exists.

## Staged implementation sequence

Architectural value and implementation readiness are distinct. Service decomposition has the largest potential payoff but the highest coupling. The roster foundation, scenario event assembly, staff payload mapper, and person-knowledge read adapter are integrated. The Run lifecycle/decision-orchestration owner goal and JIT are active at integration base `446dd773007de0ffb5fd1fc82b8aaa1e7e2384ec`. Each later implementation slice needs its own bounded scope and current-base review; this parent plan does not authorize work beyond the current exact-base child JIT.

1. **Scenario roster foundation (implemented).** The pure definitions and validation moved in Session 2 commit `069046f1205194685f07abb6e6a9411561fad931`, present here as `42241dd96ebb6b7769549f0881dd5868567d7a55`. Compatibility imports remain in `world.scenario`.
2. **Scenario bootstrap event assembly (integrated).** The bounded event-key assembly lives in `world/scenario_bootstrap_events.py` at integration commit `c54e03bf`; its JIT specifies remapping and stable causal order while retaining constructor transaction and persistence.
3. **Service mapper leaf (integrated).** `_staff_task_payload` / `_staff_work_offer_payload` live in `world.staff_work_payloads` and are re-exported by `world.services` at integration commit `157988b3`; query/relation loading, filtering and serialization remain service-owned.
4. **Person-knowledge read projection (integrated).** The six read helpers live in `world/service_domains/person_knowledge_reads.py` at integration commit `446dd773`. Their names remain imported by `world.services`; `freeze_decisions` and person/reception caller transactions remain in services.
5. **Run lifecycle and decision orchestration, first claim slice (active).** Follow [world-services-run-lifecycle-decision-orchestration-jit.md](world-services-run-lifecycle-decision-orchestration-jit.md). The first reviewed slice moves only the four adjacent advance provider-work claim/persist/fence helpers to `world/advance_provider_work.py`. Keep `advance_run`, decision resolution/freezing, boundary application, command ownership, and worker/runtime lifecycle in their current modules. Preserve transactions, lock order, revision/lease fences, provider provenance, ambiguity stops, replay, event order and service lookup/patch compatibility.
6. **Other service leaves, serialized by concrete hunks.** Any further leaf move needs its own exact-base contract map and JIT. Keep writes/atomic scopes in the existing owner unless a reviewed JIT explicitly moves a complete transaction protocol. Notice/exposure remains deferred. Meal, staff and reception work each require their own behavior map, particularly ADR-0029/0030/0034/0052/0056.
7. **Later Run orchestration slices.** After the first claim slice and relevant leaf work, refresh the source map before considering `resolve_decisions`, `freeze_decisions`, `_apply_boundary`, `continue_run`, `create_run_runtime` or `advance_run`. Treat those as Run-owned orchestration, not oversized functions to fragment. Retain transaction and lock order, RunRuntime generation/revision fencing, command idempotency, cache invalidation/reconstruction, provider provenance, ambiguity stops, recovery, event order and SQL boundary semantics. Any changes to `world/services.py`, `world/run_runtime.py`, `world/run_runtime_worker.py`, `world/engine.py` or runtime command tests need a bounded ownership set and exact-hunk coordination.
8. **Scenario/bootstrap and engine follow-ons.** After the roster foundation and event assembly, only extract a named deterministic phase if it has pure inputs and falsifiable behavior boundaries. Keep scenario resolution, manifest/version, guest/staff bootstrap lane execution, seed streams and causal event materialization distinct. Do not split `world/bootstrap.py`'s seeded ordered pipeline without a separate named phase. Engine changes stay within the single RunRuntime lifecycle.
9. **Shared vocabulary and decisions.** `world.codex.py` remains retain/defer due high fan-in, enum/model-choice coupling, Pydantic schema and class identity. `world.rules.py` knowledge projection is complete in PR #325; retain option eligibility/order and packet composition unless a specific domain gains an independent behavior seam. Retain `world.decision.py` provider transport/fallback and `world.decision_composition.py` typed protocol; preserve ADR-0018/0049 and ADR-0057. No generic framework.
10. **Model module boundaries.** Defer until service ownership stabilizes and a dedicated registry/migration map proves a valuable boundary. Preserve current model labels/relations, historical migrations, reverse relations, admin/serializer imports and schema; model/migration changes serialize.
11. **Frontend and tooling.** Retain the frontend shell and current SimulationPage components absent a fresh local boundary. Any future slice owns a feature component/page and RTL behavior tests, not App playback or API behavior. Tooling remains cohesive.
12. **Test ownership follows source ownership.** Do not split large test files by size. Move behavior classes with their source seam, retain fixtures intentionally and prove meaningful assertions. Test-only work must not edit another source owner's file.
Parallelism: owner-isolated worktrees may proceed on disjoint exact hunks; integration to the shared branch remains sequential with refreshed review. The current Run lifecycle slice owns the top provider-work import area and the four helper definitions at `world/services.py:6764-6872`; Session 4's person-knowledge compatibility import is at the file tail around line 9556, and its helper bodies are in the new module. Session 2's meal-preparation helpers are also excluded. Coordinate each concrete `world/services.py` overlap rather than treating the filename alone as a conflict. Scenario/catalog edits sharing `world/scenario.py` serialize; model/ADR/migration updates serialize as one schema stream; RunRuntime/engine ownership must not fork. Separate frontend or tooling slices can be independent after exact file ownership checks. Refresh and review whenever an integrated commit changes an assigned slice's files or contracts.

## Cross-stage gates and rollback

For every source slice: capture behavior baseline from focused existing tests before moving; use a falsifiable behavioral test only for a real uncovered contract, not a change detector. Review imports/cycles and public interfaces; run focused suite, then required full backend/frontend gates for changed source, migration check when Django model import/registration is touched, lint/typecheck/build where applicable, and hosted checks. Compare serialized/API outputs and event sequence where affected. Obtain fresh exact-head review before handoff and integrate only through the repository's serialized PR process.

Stop and return to the manager/product owner if evidence requires an API/schema/domain behavior change, a new persisted contract, an ADR conflict, migration rewrite, a generic framework, a second scheduler/runtime owner, or a broad unrelated cleanup. Roll back only the active slice by reverting its isolated commit/PR; do not combine multiple refactors into a single all-repository move. Preserve compatibility exports until callers are intentionally migrated and an assigned removal slice proves no dependency remains.

## Candidate inventory (all current tracked code/test files at least 250 lines)

Line counts were measured on exact base `353674406c05616a59d072d11ce016cc87655b20` with generated/vendor/build/cache and historical migrations excluded as refactor candidates. The screen is 62 files, grouped by current path/behavior; a disposition is recorded for every row. The 73 migrations remain immutable and none is proposed for extraction. `candidate` means a bounded seam has evidence; `defer` means more exact-source/JIT evidence is needed; `retain` means current cohesion/ownership outweighs size.

### Backend production files

| File | Lines | Current disposition |
| --- | ---: | --- |
| `world/services.py` | 9789 | Highest-value target; stage only after call/lock/write/patch map. No specific new module selected; person-history helpers are done, notice/exposure deferred. |
| `world/codex.py` | 2779 | Retain/defer: 56 importers; enum/model-choice values, Pydantic schema and exact class identity are coupled. |
| `world/engine.py` | 1999 | Retain cohesive SimPy boundary stream and EngineRuntime adapter; pure helper only with separate behavior evidence. |
| `world/management/commands/profile_longitudinal_run.py` | 1946 | Retain one bounded profiler/command workflow with provider and Run provenance contracts. |
| `world/rules.py` | 1598 | Defer: knowledge projection moved in #325; option/packet composition remains ordered ADR-0049 behavior. |
| `world/models.py` | 1546 | Defer: 42 Django models, registry/relation/migration coupling; no model move selected. |
| `world/bootstrap.py` | 1321 | Retain seeded ordered pipeline; `simulate_bootstrap_day` owns 1117 lines. |
| `world/scenario.py` | 948 | Roster definitions/validator moved on the integration branch; retain seeded construction, bootstrap assembly and transaction-owning constructor. |
| `world/decision.py` | 792 | Retain provider request/fallback and attempt-recorder context as one contract boundary. |
| `world/communication.py` | 568 | Defer: no current independent low-coupling slice established. |
| `world/views.py` | 551 | Retain HTTP route/request/response owner; endpoint method sizes remain bounded. |
| `world/provider_attempt_history.py` | 507 | Retain cohesive ADR-0057 ledger, recorder/fence and aggregate reconciler; do not split the history protocol. |
| `world/provider_diagnostics.py` | 442 | Retain diagnostics boundary. |
| `world/management/commands/aggregate_housekeeping_cohorts.py` | 438 | Retain one bounded read-only aggregate command. |
| `world/decision_composition.py` | 415 | Retain exact-type typed catalog protocol and deterministic composition. |
| `world/history_views.py` | 378 | Retain HTTP history and privacy-safe response boundary. |
| `world/roster_validation.py` | 344 | Retain dedicated roster analysis/validation purpose; avoid circular scenario ownership. |
| `world/run_runtime_worker.py` | 268 | Retain worker/dispatcher lifecycle and durable command owner. |

### Frontend production files

| File | Lines | Current disposition |
| --- | ---: | --- |
| `frontend/src/pages/SimulationPage.tsx` | 562 | Retain current query/controller owner; HotelMap, PlaybackPersonStatePanel and person-history details already extracted. No new local presentation seam selected. |
| `frontend/src/App.tsx` | 505 | Retain persistent route shell and sole playback controller. |
| `frontend/src/app/simulationApi.ts` | 440 | Defer optional endpoint/validator split; preserve manual response guards and HTTP behavior. |

### Tooling production files

| File | Lines | Current disposition |
| --- | ---: | --- |
| `tools/worktree_environment.py` | 861 | Retain single identity-bound setup/cleanup lifecycle. |
| `tools/roadmap_dashboard.py` | 857 | Retain local read-only parse/snapshot/render/server lifecycle. |
| `tools/memory_eval/context_admission.py` | 532 | Retain one admission pipeline step. |
| `tools/memory_eval/runner.py` | 389 | Retain existing modular evaluation stage. |
| `tools/memory_eval/selectors.py` | 356 | Retain existing modular evaluation stage. |
| `tools/decision_loop_observability.py` | 329 | Retain finite read-only analysis. |
| `tools/memory_eval/run_manifest.py` | 326 | Retain existing modular evaluation stage. |
| `tools/restaurant_table_mix_sweep.py` | 321 | Retain finite sweep tool. |
| `tools/memory_eval/scoring.py` | 309 | Retain existing modular evaluation stage. |
| `tools/memory_eval/contracts.py` | 307 | Retain existing modular evaluation stage. |

### Test files

| File | Lines | Current disposition |
| --- | ---: | --- |
| `world/test_services.py` | 7424 | Split only with matching service slices; 149 tests/14 classes span persistence domains and RunRuntime reconciliation. |
| `world/test_api.py` | 3553 | Defer: 85 tests/4 classes; map endpoint groups and shared fixtures before a split. |
| `world/test_engine.py` | 3051 | Retain one reconstructed-SimPy boundary suite (87 tests/2 classes); align only to a justified engine seam. |
| `world/test_reception_service.py` | 2689 | Retain cohesive reception service coverage (56 tests/7 classes). |
| `world/test_rules.py` | 2046 | Defer: 95 tests/9 rule behavior classes; align to a domain-local rules extraction only. |
| `world/test_decision.py` | 1399 | Retain provider input/transport/fallback contract (57 tests/1 class). |
| `tools/test_memory_eval.py` | 1199 | Retain tests for the already modular memory-evaluation package absent a demonstrated setup/navigation cost. |
| `world/test_profile_longitudinal_run.py` | 1177 | Retain profiler CLI/projection contract (29 tests/1 class). |
| `world/test_bootstrap.py` | 1015 | Retain deterministic bootstrap, seed and replay boundary. |
| `world/test_notice_distribution.py` | 967 | Retain notice distribution behavior suite. |
| `world/test_staff_offers.py` | 894 | Retain one staff offer lifecycle. |
| `world/test_capacity_study_scenario.py` | 881 | Retain scenario API/bootstrap lane contract; no product scenario split implied. |
| `world/test_provider_attempt_history.py` | 824 | Retain ADR-0057 persistence/reconciliation tests (28 tests/2 classes). |
| `world/test_provider_diagnostics.py` | 690 | Retain one diagnostics contract suite. |
| `tools/test_worktree_environment.py` | 676 | Retain with exact owner-isolated environment lifecycle. |
| `world/test_staff_room_time_sharing.py` | 673 | Retain cohesive time-share behavior. |
| `world/test_decision_composition.py` | 587 | Retain typed composition and identity behavior. |
| `world/test_staff_room_coallocation.py` | 543 | Retain cohesive coallocation behavior. |
| `world/test_party_meal_plans.py` | 528 | Retain cohesive invitation/meal-plan behavior. |
| `world/test_room_inventory.py` | 498 | Retain scenario inventory and constructor patch-point behavior. |
| `tools/test_roadmap_dashboard.py` | 490 | Retain one dashboard lifecycle suite. |
| `world/test_run_runtime_commands.py` | 448 | Retain worker command/fencing/reconciliation contract. |
| `world/test_management_commands.py` | 442 | Defer split until matching command ownership change; two command groups alone do not justify a test-only move. |
| `world/test_openapi_contract.py` | 434 | Retain API schema contract suite. |
| `world/test_communication.py` | 425 | Retain related notice composition/generation behavior. |
| `world/test_manager_coverage_scenarios.py` | 419 | Defer: four classes cross manager, reception obstruction and API setup; map shared contract before splitting. |
| `world/test_bedroom_occupancy.py` | 407 | Retain related occupancy behavior. |
| `frontend/src/app/simulationApi.test.ts` | 349 | Retain endpoint/validator behavior tests with API boundary. |
| `world/test_staff_roster_coverage.py` | 363 | Retain focused typed roster contract; candidate extraction keeps these tests in place. |
| `world/test_person_history_api.py` | 328 | Retain one person-history endpoint/response contract. |
| `world/test_history_api.py` | 283 | Retain related event/history endpoint behavior. |

## Review checklist

- Does every proposed seam have responsibility/coupling evidence beyond line count?
- Are all public import paths, URL/CLI boundaries and patch targets identified?
- Are Django transaction/lock and migration ownership explicit?
- Are seed use, event order, persisted contracts and replay/runtime ownership preserved?
- Are frontend shell/playback/API guards kept at their current owner boundaries?
- Are cohesive files explicitly retained rather than split to meet arbitrary sizes?
- Are all 62 screened files accounted for and generated/vendor/history files excluded for the right reasons?
- Does each future stage have a bounded dependency, acceptance, validation and stop/rollback rule?
- Is this still a plan only, with no implied authorization to change source or runtime behavior?
