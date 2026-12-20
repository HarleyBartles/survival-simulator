# JIT: Extract pure staff schedule policy from the engine

## Status and authority

- Status: proposed implementation JIT. This plan authorizes only the bounded extraction below after fresh exact-plan review; it authorizes no schedule behavior change.
- Audit base: manager integration branch `310c47a7ce578a37994dec03e7fe24bff3ee5549`.
- Audit date: 2026-12-19.
- Scope is limited to the three pure helpers named below, their existing compatibility names in `world.engine`, and behavior tests directly needed to prove the preserved contract.

## Purpose and selected boundary

Move `_break_window`, `_staff_schedule_transitions`, and `_staff_is_on_shift` from `world/engine.py` to a new internal module, `world/engine_staff_schedule_policy.py`. Keep the existing private names imported into `world.engine` so all engine call sites and any existing external lookup continue to resolve. The new module may depend on typed schedule definitions and duty resolution from `world.codex`, plus `SECONDS_PER_DAY` from `world.scenario_contract`; it must not import `world.engine`, SimPy, Django, persistence, or RunRuntime.

The helpers form one policy cluster: resolving configured/default break windows, deriving the next typed schedule transition tuples, and asking the typed schedule whether a staff member is on shift. They are deterministic projections of inputs. They do not enqueue events, select engine boundaries, sort phases, wake actors, change tasks, or mutate simulation state.

## Current source, dependencies, and callers

At the exact audit base, `world/engine.py` defines the three helpers near lines 140-182. Their direct contract dependencies are `StaffScheduleName`, `StaffScheduleEventName`, `StaffDutyStateName`, `STAFF_SCHEDULE_DEFINITIONS`, `STAFF_SHIFT_DEFINITIONS`, `staff_duty_context`, and `SECONDS_PER_DAY`.

- `_break_window(schedule_code, schedule, staff_break_windows=None)` returns the schedule's configured break pair, or a run-provided override looked up by enum or string key. Overrides may be dictionaries or objects with `start_seconds` and `end_seconds`. Preserve lookup precedence, fallback, access behavior, and exceptions.
- `_staff_schedule_transitions(people, now, staff_break_windows=None, include_current=False)` filters to staff with a schedule code, derives four daily transition candidates from the typed shift and break windows, rolls due times by `SECONDS_PER_DAY`, and returns `(due_at, person_id, event_name_value, schedule_code)` tuples. Preserve input traversal and tuple order, including duplicate same-time transition candidates; caller owns sorting.
- `_staff_is_on_shift(person, simulation_time, staff_break_windows=None)` returns false for nonstaff/missing schedule, otherwise uses `staff_duty_context` and treats both `ON_SHIFT` and `BREAK_AVAILABLE` as on-shift. Preserve this distinction from work-fit and break-aware eligibility elsewhere.

Existing callers stay in `world.engine`:

- `_meal_window_close_at` calls `_break_window` for staff meal closure. Keep this consumer untouched.
- `_engine_boundary_stream` calls `_staff_schedule_transitions` while choosing the next boundary and while handling due transitions. Keep both calls and their event loops untouched.
- `_engine_boundary_stream` calls `_staff_is_on_shift` to select on-shift eligible workers and their on-shift direct supervisors for task-publication `actor_ids`. Keep eligibility selection and actor construction in the caller.

The engine owns `transition_phase` ordering (shift end/break close before shift start/break open), event payloads, event emission and next-boundary selection. `EngineRuntime`, `RunRuntime`, SQL, replay and durable event ownership are outside this extraction. `world.codex` and `world.scenario_contract` have no import back into `world.engine`; the dependency direction is one-way.

## Existing behavior evidence and real test gap

`world/test_engine.py::ReconstructedSimPyTests` already exercises schedule behavior through `advance_to_next_boundary`:

