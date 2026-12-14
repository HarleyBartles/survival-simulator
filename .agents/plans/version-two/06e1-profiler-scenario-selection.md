# Stage 6e1 JIT: Select and validate scenarios in the longitudinal profiler

Status: implementation merged in PR #195 at `b44e85bd5e9da17cd70d70d4963bd1c8e8f35710`. This retained JIT records its tooling contract for Stage 6e; it does not authorize profiler execution or a capacity arm.

Current source audit: `main@a23a314e0e594ed2aac302a20530963cef574625`.
Parent study: [Stage 6e capacity and staffing balance](06e-capacity-staffing-balance-study.md), refreshed in this branch to the same current main.

## Goal

Let `profile_longitudinal_run` select an explicit supported scenario, verify that selection without creating a Run, and record which scenario and roster were actually persisted when a profile is intentionally started later. Unknown or population-incompatible scenarios must stop before run creation. Preserve the existing profiler default behavior for callers that omit `--scenario`.

## Current source contract (read-only audit)

- `Command.add_arguments` accepts `--scenario` and `--validate-only` in addition to person count, provider, seed, meal settings and limits. In profile mode, omission preserves `storm_hotel` as the default, but the command sends the selected scenario explicitly in the `/api/runs/` POST. It verifies both creation response and initial persisted run detail before any resolve/advance profiling.
- `--validate-only` requires an explicit scenario and total person count, performs a single GET of `/api/scenario-configuration/`, prints the resolved selection and returns before output-directory creation or any run POST, resolve, advance or pause. It does not inspect an existing Run.
- `world/views.py::scenario_configuration` is a read-only GET advertising exactly three current scenarios: `storm_hotel` (11 fixed staff; variable total within supported bounds), `management_coverage_control` (100 guests + 12 staff, total 112; manager 06:00-18:00, deputy 18:00-06:00), and `management_coverage_experimental` (100 guests + 12 staff, total 112; manager 08:00-20:00, deputy 20:00-08:00). It does not create a Run. Both coverage entries advertise staff-room options `[0, 6]` and support time-sharing, default disabled; these settings do not make an 80/20 roster available.
- `world/views.py::run_list` POST accepts `scenario`, defaults omission to `storm_hotel`, validates membership and `validate_scenario_population` before calling `create_run`, and returns the serialized created Run. Unknown scenarios return 400 before persistence. `run_detail` returns the persisted scenario and person projections.
- `validate_scenario_population` allows the ordinary `storm_hotel` total within supported bounds and requires exactly 112 total for both manager-coverage scenarios. The ordinary roster is 11 staff; each coverage roster is fixed at 12 staff. `storm_hotel` with 100 total means 89 guests + 11 staff, not 80/20.
- `world/models.py::Run.scenario` stores the scenario code. `world/services.py::serialize_run` emits the persisted `scenario` plus each person's role and staff schedule. A 100-person `storm_hotel` profile is therefore 89 guests + 11 staff, not 80 + 20.
- `world/test_profile_longitudinal_run.py` covers validation-only parsing and the single catalog GET, explicit scenario forwarding, default compatibility, unsupported/incompatible scenarios stopping before output/run creation, schedule validation, and fail-closed comparison against persisted scenario/role/schedule. Existing API coverage also verifies unknown-scenario rejection before persistence.

## Refreshed 06e dependencies and study gates

The 06e matrix is still three named packages: the proposed 80 guests/20 staff arm is unsupported; the two existing manager-coverage packages are 100 guests/12 staff/112 total. This JIT must not add a roster, scenario, or claim that 80/20 is supported. The ordinary 80-person scenario remains 69 guests/11 staff, not an 80/20 substitute. The merged profiler can select only scenarios already returned by the current scenario-configuration endpoint.

Stage 2 time-sharing and 02k sleep-duration implementation are present on this main. Contract v38 offers eligible staff selectable 6/7/8/9-hour sleep choices with frozen next-shift and scheduled-work-overlap context; a selected sleep may continue across shift start. This can affect actual staffing availability, but it does not change the profiler's static scenario, population, role-count, or schedule validation. `--validate-only` verifies only the advertised scenario configuration and does not validate sleep options, selected sleep, or actual availability. The Stage 6e study must measure any persisted sleep/shift overlap separately from roster validation and report it unavailable if run-owned saved decisions/activity intervals do not support a truthful calculation. This retained profiler-selection JIT does not add such validation or instrumentation. Stage 3's owner-scoped notice interpretations and typed `DecisionPacket` projection are included in current source and do not change this profiler contract. Dynamic row/JSON-payload measurements include that behavior; detailed SQL counts/timing require `--trace-sql`. Stage 1 remains active, so the study is blocked from setup/execution. Do not access its Run, API, database, project, provider, or evidence resources. The 80/20 scenario remains unsupported and blocked pending the user's exact 20-person role, schedule, and supervisor composition; PR #195 does not add a roster. Neither profiler capability nor validation-only output clears those gates.

