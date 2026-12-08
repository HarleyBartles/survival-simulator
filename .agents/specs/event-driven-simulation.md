# Event-driven simulation and observation

## Purpose and scope

Make the 100-person hotel run advance through meaningful simulated time while people carry out intentions without unnecessary Jev calls. The current version can schedule another decision one second after an intention change or completed approach, producing many decision boundaries with little elapsed time. This iteration replaces that scheduling for new runs and makes progress and behavior understandable in the viewer. The hotel scenario, person profiles, knowledge limits and intention model remain governed by the earlier designs except where specified here.

Jev makes choices for a person from their own perspective. The engine performs the chosen activity, enforces physical rules and records outcomes. There is no global simulation tick. The clock advances to the next scheduled event or decision deadline. A decision count is not a measure of elapsed game time.

Keep the complete feasible choice set in each Jev request. Jev-facing history preserves the newest 30 records exactly and deterministically summarizes older observed simulation events by kind and outcome, while retaining generated background; full history remains in stored state. Check the final serialized request against the configured provider byte limit before sending it. Never drop a feasible choice to fit a request. Summaries may describe older patterns but must not imply an exact sequence or reveal information outside the owner's history.

Intervention redesign is out of scope. Preserve the existing in-world announcement and fork capabilities for new runs, without introducing an unrecorded intervention into a frozen decision batch.

## Time and scheduled events

Use integer game seconds and a serializable schedule of events with time, kind, subject, payload, stable ordering and an identifier. The next boundary is the earliest valid scheduled event, decision deadline or scenario end. Events include travel leg arrivals, activity completion, infection progression, attacks, need thresholds and retry or downtime expiry. Apply elapsed-time effects for the interval before resolving the boundary; calculate or schedule threshold crossings so an urgent need cannot be skipped by a long jump. An empty schedule advances to the scenario end if no other modeled outcome can occur. Existing completion rules still apply.

An activity owns its scheduled completion. Cancellation, interruption or a changed route invalidates its old event, including after restart; stale events must not produce arrivals or duplicate effects. A resumed journey schedules its remaining travel from the modeled current space. Corridors and stairs remain occupiable locations. Store enough progress and timing to reproduce interruption and playback; the view must not invent a completed movement.

Do not use a recurring all-person decision sweep. A simple scan to find events or affected occupants is acceptable for 100 people; the behavioral contract matters more than a particular queue data structure. Any periodic physical calculation must have a modeled purpose and must not itself request decisions.

## Decision eligibility and activities

Initial intentions remain seeded. People who need an approach start decision-due. Thereafter an explicit, recorded reason makes a person decision-due: an unfinished intention needs its next approach, an approach fails, a relevant perceived event or urgent need requires reconsideration, downtime ends, or a retry becomes due. Deduplicate multiple reasons for one person at a boundary and include all relevant reasons in their context. A person continuing travel, rest, eating or another active task is not asked merely because time passes or a doorway is crossed. Decision preparation and same-time follow-up use the same eligibility rules, so an actor with no eligible decision cannot hold the clock at an empty boundary. A new, relevant observation may interrupt timed rest or waiting; the observation and response are recorded, and if the response does not replace the activity, its scheduled completion remains in force.

An approach can comprise multiple mechanical activities. For example, seeking food includes traversing the route, checking availability on arrival, and, if successful, eating for a modeled duration before applying the outcome. Give each activity a meaningful duration or a bounded immediate transition, and define how partial rest or eating benefits accrue if interrupted. Once an intention is completed, schedule ordinary downtime suited to the activity; an urgent event can interrupt it. Downtime ends in a decision for a new intention. The iteration must define concrete durations in scenario configuration rather than letting immediate completion generate repeated one-second decisions.

When an attempt fails, record the observed outcome and ask Jev promptly at that completion time. Its context includes relevant prior attempts and counts. If it chooses the same failed approach to the same target without relevant change, defer that attempt until the retry deadline, initially 15 minutes from the last attempt. A relevant new observation may trigger earlier reconsideration. A distinct attempt still needs a modeled duration; guard against unbounded same-time decision cycles and report a scheduling error rather than silently inventing an action or advancing time.

## Perception and interruptions

Only events a person can perceive affect their knowledge or make them decision-due. Define explicit rules for event visibility, hearing and sleep. Immediate personal danger interrupts; a witnessed turning, relevant threat, meaningful information or a heard announcement can prompt reconsideration. An ordinary passerby does not by itself interrupt.

Movement has separate exposure, attention and relevance stages. Co-location makes a person a candidate observer, not a guaranteed witness. For routine arrivals and departures, apply a deterministic seeded attention check: scenario-configured event salience divided by the visible crowd's attention load, reduced for people occupied by an active activity. Relevant expectations or active concerns can raise event salience. Resolve attention and wake relevance for all same-boundary motion from the same pre-capture state before applying effects. Persist selected observer IDs on the event, and add only those observations to personal history. A noticed event wakes Jev only if it changes an active wait, explicit companion intention/expectation, a pre-existing family separation, or another meaningful concern. A noticed guardian/dependent departure can create a new separation concern; a family arrival without a pre-existing separation remains passive. Family relationship alone does not make an arrival decision-worthy. A passive observation alone does not create a decision. A need crossing its urgent threshold prompts reconsideration, with continuation offered where feasible.

On interruption, preserve the current intention and activity progress and offer feasible choices to continue, change approach, change intention, or respond to the situation. A choice to continue resumes the remaining activity. The engine cancels or reschedules events when a person changes course. Keep at most one paused intention using the existing replacement semantics. Once the immediate situation is resolved, Jev decides whether to resume the prior intention; do not automatically restore it. Do not expose hidden world facts in options or context.

