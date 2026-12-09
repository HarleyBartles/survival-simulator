# Intentions, activities and timed movement

## Purpose and scope

This iteration gives people recognizable reasons for what they do and continuity between decisions. A person can pursue a broad intention, choose an approach based on their own knowledge, and carry out timed activities until something material changes. Jev chooses intentions, approaches and responses; deterministic world rules govern travel, access, perception and physical outcomes.

The first iteration covers the existing hotel scenario and a small set of everyday and outbreak-relevant intentions. It does not require a general planner, unrestricted natural-language actions, or a region-wide simulation. The existing hotel outbreak design remains in force except where this document specifies the new decision and movement model.

## Starting situation and initial intentions

Generate an initial intention for each person as part of the seeded scenario, using their starting location, role, needs, household and relevant knowledge. Guests begin with plausible ordinary intentions such as resting, eating, spending time with a companion or finding storm information. Staff may begin with intentions associated with their hotel duties. These are starting circumstances, not fixed scripts: people may revise them when events or information warrant it. The initially bitten guest and their companion retain their starting situation and knowledge from the hotel design; their initial intentions must not presuppose knowledge of the infection's effects.

Initial generation is deterministic for a seed, recorded in the initial snapshot and uses no Jev calls. It must leave a valid next activity or an explicit decision needed to choose an approach. Initial assignments need not guarantee an outbreak or force any person's response to an event.

## Intention, approach and activity

A person has at most one active intention and one paused intention. An intention is a broad goal, for example find out whether the road is open, get food or water, stay with a companion, help someone, find safety, or leave the hotel. It records its kind, relevant target where applicable, status, when and why it began, and its eventual completion or abandonment reason. Background priorities remain part of the person's profile and are not a second active intention.

An approach is a chosen way to pursue that intention, such as ask at reception, ask a nearby guest, or look outside. Its structured target and purpose distinguish it from other approaches. The engine assembles a finite menu from what the person knows and can reasonably attempt; Jev selects an offered approach or an offered choice to wait, change intention, or abandon it. It may not select an unavailable target or invent a world fact. Actual physical conditions can cause a plausible attempt to fail.

An activity is the current concrete task, such as travelling one connection, waiting, resting, eating, observing, speaking, or helping. It has a kind, target, start time, expected completion time, and outcome when resolved. The simulation carries out the physical steps of an approach, including successive travel legs, without a Jev call for each doorway. An activity may end earlier because of a material event or physical impossibility.

## Knowledge and offered approaches

Guests initially know public areas and public routes. Staff have additional knowledge and access appropriate to their role, represented separately from the true state of the hotel. People learn through observation, nearby structured communications, and announcements. Claims retain their source and can be wrong or incomplete. Hidden infection, other people's private knowledge, unseen resources, and inaccessible room contents must not enter the person's decision context.

An approach is offered because the person has reason to consider it, not because the engine knows it will succeed. A person can reasonably seek reception when it is empty, or try a route whose door is unexpectedly locked. Information received is recorded as a claim with its source; Jev can accept it as sufficient, seek corroboration or remain uncertain. Completing an information-seeking intention reflects the person's judgment, not proof of the claim's truth.

## Completion, retries and continuity

An intention is active while pursued, paused when another intention temporarily takes precedence, completed when its intention-specific condition is met, or abandoned when the person chooses to stop or has no viable approach. Ongoing intentions such as staying with someone have no automatic completion on first arrival; the person can change or abandon them. When an urgent intention ends, the paused intention is offered for resumption or abandonment. There is at most one paused slot: if a new interruption occurs while the slot is occupied, Jev decides whether to retain the existing paused intention or replace it with the just-interrupted one.

Failure of an approach does not automatically fail the intention. Record attempts by intention, approach and target, including count, last attempt time, observable outcome and relevant subsequent changes. The person's decision context includes this summary even when older history is truncated. Distinguish a locked door, no answer, an unhelpful answer and successful delivery of a repeated message. A successful repeated message can be unproductive without being represented as failed delivery. Do not reveal outcomes the person could not know.

