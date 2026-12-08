# Families, children and identity

## Purpose and sequence

Give the hotel population varied, replayable identities and meaningful relationships, then let family ties shape decisions and care. The work follows purposeful waiting and evolving relationship importance. It builds on the current direct Jev Choice packet and does not restore live context scoring or grouped decisions.

Deliver this design in three dependent increments so each one has a useful, reviewable result:

1. **Identity, family graph and background:** generate reproducible identities, family and companion relationships, guardian responsibility and a small shared pre-start history. Expose the information in Jev context and person details. This is the next iteration.
2. **Child agency and guardian-led travel:** model age-appropriate responses to a guardian's travel request, give the guardian a chance to reconsider, and move willing participants together.
3. **Separation and reunification:** model temporary care, last-known-location searches and reunion attempts, with immediate danger taking priority. This is the current increment.

Do not mark the family stage complete until all three increments are merged. Hotel duties and a simulated pre-start hotel period remain later roadmap work.

## Identity and population

- Keep a 100-person hotel population: 80 guests and 20 staff. Every staff member is an adult. New snapshots store all generated identity data so replay never regenerates it.
- Form the guest party and family graph before assigning room locations. Keep person IDs stable (`person_1` through `person_100`). The first two guests remain adults who care about each other, share a room at the start, and include the one initially infected person.
- The opening population has 40 guest rooms with these party sizes: 12 solo guests, 18 pairs, eight groups of three, and two groups of four. Within those groups, include 13 child-raising families: five guardian-child pairs, six two-guardian families with one child, and two two-guardian families with two children. This yields 15 children. The remaining room parties are adult partners or friends. This is an initial scenario profile, not a claim about real hotel populations.
- Include five children in each age band: 0-6, 7-12 and 13-17 years. Give each child at least one adult guardian who is present in the same starting party. Parent ages are adult; assign plausible adult ages independently. Use integer years.
- Generate gender as one of the named values `female`, `male` or `nonbinary`, as descriptive profile data. It does not directly modify competence, bravery, speed, trust or decision eligibility. Generate forenames independently of gender so names do not impose gendered mechanics.
- Use the pinned Python Faker package with English locales `en_GB`, `en_US`, `en_CA` and `en_AU` for broad, varied names. Store `given_name`, `surname`, and the composed display `name` separately. Make surnames unique across unrelated party groups; family members may share one, while partners or other relatives may use different surnames. Names never create relationships.
- Seed Faker's instance and the family generator's `random.Random` from a dedicated SHA-256-derived stream based on the run seed and generator identifier. Do not consume or alter the simulation's existing random stream. Record the generator identifier and Faker version in snapshot configuration. Pin Faker to an exact patch version in both dependency files; its datasets may change between patch versions.
- Every guest party receives its own guest room, and family members share that assignment. At the initial state, guests know and can route to their assigned room and public spaces; routine choices do not send them to another party's bedroom. This is not a permanent access ban: a later host invitation or an emergency shelter choice may grant a temporary destination under explicit engine rules. Roommates who are not family remain friends or acquaintances, not family by shared room. Staff retain their role and are not assigned children or family ties by default.

## Room access over time

- The initial snapshot assigns each guest party a private room and excludes other parties' bedrooms from routine guest routes. A party's assigned room is distinct from its current location; guests may currently be in public spaces.
- Do not treat room knowledge as entry permission. A visitor can go to a room door and request entry; the host receives a decision informed by who is asking, why, and the current situation. The host can open the door and grant scoped access or refuse and keep it closed.
- After a refusal, the visitor remains outside and gets a new decision about what to do next. Do not route through the closed door or silently retry the request. An absent or unresponsive host does not imply consent.
- A granted invitation or emergency refuge makes the room a known, permitted destination for the appropriate person and duration. Staff permission is role-based and separate from navigation knowledge: housekeeping and hotel management may have work access, security may have specifically defined security access, and kitchen staff have no routine guest-room access. The engine checks that permission at the door. Immediate danger may change which shelter requests the engine offers, with the reason represented in both decisions. Do not silently reveal occupancy or override an explicit refusal.

## Relationship and care model

