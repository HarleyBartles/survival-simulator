# People, routines and history roadmap

## Aim

Give each person a coherent life and situation that make their choices meaningful. The engine maintains physical state, time, activities and what each person knows. It offers feasible typed choices; Jev chooses using a substantial person-specific packet. Record enough context and history to understand and replay outcomes. The hotel starts at 18:00 during a normal storm shelter, with 100 people and one infected guest.

This is a look-ahead roadmap, not authorization to implement every later stage. Write designs and implementation plans just in time. The family design is in `.agents/specs/families-children-and-identity.md`; the current simulation design is in `.agents/specs/event-driven-simulation.md`.

## Shared principles

- Jev chooses among typed, engine-generated options. The engine executes actions, advances time and determines physical outcomes. The decision packet is the only context Jev receives, so include relevant personal traits, needs, relationships, knowledge and history, and explain why the decision is due.
- Keep world truth separate from each person's observations and beliefs. Do not supply hidden facts in Jev context. Preserve source and time for reports and last known locations.
- Track state changes without asking Jev merely because a numeric value changes. Decisions arise from a meaningful event, an activity or wait reaching its review point, or another actual choice. Deduplicate reasons at a boundary.
- A recorded history may include generated background and events that actually occurred in the simulation. Label their provenance; save generated starting state and history so replay does not regenerate them.
- Seed generation and preserve replay determinism. Test runs are disposable; clear incompatible runs when required, without reinterpreting their history.

## Sequence

| # | Title | Status | Plan File | Commit | PR | Rating | Notes |
|---|---|---|---|---|---|---|---|
| 1 | Purposeful waiting and personal pressure | complete | `01-purposeful-waiting.md` | `7e209d6` | #5 | merged | Merged to main; review and validation closed out. |
| 2 | Jev context ranking and batching | complete | `02-jev-batching-prototype.md` | `7273d4b` | #6 | merged | Individual Score ranking was implemented then retired from live decisions in PR #11. Full-context four-way ablation found grouped Choice was the largest divergence source; keep grouped batching disabled. |
| 3 | Jev person-state semantics | complete | `03-jev-context-semantics.md` | `93de885` | #7 | merged | v5 normalizes only Jev-facing person values, supplies a machine-readable scale contract and keeps engine state/mechanics unchanged. |
| 4a | Grouped boundary efficiency evaluation tooling | complete | `04-grouped-boundary-evaluation.md` | `3c9fc48` | #8 | merged | Merged after fresh exact-head review and 306 passing backend tests. Dry-run projected four v4 runs into v5; 24 boundaries were plannable, six exceeded the Score packet limit, and no paid calls were sent. Live batching remains disabled. |
| 4b | Compact context candidates | complete | `04b-compact-context-candidates.md` | `e7ff8ea` | #9 | merged | Merged after exact-head review; 317 backend tests passed, one integration test remained deselected. No-network preflight estimated an 11.3% matched payload reduction from repeated-history summaries and 5.4% from lossless compaction. The paid comparison was not sent; live context-candidate ranking was retired in PR #11. |
| 4c | Evolving relationship weights and direct Jev choices | complete | `04c-jev-evolving-relationship-weights.md` | `15296c1` | #11 | clean | Replace live context-candidate Scores with direct compact Choice and cached directed relationship importance updated from observed outcomes. |
| 4d | Paired full-run group behavior | deferred | Refresh if grouping is reconsidered | - | future | draft | Live grouped decisions remain disabled; revisit only after the relationship-weight direction is implemented and reviewed. |
| 5a | Family identities and background | complete | `05a-family-identities-and-background.md` | `66f085e` | #12 | merged | Faker-backed identities, assigned family rooms, directed family/care relationships and owner-specific pre-start background landed in v7 and carry forward in v8. |
| 5b | Child agency and guardian-led travel | complete | `05b-child-agency-and-guardian-travel.md` | `7e457d6` | #13 | merged | v8 age-aware child responses, guardian reconsideration, shared-route group travel and deterministic interruption/replay. |
| 5c | Separation, temporary care and reunification | complete | `05c-separation-temporary-care-and-reunification.md` | `021657f` | #20 | clean | Sourced sightings, temporary care, reunification, purposeful leisure and bounded Jev history merged. Real Jev verification passed the prior request-size failure point. |
| 5d | Guest room invitations and emergency shelter | complete | `.agents/specs/guest-room-access-and-emergency-shelter.md`; `.agents/plans/people-routines-history/05d-guest-room-access-and-emergency-shelter.md` | `94d08ab` | #23 | merged | ADR-0009 accepts the adult/guardian/teen consent boundary, directly observed security exception with refusal protection, and one-visit permission lifetime. v10 implementation merged after local validation and fresh review. |
| 6a | Grounded choices, road facts and conversation | complete | `06a-grounded-choices-and-conversation.md` | `5f61823` | #25 | merged | Snapshot v11 adds sourced road inquiries, claim-specific replies, dashboard progress and guest/staff map colours. |
| 6b | Location offerings and personal needs | in_progress | `06b-location-offerings-and-needs.md` | - | current PR | active | Snapshot v12 uses scenario-defined offerings and person-scoped knowledge for meals, drinks, rest, sleep and leisure. Activities cannot restart while active or interrupted; public starts record participants, visible witnesses and each witness's source-linked observation without a passive wakeup. |
| 6c | Shared work and housekeeping | pending | Write JIT after 6b | - | future | - | Task ownership, timed cleaning, knocking, consent, interruption and progress. |
| 6d | Reception, requests and manager delegation | pending | Write JIT after 6c | - | future | - | Ongoing reception post, work requests and sourced manager-created assignments. |
| 6e | Decision-to-outcome playback trace | pending | Write JIT after 6d | - | future | - | Historical decision, known context, actions and outcomes with linked task and conversation records. |
| 6f | Additional hotel roles and communications | pending | Design and plan JIT after 6e | - | future | - | Kitchen, security and other role duties, reporting lines and communication failures. |
| 7 | Progressive infection, traumatic death and reanimation | pending | To write JIT after 6f | - | future | draft | Replace the abrupt bitten-to-turned event with worsening observable illness, a distinct infection death path, rapid traumatic death from attacks, and separate reanimation timing. |
| 8 | Simulated hotel lead-up | pending | To write JIT after 7 | - | future | draft | Explore a bounded pre-18:00 simulation after ordinary routines and infection progression exist; compare usefulness and cost. |