## Bounded implementation scope

Files:

- Modify `world/management/commands/profile_longitudinal_run.py` only for scenario selection, validation-only mode, and persisted scenario evidence.
- Add `world/test_profile_longitudinal_run.py` for command boundary behavior.
- Do not change `world/views.py`, `world/scenario.py`, scenario rosters, API schema, Run model/migrations, simulation mechanics, provider behavior, or the 06e comparison matrix.

CLI contract:

- Add `--scenario CODE`. In ordinary profile mode, omission preserves the existing `storm_hotel` API default for compatibility. The 06e study commands must pass a scenario code explicitly.
- Add `--validate-only`. This mode requires explicit `--scenario` and `--person-count`, but does not require provider, seed, runtime caps or output directory. To make that invocation parse, change `Command.add_arguments` so run-only flags (`--provider`, `--seed`, `--max-simulation-seconds`, `--wall-seconds`, `--output-dir`, and provider choice limits) are optional at parse time. After the validation-only branch returns, `Command.handle` must require and validate every run-only value before profile mode proceeds. Keep `--person-count` required; only `storm_hotel` may use a profile-mode default for omitted scenario. Both validation-only and real profile modes first perform only `GET /api/scenario-configuration/`, verify the selected code and population against the current advertised package plus `validate_scenario_population`, and compute a compact resolved selection (scenario code/label, total people, guests, staff and schedule) before creating an output directory or Run. In validation-only mode, print that selection and return before any `POST /api/runs/`, resolve, advance or pause call. This read-only endpoint does not inspect existing run state.
- For a real profile, preserve current run-only argument validation, include the exact scenario code in the run-creation POST, and retain API validation as authoritative. After creation, compare the POST response and initial persisted `GET /api/runs/<id>/` result against the selected scenario; assert scenario code, actual role counts and advertised staff schedule. If persisted configuration disagrees, stop before resolve/advance, report the created run ID as unprofiled, and do not silently substitute or clean it.
- Put the verified persisted scenario in profile metadata, along with aggregate actual guests/staff and staff schedule counts from the run-detail response. Keep the user input, advertised config and persisted observation distinguishable. Do not include person names or claim that settings not reported by the API were independently verified.

No new API endpoint is needed. If current `scenario_configuration` fields are insufficient to validate a new future scenario, do not infer its support; request a separate API/configuration JIT.

## Falsifiable acceptance tests

1. **Explicit selection reaches persisted evidence:** with a mocked command client, invoke a profile for `management_coverage_experimental`; assert the run-creation POST carries that exact code, then the serialized profile metadata uses the matching scenario returned by created-run/detail responses and the actual role/schedule aggregates. Mutate the command to omit the scenario from POST and show the test fails at the exact payload assertion; restore and pass.
2. **Existing default remains compatible:** invoke profile mode without `--scenario`; assert the POST still sends `storm_hotel` explicitly and metadata confirms the persisted code. This prevents dependence on a mutable API default.
3. **No-run verification is truly non-mutating:** parse and invoke `--validate-only --scenario management_coverage_control --person-count 112` with no provider, seed, runtime caps or output directory, and with only the scenario-configuration GET available. Assert the printed summary reflects 100 guests/12 staff and the control schedule; assert there is no run-create POST, output-directory creation, or run ID. Mutation-prove by temporarily letting validation fall through to the profile path and confirm the no-POST assertion fails.
4. **Unsupported and incompatible input stops before creation:** unknown scenario (including a hypothetical `staff_80_guest_20`) and a manager-coverage scenario with total 100 fail with a clear validation error before output-directory creation and any run POST in either mode. The ordinary scenario with total 100 resolves to 89 guests/11 staff; never label it 80/20. Keep existing run-API unknown-scenario 400/no-persist coverage.
5. **Persisted mismatch fails closed:** when the created-run detail reports a scenario or roster that differs from the requested/advertised selection, the command stops before resolve/advance and reports the owned run ID as unprofiled; it does not profile a different package or auto-delete the run.

Tests must assert the behavior boundary, not only helper return values. Use mocks for command-level API sequencing; no live Run or profile is needed for these tests. If existing API tests are changed, prove the negative case observes no new Run row.

## Validation and resource boundary

This retained JIT records the tool behavior and acceptance contract; it does not authorize using the profiler to create a Run or executing a capacity arm. PR #195 merged the source implementation and focused command tests. Future implementation changes require a separate reviewed source change; the full 06e study remains gated as described above.
