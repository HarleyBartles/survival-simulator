# Staff offer voluntary commitment consistency

## Trigger and observed failure

The preserved main-promotion proof run reached simulation time 151200, then created 150 distinct `staff_task_claim_conflict` events at that same time. All 150 cite causal event 18839 and record `staff_off_shift`. Each applied decision immediately froze another choice for the same recipient while the offered task and simulation time were unchanged. The run is preserved and paused with the resulting pending request; it is not a completed 24-hour proof.

The current rules permit an off-shift person to accept an offered task when the work definition allows voluntary help. The task-offer application path nevertheless applies `_staff_task_shift_conflict` unconditionally, rejecting every such acceptance. The resulting conflict wakes the same person immediately, so a provider can repeat the unchanged choice without progress.

This exposed a wider observability gap: after an applied choice, the engine can immediately freeze an identical decision packet again at the same logical time. A deterministic packet fingerprint (excluding its generated request ID) can identify unchanged provider-visible content, but it cannot prove that the selected choice made no mechanical progress. Record a warning with run, owner, prior decision and fingerprint, then leave the decision eligible. Durable outcome-linked diagnostics and any recoverable pause require a separate evaluated design; do not silently suppress choices.

## Intended behavior

- An offered task acceptance records whether it is scheduled shift duty or voluntary off-shift help in the frozen typed option.
- The choice packet exposes acceptance only when the matching commitment is feasible; decline remains available for a live offer.
- Applying an on-shift acceptance revalidates shift, break and remaining-time constraints.
- Applying voluntary acceptance revalidates that the recipient is off shift, the typed work definition permits volunteering, the live offer and task remain current, and all existing recipient, access, route and ownership constraints still hold.
- A stale shift-duty acceptance after shift end remains a conflict. The engine does not reinterpret it as voluntary after the frozen boundary.
- Contract version 33 distinguishes the new typed field while version 32 packets remain readable; legacy acceptance derives its commitment from the saved staff duty context.
- Successful voluntary acceptance claims the task and starts its normal timed activity with the chosen decision as cause. It does not create a retry conflict loop.
- After any applied choice, an exact same-time frozen packet is identified by its canonical fingerprint (excluding generated request ID). Emit an operator warning without private packet contents, but do not suppress the new decision. Changed packet content remains eligible and produces no exact-repeat warning.

## Scope

Update `StaffTaskOfferOption`, staff-offer option construction, offer-acceptance revalidation, exact-repeat warning and focused staff-offer tests. Update the v2 feature map with the observed defect and accurate implementation disposition. Do not mutate or reuse the preserved proof run as implementation validation. Do not change staffing schedules, owner data or provider routing.

## Acceptance evidence

- A regression test fails on the old behavior because an eligible off-shift recipient cannot accept an offered task as voluntary help.
- A diagnostic test proves that an identical same-time packet after an applied choice reaches the warning and remains eligible for reconsideration.
- The diagnostic test verifies a changed person state yields a different packet and does not trigger the exact-repeat warning.
- The test passes after the fix and demonstrates task ownership, activity creation, causal linkage and absence of an off-shift conflict.
- Existing on-shift acceptance, decline, stale-after-shift-end and packet-validation behavior remains covered.
- Existing version-32 frozen packets remain readable and an off-shift acceptance resolves from its saved duty context.
- Fresh independent review of the exact PR head is green; configured required checks are green.
- Merge the focused PR into `main`, then record its merge SHA in this plan and feature map.

## Modeling constraints

Preserve [V2 simulation invariants](../../../docs/v2/simulation-invariants.md), [ADR-0030](../../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), and the staff-work privacy and ownership boundaries. An off-shift volunteer is not counted as scheduled coverage. No generic retry, auto-acceptance or forced work is introduced.

## Status

- [x] Reproduce and trace the repeated conflict on the preserved run.
- [x] Implement the typed commitment, mechanics alignment, and non-blocking exact-repeat warning.
- [x] Demonstrate the original off-shift acceptance regression and missing-warning regression fail without their fixes; focused tests cover version-32 off-shift application and adjacent staff-offer behavior.
- [x] Complete fresh independent review of the exact PR head; review found no actionable findings.
- [x] Merge PR #104 into `main` at `8518898094127efd4b790ff859fa64492e9e32f2`.
- [x] Run focused verification: 3 tests passed, including the off-shift offer acceptance, version-32 packet application and warning-without-suppression behavior. The warning assertion was failure-first verified by temporarily downgrading the log level and observing the test fail.
- [x] Audit the preserved Run 2 read-only. PR #104 resolves the confirmed cause; the old run remains paused and failed/incomplete, and is not reused as proof.
- [ ] Run a fresh isolated current-main provider/recovery proof under the separate reviewed JIT and live-monitoring plan.
