# Social coordination and emergent stories

Status: approved provisional design, 8 December 2026. This records provisional future direction. The earlier people-routines roadmap has been consolidated into the single current master roadmap; this is not an implementation plan. Refresh against merged code, current roadmap status and run evidence before planning; detailed rules and spike outcomes remain open.

## Purpose and boundaries

Give people reasons and opportunities to cooperate, disagree and respond to changing circumstances. Stories arise from recorded actions and their consequences. The engine maintains physical reality, time, feasible choices and outcomes; Jev chooses among typed choices using each person's situation, profile, relationships and knowledge. No person automatically knows global state. Co-presence is only a possible opportunity: the engine resolves who notices, and noticing does not itself mean interaction or a decision. Existing work on offerings, tasks, communication, family and infection is the starting foundation, not something to duplicate.

## Problems, tasks and requests

The engine generates feasible potential tasks from a person's role, circumstances and what they know. Jev chooses what to pursue or delegate. Work can originate in standing routines, observed situations or requests from other people. A manager is responsible for gathering information and coordinating, but learns through observations and reports.

A task records an objective, the creator's rationale and its source, workload, requirements, participants, progress, outputs and status. Rationale reflects the creator's understanding and may be mistaken. An individual request records what a named recipient was asked, what explanation they received, and their response. The same task may be explained differently to different people; changes in understanding do not automatically reach others.

Initially, named requests are sent to people the requester can reach. A recipient can accept now, defer until after current work, or decline. Deferral means a later reconsideration, not a guarantee. A response must be communicated before the requester knows it. Work authority, care responsibilities, trust, importance, relevant knowledge and personal state are contextual inputs to Jev, not automatic commands. Competing requests should be presented together when a meaningful decision is due, along with the current activity and feasible alternatives. How to collect requests arriving close together remains a detailed design question.

## Shared work and change

Tasks can involve multiple participants and simple quantities and explicit constraints. The engine calculates work over time from participants, skills, condition and capacity. Partial outputs survive interruption. When a worker leaves, remaining workers continue if feasible; an equipment failure can block work. Initial workloads may use a minimum participant count, with richer combinations of skills and strength considered later.

Define success, blockers, invalidation, review triggers and reporting for a task. Mechanical effects follow actual conditions, but a person's decisions and reassessment use only what they observe or are told. Completion, a reported blocker, a changed reason, insufficient progress, a competing danger or a scheduled review can prompt reconsideration. An activity's rules define whether it can be paused or handed over and any consequences of interruption.

## Delegation and follow-up

The manager's personal task view contains requests sent, recipients and channels, responses received, last reported progress and time, known status and a planned review. It may be stale. Follow-up becomes a choice when an expected response or report is overdue, a report signals a problem, circumstances change, or a review is due. Options can include waiting, contacting someone, asking another person, visiting or changing the task. The next review should be revised after follow-up to avoid constant decisions. No response does not reveal why a person has not answered.

## Communication and physical devices

Messages are timed, structured and linked to the request or message they answer. Preserve sender, intended audience, content, source chain and delivery outcome. A reported claim remains attributed to its source; relaying it does not make the recipient a witness. Sending, delivery, acknowledgement and response are distinct. Engine truth about delivery is separate from what participants know.

Phones are fixed to locations, including guest rooms and relevant staff areas. A caller reaches the location's phone; someone must answer. Radios are portable objects with a current holder or location and may be handed over or left behind. Initial allocation: manager, both security staff, housekeeping lead and head chef each hold a radio. Reception has a fixed phone. Refresh allocations against actual staffing; a known staff-area charging location and charged starting radios are envisaged. Phone-system backup power and later battery behaviour require hotel-specific design.

Initially radios share one channel. Each working audible receiving radio plays all transmissions; everyone able to hear in the same room can hear and learn the sender's reported content. A radio on a table also makes sound. Speaking into a radio produces local speech sound; receiving devices produce sound at their locations. A general sound event records source, location, time, type, volume and duration for later sound propagation and zombie senses. Exact propagation and detailed hearing remain future design work. Muted, off, unpowered or damaged devices do not emit audible received speech.

