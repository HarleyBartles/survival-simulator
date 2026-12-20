# Stage 5 JIT: Pre-service meal-wait choice study

Status: planning draft; refreshed against `main@b299b7d155d87b201a264f106f223a855979b8f2` on 2026-12-17. This is a plan-only follow-up to merged PR #290. No study execution is authorized by this document.

## Goal and decision boundary

Determine whether the known opening lead (15, 30 or 60 minutes) and the existing personal patience trait change a D1 guest's voluntary choice of the typed pre-service wait, and determine whether decision-cue strength changes that choice only if a product owner first defines a valid cue treatment. Keep each factor and any interaction distinguishable. This JIT does not authorize provider/model calls, a Run, API/DB/runtime use, product changes, or a claim that deterministic mechanics tests establish choice behavior.

The mechanical outcome remains the accepted contract in [ADR-0052](../../docs/decisions/0052-schedule-aware-pre-service-meal-wait.md): a guest chooses whether to start a known-opening travel/wait; no order, seat claim, preparation or food exists before opening; the choice ends at opening; post-opening seat waiting keeps its separate timeout. None of the study conditions may turn this into an engine-selected action or alter service mechanics.

## Exact-main source audit

- PR #290 merged the typed, voluntary, run-schedule-owned 15/30/60-minute lead and its D1 action adapter at `2f4edd516574f451b32b9798d874be3ec7f85999`. ADR-0052 records the durable mechanics and explicitly leaves preference/cue sensitivity empirical.
- `.agents/plans/05c-schedule-aware-pre-service-meal-wait.md` is the completed implementation JIT. Its 81-request proposal is withdrawn: the implementation goal expressly excluded provider/model calls and did not establish that its cue factor had a valid treatment. This plan replaces that empirical follow-up; it does not reopen PR #290.
- `world/run_schedule.py` validates supported lead settings 0, 900, 1800 and 3600 seconds; `world/rules.py` only generates the option when an eligible guest's next opening is within that run's configured look-ahead. The configured look-ahead is an eligibility bound; it is not the realized opening lead used as the choice-study factor. Conditions must therefore vary the opening-to-decision interval while ensuring the typed option is offered in all compared cells.
- `world/codex.py` carries the person's normalized 0..1 patience trait and pre-service opening/lead/route context in the typed packet. `world/decision.py::build_decision_body` passes packet state and renders generic typed-option criteria from its label and reason. The current packet therefore exposes patience and the known wait context to D1, but source contains no `cue_strength` field, level, policy or treatment. The existing reason states truthful eligibility and timing; ADR-0052 requires the opening to remain known.
- ADR-0026 pins the local System One profile and records hosted Jev fallback as the runtime policy. A future choice study must call the pinned local D1 adapter directly with frozen packets, report the actual local model/profile, and stop on any profile mismatch or local error. Do not use fallback or mix Jev choices into D1 outcomes. This is a future execution condition, not permission to call a provider in this planning slice.
- The Stage 5 roadmap and `docs/v2/meal-service-design.md` make choice sensitivity an open empirical question; Stage 1 evidence can inform calibration later but is not a prerequisite for this study design.

## Feasible bounded study under current semantics

The existing contract can support a **lead-by-patience pilot with current cue held fixed**, but cannot identify cue-strength effects. Keep the pilot separate from the unresolved cue question:

| Factor | Pilot levels | Control rule |
| --- | --- | --- |
| Opening lead | 900, 1800, 3600 seconds | The typed wait option is offered in every cell. Vary the known opening's distance from a common decision boundary, not the run's eligibility look-ahead. |
| Personal patience | 0.0, 0.5, 1.0 | Use the existing normalized trait. Do not change the seat-queue timeout or pre-service wait mechanics. |
| Decision cue | One unchanged current packet/criteria form | Hold fixed and do not describe this as a cue-strength comparison. |

