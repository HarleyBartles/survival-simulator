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
| 5d | Guest room invitations and emergency shelter | design | `.agents/specs/guest-room-access-and-emergency-shelter.md`; `.agents/plans/people-routines-history/05d-guest-room-access-and-emergency-shelter.md` | - | upcoming | proposed | Separate room knowledge from permission, record host requests and scoped visits, and offer emergency refuge without hidden occupancy or silent entry. ADR-0009 has open host-authority, security-access and permission-lifetime choices; the implementation plan remains gated until they are answered. |
| 6 | Hotel duties and everyday routines | pending | To write JIT after 5d | - | future | draft | Give staff jobs, shifts, breaks and tasks, with reporting lines and separate internal communications; staff still make individual decisions under pressure. |
| 7 | Progressive infection, traumatic death and reanimation | pending | To write JIT after 6 | - | future | draft | Replace the abrupt bitten-to-turned event with worsening observable illness, a distinct infection death path, rapid traumatic death from attacks, and separate reanimation timing. |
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

After guest room consent and role-based access are established in stage 5d, give staff a small set of schedules and tasks: staffed reception, meal preparation and service, security posts or patrols, housekeeping and appropriate work for other roles. Model reporting lines such as a head chef directing kitchen staff. Supervisors can assign or redirect duties, while each staff member still decides how to respond and can leave a duty or react to events. Record shifts, assignments, breaks and activity history; seed coherent pre-start background where needed. The engine carries out travel, task durations and physical results. In one stopped v9 run (405 seconds of game time), 19 people had an active or completed road-information intention at the last checkpoint: 14 guests, three restaurant staff and two receptionists; six of those intentions were still active. Stage 6 must make generated goals and replacement choices role-aware: a receptionist's duty is to answer from information they know, not to ask reception about the road; guests should seek an update only while they lack a relevant report.

Information needs a plausible route to the guest. Record who learned the road status and from whom; a guest who received the answer should not repeat the same query as though uninformed. Decide whether reception communicates updates by direct conversation, a visible notice or an announcement, and give each route explicit recipients/perception rather than making the fact globally known. Include ordinary guest downtime such as rest and available recreation (reading or watching television) in the activity loop, with bounded durations and interruption by relevant events. The v9 engine already has purposeful recreation choices, but the 405-second run recorded 31 rest activity starts and no recreation starts; this short sample cannot establish typical behavior. Stage 6 should check whether recreation choices become available and are selected at realistic downtime before expanding the activity set or adding more decision calls.

Represent staff internal communications separately from guest information channels. Begin with role-appropriate links such as internal phones and security radios, and make reachability and reliability explicit state so storm damage, power loss, distance or equipment failure can reduce or cut communication. Staff should know messages only when delivered or received through a plausible channel; do not use the communication network to reveal hidden world state. Define which duties and decisions depend on successful communication before implementing the network.

Define what food preparation, service, breaks and staffing actually change before offering their choices. Public expectations of service must be based on what a person can reasonably know, not the hidden staff schedule.

## Stage 7: Progressive infection, traumatic death and reanimation

Refresh the infection design JIT against current death, bite, attack and scheduled-event mechanics. Replace the current abrupt `bitten` to `turned` transition with a deterministic, persisted course in which infection can cause progressively worse observable symptoms, then death, then reanimation after a separately defined interval. Draw one per-infection course value from the saved simulation RNG when infection begins and record it: higher values can mean earlier, longer symptoms; lower values can mean little early warning followed by a short, severe illness. Never reroll the course each tick. Keep bite trauma independent: repeated or severe attacks can cause rapid physical death, followed by its own return/reanimation timing. Do not equate a bite, infection, injury, death and reanimation as one state.

Jev receives the person's symptoms, known injury and beliefs, not a hidden pathogen diagnosis or fatal prognosis. Someone who does not know a bite is fatal may choose to rest or go to bed because they feel ill. A guardian's choices for a dependent child should include only that child's observed symptoms, known injury, age and current ability to participate. The guardian weighs those facts when choosing whether to travel, seek help, or stay; the child's age and independence should affect how much the guardian can decide on their behalf, while an older child may still respond or disagree independently. Do not give the guardian hidden infection-course values or prognosis. Engine rules determine symptom progression, injury, death and reanimation; Jev chooses only among feasible responses. Record the evidence source for diagnoses or warnings, and make each person's observations respect visibility and information boundaries.

## Stage 8: Simulated hotel lead-up

Explore running a bounded ordinary hotel period before 18:00 to produce recent shared experiences and initial conditions. Longer-term personal history can remain generated. Compare the resulting coherence, decision volume, runtime and cost against direct background generation; do not assume a full life simulation is necessary. Preserve provenance and the 18:00 scenario boundary, and avoid introducing foreknowledge of the outbreak.

## Handoff notes

- PR #5 merged the purposeful waiting and pressure implementation on 2026-12-07.
- The family design originated on `design/families-and-children`; it now defines stages 5a-5c. Keep it and this roadmap in Git through implementation.
- The user approved a small baseline background for everyone and shared events for people who know each other. Exact generation and history-selection rules remain to be designed.
