---
name: collaboration-goal-loop
description: Set and maintain real Codex goals for bounded work across Survival Simulator sessions.
---

# Collaboration goal loop

Use this workflow when the manager assigns, reviews, resumes or closes work in a parallel Survival Simulator session. A chat message or owner-card entry is not a Codex goal. The goal tool is authoritative for whether that session has an active, blocked, paused or completed goal. Creating a goal requires explicit user, system, or developer authorization. A manager's chat alone is not authorization unless it conveys a specific assignment already authorized by the user/system. Without authorization, report the gap and continue only work already authorized by the existing goal.

## Assign a bounded goal

The manager checks the roadmap and dependencies, roster, owner card, live thread/model status, branch/worktree/PR and resource custody. Then send one achievable objective ending in a reviewable handoff. Include:

- deliverable and exact scope;
- measurable success condition;
- stop condition, including a valid blocker handoff;
- next checkpoint and handoff recipient;
- dependency owner and clearing event, plus safe useful work while waiting;
- file/interface and resource boundaries.

For cross-session Codex messages, set `model: "gpt-6-luna"` and `thinking: "medium"` in tool arguments on every call.

## Set the real goal in the owner's thread

The recipient must perform these steps in their own session thread:

1. Call `goals__get_goal` and inspect the exact objective and status.
2. If there is no unfinished goal, call `goals__create_goal` with the bounded assignment. A successful tool result is required before saying the new goal is set.
3. If an unfinished goal exists, do not create a second goal. Continue that goal through its actual success or blocker-handoff outcome. Use `goals__update_goal(status="complete")` only when its objective is truly achieved and no required work remains. Use `status="blocked"` only after the same blocking condition recurs for three consecutive goal turns, counting the original/user-triggered turn and any automatic continuations. Never change status just to make goal creation possible.
4. If the goal tool rejects the operation, report the exact current objective/status and exact tool error to the manager. Keep working only on work already authorized by the existing goal; a manager cannot create or update a goal in another thread through the current goal-tool interface. If the goal is `blocked`, check the tool's current recovery capabilities. Under current behavior, only user/system action can clear or resume it. The manager records the exact stale objective, blocker and clearing event on the owner card, then tells the user only which session needs its goal cleared or resumed. Wait for that action. After it is cleared, the manager sends the explicitly authorized replacement assignment; the owner creates the new goal in their own thread. If the tool adds a manager-side recovery operation, follow its documented behavior. Do not claim that an owner-card entry or new chat assignment has changed the blocked goal.
5. Mirror the real goal on the owner's card, including success/stop/next action/dependency/resource details, and return the tool result plus card path/hash.

The manager verifies the tool result, card mirror and live thread status. “Understood”, “will do”, an `Active goal` card heading, or a thread marked active is not proof that a goal was set.

## Owner-owned exact-head review cycle

For a JIT, source change, or PR, the change owner dispatches the independent read-only review subagent in their own session. The review cycle is part of the same active goal:

1. Freeze the exact files/head and record the base, head, diff hash, scope, and relevant plan before dispatching the subagent.
2. Keep the reviewed snapshot unchanged while the reviewer reads it. The owner can perform safe, non-mutating validation or prepare context during this time.
3. When findings arrive, fix actionable issues in the owned branch, run the relevant validation, capture the new exact head/diff, and dispatch a fresh independent review in the same session.
4. Repeat until the independent reviewer passes the exact final head with no actionable findings. Report that review, the final refs, validation, and resource state to the manager.

Do not close or mark the goal blocked merely because the review is running, a finding needs a fix, or a repeat review is pending. These are expected steps in the assigned work, not external blockers. Do not ask another session or the manager to perform routine review or fixes. If review tooling or a real external dependency makes progress impossible, continue other safe authorized work; only hand off a precise blocker after no useful independent action remains. A finding is a blocker only when an explicit external decision or dependency prevents correction, not just because the reviewer found a problem.

## Work through dependencies

An owner waiting for another session still needs a concrete next action. Continue safe non-overlapping work, such as preparing a source-grounded review checklist or checking a separate interface. When no useful independent action remains, complete a precise blocker handoff: record the missing artifact/decision, responsible owner, exact clearing event, last verified checkpoint, branch/artifact state, and resource custody. Report the handoff to the manager. Do not create polling or sleep loops.

If the goal tool has already marked the goal blocked, a later dependency update does not by itself reactivate it. Follow the tool's current status and recovery rules. Do not set it complete unless the objective is complete. Under current tool behavior, user/system action is required to resume it; tell the manager what action is needed and preserve the current work state. Recheck the tool capabilities if they change.

## Close a handoff and continue

At success, report exact artifact and base/head or source pin, hashes, owner-owned review result, validation evidence and limitations, and resource status. Review findings require correction and a fresh exact-head review in the same goal before success. A blocker handoff is appropriate only when an external dependency prevents correction or review and no useful authorized work remains; do not use it to stop on ordinary review findings.

The manager verifies the handoff, then gives the owner a new bounded assignment when useful work remains. PR admission and merge remain manager-controlled and serialized. After a merge, fast-forward main, reconcile roadmap/feature-map/resource/dashboard state and notify only affected owners. The owner refreshes their worktree to the new base before continuing affected work.

## Quick checks

Before work: Is there a real goal-tool objective? Does the owner card mirror it? Is the next action executable now?

At closeout: Is the success or blocker handoff exact? Are review, validation, resource and branch states recorded? Is the tool status honest?

If a goal exists only in chat/card, tell the owner to call the goal tool. If the tool refuses because an unfinished goal exists, capture the exact error and resolve that constraint without fabricating completion.