- `test_exclusive_observation_end_defers_staff_transition_until_continuation` covers a run-specific break override and exact observation-end continuation.
- `test_task_publication_wakes_on_shift_workers_and_off_shift_volunteers` covers task availability at simultaneous shift end/start, transition-before-availability event ordering, and actor IDs for an off-shift volunteer and a newly on-shift cook.
- `test_same_time_break_transitions_are_stable_and_do_not_wake_people` covers stable same-time break event ordering.
- `test_overnight_break_transitions_cross_midnight_once` covers overnight break transition timing.
- `test_start_at_shift_boundary_does_not_replay_transition_and_idle_guest_has_no_staff_deadline` covers `include_current`/start-boundary behavior.
- `test_staff_break_closing_precedes_a_simultaneous_seat_release` and staff meal behavior tests cover the other `_break_window` consumer.

The test fixture `staff_schedule_snapshot` is intentionally a small public-behavior projection. No test or production caller outside `world.engine` directly imports or patches these three private helper names. No test currently gives an eligible employee a direct supervisor and proves that an off-shift supervisor is excluded from the published task actors. Add one boundary behavior case to `test_task_publication_wakes_on_shift_workers_and_off_shift_volunteers` (or a narrowly named sibling): at the exact shift handoff, an overnight eligible cook becomes available while its direct day-manager supervisor goes off shift; the event includes the cook and excludes that manager. This asserts the externally consumed actor list and specifically exercises `_staff_is_on_shift`'s supervisor filter, rather than asserting the helper's implementation shape.

## Bounded implementation acceptance

1. Move the three helper bodies without semantic edits into `world/engine_staff_schedule_policy.py`; import their original private names into `world.engine`.
2. Preserve enum/string break-override lookup, dictionary/object override support, default break values, typed schedule lookup and exceptions, transition tuple values/traversal and exact due-time rollover for `include_current`, and the distinction that `BREAK_AVAILABLE` counts as on-shift for this predicate.
3. Do not change `_meal_window_close_at`, either transition call site, next-boundary selection, event phase/order/payload, direct-supervisor filtering, task availability, actor IDs, SimPy lifecycle, `EngineRuntime`, `RunRuntime`, persistence, API, or replay behavior.
4. Add only the justified task-publication actor behavior case described above, preserving the existing test's volunteer and event-order assertions. Do not add direct helper-shape/change-detector tests.
5. Before extraction, run the relevant existing/new behavior tests and prove the supervisor assertion fails under a relevant mutation (for example, force the supervisor on-shift filter to accept an off-shift supervisor); restore the correct predicate and rerun green. Also mutate one existing transition behavior the existing suite detects, restore it, and rerun the focused suite.
6. Run focused engine schedule tests, then the required full Django suite with `--parallel 4`; apply standard database migration validation only if an import/registration change makes it relevant (none is expected here).
7. Obtain a fresh exact-head read-only source review before handoff. Commit only this plan/test/source slice on the owner branch; send exact base/commit, focused and full test results, mutation/restoration evidence, review status, and cleanup receipt for sequential integration.

## Compatibility, ADRs, and invariants

This is a behavior-preserving structural move. Preserve ADR-0025's typed shift/break windows and transition evidence, ADR-0030's separation between on-shift duty, task eligibility, direct reporting and voluntary off-shift help, ADR-0053's single fenced per-Run SimPy runtime and SQL reconstruction, and ADR-0056's meal-window duty meaning. Preserve simulation invariant 7's complete, stable and causal same-time event ordering and invariant 9's replay from recorded inputs/outcomes. No ADR, feature-map disposition, API, model, schema, or roadmap behavior claim changes.

## Explicit exclusions and reopen conditions

- Do not move `_engine_boundary_stream`, `_meal_window_close_at`, `EngineRuntime`, event sorting/emission, or any service/RunRuntime code.
- Do not change schedule, break, task eligibility, volunteer, supervisor, or meal-duty policy.
- Do not add a scheduler/runtime, persist SimPy state, rewrite migration history, or broaden the slice into a general engine decomposition.
- Refresh the plan and exact review if the selected helper bodies/call sites change, if another owner changes the same engine spans, or if the safe dependency direction is not one-way.
