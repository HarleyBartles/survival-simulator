# Domain architecture and restaurant sequence
Status: durable design directions are recorded in ADR-0058, ADR-0056 and the V2 roadmap. This plan is a current architecture guide, not an execution JIT. Refresh any assigned behavior against current code, invariants, ADRs and an exact-base plan.

## Composition and ownership

One RunRuntime owns the shared SimPy environment, logical clock and engine. SQL is authoritative for committed facts, and runtime processes are rebuildable projections. Domain packages own their operations, eligibility and outcomes. People own their journeys, observations and choices; D1 coordinates choices over personally available facts. Shared work owns common discovery and claim mechanics only where source evidence supports a real common responsibility. Domains do not acquire independent clocks or copies of SQL authority.

The established Python package layout follows domain concerns: restaurant, kitchen, reception, housekeeping, staff work, people, history, scenarios, catalog and API. Domain packages may own local `views.py` and `urls.py`; the project URLconf composes routes, and internal redirects/references use Django `reverse` with namespaced routes. This does not require separate Django apps or central registries for views, URLs or services. Keep compatibility facades only while callers need them, then retire them through reviewed migration slices.

`world.services` retains compatibility exports and Run-scoped coordination while decomposition continues. An operation may receive service collaborators at its call site, but the Run coordinator remains responsible for transaction boundaries, lock and fencing validation, revision, event sequence, command receipt, commit and safe runtime invalidation/reconciliation. Preserve those owners explicitly in every behavior plan. Do not add a generic operation framework until at least two concrete domains establish the same independent responsibility and recovery contract.

## Domain contracts

- **Restaurant and kitchen:** restaurant owns seating claims, orders and service outcomes; kitchen owns preparation attempts, slots, timers and kitchen-specific retry/takeover rules. Person choices remain D1-owned. Preserve the existing ADR-0056 same-kitchen takeover and exact-time ordering.
- **Raw-food resource boundary:** each new preparation attempt consumes one raw-food unit at start; completion yields one meal. Burn does not refund the consumed unit, and the guest order stays outstanding after spoilage. Zero stock blocks new preparation starts while preserving demand. Takeover, replay and reconstruction of the same attempt must not charge stock a second time. The bounded slice excludes ingredient composition, replenishment/restocking and a general economy. Reconcile this contract with ADR-0029/0034 before any implementation.
- **Housekeeping:** housekeeping owns daily room obligations, visits, privacy/consent and cleaning outcomes. The approved one-rollover continuation for a same-owner running service-stage cleaning Activity is a future behavior slice; pause, release, failure and second-rollover behavior remain unresolved in its capability plan.
- **Reception:** reception owns its queue, inquiry, accommodation and service lifecycle, while Run event ordering and durable write transactions remain with the coordinator.
- **People and history:** people own person-scoped reads and knowledge; history owns cross-domain historical projections. Preserve owner privacy and current route contracts.
- **Decision and language:** preserve the causal path from observed situation and pressure through available options and choice to mechanical outcome. Qwen may shape person-specific language only under its reviewed source, privacy, provenance and fallback contract; prose is not authoritative state.

## Sequencing

Use the single V2 roadmap and its queue for remaining behavior. The 07f resource-mapping sequence stages later shared-resource behavior behind domain operation contracts, D1 choice and committed SQL facts. Raw stock, table capacity, housekeeping/reception slots and crisis resources require their own current-base behavior plans and recovery acceptance. Do not treat an architecture decision or code-organization merge as calibration, population evidence or authorization for a study Run.

See [ADR-0058](../../docs/decisions/0058-domain-owned-operations-in-run-simpy-runtime.md), [ADR-0056](../../docs/decisions/0056-meal-window-duty-and-cooking-takeover.md), the [V2 roadmap](../roadmaps/version-two/roadmap.md), and [07f resource mapping](07f-simpy-shared-resource-mapping-sequence.md).