Jev decides whether persistence is appropriate. Avoid immediate identical retries when the previous result cannot have changed; offer waiting, alternative approaches and abandonment, and allow a retry after a relevant observed change or a scenario-configured wait. Do not use a hard maximum attempt count or silently force a different intention. Keep full attempt records for inspection and replay while summarizing them for provider context.

An offered intention change must lead to at least one feasible next step for that person, based on their role, current situation and permitted knowledge. Do not offer a broad intention whose available approaches have all been suppressed or are not available to that person. If the person chooses an intention and no feasible step remains after applying the choice, schedule a review using the scenario's stable `intention_review_seconds` rule (300 seconds by default), rather than the engine's transient step size. A newly perceived relevant event may still interrupt sooner. This prevents a no-progress same-time loop without adding a forced choice or an arbitrary attempt cap.

Generated actions must use the same actor-eligibility rules as their resolver. For example, a hidden or under-age person cannot be offered the action to take responsibility for another child. Re-check actions when applying them because simultaneous decisions may make a target unavailable after the frozen choice packet was built.

Treat an approach as unproductive when it completes mechanically but produces no observable change that matters to the intention. Keep its completed outcome and `observed_change` in the attempt history, and suppress an immediate repeat until a relevant state or knowledge change, or the configured retry wait. A completed animation or timed interaction alone does not prove the intention made progress.

## Travel, time and presence

Locations and their directed connections remain the authoritative topology. Corridors and stairs are occupied locations, not invisible links. Each connection has a scenario-configured base traversal duration in simulation seconds. A person's chosen pace and relevant physical condition adjust duration through saved configuration; slower movement from injury or fatigue is a physical rule, not an unsourced provider claim. First-iteration values are tunable defaults, not measurements of real hotel geometry.

A travel leg records origin, destination, start time, expected arrival, pace and status. At departure the person remains present in the origin until the leg completes or is interrupted; at arrival they enter the destination. For a corridor-to-stairs leg, they are in the corridor until entering the stairs, and then occupy the stairs until the next leg completes. A doorway is an edge, not a separate occupied room. This explicit presence rule governs perception, encounters, infection and interventions; do not place a person in both locations at once.

Advance to the earliest relevant boundary: activity completion or travel arrival, scheduled encounter, external change, interruption, routine update, or simulation end. A five-minute routine step remains an upper bound for routine world updates, not a rounding rule for a 20-second arrival. At the same second, apply scheduled physical events and encounters against positions immediately before arrivals, then resolve valid arrivals and other activity completions, then prepare decisions from the resulting shared snapshot. If an event invalidates a travelling person's leg, cancel that arrival. Use a stable ordering for events in each group and saved RNG for genuine ties, and cover the boundary with an encounter example. Preserve the existing frozen decision barrier.

Check doors, access and barricades against actual conditions when the person reaches the connection. If a planned route is blocked, the engine may automatically take another route through the person's known topology, subject to actual access checks, without revealing hidden state. If no known route can be attempted, record the obstruction and request a decision. Retrying or interacting with a door is an offered approach, not an automatic successful bypass. Recompute travel time when the route, pace or condition changes, and do not teleport a person to a new location on interruption.

## Interruptions and decisions

An active intention and activity continue through uneventful travel. A new decision is requested when an approach succeeds or fails, an activity finishes with a meaningful next choice, an urgent need or physical condition changes the situation, relevant information arrives, or the person perceives a material event such as violence, a nearby shout, or a companion asking for help. A routine nearby movement alone is not a material interruption. Define the initial trigger list and urgency thresholds in scenario configuration; retain the triggering event and what the person perceived.