## Stage 1: Purposeful waiting and personal pressure

The one-second wait loop was corrected and the purposeful waiting and pressure design merged in PR #5.

- Display Day 1, 18:00 at elapsed time zero, consistently in run views, timelines, playback and decision context. Preserve elapsed seconds for mechanics, durations and replay.
- Replace generic waiting with engine-generated, context-specific choices: wait for a person at a place when there is reason to expect them, wait for information from a plausible source, and stay somewhere for a safety reason. Do not infer a person's whereabouts or an expected return from hidden world state. Each activity records purpose, subject/place where applicable, start, review time, observable condition and outcome.
- Observing the expected event, a meaningful interruption, or reaching the review time prompts a decision. The engine calculates review time from purpose and personal patience; Jev sees elapsed time and context and can choose to continue or do something else. Continuing schedules a meaningful new review. A review does not imply the expected event happened.
- Add patience and composure as stable traits and panic as changing state. Specific unresolved concerns (missing a companion, unexplained local threat, lack of important information) can gradually increase panic; relevant reassurance, information, safety or reunion can reduce it. Calibrate rates and boundaries in the design. Panic is decision context, not an independent decision trigger or automatic behaviour.
- Define structured, time-stamped history with source/provenance and a decision-context summary. Send relevant activities, attempts, concerns and changes along with profile, needs, situation and engine-generated choices. Record enough to explain the selected summary and preserve replay; unknown history stays unknown.
- Evaluate actual run behaviour, including repeated information seeking, decision rates, wait durations and progress through game time. Add useful diagnostics where they help distinguish a busy batch from a behavioural loop. Do not claim one run establishes typical behaviour.