- Relationship edges are directed. Each owner has their own trust value, importance value and short relationship description for the target. Initial trust ranges 1-10; importance begins at neutral 0.5, independently of trust. Existing Jev normalization maps these values to `[0,1]` at the request boundary.
- Preserve the existing companion relationship behavior while adding explicit `relationship_role` values such as `parent`, `child`, `sibling`, `partner` and `friend`. Preserve `kind: companion` for people who can reasonably be chosen as a companion; acquaintance remains a distinct weaker relation.
- Keep guardian responsibility separate from trust and general relationship importance. Store each child's guardian IDs and each guardian's dependent-child IDs. A low-trust parent remains responsible for care unless the simulation records that responsibility ending or transferring.
- Generate relationships independently in each direction. Include close, ordinary and strained ties, with a short concrete context such as `close and protective` or `care remains, but they argued during the trip`. Do not derive a relationship from a surname, room, age or trust score.
- Relationship-weight updates continue to use the current owner-specific Noul/Score phase. A family role does not give an edge an automatic high importance, and a failed update keeps the previous weight.

## Structured background and shared history

- Give each person a small generated personal baseline and give each party one or more shared events for people who know each other. Background is generated once, stored in the initial state and copied into snapshots; replay uses those exact records.
- Use structured history rows with stable IDs, `kind`, integer `time` in elapsed seconds relative to the 18:00 start, `participants`, `provenance: generated_background`, and a short description. Pre-start events use negative elapsed seconds. Keep the rows in chronological order.
- A shared event uses one stable event ID across its participants' individual histories. Only its participants receive it. A person's context never gets another party's private history. Solo guests and staff still receive their own baseline entries; do not invent shared history for people who do not know one another.
- Generated background is not an event in the live timeline and does not change needs, locations, infection, resources or relationships by itself. If a background event explains a strained relationship, its participants may know the event; unrelated people do not.
- Current history compaction remains deterministic and owner-local. Keep recent history records and summarize only repeated older entries as already specified in v6, with source IDs and provenance.

## Jev context and presentation

- Version the snapshot and person-state semantics together. For the identity and relationship schema change, new runs use one current version only; do not migrate old snapshots. The API and worker must both report the same current version before start. Clear disposable incompatible runs when needed, as previously authorized.
- Direct Choice receives integer age, gender, forename and surname, family ID/role, explicit guardian/dependent relationships, directional trust, relationship importance and description, structured personal history, and the complete feasible option list. Add field meanings and boundaries to the versioned context contract. Do not include actual locations or hidden state of relatives unless that particular person has learned it.
- The engine owns physical facts and rules. Jev selects among choices built from the person's current knowledge and the scenario. It does not invent legal actions, assign care responsibility, move people, or determine whether an event occurred.
- Person details show identity, family role, guardians, dependents and relationships with names and direction. Show generated background as pre-start history, clearly distinguished from run events. Existing hotel map and playback remain the sources for current location and actual modeled state.

## Child agency and shared journeys (increment 2)

- Children ages 0-6 cannot navigate independently. When their present guardian requests a journey and no immediate danger blocks it, the engine normally includes them with the guardian without a separate Jev call. An immediate threat can interrupt the group and separate them.
- Children ages 7-12 can follow, hesitate or refuse through their own typed Jev choice. The request, the guardian's identity, destination, relationship and current situation are visible to the child. Do not hard-code a follow percentage; Jev uses the child's own profile and circumstances.
- Teenagers ages 13-17 can agree, negotiate, hesitate, refuse or travel independently. Negotiation means proposing an alternate destination from the teen's own engine-generated feasible locations; a guardian may accept or decline that proposal. If a teen refuses or the guardian declines, the teen remains eligible for their own feasible decision. Their choice does not require the guardian's permission to be valid.
- A guardian asks before leaving with dependent children who are present and able to perceive the request. Children respond independently when they have agency. After a refusal or hesitation, the guardian receives a new decision that includes those responses and can reconsider. The engine never silently removes a refusing child from care.
- While a family travel request awaits child responses or guardian review, it is the guardian's only active travel choice. Do not offer new travel or care proposals until that request is resolved or invalidated.
- A guardian's proposal is a visible, recorded request to every child whose response is required. It can prompt an immediate response during timed rest or waiting without deleting unrelated observations. If the child hesitates or refuses, preserve the existing activity and its completion time. If a companion is visibly co-present, keep contact local even when their stored last-known location is stale. If the guardian stays after a child disagrees, record the attempted approach and response; suppress that same approach for the configured retry delay while leaving other feasible approaches available. A child in a still-valid unresolved request or an actual member of a traveling family group is not enrolled in another same-time proposal; reservations release when the request is resolved or the journey arrives, is interrupted or is cancelled. A second guardian can proceed only with other available participants.
- If a participant's death, turning, separation, concealment or material observed danger invalidates an open request, the engine durably cancels it before resolving the ordinary decision. Clearing the triggering observation later never revives the old request.
- Once the group is ready, the engine moves willing participants along the guardian's known route at the slowest member's pace, recording the group, members, route, interruptions and arrival. Young children can follow without independently knowing every route edge. A blocked route or immediate threat may interrupt and separate people; bystanders learn only what they can perceive.
- A person with an active travel activity is in transit, not present at the last recorded space. They do not perceive arrivals or departures at that origin, and those events do not interrupt the journey. They may perceive an arrival when they are actually present at its destination.

