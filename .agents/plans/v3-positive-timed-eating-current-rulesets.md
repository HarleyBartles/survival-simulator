# V3 Positive Timed Eating in Current Rulesets

**Goal:** Apply the saved positive meal-eating duration to ready meals in current first-hotel v3 rulesets, including definitions 10 and 11, while retaining immediate consumption for the legacy v1/v2 bootstrap rulesets.

**Architecture:** The Run-scoped `meal_eating_seconds` value governs timing for v3 rulesets that support the current order lifecycle. Do not repeat an incomplete allowlist of recent ruleset versions. Keep zero-duration and legacy immediate-consumption behavior intact.

**Evidence:** A one-day System One Run saved definition 11/ruleset v9 and `meal_eating_seconds=600`, but produced no `v3.restaurant.eating_started` events; its meals were consumed without an `eating_due_at` boundary. A regression test for both rulesets v8 and v9 failed because the orders were immediately marked served.

**Acceptance:**

- A ready meal under definition 10/ruleset v8 or definition 11/ruleset v9 with a positive saved eating duration enters `EATING` and persists `eating_due_at` at the selected time plus that duration.
- Starting eating leaves hunger and consumption history unchanged until the existing saved deadline settles it.
- Historical v1/v2 bootstrap behavior remains immediate, and the existing v3 worker-replacement deadline test continues to pass.
- No migration, new clock, provider call, or unrelated meal-choice behavior is introduced.

**Verification:** The focused regression fails on both current rulesets before the fix. After the fix, run the current-ruleset regression, legacy immediate-consumption check, existing replacement-worker eating test, relevant restaurant tests, and required full Django/hosted gates. Obtain a fresh independent exact-head review.

**Stop conditions:** Stop if preserving saved v1/v2 semantics requires rewriting historical state, or if a current ruleset requires changing meal choice, table capacity, or service-window policy to apply the already accepted timed-eating contract.
