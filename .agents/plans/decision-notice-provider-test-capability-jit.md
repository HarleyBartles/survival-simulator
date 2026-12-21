# Decision, notice and provider test capability JIT

Status: exact-base implementation/test JIT for `main@34a9dd7282e5a32aabe26caffafafbc172b18ed0`. Scope is the assigned decision/provider/notice test families and the related capacity-evidence and privacy plan consolidation. No live operational Run, study arm, or real provider/model request is authorized; isolated Django test fixtures may create and advance disposable test Runs.

## Source-grounded findings and proposed test changes

- Decision input signals: `world/test_decision_input_signals.py::test_no_current_requests_or_applied_latest_boundary_has_no_signal` creates no current decision rows in either half. Its empty signal result therefore does not prove a boundary-status gate. Source `_decision_input_signals` filters current rows by `DecisionRequest.Status.APPLIED`, and exact packet fingerprints against earlier applied rows; it does not inspect `Boundary.status`. Rename the misleading test to state only the verified empty-current-row behavior. Preserve the separate current-applied-row exclusion test. Do not add or imply a new latest-boundary status rule without a product decision.
- Notice candidate isolation: `world/test_notice_exposure_candidates.py::test_candidate_only_arrival_does_not_wake_an_unrelated_guest` injects `recipient_codes=[]` and asserts only the arriving guest's candidate/no DecisionRequest. Keep the second guest outside reception and assert it has no arrival-based NoticeExposureCandidate or notice-observation Evidence, and receives no notice-read option if an ordinary boundary DecisionRequest is created for unrelated reasons. This is a focused negative proving that an arrival owner's candidate does not fan out to unrelated guests. Keep physical co-presence candidates and their valid observation behavior in `world/test_notice_distribution.py` separate.
- Provider readiness test claim: `world/providers/tests/test_provider_selection.py::ProviderReadinessApiTests.test_provider_readiness_is_separate_from_database_health_and_has_no_secrets` checks only for literal substrings absent from a safe stub. Its old name overclaimed both no-secrets behavior and separation from database health; its body asserts only System One status, fallback readiness and probe invocation. Rename it to `test_provider_catalog_reports_local_readiness`, which matches that behavior. A separate sentinel probe demonstrated that `world/providers/views.py::decision_provider_catalog` currently copies every key from its readiness function argument into the public response; the production readiness builder currently returns a fixed allowlisted shape, so no present credential leak was demonstrated. Record the permissive projection as a source-backed follow-up for manager triage. Do not change provider view behavior, OpenAPI or the readiness function in this test-and-plan batch. Preserve separate fallback, availability and provider-attempt tests.

## Capability and artifact disposition

### Capability-based plan map and custody

Keep the existing artifacts in their owning capability and use this plan as the test-contract crosswalk. This assignment is not a retirement slice; do not remove any plan or claim its future/uncertain scope is implemented.

| Capability | Canonical plan(s) | Current disposition and boundary |
| --- | --- | --- |
| Capacity study design and evidence | [Roster-first study](06e-roster-first-capacity-study-jit.md); [evidence infrastructure](06e-profiler-evidence-interface-jit.md); [meal aggregate](06e-meal-service-aggregate-jit.md); [configuration prerequisites](06e-capacity-study-prerequisites-implementation-jit.md); [reception setting](06e-reception-service-capacity-setting-jit.md) | Keep roster-first study policy separate from evidence-envelope/profiler and meal aggregate capabilities. The profiler-only configuration and reception setting are implementation mechanics, not staffing evidence. Preserve current 60/80 guest points, role/schedule treatment, stated budget basis and uncertainty, and no-study-Run rule. Do not infer evidence from implemented configuration or test fixtures. Refresh historical plans before implementation or execution. |
| Notice uptake study | [03h descriptive study](03h-stage3-notice-uptake-descriptive-study-jit.md) | Separate plan-only descriptive study; it does not authorize execution. Preserve its specific scenario, denominator/censoring and provider-attempt gates. No live Run or provider/model work in this test-capability slice. |
| Notice interpretation privacy | [07e3 interpretation projection](07e3-stage7-notice-interpretation-safe-projections.md) | Separate unimplemented API projection scope for reader interpretation. Preserve the distinction between a physical read, interpreted text and durable belief; keep prompt/reader context/provider details out of broad projections. |
| Notice generation privacy | [07e4 generation projection](07e4-stage7-notice-generation-safe-projections.md) | Separate unimplemented API projection scope for published notice generation diagnostics. Preserve public notice text/source links while excluding prompts/raw responses/attempt diagnostics. Keep it sequenced with 07e3 without merging acceptance into one broad scrubber. |
| Per-Run provider permissions | [07e2 permissions proposal](07e2-per-run-provider-permissions.md) | Unresolved product/security design candidate. Do not settle whether or how each provider task is permissioned, or change Run/API behavior. Readiness is not permission. |
| Scenario authoring | [Scenario definition and authoring](scenario-definition-and-authoring-jit.md) | Owns versioned scenario definitions and resolved Run manifests. Keep separate from study execution, capacity evidence and provider permission behavior. |

