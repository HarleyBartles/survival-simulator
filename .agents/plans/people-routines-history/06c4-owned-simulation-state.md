# 6c.4 Owned simulation state

## Goal

Replace proven-redundant full-world copies in the live simulation path with one exclusively owned mutable working state per run. Keep all Jev request packets, recorded snapshots, checkpoints, replay inputs and cross-run starting states detached from that mutable owner. Preserve the existing event ordering and decisions exactly.

This implements ADR-0013. It does not change persistence technology, Jev's role, the simulation clock or the serialized run contract.

## Evidence and boundary

The 6c.3 evaluator measured a 100-person, 90-second run at 4.779 seconds with repeated copies and 0.642 seconds with the owned-state prototype (170 full-world copy elisions). Decisions, events, outcomes and RNG state matched exactly for that one seed and scripted policy. The prototype's global `__deepcopy__` override is evidence for the seam, not the production implementation. The work must locate each hot copy and mutation boundary in the real engine and replace implicit suppression with an explicit ownership contract.

Post-PR-31 JIT profile: seed 61308, 100 people, 90 simulated seconds, `food=1`, and `calm_hotel_choice` produced the same 21 boundaries, 208 decisions and 634 events. A diagnostic `cProfile` run took 22.19 seconds under instrumentation; generic `deepcopy` consumed 20.93 cumulative seconds (94% of profiled time) across 29,854 primitive calls / 14.24 million recursive calls. The same workload without profiling was previously measured at 4.779 seconds, so the instrumented wall time is not a performance comparison. The hot full-state copy call sites include `cancel_invalid_family_travel_requests` once per moment (21), `resolve_decisions_v4` once per moment (21), `start_leg` during 73 person transitions, `advance_v4` and `_advance_without_routine` once per moment (21 each), `advance_world` once per elapsed boundary, and family-request transitions. `prepare_moment` separately clones the committed checkpoint before freezing requests; that copy establishes the durable moment boundary and remains required. Per-person perception, options and event payloads contain smaller intentional copies. The production engine preserves its pure functional API for ordinary dictionaries while an explicitly owned root uses a named transition-copy operation to mutate only within one run. The ORM-loaded moment snapshot is detached from its persisted JSON value, but replay and direct domain callers retain the default non-mutating path.

Initial post-implementation check: the same 90-second workload completed in 4.531 seconds on the snapshot path and 0.641 seconds on the owned path, with 170 transition-copy elisions and exact decisions/events/outcomes/RNG parity. This is one local run, not the 30-minute repeatable adoption gate. The exact-state contract test exposed and now covers a prototype defect: in-place mutation made `evolve_moment_v4` compare the updated time against the same root and record a false same-time boundary. The engine now captures the boundary time/count before applying answers and freezes owner-mode offered options before shared state changes.

## Constraints

- Start every run from an isolated clone of its input. No live run may retain or mutate caller-owned scenario data or another run's state.
- A run has one state writer. It may mutate only the live state it owns. Concurrent Jev requests receive detached, immutable packets all built from the same pre-application boundary.
- Store Jev answers independently of the live state. Wait for the full valid batch, then apply answers in the engine's existing stable request order. Provider latency does not advance game time.
- Persisted events, checkpoints, replay records, UI/API projections and fork starting points must remain detached from subsequent live mutations. Replay consumes recorded packets, answers and randomness without Jev calls.
- Keep full copying where a real ownership boundary requires it. Do not replace every `deepcopy` mechanically or add mutable aliasing to convenience.
- Keep the production MySQL schema, event store and worker queue unchanged. The 6c.3 prototypes remain evaluator-only.

## Implementation plan

### Task 1: Audit the production copy and ownership path

- [x] **Audit the copy path.** Profile the representative run and identify each full-world copy, its caller, which objects it protects and whether the receiver mutates the result. Trace the request path through `prepare_moment`, the worker's frozen provider wave, `evolve_moment_v13`, `evolve_moment_v4`, v8 family travel and v4 movement/advance helpers. Separate the input clone, frozen database snapshots, persisted outputs and individual entity/payload copies from redundant in-run full-state clones. Record the measured call counts and ownership contract beside the state entrypoint. Refresh this audit against the post-PR-31 code before implementing.

### Task 2: Prove snapshot, batch and isolation boundaries

- [x] **Prove the boundaries before removing copies.** Add behavior tests that establish the current snapshot and decision contracts, then demonstrate those tests fail if packets or recorded outputs alias mutable state. Cover the existing concurrent frozen decision wave, opposite answer arrival order, stable application order, same-resource contention and seeded output. Test inputs are grounded in existing hotel behavior; temporarily removing the functional state clones and reversing application order each made the corresponding test fail before restoring the implementation. Cross-run owner isolation is tested with the owned-state operation in Task 3.

### Task 3: Implement explicit owned-state operations

- [x] **Implement explicit owned-state operations.** Replace only the measured full-world copies that occur inside the sequential run owner. Use named clone/freeze/snapshot operations at actual isolation boundaries; do not rely on a type-wide `__deepcopy__` override in production. Prove two owners cloned from the same nested starting state cannot affect each other or the source. Preserve ordinary copy behavior for nested values when they cross a boundary. Keep the change inside the current production simulation path and retain full copies for database JSON snapshots, replay/fork roots, persisted events/checkpoints and Jev packets where required.

### Task 4: Preserve the frozen decision wave and deterministic application

