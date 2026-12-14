# Stage 5b: Travel to a known water source

Status: plan-only conditional candidate. This document does not authorize implementation. The open design decisions below and the Stage 2/Stage 3 dependencies must clear first.

## Goal and boundaries

Let a thirsty person choose travel to a reachable water source they personally know about, while retaining `drink_water` as a local action at the source. Keep the current five-second drink action, thirst threshold/effect, and engine-owned eligibility. Make the destination and cause visible in the frozen option and persisted activity/event history.

This slice does not add water scarcity, inventory, outages, room service, automatic source discovery, omniscient location knowledge, route choice, or a new thirst model. It does not change the current local water option. Stage 5 meal timing and loyalty work are out of scope.

## Current base and source findings

- **Base:** `main@2306509189c5926a042dbfba6351a0af6e4cbf5f` (2026-12-14; refreshed after Stage 2 PR #187).
- The Stage 5 roadmap and feature map call for typed configured water sources, owner knowledge, route/access checks, an action-plus-destination option, arrival, interruption and replay. The meal-service design explicitly leaves joint travel-and-drink versus a separate travel goal/local drink decision unresolved.
- `world/codex.py`: `ActivityName.DRINK_WATER` is a five-second local-only action that reduces thirst by the existing amount. Its unused remote label does not make it a travel action. Preserve `local_only=True` and the local label.
- `world/models.py`: `Location.activities` is the current typed activity offering; `Person.known_location_codes` represents location knowledge. `Connection` supplies travel edges, and `Activity` persists route, route index, stage, remaining time and causal decision.
- Stage 2 PR #187 merged ADR-0047 and the opt-in `staff_room_time_sharing_enabled` path. ADR-0047 treats consent, a logical sleeping-place designation, and actual room-use permission as separate facts; only a validated awake/outside handover transfers the incumbent allocation. This grants no general water-source knowledge or water-service availability. In current `world/rules.py::build_options`, staff locations with `sleeping_capacity` offer only `sleep`, and `personal_room_use_allowed` is a separate room-use gate. Do not use time-shared room permission as source knowledge, a water offering, or broad access, and do not add water service to these sleeping rooms in this slice.
- `world/knowledge.py`: owner evidence is typed and source-linked, but the current predicate vocabulary has no water-source-knowledge predicate. A known location or role-level `Location.known_to_roles` does not establish that this person knows that it offers water. The refreshed Stage 3 03d JIT at this base is limited to owner-scoped typed notice-interpretation projection and explicitly adds no deterministic option consumer; it does not itself define water-source belief or make a notice belief alter travel eligibility. After its packet/knowledge contract lands, recheck whether that contract can represent a source-linked belief that this specific location offers water. Do not infer source knowledge from co-location, role, or another person's evidence.
- Stage 3 status is owner-reported, not verified against its live branch: the current card says 03c candidate-exposure implementation is active on an older `main@5781f5b` base and 03d remains a parked plan-only notice-belief projection. The main delta through Stage 2 PR #187 contains no Stage 3 source change. Stage 3's packet/knowledge interface therefore remains a follow-up contract gate; do not assume its unmerged work has landed or models water-source belief.
- `world/rules.py::build_options` filters catalogued activities by owner location knowledge, reachable locations, role access, activity context, pressure and `local_only`. It suppresses remote `drink_water` and offers the local action without a destination at the source.
- `world/services.py::_adjacency` and `route_between` derive a shortest route from `Connection` endpoints and travel seconds. `_reachable_locations` establishes graph connectivity. Eligibility separately checks target `access_roles`; graph connectivity alone is not access. `_apply_boundary` applies a frozen typed option and creates persisted activity/event state. Revalidate the chosen source, access and route at application time.
- `world/engine.py` persists travel progress by route segment, updates the person's location, emits `person_arrived`, then advances the activity to its service stage. A water effect must occur only through the local drink service at the source, never during travel.

## Design contract for the eventual implementation

1. **Source offering:** represent a scenario's usable water source with an explicit typed offering at a location. Do not use a prose label or a remote `drink_water` option as the source contract. The source offering states only that ordinary water is available there; no inventory or supply state is implied.
2. **Owner knowledge:** require evidence belonging to the decision owner that establishes both the source location and its water offering. Use the Stage 3 knowledge representation if it supports this meaning and provenance. If it does not, block implementation on a narrow contract decision; do not substitute `known_location_codes` or role visibility.
3. **Eligibility:** keep the existing thirst offer threshold and interruptions policy. Offer travel only when the owner is thirsty enough, knows the source, can reach it over the current graph, has access to the destination for their role and activity context, and no existing activity/party/staff rule makes the action ineligible. No path, knowledge, source offering or access means no option.
4. **Typed option and persisted intent:** the frozen option must identify a stable source location and a typed travel-to-water intent/action. Keep target identity and reason in the frozen packet and causal decision. At apply time, verify that the source still exists, is offered, is owner-known and accessible, and that a route still exists; persist the selected route and normal activity transition atomically. A stale choice refreshes/reoffers through the established boundary flow rather than teleporting.
5. **Arrival and effect:** record ordinary route-segment arrivals. Do not reduce thirst before arrival. Apply the current water effect only at the source through a local `drink_water` service lasting its existing five seconds. The outcome when access or source availability changes after departure is an open design gate below; neither flow may silently choose another source or apply the drink effect.
6. **Interruption and replay:** preserve actual location and route progress when interrupted. Restart/reconstruction must continue the persisted route/stage without replaying a prior arrival or drink effect. Decision application and activity/event creation remain atomic; repeated apply must not create duplicate travel or service.
7. **Reconsideration:** if travel is interrupted, reaches a source that cannot serve, or the person arrives under a two-step design, offer only currently eligible choices at a normal decision boundary. Do not wake other people or infer their knowledge.

### Product decision required before implementation

The design source leaves one material choice open. Do not resolve it in this plan:

| Flow | Meaning | What the test must prove |
| --- | --- | --- |
| Joint action | One selected typed option means “go to this source and drink there”; travel is persisted, then the selected local service runs only after arrival. | Selection records both action and destination; no thirst effect during travel; an interrupted or invalidated trip never drinks. |
| Separate goal and action | One selected typed option means “go to this source”; arrival opens a fresh decision where local `drink_water` is selected separately. | Travel cannot itself reduce thirst; arrival causes a new owner decision boundary; the local drink is offered only if still eligible and the owner chooses it. |

The owner/user must select the flow before source implementation. The rest of the contract above applies to either flow.

### Product decision required: source or access changes after departure

The current design asks how to handle access or source availability changing en route, but does not prescribe an outcome. This is a second independent gate; do not hide it under implementation detail. No dynamic water-supply model is approved, but the transition must remain defined if a scenario/configuration change or existing access rule invalidates the selected destination before the service starts.

| Candidate outcome | Meaning | What the test must prove |
| --- | --- | --- |
| Fail the selected activity | Stop travel or service at the first safe event boundary where the source/access is invalid; persist one typed failure and its cause, retain the person's actual location, and offer fresh choices at the normal boundary. | The failure event and final location match where invalidation occurred; there is no arrival into a forbidden location, silent destination substitution, or thirst effect. |
| Interrupt and reconsider | Persist an interruption outcome at the invalidation point, retain the actual route/location state, and open a fresh owner decision to continue only if again eligible or choose another action/source. | The interruption cause and route progress are replayable; no automatic reroute, duplicate arrival, or thirst effect occurs; the next option set is rebuilt from current owner knowledge/access. |

The owner/user must choose one outcome or provide another explicit rule before implementation. The stale frozen-choice case before departure remains handled by existing stale-boundary revalidation; this gate concerns invalidation after the selected activity has started. If a future mechanism cannot change source offering/access during a run, the implementation JIT should state that invariant and this gate may be closed by proving that such invalidation is impossible in scope, rather than adding unused failure machinery.

## Falsifiable acceptance tests for the implementation JIT

Tests below are acceptance requirements, not tests to add in this plan-only PR. Each negative test must be mutation-sensitive: remove the named eligibility/replay guard and that test must fail.

### Positive paths

- With an explicit owner source-knowledge record, typed source offering, sufficient thirst, valid route and role access, the frozen options contain a typed destination choice for that source. A second person without that evidence does not inherit it.
- At the source, the existing local `drink_water` option remains targetless and has the existing duration/effect. From elsewhere, no option is represented as remote `drink_water`; travel has its own typed kind and source target.
- For the chosen flow, apply the option and advance the engine through travel. The person's location changes only at persisted route-leg arrivals, and thirst is unchanged until the local service completes at the source.
- Reconstruct the engine midway through a multi-leg route. It resumes from the persisted route index and remaining time, records each remaining arrival once, and applies the drink effect at most once.

### Negative paths and mutations

- **Unknown source:** a graph-reachable source with no owner-specific evidence yields no travel option. Delete this knowledge guard in a mutation and this test must fail.
- **Location known, offering unknown:** location knowledge alone does not qualify when the owner has no evidence that this location offers water. Mutate the rule to use only `known_location_codes`; the test must fail.
- **Evidence privacy:** source knowledge owned by person B cannot qualify person A. Mutate owner filtering; the test must fail.
- **No offering:** owner knowledge plus route/access without the typed source offering yields no option. Remove the offering check; the test must fail.
- **No route or denied access:** no route, or a role/access denial, independently suppresses the option. Remove either guard in separate mutations; its corresponding test must fail.
- **No remote local action:** with the person away from the source, `drink_water` is never offered with a target. Remove the `local_only` check; the existing local-only negative test and the new route test must fail.
- **Stale selection:** remove or deny the source after freezing the packet but before apply. Application must not start a trip to an invalid destination or apply thirst relief; it follows stale-boundary handling.
- **Mid-trip invalidation:** invalidate route access or the source after activity start. The selected product outcome must be persisted at the correct boundary, preserve actual location/route progress, and produce no thirst effect. The owner must decide failure versus interruption/reconsideration, or the later JIT must prove the invalidation mechanism is out of scope.
- **Interrupted trip:** interrupt after one route leg. No drink event/effect occurs and the person remains at the actual segment location. Remove the service-after-arrival guard; the test must fail.
- **Replay/idempotency:** duplicate application or reconstruct at an arrival/service boundary. No second route, arrival, or thirst effect is created. Remove the idempotency/atomicity guard; the test must fail.

## JIT implementation sequence and dependencies

This is the design sequence for a later implementation JIT; it is not permission to start it now.

1. Stage 2's time-sharing implementation is integrated in PR #187 and ADR-0047. Refresh against this merged source before implementation; keep its opt-in sleeping-place permission model separate from ordinary water source offering and knowledge.
2. After Stage 3 refreshes its active 03c work and later lands/reconciles the 03d owner-specific notice-belief contract, re-read the merged Stage 3 knowledge/communication contract. Confirm it can represent source-linked knowledge that this location offers water; 03d's notice-interpretation projection alone is not evidence that it can. If it cannot, prepare a narrowly scoped knowledge-contract decision before this feature; do not add an ad hoc predicate in the travel slice.
3. Obtain the owner/user's joint-versus-separate-flow decision and source/access-invalidation outcome, or prove in the fresh JIT that mid-trip invalidation is impossible within scope. These are independent gates; all must clear before implementation.
4. Write a fresh source-pinned JIT covering the accepted flow and exact changed code/data contracts. Likely later implementation surfaces are `world/knowledge.py`, `world/codex.py`, `world/rules.py`, `world/services.py`, `world/engine.py`, scenario configuration and focused rule/service/engine tests. Add model/migration changes only if the merged Stage 3 contract requires persisted source evidence not already available.
5. Prove the new behavior with mutation-sensitive option, apply, activity, interruption and replay tests. Verify existing local water semantics are unchanged. Run representative deterministic and real-provider behavior only if the reviewed later JIT establishes that evidence need.

## Out of scope and stop conditions

- Do not add stock levels, scarcity, outages, source depletion, capacity, service staff, or a second thirst curve.
- Do not treat room access, route reachability, a known location, role-based visibility, or another person's report as proof that this owner knows the source offers water.
- Stop and return to design if the merged Stage 3 contract cannot represent owner-specific source knowledge, the selected flow conflicts with the existing local-only activity contract, or route access cannot be revalidated with current mechanics.
- The plan-only PR must change only this JIT file. Do not update the roadmap, feature map, meal-service design, source code, tests, migrations or run evidence in this slice.
