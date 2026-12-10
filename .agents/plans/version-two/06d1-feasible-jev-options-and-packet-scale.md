# Stage 6d.1: Feasible Jev options and full-hotel packet scale

> **For agentic workers:** use this checklist to execute and record the bounded Stage 6d.1 iteration.

**Goal:** Make the 100-person first Jev decision wave fit the provider request limit by removing physically or socially meaningless duplicate destinations, while retaining all genuinely different choices.

**Current baseline:** On v7 scripted Run 124 (100 people, seed 61308), the first boundary froze 91 decisions. Their packet payloads totaled 3,609,922 bytes; the largest was 107,114 bytes with 189 options. In that packet, 63 options were reading in bedrooms, 62 were watching TV in bedrooms, and 61 were resting in bedrooms. The four remaining options were one meal, one water choice, and one staff task. The packet's options occupied 86,495 bytes; evidence occupied 9,127 bytes and shared terms 4,955 bytes. This proves an option/destination problem in the current v7 sample, not that all packet cost comes from options or that all seeds behave identically.

Run 124's location projection also shows that `drink_water` is being added automatically to every location. That includes corridors, stairs, lobby, reception and manager's office. Plausible tap locations for the current hotel are bedrooms, lounge, restaurant, kitchen, staff room and security post. Water remains a local-only, plentiful need activity in this stage.

**Architecture:** Declare activity eligibility by role and setting in the typed activity definition, then intersect that declarative policy with the person's need, location offerings, knowledge, physical access, party assignment, reachability, and local-only rules. The absence of an eligible role/setting pair suppresses that opportunity. Do not add a provider option-count cap or a new special-case switch. Keep activity offerings as scenario data; water is explicitly listed only at plausible tap locations. Work access to a bedroom does not itself grant personal access to every bedroom activity. Keep every genuinely different setting available (for example, a guest's assigned private room versus the communal lounge) and preserve person-specific knowledge.

**Tech stack:** Django, MySQL, React, SimPy, Pydantic codex and existing Jev adapter. No persistence migration is expected; a typed decision contract change must update the single canonical contract version.

**Scope:** Full 100-person first-wave packet measurement, typed activity eligibility, explicit water offerings, and one bounded real-Jev v7 run after packet size is proven safe. If the first boundary applies, continue only to 18:15 for a small follow-through sample. Do not add manager direction, service queues, staff shift rules, role-specific scripts, generic money, outbreak behavior, or broad context compression.

## Tasks

- [x] Inspect Run 124 frozen packets and locate the size driver. Evidence: staff packets offered 61-63 equivalent bedroom activity destinations; the largest packet was 107,114 bytes / 189 options. Water was auto-added at every location by `world/scenario.py`.
- [x] Add a typed, role-and-setting eligibility declaration to activity definitions and enforce it while generating choices. Staff may use staff-only and genuinely shared settings for personal activities, not guest bedrooms merely because work access exists; guests retain their own party's private room and appropriate public settings. The catalog policy is sent with each Jev packet.
- [x] Make water location offerings explicit. Guest bedrooms, lounge, restaurant, kitchen, staff room and security post have water; lobby, reception, manager's office, corridors and stairs do not. Water remains local-only, and its capacity is defined only where offered.
- [x] Add falsifiable rules tests for inclusion and suppression, including the staff bedroom case and a guest's assigned room/public settings. Bootstrap coverage asserts the exact water source set and rejects water elsewhere.
- [x] Validate definitions and packets with the same catalog policy. Bumped the single typed Jev contract source from version 13 to 14; no model migration or bootstrap ruleset change was needed. The API reports contract version 14.
- [x] Generate a fresh 100-person v7 scripted run (Run 127, seed 61400). Its first boundary froze 94 decisions; largest stored packet was 39,884 bytes with 9 options. Measuring the exact Jev request serializer over those frozen packets produced 42,252 bytes maximum, 3,045,287 bytes aggregate, and 9 options maximum. This is below the 60 KB target with no option-count cap.
- [x] Run a fresh 100-person real-Jev v7 scenario (Run 128, seed 61401). The initial 90 decisions all applied in one attempt each and started 87 activities. A same-time follow-up boundary resolved three staff decisions. Progressed to 18:15:06: 140 total requests, all applied with one attempt each; exact serialized Jev request maximum was 41,748 bytes, zero exceeded 75 KB, and no pending decisions remained. The run recorded 11 decision boundaries, 5,513 events and 137 activities. This proves full-hotel request feasibility for this seed, not population calibration.
- [x] Inspect the selected paused Run 128 in the UI and the guest Matthew Holt's recorded choices. The UI displayed 100 people, 18:15:06, current position/activity and causal history; his water choices were local in his assigned bedroom and thirst fell before he later chose food. No staff personal options targeted guest bedrooms.
- [x] Refresh this plan, feature map and roadmap with evidence and limits. Stage 6d.2 remains pending after this scale gate.
- [x] Run behavior coverage and the full validation gate: 150 backend tests, Django check, `makemigrations --check --dry-run`, frontend lint/build and `git diff --check` passed. Lint retains the pre-existing `react(set-state-in-effect)` warning at `frontend/src/App.jsx:353`.
- [x] Obtain a fresh exact-head subagent review, resolve findings, merge to `codex/version-2-simpy` on green, then fast-forward the integration checkout. Review was green at `34162340fd9c2b8f2e3ba5e4165a72a212921ba8`; PR #65 merged to the v2 branch as `3bacdd7d861114118120f0de424354090950524c`, and the integration checkout was fast-forwarded.

## Implemented outcome

`ActivityDefinition.eligible_contexts` is the typed source for which role/setting pairs may use each activity. The option builder intersects that policy with need thresholds, location offers, personal knowledge, access, party room, reachability and local-only rules. `DecisionPacket` rejects an option whose role/setting does not match its activity's catalog definition. The contract version changed in one location; the bootstrap ruleset did not change.

The bounded live run generated 140 real Jev requests across the initial wave, one same-time staff follow-up and subsequent 15 simulated minutes. All 140 succeeded on their first provider attempt. Guest choices included dining, private-room water/rest/reading/TV and shared lounge/game choices; staff's leisure choices stayed in staff-only or communal settings. Seven staff restaurant meal selections in this short sample still motivate the separately scheduled Stage 7a shift/break work; this result is not a population estimate.

## Review focus

- **Meaningful choice retained:** Removing duplicate destinations does not remove a genuinely different social/privacy setting, the guest's own room, a known reachable destination, or an eligible duty.
- **No access-to-amenity inference:** Work access to private rooms does not grant staff personal use of every guest room; permission and personal activity eligibility remain separate facts.
- **Need and knowledge remain causal:** No activity is offered below its pressure threshold, for an unknown/unreachable/inaccessible target, or in an undeclared setting. Suppression comes from typed declarations and person state, not prompt wording alone.
- **Water remains local and ordinary:** Water does not require travel or a shared queue; it is absent where no plausible tap is modeled. It remains distinct from lounge social alcohol.
- **Scale claims are measured:** Report the exact seed, run, request counts, serialization method, largest packet, provider guard and limitations. One 100-person run establishes feasibility for that sample, not population calibration.
- **Provider time is not game time:** Jev latency does not advance simulation time; whole-boundary application remains atomic and deterministic.