## Boundary ordering and conflicts

At each game time, resolve due events in documented deterministic stages: first complete movement and other scheduled activities, then resolve world events, then determine observations and affected people. If multiple events in a stage conflict, define a stable order and use recorded seeded randomness for genuinely tied competition. A person arriving at the same time another turns is present for that turning. Attacks have a modeled delay, allowing a decision before the attack when its timing permits.

Gather all decision-due people after those effects. Freeze a shared state and make their Jev requests concurrently. Save successful answers as they arrive, but apply none until all required answers are valid. Validate choices against the frozen options, then resolve actions under current physical constraints. Competing actions take effect at their actual completion times; for genuinely simultaneous competition use seeded tie-breaking and record outcomes. An action can fail because another person used the resource first, and that observed failure feeds the next decision.

Process immediate consequences at the same game time in finite stages. Define and enforce a bounded same-time cycle guard that exposes an error if progress cannot be made; it must not hide a genuine event or introduce arbitrary elapsed time. Give the run's end boundary a documented ordering relative to events at that time.

## Durability, recovery and versions

New runs use the current event-driven rules. Old runs may be cleared when incompatible; do not reinterpret old checkpoints under new rules. Retire legacy version support when it is no longer needed. Persist initial state, configuration, schedule and event ordering, random state, decisions and answers, activity progress, observations, and checkpoints sufficient to recover and replay. Scheduled events are data, not in-memory callbacks. A restart resumes at the last committed boundary, retains valid answers for an open batch and does not apply partial outcomes twice. Replay and supported forks use recorded answers and random state without new Jev calls. Reject unsupported or inconsistent history explicitly.

On Jev failure or invalid answer after bounded retries, preserve successful sibling answers and stop at the decision boundary with an actionable error. Retry requests only missing or failed answers. Pause and stop requests are visible immediately and take effect at a safe committed boundary; show when waiting for a decision batch. Service readiness must distinguish an available API and database from a working simulation worker. The existing local readiness changes should be reviewed and included in the iteration PR if they meet this contract.

## Live view and playback

Display game time separately from wall time and decision count. Show run state, including advancing, waiting for Jev, paused, stopped and failed, and the number and reasons for pending decisions when known. Show people on the hotel map with their current location and recorded movement along connected rooms, corridors and stairs. Person details include intention, activity, destination, status, relationships and recent events. The timeline presents meaningful events in game-time order and exposes decision reasons and outcomes.

Record event times and activity start, route, completion and interruption data so playback can interpolate travel according to game time. The viewer is a consumer of recorded state, not the authority on occupancy or events. Seeking, pausing, changing floors and playback of sparse time intervals must not fabricate arrivals. Incompatible old runs may be cleared; missing travel intervals are never represented as recorded facts. A future event can be shown only when known from committed scheduling state, and the UI must not imply a predicted outcome is certain.

### Boundary overview

Add an expandable processing-boundary view alongside the person-level playback trace. For each committed boundary show its sequence and simulated time, elapsed simulated time since the prior boundary, real processing duration, events, person-specific observations (including passive notices), decisions grouped by reason, interruptions and resulting activity outcomes. Expanding an event should reveal its participants and observers, then follow source links through any resulting decision and outcome. Observations and decision wakeups are separate records; a passive observation must remain visible without implying that Jev was called. The overview should make an event that wakes many people, for example one arrival prompting dozens of unrelated decisions, easy to inspect.

### Future clock-model spike

After the arrival-attention fix, compare the current event-driven clock with a fixed-step prototype using the same bounded hotel scenario and scripted decisions. Measure wall-clock runtime, boundary count, storage growth, event ordering and changes to task, movement and interruption behavior. Include a focused encounter case where simultaneous actions and tight timing matter. Evaluate 1-, 5- and 10-second steps, including rounding and simultaneity effects, without selecting a duration in advance. Examine a hybrid: seconds remain authoritative, ordinary activity can skip empty time, each boundary uses explicit phases, and only active encounters use short fixed steps. Keep any display time grid separate from the engine clock. A fixed-step clock does not excuse unnecessary observation or decision wakeups; run the spike only after the attention change so it compares clock semantics rather than the current arrival fanout.

## Acceptance

- Quiet time advances to the next meaningful boundary without repeated Jev calls for continuing activities. A seven-day run can progress beyond the opening minutes without a one-second decision loop.
- Travel across multiple spaces, food and rest complete with modeled durations; a changed circumstance interrupts the right people, and a failed attempt produces a recorded reason and bounded retry behavior.
- Same-time arrivals, infection changes, reactions and competition follow the specified ordering; seeded tie results, cancellation and restart are reproducible.
- A failed Jev batch retains valid answers and resumes without partial or duplicate application. Runs made by this iteration replay under their recorded rules.
- The UI distinguishes game time from decision activity, displays a person's intention and activity, and plays recorded movement and events accurately.
- The boundary overview separates observations from decision requests and links event participants, observers, decisions and outcomes at a recorded moment.
- Evaluate a real run for elapsed game time, decision and event counts, repeated attempts and several individual histories. Provider responses vary, so a single narrative is evidence for that run, not proof of general behavior.

## Design references

Discrete-event scheduling and stable ordering are described in [SimPy's scheduling guide](https://simpy.readthedocs.io/en/latest/topical_guides/time_and_scheduling.html). [Mesa's event scheduling tutorial](https://mesa.readthedocs.io/stable/tutorials/3_event_scheduling.html) describes scheduled and periodic events; [NetLogo's time extension](https://docs.netlogo.org/time#discrete-event-scheduling) explains avoiding repeated checks for agents waiting for known events. These are design references, not a requirement to adopt a particular library.
