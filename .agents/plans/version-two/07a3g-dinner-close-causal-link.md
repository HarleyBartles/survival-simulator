# Stage 1 dinner close causal links

Status: implementation JIT only. No source implementation, tests, runtime access, or PR is authorized by this plan handoff.

## Scope and base

Plan base: `main@c5b97d28db9b4cb720d9d4613a1b91f245f73935`.

Add a causal reference during `advance_run` event persistence for each per-person failed-eat event whose reason is `meal_window_closed`. The reference must identify the one shared, persisted `meal_service_window_closed` event for the same run, simulation time, and service window. Preserve the shared close event, its actor list, existing event ordering and vocabulary, each person's failed-eat outcome, and each person's `ACTIVITY_OUTCOME` Evidence pointing to their own failure event.

Implementation scope is limited to the event-persistence portion of `world/services.py::advance_run` and a focused persistence-path test in `world/test_services.py`. Do not change engine timing, order/seat behavior, activity completion semantics, Evidence selection, API projections, or unrelated event links.

## Source-grounded behavior

- The normal window-close event is `MealServiceEventName.WINDOW_CLOSED`, `meal_service_window_closed` (`world/codex.py:139`). It is distinct from the scenario's injected restaurant outage event.
- The engine groups window closes by `(close_at, service_window)` and emits one close row with waiting people as `actor_ids` and the `service_window` payload (`world/engine.py:935-948`). It interrupts their eat processes after emitting that shared row (`949-955`). The per-person failure row carries the failed activity ID, person ID, time, and `meal_window_closed` reason (`637-644`).
- `advance_run` assigns persisted event sequences and constructs rows inside a run-locked atomic transaction (`world/services.py:5267-5274`, `5430-5440`). The persistence loop resolves the source activity for each row (`5425`); its `service_window_code` can be checked against the close row's `service_window` payload. Existing `WorldEvent.causal_event_sequence` is nullable (`world/models.py:1144`), while `(run, sequence)` is unique (`1148-1149`).
- After event insertion, `_record_activity_experiences` records terminal outcome Evidence from each person's own terminal event (`world/services.py:6436-6446`; helper at `661-706`). This link must remain unchanged.
- The current engine test checks close precedence and the failure reason, but not the persisted causal edge (`world/test_engine.py:1485-1518`). The service-path test belongs beside existing `advance_run` persistence and activity-outcome Evidence coverage (`world/test_services.py`, including its `advance_run` and Evidence tests).
- The Stage 1 follow-up JIT records this exact traceability gap and says to link the existing failure without duplicating the shared close (`.agents/plans/version-two/07a3f-candidate-a-dinner-followup.md:74`). The roadmap carries the same narrow gap (`.agents/roadmaps/version-two/roadmap.md:23`).

## Persistence contract and validation

For each qualifying failure row, resolve exactly one matching close row from the current `advance_run` result and persist its assigned sequence as `causal_event_sequence`. Matching must be validated, not guessed:

1. Both rows are being persisted for the same locked `current_run` in this transaction.
2. The source row is a `meal_service_window_closed` event.
3. Its simulation time equals the failure time.
4. Its `service_window` equals the failed source activity's persisted `service_window_code`.
5. Its actors include the failed person's code.
6. Exactly one close row matches. Zero or multiple matches are an integrity failure that aborts the transaction rather than silently writing an unlinked or arbitrary causal reference.

Do not rely on list insertion order or SQL row order to discover the close sequence. The event is already assigned a sequence in the same persistence batch; resolve the matching close's assigned sequence deterministically before creating the failure row, or use an equivalent order-independent local index. Do not add a second close event or alter its actors to make matching easier.

No migration is expected: the existing nullable integer field stores the reference and the existing per-run sequence uniqueness provides a resolvable same-run target. It is not a foreign key, so the application guard above is part of the contract. Stop and request a separately reviewed design decision if implementation demonstrates that the current model cannot represent the required relation without schema change, new event vocabulary, broader event ordering changes, or other behavior changes.

## Falsifiable acceptance test

Add a service-path test that creates two guests with unseated dinner eat activities and a third guest with an already-admitted ready meal order, all reaching one exact dinner close boundary in one `advance_run` call. Query persisted events and Evidence by domain meaning, not SQL shape.

Assert the persisted graph:

1. There is exactly one dinner `meal_service_window_closed` event at the boundary, and its actors are exactly the two unseated guests.
2. Each unseated guest has exactly one failed-eat event with reason `meal_window_closed`; each failure's `causal_event_sequence` equals that single close event's sequence.
3. Each guest's `ACTIVITY_OUTCOME` Evidence remains attached to that guest's own failed-eat event, not the shared close or the other guest's failure.
4. The admitted guest's ready order is not failed by this close.

Prove the new assertion can fail: temporarily omit the close-sequence assignment for per-person failures in persistence, run this test, and confirm it fails specifically at the assertion that the failure points to the shared close sequence. Restore the implementation and confirm the same focused test passes. A failure in setup, event reachability, or a different assertion is not valid mutation evidence.

## Boundaries and completion gate

This is causal traceability only. It does not change which people are affected, which eat activities fail, their reason or time, the shared event count/order, or personal Evidence ownership. No new schema, event kind, API projection, run study, or model/provider behavior is planned.

The implementation JIT is complete when the focused persisted event-graph test passes restored, the omission mutation fails at the causal-link assertion, and exact review confirms the source diff stayed within the persistence seam and test. Any source/test work requires a separate implementation assignment and fresh current-main review.
