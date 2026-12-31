# Architecture Decision Records

This directory records durable decisions for Survival Simulator, including their context, alternatives and consequences. Records describe architectural choices; their status does not claim that the associated functionality is implemented. The design and implementation plan describe the first release's scope.

Use the repository's [ADR workflow skill](../../.agents/skills/adr-workflow/SKILL.md) when making, proposing, reviewing or changing architectural decisions, or aligning an ADR with a design, plan or roadmap.

## Records

| ID | Decision | Status |
| --- | --- | --- |
| [0001](0001-use-a-django-react-and-mysql-stack.md) | Use Django, React and MySQL | Accepted; amended by 0053 |
| [0002](0002-use-jev-for-person-decisions.md) | Use Jev for person decisions within world rules | Accepted |
| [0003](0003-record-runs-for-replay-and-intervention.md) | Record runs for replay and intervention | Accepted; amended by 0057 |
| [0004](0004-direct-choices-and-evolving-relationship-weights.md) | Use direct Jev choices and evolve relationship importance from outcomes | Accepted |
| [0005](0005-seeded-family-identities-and-background.md) | Generate and record family identities and background | Accepted |
| [0006](0006-age-aware-child-agency-and-guardian-travel.md) | Model age-aware child agency and guardian-led travel | Accepted |
| [0007](0007-sourced-family-sightings-and-temporary-care.md) | Record sourced family sightings and temporary care | Accepted |
| [0008](0008-purposeful-leisure-after-downtime.md) | Offer purposeful leisure after downtime | Accepted |
| [0009](0009-separate-room-knowledge-and-entry-permission.md) | Separate room knowledge from entry permission | Accepted, amended by 0010 |
| [0010](0010-shared-staff-tasks-and-housekeeping-entry.md) | Shared staff tasks and housekeeping entry | Accepted, amended by 0023 and 0077 |
| [0011](0011-location-offerings-as-data.md) | Define place activities as scenario data | Accepted |
| [0012](0012-record-observed-co-presence-as-causal-events.md) | Record visible co-presence as person-specific event observations | Accepted |
| [0013](0013-use-exclusively-owned-run-state.md) | Use exclusively owned mutable state within a simulation run | Accepted |
| [0014](0014-bound-local-mysql-logs-and-run-history.md) | Bound disposable local MySQL and simulation history | Accepted |
| [0015](0015-explicit-staff-reporting-and-role-work.md) | Represent staff reporting lines and duties explicitly | Superseded by 0030 |
| [0016](0016-rules-driven-hotel-lead-up.md) | Generate a rules-driven hotel lead-up | Accepted |
| [0017](0017-structured-jev-state-and-grounded-option-criteria.md) | Send structured state and grounded option criteria to Jev | Accepted |
| [0018](0018-typed-codex-catalog.md) | Validate shared simulation vocabulary with Pydantic catalog models | Accepted |
| [0019](0019-time-bounded-person-evidence.md) | Bound person-specific evidence by simulation knowledge time | Accepted, amended by 0020 and 0027 |
| [0020](0020-person-specific-current-understanding.md) | Derive person-specific current understanding from explicit evidence | Accepted, amended by 0027 |
| [0021](0021-choose-intention-and-first-activity-together.md) | Choose an intention and first activity together | Superseded by 0049 |
| [0022](0022-record-engine-owned-activity-outcomes.md) | Record engine-owned activity outcomes and recovery | Accepted |
| [0023](0023-persist-scoped-room-visit-requests.md) | Persist scoped room-visit requests and private responses | Accepted, amended by 0077 |
| [0024](0024-shared-spatial-geometry-for-simulation-and-display.md) | Derive spatial simulation and display from shared geometry | Accepted |
| [0025](0025-recurring-staff-shift-schedules.md) | Represent recurring staff shifts as typed schedules | Accepted |
| [0026](0026-local-system-one-with-hosted-jev-fallback.md) | Use local System One first with hosted Jev fallback | Accepted; amended by 0057 |
| [0027](0027-event-scoped-personal-evidence-identity.md) | Enforce event-scoped personal evidence identity | Accepted |
| [0028](0028-purposeful-pressure-deferral-for-singleton-choices.md) | Offer purposeful pressure deferral for singleton choices | Accepted |
| [0029](0029-durable-demand-backed-meal-service.md) | Persist meal demand and production work as run state | Accepted, amended by 0031, 0032, 0034 and 0052 |
| [0030](0030-active-role-obligations-for-demand-backed-work.md) | Keep demand-backed role obligations active during a shift | Accepted |
| [0031](0031-purposeful-meal-seat-waiting.md) | Let diners choose whether to wait for a meal seat | Accepted, amends 0029; amended by 0052 |
| [0032](0032-assign-meal-batches-after-cook-acceptance.md) | Assign meal batches after cook acceptance | Amended by 0034; typed service location and ownership remain active |
| [0033](0033-record-run-meal-batch-capacity-policy.md) | Record the meal-batch capacity policy on each run | Superseded by 0034 |
| [0034](0034-independent-meal-preparation-slots.md) | Model independent per-order meal preparation slots | Accepted; amended by 0056 and 0097 |
| [0035](0035-personal-use-of-assigned-bedrooms.md) | Restrict personal use of bedrooms to assigned guests | Accepted, amends 0009 |
| [0036](0036-seeded-live-guest-sleep.md) | Model live guest sleep as a seeded sustained activity | Accepted; amended for v3 by 0062; amends 0022 |
| [0037](0037-capacity-limited-reception-service.md) | Model reception as a capacity-limited staffed service | Proposed |
| [0038](0038-idempotent-boundary-provider-work.md) | Claim provider work for an engine boundary | Accepted; amends 0003; amended by 0057 |
| [0039](0039-explicit-party-meal-invitations.md) | Coordinate party meals through explicit invitations | Accepted; amends 0029, 0031 and 0034 |
| [0040](0040-category-level-housekeeping-work.md) | Offer housekeeping work by category | Accepted; amends 0010 |
| [0041](0041-party-table-joining.md) | Temporarily join restaurant two-tops for an accepted party | Accepted; amends 0039 |
| [0042](0042-exclusive-staff-room-allocation-and-sleep.md) | Allocate exclusive staff rooms through informed reception requests and allow off-duty sleep | Accepted; amended by 0045 and 02k sleep-duration implementation; amends 0035 and 0036; records passive finite offer expiry |
| [0043](0043-per-run-schedules-and-observation-windows.md) | Persist per-run schedules and observation windows | Accepted; amends 0003; amended by 0052 |
| [0044](0044-voluntary-staff-room-release.md) | Let staff voluntarily release an exclusive room they no longer need | Accepted; amends 0042 |
| [0045](0045-consent-based-staff-room-coallocation.md) | Add consent-based co-allocation of staff sleeping rooms | Accepted; amended by 0047; amends 0042 |
| [0046](0046-owner-scoped-board-candidate-opportunities.md) | Persist owner-scoped board candidate opportunities separately from evidence | Accepted |
| [0047](0047-temporary-staff-room-time-sharing.md) | Transfer temporary staff sleeping-place grants by explicit handover | Accepted; amends 0045 |
| [0048](0048-bounded-person-state-history-projection.md) | Project bounded person state from source-linked history events | Accepted; amends 0003 and 0022 |
| [0049](0049-composable-intention-and-action-decisions.md) | Compose reusable intentions and conditional action decisions | Accepted; supersedes 0021 and amends 0018; amended by 0086 |
| [0050](0050-physical-exposure-candidates.md) | Persist generic physical exposure candidates separately from observations | Accepted |
| [0051](0051-first-class-sandbox-settings.md) | Treat Sandbox settings as first-class Run inputs | Accepted; amends 0003 and 0043 |
| [0052](0052-schedule-aware-pre-service-meal-wait.md) | Let guests choose a wait for a known meal opening | Accepted; amends 0029, 0031 and 0043 |
| [0053](0053-run-owned-simpy-runtime.md) | Reuse a fenced SimPy runtime within each Run | Accepted; amends 0001, 0029 and 0013 |
| [0054](0054-curated-versioned-scenario-definitions.md) | Define curated, versioned simulation scenarios in code | Accepted; amends 0003, 0018 and 0051; amended by 0055, 0086, 0087, 0088 and 0089 |
| [0055](0055-matched-staffing-arm-guest-bootstrap.md) | Keep guest bootstrap history matched across staffing arms | Accepted; amends 0054 |
| [0056](0056-meal-window-duty-and-cooking-takeover.md) | Keep meal-window duty until valid orders clear and keep cooking timers independent | Accepted; amends 0025, 0029, 0030 and 0034 |
| [0057](0057-durable-provider-submission-history-and-ambiguous-recovery.md) | Persist provider submissions and stop on ambiguous delivery | Accepted; amends 0003, 0026 and 0038 |
| [0058](0058-domain-owned-operations-in-run-simpy-runtime.md) | Keep domain operations in one Run-owned SimPy runtime | Accepted; amends 0053; amended by 0097 |
| [0059](0059-housekeeping-active-cleaning-rollover-and-recovery.md) | Preserve and recover active housekeeping work at daily rollover | Accepted; amends 0010 and 0040 |
| [0060](0060-v3-durable-run-runtime-and-guest-pressure.md) | Make the v3 Run runtime durable and pressure boundaries explicit | Accepted; supersedes ADR-0053 for v3 Runs; amended by 0062, 0081, 0083, 0084, 0085 and 0086 |
| [0061](0061-narrated-v3-decisions.md) | Narrate v3 choices with owner-scoped scenes | Accepted; amended by 0063, 0064, 0065, 0066, 0079 and 0086; amends 0048 and 0057 |
| [0062](0062-v3-person-chosen-sleep-and-housekeeping-dnd.md) | Model v3 guest sleep as a person-chosen sustained activity | Accepted, amended by 0067; amends 0036, 0053 and 0060 |
| [0063](0063-v3-owner-private-personal-belief-memory.md) | Persist bounded owner-private v3 personal belief memory | Superseded by 0064 |
| [0064](0064-defer-generated-v3-belief-persistence.md) | Defer generated v3 belief persistence | Superseded by 0065; supersedes 0063 and amends 0061 |
| [0065](0065-persist-optional-v3-personal-beliefs.md) | Persist optional owner-private v3 personal beliefs | Superseded by 0066; supersedes 0064 and amends 0061 |
| [0066](0066-defer-belief-persistence-from-first-hotel.md) | Defer generated belief persistence from first-hotel acceptance | Accepted; supersedes 0065 and amends 0061 |
| [0067](0067-v3-off-shift-staff-sleep.md) | Support off-shift staff sleep in v3 | Accepted; amends 0062; amended by 0068 |
| [0068](0068-v3-voluntary-staff-meals.md) | Support voluntary staff meals in v3 | Accepted; amends 0067; amended by 0070 |
| [0069](0069-v3-durable-pause-resume.md) | Pause and resume v3 Runs through durable fenced commands | Accepted; amends 0060 |
| [0070](0070-v3-decision-scoped-supervisor-context.md) | Scope supervisor identity to decisions that use it | Accepted; amends 0068 |
| [0071](0071-v3-scheduled-guest-arrival-and-check-in.md) | Schedule v3 guest arrivals and make room assignment personal knowledge | Accepted; amends 0049, 0054 and 0060; definition-6 off-duty receptionist volunteering added |
| [0072](0072-idempotent-local-mcp-run-creation.md) | Create local v3 Runs with durable MCP idempotency | Accepted; amended by 0076 |
| [0073](0073-v3-daily-meal-service-windows.md) | Add versioned daily meal service windows to v3 | Accepted; amended by 0086 |
| [0074](0074-local-mcp-application-control.md) | Control a local Survival Simulator worktree through MCP | Accepted; amended by 0096; amends 0072 |
| [0075](0075-v3-run-scoped-meal-durations-and-timed-eating.md) | Store v3 meal durations per Run and model eating as timed work | Accepted; amended by 0085 and 0097; amends 0056, 0068 and 0073 |
| [0076](0076-api-owned-v3-run-creation-defaults.md) | Keep v3 Run creation defaults and validation in the API | Accepted; amends 0072; amended by 0097 |
| [0077](0077-v3-no-response-housekeeping-entry.md) | Handle unanswered v3 housekeeping knocks with private in-room permission | Accepted; amends 0010 and 0023 |
| [0078](0078-v3-manager-directed-demand-work.md) | Let managers and deputies offer existing v3 demand work | Superseded by 0095; amended by 0091 and 0094 |
| [0079](0079-v3-preserve-unspecified-gender.md) | Preserve unspecified gender in v3 decision context | Accepted; amends 0061 |
| [0080](0080-v3-direct-guest-reception-communication.md) | Let an arriving guest ask reception for saved meal hours | Accepted; amends 0012 and 0071; amended by 0086 |
| [0081](0081-v3-guest-in-room-tv-recreation.md) | Offer voluntary guest TV recreation in assigned rooms | Accepted; amends 0060; amended by 0083 and 0084 |
| [0082](0082-v3-mcp-coherent-choice-snapshots.md) | Bind v3 MCP choice resolution to a coherent snapshot | Accepted; amends 0060 and 0074 |
| [0083](0083-v3-guest-recreation-pressure-growth.md) | Grow guest recreation pressure over awake time | Accepted; amends 0060 and 0081; amended by 0084 |
| [0084](0084-v3-voluntary-guest-reading.md) | Offer voluntary guest reading in known hotel places | Accepted; amends 0060, 0081, and 0083 |
| [0085](0085-v3-seeded-thirst-profile-and-meal-hydration.md) | Seed per-person thirst and hydrate completed standard meals | Accepted; amends 0036, 0054, 0060 and 0075; amended by 0086 |
| [0086](0086-v3-guest-meal-opportunities.md) | Offer voluntary guest meal opportunities before hunger is due | Accepted; amends 0049, 0054, 0060, 0061, 0073, 0080 and 0085 |
| [0087](0087-v3-public-origin-guest-meal-journeys.md) | Allow guest meal opportunities from accessible public locations | Accepted; amends 0054 and 0086 |
| [0088](0088-v3-staff-pre-hunger-meal-opportunities.md) | Offer staff voluntary meals before hunger is due | Accepted; amends 0054, 0068 and 0073 |
| [0089](0089-v3-seeded-guest-names.md) | Seed first-hotel gender and guest names in v3 Runs | Accepted; amends 0054 and 0071 |
| [0090](0090-v3-seeded-staff-names.md) | Seed first-hotel staff display names in v3 Runs | Accepted; amends 0054 and 0089 |
| [0091](0091-v3-staff-boredom-and-voluntary-reading.md) | Model staff boredom and voluntary role-aware reading | Accepted; amended by 0094 and 0095; amends 0030, 0078, 0083 and 0084 |
| [0092](0092-v3-restaurant-wait-and-cook-demand-corrections.md) | Preserve diner choice at restaurant wait expiry and reconcile cook demand | Accepted; amends 0028, 0029, 0031, 0052, 0056 and 0091 |
| [0093](0093-v3-time-of-day-seeded-initial-guest-fatigue.md) | Seed time-of-day initial fatigue for first-hotel guests | Accepted; amends 0054 and 0062 |
| [0094](0094-v3-location-agnostic-manager-work-offers.md) | Let accepted manager work offers travel to the task post | Accepted; amended by 0095; amends 0078 and 0091 |
| [0095](0095-v3-engine-driven-management-work-dispatch.md) | Dispatch management work offers from the engine | Accepted; supersedes 0078; amends 0091 and 0094; amended by 0097 |
| [0096](0096-windows-credential-manager-hosted-fallback-startup.md) | Deliver hosted fallback credentials to application children from Windows Credential Manager | Accepted; amends 0074 |
| [0097](0097-v3-multi-slot-cooking.md) | Use saved per-cook capacity for v3 meal preparation | Accepted; amends 0034, 0058, 0075, 0076 and 0095 |
| [0098](0098-v3-seated-meal-patience-and-continuation.md) | Preserve choice and continue the v3 restaurant meal lifecycle | Accepted; amends 0028, 0029, 0031, 0052, 0058, 0073, 0075, 0086 and 0092 |

## Writing and changing decisions

Add a numbered Markdown record for a consequential decision that constrains architecture, interfaces or operations. Include its status, date, context, options, decision and consequences. Use the [template](template.md). A record is not an implementation checklist or test receipt.

When a decision changes, add a successor record that identifies what it supersedes; update the earlier record's status and link to the successor without rewriting the original reasoning. Update this index in the same change. Git history records implementation work.