Use five predeclared profile-seed blocks, each with the same cloned guest facts across the nine lead-by-patience cells. The fixed profile seeds are `52101` through `52105`. Within each block, use `random.Random(order_seed).shuffle()` on the lexically sorted nine-cell list, with order seeds `52201` through `52205` respectively; record the Python version and the resulting cell order. Keep hunger, person history, location, route, restaurant knowledge, other eligible choices, prompt/template, model profile, inference settings and all non-treatment packet fields fixed. Construct all packets at simulation second 108,000 (the second day's 06:00, after the 18:00 live start), hold the run-owned eligibility look-ahead at 3,600 seconds, and vary only the existing breakfast window's start among 06:15, 06:30 and 07:00, keeping its three-hour duration. Leave lunch, dinner and staff breaks unchanged; validate every schedule through `RunSchedule` and every packet through the current typed packet contract before any future call. All three breakfast windows end by 10:00, before the unchanged day-cook break, and remain within the current schedule validator's bootstrap-owned interval. This uses the accepted run-owned schedule contract to vary lead while holding the decision clock fixed. If one of these schedules is invalid under the current validator or a non-treatment packet field changes, stop and return for a reviewed design decision rather than relaxing packet validation.

The fixed pilot budget is **45 D1 choice requests** (3 leads x 3 patience values x 5 matched profile blocks), with no interim peeking, optional extension, replacements or retries. A provider/profile failure ends collection and leaves a partial, explicitly incomplete block; do not use hosted fallback. Local profile readiness requests are setup, not choice trials, and must be recorded separately. A future execution plan must additionally state a wall-clock cap before its first call; this JIT does not invent a run-specific machine budget.

Primary outcome: whether the valid local D1 answer selects the offered `pre_service_meal_wait` option. Report raw counts and denominators for each cell and matched block, plus invalid/no-answer counts. Secondary outcomes: the selected alternative option, returned choice probabilities, and per-cell provider/profile completeness. Report the 15-vs-30-vs-60 lead contrasts at each patience level, the 0-vs-0.5-vs-1 patience contrasts at each lead, and the lead-by-patience interaction separately using within-profile matched differences. With five blocks this is a bounded exploratory pilot, not a powered confirmatory test, population estimate, calibration, or evidence about cue strength. It can show observed differences in these frozen packets; a null or noisy result does not establish no effect.

The protocol is falsifiable at the packet level: each cell has a specified eligible wait option and a valid typed response, and the choice outcome is recorded independently of later mechanics. Missing options, invalid answers, profile deviations and cell differences are reported directly. The study is nondirectional because the current contract supplies no evidence for a lead or patience direction; do not convert its mechanics into a behavioral hypothesis.

## Blocking decision: cue-strength treatment

There is no current product definition of “decision-cue strength.” The packet provides a truthful opening time and eligibility reason, but has no cue-strength input or levels. Removing/obscuring the opening would conflict with the known-wait contract; adding persuasive or explanatory content would create a new treatment and potentially change choice semantics. No weak/strong wording, numeric cue score, or new packet field is proposed here.

The complete three-factor study is blocked until the product owner defines, in a separately reviewed contract, the exact D1-visible cue treatment and its levels, the evidence each level may truthfully expose, and how to keep the treatments semantically comparable without changing wait eligibility or mechanics. Once that decision exists, refresh this JIT and preregister the cue cells, contrasts, total request ceiling and stopping rule before any provider/model call. Until then, the 45-request pilot answers only the lead/patience question with the current cue fixed; it must not be represented as answering the full assignment or as a cue-strength test.

## Run order, stopping and evidence limits

1. Obtain a new explicit goal/approval for study execution and refresh this plan against exact current `main`; get independent exact-plan review of the execution protocol and record the provider/model-call budget.
2. Freeze the treatment packet builder, model/profile identity, prompt/template hash, trait/lead cells, five profile seeds, order seed, outcomes, contrasts and exclusion rules before calls. Preflight the pinned local D1 profile. A mismatch stops the study before collection.
3. Collect the fixed 45 randomized, matched requests in the declared order. Stop on profile change, cue/prompt drift, packet validation failure, provider error, or any result-path that would require fallback. Preserve partial results as incomplete; never replace a failure or extend the sample based on observed choices.
4. Report every assigned cell, valid answer, failure and exclusion. Do not pool a Jev fallback, scripted answer, deterministic mechanics test or prior Stage 1 result into D1 choice counts. Do not claim population calibration or natural demand.
5. For the cue-strength question, do not execute until the product blocker above is resolved and a reviewed finite design sets its own budget and stopping rules.

## Acceptance and scope

- A complete plan names the measurable lead/patience estimand, controlled packets, 45-request ceiling, order/seed/repetition, outcomes, exclusions, stop rules and limits above.
- The cue-strength gap is explicit, sourced to current contracts, and has a precise owner decision required to clear it; no speculative cue wording or semantics are added.
- No claim is made that option eligibility proves voluntary choice, that patience mechanically ends the known wait, or that 15/30/60 settings are calibrated preferences.
- This slice changes only Stage 5 planning/roadmap disposition. It does not edit runtime code, API/schema, tests, provider behavior, other session work, or any resource/runtime state.
- Documentation validation covers changed Markdown links/anchors and whitespace/diff checks. Application tests do not apply to this docs-only JIT.

## Handoff gates

Refresh the source/contract audit if main advances or treatment semantics change. Obtain fresh independent review of the exact plan diff. Publish one draft documentation PR and keep its description accurate as the work changes; title/body-only edits skip test jobs in the current workflow. Own required hosted checks through green and hand off the exact base/head, review and check evidence to the manager. Do not mark ready or merge.
