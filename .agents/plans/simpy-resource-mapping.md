# SimPy resource mapping: execution plan

Status: planning artifact, not implementation authorization. Refreshed from `main@1760e1c2b53f9543e58ff8dc57b3d88718aa6a98` (2026-12-17). Each slice below needs its own active goal, exact-main JIT, review, tests and any required ADR before source or dependency changes.

## Purpose and boundaries

Map specific modeled things to SimPy primitives only where the primitive matches their real semantics. Keep each thing's state and lifecycle explicit; do not build a generic resource framework or introduce SimPy state as a second authority beside MySQL. This plan covers future mapping/design work and does not authorize implementation, migration, package change, Run, provider/model call or runtime experiment.

The engine owns feasibility, access, capacity, timing, interruption rules, state changes and outcomes. D1 owns each person's choices among frozen eligible options. A SimPy request may execute a choice after the person accepts it; it must not select a person, assign staff automatically, create an obligation from a job title, or bypass an engine rule. A resource instance, process and event queue is process-local disposable state rebuilt from committed Run state. Persist enough chronology and ownership to reconstruct the same next boundary; never persist SimPy objects.

## Source-grounded current behavior

- The accepted [simulation invariants](../../docs/v2/simulation-invariants.md) and [design principles](../design-principles.md) establish engine-owned feasibility, person-owned choice, declared positive capacity, causality, replay and simple evidence-led modeling.
- `world/engine.py` rebuilds `simpy.Environment(initial_time=now)` from a detached state snapshot and returns serializable semantic state. It maps catalogued shared activities to `simpy.Resource`; restaurant seating is diverted to `RestaurantTableAllocator` when table inventory exists. Same-time events and meal-window close handling have explicit ordering.
- `world/restaurant_seating.py` implements stable arrival/cohort ordering, complete solo or frozen-party allocation, smallest fitting table selection, eligible two-two-top joins for parties of three or four, cutoff/close behavior, and release only after the whole party's meal activity is terminal. It is not equivalent to a plain capacity semaphore.
- `RestaurantTable` stores run-owned named tables and seat capacities. `RestaurantTableClaim` stores table, cohort, claim/release times and active-table uniqueness. These rows and event sequence, not an in-memory Store, are authoritative.
- `Activity` stores status, requested-at, start/due/remaining times, route and interruption state. `StaffTask` and meal request/preparation records store durable task ownership and per-order production state. `world/services.py` creates/assigns/applies this state transactionally and emits linked `WorldEvent` rows.
- `world/codex.py` defines job eligibility and work duration; current shift-fit helpers reject starting work that cannot finish by shift end (and, for the stricter helper, before a break). The requested future rule that already-started work finishes across shift end is a new behavior decision.
- Current water behavior is a personally known, reachable, offered source and local `drink_water` action. Water is not currently scarce stock. Do not introduce baseline scarcity.
- `docs/v2/simulation-invariants.md` requires typed declared positive capacities, separates room occupancy from seats/facilities, preserves stable same-time phases and causality, and says missing capacity is not an implicit one. ADR-0013 requires exclusively owned mutable run state with detached persistence snapshots.

## Architecture and decision constraints

Relevant accepted decisions: [ADR-0003](../../docs/decisions/0003-record-runs-for-replay-and-intervention.md), [ADR-0013](../../docs/decisions/0013-use-exclusively-owned-run-state.md), [ADR-0022](../../docs/decisions/0022-record-engine-owned-activity-outcomes.md), [ADR-0025](../../docs/decisions/0025-recurring-staff-shift-schedules.md), [ADR-0029](../../docs/decisions/0029-durable-demand-backed-meal-service.md), [ADR-0030](../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), [ADR-0034](../../docs/decisions/0034-independent-meal-preparation-slots.md), [ADR-0041](../../docs/decisions/0041-party-table-joining.md), [ADR-0043](../../docs/decisions/0043-per-run-schedules-and-observation-windows.md), [ADR-0049](../../docs/decisions/0049-composable-intention-and-action-decisions.md), [ADR-0050](../../docs/decisions/0050-physical-exposure-candidates.md), [ADR-0051](../../docs/decisions/0051-first-class-sandbox-settings.md) and [ADR-0052](../../docs/decisions/0052-schedule-aware-pre-service-meal-wait.md). ADR-0015 is [superseded by ADR-0030](../../docs/decisions/0015-explicit-staff-reporting-and-role-work.md). ADR-0037 is [proposed](../../docs/decisions/0037-capacity-limited-reception-service.md), not accepted. Before each slice, re-read current ADR text and tests from that exact base.