## Separation and temporary care (increment 3)

- Store each person's most recent observed location for each observer as a record containing target person ID, location, observed time, source event or report ID, and source kind. A new sighting replaces that observer's previous record. Do not reveal a missing person's actual location to a relative without a new observation or sourced report.
- Update these records only when the observer can perceive the person's arrival/departure or receives a report from a named source. A source-less engine fact is never a report. Keep generated starting placements distinct from later sightings; party members may know the initial shared placement only where the scenario explicitly gives them that knowledge.
- Separation creates age-appropriate choices using last-known locations and feasible routes known to the searching person. A young child cannot independently plan a multi-space search. Children can call for help or accept/reject an offer according to age and danger. Never expose a true location merely to make the search resolve.
- A child can call for help once per observed separation, then waits purposefully for an adult response before reassessing. An adult who encounters a visibly unaccompanied child can offer help. Only one pending or active temporary-care relationship can exist for a child; offers expire when either participant leaves or becomes unable to respond, and accepting one offer expires competing offers. Older children can accept or refuse. For children ages 0-6, an eligible offer establishes a temporary caregiver through a deterministic engine rule after recording the offer; this does not replace or erase the original guardian. Do not transfer care based on an unobserved or unaccepted adult claim.
- Any capable adult, including a guest or staff member, may offer help while physically present with the child. Reunion requires the child, temporary caregiver and living, capable, visible original guardian to share a location.
- A temporary caregiver with a sourced reason to believe the original guardian may be found should be offered a reunion intention unless immediate danger makes shelter the urgent choice. The caregiver chooses whether to search, where to search from their observed knowledge, and whether to stop. The engine resolves travel, sightings, safe co-location, and reunion from recorded state.
- If the temporary caregiver also has dependent children present, a care journey carries the temporarily cared-for child and routes the caregiver's own dependents through the existing age-appropriate response and group-travel rules. Arriving at a leisure location or choosing a care destination does not imply that the person intends to rest there.
- Search attempts visit only known, feasible destinations and never enter private rooms without an existing permission. A closed door blocks reunion; it can create a new visible ask-for-entry interaction, but guest invitation/consent and staff access remain in stage 5d. Never silently bypass a locked door.
- Record care offers, responses, transfers, reunion intentions, attempts and outcomes with actor IDs, time, source/basis, and event IDs. Preserve the original guardian relation while temporary care is active. End temporary care after a recorded reunion or documented terminal outcome (child or caregiver dies, turns, or escapes). Adult-to-adult handoff is deferred until authority and acceptance are designed. Trust changes only after supported observed events; do not treat an unverified claim as fact.

## Boundaries

- Do not add a general social graph, reputation system, promises, crowd coordination, hotel-wide search, or simulated childhood histories.
- Do not simulate the ordinary hotel period before 18:00 in this stage. Generated background is bounded person-specific history, not a second simulation.
- Do not retain old snapshot readers or convert old run records. User-authorized test runs are disposable during the schema iteration.

## Acceptance criteria

- A seed deterministically produces 100 people, 80 guests, 20 adult staff, 40 guest rooms, 15 minors across the three age bands and at least one guardian for every child. A different seed changes generated profiles, while Faker use does not perturb the existing world-event random stream.
- The two initial infection-room occupants remain adults, mutually related, and together in their bedroom. Every unrelated party has distinct surnames; all generated relationship edges are directed and carry independently generated trust/context plus neutral importance.
- Every person has stored, structured, provenance-labeled pre-start history. Shared history IDs and participants match across owners, and no uninvolved person's Jev packet contains it.
- Jev's versioned direct Choice packet contains age, gender, family and care semantics, observed relationship details, and complete legal choices. Invalid snapshot or semantics versions are rejected before provider calls.
- Children respond by the defined age band; guardians can reconsider after refusal or hesitation; group movement follows modeled routes and pace; danger can interrupt; separated families can pursue knowledge-bounded reunion and temporary care.
- The person panel and recorded events show family/care information and distinguish generated background from live events. Replay reproduces generated identities, background, care outcomes and relationship updates without provider calls.
- New behavior tests fail when the family/guardian/knowledge boundary they cover is deliberately broken, and their assertions distinguish the intended path from equivalent outcomes through another path.
