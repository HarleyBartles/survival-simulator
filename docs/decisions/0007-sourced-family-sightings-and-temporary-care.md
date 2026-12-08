# ADR-0007: Record sourced family sightings and temporary care

- Status: Accepted
- Date: 2026-12-07
- Supersedes: None
- Amends: ADR-0005, ADR-0006

## Context

Family separation requires people to act on what they have seen or been told, not on hidden world state. Version 8 stores companion locations as bare strings. The value has no observer-specific provenance or time, so it cannot distinguish a current sighting from stale knowledge, explain why a person searches a place, or safely drive a reunion. Temporary care also needs to coexist with the original guardian relationship and be replayable.

## Options considered

- Read current world locations when a person searches. This is simple but grants hidden knowledge and makes search outcomes unfair.
- Keep a bare last-known location. This preserves some uncertainty but loses the observation time and source needed to judge stale or reported information.
- Store observer-specific, sourced sightings and durable temporary-care records. The engine can generate bounded search choices from what each person knows and replay the resulting care transitions.

## Decision

Advance the sole current snapshot and Jev person-state contract to version 9, with no old-snapshot reader or migration. Persist a person's most recent observed location of another person as a record keyed by observer and target, carrying location, time, source event/report ID, and source kind. Only observations and sourced reports update this record. Decision context exposes only the deciding person's records and relevant derived age/care facts.

The engine owns eligibility, travel, physical co-location, care transfer, permission checks, and reunion outcomes. Jev selects among typed choices for age-appropriate search, accepting help, or pursuing reunion. Temporary care records its caregiver, child, original guardian, start time, basis, and end state without rewriting the guardian/dependent graph. A care journey also carries the temporary child and subjects the caregiver's own present dependents to the existing age-appropriate travel response and group-route rules. Care searches route to the child's sourced sighting even if the original guardian's hidden current location differs. If the guardian accepts a dependent child's alternate destination, retarget the whole group there and clear the reunion-search destination unless it is still the accepted destination. Care destinations use ordinary travel and do not silently start a rest activity on arrival. A further adult-to-adult handoff is not offered until an authorized receiving adult and acceptance flow exist. Reunion requires actual co-location and a legal accessible route. Search does not reveal hidden locations, infer them from another person's private state, or pass through a locked room door without permission. A person in an active travel activity is in transit rather than present at their last recorded space; arrivals or departures at that origin are not observed by them and do not interrupt the journey. Immediate danger that affects a traveler can still interrupt the journey. Immediate danger can make shelter the urgent choice and defer reunion.

## Consequences

- Search behavior can be explained from an observer's dated and sourced knowledge, including why a search failed or information became stale.
- Temporary care and reunion are durable, replayable state transitions while original family identity remains intact.
- Private room invitation/consent and staff access remain a separate stage 5d decision. Stage 5c cannot bypass a door to force a reunion.
- The API, worker, provider validation and playback must align on version 9 and its person-state semantics; disposable older test runs may be cleared.
- The accepted family design and JIT implementation plan define the option and event vocabulary; this ADR records the authority and state ownership boundaries.
