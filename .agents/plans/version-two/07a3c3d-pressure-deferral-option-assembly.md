# Stage 7a.3c.4: Pressure deferral with later typed choices

## Baseline

Implementation branch: `codex/pressure-deferral-party-options`, based on current `main@3639088e35e9e7218a81607ffe5b91ddfbdc9b5d`. This change is a focused engine correction following the preserved, incomplete Run 3 from `main@f5aadeea71ec5a74027eb8ab7c5b988b60bbbaa1`. Run 3 stopped at sim time 65,394 / revision 223 because packet validation rejected a pressure-deferral choice set. The run, database and Compose project remain preserved and must not be resumed or reused.

## Question and hypothesis

Can `build_options` create a pressure deferral alongside later-added typed choices, violating the packet contract and making an otherwise valid next boundary impossible to freeze?

Current code inserts pressure deferral as soon as one activity option exists, then appends party-meal proposal/response/cancellation options. `DecisionPacket` requires a deferral packet to contain exactly one eligible activity and one deferral. A guest with one pressure-backed activity and a pending party-meal invitation is therefore a minimal constructed reproduction candidate. Confirm by writing and running this test against the unmodified implementation before changing production code. Do not treat the live failure's private packet as available evidence; the preserved monitor contains only safe error classification.

## Causal behavior contract

- The person has an eligible activity because their own pressure meets that activity's threshold and its facility/access conditions are satisfied.
- The person may also have a source-linked, owner-specific party invitation response. This remains a distinct eligible choice with its own meaning and outcome.
- Pressure deferral is only an alternative when the complete choice set contains exactly one `DecisionOption`, with no later typed option or other meaningful alternative.
- Jev receives the final frozen set. If the singleton activity is the only choice, deferral remains the deliberate second option. If another typed choice exists, do not add a deferral. No choice is silently removed.
- Applying an activity, invitation response, or deferral follows its existing deterministic mechanics and causal event path; option assembly must not change those effects.
- The same ordering rule must cover party-meal proposal, response and cancellation options, and any future typed options added to `build_options`.

## Scope

1. Add a focused rules test for one pressure-backed activity plus a valid pending party invitation response. Demonstrate that it fails on current code due to the pressure-deferral packet contract.
2. Correct option assembly so deferral eligibility is decided after all meaningful activity and typed choices have been collected.
3. Keep the existing singleton-deferral and multi-choice behavior intact. Add no provider call, retry, suppression, logging payload, database migration or run mutation.
4. Run the focused failing test before and after the fix, then the directly related pressure-deferral rules tests. Do not run a full gate locally; repository hooks own it.
5. Update the feature map, roadmap and Stage 7a.3c.3 proof plan with exact merged evidence and the rule that this failed Run 3 remains unusable. Re-review the exact final tree independently before publishing a draft PR to `main`.

## Risks and boundaries

- Moving the block can accidentally change the reason text's timing or alter review scheduling. Preserve current interval, pressure, activity and review semantics.
- There may be another source of a later second option. The regression should exercise a real typed option and the production code should place deferral after all currently appended option families.
- The run is an observed trigger, not evidence that all pressure-deferral failures have this cause. Do not claim the PR completes 24-hour proof or diagnoses unrelated pathology.
- No ADR is needed: this restores the existing ADR-0028 packet invariant rather than changing architecture or policy.
- Do not access or mutate preserved Run 3 or older proof databases during implementation.

## Status

- [x] Exact JIT review passes before implementation.
- [x] Focused regression fails against the baseline for the intended validation reason.
- [x] Fix and focused pressure-deferral tests pass.
- [x] Independent code review passes; publish a draft PR targeting `main`.
- [ ] After merge, refresh the 24-hour proof plan and obtain independent review before a fresh isolated run.
