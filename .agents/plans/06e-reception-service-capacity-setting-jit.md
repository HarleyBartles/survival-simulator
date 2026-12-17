# Stage 6 Reception service-capacity setting JIT

Status: ACTIVE implementation JIT refreshed to exact current `main@e050392930ac574252f9025b7113f84cf6a7abb1`. PRs #308 and #309 clarify BAU/resource and Stage 7 planning policy; PR #310 adds a separate future meal-service aggregate JIT and updates the Stage 6 roadmap. The changes are planning/operations documentation only and do not alter the Reception API, model, or service seams audited below. This refresh preserves the assignment scope. The active Session 1 goal authorizes only this bounded Run-owned Reception service-capacity setting and its mechanics/API/UI/ADR implementation. PR #307 supplies the independent guest-count and typed-roster creation contract; consume it without editing its owned behavior. No capacity-study arms, calibration claims, or study execution are included. Obtain fresh independent exact-plan review before source changes. Any later capacity study needs its own reviewed goal and execution JIT; ordinary owner-isolated tests and scoped local/provider work are BAU and do not need manager authorization solely for that reason.

This is the narrow Receptionist-capacity prerequisite for the [Stage 6 capacity-study implementation plan](06e-capacity-study-prerequisites-implementation-jit.md), which covers the initial Cook pilot. Keep that parent plan and the study design; do not duplicate their guest-count, typed-roster, profiler, or whole-study scope here. The separate [guest-count and typed-roster contract](06e-capacity-study-prerequisites-implementation-jit.md) is merged in PR #307 at this base. Consume its actual interface without editing its owned behavior, files, or worktree.

## Question and approved direction

The Receptionist study compares one versus two on-duty Receptionists on each of two 12-hour shifts. The treatment needs a matching one-versus-two maximum of concurrent reception services. A worker count without independently varied and persisted service slots would confound the comparison.

The assigned direction is a named, persisted, run-owned `reception_service_capacity` Sandbox setting, default `1`, editable only while the Run is `READY`, and immutable after start. The Stage 6 treatment values are `1` and `2`. Preserve ordinary scenarios by retaining effective default `1`; do not infer service slots from roster size or silently rewrite old Runs. This is a bounded study setting, not a generalized staffing policy, calibration result, or approval for values above two.

The setting means the maximum number of requests simultaneously in `IN_SERVICE`; it does not create demand, staff, tasks, or service acceptance. Every service start still requires an actual request, an eligible Receptionist, existing task/shift/break/access rules, and an available slot. A treatment with two Receptionists on each shift has four rostered Receptionists total under the current two-shift continuous-coverage pattern, while its per-Run service capacity is two. Breaks or other unavailability may make realized concurrency lower than the configured maximum.

## Exact-base source audit

| Concern | Current `e0503929` evidence | Planning consequence |
| --- | --- | --- |
| Persisted setting | `world/models.py` defines `Run.reception_service_capacity` as `PositiveSmallIntegerField(default=1)` with a database lower-bound constraint; migration `0037_reception_service_lifecycle.py` added it. | Reuse the field. No new column or migration is expected unless refreshed implementation audit finds a mismatch. Add a finite upper bound at the validated Run input boundary for this study; do not treat the database's current lower bound as sufficient validation. |
| Creation/default | `world/scenario.py:create_storm_hotel_run` and `world/services.py:create_run` do not yet accept capacity, so Run creation inherits model default `1`. `GET /api/scenario-configuration/` does not advertise capacity and `POST /api/runs/` does not parse a capacity override. PR #307 adds `capacity_study` with explicit guest count and typed roster, but does not change Reception capacity behavior. | Consume the merged `capacity_study` create contract. Preserve omission as `1`; accept supported `1`/`2` capacity through the Run create path without changing existing scenario defaults. |
| Update lifecycle | `world/views.py::run_sandbox_settings` currently accepts cleaning duration, locks the Run row, and permits edits only in `READY`. | Extend this named settings boundary compatibly. Support a capacity-only partial update and preserve existing cleaning-only requests; validate all supplied fields before saving under the same row lock. Reject unsupported types/ranges and edits after start without partial mutation. |
| Readback | `world/services.py::serialize_run` already returns `reception_service.capacity` alongside service duration and queue/service counts; create/detail use this serializer. The run-list summary does not currently expose it. | Treat create and detail as the authoritative verification surface. Do not add list payload or unrelated response expansion unless the refreshed study runner demonstrates a real need. |
| Mechanics | `world/services.py` uses `Run.reception_service_capacity` for busy observation and the service-start ceiling. Actual concurrency is still forced to one: `_ensure_front_reception_service_task` returns when any request is in service and exposes only the oldest queued request; offer and accept paths also reject Reception work if any request is already in service. A valid second start also requires FIFO queue-front, an available slot, a distinct free worker, and existing role, duty, location, task and deadline checks. | Expose up to the remaining configured slots as FIFO demand-backed tasks; remove only the global one-active-service prohibitions. Keep the capacity ceiling and all per-request, per-worker eligibility, queue, causal and exact-time validation. Verify real simultaneous behavior. |
| Contracts/UI | `docs/api/openapi.yaml` describes `SimulationRun.reception_service` permissively with `additionalProperties`; frontend types/validation/read-only display include nested `capacity`, but setup and READY editing only expose cleaning duration. | Make the effective value typed in OpenAPI/client contracts, expose default and supported values in scenario configuration, provide a setup choice and READY editor, and ensure create/update JSON readback matches the persisted Run. Freeze UI editing once the Run leaves READY. |
| Current coverage | `world/test_reception_service.py` asserts default capacity `1`; no explicit cap-two configuration/concurrency behavior test was found in the audited tree. | Add behavior tests that distinguish one from two simultaneous service slots, as well as persistence, API lifecycle and invalid-value outcomes. Do not add shape-only tests. |