Design and planning must settle how waits are grounded in a person's knowledge, observable completion conditions, interruption and resumption, review timing, concern resolution, panic accrual and recovery, and bounded history selection. Confirm the existing retry cooldown does not silently suppress distinct, feasible choices.

## Stage 2: Jev context ranking and batching (historical)

After stage 1 merges, implement a typed Jev `Score` phase that rates a broad set of addressable, person-specific context candidates before the action `Choice`. Keep a small fixed decision envelope and all legal options; make all optional facts eligible for rating rather than maintaining a large relevance-specific code switch. Use stable IDs, provenance and time, rank by Jev's score, and use deterministic tie-breaking. Jev's Score answers are independent; the later Choice call receives the selected context, so this takes two phases. Size-based chunking must still rate every candidate.

In the same iteration, evaluate individual versus grouped Score and Choice phases offline against the concurrent individual-call baseline. Group only requests with evidence of the same personally perceived event; a shared room alone is insufficient. Compare grouped requests with complete separate contexts and grouped requests that factor only exactly equivalent facts. Keep every person's options, concerns, reasons, knowledge and candidate context, and test whether private context changes another person's ranking or answer. Do not enable live batching until evidence supports it.

The implementation plan remains provisional. Before execution, refresh `.agents/specs/jev-batching-prototype.md` and `.agents/plans/people-routines-history/02-jev-batching-prototype.md` against the merged purposeful-waiting implementation, current provider contract, limits and available recorded boundaries. If records cannot establish personal facts or shared observations, report the gap and an inconclusive result.

Stage 2 spike outcome (2026-12-07): the stopped sample supplied 137 committed boundaries and 1,086 decision requests from one run. A seeded 30-boundary sample produced 552 complete trials (2,020 provider attempts) at $1.007671 in provider-reported usage cost. Individually ranked decisions differed from the prior full-context call in 39.3% of paired choices; this measures context-funnel drift, not correctness. Grouped ranking had 52.2% (control) and 50.0% (shared context) paired choice disagreement against ranked individual calls, versus 8.8% ranked-individual repeat variability. The report rejects grouped ranking, leaves plain grouped-choice conditions inconclusive, and recommends individual calls. Keep live batching disabled. The separate controlled knowledge-swap cases preserved private reports in their owner's packet; a three-person grouped choice changed for the person with the open-road report, so retain the perspective-case outputs for follow-up.

Stage 4a preflight outcome (2026-12-07): read-only export projected four stopped v4 runs to the v5 decision contract, with 1,787 decisions and no option-equivalence exclusions. It found 54 groupable boundaries across four runs. The deterministic two-repeat preflight selected 30; 24 were plannable across three runs, while six from one run exceeded the eight-packet individual context-rating limit. No Jev requests were sent. The conservative ceiling is $53.25 for 68,748 attempts; the no-retry estimate is $17.75. In a representative 50-person boundary, context Score accounted for about 87% of request bytes. Stage 4b will test compact candidate records before any paid grouped-decision evaluation or full-run study.

The candidate-ranking approach is now retired from the live path. Stage 4b's 11.3% estimated byte reduction remains useful historical evidence about payload shape, but its paid comparison was never approved or sent. The live implementation proceeds under ADR-0004 and the direct-Choice relationship-weight design.

### Four-way Score/Choice ablation outcome

The historical-packet 30-boundary trial grouped Jev's Score and Choice phases together, so it could not identify which phase drove disagreement under current full-context requests. The refreshed four-way ablation compared individual Score + individual Choice; grouped Score + individual Choice; individual Score + grouped Choice; and both grouped. It selected one seeded two-person group per boundary, repeated each arm twice, kept full person context separate, and excluded shared-fact factoring. Across 30 complete boundary clusters from four runs, grouped Choice added 36.5 percentage points of choice divergence (95% boundary-bootstrap interval 26.3-47.7); the grouped-Score factorial effect was 10.2 points (5.0-15.8), though its standalone comparison was inconclusive against repeat variability. The Score/Choice interaction was -22.1 points (-30.8 to -13.8). The quality gate failed for grouped Choice, so live batching remains disabled. The complete methodology, exclusions, estimated cost and limits are in the iteration plan. The offline evaluator cannot establish production boundary timing benefit.

