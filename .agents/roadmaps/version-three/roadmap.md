# Version three replacement sequence

This roadmap applies to the long-lived `codex/v3-simpy` rebuild branch. It replaces v2 execution assumptions as the v3 evidence and contracts are established. V2 roadmaps, ADRs, invariants and feature maps remain historical inputs; accepted v3 decisions supersede them where needed. This sequence records capability order and deferrals, not executable plans. Only a current capability-sized plan authorizes implementation scope.

## Active stage: first hotel

The active executable plan is [`../../plans/v3-first-hotel-foundation.md`](../../plans/v3-first-hotel-foundation.md). Deliver one Run-owned SimPy environment in the existing Django and React shell, with seeded first-hotel setup, durable rooms and tables, guest and voluntary staff restaurant journeys, kitchen work, housekeeping, guest sleep and naps, off-shift staffroom sleep, person-scoped Qwen narration beside raw D1 packets, durable decisions and recovery. Staff meals and staff sleep have scripted API and worker-restart evidence. Persisted Run59 provides an overnight System One journey with sleep and a DND-blocked housekeeping visit; Run75 provides a System One cleaner-stop choice and replacement-worker recovery through the timed exit. A missing v3 cleaning-response provider criteria mapping found during Run73 inspection has been fixed and covered failure-first. The remaining first-hotel gate is the evidence-backed final v2 clear-down review, then fresh review and exact-head CI for the final diff. Preserve historical Run and study reads and stored data.

The exit is not reached until the first-hotel implementation is coherent, failure-first behavior and MySQL recovery contracts are covered, the runtime remains alive through ordinary decisions, independent review and required exact-head checks are green, and a representative live provider run exercises the intended journeys. V2 execution code is removed when its consumers are replaced or explicitly retained only for historical projections.

## Deferred capability candidates

These are ordered candidates, not approved executable work. Before opening each slice, verify the current code and evidence, define owner-visible behavior and recovery, and write a capability-sized plan.

The user has separately authorized local MCP Run inspection and boundary control before v3 cutover. Its six-tool capability is implemented and reviewed in [`../../plans/v3-local-mcp-run-inspection.md`](../../plans/v3-local-mcp-run-inspection.md), with its own acceptance and no first-hotel acceptance gate.

1. Reception and accommodation: person-driven arrival, room availability and assignment, truthful unavailable states, and read access to saved historical scenario summaries. The first cut names unsupported creation/configuration controls and returns an explicit API response.
2. Everyday needs and social/group journeys: broaden beyond the implemented hunger and fatigue pressures only where representative first-hotel evidence supports the next model. Group meal invitations and shared outcomes need explicit personal knowledge and recovery rules.
3. Notice and outbreak behaviors: design and implement only after their person-level causal inputs, decisions and historical boundaries are established.
4. Operational continuity: pause/resume and any expanded hotel configuration require a defined durable owner protocol and UI contract before exposure.

## Cutover boundary

Do not merge this branch to main until the first-hotel stage and the brief's review, CI and representative live-run gates pass. At cutover, enumerate every affected UI surface and endpoint, show how unsupported v2 creation or advancement is rejected, and name the concrete successor capability. Keep the Django/React shell, authentication, historical Run and study projections, migrations, and persisted user data readable throughout.
