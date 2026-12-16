# Stage 7 slice: Offline decision-loop observability study

**Goal:** Measure how candidate repeat and situation-cycle signals distinguish unchanged presentation, observed progress, supported no-progress cases and uncertainty, without changing decisions or touching any simulation run.

**Base:** `origin/main@8e9e689f4441b2e3cadd023ce93197e4d8e95559` (PR #132 bounded person-history reads; PR #123/#124 fallback diagnostics, PR #126 roadmap sync, Stage 1 PR #134 schedules/observation windows, PR #135 status closeout, PR #136 shifted-dinner JIT/roadmap pointer, PR #137 Stage 2 offer-plan correction, PR #138 Stage 1 dinner-plan status, and PR #139 provider-call gating are included).

**Upstream refresh:** This branch was merged with current main after PR #139. PR #134 introduced persisted run schedules and observation windows in `world/services.py`/`world/engine.py`; PRs #135-#139 updated roadmap/JIT status and Stage 1 provider-call gates only. These later updates do not alter the study's source boundary. A read-only check confirms `_decision_packet_fingerprint` and its warning call remain semantically unchanged. This study remains provider-free and does not touch those simulation paths.

**Design:** [Decision-loop observability study](../../research/version-two/decision-loop-observability.md). This plan turns its bounded scripted evaluation into an executable, offline-only study. It is not a runtime alert, pause, retry, suppression or tuning change.

## Question and scope

The current runtime warns when a newly frozen same-time packet has a matching canonical fingerprint to the prior applied packet for that person. That signal detects identical presentation after an applied choice, not absence of mechanical progress. A previous failed main-proof run was summarized as 256 adjacent same-owner exact-packet repeats with a repeated task-claim conflict. That historical aggregate motivates the study only; this work will not access or reconstruct that run's database or person-level trace.

Build a deterministic, pure-Python analyzer and frozen scenario matrix from explicitly **constructed** trace cases. The analyzer may identify presentation matches, repeated selected-choice/outcome patterns, situation-cycle candidates based only on canonical `packet.situation` values, and observable typed state/outcome changes. The situation-cycle signal does not compare selected choices and does not prove a behavioral cycle. It must return `progress_unknown` when required outcome or before/after evidence is absent. It may return `no_progress_supported` only for an applied decision with a recognized typed failure outcome and a declared action-family projection whose relevant before/after values are both present and equal, and whose completeness contract is source-audited. Projection versions must be exact integers (booleans do not count); the action-family/version completeness contract lists every persisted field required to cover the effects relevant to that classification. The code-audited registry is separate from case input: a fixture cannot declare itself complete by setting a boolean. If source review cannot establish an exhaustive relevant-effect set, do not register that action family; its cases remain `progress_unknown`. Every case must carry a nonempty, valid expected rubric or the analyzer must reject the manifest; missing expectations must never appear as passes. Do not infer no progress from a repeated hash, error event, revision increment, or missing event link.

Compare exact packet repeat candidates with typed repeated-failure and bounded situation-cycle candidates. Exercise threshold parameters 2, 3 and 5 at one logical time and situation-cycle windows 4 and 10 applied decisions as study variables only. Separate one saved request's provider attempts from distinct decisions. The study recommends whether the signal warrants later operator presentation, more evidence, or no alert. It does not select a production threshold.

## Non-goals and safety

- No runtime alert delivery, logger changes, persistent diagnostic state, run pause, decision suppression, retry, migration, or API/UI change.
- No provider, Ollama, Jev, simulation runner, database, preserved run, private person history, or shared resource access.
- Do not claim the constructed matrix estimates false-positive rates or hotel population behavior.
- Do not treat generated IDs, boundary/revision increments, or event counts as proof of meaningful progress.
- Keep simulated-time progress separate from wall time and provider-attempt counts.
- Keep person identity out of constructed fixtures; use stable opaque actor labels local to each trace. Mark every scenario `constructed` in the manifest and report.
- The Stage 1 docs closeout merged in PR #135 at `main@cffbe4b`. A separate focused Stage 7 docs update may record bounded-history delivery and this study's disposition; keep it confined to Stage 7 rows and coordinate any overlap before editing.

## Current code facts to preserve

- `world/services.py::_decision_packet_fingerprint` removes only the top-level generated request ID before hashing provider-visible packet content.
- `freeze_decisions` currently emits a warning for an identical same-person/same-logical-time packet after an applied decision. It does not prove an outcome or suppress the new decision.
- `DecisionRequest` stores the frozen packet, answer, provider evidence and boundary; `WorldEvent` carries typed causal event links and opaque payloads. A study input may contain only explicitly selected fields needed for the declared comparison, not unrestricted packets/person details.
- The read-only audit found action effects distributed across decision status/answer, typed domain records, activities, world events and person/task state; no real runtime action family currently has an established exhaustive relevant-effect projection in this study. Therefore the completeness registry in this slice contains only an explicitly constructed closed-world test contract. No real-run or real-action case may be classified `no_progress_supported` by this analyzer.
- `.agents/research/version-two/decision-loop-observability.md` defines presentation, choice meaning, outcome/wakeup and uncertainty as separate layers. Preserve those distinctions.

## Files and responsibilities

- `tools/decision_loop_observability.py`: pure normalization, comparison and candidate-signal functions over an explicit versioned trace schema. No Django imports, filesystem reads, DB access, logging, provider calls or simulation hooks.
- `tools/test_decision_loop_observability.py`: standard-library `unittest` coverage for each constructed scenario, missing/unsupported evidence, rejected missing rubrics and malformed progress markers, non-applied decisions, missing or unregistered failure kinds, boolean projection versions, deterministic output, actor/request separation and repeat/situation-cycle thresholds. Tests must fail under targeted mutations, not merely restate current outputs.
- `tools/decision_loop_study_cases.json`: small frozen, constructed-only manifest with per-case provenance label, expected comparisons, declared relevant action-family projection and expected unknowns. Keep packet snippets minimal and synthetic.
- `tools/run_decision_loop_study.py`: explicit offline entrypoint that validates the manifest schema, runs candidate parameter sweeps, prints bounded JSON/Markdown results, and optionally reports wall time and `tracemalloc` peak for the declared fixture sizes. It must not import Django or discover files beyond the supplied manifest.
- Scratch result packet: `Z:\_agent-scratch\survival-simulator\stage7-decision-loop-study\`. Preserve command, commit, manifest SHA, outputs and review notes there; do not commit generated result receipts.
- No production source files are in scope. If useful analysis cannot be implemented without adding an unreviewed outcome projection to runtime persistence, stop and report the evidence gap instead of expanding scope.

## Frozen scenario matrix

At minimum, declare and test:

1. **Constructed repeated failure:** identical supported packet, same logical time, same owner label, same selected choice, typed failed outcome on an applied decision, and an action-family-relevant before/after projection that is unchanged. Candidate thresholds are observable. Only a case bound to a code-audited action-family/version completeness contract with every required field present may classify `no_progress_supported`. If no real runtime action family passes the source audit, no real-family case may receive this classification.
2. **Constructed repeated presentation with progress:** same packet and choice, but a typed task claim or activity start is recorded. The classification must preserve progress despite presentation identity.
3. **Constructed time-advanced service retry:** similar choice/outcome across different logical times with a queue timeout/expiry; this must not count as a same-time loop.
4. **Constructed saved-request provider retry:** multiple provider attempts on one request are attempt counts, not multiple applied decisions or a situation-cycle candidate.
5. **Constructed A-B-A situation cycle:** the canonical `packet.situation` values return to A after an intervening B. Use three different selected choices across the sequence and assert a situation-cycle candidate, proving the signal is choice-independent; report `progress_unknown` unless the required action-family evidence is supplied.
6. **Constructed legitimate reconsideration:** same owner changes location, need, activity, option meaning or source-linked evidence while packet presentation changes; do not label it as an exact-presentation loop.
7. **Constructed missing/incomplete outcome:** repeated packet and conflict signal without enough before/after state. It must remain `progress_unknown`, not `no_progress_supported`.
8. **Constructed unsupported contract:** classify as `incomparable`, never normalize across unknown packet versions.
9. **Constructed actor separation:** the same presentation/choice by two owners must not form one owner's repeated sequence.
10. **Constructed incomplete projection:** a repeated failure has one unchanged field but omits another field required by the registered completeness contract; it must remain `progress_unknown`.
11. **Constructed stale-claim recovery:** retry/reclaim activity on one saved request is separate from a new applied decision. Without a complete action-family projection, report the stale-claim result as unknown even if the provider attempt count rises.
12. **Constructed benign same-time exchange:** multiple owners make different choices at the same logical time; they must not be joined into a repeated-owner signal.
13. **Constructed multi-person A-B-A pattern:** situation labels span multiple owners and must not be combined into one owner's situation-cycle candidate or classified `no_progress_supported`.
14. **Constructed restart/re-analysis:** analyze the same frozen matrix before and after a fresh process, then compare canonical output hashes. Identical output is required; this is analyzer determinism, not simulation restart recovery.
15. **Constructed threshold ladder:** one owner has at least five same-time decision occurrences with the same exact packet and typed failure, counting the first occurrence toward the total. Assert the candidate first appears at occurrence 2, the next at occurrence 3, and the fifth at occurrence 5 for both exact-presentation and typed-failure signals.
16. **Constructed long situation cycle:** one owner's situation returns after four intervening applied decisions. The candidate must be absent from the four-decision window and present in the ten-decision window.
17. **Constructed stationary repetition:** identical situation labels with repeated packet/failure signals count as repeats but must not be labeled a situation-cycle candidate because no distinct intermediate situation occurred.

The Run 2 aggregate in the design document is a separate `observed-summary` context row only. It is not an analyzer fixture, ground-truth label, per-person trace or false-positive denominator.

## JIT tasks and gates

1. **Exact source audit:** verify the current fingerprint, decision/outcome links and supported action-family fields against this base. If the design's projections cannot be derived from the selected fields, revise the plan before coding; do not guess.
2. **Independent plan review:** request a fresh read-only GPT-6 Luna review against the exact base, checking false no-progress classifications, scenario coverage, determinism and absence of runtime/DB/provider paths. Resolve all actionable findings before implementation.
3. **Test-first fixtures:** freeze the constructed matrix and manifest. Prove at least the closed-contract no-progress, progress-observed, incomplete-projection, missing-evidence, actor-separation, non-applied outcome, untyped failure, boolean version, missing-rubric and malformed-progress-marker tests fail when their evidence boundary is deliberately broken, then restore the mutations.
4. **Pure analyzer:** implement only the functions and command listed above. Preserve exact packet semantics except removal of the documented generated request identifier. Keep packet contract versions explicit and unsupported versions incomparable. Validate every progress marker as a string before allow-list membership. Run its tests with `python -m unittest tools.test_decision_loop_observability`; do not invoke Django or a worktree database.
5. **Candidate sweeps:** run thresholds 2/3/5 and situation-cycle windows 4/10 over every frozen case. Report signal candidates, expected-versus-produced classification, detection point, false flags inside this authored matrix, and parameters that cannot distinguish progress. State that situation-cycle candidates compare canonical `packet.situation` values and do not use selected choices. Report no sensitivity/generalization claim.
6. **Iteration gate:** independently inspect each output blind to expected labels. The first matrix pass revealed that stationary repetition was being counted as a situation cycle; the analyzer now requires a distinct intermediate situation and the old condition failed with ten false pairs. Blind report reviews found unclear counts, missing window detail/classifications, the legitimate-reconsideration false typed-failure candidate, and missing stationarity evidence; the report now addresses these, shows all 17 cases and states that situation cycles compare only canonical `packet.situation`, not choices. Exact-head code review found non-applied/untyped outcomes and boolean versions could reach no-progress, missing rubrics could appear to pass, the cycle label overstated what its signature compares, malformed progress markers raised `TypeError`, and the A-B-A fixture could not prove choice independence. The analyzer/tests now require applied decisions, an allow-listed typed failure, exact integer versions, a nonempty rubric, string progress markers, explicit situation-cycle naming and three distinct choices in the A-B-A fixture. Mutation proofs confirmed removing the applied-state, typed-kind, boolean-version, missing-rubric, marker-type and choice-independence guards makes their tests fail; all changes were restored. Schema tightening also caught a benchmark fixture missing its rubric; it was corrected and the suite/benchmark rerun. Rerun the entire frozen suite after every reporting/rubric/code revision. Preserve each iteration's diff/output in scratch; do not overwrite prior evidence.
7. **Cost/determinism gate:** repeat analysis from a fresh process and compare canonical output hashes. Measure declared 1k/10k trace sizes only if they can be generated from the same constructed schema without database setup. Report runtime and peak Python allocation as local fixture measurements, not production performance.
8. **Closeout:** deliver the executable, tests, manifest and a plain-English recommendation with failure cases and limitations. Obtain a fresh independent exact-head source review, required repository checks and focused PR into `main`. Stage 1's docs boundary cleared in PR #135; record only Stage 7 scope/status changes in a separate, coordinated docs PR.

## Acceptance

- The analyzer is pure and deterministic and has no runtime integration.
- Every fixture is visibly labeled `constructed`; the real historical Run 2 aggregate is not misrepresented as a trace.
- Presentation identity, choice/outcome repetition, and progress classification remain separate outputs.
- `no_progress_supported` requires an applied decision, recognized typed failure, exact integer version, code-audited completeness contract and all declared fields. Non-applied decisions, missing/untyped or unsupported failure kinds, incomplete evidence and boolean versions stay unknown; unsupported packet contracts stay incomparable; owner/request separation is preserved.
- Every case has a nonempty validated expected rubric; missing expectations cannot be reported as a pass.
- The manifest and emitted results explain all seventeen required cases and all candidate parameters; the threshold ladder reaches 2/3/5, the long situation cycle distinguishes windows 4/10, stationary repetition is excluded from situation-cycle candidates, and an A-B-A fixture with three distinct choices proves the situation signal does not require a repeated choice.
- Test-first mutations demonstrate the key safeguards are reachable and can fail.
- No DB/run/provider/shared resource was accessed; no generated result receipt is committed.
- Malformed progress markers are rejected as schema errors rather than raising implementation exceptions.
- Independent exact-head review is green and required checks pass before merge.

## Explicit stop conditions

Stop the implementation and report the gap if a result requires a new runtime persistence projection, reading the preserved Run 2 database, an untyped hidden-state assumption, or an operator alert policy that the constructed study cannot evaluate. Any such follow-up gets its own Stage 7 JIT.
