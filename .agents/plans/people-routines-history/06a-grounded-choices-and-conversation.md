# Grounded Choices, Road Facts and Conversation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make opening choices and conversations reflect what people know and have reason to do, with a confirmed closed road and no repeated unchanged messages.

**Architecture:** Extend the current snapshot rules and typed decision contract. The engine supplies choices grounded in recorded personal reasons and knowledge, persists a selected claim through delivery, and records attributed outcomes; Jev chooses only among those choices. Preserve the existing family, room-access, scheduling and failure boundaries. The broader trace viewer and staff tasks remain in stages 6c-6e, but this stage records causation needed by them.

**Tech Stack:** Django, Python, MySQL, React, Jev Choice, pytest.

**Spec:** `.agents/specs/staff-duties-and-tasks.md` (Road closure and grounded intentions; Conversation and repeated information); `.agents/plans/people-routines-history/roadmap.md` stage 6a; ADR-0002, ADR-0003 and ADR-0004.

**Execution Strategy:** `executing-plans` inline. Choice generation, approach resolution, family wrapping and state versioning share boundaries and should be implemented sequentially; request a fresh whole-branch subagent review before merge, as previously authorized.

## Global constraints

- New runs use one registry-selected snapshot and contract version; no backward compatibility is required. Clear incompatible test runs if needed. Keep API and worker on the same checkout and verify readiness.
- Jev receives only the person's knowledge and feasible typed options. Persist exact requests and answers; failure retains existing bounded retry and atomic boundary behavior.
- The road is physically closed for this stage. No future road update, rescue or escape implementation is included. Perceived local danger can still yield feasible protective movement.
- Do not implement tasks, location offerings, a new trace viewer, new communications networks or a global knowledge shortcut here.
- For each added behavior test prove a real failure: run it against the old behavior or temporarily break the behavior, observe the expected failure, restore, and rerun. Avoid shape-only assertions. Keep long-running integration work outside the regular test path.

## Review focus

1. A recipient who already received a claim is not offered the same delivery again; a changed claim or explicit new request can be sent, without reading hidden recipient knowledge (Task 3).
2. The selected claim cannot silently change during travel, interaction, retry or replay, and a failed delivery does not mutate recipient knowledge (Task 4).
3. A calm person has neither an invented road inquiry nor escape goal, while a person with an evidenced reason can seek a report and a person perceiving danger can seek local safety (Tasks 1-2).
4. A receptionist supplies the confirmed closure from personal starting knowledge; front-desk staff are not offered the guest-facing reception query for their own duty, and no staff present or staff without the report fabricates delivery (Task 2).
5. Family proposal wrapping and child responses retain the selected purpose and do not expose undisclosed knowledge (Tasks 3-4).

## Starting seams and file ownership

The merged main checkout registered snapshot version 10. Stage 6a adds persisted inquiry and communication-request state, so it forks the current implementation into v11 and makes v11 the sole registered version. v11 extends `v9.intentions`, which extends older rules; `v4.intentions.assign_initial_intentions` seeds staff and guest goals and `available_decisions_v4` builds broad replacements and generic tell choices. `v4.approaches.start_approach` stores kind and target only, and `complete_approach` chooses the newest claim at completion. `v4.rules` imports those functions directly; simply adding a wrapper in v11 does not change resolution. Inspect the complete version chain and registration before editing: propagate the new behavior through the actual execution path, including family option wrapping and scheduled activity completion. The repository's disposable-run policy permits retiring version 10 rather than supporting old snapshots.

Likely owning files: `backend/simulation/domain/v4/intentions.py`, `approaches.py`, `rules.py`, `travel.py`, `backend/simulation/domain/v8/intentions.py`, `family_travel.py`, new `backend/simulation/domain/v11/` successors, the current version registry, `backend/simulation/api.py`, `frontend/src/components/HotelPlayback.tsx`, and focused tests under `backend/tests/`. Exact current registry and call sites must be confirmed at execution start.

## Task 1: Replace unsupported initial and replacement goals

**Inputs:** generated person role, needs, known relationships and observations; existing intention and option structures. **Output:** grounded initial intentions and typed choices without an unconditional `road_information` or `leave` option.