The current main [roadmap](../roadmaps/version-two/roadmap.md) already points Stage 3 to 03h, Stage 6 to the roster-first capacity plan, and Stage 7 to 07e3/07e4 and the 07e2 design candidate. Do not add duplicate roadmap status or a second plan index. Existing plan files retain their full scope under Completed Artifact Custody.

### Scoped test inventory and retained responsibility

Audit the exact-base files and retain these independent contracts. This is a change map, not a claim that each module needs edits:

| Test file | Retained coverage responsibility |
| --- | --- |
| `world/test_decision.py` | Frozen packet/typed-choice validation; provider admission, bounded retry/fallback, ambiguous delivery stop, same packet on fallback, and no-call cases. |
| `world/test_decision_composition.py` | Domain catalog eligibility, owner evidence/pressure, compatibility composition and exactly-once action dispatch. |
| `world/test_decision_input_signals.py` | Exact same-owner/time packet comparison, applied-versus-pending exclusion and owner privacy; rename the empty-boundary case without assigning it a boundary-status meaning. |
| `world/test_provider_attempt_history.py` | Write-ahead invocation/submission accounting, fencing, terminal ambiguity, retry linkage, reconciliation and legacy-unversioned behavior. Keep distinct from provider selection and UI projection tests. |
| `world/test_provider_diagnostics.py` | Bounded allowlisted diagnostic file behavior, logging isolation, rotation and offline inspection. |
| `world/providers/tests/test_provider_selection.py` | Run-selected provider immutability, owner-only attempt projection, and local catalog readiness status/fallback reporting. The old test name overclaimed no-secrets and database-health behavior; the rename removes both claims because the body did not test either contract. Arbitrary readiness-field projection remains a separate triage finding, not covered as a passing privacy contract here. |
| `world/test_notice_distribution.py` | Manager choice, public post and private text persistence, physical candidate and observation separation, recipient ownership, rollback/idempotency and real advance behavior. |
| `world/test_notice_exposure_candidates.py` | Arrival-based candidate source/ordering/replay validation, no notice read/wakeup, and second-guest isolation from candidate/Evidence effects. |
| `world/runs/tests/test_run_notice_api.py` | End-to-end read, packet projection, interpretation success/failure/ambiguity, replay/restart reuse, knowledge ownership and ordinary-hotel behavior. |
| `world/notices/*.py` | Production modules audited alongside the tests: distribution, exposure, work detection, read choices, interpretation and generation. No test removal is proposed here. |

No existing module or independent privacy/ambiguity/fallback/ownership/idempotency contract is removed by this JIT. The only assertion reduction is removing the redundant second empty-boundary status mutation/assertion after renaming that test; it is not coverage of a real status gate. The newly explicit second-guest assertions replace no existing assertion and own the arrival isolation claim. The provider readiness test is renamed to match the behavior it actually proves. Its sentinel probe was red against the current passthrough view and is explicitly not retained as a passing test until a separate production/API contract change is reviewed. A final test map must list actual changed and retained cases and confirm these dispositions against the implemented diff.

Consolidate plan links/index and current dispositions by capability, without merging distinct acceptance scopes or retiring incomplete artifacts:

- Capacity mechanics/evidence remain distinct from the roster-first Stage 6 study; preserve budget basis/uncertainty and the no-study-Run gate.
- 03h remains the separate descriptive notice-uptake study and does not authorize execution.
- 07e3 interpretation projection and 07e4 generation projection remain distinct privacy contracts.
- 07e2 per-Run provider permissions remains an unresolved product/security decision; do not decide or implement it.
- Scenario definition/authoring stays in its existing capability plan and must not absorb study execution or provider evidence scope.
- Keep mixed/future plans under Completed Artifact Custody until their full scope is delivered or explicitly abandoned and promotion is present on main.

## Validation and handoff

Obtain fresh independent exact-plan review before source/test edits. For each changed or replaced behavior claim, demonstrate it fails for its intended reason by temporarily breaking the covered behavior, then restore. Run the focused decision, provider, notice and run-notice API suites plus relevant tools/static/docs checks. Obtain fresh independent final-diff review. Deliver the complete test disposition map, all retained suites and reasons, every removed assertion and replacement owner, exact base/commit chain/head, validation, clean owner resources and unresolved decisions for the manager's rolling integration. Do not create a separate PR or edit the manager-owned decomposition plan/map.
