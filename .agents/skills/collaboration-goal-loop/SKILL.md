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
4. If the goal tool rejects the operation, report the exact current objective/status and exact tool error to the manager. Keep working only on work already authorized by the existing goal; a manager cannot create or update a goal in another thread through the current goal-tool interface. If the goal is `blocked` and only the user/system can clear it, the manager must tell the user with the exact stale objective and blocker, then wait for the user to clear it and provide a replacement assignment that is explicitly authorized. The owner then creates the replacement goal in their own thread. Do not claim that an owner-card entry or new chat assignment has changed the blocked goal.
5. Mirror the real goal on the owner's card, including success/stop/next action/dependency/resource details, and return the tool result plus card path/hash.

The manager verifies the tool result, card mirror and live thread status. “Understood”, “will do”, an `Active goal` card heading, or a thread marked active is not proof that a goal was set.

## Work through dependencies

An owner waiting for another session still needs a concrete next action. Continue safe non-overlapping work, such as preparing a source-grounded review checklist or checking a separate interface. When no useful independent action remains, complete a precise blocker handoff: record the missing artifact/decision, responsible owner, exact clearing event, last verified checkpoint, branch/artifact state, and resource custody. Report the handoff to the manager. Do not create polling or sleep loops.

If the goal tool has already marked the goal blocked, a later dependency update does not by itself reactivate it. Follow the tool's status rules. Do not set it complete unless the objective is complete. If only the user/system can resume it, tell the manager exactly what action is needed and preserve the current work state.

## Close a handoff and continue

At success, report exact artifact and base/head or source pin, hashes, owner-owned review result, validation evidence and limitations, and resource status. Review findings require a corrected exact-head review before success, unless the finding itself is a documented blocker handoff.

The manager verifies the handoff, then gives the owner a new bounded assignment when useful work remains. PR admission and merge remain manager-controlled and serialized. After a merge, fast-forward main, reconcile roadmap/feature-map/resource/dashboard state and notify only affected owners. The owner refreshes their worktree to the new base before continuing affected work.

## Quick checks

Before work: Is there a real goal-tool objective? Does the owner card mirror it? Is the next action executable now?

At closeout: Is the success or blocker handoff exact? Are review, validation, resource and branch states recorded? Is the tool status honest?

If a goal exists only in chat/card, tell the owner to call the goal tool. If the tool refuses because an unfinished goal exists, capture the exact error and resolve that constraint without fabricating completion.
