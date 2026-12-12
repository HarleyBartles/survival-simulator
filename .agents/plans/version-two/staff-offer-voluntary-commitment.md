# Staff offer voluntary commitment consistency

## Trigger and observed failure

The preserved main-promotion proof run reached simulation time 151200, then created 150 distinct `staff_task_claim_conflict` events at that same time. All 150 cite causal event 18839 and record `staff_off_shift`. Each applied decision immediately froze another choice for the same recipient while the offered task and simulation time were unchanged. The run is preserved and paused with the resulting pending request; it is not a completed 24-hour proof.

The current rules permit an off-shift person to accept an offered task when the work definition allows voluntary help. The task-offer application path nevertheless applies `_staff_task_shift_conflict` unconditionally, rejecting every such acceptance. The resulting conflict wakes the same person immediately, so a provider can repeat the unchanged choice without progress.

This exposed a wider guard gap: after a no-progress choice, the engine can immediately freeze an identical decision packet again. A deterministic packet fingerprint (excluding its generated request ID) should suppress any exact same-time repeat after an applied choice and log the run, owner, prior decision and fingerprint. A changed packet remains eligible for a fresh choice.

## Intended behavior

- An offered task acceptance records whether it is scheduled shift duty or voluntary off-shift help in the frozen typed option.
- The choice packet exposes acceptance only when the matching commitment is feasible; decline remains available for a live offer.
- Applying an on-shift acceptance revalidates shift, break and remaining-time constraints.
- Applying voluntary acceptance revalidates that the recipient is off shift, the typed work definition permits volunteering, the live offer and task remain current, and all existing recipient, access, route and ownership constraints still hold.
- A stale shift-duty acceptance after shift end remains a conflict. The engine does not reinterpret it as voluntary after the frozen boundary.
- Contract version 33 distinguishes the new typed field while version 32 packets remain readable; legacy acceptance derives its commitment from the saved staff duty context.
- Successful voluntary acceptance claims the task and starts its normal timed activity with the chosen decision as cause. It does not create a retry conflict loop.
- After any applied choice, an exact same-time frozen packet is not sent to the provider again. A structured warning identifies the suppressed repeat without logging private packet contents. New decision-relevant state produces a different fingerprint and remains eligible for reconsideration.

## Scope

Update `StaffTaskOfferOption`, staff-offer option construction, offer-acceptance revalidation, same-packet retry suppression and focused staff-offer tests. Update the v2 feature map with the observed defect and merged disposition. Do not mutate or reuse the preserved proof run as implementation validation. Do not change staffing schedules, owner data or provider routing.

## Acceptance evidence

- A regression test fails on the old behavior because an eligible off-shift recipient cannot accept an offered task as voluntary help.
- A separate regression test fails if an identical same-time packet is refrozen after an applied choice with no decision-relevant state change.
- The same regression test verifies a changed person state yields a different packet and remains eligible for reconsideration.
- The test passes after the fix and demonstrates task ownership, activity creation, causal linkage and absence of an off-shift conflict.
- Existing on-shift acceptance, decline, stale-after-shift-end and packet-validation behavior remains covered.
- Existing version-32 frozen packets remain readable and resolve with their saved duty context.
- Fresh independent review of the exact PR head is green; configured required checks are green.
- Merge the focused PR into `main`, then record its merge SHA in this plan and feature map.

## Modeling constraints

Preserve [V2 simulation invariants](../../../docs/v2/simulation-invariants.md), [ADR-0030](../../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), and the staff-work privacy and ownership boundaries. An off-shift volunteer is not counted as scheduled coverage. No generic retry, auto-acceptance or forced work is introduced.

## Status

- [x] Reproduce and trace the repeated conflict on the preserved run.
- [x] Implement the typed commitment, mechanics alignment, same-packet suppression and warning.
- [x] Demonstrate both regressions fail without their fixes; targeted adjacent staff-offer checks pass.
- [ ] Complete fresh independent review of the exact PR head and check the preserved run recovery implications.
- [ ] Merge the focused PR into `main` and record the SHA.
