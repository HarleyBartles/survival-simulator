# Hotel outbreak and encounters design

Status: agreed direction for future work. Numerical parameters, spatial implementation and tuning remain open; write executable plans just in time. Companion: [spatial movement and perception](spatial-movement-and-perception.md).

## Scenario and progression

Begin at 18:00 in the storm-stranded hotel with 100 people and one infected guest who shares a room with someone they care about. Movement determines who is present when symptoms worsen or turning occurs. Do not force a witness, an escape from a room, or a particular outbreak outcome. The initial incubation range of 4-30 hours is a provisional tuning range.

The engine owns seeded infection progression, condition and physical effects. Model incubation, symptom onset and progression, critical illness, death and reanimation as separately timed transitions. Some infections are symptomatic early; others remain quiet until a short final decline. Symptoms such as fatigue, fever or nausea are observable or experienced facts, not automatic knowledge of infection or fatality. A sick person may continue a routine, rest, drink or seek help according to their condition, needs, beliefs and feasible choices. A caring companion may check on, remain with or seek help for them based on actual knowledge and relationship. Severe condition may mechanically restrict actions or movement. Separate progressive disease death from rapid death due to overwhelming injury; both may precede reanimation. Define physical limits and timing distributions through spikes and record their causes, random draws and results.

## Zombie perception and pursuit

Sound is the main attraction. Zombies have poor close-range vision and react to light; walls, doors and distance affect exposure. An audible stimulus can cause investigation without revealing an unseen target. Select among detectable stimuli by declared strength, proximity and stable tie-breaking. Once a living person is perceived and reachable, a zombie pursues and attacks one target at a time; multiple zombies may target the same person. Loss of perception or an effective barrier ends omniscient tracking: the zombie responds to its last perceived stimulus or uses an explicit search rule. Zombies cannot plan or open secured doors and have finite activity. Define exact hearing, vision, light, speeds and search behavior through the spatial/encounter prototype.

## Encounter boundary

Actual positions, barriers and movement determine when people notice danger, approach, contact, flee or arrive to help. Exposure is not automatic attention; a nearby witness may hear without seeing. When someone perceives a meaningful threat or request, Jev chooses among feasible options grounded in their own observations, beliefs, condition, relationships and situation: defend, help a particular person, flee, warn, seek assistance or another supported action. Actions take simulated time; provider latency does not advance time. No bystander receives hidden facts or wakes merely because an observation exists.

On contact, the engine schedules timed rounds. One zombie attacks one target at a time; several may attack the same target, and several people can defend or help. Count only participants who have chosen and are physically able to engage and have reached the encounter. A helper arriving before resolution contributes to that round. Effects can include bite, injury, escape opening, separation, being overrun or continuing. Holding off is not automatically killing; weapons and killing are future extensions unless a later plan explicitly provides feasible mechanics. Infection from a bite and rapid traumatic death remain distinct outcomes.

At each simulated boundary use this provisional phase order: (1) complete physical movement and other actions due, (2) update observations and encounter participants, (3) resolve due rounds, (4) collect affected people and freeze meaningful decisions, (5) apply recorded choices and schedule consequences. Thus a helper who arrives exactly when a round resolves contributes, while a person who only chooses to help at that instant begins afterwards. Specify deterministic tie-breaks, interruptions, conflicts and event/decision causal links in the JIT plan. Preserve frozen packets, recovery, recorded provider answers and replay without new provider calls. Record participants, targets, inputs, probabilities, seeded random draws and outcomes.

## Communication and outbreak evaluation

Witnesses can share what they actually observed using implemented channels; a report identifies source and content and does not make recipients omniscient. Begin with feasible face-to-face communication and the existing reliable staff work-list assumption where applicable; later devices and failures require their own mechanics. Multiple seeds can result in containment, two zombies trapped in a locked room, wider spread or other outcomes; assess causal plausibility, not an imposed spread quota. No rescue occurs during the scenario. Escape and outside response remain the next milestone.

## Jev tuning spike

Construct paired cases with a consistent, explicit ruleset: one person against one zombie, a second person helping, a helper at a distance, a blocked exit, a weakened target and multiple attackers. Use Jev Score with defined danger levels and Choice with mutually exclusive round outcomes; compare relative judgments and sensitivity to wording, criteria and order. Jev's answer distribution is a design signal, not an empirically calibrated physical probability. Compare candidate engine matrices using many seeded runs and measure per-round and whole-encounter bite, escape, duration and arrival outcomes. The illustrative 75% figures are not adopted parameters. Decide round duration and whether probabilities apply per round or per encounter based on the spike; avoid inadvertently making repeated rounds nearly certain to produce a bite. Preserve provider/model, input, output and seed for the experiment.

## Staged exits

1. Illness influences behavior with varied reproducible symptom histories and person-specific knowledge.
2. Death and reanimation occur at actual locations with separately timed causes, observed or unobserved.
3. A bounded encountered scenario proves detection, movement, reaction, assistance and attack outcomes with timing and recovery.
4. Reports travel only through modeled channels, retaining individual knowledge and causal provenance.
5. Multi-seed hotel runs demonstrate traceable containment or spread over useful simulated time, with performance and storage diagnostics. Do not claim calibration from one run.