## Stage 3: Jev person-state semantics

Before testing whether grouped decisions are useful, make the person-state vocabulary consistent so a change in behavior is not caused by ambiguous scales. Keep engine mechanics in their existing units; normalize only the serialized Jev context. Use a versioned semantics descriptor with field definitions, direction, range and relevant deterministic consequences. Keep numeric ages in years, durations/timestamps in seconds, counts integral and categories named. Do not turn engine calculations over to Jev.

The detailed design and implementation checklist are in `03-jev-context-semantics.md`. This stage establishes only the decision packet semantics and version alignment; it does not change the simulation's mechanical rates or enable batching.

## Stage 4: Grouped decisions and Jev context cost (historical evaluation)

Stage 4a and 4b remain completed research/evaluation work. Their recorded data, costs and methodology describe the old Score-candidate funnel and are not a commitment to keep it in production. The live funnel is replaced by direct compact Choice in stage 4c. Live grouped decisions remain disabled. The paired full-run grouped-behavior evaluation is deferred as stage 4d; refresh it only if the grouping direction is reconsidered.

### Stage 4c: Evolving relationship weights and direct Jev choices

Replace the production Score-candidate funnel with one direct Choice request over a deterministic, compact, person-specific state. Keep all feasible actions and preserve the existing knowledge boundary. Add one cached directed importance value per relationship, separate from trust, and expose it with an explicit normalized scale contract. After engine resolution, Jev may update affected relationship weights from the owner's observed action/outcome delta through Noul change gates and Score values. Commit accepted updates with the moment so future decisions and replay use the same recorded values. The update is auxiliary: invalid or failed weight answers keep prior values and do not stall or undo valid physical outcomes. See `.agents/specs/jev-evolving-relationship-weights.md` and `.agents/plans/people-routines-history/04c-jev-evolving-relationship-weights.md`.

## Stage 5: Families, identities and background

Use `.agents/specs/families-children-and-identity.md` as the accepted family design. Stage 5a establishes names, ages, genders, family groups, directed relationships, guardian responsibility and a small structured pre-start history. Stage 5b adds age-appropriate child choices, guardian reconsideration and shared journeys. Stage 5c adds temporary care and knowledge-bounded reunification. Write and refresh each implementation plan just in time against the code and saved runs available at that point.

The first population uses 80 guests and 20 adult staff; 40 guest rooms are split into 12 singles, 18 pairs, eight trios and two groups of four. Thirteen family groups include 15 children, five in each age band: 0-6, 7-12 and 13-17. The infected guest and the adult companion remain together in the first room. Faker names use a pinned patch release and an isolated seeded stream. Shared pre-start memories appear only in the participant owners' histories. Detailed choices are recorded in the spec.

Keep multi-adult group coordination and a general social/reputation system outside the family iteration.

## Stage 6: Hotel duties and everyday routines

The agreed design for 6a-6e is [staff duties and tasks](../../specs/staff-duties-and-tasks.md), supported by ADR-0002, ADR-0009 and ADR-0010. Each stage is an independently reviewable plan and PR, written just in time against the merged implementation. Preserve usable behavior at each boundary. The sequencing is a starting point: refresh later stages when earlier work reveals a dependency. Disposable runs may be cleared for incompatible snapshot changes.

As offerings, work, requests and communications add contact between people, create concrete interaction opportunities from actual co-presence, work or observed events. Record who took part, what each person observed, the triggering event and the outcome, with links that later stages can use. Keep deeper social relationships, shared memories and emergent-story systems in the separate follow-on roadmap rather than expanding these bounded iterations.

### 6a: Grounded choices, road facts and conversation

