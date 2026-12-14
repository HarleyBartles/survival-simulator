# Stage 6e1 JIT: Select and validate scenarios in the longitudinal profiler

Status: implementation JIT. This defines the profiler tooling capability for Stage 6e; it does not authorize profiler execution or a capacity arm.

Base: `main@40f54eb301c9b6b5df93786c5a7045fef8647fad`.
Parent study: [Stage 6e capacity and staffing balance](06e-capacity-staffing-balance-study.md), refreshed in this branch to this exact base.

## Goal

Let `profile_longitudinal_run` select an explicit supported scenario, verify that selection without creating a Run, and record which scenario and roster were actually persisted when a profile is intentionally started later. Unknown or population-incompatible scenarios must stop before run creation. Preserve the existing profiler default behavior for callers that omit `--scenario`.

## Current source contract (read-only audit)

- `world/management/commands/profile_longitudinal_run.py::Command.add_arguments` accepts person count, provider, seed, meal settings and limits, but no scenario. `Command.handle` POSTs `/api/runs/` without `scenario`, so the API silently selects its default `storm_hotel`; the summary later reads `run.scenario` from the ORM.
- `world/views.py::scenario_configuration` is a read-only GET listing supported scenario codes and their configured staff/guest totals, schedules and fixed-person-count constraints. It does not create a Run.
- `world/views.py::run_list` POST accepts `scenario`, defaults omission to `storm_hotel`, validates membership and `validate_scenario_population` before calling `create_run`, and returns the serialized created Run. Unknown scenarios return 400 before persistence. `run_detail` returns the persisted scenario and person projections.
- `world/scenario.py::validate_scenario_population` allows the ordinary `storm_hotel` total within supported bounds but requires exactly 112 total for both manager-coverage scenarios. Their staff rosters are fixed at 12; ordinary `storm_hotel` has 11 fixed staff.
- `world/models.py::Run.scenario` stores the scenario code. `world/services.py::serialize_run` emits the persisted `scenario` plus each person's role and staff schedule. A 100-person `storm_hotel` profile is therefore 89 guests + 11 staff, not 80 + 20.
- No profiler-specific test module currently exists. Existing API coverage in `world/test_api.py` proves unknown scenario rejection before persistence.

## Refreshed 06e dependencies and study gates

The 06e matrix is still three named packages: the proposed 80 guests/20 staff arm is unsupported; the two existing manager-coverage packages are 100 guests/12 staff/112 total. This JIT must not add a roster, scenario, or claim that 80/20 is supported. The ordinary 80-person scenario remains 69 guests/11 staff, not an 80/20 substitute. The separate tool change can select only scenarios already returned by the current scenario-configuration endpoint.

Stage 2 time-sharing implementation is present on this main. The Stage 2 staff-chosen sleep-duration JIT [02k](02k-staff-sleep-across-shift-start.md) was added by PR #193, but it is plan-only; no sleep-choice source behavior changed on this base. This profiler-selection tooling must not imply that the proposed shift-aware duration options are implemented. Stage 3's PR #194 adds owner-scoped notice interpretations through existing `Evidence` and the typed `DecisionPacket`; it does not change scenario configuration or the profiler CLI contract. The dynamic row/JSON-payload profiler measurements include this current-source behavior. Stage 1's PR #192 adds the plan-only 07a3e cook-start characterization; PR #196 updated that plan and added service tests, without changing scenario selection or the profiler CLI. PR #191 updated the dashboard/roadmap and PR #198 closed its dashboard work slice; neither changes simulation behavior, scenario configuration or the profiler CLI. PR #197 added the plan-only Stage 7 historical-person JIT; it does not affect the Stage 6 scenario or profiler interfaces. PR #189 merged this JIT but no profiler code. At this plan base, current main still lacks the scenario-selection implementation; require the implementation to be present and independently verified on current main before treating the profiler gate as cleared. The Stage 6e measurement study remains blocked: Stage 1 Run2 is still an incomplete, preserved dinner-study arm at sim73854/rev1199, and Stage 1 remains active. Do not access its Run, API, database, project, provider, or evidence resources, and do not run any capacity arm from this JIT. Even after this profiler capability is merged, 06e still requires Stage 1 closure and a separately supported/reviewed 80/20 scenario before the full matrix can run.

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

This JIT defines the tool behavior and acceptance contract only; it does not authorize using the profiler to create a Run or executing a capacity arm. The source implementation is carried separately from the plan PR, and its focused command tests must not invoke the profiler or create live Runs. The full 06e study remains gated as described above.