Only one transmission occupies the channel. When multiple people begin at exactly the same simulation time, a seeded tie-break selects a winner. Each losing sender knows their message was not sent and hears the winning message. Attempts made while the channel is busy wait until it is free. A short automatic retry may follow if still relevant and the sender can send; a meaningful change or interruption can instead prompt reconsideration. Queue ordering and starvation prevention need a precise rule in the implementation design. Record outcomes for replay and trace. An unanswered request does not reveal whether it was heard; acknowledgement and subsequent follow-up provide recovery.

## Scale and modelling guidance

Create a repository simulation-modelling skill before the first new social modelling iteration, refreshed against existing scale contracts and ADR guidance. It should require a defined subject, perspective, meaning, change mechanism, knowledge boundaries and behavioural use for each variable. Use 0–1 for intensity and -1–+1 when there are genuinely opposing positions on one clearly defined question. Define endpoints and midpoint and distinguish unknown from neutral. A signed change can update a bounded 0–1 value. Values are simulation constructs, not automatically probabilities or objectively precise measurements.

Consider separate trust, distrust and assessment confidence in a prototype; their definitions, updates and adoption are open. Context and evidence matter, and positive and negative expectations may coexist. Include clear scale legends in Jev decision packets; confidence in a judgment is not objective evidence quality.

Vectors group named related scalars for evaluation or updates; the update rule, not the vector itself, defines coupling. Define component meanings, units and ranges, bounds, update algorithms, independence and interruption behaviour. Needs and activity effects are a plausible first application. Present named components and legends to Jev instead of ambiguous arrays.

## Illustrative scenario

The hotel loses power. The manager learns of it and requests that the chef check stores, security assess doors and staff check on guests. Requests reach only available recipients through functioning channels. The chef reports warming refrigerators and asks cooks to prepare food at risk while dinner service competes for their time. A simultaneous radio attempt loses a seeded tie-break; its sender hears the winner and knows their own message did not send. Cooking produces partial outputs over time; a broken cooker or a worker leaving alters progress. The manager learns changes through reports or follow-up, not automatically. The food and equipment rules, timing and exact staffing are illustrative and require later design.

## Acceptance direction

Demonstrate that a person can create and explain a task from known circumstances; named recipients respond in light of competing activity and influence; shared work makes measurable partial progress and handles interruption; and a manager's view can remain stale until a report or follow-up arrives. Demonstrate fixed phone and portable radio delivery, overhearing, simultaneous transmission resolution, retry and sound recording. A trace should link the originating observation, task, request, message, response and physical outcome while preserving each person's knowledge.

## Experiences, interpretation and relationships

Keep a person's sourced experience separate from their interpretation or sentiment and from their directed relationship values. An observation, report or generated background has its own provenance; an interpretation links to its supporting experiences and can be mistaken. Later information can prompt reassessment without rewriting the original observation. Meaningful events such as help, refusal, an apparent broken commitment or shared danger can create a relationship-update opportunity; routine experiences may be summarized. Include a no-significant-change outcome. The engine determines what each person perceived; Jev interprets only that person's context. Compare immediate and deferred interpretation, cost and timeliness before selecting a policy. Existing post-outcome importance updates are the baseline, not a new invention.

## Danger, help and movement

An attack is a timed encounter: approach, contact, then continued struggle, escape or death. Humans can form a broad intention to help and choose feasible approaches as the situation changes: pull a victim away, distract or defend against the attacker, seek help, or assist escape. People may act independently or explicitly request help; no automatic perfect coordination. Each action has duration, requirements and risk; recheck circumstances at completion and resolve uncertainty using seeded rolls informed by physical conditions. Witnesses act on their own perceptions and reports, not hidden infection state. New observations or changed circumstances can prompt reconsideration.