Remove unsupported initial road-information and escape goals while preserving meaningful local safety choices. Reception starts knowing the road is closed and communicates that sourced fact when asked; the road remains closed. Make conversation choices identify their subject and claim, record delivery and recipient knowledge, and prevent repetitive delivery without a reason. Carry forward relevant existing conversation and knowledge behavior. Completion means a calm run no longer generates arbitrary road-check or escape goals, and a recipient can learn a confirmed closure without a repeated identical exchange.

### 6b: Location offerings and personal needs

Model known place offerings and their activity requirements and outcomes with reusable activity building blocks. An activity defines its requirements, duration, completion, failure and interruption behavior. Include meals, drinks, rest, sleep, television, games and reading, along with existing hunger, thirst and fatigue and a bounded recreation pressure. Keep duty and personal needs or perceived danger together as meaningful feasible choices for Jev; a schedule must not force work to continue regardless of circumstances. Engine mechanics enforce access, resources and duration; Jev chooses from feasible options based on the person's information. Preserve the distinction between world availability and what each person knows, including discovery and failed attempts. Initial food and drink supplies do not require an unimplemented kitchen task. Completion includes age and access boundaries, failed availability and interruption behavior, and a meaningful example at both restaurant and lounge.

### 6c: Shared work and housekeeping

Introduce the shared task lifecycle, claims, progress, scheduling, release and interruption with conflict resolution, using the reusable activity building blocks from 6b. Implement a complete housekeeping task: travel, knock, occupant response or bounded silence, authorised entry, timed cleaning and completion or deferral. Preserve one owner per task and avoid immediate repeat visits. Implement ADR-0010's silent-room exception while retaining explicit refusal and physical barriers. A completed room does not become immediately due again. Staff can reconsider duty in response to events they perceive. The engine carries activities through time and wakes decisions on meaningful events, activity completion or scheduled review. Record task participants, each person's observations and outcomes as they happen so the later trace can show how a task began and changed.

**Calm hotel checkpoint after 6c:** run the ordinary hotel for a useful stretch of simulated time before adding manager delegation. Inspect several guests and staff across roles for eating, rest, work completion, interruptions and reasonable changes between duty and self-interest. Use the evidence to refine shared activity mechanics and the next plan.

### 6d: Reception, requests and manager delegation

Extend shared work to an ongoing reception post and compatible guest interactions. Add requests and a manager's limited ad hoc task creation and delegation from observed or received information, including acceptance, refusal, deferral and sourced handover. One active and one paused task bound the initial model. Ensure the manager and staff do not receive global knowledge through the work list. Keep communication channels reliable at this stage; failure modeling is later. These systems should create concrete opportunities for people to respond to one another, with participants, personal observations and delivered outcomes linked to their triggers.

### 6e: Decision-to-outcome playback trace

Connect recorded decisions and deterministic actions to triggers, known facts, options, selected choices and resulting activities, task transitions, messages and events. Add causal links as each earlier stage is built rather than trying to infer missing causality afterward. Show the state at the selected recorded moment and retain access to underlying detail without inventing Jev reasoning. Account for links required by 6a-6d while each stage is implemented, so the viewer need not reconstruct unrecorded causality. Evaluate several people and an interrupted or unfinished activity in a fresh run, including Phaser movement and UI clarity.

### 6f: Additional hotel roles and communications

Design and plan further duties for kitchen, security, maintenance and other staff, shifts and reporting lines such as a head chef, and role-appropriate internal phones or radios that can fail. Define what preparation, staffing and service change before offering corresponding choices. For each transmission, record its sender, intended and actual recipients, channel, timing, what each person observed and the delivery outcome; a failed channel must not grant knowledge. Information continues to require a plausible delivery and does not expose global truth. Refresh this scope after 6a-6e and defer details until designed.

The earlier stopped v9 runs exposed repeated road-information approaches and receptionists asking reception; the stopped v10 run showed housekeeping alternating between rooms and repeated delivery of unchanged road claims. Use these observations as scenarios for investigation, not as fixed desired Jev choice rates. Preserve existing leisure and family behavior while extending the model; child recreation and guardian agency need explicit planning.

