# Hotel outbreak simulation - first version

## Purpose

Create an inspectable, seven-day simulation of 100 individual people in a storm-stranded hotel during a zombie outbreak. World rules determine physical consequences; Jev makes individual decisions using each person's profile, knowledge, history and situation. The run produces a record from which the user can understand what happened and explore interventions. Graphics can be simple.

The first scenario is a foundation for other worlds, including larger populations and different crises. It does not attempt to simulate the wider region person by person.

## Starting situation

It is early evening at a remote coastal hotel. A severe storm has blocked the road and disrupted communication. Guests and staff are sheltering normally, expecting to wait out the storm. The hotel has food, water, power and limited fuel. There is no panic at the start.

There are 80 guests and 20 staff. Staff comprise one manager, three receptionists, four kitchen staff, three restaurant or bar staff, four housekeeping staff, two maintenance staff, two security staff and one person assigned first aid duties. Skills may also come from people's backgrounds. Jobs give relevant knowledge and access, not prescribed actions.

One guest begins bitten and shares a bedroom with someone they care about. Neither understands the infection initially. Their movements determine where they are and who is present when the guest turns. Generate households, relationships, roles and locations coherently; retain the generated starting setup for comparisons.

The hotel has individual guest bedrooms and corridors on two upper floors, stairs, a ground-floor lobby and reception, lounge, restaurant, kitchen, staff and service areas, a main exit and service exit. The modelled outside includes a car park and road. Connections, doors, locks, keys and barricades govern movement. Food, water, first aid, phones, vehicles, fuel and power are finite or have explicit availability.

## People and knowledge

A generated profile includes identity and role, baseline health and abilities, skills, dispositions, priorities, relationships and relevant experience. Current state includes location, health, needs, fatigue, stress, possessions, plans and relationships. Personal history records relevant experiences and decisions.

People receive observations limited by their location and the environment, and structured communications such as observations, warnings, requests and intentions. They retain beliefs and their sources, which may be incomplete or wrong. They can infer that zombies follow sound and light and share that belief; they do not automatically know the simulation's rules. Relationships and trust can change through events. A profile influences decisions without forcing a particular response.

## Outbreak and world rules

Bites transmit infection. Turning occurs after a scenario-configured delay of 4 to 30 hours. Symptoms may precede turning; people do not initially understand their meaning. Zombies move towards sound and light they can detect and attempt to bite people they encounter. They cannot plan or open secured doors, and eventually stop moving. Distance, walls and doors affect detection and movement. Exact detection, attack, door strength and zombie activity values are scenario configuration to tune through runs.

The world updates physical state and applies rules for movement, needs, resources, infection, encounters and environmental changes. People can attempt actions including moving, staying or hiding, observing, communicating, operating or barricading doors, helping or persuading others, searching or using objects, contacting help, escaping, defending themselves and restraining someone. Available choices reflect what a person believes possible; resolution checks actual conditions. A bedroom door locked against entry can still open from inside where its configuration permits.

The outside outbreak is already underway, although hotel occupants do not know its extent. Outside conditions and responses change over time, affecting communication, road access and the hazards of leaving. No organised rescue reaches the hotel during the run. People can leave and return while inside the modelled area. Crossing its boundary records an escape alive, with later fate unknown.

## Time and decisions

Advance routine world activity in steps, initially five simulated minutes. Use shorter event-driven moments for encounters where timing matters, such as a turning, attack or flight. A person needs a new decision when an activity ends, their situation changes materially, or information may change their plans. A bitten person can attempt to flee or act before turning.

At a decision moment, build each person's context from their profile, current state, relevant personal history, perceived situation and available actions. Jev selects an action; the engine validates it against the offered choices and resolves the attempt under world rules. Decisions at the same moment use the same starting view. Resolve conflicts using positions, action duration and physical constraints, with a recorded random draw for genuine ties. The world advances only after all required decisions for that moment are valid.

Use the same Jev API routes as Sheg through a dedicated adapter. The installed Sheg implementation supports TypeSafe System One and OpenRouter decisions using authenticated JSON requests. Confirm the current provider contract and credentials during implementation. Record the request context, offered actions, answer, provider/model and available usage information. The amount of decision-making delegated to Jev can evolve with experience.

## Runs, intervention and replay

Runs are hands-off by default. The user can pause, inspect, send a structured message over the hotel's public announcement system and resume. The system must have power and be functioning; only people within reach of working speakers receive the message. People decide their own responses. Record the intervention, its timing and recipients.

Persist the starting setup, scenario rules and configuration, random state or draws, decisions, interventions and resulting events. Replay recorded history up to an intervention without calling Jev again for those decisions. After the intervention, new decisions can cause the branches to diverge. A seed alone does not guarantee repeated Jev answers. Preserve enough information to inspect and compare runs without implying that a single comparison proves a general causal effect.

The run ends at seven simulated days, or earlier if no person remains in the modelled area able to act. Report each person's status, including remaining, escaped, infected, turned or dead, as applicable. An outbreak contained in one room is a valid outcome.

## Failures and recovery

Retry transient Jev failures a limited number of times. If a decision still fails, or the response is invalid, pause the run and display the person, decision and reason. The user can retry or stop. Retain completed answers from the same moment, and do not apply that moment's actions until all required answers are valid. Do not silently invent a fallback decision.

## Application and first UI

Use Django and Django REST Framework, MySQL in Docker, and React with TypeScript. Keep the simulation engine in a distinct package within the Django project. Run simulations in a separate worker so the web application remains responsive. Select the worker mechanism during planning. A Jev adapter isolates provider access from simulation rules.

The initial interface provides scenario generation, run controls and progress, a simple view of connected hotel locations and occupants, an event timeline, individual inspection, announcement intervention and a final status report. Person inspection shows profile, current state, relationships, knowledge and decision history. It also exposes a paused decision failure and retry or stop controls. Polling is sufficient initially.

## Validation and scope

Validate observable behaviour, including configured infection and turning, knowledge boundaries, simultaneous and conflicting actions, physical constraints, saved decisions and replay, interventions, and failure recovery without silent advancement. Tests should be capable of failing when the behaviour they cover is broken. Inspect actual runs to assess whether profiles and situations yield useful variation.

Detailed tuning of probabilities, quantities, population generation distributions, interfaces and implementation technology for the worker belongs to planning and iteration. The first version does not require graphics beyond the functional interface, a region-wide population simulation, free-form conversations or additional intervention types.
