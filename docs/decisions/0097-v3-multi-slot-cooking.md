# ADR-0097: Use saved per-cook capacity for v3 meal preparation

- Status: Accepted
- Date: 2026-12-31
- Supersedes: None
- Amends: [ADR-0034](0034-independent-meal-preparation-slots.md), [ADR-0058](0058-domain-owned-operations-in-run-simpy-runtime.md), [ADR-0075](0075-v3-run-scoped-meal-durations-and-timed-eating.md), [ADR-0076](0076-api-owned-v3-run-creation-defaults.md), and [ADR-0095](0095-v3-engine-driven-management-work-dispatch.md)

## Context

V3 previously allowed one preparing order per cook even though the Run already saved a per-cook `meal_slot_capacity`. The user chose three as the provisional default for new first-hotel Runs. Capacity must remain independent of restaurant seats, and every order needs its own durable owner and preparation deadline. A person must accept a real kitchen commitment before the engine may fill further slots; off-duty assistance remains voluntary.

The current Run-owned SimPy environment already reconstructs restaurant deadlines from SQL. It can project each cook's occupied capacity without becoming another source of assignment authority. V3 work offers are discovered by the engine, while the cook retains the accept or decline choice.

## Options considered

- Keep one order per cook. This avoids additional assignment state but ignores the saved per-cook setting and constrains otherwise valid concurrent work.
- Use a batch with one shared deadline. This cannot represent independent completion, slot release or recovery.
- Save each order's cook, accepted commitment and absolute deadline in SQL, then project occupied slots through one SimPy `Resource` per cook. This preserves explicit initial acceptance, deterministic mechanics, independent timing and rebuild after worker replacement.

## Decision

New v3 first-hotel Runs default to three preparation slots per cook. The API owns the default and validation; optional typed caller overrides are persisted on the Run and in its effective settings. Restaurant table count remains a separate seating limit. The current four-cook rota and its two scheduled cooks per shift remain unchanged. Per-person capacity derived from skill, a different rota, party dining and service guarantees are outside this decision.

An eligible cook first chooses to accept a real seated meal as shift duty or voluntary help. That selected order starts first. While its commitment remains eligible, the restaurant domain fills other free slots from eligible seated demand in deterministic `(arrival_order, person.code, pk)` order. The same rule refills newly freed slots and slots opened when another diner is seated. If all current preparations finish together while seated demand remains, the same atomic completion boundary uses the just-completed accepted order as the commitment source for FIFO refill. This source is not retained past the boundary when demand drains or another activity ends the commitment. Automatic fills inherit accepted choice and commitment as causal provenance; they do not create invented person choices or acceptance events. Declined or unavailable person/task pairs, departed diners, stale demand, a cook returning to the kitchen, and work beyond current duty or volunteer eligibility cannot be assigned implicitly.

Each order keeps its own start time and absolute preparation deadline. SQL remains authoritative for order ownership, accepted-work provenance and outcomes. The restaurant runtime projects one `simpy.Resource` per cook and rebuilds its requests and independent timers from committed SQL after worker replacement. A resource request does not claim an order or make a staff choice. Duplicate order ownership and durable preparations beyond the saved capacity fail closed.

Decision packets expose the Run's saved capacity, current preparation count, free slots and actual preparation duration, with the accepted first task and possible FIFO follow-on assignments described truthfully. API and MCP Run details expose the saved capacity and distinct active order deadlines; projections derive slot numbers from durable orders. The causal event stream records the accepted commitment once and every automatic fill. A remote cook's arrival persists the original acceptance on the order and starts preparation without recording that acceptance a second time. Automatic fills do not create provider choices. Existing narration remains grounded in the frozen owner packet and applied owner-choice history; if a consumer narrates these events, it must retain their source link and describe automatic fills as mechanics rather than a cook's additional choice.

This slice does not maintain compatibility machinery for older disposable Runs. If a schema or ruleset change makes such Runs incompatible, use the repository's named scoped cleanup procedure after verifying the complete affected scope. Current evidence Runs for this decision use first-hotel definition 22 and are retained only while the bounded evidence review needs their saved state.

The finite live observation compared two real System One seeds at each supported first-hotel guest count, starting at 18:00 and ending the next day at 18:00. Settings were four cooks, three slots per cook, 300-second preparation and 600-second eating; table counts were 1, 2 and 6 for guest counts 1, 4 and 12. All six Runs completed. Prepared and served totals include staff diners. Results were:

| Guests | Runs | Served orders | Left before seating | Peak simultaneous preparations | Automatic FIFO fills |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | 37, 38 | 12, 12 | 4, 4 | 1, 1 | 0, 0 |
| 4 | 39, 40 | 21, 20 | 3, 4 | 2, 2 | 5, 4 |
| 12 | 41, 42 | 35, 39 | 0, 4 | 5, 6 | 13, 20 |

Every prepared order began within 60 seconds of seating in these observations. The 12-guest Runs reached three active preparations on individual cooks; one reached six simultaneous preparations in the hotel. All four cooks reached three at some point in Run 42, but that does not mean all four were on shift together. The observed `left` orders were unseated. No off-duty voluntary kitchen preparation was observed. Provider submission counts ranged from 109 to 266 per Run; these finite observations do not estimate population frequencies or calibrate behavior.

For the supported range through 12 guests and six tables, retain the four-cook rota and the three-slot default. The observations show the capacity was reached and exercised, while no prepared seated order waited more than one minute to start and no order left after seating. Do not add cooks, tables or slots from this evidence. Reassess when a larger first-hotel population is actually supported, or when two independent full-day Runs at the current maximum show a seated meal waiting beyond its 15-minute patience or leaving while scheduled cooks repeatedly have all three slots occupied. If guests leave before seating while cooks have free slots, assess table access and service choices rather than increasing cooking capacity.

## Consequences

- One accepted kitchen commitment can service several independently timed real orders without repeated provider calls for mechanical FIFO assignment.
- SQL can reconstruct slot ownership and each deadline; the SimPy resource remains a disposable projection inside the shared Run runtime.
- API, MCP, packets, history and active-preparation projections must agree on saved capacity and actual occupancy.
- Existing food, meal, seating and staff activity contracts remain separate from cook concurrency. Later work may evaluate skill-based capacity or a larger hotel only with explicit scenario support and evidence.