## Architecture and compatibility

- [ADR-0051](../../docs/decisions/0051-first-class-sandbox-settings.md) supplies the accepted setting lifecycle: named meaning, default, effective value persisted at Run creation, READY-time setup edits and freeze after start. Define unit, supported values and default rationale in the setting's canonical source and API contract.
- [ADR-0003](../../docs/decisions/0003-record-runs-for-replay-and-intervention.md) requires scenario configuration and consequential inputs to remain replayable. The effective capacity must be returned from persisted Run state, not recomputed from a mutable default or roster.
- [ADR-0025](../../docs/decisions/0025-recurring-staff-shift-schedules.md) defines the current 06:00-18:00 / 18:00-06:00 shifts and person-specific breaks. Compare against the number assigned to each shift; total roster count is not the capacity value.
- [ADR-0030](../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md) keeps role work demand-backed and voluntary within its eligibility rules. Capacity does not cause work from a title or let one Receptionist perform two concurrent services.
- [ADR-0037](../../docs/decisions/0037-capacity-limited-reception-service.md) remains Proposed but now defines multiple staffed service slots, at most one active request per slot, a Run-wide capacity ceiling, FIFO queueing, and existing privacy/eligibility/lifecycle rules. Reconcile it against implementation rather than duplicating its decision. Keep it Proposed until all listed behavior and review conditions pass; then update this same ADR and its index to Accepted. If any required condition remains uncovered, retain Proposed and do not represent the study setting as fully ready.
- [ADR-0043](../../docs/decisions/0043-per-run-schedules-and-observation-windows.md) keeps the assigned schedules run-owned and stable. This slice must not optimize shifts or alter the separate roster contract.

No unresolved product choice blocks this plan: default `1`, READY-only edits, freeze-on-start and treatment values `1`/`2` are manager-approved. Keep general capacities above `2`, capacity calibration, automatic roster-to-capacity coupling, schedule optimization, generic service abstractions, and study execution out of scope. If refreshed source reveals that the existing field cannot safely represent simultaneous staffed slots, stop and request a narrowly scoped decision rather than changing its meaning silently.

## Minimal implementation boundary

The active implementation goal, after this exact-main audit and exact-plan review, covers:

1. Add one canonical typed setting definition for Reception concurrent service slots, with default `1`, supported Stage 6 values `1` and `2`, integer validation (reject booleans and numeric strings), and rationale that `1` preserves current ordinary-run behavior while `2` only enables the planned paired treatment. Do not represent unsupported values as an arbitrary settings bag.
2. Add the default and supported choices to read-only scenario configuration. Accept an optional value on the Stage 6 study creation path; omitted values remain `1`, explicit values persist on the existing Run field, and all create/detail responses return the actual persisted nested value. If a generic creation route is used, preserve default behavior for every existing scenario.
3. Extend the existing Sandbox settings update contract as a partial update so capacity may be changed without resubmitting cleaning duration. Preserve old cleaning-only clients. Validate the complete request before writing; use the existing row lock and READY check; return the persisted value; reject invalid input or post-start updates without changing any setting. UI choices must use server-advertised values and disable/hide editing after start.
4. Replace the permissive reception-capacity OpenAPI shape with a typed contract and validate actual non-default create and update response examples through the repository's executable contract tests. Update the typed frontend response/config/request contracts where they own those paths.
5. Reconcile Proposed ADR-0037 with the implemented multiple-slot semantics, preserve its unrelated decision boundaries, and update the ADR index. Mark it Accepted only when its review conditions pass.

No guest-count, typed-roster, supervisor-graph, population-limit, provider policy, profiler, study metrics, housekeeping cohort, or capacity-study execution changes belong in this slice. PR #307 has merged; consume its contract without editing its owned scope. Refresh the JIT if a later main change alters the shared Run/API seams.

## Falsifiable acceptance for that implementation

### Run setting and contract

