# Notice-reading choice application

Status: implementation JIT. Exact main base: `24f22bd1ce7190bb258e6068c2951d96e681beec`. The owner branch also contains the independently reviewed owner-binding commit `0eb21858f027fcaf16d0250d63315927cdfe77ec`; it does not change the source/test hunks below.

## Objective and source evidence

Move the two notice-reading choice application branches out of the Run decision loop into a notice-owned operation, while preserving the caller's existing RunUnitOfWork, lock/fence, sequence, event, and revision ownership.

At the exact main base, `world.services._apply_boundary` owns the atomic Run transaction and ordered per-decision loop (`world/services.py:2390-2987`). Its `NoticeReadOption` branch (`:2670-2703`) validates a guest's frozen reception-board choice against the current board, source notice, route, latest-notice reason, known location, and target; it optionally interrupts an activity, creates a causal reading Activity, then updates the activity/event counters and payload. The adjacent `StaffNoticeCheckOption` branch (`:2715-2758`) validates the staff-room board, latest post, prior observation, sleep/open activity, and route; it optionally interrupts the activity and creates a causal staff-check Activity. Both branches feed the common `DecisionEventName.APPLIED` writer after the branch. The interruption callback `_interrupt_for_decision` (`world/services.py:737`) validates and persists the interrupted Activity, event, and experience; preserve its exact event sequence and call-time patch surface.

The notice source helpers `_latest_reception_notice_event`, `_reception_notice_event`, and `_guest_notice_read_reason` (`world/services.py:1006-1048`) also serve `freeze_decisions` and remain where they are. The separate `world/notices/interpretations.py` owns interpretation after a completed guest read, while `world/notices/work_detection.py` detects provider work. This slice changes only choice application; it does not move provider or completion behavior.

Current behavior coverage reaches both branches through `_apply_boundary` in `world/test_notice_distribution.py::ManagerNoticeDistributionTests.test_typed_guest_read_persists_owner_observation_without_generic_event_text` and `...test_staff_check_is_one_private_option_and_disappears_after_arrival_sighting`. The tests verify the created Activity is later completed into the correct privacy-safe notice evidence and projected observation, and that a staff check records observation that removes the next opportunity. Preserve these tests at their existing paths and discovery boundaries.

## Bounded implementation

Add `world/notices/read_choices.py` with explicit guest-read and staff-check operations. Move the full branch-owned validation and Activity creation into those functions. Return the updated option payload, `next_event_sequence`, `next_activity_sequence`, and created-activity count to `_apply_boundary`. Keep one decision loop and its `WorldEvent(DecisionEventName.APPLIED)` emission in the caller.

Pass existing collaborators at call time where the operation currently calls service-owned behavior, especially `route_between`, `_interrupt_for_decision`, `_latest_reception_notice_event`, `_reception_notice_event`, and `_guest_notice_read_reason`. Keep these service names and their resolution available to `world.services` patch points. The new module must not import `world.services` or call local HTTP endpoints. It may own its domain ORM reads and Activity writes inside the caller's existing transaction.

Preserve:

- Guest-only eligibility, same-run/current notice and reason validation, known reception location, route and target checks, stale-choice errors, and privacy-safe payload fields.
- Staff-only eligibility, current staff-room post, prior-observation suppression, sleep/open-activity rules, route/target checks, and stale-choice errors.
- Optional interruption before Activity creation; each interruption consumes exactly one caller sequence and retains its causal decision and experience write.
- Guest Activity duration (60 seconds), route-based remaining/due time, Staff Activity duration (1 second), caller-provided created sequence, open token, causal decision, and payload/activity identifiers.
- The common applied-decision event order and the outer transaction/locks/fencing/revision behavior.

Do not alter `freeze_decisions`, the notice read packet schema, `world/notices/interpretations.py`, provider attempts, SQL transaction boundaries, event-history writers, or unrelated decision branches. Retain `world.services` compatibility functions and patch behavior.

## Validation and review

Before source edits, obtain a fresh exact-plan review of this JIT at the stated base plus owner commit `0eb21858`. Then implement only the two mapped branches and their module/call adapter. Run the two existing behavior tests named above and the focused notice-distribution test module. Do not add a change-detector test or duplicate the existing end-to-end behavior coverage. Run `git diff --check` and applicable source checks. After edits, obtain a fresh exact-diff review and fix/re-review findings before handing the owner commit to the manager's rolling accumulation PR. No live Run, provider/model call, schema change, or separate PR is part of this slice.