- [x] **Preserve the frozen decision wave.** Ensure every person request and offered option is fully materialized before provider work starts and does not change if live state later mutates. Apply answers only after the complete batch is valid, in stable engine order. Verify result-to-person mapping is independent of answer completion order and that two decisions competing for one resource see the same pre-application state while resolution remains deterministic.

### Task 5: Preserve persistence, restart and replay

- [x] **Preserve persistence and replay.** Keep event capture, checkpoint serialization and run-fork state detached. Stop/restart at an open and a committed boundary, replay using persisted decisions and RNG, and compare with an uninterrupted baseline. Prove persisted packets/events/checkpoints remain unchanged after later state mutation and no provider call repeats during replay.

### Task 6: Compare and close out

- [x] **Compare the paths and validate behavior.** Run three repeated 100-person, seed-61308, 30-minute scripted comparisons against the existing snapshot path. Report median wall time, full-world copies, peak Python memory, decision/event counts and exact outcome/RNG parity. Recheck the initial 90-second case. Keep the long evaluator opt-in under the `integration` pytest marker and out of the regular suite. The owned path was 7.95x faster at the median with exact decision/event/outcome/RNG parity; details are in the adoption-gate results below.
- [x] **Run focused checks after storage changes.** With the moved Docker database restored, run the focused ownership, worker/replay, retention, lifecycle and API selection; confirm Compose configuration, migration state and `git diff --check`. After terminal-transition retention and cleanup-failure fixes, 64 tests passed in 54.95 seconds; migration and Compose checks passed.
- [ ] **Commit and close out.** Run the repository pre-commit gate at commit time; update the roadmap/plan statuses and create the iteration PR after the gate passes. Obtain the required fresh exact-head review before merge.

## Falsifiable verification

- Prove a packet is detached by mutating the owned world after the frozen batch is built; the packet's context and options must remain byte-for-byte unchanged. Temporarily remove the detach/freeze operation and show the assertion fails.
- Prove two people at the same boundary see the same pre-application shared-resource state even when one returned answer would consume that resource. Reverse mocked answer completion order and verify the same stable application order and seeded result.
- Prove two runs made from the same setup do not share nested mutable people, activity, relationship, observation or work-schedule objects. Mutating one run must leave the other and the setup unchanged.
- Prove a persisted event/checkpoint remains unchanged after later live mutation, and a restarted/replayed run uses the recorded answer without invoking the decision provider again.
- Compare full ordered decision, event, causal-link, activity/task outcome, relationship and RNG data against the snapshot implementation; do not rely on counts alone.
- Keep the existing caller-input preservation check and add a genuinely independent cross-trial isolation check. Do not test implementation shape or only assert that a helper was called.
- The production path must show a measurable reduction in full-world copies and a repeatable median runtime improvement beyond normal run variance. If correctness parity fails, or the measured improvement disappears at 30 minutes, retain the snapshot path and report the specific boundary that needs redesign.

## Acceptance

- Each live run owns its working state and cannot mutate a caller, sibling run, frozen decision packet or persisted snapshot.
- Simultaneous decisions use one frozen context; answer timing does not change mapping, application order, RNG behavior or same-time physical outcomes.
- Recovery and replay reproduce the uninterrupted run without repeating Jev calls or applying an outcome twice.
- The 30-minute, 100-person comparison demonstrates exact behavior parity and a repeatable improvement in full-world copy count and wall time.
- Existing API, playback and recorded-run behavior stays compatible within the current snapshot version. If ownership changes the persisted representation or replay contract, stop and write the required ADR/design revision before merging.

## Follow-on

After this plan merges, write the JIT 6c.5 plan against the resulting engine. That plan will implement and measure an incrementally maintained future-work queue, affected-person wakeups and cancellation generations against the scan path. It will also fix the passive-observation mismatch exposed by 6c.3, using ADR-0012 as the contract: a person may retain a passive notice in history without putting it in the pending-interruption queue, interrupting rest/travel or waking Jev. First inventory all observation writers; keep urgent danger, changed concerns and explicit wait-condition fulfillment decision-relevant. Do not convert a broad `bool(pending_observations)` into another broad condition.

## 30-minute adoption gate results

Seed 61308, 100 people, calm hotel default resources, 1,800 simulated seconds, `calm_hotel_choice`, event-driven model. Each mode was run three times without memory instrumentation:

| Mode | Wall seconds (three runs) | Median | Full-world transition copies | Boundaries | Decisions | Events |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Snapshot | 8.340, 8.600, 8.566 | 8.566 | 214 | 24 | 181 | 735 |
| Owned | 1.096, 1.025, 1.078 | 1.078 | 0 (214 elisions) | 24 | 181 | 735 |

The owned path was 7.95x faster at the median. Ordered decisions, events, outcomes and final RNG state matched exactly. A separate call-site instrumented run measured 214 full-world transition copies in snapshot mode and 214 copy elisions with zero full-world copies in owned mode; its one-run wall times (9.205s and 1.191s) were consistent with the three-run medians. A single run under `tracemalloc` measured peak Python allocations of 40,579,112 bytes (snapshot) and 13,131,274 bytes (owned). Those instrumented timings (48.098s and 11.689s) are not part of the wall-time comparison. The initial 90-second scenario was rechecked earlier at 4.531s snapshot and 0.641s owned, with 21 boundaries, 208 decisions, 634 events, 170 elisions and exact parity. The final changed-path checks with MySQL restored passed: 64 tests in 54.95 seconds, plus Compose validation, migration check and whitespace check. Task 6 remains open for the commit-time gate, exact-head review and merge.
