# Stage 6a: Typed staff identity and reporting

Status: implementation in progress on `codex/v2-staff-identity-reporting`, planned against v2 merge `de7b566` (PR #57).

Roadmap: [Version-two roadmap](../../../docs/v2/roadmap.md), Stage 6a  
Feature map: [V2 simulation feature map](../../../docs/v2/feature-map.md), staff roles and reporting  
Governing constraints: [V2 simulation invariants](../../../docs/v2/simulation-invariants.md), especially 1-5, 8-9, 12-16  
Accepted decisions: [ADR-0015](../../../docs/decisions/0015-explicit-staff-reporting-and-role-work.md), amending [ADR-0010](../../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md)

## Purpose

Give each hotel employee a typed job identity, department and direct reporting relationship. Establish the approved 11-person roster in the 100-person hotel while preserving person-specific knowledge and the manager-first road briefing. This stage supplies identity and organization facts for later work; it does not make staff follow duties or reveal other workers' live state.

## JIT baseline

At `de7b566`, `world/scenario.py` defines `STAFF_COUNT = 5` and creates a manager, one receptionist, one housekeeper and two security officers. `Person.job_title` is free text in `world/models.py`, `PersonState.job_title` is free text in `world/codex.py`, and `world/services.py` serializes that string to Jev and the React client. The scenario's road briefing already targets all generated staff through a roster query. The run API allows a minimum of six people, and current tests commonly use six to produce one guest alongside five staff.

The accepted ADR already establishes explicit job/department/supervisor data, separate from trust and personal relationships, and says reporting does not reveal worker state or force work. No new architecture decision is required for this implementation.

## Scope and decisions

- Define one canonical typed staff job catalog. The initial jobs are hotel manager, receptionist, housekeeper, security officer, head chef and cook. Department and display title come from that catalog; do not persist duplicate free-text title or department values.
- Store a nullable typed job code and a nullable direct-supervisor foreign key on `Person`. Guests have neither. Staff have a job code; only the manager has no supervisor. Validate staff job/supervisor assignments and reject self-reporting, cross-run links and reporting cycles during scenario construction.
- Declare the initial scenario roster as seeded profile data with stable person codes: one manager; two receptionists; one housekeeper; two security officers; one head chef; four cooks. The manager supervises reception, housekeeping, security and the head chef; the head chef supervises the four cooks. A 100-person run therefore has 89 guests. Staff count derives from this roster definition rather than an independent numeric constant.
- Carry a person's own job definition and direct-supervisor identity in that staff member's decision profile. Do not send subordinate lists, coworkers' location, activity, condition, needs or private knowledge. A role or reporting line does not grant trust, room access, location knowledge, task acceptance or a decision wakeup.
- Keep the current manager-first road-closure report and briefing. The manager receives the external road report; the ten direct reports receive the manager's sourced briefing, including both receptionists and all kitchen employees.
- Expose derived title, department and report-to in staff inspection UI. Keep these organization facts separate from a person's private perception of other staff.
- Increase the minimum total population to 12 (11 staff plus one guest) using a single scenario-derived value shared by API validation. The existing 12/30/100 UI choices remain valid.
- Replace free-text job title throughout bootstrap, typed packet, API and frontend. Bump the Jev contract version only at the single authoritative declaration because the person packet changes. Add a forward data migration for currently persisted titles and supervisor links; do not retain a runtime compatibility path for old packet versions.
- Update `AGENTS.md`, the simulation-modeling skill and the relevant invariant so future role/duty work reads ADR-0010/0015 and keeps organizational identity separate from trust, access and delivered knowledge.
- Add no package. Existing Django relations/constraints and Pydantic typed models are sufficient; no generic organization framework is justified by this one hotel roster.

## Out of scope

- Duties, schedules, requests, task assignment or voluntary work decisions (Stage 6b onward).
- Shifts, communication devices, channel failure or staff-to-staff message delivery.
- Role-specific access permissions or new location-knowledge rules. These must be modeled separately from job identity and reporting when a later stage gives them a concrete behavior.
- New family, infection, social-trust or relationship mechanics.
- Support for replaying decisions frozen under the old Jev packet contract.

## Acceptance

- A generated 100-person run contains 89 guests and 11 staff with the exact role counts above. The same scenario roster and supervisor graph are present across seeds; seeded names and personal profiles may vary.
- Each staff member has one catalogued job and the declared direct supervisor. Every supervisor link stays within its run, no person supervises themself, and the graph has no cycles. Guests have no job or supervisor.
- The head chef's four direct reports are the cooks. The manager's direct reports are the two receptionists, housekeeper, two security officers and head chef.
- Each employee's frozen Jev packet carries only their own typed role/department and direct-supervisor identity. A guest has no organization profile. A supervisor packet contains no direct-report roster or live subordinate state.
- The manager-first road-closure report reaches the manager, then the briefing lists the manager's ten direct reports exactly once. All 11 staff have one sourced road-closure evidence record; guests receive none.
- The operator can distinguish job and department in staff inspection and see the direct supervisor. Guest presentation remains unchanged.
- API/scenario reject fewer than 12 or more than 100 people with a clear validation error; UI population choices remain valid.
- Existing persisted v2 job titles migrate to typed codes and their current direct-report arrangement; migration checks pass without a second runtime representation of job title.
- `makemigrations --check`, migration application, Django checks, focused scenario/packet/API tests, the backend suite, frontend lint/build and diff checks pass. The changed tests demonstrate behavior, not code shape.
- Before closeout, demonstrate at least one new negative test fails for the specific violated rule (for example, leaking a direct-report roster into a Jev packet or accepting a guest with a supervisor), restore the implementation and observe the focused suite pass.
- Update this plan's task boxes, the feature map, roadmap status, simulation-modeling skill, `AGENTS.md` and simulation invariants to match the reviewed code. No new ADR is expected because ADR-0015 already governs this architecture.
- Obtain a fresh exact-head independent review, resolve findings, verify required checks, merge the PR into `codex/version-2-simpy`, and fast-forward the v2 checkout.

## Implementation tasks

### Task 1: Add the typed role catalog and direct reporting state

- [x] Define typed job and department names, validated role definitions and canonical title/department serialization.
- [x] Replace `Person.job_title` with job code and add the direct-supervisor relation plus constraints/validation for guest, staff and same-run ownership.
- [x] Add the migration and backfill current v2 titles and manager-supervisor links; migration application is exercised by the test database.
- [x] Add focused catalog and reporting-graph tests that reject invalid catalog values and cycles, and verify guest/staff data and the generated hierarchy.

### Task 2: Generate and brief the approved staff roster

- [x] Replace fixed staff count/title tuples with the typed 11-person scenario roster and stable person codes.
- [x] Derive minimum population size and staff totals from the roster catalog; align API validation.
- [x] Carry each profile through bootstrap without changing seeded guest variation or bootstrap event ordering.
- [x] Prove exact staff counts, reporting graph, ten manager-first briefing recipients, all-staff road knowledge and guest count in a 100-person scenario.

### Task 3: Project person-scoped job facts and update guidance/UI

- [x] Replace free-text job title in `PersonState`, frozen packets, service projections and API payloads with the typed staff identity.
- [x] Project only the decision owner's own role and direct supervisor. Add a negative packet test proving guests and managers do not receive staff-only organization/live-worker data.
- [x] Show derived job title, department and report-to in staff person inspection; keep markers and guest detail behavior intact.
- [x] Update contributor `AGENTS.md`, the simulation-modeling skill and the staff identity invariant to point back to ADR-0010/0015 and preserve the privacy/agency boundary.

### Task 4: Validate and close Stage 6a

- [x] Demonstrate the new negative behavior test fails before the fix, restore the fix, then run focused tests, migration checks, Django checks, the backend suite and frontend lint/build.
- [x] Review exact diffs for duplicate title/department sources, extra job-specific decisions, packet privacy leaks and incorrect minimum-size errors.
- [x] Update feature-map and roadmap claims from the implementation and observed checks.
- [ ] Obtain fresh independent exact-head review, resolve findings, verify required checks, merge to v2 and fast-forward this checkout.