- Create a Run with omitted capacity and assert the persisted and actual create/detail JSON values are `1`; create explicit `1` and `2` study Runs and assert exact persisted values. Change a source default after creation in a focused fixture and verify existing Runs still serialize their stored values.
- Assert scenario configuration advertises default `1` and exactly the supported study choices `[1, 2]`; do not require ordinary scenarios to opt in.
- While READY, update only capacity and verify cleaning duration remains unchanged; separately keep existing cleaning-only update behavior. Test combined update if supported. After start, assert the request is rejected and both stored values remain unchanged. Include not-found behavior if this route's existing API contract requires it.
- Reject `0`, `3`, negative values, booleans, strings, floats, null, and malformed bodies with a client error and no partial Run/settings mutation. Do not accept coercion that silently changes the requested treatment.
- Validate actual create and update JSON, including capacity `2`, against the typed OpenAPI 3.1 response/request schemas; a fixture that only checks defaults or an empty response is insufficient.

### Concurrent behavior and eligibility

- Construct the same real queued demand, two available slots, and two distinct eligible on-shift Receptionists. With capacity `1`, assert exactly one request can enter `IN_SERVICE` and the next remains queued. With capacity `2`, assert two distinct requests can be simultaneously `IN_SERVICE`, and a third remains queued. Show each request is served by one worker and no worker overlaps its own service.
- Assert the capacity-two behavior fails if the slot-limit guard is mutated back to a hard-coded one, and that the capacity-one test fails if the limit is bypassed. Restore the implementation before running the suite.
- Assert FIFO ordering for newly available slots, queue capacity remains a separate limit, and capacity alone creates neither requests nor service tasks. With only one eligible/on-duty worker, capacity `2` must not start two services; off-shift, on-break, unavailable, or role-ineligible staff cannot fill a slot.
- Preserve exact-once completion, requester-specific busy/ahead observations and existing causal event/evidence ownership for both capacities. Exercise relevant same-time completion/queue-start ties under the domain's established ordering.

### Boundaries and handoff

- The Stage 6 arm uses capacity `1` for one Receptionist on each shift and `2` for two on each shift (four rostered people total for the latter under continuous two-shift coverage). Guest count, seed pairing, other roles/schedules, service duration, patience policy, and all non-target Run settings remain fixed as the parent study specifies.
- No implementation result is capacity evidence. No study Run or provider call is part of this implementation slice. The feature-map capacity disposition remains pending until the separately authorized study yields reviewed evidence.
- Review the exact implementation against ADR-0003, 0025, 0030, 0037, 0043, 0051, the design principles and simulation invariants. Keep ADR-0037 Proposed unless its amended acceptance criteria are met.

## Sequence and review gates

1. Refresh current `main`, this source audit, the parent Cook prerequisite, roster-first study plan, Stage 6 roadmap/feature map, ADR index and relevant ADRs. PR #307 is merged at this base; consume its actual guest-count/typed-roster API and persistence contract without editing its owned scope.
2. Obtain independent exact-plan review before implementation. Resolve actionable findings and repeat review on the final exact plan/base.
3. Implement only the bounded setting/plumbing/contract/UI/mechanics behavior and ADR-0037 reconciliation above. Follow repository local/CI validation and exact-head review requirements; no study execution or provider/model call.
4. After implementation merges, refresh the parent roster-first study JIT against current main. Any study execution belongs to a separate goal and reviewed execution JIT, with the normal finite-workload, ownership and cleanup controls. Routine scoped work does not gain an extra manager-approval gate solely because it uses local simulation or a provider.

## Local validation and resource boundary

Use the exact implementation worktree's ordinary owner-isolated helper for Django tests. The manager confirmed that helpers have distinct projects and ports; there is no need to wait for another session's helper. Record and verify the exact helper identity before use, keep one runner per helper, and coordinate only if actual machine pressure or a resource identity collision appears. Clean the exact helper through the named worktree lifecycle and verify its resources are absent. No live study Run or provider call is part of this implementation goal.

## References

- [Stage 6 parent capacity-study JIT](06e-roster-first-capacity-study-jit.md)
- [Stage 6 capacity-study prerequisites implementation JIT](06e-capacity-study-prerequisites-implementation-jit.md)
- [Stage 6 roadmap](../roadmaps/version-two/roadmap.md) and [feature map](../roadmaps/version-two/feature-map.md)
- [Simulation design principles](../design-principles.md) and [v2 simulation invariants](../../docs/v2/simulation-invariants.md)
- [ADR index](../../docs/decisions/README.md), [ADR-0003](../../docs/decisions/0003-record-runs-for-replay-and-intervention.md), [ADR-0025](../../docs/decisions/0025-recurring-staff-shift-schedules.md), [ADR-0030](../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), [ADR-0037](../../docs/decisions/0037-capacity-limited-reception-service.md), [ADR-0043](../../docs/decisions/0043-per-run-schedules-and-observation-windows.md), and [ADR-0051](../../docs/decisions/0051-first-class-sandbox-settings.md)
- Current source seams: `world/models.py`, `world/migrations/0037_reception_service_lifecycle.py`, `world/scenario.py`, `world/views.py`, `world/services.py`, `world/test_reception_service.py`, `docs/api/openapi.yaml`, `frontend/src/app/simulationTypes.ts`, `frontend/src/app/simulationApi.ts`, and `frontend/src/pages/SimulationPage.tsx`.
