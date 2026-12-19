---
name: simulation-modeling
description: Use when designing, implementing, reviewing, profiling, or explaining Survival Simulator world rules, individual profiles, drives, scalar/vector meanings, bootstrap variation, recurring schedules, perceptions, Jev options, activities, event ordering, causality, replay, or simulation evaluation. Read before changing model behavior; not for ordinary UI styling or unrelated repository work.
---

# Simulation modeling

When a design question is open, use the [simulation design principles](../../design-principles.md) as a decision rubric. Read [V2 simulation invariants](../../../docs/v2/simulation-invariants.md) next; they are the governing design constraints. Then inspect the current [feature map](../../roadmaps/version-two/feature-map.md), roadmap stage and JIT plan, and relevant code for matching precedent. Precedent informs consistency but does not override current user direction or governing invariants. Use [ADR workflow](../adr-workflow/SKILL.md) for durable architecture choices.

When accepted direction or implementation evidence materially changes the design rubric, update or retire the affected principle in the same reviewed planning/ADR/roadmap slice. Keep detailed contracts in ADRs and invariants; do not preserve a principle that now points agents toward a superseded architecture.

## Model a behavior change

1. State the person's decision trigger in terms of their own profile, drive, intention, condition, knowledge or observed situation.
2. Describe how the engine derives feasible options and why each is eligible. Name the fact that suppresses an option when its premise is absent.
3. State what Jev receives and selects, then what deterministic mechanics/time/resource rules execute and record.
4. Identify events at the same simulated time, stable order, affected people, passive observers and causal links. Do not turn every observation into a decision.
5. Explain seed-controlled variation, fixed scenario inputs and what must be recorded for replay. Evaluate population patterns across runs when claiming diversity or calibration.
6. Measure efficiency at the affected work and provider boundary. Keep wall-clock latency separate from simulation time. Avoid adding a library until its responsibility and integration value are concrete.
7. Update the feature map from code and observed behavior. Refresh the roadmap and plan just in time. Add or supersede an ADR when the durable architecture changes.
8. When an outcome should inform a later choice, state how the owner experiences or learns it and how a bounded, source-linked summary reaches that owner's later decision packet while it remains relevant. A global timeline entry alone is not personal memory. Keep source facts, personal observations and interpretations distinct; do not infer bystander exposure or private experience.

Do not use arbitrary random choice as a substitute for a missing profile or cause. Do not add options through scattered special cases when a shared typed definition can express their requirements, effects and outcomes. Keep unknown distinct from false, neutral, stale and disputed.

## Check state, activity and resources

Use the relevant contract in [simulation invariants](../../../docs/v2/simulation-invariants.md), the domain design documents, and accepted ADRs rather than copying their rules into this skill. For each behavior, check:

- The option's person-specific reason, concrete prerequisites, and the source that establishes them.
- The activity's duration, effects, resource claims, interruption and terminal outcomes.
- The same-time ordering, affected actors, causal links, replay path and resource release.
- Which people actually experienced or learned each fact, and what should remain unknown.
- Whether the behavior belongs in live simulation, bootstrap, or both.

For staff duties and reporting, follow the typed job catalog and [AGENTS.md](../../../AGENTS.md), plus the applicable staff ADRs. Do not copy job, access, authority, duty, or task-acceptance rules into a new per-role loop.

## Run meaningful long simulations

Once local System One is integrated, use real local provider calls for representative long-run behavior and separately run scripted decisions when isolating engine and persistence performance. Select the simulated-time target to answer the stage's question, including a full day and overnight for cutover acceptance. Estimate wall time from observed throughput and allow sufficient margin for changing decision waves; let a progressing run continue to its target rather than repeatedly restarting it at an arbitrary short limit.

Monitor simulated-time progress, provider identity, calls, fallback, errors, retries, decision reasons, repeated choices, engine and database time, and storage. Investigate an apparent stall or unexplained degradation while preserving the run and partial evidence. Report the actual endpoint and cause if a run cannot finish; an elapsed wall-clock limit alone does not establish behavior or failure. Inspect representative people and roles across time, including their options, activities and outcomes. Keep scripted results distinct from local-provider behavior, and report any hosted fallback and its usage.

## Reference patterns and their limits

Consult the sources relevant to the problem being designed. Identify the pattern and its limits, and check it against the simulation invariants and current implementation. These are inspirations, not claims that our engine implements their algorithms.

