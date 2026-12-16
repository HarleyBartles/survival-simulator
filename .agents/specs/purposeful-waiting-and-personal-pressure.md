# Purposeful waiting and personal pressure

## Purpose and scope

Make waiting an understandable activity connected to what a person is trying to accomplish. People continue activities mechanically until something relevant occurs or it is time to reconsider; Jev makes the actual choices from feasible typed options and receives enough information to act as that person. Show the hotel clock starting at 18:00, give people patience and composure, model changing panic and uncertainty, and establish a structured history and decision-summary foundation.

This was stage 1 of the retired people-routines roadmap (its historical sequence is preserved in Git history) and extends PR #5, which already fixes the one-second wait loop. It supersedes the generic wait and fixed wait-duration behaviour in the earlier event-driven design. The existing seven-day scenario, individual intentions, frozen decision barrier, perception boundaries, interruption mechanics and replay contract continue except where changed below. Staff shifts and duties, families, detailed background generation, and a simulated lead-up are later stages.

## Clock

Keep `time` and all activity, event and scheduling timestamps as integer elapsed simulation seconds. Record the scenario's local start time as 18:00 in its configuration. At elapsed zero show Day 1 18:00; at six hours show Day 2 00:00; the scenario still lasts seven elapsed days. Derive calendar displays from start time plus elapsed time in the run view, timeline, playback, person details and Jev context. Label elapsed durations as durations, not clock times. This is a scenario clock, not a timezone conversion or a claim about a real calendar date.

Seeded records can describe activity before the start using signed relative seconds; negative times are background and do not advance or extend the seven-day run. Do not schedule them as live events. Existing snapshots lacking clock configuration must not be silently interpreted as new-rule snapshots.

## Person state and concerns

Generate patience and composure as separate stable 1-10 traits, stored in the person's initial state. Patience influences when the engine offers a person a chance to reconsider a wait; composure affects the rate of panic change. Keep the existing risk tolerance, general trust and assertiveness. Store panic as a distinct current 0-100 value; it is not interchangeable with the existing stress field. Do not invent mechanical impairment or forced actions based solely on panic. Current hunger, thirst and fatigue remain as implemented; this stage adds neither stamina nor boredom.

An unresolved concern is a person-specific record with a stable ID, kind, subject or topic, reason, started time, status and evidence references. Start with three kinds: a companion whose whereabouts are unknown, an unexplained perceived local threat, and lack of important information. A concern exists only when grounded in a person's own observations, knowledge or generated background; unknown world facts cannot create one. Deduplicate an active concern for the same kind and subject. Update or resolve it when the person receives relevant information, reunites, or observes the threat explained or gone. Keep the record and evidence after resolution.

Uncertainty contributes to panic over elapsed time according to concern severity, duration and composure. Meaningful perceived danger can also raise it; a quiet safe period, trusted reassurance, relevant information or reunion can lower it where the engine can recognise the cause. Clamp panic to 0-100. Do not treat mere time in a location as proof that it is less safe. Different concerns may coexist; avoid counting duplicated reports as independent new concerns. Store causes and last update time so changes can be reproduced and explained. Rates and initial values are scenario configuration, not hardcoded in UI or Jev instructions. Select and document initial bounded rates during implementation planning; avoid pretending these are calibrated psychology.

Panic accrual and recovery are mechanical state updates, not triggers for Jev decisions. A concern or panic crossing a numeric threshold alone does not create a decision. Existing urgent physical need, relevant observed event and activity review rules can create one; the current panic and its causes then inform the choice. Applying elapsed effects over one long interval must give the same result as applying them over shorter intervals under unchanged conditions, within the chosen deterministic rounding scheme.

## Typed choices and purposeful activities

The engine creates choices from the person's intention, knowledge, location and capabilities. Jev selects an offered typed choice. Remove the generic `wait before trying again` choice and do not substitute a hidden default. A wait must have a purpose the person can understand and a condition the engine can recognise; a safety stay has a purpose but need not have a completion event. Offer other feasible intention and response choices as appropriate, including when no purposeful wait is grounded. Never use world truth about an unseen person's location to decide what the waiting person knows or expects.

