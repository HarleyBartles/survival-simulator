# Simulation codex and personal knowledge interface

Status: discussion draft, 9 December 2026. Imported from the v2 scratch prototype during the transition audit. It is a design input, not an accepted implementation contract. Refresh it against the v2 branch and create a just-in-time plan before execution. Existing simulation code is prototype evidence, not a compatibility constraint. No library or engine replacement is selected by this document.

See the [first-version audit](first-version-audit.md), [feature map](feature-map.md) and [v2 roadmap](roadmap.md) for current disposition and sequencing.

## Purpose

Give the engine, Jev, the viewer and contributors a shared, precise vocabulary for people, situations, knowledge, activities and choices. Build each person's decision view from what that person can perceive, has experienced or has been told. Retain enough evidence to explain and reconstruct that view. Jev chooses between typed options; the engine establishes possible actions and resolves their consequences.

## Vocabulary and contract

The codex is the authoritative catalog of stable concept identifiers, definitions and relationships. A definition declares its scope, type, examples, distinctions, scale and units where relevant, and rules or policy references. Human-readable names and packet wording are tied to those concepts and reviewed as behavior-affecting changes. Typed validation and generated schema may help enforce structure; they do not prove meaning or visibility. Avoid redundant copies of definitions as independent authorities.

Initial terms: world state (physical reality), evidence (a person's sourced observation, experience or report), observation (personally perceived event or condition), report (a claim received from a source), understanding (a person's current sourced view, possibly uncertain), pressure (a changing unmet need), intention (chosen goal), opportunity (a potential course of action with a reason), option (a concrete choice offered now), activity (timed execution), outcome (what occurred), and event (record of a happening). Unknown is distinct from false, neutral and disputed. Panic, composure and perceived danger are distinct concepts. A pressure definition describes endpoints, direction, rates, units and engine effects; normalized values are not automatically probabilities.

## Evidence and personal understanding

Evidence is owner-scoped and includes stable ID, subject and predicate, typed value, evidence kind, source event and source identity where applicable, learned-at time, time to which the claim refers, and provenance. Generated history, direct observation, experience and report remain distinguishable. The engine never inserts world truth into a person's view merely because it exists. Co-location establishes possible exposure; perception and attention establish what was noticed. A passive observation does not by itself schedule a decision.

Current understanding is a derived, explainable projection of evidence under a fact-type policy. It can carry supporting and conflicting evidence, source, temporal scope and uncertainty. Preserve past evidence when a projection changes. A correction changes the current view and its effective time without rewriting what the person knew at a prior decision. A report preserves the chain of attribution; a reported event is not a direct observation. Identity recognition is separate from true identity; a misidentification can be corrected without rewriting history. Do not expose hidden identifiers or actual roles through descriptions, option IDs, or ordering.

Policies are registered by typed fact definition, and reusable across scenarios. Examples: historical occurrence remains a dated record; last sighting is a dated observation rather than current location; an ongoing role understanding persists provisionally and can be corrected; availability failure records what was discovered then, and later evidence or a relevant known change can justify reconsideration. Expiry means stale or unknown, not false. For conflicting reports, keep the accounts and source; do not choose solely by arrival time. Different time claims can both be true. No universal numerical confidence or truth score is required.

The interface supports recording evidence idempotently, querying a person's view at a boundary, resolving a typed fact from evidence, inspecting its supporting and contrary sources, and retrieving the historical view that informed a recorded decision. Deterministic rules derive straightforward person-scoped facts; interpretations involving motives, trust or consequences remain Jev choices unless a later explicitly designed rule supports them. New facts and policies must define evidence requirements, staleness, correction, conflicts and provenance. A named handler is acceptable for genuinely different semantics; no general rule language is assumed.

## Packet and relevance

The packet contains a consistent self profile and current pressures, current intention and activity, clock and known location, decision reasons, person-scoped current perceptions, selected relationships, relevant known facts and history, and typed options. Each option includes a stable ID, concrete action and goal, person-visible reason, and known duration, expected effects and uncertainty where applicable. An expectation is not a promise. Never state hidden feasibility, stock or risks as known to the person. Keep a frozen packet and offered options with the answer and outcome.

Build a person-centred view: a compact roster of currently perceived people, richer information for personally relevant people, and a smaller view of others. Richness depends on both knowledge and relevance, not relationship alone. The model can use graphs without requiring a graph database. Always preserve evidence needed to distinguish a current sighting from a report or last sighting; apply explicit limits and truncation so packets remain bounded. Selection rules and limits require evaluation against representative packets; do not silently replace them with provider relevance scoring.

## Worked examples

1. Sam behind the bar, in hotel uniform and polishing glasses: a guest who noticed these cues can have a sourced inference that Sam appears to be serving at the bar. It is not proof of Sam's job. After Sam serves the guest, the guest has evidence of that interaction; the packet can summarize Sam as the person who served them at the bar and include current visible activity. A claimed name and role are attributed to the speaker. A later correction revises the view but leaves the original evidence available.
2. Craig Melendez in run db1be24f-d1ee-4cca-83f8-71e7e7b92784 has an initial-party-placement last-known record for person_12, an orientation fact about room-cleaning requests and generated shared travel history. These are different sources and clock domains. The companion's actual current location must not be substituted for the last known record. Bootstrap and live times must be interpretable without conflating their clocks.
3. At 19:00 Maya reports that she saw Sam in the kitchen at 18:35. At 19:05 the guest sees Sam in the lounge. The current direct sighting is 19:05; the earlier report remains attributed and does not contradict a subsequent move. If Maya and another source report incompatible accounts of the same occurrence, the view can present both rather than silently resolving truth.
4. A guest discovers no meals at the restaurant. The failed attempt is personal evidence of availability at that time. A different guest does not acquire it without perception or communication. A later credible report or direct observation may change the first guest's view; unseen replenishment alone must not update it.
5. A person hears a warning during a task. Only a delivered or perceived warning is evidence; the same event can be passive for another person and decision-relevant for the recipient. Any resulting interruption, decision and outcome link back to that evidence.

## Persistence, replay and integration

Persist evidence, state changes, scheduled work and causal links in a recoverable boundary. Freeze person-specific requests and choices before provider calls, hold no database transaction while waiting for Jev, persist successful responses, and validate ownership and state version before deterministic commit. Replay uses recorded requests, responses and random outcomes, not new provider calls. Model same-time phases and conflict ordering explicitly. A current view or cache is a rebuildable projection, not a second competing source of truth. Storage architecture remains open; compare bounded indexed projections with in-memory state and measure.

## Validation and open decisions

Exercise two people with different observations, outdated and conflicting claims, correction without historical rewriting, hidden world changes, observed availability failure, and a person-centred packet with bounded relevant detail. Validate source privacy, deterministic boundary order, restart during a decision batch and replay without external calls. Inspect real decision traces and multi-seed behavior; wording and option order should be evaluated with Jev, not assumed neutral.

Open: exact first fact types and policy parameters; packet selection and size limits; when a report or inference changes a decision; identity ambiguity; evidence retention and projection performance; the persistence and scheduling stack. Evaluate candidates through bounded experiments before selecting them. This draft does not approve replacing the current engine or imply any existing behavior must be preserved exactly.