| Problem | Reference and useful pattern | Limit |
| --- | --- | --- |
| Goals, feasible actions, replanning and perception | [F.E.A.R.: Three States and a Plan](https://www.gamedevs.org/uploads/three-states-plan-ai-of-fear.pdf) and [agent architecture](https://static.hlt.bme.hu/semantics/external/pages/GOAP/alumni.media.mit.edu/_jorkin/aiide05OrkinJ.pdf): actions have preconditions and effects; sensors update working memory and significant changes prompt reconsideration. | Its GOAP planner searches action sequences. Our engine generates feasible options for System One or Jev to choose; do not assume those approaches are identical. Some in-game dialogue gives an impression of communication without modeling it. |
| Seeded history and inspection | [Dwarf Fortress world generation](https://dwarffortresswiki.org/index.php/World_generation) and [Legends](https://dwarffortresswiki.org/index.php/DF2014%3ALegends): simulated history and an interface for exploring its people and events. | Use appropriate abstraction for bootstrap; a generated history is not evidence of a fully simulated past. |
| Compact generated history | [Caves of Qud: Procedurally Generating History](https://www.gdcvault.com/play/1024990/Procedurally-Generating-History-in-Caves): compare generating connected historical events with simulating every detail. | Distinguish generated historical claims from events actually produced by our bootstrap. |
| Needs and environmental offerings | [SimSim, a Sims-inspired platform](https://arxiv.org/abs/2008.11258): environmental objects can provide activities that satisfy needs. | Our choices must also respect knowledge, access, schedules, pressure and causal history. |
| Drives, action outcomes and experience | [Creatures: Entertainment Software Agents with Artificial Life](https://www.cp.eng.chula.ac.th/~vishnu/gameResearch/AI/creatures.pdf): drive changes and state-dependent feedback can connect an agent's experience with later behavior. | This artificial-life system uses neural and biochemical mechanisms; it is inspiration, not a requirement to add neural networks, reinforcement learning or a human psychology model. Preserve typed state, explicit mechanics, personal knowledge and causal evidence. |
| Routine, interruptions and witnessed experience | [Shadows of Doubt: Simulating a City](https://www.moddb.com/games/shadows-of-doubt/news/shadows-of-doubt-devblog-8-simulating-a-city) and [developer interview](https://offtheshelfmedia.com/2026/04/07/case-closed-an-interview-with-cole-jefferies-founder-of-colepowered-games/comment-page-1/): routine activity can coexist with situation-triggered deviation and witnessed events. | The blog describes development-stage behavior and implementation limits; the interview says routine and reactive citizen behaviors can conflict. Treat both as design reflection, not proof of a transferable architecture or performance. Exposure is not attention; keep source facts, witness reports and belief distinct. |
| Discovering and executing work | [RimWorld job system reference](https://github.com/Dev-Jahn/rimworld-modding-reference/blob/main/03-gameplay-systems/job-system.md): separate work discovery from jobs and their execution steps. | This is a community reference; verify implementation details against the relevant game version. |
| Competing drives and performance | [Building a Better Centaur](https://www.gdcvault.com/play/1021848/Building-a-Better-Centaur-AI): modular utility-based decisions and influence maps at scale. | Evaluate curves and tradeoffs against our own runs. Eligibility remains engine-owned and provider choice remains explicit; do not assume the published performance transfers. |
| Relationships and repeated encounters | [Helping Players Hate (or Love) Their Nemesis](https://www.youtube.com/watch?v=p3ShGfJkLcU): encounters and character continuity can give later interactions meaning. | Treat it as presentation and relationship design inspiration, not proof of a particular memory or social simulation. |
| Character histories and story inspection | [Crusader Kings III: the vision](https://forum.paradoxplaza.com/forum/developer-diary/ck3-dev-diary-0-the-vision.1265472/): character focus and player stories. | Authored events and emergent simulation may coexist; identify the source of each outcome. |
| Sound and infected behavior | [Project Zomboid sound behavior demonstration](https://www.youtube.com/results?search_query=Project+Zomboid+zombie+sound+range+mechanics): examine how sound can attract infected and alter danger. | Search results and demonstrations can vary by game version. Verify a specific source before citing mechanics; tune our hearing rules independently. |
| Personal memory and retrieval | [Generative Agents](https://arxiv.org/abs/2304.03442): explore experiences, retrieval and reflection in a small sandbox. | A 25-agent research system does not prove our provider costs, accuracy or scale; keep privacy and source provenance explicit. |

## Keep bootstrap aligned with live schedules

Whenever a behavior is added or changed that normally occurs during the live simulation, inspect whether it belongs in the pre-live bootstrap too. Recurring schedules, shift handoffs, meals, work routines, travel, arrivals, departures and other ordinary activities should have a fast, deterministic bootstrap analogue when they can happen before cutover. Bootstrap runs without Jev and uses isolated per-person seeded rolls to create broad, varied histories; it should preserve the live rule meanings, eligibility, pressure effects, conditions and causal sequence without replaying every live decision.

- Start with the authoritative schedule/catalog and scenario times. Derive bootstrap transitions from the same definitions used by live simulation; do not duplicate schedule times or create a second ruleset in scattered conditionals.
- Model the time span on both sides of cutover, including a schedule already underway at bootstrap start, off-site periods, storm or other scenario transitions, arrival before cutover, and whether the person is on or off duty at handoff.
- Preserve fixed scenario facts while using the seed for person-specific timing, routine choices and outcomes. The same seed and ruleset must reproduce the same bootstrap state and event history; different seeds should vary where variation is intended.
- Record generated activities and transitions with times, locations, causal links and state effects. At handoff, validate that needs, conditions, intentions, location and active schedules agree with the recorded history and the live engine's rules.
- Add focused boundary tests plus multiple-seed population checks for replay, meaningful variation, transition timing, arrival/wetness and plausible handoff. Do not claim distribution calibration from seed variation alone.
- If a behavior is intentionally live-only, document why bootstrap does not apply it and what state is established instead.

## Model staff organization

- Use the canonical typed job catalog for job identity and derive display title and department from it. Do not introduce free-text role labels or duplicate department fields.
- Store one direct supervisor relationship for organizational structure. Validate that reporting stays within one run, has no self-link or cycle, and matches the declared scenario hierarchy.
- A person's packet may identify their own job and direct supervisor. A narrowly scoped supervisor decision about due work may include only the direct reports targeted by feasible offer choices, with stable identity/job and task facts needed to offer; do not include unrelated reports or send coworkers' live location, activity, needs, health or private observations. A recipient sees only their own offer and its task facts.
- Keep job identity and reporting separate from social trust, room access, location knowledge, task acceptance and voluntary decisions. Reporting lines alone do not wake anyone or force an action.
- Read [ADR-0010](../../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0015](../../../docs/decisions/0015-explicit-staff-reporting-and-role-work.md), and its successor [ADR-0030](../../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md) before changing staff duties or reporting behavior.
- A staff duty is an opportunity generated from a typed work definition and a due task occurrence. A job title alone never creates a duty choice. Once real demand creates eligible work during a person's active shift, that work is an active role obligation, not an indefinitely optional activity; scheduled breaks and off-shift time are not active duty capacity. Keep due work visible at review boundaries even when another activity is open, and wake the worker when a break closes so existing work is reconsidered. Preserve the owner's role eligibility, target knowledge/reachability, access and other prerequisites. While suitable work is due, only activities whose typed `may_precede_due_work` policy allows it remain eligible; each must create a bounded meaningful pressure or safety change, and duty is reconsidered at its completion. For example, water clears thirst and shelter reduces perceived danger. Do not infer permission from an activity name or add generic deferral timers. When no work is due, on-duty people may do pressure-backed personal activities. Off-duty people have no duty obligation, but qualified staff who are physically present may choose to volunteer for actual outstanding work; show volunteering as optional and distinct from duty. Acceptance establishes recorded ownership, while SimPy and the engine carry out time and outcomes. Reuse this path across roles instead of adding per-role behavior loops.
- Present due work alongside relevant personal needs in the same frozen, person-centred decision, with only the owner's own role and relevant task facts. If the person accepts work while another activity is open, define which activity states can be interrupted, how remaining time and resource ownership are preserved, and which states make the work option infeasible. Never start overlapping activities for one person. Do not add a generic normalized duty pressure unless its meaning and evidence are specified. Deferral needs a scheduled review and a finite, observable escalation or reassignment policy so calm service does not remain unperformed forever. Do not force work solely from job title or erase personal needs with an automatic schedule. Distinguish interruption handling from the rule that causes an interruption, and failure states from a modeled failure condition.