Research cues for stages 6b-6e: Tirrell's analysis of The Sims' objects broadcasting competing affordances informs reusable place offerings ([paper](https://gamephilosophy.org/wp-content/uploads/confmanuscripts/pcg2012/Tirrell%202012%20-Dumb-People-Smart-Objects-The-Sims-and-the-Distributed-Self.pdf)); Dwarf Fortress developers' discussion of shared historical events and deeper histories for people the player encounters informs selective history detail ([Dwarf Fortress Talk](https://www.bay12games.com/media/df_talk_4_transcript.html)); the [RimWorld job-system reference](https://github.com/Dev-Jahn/rimworld-modding-reference/blob/main/03-gameplay-systems/job-system.md) informs separating task discovery and assignment from execution. These are design cues, not requirements to copy another game's implementation.
## Stage 7: Progressive infection, traumatic death and reanimation

Refresh the infection design JIT against current death, bite, attack and scheduled-event mechanics. Replace the current abrupt `bitten` to `turned` transition with a deterministic, persisted course in which infection can cause progressively worse observable symptoms, then death, then reanimation after a separately defined interval. Draw one per-infection course value from the saved simulation RNG when infection begins and record it: higher values can mean earlier, longer symptoms; lower values can mean little early warning followed by a short, severe illness. Never reroll the course each tick. Keep bite trauma independent: repeated or severe attacks can cause rapid physical death, followed by its own return/reanimation timing. Do not equate a bite, infection, injury, death and reanimation as one state.

Jev receives the person's symptoms, known injury and beliefs, not a hidden pathogen diagnosis or fatal prognosis. Someone who does not know a bite is fatal may choose to rest or go to bed because they feel ill. A guardian's choices for a dependent child should include only that child's observed symptoms, known injury, age and current ability to participate. The guardian weighs those facts when choosing whether to travel, seek help, or stay; the child's age and independence should affect how much the guardian can decide on their behalf, while an older child may still respond or disagree independently. Do not give the guardian hidden infection-course values or prognosis. Engine rules determine symptom progression, injury, death and reanimation; Jev chooses only among feasible responses. Record the evidence source for diagnoses or warnings, and make each person's observations respect visibility and information boundaries.

An infection or attack should also create feasible responses for witnesses, such as helping the injured person, warning someone, seeking assistance, protecting another person or fleeing. Each witness acts from their observed risk, relationships, condition and knowledge. The engine determines timing, feasibility and physical outcomes; preserve participant, observation, trigger and outcome links. Refresh the detailed social-response scope JIT and keep it compatible with the separate follow-on roadmap for deeper social encounters, shared tasks, memories, relationship changes and emergent stories.

## Stage 8: Simulated hotel lead-up

Explore running a bounded ordinary hotel period before 18:00 to produce recent shared experiences and initial conditions. Longer-term personal history can remain generated. Compare the resulting coherence, decision volume, runtime and cost against direct background generation; do not assume a full life simulation is necessary. Preserve provenance and the 18:00 scenario boundary, and avoid introducing foreknowledge of the outbreak.

## Handoff notes

- PR #5 merged the purposeful waiting and pressure implementation on 2026-12-07.
- The family design originated on `design/families-and-children`; it now defines stages 5a-5c. Keep it and this roadmap in Git through implementation.
- The user approved a small baseline background for everyone and shared events for people who know each other. Exact generation and history-selection rules remain to be designed.
- Preserve participant, observation, trigger and outcome links through stages 6b-7 as foundations for a separate follow-on roadmap on deeper social encounters, shared tasks, memories, relationship changes and emergent stories. Keep that full social model out of these bounded stages.
- A separate design and JIT roadmap for social coordination and emergent stories has been approved in side discussion. After stage 6f closes this roadmap, incorporate `Z:/_agent-scratch/survival-simulator/social-coordination-emergent-stories-design.md` and `social-coordination-emergent-stories-roadmap.md` into the appropriate repository spec and sequenced future roadmap in a reviewed PR. Refresh it against the then-merged code and this roadmap; its stages remain future work until explicitly planned.
