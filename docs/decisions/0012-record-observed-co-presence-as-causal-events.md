# ADR-0012: Record visible co-presence as person-specific event observations

- Status: Accepted
- Date: 2026-12-08
- Supersedes: None
- Amends: [ADR-0011](0011-location-offerings-as-data.md)

## Context

Place offerings, staff tasks, requests and communications bring people into contact. Later playback and relationship work must be able to explain who took part, what each person actually observed, what triggered an interaction and what happened next. Reconstructing this from locations or global event logs would grant people knowledge they may not have had and would make causal links ambiguous.

## Options considered

- Infer witnesses later from recorded location snapshots. This can miss timing and concealment changes, and risks assigning knowledge from state the person never saw.
- Add a free-form social-story generator to describe every co-presence. This would add an unbounded interpretation layer and could invent motives or conversations.
- Record observable event participation and person-scoped observations when the event occurs, linked to the source event. This adds compact evidence while leaving interpretation and future social choices to later stages.

## Decision

When an offering starts in a shared location, record the actor, visible co-present observers, offering identity and outcome in a stable event. Give each eligible observer a source-linked entry in their personal history, respecting presence, visibility and condition at the time. For routine arrivals and departures, physical presence defines who could notice; a deterministic seeded attention check selects who actually does. Scenario values define base movement salience, the boost for a relevant expectation or active concern, and the attention fraction available to someone in an active activity. Divide salience by the attention load of the visible crowd; persist selected observer IDs on the movement event. Resolve attention and relevance for same-boundary motion from a frozen state before applying observation effects. The first-hotel v9/v7 arrival settings use provisional 8,000-basis-point salience and 5,000-basis-point available attention while engaged, with crowd division; they are saved mechanics and retained by v10/v8. A witnessed guardian/dependent departure may establish a separation concern; a family arrival is decision-worthy only when it resolves a separation recorded before that arrival or matches another active concern. Family relationship alone does not make an arrival decision-worthy. Linked room entry and exit outcomes remain separate causal records, but do not automatically notify every occupant. An observation enters that person's history, but does not by itself enter the pending interruption queue or wake Jev. Wake a person when a noticed event changes a relevant expectation, active intention, task or immediate concern. Carry the same source-participant-observation-outcome pattern into tasks, requests and communications as those systems are implemented, defining separately which events warrant an immediate decision.

These records are evidence for future choices and playback; they do not imply that observers interacted, agreed, learned hidden availability or changed a relationship. More detailed social encounters, shared memories and emergent-story systems remain separate future work.

## Consequences

Later trace and relationship features can rely on causal links created at the time instead of inferring witnesses from snapshots. Person-specific observations add replayable state and must remain private to their owners in decision context and UI. Motion attention uses stable seed/event/person inputs, so replay does not reroll perception. Each new event type must define participants, candidate observers, how attention resolves, source links and outcomes without adding same-time Jev calls for passive observation.