- [x] Inspect generation through v11 and each inherited `available_decisions` wrapper, including family proposal conversion and paused intention replacements. Confirmed the v11 registry path through v9, v8 and v4, including option selection into approach resolution.
- [x] Add behavior tests across multiple seeded initial populations: guest and staff initial goals do not include road-information merely by role; calm choices have no generic road-information or escape option. Confirm ordinary rest and food paths remain available. Include a person with an explicit recorded travel-related reason and unknown road status, a person with a sourced current answer, and perceived danger with local protection but no road escape.
- [x] Define the persisted inquiry reason with source and time. A known, unresolved travel need or a received question qualifies; an ordinary closed-road fact alone does not. Do not fabricate travel needs at initialization. Generate a road inquiry only if that reason exists, the person lacks a confirmed answer and knows a reachable source; include the reason and source in the option. Remove unconditional `leave` replacements and gate local danger movement on the person's own observation. Preserve empty-option scheduling and existing family and safety mechanics.
- [x] Make a valid recorded inquiry actionable from an ordinary active intention. Filter unsupported inherited road choices after family wrapping, offer a grounded family proposal when dependents are present, and preserve the inquiry fields through group-travel execution.
- [x] Keep the family travel response/review menu exclusive while a child or guardian decision is pending. When a teen-selected alternate is accepted, execute that destination and its `travel_to` approach, not the replaced reception inquiry.
- [x] Apply inquiry-scoped cooldowns to solo and family reception visits. A failed unchanged inquiry is not immediately reoffered; a new observation or a distinct inquiry can make it actionable again.
- [x] Keep reception queries within role and age boundaries: front-desk staff cannot ask their own desk, and children under 13 cannot independently pursue an inquiry to reception or a companion.
- [x] Retain inquiry identity and failure evidence when a route is blocked for a solo or family trip, so the same blocked approach is suppressed while a distinct inquiry remains eligible.
- [x] Interrupt family travel as a group when an information request or delivered reply reaches a travelling member; link the interruption to the triggering observation so a dependent cannot continue alone.
- [x] Assert the danger-dependent shelter choice exists only with a current observed threat; keep a no-observation negative case.
- [x] Prove the tests fail when the initial goal remapping or inquiry option is removed, implement the v11 path, and run the focused tests. Confirm options contain no hidden road fact.

## Task 2: Seed and deliver the road report

**Inputs:** scenario storm closure and named reception staff. **Output:** per-person sourced knowledge and attributed successful or failed inquiry outcome.

- [x] Add scenario tests showing receptionists start with a confirmed “The road is closed” report, with scenario source and time; ordinary guests do not receive it globally. Verify the road boundary remains blocked and front-desk staff cannot select the guest-facing ask-reception action for their own duty.
- [x] Add an interaction test in which a guest with an evidenced inquiry meets a knowledgeable receptionist, receives that exact report with the staff member as immediate source, and completes the road-information intention. Exercise an unattended desk and an available worker without the report; no report or completed intention is fabricated. Preserve last known reports and private visibility.
- [x] Seed the report on front-desk staff's personal knowledge at scenario creation. Preserve topic, report source and confirmation through the actual approach completion and recipient knowledge. Completion follows delivered confirmed knowledge, not global `road_blocked`; unfinished interaction time does not grant knowledge.
- [x] Suppress generic reception queries that otherwise return a road fact for an unrelated question. Require a grounded road inquiry for the v11 report path; retain the front desk's own no-self-query boundary.
- [x] Prove report seeding matters by removing it and observing the expected test failure; run focused scenario and approach tests.

## Task 3: Offer specific purposeful messages

**Inputs:** sender-visible shareable knowledge, observed recipient, and sender's recorded prior deliveries or explicit request. **Output:** typed choice carrying stable message identity, subject, claim, source and recipient.