Initial supported choices:

1. **Wait for a person at the current place.** For road information, wait at reception for an available receptionist when the person has a reason to expect service there. For companionship, wait for a named companion only when a recorded observation, exchange or explicit initial knowledge supports expecting that person at this place. Knowing their shared room alone does not imply that a departed person will return at a particular time. Completion requires the waiter to perceive an eligible person at that place; another person's unseen arrival is insufficient.
2. **Wait for information.** Wait for a specified topic from a plausible, known source, such as a staff member who has said they will provide a road update. Completion requires receiving relevant information, with source and time. The existence of an unseen update is not completion. If the simulation cannot represent a grounded source and delivery, do not offer this option; do not invent promises or updates.
3. **Stay for safety.** Stay in the current place because it appears safer given the person's own knowledge. There is no promise that danger will pass or that the place is safe. Relevant observations and the review time create a decision. This activity is distinct from sleeping and is not a completed intention merely because time passes.

Each choice identifies kind, purpose, target or topic, place, and the information supporting the expectation. At selection, create a durable activity with a unique ID, owner, intention ID, start time, review deadline, condition and status. Record when it ends and why: observed condition, review due, interruption, cancellation or scenario end. Review means a decision is due, not that the expectation was fulfilled. The person may continue, take another approach, change intention or respond to the situation. Continuing starts a new review interval from the current time while preserving the original start and total elapsed wait for context. Never produce a one-second repeated wait merely because a previous retry deadline passed.

A newly selected intention gets a feasible approach decision before the person can replace or abandon it at the same game-time boundary. A material observed event, urgent need, wait review or approach outcome can still justify reconsideration. When a person abandons an established intention, they enter the configured ordinary downtime before another goal decision; a newly perceived event can interrupt it. This prevents repeated goal selection from consuming decisions without advancing time while leaving Jev in control of the subsequent choice.

Use initial review bases of 10 minutes for an expected person, 20 minutes for information and 60 minutes for a safety stay. For patience 1-10, multiply the base by `0.5 + patience / 10` and round to integer seconds. Save the bases and trait in the snapshot. These are initial tunable assumptions, not guaranteed human behaviour. Relevant perceived events and urgent physical need may interrupt earlier. Normal passage, unobserved events and panic increments do not. A specific event that is both the wait condition and an interruption yields one decision with both applicable reasons.

The review deadline is separate from retry eligibility: a repeated failed approach to the same target stays subject to its configured cooldown unless relevant new information permits retry; unrelated approaches remain available. A wait can continue past that cooldown. The engine must not mistake an unhelpful answer for new information merely because it is repeated.

## Ordering, interruption and recovery

At a boundary apply elapsed needs and panic, resolve due physical activities and world events in the existing deterministic order, then determine what each person perceived and which wait conditions were observed. Coalesce simultaneous completion, review, urgent need and interruption into one frozen decision request per person. Preserve current activity progress and original purpose for an interrupted wait. If Jev continues after an interruption, schedule a new review from that decision while retaining total wait time; if the expected event is already observed, offer relevant next actions instead of pretending it is still pending. Changing intention, stopping the wait, death or escape cancels its owned deadline. Stale events must not fire after cancellation, restart or fork. End-time events resolve before scenario completion under the existing ordering.

Do not call Jev for routine travel, passage or incremental panic changes. Handle pauses, worker restart, partial decision batches, retry and the same-time cycle guard under the existing durable barrier. Persist the activity, concern, schedule, panic accrual state and recorded outcomes in checkpoints and use recorded answers and random state for replay and forks.

## History and Jev packet

Represent meaningful history as structured records with a stable ID, time or interval, kind, participants, location when known, outcome, provenance (`generated_background` or `simulation`), and references to supporting events where applicable. A person's history contains only their own experiences and reports available to them; distinguish a report from verified personal observation. Retain full recorded history for inspection and replay. A small generated baseline and shared pre-start events are future stage 2 work; this stage must support that provenance without inventing unrecorded shifts or breaks.