Zombies are mechanical: they perceive light and sound under scenario rules, move through the world and attempt to bite people they can reach. An attackable person within reach takes priority; otherwise pursue the strongest perceived stimulus, accounting for distance and barriers, with seeded tie-breaks. After an intervention reevaluate using actual positions and stimuli. End an encounter when there is no longer an active linked attack or pursuit; preserve links for later encounters. Sound propagation and exact sensory, attack and encounter rules require detailed design.

Movement uses individual baseline walking speed, chosen pace, mobility, injury, illness, fatigue, assistance and route conditions where modelled. Zombies use a separate slow profile. Recalculate remaining travel when relevant conditions change and record the reason. Group travel accounts for participants and assistance; separation is explicit. The engine computes actual timing while Jev sees what the person knows and feasible pace choices. Exact formulas and bounds require tuning from runs.

## Story discovery and evidence access

Support a person-centred timeline and linked task, conversation or encounter threads using durable event, decision, participant and time identifiers. Distinguish recorded causation from inference, and actual world state from what each person knew at a historical moment. Start from a selected person, task or incident, expanding connected events; later consider suggestions based on observed consequences and connections.

A future read-only MCP can expose run summaries, person timelines and relationships at a moment, events and causal links, task and encounter threads, and bounded searches by time, person, place or type. An analysis agent can propose stories with source IDs and times. The UI can open those people and replay moments, then grow into a dedicated story-following view. Agent interpretations must be labelled and traceable to evidence; broad viewer access never leaks private world state into simulated people’s decision packets.

## Remaining design questions

Determine meaningful-event eligibility, memory retention and interpretation timing through the relationship spike. Resolve communication queue ordering and equipment power, precise sound propagation, speed and attack rules, channel failure and recovery, and MCP access and pagination against the implementation when each stage is planned. These are not settled by the illustrative examples.

## Current-roadmap integration and research cues

This follow-on starts only after the current people/routines roadmap closes. Stages 6b-6f provide the first reusable activity and staff-task foundations. Refresh them before extending the system: activities should have explicit requirements, duration, completion, failure and interruption; duty, personal needs and perceived danger remain competing considerations; the engine carries activities until a meaningful event, completion or scheduled review; and a person’s knowledge remains distinct from actual availability. Preserve participant, observation, trigger and outcome links from the first implementation so later story discovery does not need to reconstruct causation.

Useful design cues include activity-aware objects and affordances in The Sims, the separation of job selection and execution in RimWorld, and abstracted historical simulation in Dwarf Fortress. These are references for questions to test against this simulation, not templates to copy:

- [The Sims smart objects and interactions (IEEE COG paper)](https://ieee-cog.org/2020/papers/paper_87.pdf)
- [Dwarf Fortress and simulated history (dissertation)](https://popelka.ms.mff.cuni.cz/~cerny/thesis/disertace_cerny.pdf)
- [RimWorld job system reference](https://github.com/Dev-Jahn/rimworld-modding-reference/blob/main/03-gameplay-systems/job-system.md)

## Future roadmap candidate: Jev relationship-update spike

Before committing to a richer relationship-update model, compare three approaches using the same recorded social situations: the existing post-outcome Noul change gate plus Score for absolute importance; Choice among bounded interpretations with engine-defined effects; and independent Noul, Score and Choice questions over the same private event context. Refresh against the merged code, provider contract and available run data before execution. A follow-on call is required when a question depends on an earlier answer; sibling questions share the same frozen state. Preserve the existing action Choice and current relationship mechanism as baselines, and do not restore per-candidate Jev context scoring by default.

Include help, refusal, apparent abandonment, a later explanation and shared danger. Evaluate personal-knowledge boundaries, meaningful no-change outcomes, reassessment, consistency, latency, physical calls and cost. Exercise invalid or failed auxiliary answers: an applied action remains committed and the update can recover or safely be skipped. Record enough evidence to compare the approaches and determine which, if any, merits implementation. Do not treat Jev probabilities or ordinal ratings as objective relationship truth.