- [x] Add tests using a sender who knows distinct claims: each offered message identifies the actual claim and target, private claims are never offered, and recipient hidden knowledge does not alter the sender's options. A recorded delivery suppresses that identical request; a new explicit request remains possible. A failed delivery alone does not imply receipt.
- [x] Replace generic `tell_person` options with claim-specific replies to a recorded question, using sender-visible knowledge, stable claim identity, original source and time. Store sender-side delivery evidence; do not inspect recipient knowledge. Document request semantics in the Jev decision contract. The only v11 purpose currently implemented is answering a recorded information request.
- [x] Ensure choice identifiers include recipient, request and claim identity without collision. Message choices are direct individual replies and do not participate in family travel proposal wrapping; non-message options remain available.
- [x] Link information requests to their originating inquiry. Suppress immediate retries for an unchanged inquiry, reuse an existing pending request if a retry is made after a meaningful change, and allow a genuinely new inquiry to be offered separately.
- [x] Remove the message option builder in a temporary mutation and observe the claim-specific message test fail; run focused choice, knowledge and family tests.

## Task 4: Deliver the chosen message and record causation

**Inputs:** validated selected option and frozen message identity from Task 3. **Output:** a delivered or failed exchange with stable links to request, intention, approach, recipient and actual claim.

- [x] Add a test that chooses claim A, adds a newer claim B before completion, and verifies delivery still contains A. Test recipient departure: no knowledge or delivery record appears, and the request remains answerable after the recipient returns. Test successful delivery and a new explicit request.
- [x] Carry the chosen message through frozen answer resolution and approach interaction. At completion validate the sender still owns the shareable claim and the recipient remains present; record sender, recipient, topic, selected claim, source, time, outcome, and approach, intention and request identifiers. Only success changes recipient knowledge and sender delivery evidence. Preserve original and immediate sources; exclude private claims.
- [x] Revalidate recipient health and infection status at completion for messages and topic-specific questions. Failed message events retain request, claim and intended recipient IDs without recording a receipt.
- [x] Preserve the inherited actor-eligibility gate before adding v11 choices, and revalidate sender health and infection status when a scheduled message completes.
- [x] Close only the matching open road inquiry after a confirmed report is delivered by reception or a companion. Keep unrelated current intentions unchanged.
- [x] Add the communication request and source events to the recipient's decision context. Include approach and intention identifiers in outcomes so later playback can connect the events.
- [x] Keep group-travel interruptions consistent at both request creation and message delivery, including participant observations and an event link for the later causal trace.
- [x] Prove the option test fails without the claim-specific builder, then run focused resolution, interruption, family and replay-related tests.

## Task 5: Run-level verification and handoff

- [x] Verify version registration, worker compatibility, snapshot creation, existing Jev choice contract and frontend handling. Update README and ADR/design references only where actual behavior changed; update the roadmap 6a status and record stage 6b dependencies. The design and ADR already in the working tree belong in the iteration PR.
- [x] Run focused backend tests for every new behavior and relevant existing family, room-access, scheduling, replay and API tests. Use `..\.venv\Scripts\python -m pytest -q` from `backend` as required by the repo hook; keep slow integration scenarios separately invoked. Run frontend checks only if frontend is changed. Follow the user's instruction to prove new tests fail for their intended reason.
- [x] Make the roadmap API distinguish missing plan files from saved empty checklists and parse checked boxes with either lowercase or uppercase X; cover both cases in the progress fixture.
- [x] Replace unsupported roadmap research links with sources that support the Sims object-affordance and Dwarf Fortress history-generation examples. Normalize the new plan, shared design and ADR to LF so the branch passes default `git diff --check`.
- [x] With authorized real Jev credentials and the local worker aligned, run a bounded new scenario. Inspect its actual provider, version, cost, and saved requests, answers and outcomes. The opening storm scenario does not naturally generate a road inquiry, communication request or nearby danger, so verify those branches with focused deterministic tests and defer a live message-sender run until 6d introduces request generation. Do not invent opening motivations to force a call or present one run as proof of frequency. Stop after sufficient evidence. Test runs may be cleared.
- [x] Request an independent fresh subagent review of the final diff and ADR coverage per `REVIEW.md`, address findings, rerun affected checks, and publish/update PR #25. The latest fresh review found no actionable findings.
- [x] Merge PR #25 only after clean fresh review and bring the main checkout up to date, consistent with prior authorization.
