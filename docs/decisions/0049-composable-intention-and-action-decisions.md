# ADR-0049: Compose reusable intentions and conditional action decisions

- Status: Accepted
- Date: 2026-12-16
- Supersedes: [ADR-0021](0021-choose-intention-and-first-activity-together.md)
- Amends: [ADR-0018](0018-typed-codex-catalog.md)

## Context

The accepted joint intention/activity option keeps provider calls low when the goal and first activity share one frozen state, but an intention's probability can grow with its number of concrete actions or destinations. It also makes multi-step goals awkward: an intermediate prerequisite or arrival can require another action while the current representation couples the goal to its first activity. The user selected a reusable typed domain model in which needs, things, locations/services, intentions, actions and decisions compose through the engine. Water is the first proving case; food, sleep and recreation are compatibility journeys, not additional domain-specific workflows in this slice.

## Options considered

- Keep the joint intention/activity choice for all decisions. This preserves ADR-0021's one-call path and legacy packet shape, but does not provide a distinct intention-level choice or a consistent way to continue a broad goal through intermediate actions.
- Add a water-specific intention/action flow. This could demonstrate water travel locally but would create a parallel protocol and need-specific engine branches.
- Use shared typed intention and conditional action phases. This adds a frozen boundary and potentially another provider call, but keeps the goal choice independent of the number of action/target alternatives and gives all domains one composable lifecycle.

## Decision

Use shared registered domain definitions and providers to derive feasible intention candidates from current needs, typed offerings and owner-specific knowledge. Deduplicate candidates by intention code so extra targets do not multiply the intention. The decision provider selects the intention when more than one feasible intention exists. When exactly one intention is feasible, the engine applies its sole candidate internally without a provider call, but persists that selection through the same run-locked, revision-fenced phase transition and causal event as a provider-selected intention. Only after the selection is committed does the engine freeze a separate action phase containing currently feasible typed actions and targets for the selected intention. A zero-candidate phase creates no request.

The engine executes selected actions through registered domain handlers, preserves an active intention across intermediate actions, and opens a fresh action choice after meaningful state changes such as arrival or a completed prerequisite. Domain definitions and handlers own their eligibility and effects; adding a need, thing, service, action or location offering must not require a need-specific branch in central phase orchestration. Do not advertise capabilities absent from typed scenario data.

The water journey proves the shared contract: only the owner's source-linked evidence that water is offered can establish a known source; feasible travel does not satisfy thirst; arrival opens a fresh local action choice; only a chosen, completed local drink applies the existing effect. Food, sleep and recreation use the same primitives where current typed capabilities exist. This decision does not add room service or unsupported rooms, reading places or televisions.

The phase-aware packet envelope is versioned separately from existing saved packets. Versions 36-39 retain their original joint-choice validation and meaning, including staff-offer commitment semantics introduced in v39. New phase-aware packets use v40. Frozen choices, answers, causal predecessor links and domain effects must remain run-locked, replayable and idempotent; provider output cannot invent a candidate or bypass engine validation.

## Consequences

The representation separates goal preference from action/target multiplicity and supports multi-step intentions through meaningful transitions. Conditional phases add provider cost, persistence, causal boundaries and recovery cases, so the engine avoids calls for zero/one-candidate phases while persisting a singleton selection before continuing, and tests rollback, replay, compatibility and restart behavior. This architecture is a modeling choice, not evidence that hierarchical choices improve preference quality or calibration; those claims require a separate measured study. Legacy packets remain frozen under their original contract and are not reinterpreted as phase-aware choices.
