# Staff task category offer choice operation JIT

Status: source-grounded child JIT for the active Session 2 hotel-operations workstream, refreshed to exact manager-owned integration head `8b9d8fe438132c721639fcc7c5f0a481bd0d29b0` in PR #356. Session 2's ordinary concrete-task choice extraction and Session 4's meal-service and person-row projections are integrated at this base. The 8b9 person-row batch changes API projection files/tests and is disjoint from this operation. The decline test and source extraction began under the prior exact-plan PASS at bc41ed86151dd3eb7f476be0cdfaf0b2f579eaae. This refresh reconciles the plan to 8b9d; its fresh review gates any further changes and final handoff without changing that authorization history.

## Selected boundary

Extract only the task-less `StaffTaskOfferOption` OFFER/ACCEPT/DECLINE persistence branch from `world.services._apply_boundary` into `world.staff_work_category_offer_choices`. At this base the branch begins around line 2926; reconfirm anchors before implementation.

The branch creates category offers from a supervisor to an eligible direct report, then handles the recipient's current ACCEPT or DECLINE choice. It validates current offer identity/status/expiry, rechecks the current supervisor relationship, shift or allowed volunteer commitment, activity availability and eligible candidate work, selects a candidate through the existing deterministic room-cleaning helper, creates or resolves the durable offer, writes the causal offer/decline/unavailable events and cooldowns, and on acceptance claims the selected task and starts its existing activity.

Keep the non-null `StaffTaskOfferOption` direct-task branch in `world.staff_work_offer_choices` and concrete-task `StaffWorkOption` actions in `world.staff_work_task_choices`. Keep category `StaffWorkOption` resolution and its no-eligible stale-choice retry in `_apply_boundary`.

## Coordinator and compatibility ownership

`_apply_boundary` retains `transaction.atomic`, Run-first/Boundary-second locking, revision and fence validation, saved-answer selection, generic applied event/history, final refresh/refreeze and command receipt behavior. The category offer operation executes inside this transaction and does not own another commit or Run revision update.

Return a typed effect result carrying the updated event sequence, event kind/actors, option payload and retry-person codes. Keep the exact current event sequence and causal links; operation-specific offer/decline/acceptance/wake events remain persisted in this operation.

The new module must not import `world.services`. Inject current service-global collaborators at the `_apply_boundary` call site so `world.services` remains the compatibility and patch-lookup surface. The source/test audit found these relevant collaborators: `_select_room_cleaning_task`, `_staff_task_service_seconds`, `_interrupt_sleep_for_direct_offer`, `staff_duty_context`, `STAFF_WORK_DEFINITIONS`, `OPEN_ACTIVITY_STATUSES`, and `_resolve_staff_work_category_offer` if that helper remains service-owned. Recheck exact use and patch targets before finalizing; `_resolve_staff_work_category_offer` remains service-owned and is passed through the collaborator record so its legacy name and call-time lookup stay compatible.

## Behavior contracts to preserve

- OFFER still validates a staff direct report, eligible job, on-duty offerer, recipient ownership/pending-offer constraints, current candidate availability and commitment. It creates the same `StaffWorkOffer` identity, candidate list, active key and bounded expiry.
- OFFER_CREATED remains before any sleep-interrupt/wake event. Keep exact sequence, actors, causal decision/event, location, payload and retry recipient. Preserve the dynamic `_interrupt_sleep_for_direct_offer` callback so tests patching `world.services` continue to reach it.
- ACCEPT/DECLINE first revalidate offer status, template, supervisor, selected frozen metadata and expiry. Preserve `offer_unavailable` conflict behavior for stale offers.
- DECLINE writes the same OFFER_DECLINED event, resolves the offer, clears `active_key`, records the selected decision, and applies the existing participant cooldown horizon without changing candidate tasks.
- ACCEPT recomputes commitment and rejects an active recipient or changed commitment. If no candidate remains, write the same unavailable conflict event, resolve the offer as unavailable and apply bounded cooldowns. If a candidate exists, write OFFER_ACCEPTED before task/activity writes, preserve causal references, claim exactly the selected candidate, and create the existing travel/access-check activity with unchanged sequence and duration.
- Do not change staff eligibility, D1 choices, voluntary work, schedule/shift policy, candidate priority, task lifecycle, notice/person knowledge, API/schema/model or runtime behavior.

## Existing behavior evidence and coverage gap

`world.test_services.StaffWorkOpportunityTests` contains persisted category-offer cases for keeping candidate tasks open until acceptance, expiry rollback/recovery and cooldown, equal task/offer expiry ordering, unavailable acceptance without immediate repeat, competing acceptances, and stale category claims. `world.test_services.DirectSupervisorSleepOfferWakeTests.test_category_offer_wakes_only_its_sleeping_recipient` covers a task-less OFFER and verifies event order/causality and participant privacy. `world.test_staff_offers.StaffTaskOfferPacketTests` covers offer packet and task-offer behavior; retain its service imports and patch surfaces.

Repository search found no persisted-boundary test for declining a task-less category offer. Add one behavior case using the existing `_pending_category_offer` setup: freeze the housekeeper's actual packet, select its generated category-offer DECLINE option, apply through `_apply_boundary`, then assert declined status, cleared active key, selected decision, unchanged candidate task, exact declined event causes/payload and bounded cooldown rows for both participants. Prove the test fails under a relevant mutation that skips offer resolution/cooldown, restore the implementation, then extract. Do not synthesize a frozen option.

## Validation and handoff

1. The decline test and extraction began under the prior exact-plan PASS at bc41ed86151dd3eb7f476be0cdfaf0b2f579eaae. Obtain fresh independent exact-plan review for this refreshed 8b9d plan before further edits or handoff; fix findings and re-review the exact revised diff.
2. The generated-option decline case passed, and a mutation that skips offer resolution failed at the expected offer-status assertion; the source was restored exactly. The task-less branch is extracted while `_resolve_staff_work_category_offer` remains an injected, service-owned compatibility callback.
3. Run `world.test_services.StaffWorkOpportunityTests`, `world.test_services.DirectSupervisorSleepOfferWakeTests`, and `world.test_staff_offers.StaffTaskOfferPacketTests`; add the applicable category offer projection/API test if the shared call path warrants it. Run one top-level test command per owner helper at a time. Run Django check, migration drift, Ruff/compile and diff checks applicable to the changed files.
4. Obtain a fresh exact-source diff review of the complete batch. Fix findings and repeat affected validation and review. Hand the reviewed plan/source commit(s), exact base/head, tests/mutation/review evidence, and cleanup status to the manager for sequential integration in PR #356. Do not edit the shared integration branch or create a separate PR to main.

## Completed artifact custody

Keep the mixed-scope [restaurant sequence](domain-architecture-restaurant-sequence.md) and [hotel-operations workstream JIT](hotel-operations-service-domains-workstream-jit.md) live. They retain future stock, reception, kitchen and crisis boundaries. This child JIT routes only task-less staff category-offer choices.
