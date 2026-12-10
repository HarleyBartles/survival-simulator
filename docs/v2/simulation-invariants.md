# V2 simulation invariants

Status: governing design constraints for v2, adopted 9 December 2026. These describe what the system must protect; they do not claim the current prototype satisfies them. Review them before designing, implementing or reviewing simulation behavior. See the root [AGENTS.md](../../AGENTS.md), [feature map](feature-map.md), and [roadmap](roadmap.md).

## Model behavior

1. **The engine owns mechanics; Jev chooses among eligible options.** The engine determines what can physically happen, when, with what access/resources, and how the world changes. Jev receives a typed, person-centred decision packet and chooses one of the concrete options the engine has established as feasible. Provider output cannot bypass world rules.
2. **Every option has a person-and-situation reason.** Generate options from the active intention, unmet drives/needs, duties, known opportunities, current conditions, observed situation, access and feasible alternatives. An option must have an explainable eligibility reason. Do not offer generic `wait`, `safety`, or `hide` without a grounded purpose or relevant perceived pressure. Do not add a choice just because a later handler knows how to execute it.
3. **Intentions fit state and can be pursued in more than one way.** A broad purpose should respond to the person's profile, pressures and known situation. A concrete activity is a feasible route toward that purpose. Preserve sensible alternatives and competing goals; a scalar influences preference but does not force everyone with that pressure into the same action unless a defined physical constraint requires it.
4. **Actual state and personal knowledge stay separate.** Jev sees what the decision owner has perceived, experienced, inferred under an explicit policy, or learned from a source. Unknown, false, neutral, stale and disputed are distinct. Current understanding is a sourced projection, not world truth; agreement is labelled `consistent`, disagreement remains `disputed`, and only an explicit source-linked correction can supersede a claim. Co-location alone does not guarantee noticing. Passive observation or knowledge change does not automatically require a decision.
5. **People remain individual while sharing a world.** Profiles, histories, needs, traits, relationships, context and pressures can produce different choices. Similar choices are valid when their causes align. Repeatedly identical population behavior is a diagnostic signal to inspect option variety, weights, distributions and shared events, not a quota to inject arbitrary randomness.

## Time, causality and replay

6. **Simulation time is logical time.** It advances according to simulated events and activity rules, never provider latency, database wait or UI polling. Activities progress between boundaries without a Jev call unless a meaningful decision trigger occurs.
7. **Same-time events are complete, ordered and explainable.** Process all due work at the earliest simulated time according to explicit domain phases and stable tie-breaking. Each scheduled item is applied at most once. New consequences cannot alter earlier logical time. All affected actors and decision reasons at the boundary are collected before decisions are frozen; harmless observations do not wake every bystander.
8. **A decision is a frozen boundary.** Persist the state revision, person-specific context, eligible options and causal reasons before provider calls. Provider waits occur outside database transactions. Validate ownership/revision before applying. Persist answers so retries and process restarts cannot duplicate calls or outcomes.
9. **Replay reuses recorded inputs and outcomes.** Record seed, ruleset identity, random outcomes/state needed for continuation, frozen Jev requests and answers, event order and resulting changes. Replay must not call Jev again. A seed alone is not a durable replay artifact across code/runtime changes.

## Efficiency and model quality

10. **Do only decision work that can change.** Schedule or identify meaningful due work and affected people; deduplicate multiple reasons for one person's pending choice. Do not scan, serialize or ask Jev for the entire population at every processing pass without measured need. Keep implementation choices open until representative profiling shows where time and storage go.
11. **Performance is measured against behavior.** Track wall time per simulated time, boundary and wakeup counts, reasons/options/decision and provider counts, retry/wait time, persistence volume/query cost, memory and history growth. Compare successive time windows and representative people/roles. An optimization is accepted only when it preserves the causal, privacy and replay invariants.
12. **Variation is designed and evaluated, not guessed.** Fixed scenario facts remain fixed; seeded profile/history/activity variation is explicit and reproducible. Derive profile/bootstrap randomness from an isolated stream so changing names, relationships or lead-up does not perturb mechanics randomness. Persist generated facts and histories for replay; do not regenerate them from a future Faker or runtime version. Assess distributions and behavior across multiple seeds, including concentration, unmet needs, repeated failures and outcomes. Use parameter sensitivity or distribution comparisons when calibration claims matter; do not infer population behavior from one run.
13. **Every state change has a cause.** Preserve links between initiating event, participants and their observations/reports, decision options, selected choice, engine outcomes and consequences. The UI should make a person's location, intention/activity, destination, relevant pressure and recent causal chain inspectable.