Present Jev with profile and relevant priorities, permitted knowledge, current and paused intentions, current activity and remaining travel where applicable, the interrupting observation, and the attempt summary. Offer choices to continue, temporarily pause, replace or abandon the intention, or select a new approach where appropriate. The engine handles a physical inability to continue immediately; Jev decides the person's response from available options. Do not infer that a person has perceived a remote event merely because the event exists in global history.

When a person agrees to join a family journey, their prior destination-specific approach is superseded by that shared movement. Carry the follower to the journey destination with a matching travel approach; do not resume an old offering, room request or other target-specific action at an intermediate or different destination.

The engine distinguishes interruption from completion and records the result and reason. Receiving an announcement informs recipients and can prompt a new decision without forcing compliance. Simultaneous decisions continue to use one frozen moment view; a failed or invalid Jev answer leaves the barrier uncommitted, preserves valid sibling answers and permits retry or stop without an invented fallback.

## Recorded history, replay and viewer

Persist generated intentions, approach choices, attempts and observed outcomes, activity starts and completions, movement departures and arrivals, interruption and intention transitions. Events identify time, person, location, targets and source where applicable. Retain provider request, answer and evidence. A timeline can derive readable descriptions such as a person going to reception, finding it empty and choosing to ask a guest, while preserving access to raw events and decisions. Do not present a guessed motive or visual path as a recorded fact.

Version the world state and rule interpretation so historical runs remain inspectable under the rules used to create them. Preserve existing version-1 runs, decisions, events, checkpoints and fork semantics; do not rewrite old snapshots or replay them with new transition rules. New runs use the new version, with separate replay logic or an explicit unsupported-operation response where historical replay cannot be safely supported. Forking a supported run reproduces recorded decisions, interventions, events and RNG through a committed boundary without Jev calls; subsequent decisions use the new branch's saved version and configuration.

The Phaser proof currently lives on the feature branch and renders a simplified floor map from recorded room snapshots. The iteration must expose travel origin, destination, start, expected arrival and status to the viewer for new runs, so animation timing reflects the recorded activity. The displayed within-room route is illustrative; the simulation only establishes location and connection. Playback must handle pause, seek, floor changes, interruption and restart without inventing arrivals, duplicate events or new Jev calls. Old runs without travel intervals remain viewable as historical checkpoint transitions and must not be labelled as timed travel. React remains responsible for controls and accessible person/event detail; Phaser is a display consumer, not the simulation authority.

## Acceptance and evaluation

Use meaningful behaviour tests, including:

- A person pursues an information intention through several timed legs without a Jev call at every doorway, reaches the target at the correct simulated time and only then attempts the approach.
- An interruption during a journey preserves the origin presence and permits a choice to continue, pause or replace the intention; a nearby turning and attack give a witness time to react where the recorded timing allows.
- A blocked known connection leads to a usable known alternative or an explicit decision, without disclosing an unseen locked door. Repeated failed and unproductive attempts retain target, count, time and observable result; a later change allows reconsideration.
- Initial public and role-specific knowledge limits offered approaches. Claims retain their sources and the person's acceptance of a claim does not make it true.
- One paused intention can be resumed or abandoned, and a second interruption handles the single paused slot as specified.
- Frozen decisions, retry, restart, deterministic time and RNG, interventions and replay remain correct for the new version; existing saved runs can still be inspected and supported forks replay under their own rules.
- The viewer depicts a recorded timed departure and arrival, seeking or pausing does not fabricate movement, and existing recordings remain viewable.

Demonstrate each new behavioural test can fail for the intended reason by breaking the relevant behaviour, observing the failure and restoring it. Use the same seed as the stopped early-evening run for an exploratory comparison, retaining both run records. Examine several individuals' intention and approach histories, their repeated attempts, movement, interruptions, elapsed simulated time, event and Jev call volumes, and provider usage. Jev decisions can vary for the same seed; one run cannot establish that the model generally behaves well. Report observed patterns and limitations rather than treating a particular narrative outcome as a pass condition.
