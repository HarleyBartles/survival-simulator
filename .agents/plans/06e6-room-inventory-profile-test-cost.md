# JIT: Reduce the room-seed/profile-isolation test cost

**Base:** `main@958ebfe5d3f60ae8b817fcf5ec6cb30058b66ae2`.

## Goal

Measure and, only if the test remains behaviorally discriminating, reduce the cost of `world.test_room_inventory.RoomInventoryScenarioTests.test_seeded_room_placement_and_names_do_not_perturb_profiles`. This is a test-fixture optimization only. It must not change production behavior, test assertions, the required CI gate, or the standard Django test database lifecycle.

## Source and baseline

- The target at `world/test_room_inventory.py:240` creates four independent 100-person Runs: baseline, identical-seed repeat, room-inventory-seed variation, and Faker name-seed variation. It checks persisted and repeat room records, layout change under the alternate room seed, unchanged room routes, unchanged profile tuples under room/name changes, and changed names under the name-seed variation. Preserve every comparison and assertion.
- The separate `test_scenario_persists_balanced_bedrooms_assignments_and_connected_geometry` at `world/test_room_inventory.py:193` already exercises both 12- and 100-person scenario persistence, room assignment, occupancy, and connected geometry. Keep it unchanged so full-size room topology remains covered.
- `world/scenario.py:62` derives namespaced deterministic RNGs; `:415-420` separates person-profile generation from the Faker name stream. `world/room_inventory.py:78-115` derives its own room-placement stream from the room seed.
- Clean-helper baseline on this exact base: target passed 1/1 in 15.679s; test DB setup 43.010s; teardown 0.643s; total command 60.131s. The test DB was created and destroyed by the ordinary Django runner. Hosted full-suite observations from PR #248 vary by arm: 12.862s serial, 16.960s at two workers, 32.336s at four workers, and 17.404s on its repeat. Treat those as noisy per-test durations, not stable isolated timings.
- A pure source calculation for seed 99173 shows total population 24 yields 13 guests and eight seeded guest parties. The actual legacy room allocator yields a different layout for room seed 99174. At the 12-person minimum there is one guest party and the same two room seeds yield the same layout, so that smaller fixture would stop exercising the assertion that placement changed.

## Proposed bounded change

Change only the target test's generated population from 100 to 24 for each of its four Runs. Keep the seed, four independently created Runs, reload/repeat behavior, patches, comparison expressions and all assertions unchanged. The fixture then covers the same RNG-isolation and persistence contracts with multiple guest parties and a verified changed layout, while the separate unchanged 100-person geometry test retains large-scenario coverage.

Do not assert a party-count literal as a substitute for the behavior checks. If the exact test at 24 no longer produces a distinct alternate layout or changed names, do not weaken those assertions or pick a lower count; report that this candidate is not safe. Do not combine the room/name perturbations into one run because the test must continue to attribute each effect separately.

## Falsifiable validation

1. Run the exact test once on the unmodified base using an identity-checked helper DB and Django's normal test runner with `--timing --durations=20`. Record method, setup, teardown and command time separately.
2. Before code edits, obtain fresh exact-plan review of this JIT. After review PASS, make the one test-only fixture change and obtain a fresh exact-head review after validation.
3. Run the target test after the fixture change. Confirm all original behavior assertions remain active, including persisted reload, same-seed repeat, changed room layout with unchanged routes, unchanged profiles under each independent perturbation, and changed names.
4. Mutation-prove the test remains discriminating: temporarily make `make_room_inventory` ignore its supplied seed and verify the test fails at the alternate-layout inequality. Restore and pass. Also temporarily couple the profile RNG to the Faker RNG after its seeding and verify the test fails at profile equality for changed names. Restore and pass.
5. Run the full Django suite with the standard runner, no `--keepdb`, then remeasure the target test using an isolated helper. Report target test duration separately from DB setup/teardown. If the target test does not improve beyond observed noise, revert the fixture change and hand off the evidence-backed no-change result.
6. Run `git diff --check`, compile/static checks required by the repository, and fresh owner-owned GPT-6 Luna/medium exact-head review. Fix/review any findings before one OPEN/DRAFT PR.

## Boundaries

- The final diff may change only the target test fixture and this JIT. Do not commit changes to `world/scenario.py`, `world/room_inventory.py`, models, migrations, CI gates, or any other test. The two temporary source mutations in step 4 are permitted only for falsifiability; restore those files byte-for-byte before the restored test run and final review.
- Do not remove or weaken assertions, share mutable Run state across variants, reuse a test DB with `--keepdb`, or replace end-to-end scenario creation with pure helper assertions.
- Do not access any live Run, API, provider/model or another session's resource. Use only an identity-checked disposable helper DB and remove that exact project immediately after each evidence cycle.
- Do not change the required serial CI gate. The current plan is evidence for a narrow test optimization, not a parallelism policy change.
