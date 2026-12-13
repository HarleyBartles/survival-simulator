# JIT: typed party-meal option serialization for providers

Status: implementation plan. The current-main 24-hour proof attempt is failed/incomplete and must remain preserved. Do not retry its stale claim. A fresh full-day run is gated on this fix merging to main and a fresh exact-head review.

## Baseline and incident

- Source baseline: `main@22dc4a36ea0224da417dfbae8c81be74c60347bc` (clean at plan creation).
- Isolated Run 2, seed `846320134`, started at sim `64800`, revision `0`, with 100 frozen decisions. The first provider-resolution request answered 34 decisions, then returned HTTP 500 while building the request for a `PartyMealProposalOption`. Traceback: `world/decision.py:124` accessed `option.setting`, which the typed party-meal option does not define. The boundary was not applied and simulation time did not advance. It remains preserved with 34 answered, 65 pending and one stale claimed decision. The API `attempt_count` sum is 35 resolution/claim attempts, not a total of provider HTTP calls. The failed decision crashed before its provider request was sent; do not infer the other 34 provider-attempt totals from `attempt_count`. Do not resume, mutate, clear or use this run as proof.
- The person panel displayed correctly on the fresh main UI before the resolve request. Earlier console errors were historical entries from before the refreshed person-panel verification; do not treat them as a new current finding without a fresh reproduction.
- Run 1, seed `846320133`, remains unadvanced and preserved. The earlier old-code Run 2, seed `846320131`, remains failed/incomplete and preserved.

## Goal

Make the typed decision packet serializer handle every supported party-meal option without assuming it is an activity option. Unsupported future variants must fail through a typed provider-contract error, not an unhandled attribute exception or HTTP 500. Preserve the frozen option IDs, eligibility, owner knowledge and deterministic engine mechanics.

## Constraints

- Keep engine-owned eligibility and outcomes authoritative; the provider selects only among the frozen option IDs.
- Preserve ADR-0039: proposing a meal is opt-in; each invitee responds individually. A proposal sends invitations only. It does not reserve a table, create an order, or make another person attend.
- Serialize proposal, response/withdrawal and cancellation choices with clear, owner-appropriate criteria. Include only the service-window and invitation facts the owner is entitled to know. Do not add another person's needs or private state.
- Preserve the singleton short-circuit from PR #100. No provider call is needed for one eligible option.
- Do not change party option eligibility, scheduling, table allocation or run data in this fix.

## Implementation and evidence

1. Enumerate the current `DecisionPacket.options` union and compare it with `build_decision_body` dispatch.
2. Add explicit provider criteria for `PartyMealProposalOption`, `PartyMealResponseOption` and `PartyMealCancellationOption`. Use a `DecisionOption`-specific activity branch instead of treating every unrecognized type as an activity. Route any unsupported variant to a stable `DecisionError` before network I/O.
3. Add focused serializer coverage using real typed `DecisionPacket` instances for proposal, response and cancellation. Assert the party-specific criteria and that activity-only attributes are not required. The proposal case must reproduce the current `AttributeError` before the fix; keep the test because it closes a demonstrated production gap.
4. Run only the focused decision-provider test(s), on their disposable test database if one is needed. Do not touch proof or owner databases, call a model, or generate provider requests. Check the proposed behavior against ADR-0039 and the party-meal design.
5. Update the provider-boundary feature-map evidence to record the reproduced serializer gap and its reviewed fix. Do not create a duplicate roadmap stage; the existing Stage 7a.3d Gate C and later calm-hotel sequencing remain intact.
6. Commit the plan and obtain independent exact-plan review before implementation. After the code change, run the focused tests, inspect the final diff, and obtain independent exact-head code review. Publish a draft PR into `main`; merge only after review is green and all configured checks (if any) are green.

## Next proof gate

After the fix is merged, create a new unique disposable database/Compose project and a new run with a distinct seed. Start exactly at sim `64800`, preserve 100 people, one cook slot and 900-second meal preparation. Recheck pinned model/tokenizer/template/context and provider lease immediately before inference. Keep the failed Run 2 and Run 1 untouched. Monitor each boundary and pause/preserve on a confirmed same-time no-progress cascade. Do not label one seed as calm-hotel acceptance. Update the full-day JIT only after the new environment is reviewed.
