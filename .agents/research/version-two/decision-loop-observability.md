# Decision-loop observability study

Status: proposed, offline/read-only evaluation design. This is not an executable JIT plan, a universal loop detector, or authorization to mutate the preserved proof run. The current runtime emits a warning for an exact repeated same-time packet after an applied choice (PR #104); it does not deliver an operator alert, persist a diagnostic state, pause a run, or suppress a decision.

## Question

Can we identify sequences that repeatedly consume provider calls without meaningful progress early enough to help an operator, while retaining legitimate reconsideration and the original decision/event history? The study should recommend observation only, a recoverable pause, or neither. It does not decide that every repeated choice is a bug or authorize automatic suppression.

## Evidence and limits

The first isolated main proof used code `d9c9ad7`, before the current `main@8518898`. It reached logical time 151200 but never settled its final boundary; it remains paused and preserved with one pending decision. A read-only transaction over the full database history counted 2,985 boundaries, 3,676 decisions and 19,484 events. Of those decisions, 3,675 were applied and one remained pending. At the endpoint, 256 adjacent same-owner decisions repeated the same frozen packet (ignoring request ID), selected option and `staff_task_claim_conflict` outcome. The conflicts all came from an off-shift acceptance that the engine offered but validated as scheduled duty. The display API showed only the latest 150 events, which explains the earlier lower count. PR #104 fixes the typed commitment mismatch and adds a non-blocking exact-repeat warning.

Other observed signals need different interpretations:

- There were 89 `task_unavailable` claim conflicts in 26 same-task/time groups, involving distinct choices/actors; these look like concurrent revalidation conflicts, not a repeated same-person packet loop. Confirm from causal traces before generalizing.
- There were 175 `meal_window_closed` failures at half-open close times. This follows the written service-window rule; inspect their person paths and subsequent choices, but do not treat the count alone as a bug.
- There were 1,187 seat-queue joins, 824 wait expiries and 78 served orders. One person had 36 expiries. These repeated attempts advanced simulated time and are a service-flow/retry signal, not the same-time loop above. Earlier paired 24-hour comparisons also had 737-806 expiries; party seating and capacity work remain open.
- Local System One answered 3,515 decisions; 48 choice-limit responses fell back successfully to Jev; 112 singleton decisions were engine-resolved. No other provider retry/failure pattern was established by this audit.

These figures are one failed run on an earlier main revision, not calibrated hotel behavior. A repeated event, boundary, revision or generated ID does not prove progress. A missing linked outcome does not prove no progress.

## What counts as a relevant change

Use three separate layers. Do not collapse them into a yes/no hash:

1. **Presentation:** compare canonical frozen packets, ignoring only the top-level generated request ID. Preserve option order, wording, definitions, evidence/source citations and every other provider-visible field. Record contract ID/version; unsupported versions are incomparable. A presentation match proves identical input, not identical hidden mechanics or lack of effect.
2. **Situation and choice meaning:** for supported versions, describe field-path changes that affect what the owner may choose, what the choice means or can do, or information that could reasonably change preference. This includes needs, conditions, intention, location, duty/break state, activity/interruption, options/targets/duration/commitment/deadline, access, owner offers/invitations/waits, and evidence/understanding source and time. Catalog definitions and provider-visible instructions matter. A source ID can be meaningful provenance and must not be discarded automatically.
3. **Outcome and wakeup:** inspect selected option, typed outcome and supported before/after state. A task claim, activity start, offer response, evidence change, meaningful review, access change or resource claim can be progress even if the next packet looks similar. A conflict event or revision increment alone only shows processing. Missing or incomplete state projection is `unknown`.

Classifications to evaluate are `presentation_identical`, `presentation_changed`, `mechanical_progress_observed`, `no_progress_supported`, `progress_unknown` and `incomparable`. `no_progress_supported` requires a modeled failure plus a checked relevant before/after projection for that action family. Do not infer it from an error event alone. Hidden world changes remain separate from what the person knows.

## Bounded scripted evaluation

Use disposable isolated scripted traces and a read-only analyzer; no provider calls are needed. Do not point it at the preserved proof DB without a separately reviewed access plan. Reproduce the offer mismatch synthetically, include same-request provider retries, successful actions with similar next packets, stale claims, a real state change, changed knowledge/options, A-B-A and multi-person situation cycles, benign same-time exchanges, time-advanced queue retries, restart/re-analysis, missing links and unsupported contracts. Declare each expected classification before analysis.

Compare exact packet repeats with typed repeated-failure and bounded situation-cycle candidates based only on repeated canonical `packet.situation` values separated by a distinct intermediate situation. Selected choices are not part of this signal, and a candidate is not proof of a behavioral cycle. Test thresholds of 2, 3 and 5 occurrences at one logical time and situation-cycle windows of 4 and 10 applied decisions as experiment parameters only. Separate fresh requests from retries of one saved request; count attempts separately. Report detection delay, misses, false alarms, decision/provider counts, simulated-time progress, SQL count/time, wall time and memory at increasing trace sizes. Confirm deterministic results across repeated analyses and restart.

Start by assessing whether task, owner and activity before/after evidence for staff offer acceptance can be reconstructed durably. Where the projection is incomplete, report unknown and identify what evidence would be needed; do not invent prior state from the current row.

## Operator signal and recovery question

Prototype a structured warning containing run, logical time, owner, boundary/decision IDs, signal, count, first/last occurrence, signature version and digest. Include outcome kind or safe task identifier only where authorized. Never log full packets, private knowledge, prompts or credentials. A digest is a correlator, not anonymization. Verify delivery at the configured logging sink and a visible run diagnostic; a logger call by itself is not operator delivery. Decide whether diagnostic state belongs outside world events so it does not change simulation causality.

Separately evaluate a durable, inspectable pause before another provider call. Define atomicity with advance/resolve races, an in-flight provider call, pending boundaries, restart, stale claims and notification loss. Recovery must preserve pending state and prior choices, show why it paused, require an explicit auditable operator action after correction, and avoid accidental paid retries. A pause policy is not selected until false positives and recoverability are measured. The initial study authorizes neither automatic pause nor automatic suppression.

## Exit

Deliver an annotated scenario matrix, reproducible analyzer and manifest, exact source revision, classification rationale, misses/ambiguous cases, bounded cost measurements, proposed signal and privacy policy, and a recommendation on observation, recoverable pause or further investigation. Independent review checks outcome linkage, same-time ordering, privacy, legitimate reconsideration and determinism. Keep the preserved failed run unchanged; any fresh long run follows its own reviewed JIT, isolation and live-monitoring plan.
