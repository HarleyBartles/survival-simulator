# Families, children and identity

## Purpose and scope

Make the 100-person hotel population more varied and give families meaningful behaviour during the outbreak. Generate identities and family relationships together, then let those relationships influence individual choices, shared journeys and reunification. This is the next simulation iteration; the separate simulation-loop bugfix comes first.

The existing simulation uses age for adults, a general trust trait and directional relationship trust. It generates names from small lists and assigns room companions without defining family roles. Event-driven intentions, travel and recorded playback are being developed in PR #4. This design builds on those mechanics once available.

## Identity and population

- Keep the 100-person hotel population and generate a mixture of solo guests, couples, friends and families. Include families with one or two adult guardians and one or more children. Staff are adults with their existing roles.
- Generate family and travelling groups before identities and room assignments. A shared room does not itself imply family. The original infected guest and the person they care about begin together in a room, before panic starts.
- Use a local seeded name generator, with Faker as the preferred candidate. Generate a wide variety of forenames and store forename and surname separately as well as a display name. Generate one surname per family where appropriate; related people can have different surnames. No surname is shared across unrelated families or individuals in the same run. Names alone do not create relationships.
- Generate and record age and gender for every person. Gender is profile context, not an automatic modifier to competence, bravery or movement speed. Age informs plausible roles, decisions and capabilities, alongside individual traits and physical condition.
- Generation is reproducible for a given seed and rules version. Pin the name generator version, isolate its random stream from simulation randomness, and save generated profiles in the initial snapshot. Replay uses those recorded profiles rather than generating them again.

## Relationships and trust

- Record family roles explicitly, including parent or guardian, child, sibling and partner; retain friend and acquaintance relationships. Each child starts with at least one adult guardian. Relationship direction matters: each person has their own view of the other.
- Keep general trust as a personality trait, separate from directional trust in a particular person. Generate some close, some strained and some mixed family relationships. Store a short, concrete description of the relationship, so Jev has context beyond a number.
- Care and guardian responsibility are distinct from trust. A strained relationship does not remove a guardian's concern or obligations, and family membership is not proof of high trust.
- Trust can change through a small set of clearly recorded experiences, such as help, abandonment or information that proves wrong. Changes need an observable cause and history; avoid guessing a person's intent or silently treating an unverified claim as false. Detailed rules and supported events remain an implementation design decision.
- Give Jev relevant relationship roles, directional trust, recent shared history and individual context. These influence choices without imposing a fixed outcome.

## Age and agency

- Young children, approximately ages 0-6, generally follow a trusted guardian. The youngest cannot navigate independently and need a caregiver to accompany or carry them. An immediate threat, including a guardian becoming visibly dangerous, can interrupt normal following.
- Children approximately 7-12 generally follow, but can hesitate, refuse or become distracted depending on the situation and relationship.
- Teenagers approximately 13-17 can disagree, negotiate, refuse and travel independently. Age and their own priorities inform their choices.
- These bands are design guidance, not fixed probability thresholds. Define exact capabilities and transitions during planning; observe real runs before claiming any numerical follow rate. Jev chooses where the child has meaningful agency, while the engine enforces age-appropriate physical capabilities.

## Shared journeys

1. A guardian chooses a destination and asks children in their care who are present and able to notice the request.
2. A child with meaningful agency decides whether to follow, refuse or hesitate. For a very young dependent child, the engine normally carries out accompaniment with the caregiver; danger can interrupt it.
3. If a child refuses or hesitates, the guardian gets an opportunity to reconsider before leaving. An immediate threat can interrupt this exchange.
4. When participants are ready, the engine moves them as separate people through the actual spaces, keeping the journey together at a pace the group can manage. Record the request, responses, membership, travel and changes so playback reflects what happened.
5. A blocked route, attack, refusal or other interruption may stop or separate participants. People who perceive a meaningful change get a decision; a person does not automatically know where someone else went.

For this iteration, a coordinated journey has one leading adult and children in their care. Other adults may travel independently toward the same place. Do not introduce a general crowd coordination system.

## Separation and temporary care

- Store each person's last observed location of the other with its time and source. Knowledge is personal and can become stale; the engine does not reveal a missing person's actual location just because they are related.
- Separation creates a reason to reconsider, subject to what the person perceives. A guardian may return to a last known location, search a known nearby space, ask someone for information or stay with another dependent child. A child may wait somewhere familiar, seek their guardian or ask a nearby adult for help, with options appropriate to age and situation.
- An adult who finds an unaccompanied child may offer help. A child old enough to make a meaningful choice can accept or refuse. For a very young child, the engine can model the adult taking care of them. Record temporary caregiver responsibility without replacing the original family relationship.
- A temporary caregiver should try to reunite the child with their guardian when they know where the guardian is, unless immediate danger makes safety more pressing. People still decide how to act; travel, sighting and reunion are resolved by the engine.
- Searching is local in this iteration: travel to a known place or ask a specific person. Reports retain their source and time and need not be correct or current.

## Interface and observability

Show age, gender, family and caregiver relationships, directional trust and relationship context in person details. Make shared travel, separation, last known locations, care offers and reunion visible in the timeline and playback. Distinguish observed information from actual world state in decision context; operator views may show the actual state with clear labels.

## Boundaries and follow-up

- Do not implement a hotel-wide search, promises and reputation system, complex social simulation, or multi-adult group coordination in this iteration.
- Before planning this work, fix and investigate the separate simulation-loop problem observed in the stopped run: choosing wait after an old attempt can produce repeated one-second waits and hundreds of Jev calls. Review repeated information seeking and add useful progress diagnostics as part of that bugfix round. This design does not prescribe a fix without that investigation.
- Existing runs are disposable during iteration. Do not reinterpret incompatible saved snapshots; clear test runs where necessary, as already authorized.

## Acceptance criteria

- A seeded population contains varied identities and valid family groups, every child has a guardian, staff are adults, and unrelated people do not share surnames. Replay preserves recorded identities.
- Relationships can be close, strained or asymmetric, and care responsibilities survive low trust. Jev receives age and relevant relationship context without hidden knowledge.
- A dependent child accompanies a caregiver; an older child can refuse; the guardian can reconsider; and an interrupted journey can produce a recorded separation without revealing unseen locations.
- A temporary caregiver can help a child and pursue reunion, with immediate danger taking priority when appropriate.
- Individual positions, decisions, relevant events and relationship changes are inspectable in the UI and reconstructible from the run record. Tests cover meaningful outcomes and demonstrate their intended failure modes.

## Decisions for implementation planning

Choose exact age capability thresholds, the population and family-size distribution, room allocation for families, and the small set of trust-changing events. Define the duration and state of a request/response exchange, how group pace and carrying work, interruption and reunion detection, and the evidence required for last known locations. These details should satisfy the behaviour above without introducing a general-purpose social system.