For each typed choice request, construct a bounded, deterministic summary from that person's perspective. Include:

- Identity and profile: name, age, role, traits including patience and composure, skills, priorities, needs, health and current panic. Include gender if present; generation of gender is stage 2.
- Situation: scenario clock, elapsed time, location, people they can see, relevant known places and connections, and observations or reports with source and time.
- Purpose: active and paused intentions, current or just-ended activity, waiting purpose, expected condition, time waited, review reason, and relevant unresolved concerns with their causes.
- Relationships and personal history: directional relationship and trust with people relevant to the choice, recent relevant activity and attempt outcomes including repeated failures, plus an explicit unknown where prior activity is unavailable. Do not assert a last break from a missing record.
- The engine-generated options with meaningful labels and stable IDs. The provider packet remains a typed choice question; validate the answer against the frozen options and preserve request, answer and evidence.

Prioritise information tied to the current intention, wait, nearby participants and decision reasons, with a deterministic limit and ordering to stay within the existing provider context limit. Never silently discard the reason for a decision or a relevant active concern; if required context cannot fit, fail visibly rather than omit it. Do not send global hidden state or every person's complete history. The UI can show operator-visible world truth, clearly distinguished from individual knowledge.

## Observability and evaluation

Show the scenario clock and elapsed time clearly, and present a person's current wait or stay, purpose, start, elapsed duration, review time and recorded outcome. Surface current panic, composure, patience and relevant concerns with causes, plus relationship and activity history where available. Explain why a decision is due. In timeline and playback distinguish generated background from recorded simulation activity, and do not represent an expected event as a guaranteed outcome.

Expose enough run progress to diagnose slowdowns: committed game time, wall-time progress, decision batch size and recent decision/boundary activity. A repeated short-wait pattern should be inspectable with its person, reason and timing. Exact display and measurement windows belong in the implementation plan; diagnostics must not change simulation behaviour or require paid provider calls.

Evaluate a bounded run and several individual histories, including a no-news wait, an observed arrival, safety stay and an interrupted wait when available. Report elapsed game time, decision counts, repeated choices and any failure. A single run is exploratory evidence, not a claim about typical outcomes. Existing test runs can be cleared when incompatible; do not silently replay old snapshots using changed rules.

## Acceptance

- At elapsed zero all user-facing clocks and Jev context show Day 1 18:00; midnight and the seven-day boundary are correct, with elapsed-time scheduling unchanged.
- Jev receives a person-specific typed choice request with the relevant profile, situation, reasons, concerns, waiting context, relationship and history; hidden facts are excluded and generated background is labelled.
- Generic purposeless waits are absent. Grounded person and information waits complete only on perceived relevant events; an ungrounded expectation is not offered. Safety stays can be reviewed without a fabricated completion.
- Patience affects review timing, the same person can wait differently for different purposes, and repeated continuation creates a fresh interval. Relevant interruptions and urgent needs prompt earlier decisions without repeated per-second calls.
- Panic changes deterministically from grounded concerns and recovery, remains bounded, and appears in subsequent decision context. Its change by itself does not create decisions or dictate a choice.
- Restart, cancellation, simultaneous reasons, playback, replay and fork preserve the recorded wait and pressure state without duplicate or stale effects. Version handling must prevent prior incompatible runs being interpreted under new rules.
- Automated behaviour coverage exercises clock rollover, knowledge boundaries, review and interruption, panic across different elapsed-time partitions, history provenance and replay. Demonstrate that meaningful new tests fail for the behaviour they protect before restoring the fix.

## Planning decisions

Set concrete, bounded concern severity and panic rates, initial panic and trait distributions, precise evidence that justifies each wait, and source-specific information matching. Define how the history summary selects and caps records, how the operator can inspect its source, and which metrics are inexpensive to collect. Establish a version and disposable-run transition strategy before implementation. Evaluate these choices against the existing Jev context limit and the open PR's actual code.