Two user decisions need an explicit successor ADR before implementation:

1. Food slice: one raw food unit consumed by a Cook produces one meal on successful completion; partially cooked work spoils. Accepted ADR-0034 currently says paused preparations preserve remaining time and transfer to a replacement Cook. A successor must amend that rule, define ingredient consumption timing, spoilage event and recovery. Do not silently implement both incompatible outcomes.
2. Started work finishes across shift end. Current shift-fit rules constrain work to finish within the shift. An ADR must specify which work types may finish, whether the worker remains committed after shift end, and how interruption, absence and restart interact. This does not make unstarted work eligible off shift.

SimPy 4.1.2 distinguishes `Resource` (limited concurrent use), `Container` (homogeneous bulk such as water or discrete stock), and `Store` (Python objects). A Store is a candidate for named tables, not a selected replacement: the existing allocator has party grouping, table-fit, joining, cutoffs, ordering and durable claim semantics. SimPy event ordering is deterministic by scheduled time and insertion order, but app domain phases and stable causal order remain explicit. Every interrupt/cancel path must clean up resource requests; preemption is not a default interruption policy.

Official references: [shared resources](https://simpy.readthedocs.io/en/stable/topical_guides/resources.html), [resource API](https://simpy.readthedocs.io/en/stable/api_reference/simpy.resources.html), [environments](https://simpy.readthedocs.io/en/stable/topical_guides/environments.html), [time and scheduling](https://simpy.readthedocs.io/en/stable/topical_guides/time_and_scheduling.html), and [process interaction](https://simpy.readthedocs.io/en/stable/topical_guides/process_interaction.html).

## Sequence and dependencies

The roadmap gets a separate Stage 7 resource-mapping item. It does not edit or reorder the existing Stage 7 RunRuntime row. No implementation starts until active Stage 7 RunRuntime work is resolved, its persisted event/history parity question is closed by its owner, and the Session Manager clears the sequencing gate. The run-owned lifecycle/rebuild contract is the first design gate after that dependency.

1. Staff work slots and completion across shift end. Clarifies person ownership and task/activity lifecycle before stocks and flow capacity. Depends on the RunRuntime gate and ADR for cross-shift completion.
2. Identifiable restaurant tables. A bounded Store comparison can be made independently of food stock, but must retain current table/cohort behavior and persist table claims.
3. Food stock and cooking spoilage. Depends on the work/task lifecycle and a successor ADR resolving ADR-0034 transfer semantics.
4. Water stock and outage scarcity. Depends on a separately specified zombie-outbreak trigger and water-off event. Ordinary hotel operation remains supplied under current semantics.
5. Corridor congestion/capacity. Later outbreak work only, after a concrete chase scenario, route graph and movement acceptance exist. Example: a group larger than a three-wide corridor; no early global corridor semaphore.

These are separate slices, not a generic framework or bundled feature. Table and staff work may be separately planned after the shared lifecycle gate; food depends on staff work, water does not depend on food, and corridor work waits for outbreak movement authorization. Keep OpenAPI/API-contract work separate. PR #293 merged at `1760e1c`; the #298 refresh was reassigned to Session 2. Do not combine those documents or edit that PR/branch.

## Bounded future slices

### Slice A: staff work slots and shift-end completion

**Current semantics.** Staff are people with role, schedule, task ownership, activity and individual choice. Demand creates typed `StaffTask`; engine establishes role eligibility, location/access, duration and interruption rules. D1 chooses among feasible work options. Meal preparation has per-order records and Cook slots; staff are not auto-assigned solely because of a job title. User direction: staff remain objects with slots for work, and accepted work already started completes across shift end.

**Primitive candidates and alternatives.** Evaluate one `simpy.Resource` per staff member's declared work slots for exclusive timed use, with task/person identity maintained by the engine. Compare explicit slot state in the process-local activity projection. Do not use `PriorityResource` without an accepted priority rule. Do not use `PreemptiveResource` to represent shift end; the requested behavior is completion, not preemption.

**Persistence and rebuild.** MySQL retains task owner/status, slot identity or reconstructible allocation, accepted activity, start/due/remaining time, interruption state, task/order links and causal events. Rebuild slot occupancy from those rows each time an Environment is created. If state cannot uniquely reconstruct which Cook owns which slot and due work, add a durable domain field/event before enabling the primitive. No slot queue survives only in SimPy.

**Acceptance and negative cases.** A falsifiable test proves the accepted person is the one whose slot is acquired; an unaccepted eligible staff member is not auto-assigned; two Cooks can use distinct slots within declared capacity; conflicting claims cannot exceed capacity; work started before shift end completes at its due time after shift end; work not started by shift end remains unavailable; interruption releases/retains slots exactly as the ADR specifies; rebuilding mid-work produces the same completion and no duplicate. Cover invalid capacity, replay and idempotency across a boundary.

**Gate.** Wait for RunRuntime parity/manager clearance. Before code, add an ADR amendment/successor for cross-shift completion, active worker commitment and interrupt/restart semantics, reconciling current `staff_work_fits_shift*` behavior. Do not change shift behavior incidentally while wrapping a resource.

### Slice B: identifiable restaurant tables

**Current semantics.** Tables have stable codes and seat capacities; parties have frozen membership and cutoff; allocation chooses a fitting table or joins two two-tops only for eligible party sizes; claims are run-owned and released after all party eating is terminal. Close precedes seat assignment, while seated orders may finish after close.

**Primitive candidates and alternatives.** Evaluate `simpy.Store` or `FilterStore` with named table objects and a custom deterministic matching/party policy. Compare retaining `RestaurantTableAllocator` and a plain `Resource` semaphore. Store is useful only if item identity simplifies operations without losing table-fit and party policy. A Resource count alone cannot explain which table/cohort is claimed.

**Persistence and rebuild.** `RestaurantTable` and `RestaurantTableClaim` remain authoritative; reconstruct unclaimed table identities, cohort state/cutoffs, queued activity request times and stable IDs. Allocation/release events and claims commit in the existing boundary transaction. Store contents are rebuilt from rows; never persist Store internals.

**Acceptance and negative cases.** Compare allocation traces for solo requests, parties, two-top joins, cutoff ties, insufficient inventory, simultaneous arrivals, meal close, whole-party release, restart and repeated application. The primitive cannot assign one table to two active cohorts or mutate frozen membership. A named-table Store experiment must show which path produced the mapping; equal aggregate seat counts alone prove nothing about the path.

**Gate.** After RunRuntime gate. Independent of food and water. Keep the custom allocator if Store is only a thin wrapper or cannot preserve deterministic party semantics.

### Slice C: food stock and cooking spoilage

**Current semantics.** Meal requests, accepted kitchen work, per-order preparation, ready/served states and hunger effects are durable and causal. ADR-0029 excludes ingredients and spoilage; ADR-0034 preserves remaining work across pause/transfer. User direction chooses food as the first stock candidate: one raw food unit consumed by a Cook yields one meal; partially cooked work spoils.

**Primitive candidates and alternatives.** Evaluate a discrete `simpy.Container` for homogeneous raw-food count. Use `Store` only for stock with meaningful individual identity; `Resource` is wrong for consumable quantity. Compare an engine-owned integer projection if SimPy does not simplify behavior. Completed meals remain durable order state, not a second untracked inventory.

**Persistence and rebuild.** A new accepted contract decides stock quantity/lot ownership, depletion/production/spoilage events, and how active preparation reconstructs ingredient reservation/consumption. MySQL remains authoritative. Consume exactly one raw unit under the agreed start rule, produce exactly one meal on successful completion, record spoilage once on interruption/abandonment; partial work does not retain progress. Rebuild without double consumption.

**Acceptance and negative cases.** With one raw unit and one accepted Cook, one meal completes; a second order cannot consume nonexistent stock; absent food-stock feature leaves current calm-hotel behavior unchanged; partial work interrupted by an approved spoil event loses progress and emits one causal outcome; restart/retry cannot double-consume or double-produce; two Cooks cannot claim the same unit. Compare outcome/event traces against the approved contract, not only counts.

**Gate.** After staff work lifecycle slice. Requires successor/amendment to ADR-0029/0034 resolving pause/transfer conflict, consumption timing, waste/recovery, stock initialization/owner and whether stock is a per-Run input or generated world state. Keep stock opt-in to the feature that introduces it; no general economy.

### Slice D: water stock after outage

**Current semantics.** A person may pursue a personally known, reachable, offered source, then choose local `drink_water`. Current hotel water is plentiful; no shared quantity scarcity is modeled. User direction: stock/scarcity only after a zombie outbreak and water-off event.

**Primitive candidates and alternatives.** If a post-outage scenario defines homogeneous water quantity, evaluate discrete/continuous `simpy.Container`. If sources are identifiable tanks/pumps with access rules, evaluate `Store` or typed source state. `Resource` limits concurrent access but does not represent depletion. Keep present no-scarcity behavior outside the outage scenario.

**Persistence and rebuild.** Persist outbreak/outage trigger events, source availability/quantity, consumption and completed drinking evidence. Reconstruct container level and availability at each boundary. D1 sees only the person's known sources and feasible options; hidden actual stock must not leak into a packet.

**Acceptance and negative cases.** Before both approved triggers, current access and no-scarcity behavior remain unchanged. After outbreak plus water-off, a functioning stocked source permits a feasible drink; empty/unavailable sources cannot be consumed; no route, no personal knowledge and empty stock remain distinct; simultaneous draws are stable; restart cannot restore consumed water; water-off alone does not activate outbreak scarcity unless separately approved.

**Gate.** Requires a separate outbreak/outage contract and per-Run initial stock/source policy; independent of food. No baseline thirst scarcity.

### Slice E: outbreak corridor congestion

**Current semantics.** Hotel movement uses a room/door graph, route legs, travel duration and route index; movement is not currently a per-corridor capacity queue. User identifies a later concern: a larger chasing group meets a three-wide corridor.

**Primitive candidates and alternatives.** Evaluate `simpy.Resource` capacity three for a genuinely exclusive corridor segment, or route-specific occupancy/flow if direction, passing, entry/exit and spacing matter. One Resource may serialize passage or allow opposing-traffic artifacts. Store/Container do not represent flow capacity. No global route capacity before an outbreak use case.

**Persistence and rebuild.** Persist route segment identity, entry chronology, occupancy/exit time and interruption/injury/outcome events needed to reconstruct in-flight movement. Environment queues/current users are caches rebuilt from active route legs and committed events. Preserve person-specific routes, stable simultaneous entry order and causal pursuit links.

**Acceptance and negative cases.** No-outbreak route timing and current room/door behavior stay unchanged. In the authored chase, no more than three entities occupy the narrow segment simultaneously; waiting/release order is deterministic; opposing directions and at-capacity entry have explicit outcomes; interruption/restart do not duplicate entry/exit or strand capacity; wider/narrower segments are distinct. Test a group larger than the passage capacity, not only one walker.

**Gate.** Last and outbreak-gated. Requires an accepted chase scenario and explicit geometry, segment granularity, directionality, speed, passing and injury policy. Three-wide is a candidate parameter, not a general hotel setting.

## Cross-slice verification and open decisions

Each future implementation JIT must cite exact source/ADR state; state primitive alternatives and rationale; distinguish durable facts from disposable runtime objects; add behavior tests that can fail for their intended reason and demonstrate a breaking mutant; cover deterministic tie ordering, interrupt cleanup, rollback, rebuild/restart and replay where relevant; inspect the exact stage-owned row before editing; and define required local/hosted validation. Use no Run/provider/model/shared runtime resource unless separately authorized. Update feature map and ADRs only when a slice changes model disposition or contract.

Still open: exact slot ownership (per Cook, preparation, or both); allowed work categories and worker commitment after shift end; whether Store materially improves named-table matching; food stock initialization, consumption point, spoilage cause and return of unstarted food; water units, locations, initial amount and how people learn outage/depletion; corridor geometry, directionality/passing, group size and evacuation policy; and whether a primitive improves measured runtime/reconstruction cost. No performance improvement is presumed.