## Vocabulary and implementation discipline

14. **One concept has one canonical meaning.** Scalar/vector names, units, range, direction, update rate, endpoint meaning and effects are defined once in the codex and referenced by code and packet contracts. `0..1` is not automatically probability. Avoid magic strings and duplicated version/ruleset declarations that can drift.
15. **Compose capabilities from shared definitions.** Activities, offerings, conditions, tasks and roles should declare typed requirements, duration, effects, resources, interruption and outcomes. Reuse those building blocks across roles. Add a distinct handler only when semantics genuinely differ; do not grow scattered role/need-specific option switches.
16. **Use a library when it removes real complexity.** Prefer mature, maintained packages for generic scheduling, geometry, validation or analysis when they fit the invariant and have a clear owner. Do not add a dependency for a thin wrapper or keep it because it appeared in the prototype. Compare actual integration cost and behavior before replacing SimPy or adding a framework.

## Review questions

- For each option in the decision packet: which drive, duty, intention, condition or known situation makes it eligible, and which person-specific fact supports it?
- Could a person choose this without learning hidden world state? Are relevant people actually aware of the triggering event?
- Are all same-time due events and affected people included once? Is processing independent of wall-clock provider timing?
- Can a saved request/answer resume safely after interruption and reproduce the same engine outcome without another Jev call?
- Does the change reduce unnecessary work without changing choices or outcomes for the wrong reason?
- Across seeds, do profiles and pressures create credible variation while fixed rules remain stable? Are shared patterns causally explained?
- Can an operator trace a surprising movement or choice through evidence, pressure, eligible options and outcome?
- Did the feature map, JIT plan and ADRs (when architecture changes) get updated to match observed code?

## Research informing these constraints

- SimPy documents event scheduling and logical simulation time; `Environment.peek()` exposes the next event and `step()` advances one scheduled event. Its event ordering includes priority, simulation time and an increasing event identifier, but application-level phases and domain causality remain model responsibilities. [SimPy environments](https://simpy.readthedocs.io/en/stable/topical_guides/environments.html), [SimPy basics](https://simpy.readthedocs.io/en/stable/topical_guides/simpy_basics.html).
- Research on simultaneous events shows that event tie ordering can change a simulation trajectory, including in parallel execution. [Unbiased deterministic total orderings of parallel simulations with simultaneous events](https://arxiv.org/abs/2105.00069).
- Python's `random` documentation describes seed-based repeatability, while warning that most algorithms and seeding behavior can change across Python versions. Store generated history and decision inputs/outcomes, not only the seed. [Python random reproducibility notes](https://docs.python.org/3.12/library/random.html#notes-on-reproducibility).
- ODD (Overview, Design concepts, Details) offers a standard for documenting agent-based/individual-based model purpose, state/scales, scheduling, initialization, inputs and submodels. Use it as a documentation checklist where useful, not as a requirement to force every design into a lengthy template. [USGS ODD 2020 update](https://www.usgs.gov/publications/odd-protocol-describing-agent-based-and-other-simulation-models-a-second-update), [ODD protocol paper](https://www.jasss.org/23/2/7.html).
- Recent ABM parameterization guidance emphasizes aligning model purpose, parameter distributions, validation and sensitivity analysis. This supports multi-seed and sensitivity evaluation for claims about variation; it does not provide universal hotel-specific thresholds. [ABM parameter and sensitivity guidance](https://www.mdpi.com/2305-6703/6/2/24).
