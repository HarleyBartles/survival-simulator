# Reception service-completion delivery extraction JIT

## Exact source and integration bases

- Exact main base for this owner branch: `24f22bd1ce7190bb258e6068c2951d96e681beec`.
- Owner head before this slice: `6feae58e9c3727a593e49e2c5326a42dd7774a80`.
- Historical PR #363 integration checkpoints reported during this source map: manager `776dea759cdc09f8450951b04126175ad10abb06`, then Session 2 `b73087a5` (abbreviated). These are not an asserted current PR head; refresh the actual exact accumulation head at integration.
- Session 2 owns the preceding `SERVICE_STARTED` and `REQUEST_TIMED_OUT` validation/persistence blocks. It confirmed that its current source work does not claim this `SERVICE_COMPLETED` loop or the shared task refill after it.
- Source target on the exact owner base is the block in `world/services.py::advance_run` beginning with `reception_service_completions = [...]` (currently around lines 3876-4041). The shared task refill remains in `advance_run` after the delivery operation. Its current predicate combines `processed_completion_count` with `reception_service_transitions.had_timeout_events`; that flag preserves the prior timeout-list-presence semantics, including stale timeout rows.

## Responsibility and destination

Move only the `SERVICE_COMPLETED` response-delivery loop into a new `world/reception/service_delivery.py` operation. Keep `advance_run` as the owner of the SQL transaction, Run lock, revision/fence check, persisted engine-event ordering, event-row materialization, preceding start/timeout transitions, affected-person coordination, same-boundary task refill, final snapshot/Runtime delivery and commit.

The extracted operation owns the reception meaning of a completed service: stable completion ordering, matching the persisted completion source event to the current in-service request/task, abandoning delivery when the requester has left reception, constructing the question-specific response from current request evidence, persisting the response event and any room offer, completing the request and inquiry, queuing the applicable accommodation/time-sharing proposal, and recording owner-scoped response and road-status Evidence. It returns the person codes that the current loop adds to `affected` and `independently_affected`, plus whether any completion rows were processed so the caller can keep the combined completion/timeout task refill.

Use this explicit typed boundary (names may be adjusted only to match repository type aliases, not its meaning). Define the callback types from `collections.abc` and Django/model types from their owning modules; do not use untyped `Callable[..., Any]` callbacks:

```python
@dataclass(frozen=True)
class ReceptionServiceDeliveryResult:
    processed_completion_count: int
    affected_person_codes: frozenset[str]


def deliver_completed_reception_services(
    run: Run,
    result_events: Sequence[Mapping[str, Any]],
    event_rows: Sequence[WorldEvent],
    people_by_code: Mapping[str, Person],
    locations_by_code: Mapping[str, Location],
    tasks: Mapping[str, StaffTask],
    *,
    current_evidence_for_people: Callable[
        [Run, Sequence[Person], int], Mapping[str, Sequence[EvidenceRecord]]
    ],
    queue_staff_room_coallocation: Callable[
        [Run, Person, ReceptionServiceRequest, WorldEvent], None
    ],
    queue_staff_room_time_share: Callable[
        [Run, Person, ReceptionServiceRequest], StaffRoomTimeShareRequest | None
    ],
    management_coverage_scenarios: Collection[str],
) -> ReceptionServiceDeliveryResult: ...
```

The concrete imports are `Callable`, `Collection`, `Mapping`, and `Sequence` from `collections.abc`; `Any` from `typing`; and the `Run`, `Person`, `Location`, `StaffTask`, `WorldEvent`, `ReceptionServiceRequest`, `StaffRoomTimeShareRequest`, and `EvidenceRecord` types from their existing model/knowledge owners. The three callbacks are the exact existing `world.services` function objects passed at the call site on every invocation: `_current_evidence_for_people` returns `Mapping[str, Sequence[EvidenceRecord]]`; `_queue_staff_room_coallocation` returns `None`; and `_queue_staff_room_time_share` returns `StaffRoomTimeShareRequest | None`. This preserves current monkeypatch lookup behavior while keeping the new module independent of `world.services`.

The operation selects and orders only service-completion items from `result_events`; `processed_completion_count` is the number of selected completion items after successful processing and feeds the caller's combined completion/timeout refill predicate. `affected_person_codes` contains exactly the codes added by the current loop, not every person in the incoming event projection. The `event_rows`, `people_by_code`, `locations_by_code`, and `tasks` arguments are the already-materialized values from `advance_run`; the operation performs only the existing request, inquiry, location, offer, task, and evidence reads/writes represented by this block. The module must not own a transaction, lock, commit, event cursor, provider call, SimPy environment, or Runtime mutation. Keep `advance_run` and existing service compatibility exports unchanged.

## Exact behavior contract

Preserve the current sort key `(completion time, requester id, request code)`, request/task/status/source-event validation, and the checked persisted `SERVICE_COMPLETED` event as the causal parent. Preserve the absent-requester branch: emit one abandonment event with the same worker actor and reason, expire and release the service task, and return the worker as affected. Preserve response selection for staff accommodation, time-sharing, and road-status inquiries, including as-of worker knowledge and the no-current-update response.

Keep response event actor sorting, location, completion-event causal sequence/decision and payload fields. Preserve source-evidence lookup and exact reference; allocate the response event from the same persisted event maximum; create offers with the same expiry; queue coallocation only for eligible management-coverage runs with no offered room; queue time-sharing only after the response event/request is persisted; and update the response event/request if the time-sharing proposal cannot be created. Keep inquiry answered state and response Evidence (plus the separately sourced road-status Evidence) at the same simulation times and effective times. Let all exceptions propagate into the existing `advance_run` transaction/runtime invalidation path.

Keep the shared refill in `advance_run`, because it is conditioned on processed service completions or `reception_service_transitions.had_timeout_events`. The flag preserves the prior timeout-list-presence semantics, including stale timeout rows. Keep affected/review-code propagation in the caller. The engine's event row and returned item ordering are unchanged; no simulation behavior change is proposed.

## Existing behavior evidence

The real `advance_run` path is covered by:

- `world.test_reception_service.ReceptionServiceJourneyTests.test_seeded_inquiry_reaches_queue_service_and_owner_delivery`
- `world.test_reception_service.ReceptionServiceJourneyTests.test_service_completes_at_break_start_before_transition_and_delivers_no_update`
- `world.test_reception_service.ReceptionServiceJourneyTests.test_two_slot_services_complete_before_shared_break_tie_and_replay_once`
- `world.test_reception_service.ReceptionServiceJourneyTests.test_in_service_guest_is_not_woken_and_absence_cancels_delivery`
- `world.test_reception_service.ReceptionPersistenceContractTests.test_same_boundary_accommodation_responses_distribute_private_proposals`
- `world.test_reception_service.ReceptionPersistenceContractTests.test_ratio_run_does_not_create_coallocation_after_staff_room_service_completion`
- `world.test_staff_room_time_sharing.StaffRoomTimeSharingLifecycleTests.test_proposal_is_created_only_after_reception_delivery_is_persisted`

Run these focused cases after the move, plus the owning reception service test modules if runtime permits. Do not add a change-detector test. Add a new behavior assertion only for a concrete uncovered contract; if added, prove it fails by breaking that behavior, restore, and rerun.

## Review, validation, and handoff

Obtain a fresh exact-plan review before source edits. Then move only the mapped completion loop, run the focused behavior tests, compile check, changed-module lint and `git diff --check`; obtain fresh read-only exact-diff review. Keep the owner commits on this branch for manager's serialized integration into PR #363; do not edit the shared branch or create a separate PR.
