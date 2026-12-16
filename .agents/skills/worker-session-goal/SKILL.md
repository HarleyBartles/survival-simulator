---
name: worker-session-goal
description: Use when carrying out an assigned Survival Simulator goal across a worktree, validation, review, and handoff.
---

# Worker session goal

Use this skill when you own an assigned task in a parallel Survival Simulator session. The manager assigns and integrates work; you own your goal, branch/worktree, validation, review cycle, and handoff.

## Message the correct thread

Progress and handoff reports go to the verified manager thread. Before any peer-session message, identify the intended owner and session title from the current roster, then refresh the live Codex session/thread list and look up that exact title. Store the exact returned ID as `target_thread_id`; use that unchanged value for the metadata read and send. Require the metadata's returned ID and title to match the selected list entry, and confirm the owner/title pairing against the roster. Then require the send result's `threadId` to match the same value. If metadata is absent or the ID/title mismatches, do not send; refresh the list and resolve again, or ask the manager. Never guess from stage number, card filename, session ordinal, stale notes or a copied ID. Message peers only for a specific dependency or handoff authorized by the assignment. If the intended recipient is unclear, ask the manager rather than sending to a guessed thread. The coordination guide documents a falsifiable positive/negative routing trace.

## Establish the real goal

In your own thread, call `goals__get_goal` and inspect the exact objective/status. If there is no unfinished goal and the assignment is explicitly authorized by the user/system, call `goals__create_goal` with one achievable deliverable and a measurable success/stop condition. A manager's message is sufficient only when it carries that already-authorized assignment. Report the successful tool result before saying the goal is set, then mirror it on your owner card with the next checkpoint, dependency and resource state.

If a goal exists, do not create a second goal or change its status just to make room. Continue the existing goal through its real success or blocker-handoff outcome. Use `goals__update_goal(status="complete")` only when the stated handoff is achieved. Use `blocked` only under the goal tool's current criteria, after checking whether a supported recovery operation exists. Under the current tool rule, that means the same blocker has recurred for at least three consecutive goal turns, counting the original/user-triggered and automatic turns, and no meaningful progress remains. Do not block for a review in progress, ordinary review findings, or fixes that belong to the same goal.

New goals should explicitly include a blocker-handoff package as an alternate deliverable. If the same verified external blocker is present for two consecutive goal turns, meaningful progress has not happened between those turns, and triage finds no useful safe authorized work, report the package to the manager: both observations with timestamps/evidence, blocker category, self-unblock work exhausted, responsible owner and exact clearing event, current branch/artifact/resource state, and a dependency-ready replacement goal or a reason to leave the session idle. A cleared blocker or meaningful progress resets the count. File overlap, pending review, ordinary findings, and same-goal fixes are not qualifying blockers. Once the stated handoff package is complete, the goal may be completed because that deliverable is achieved; the implementation remains blocked. Do not set the tool status to `blocked` before its supported threshold, and do not claim implementation success. This applies to goals created with the handoff deliverable; do not assume an older goal includes it or complete an older goal on that basis without explicit authorization.

## Work and review in the same goal

Treat the goal as the complete authorized slice. When implementation is authorized and dependencies are ready, continue from JIT refresh through implementation, relevant validation, exact-head independent subagent review, fixes and fresh re-review until green, and a draft PR handoff. Do not close the goal after a plan-only or publication-only milestone when the assigned implementation remains ready to proceed. A plan-only goal is complete only when that is the requested outcome or the plan discovers a genuine external decision/dependency that prevents safe implementation; deliver the exact blocker, owner, clearing event, last checkpoint, artifact and resource state. Waiting for a subagent review, ordinary findings, or required fixes is not an external blocker.

If the manager authorizes a scope extension during an active goal, continue the same goal and record the addendum on your card. If the goal tool cannot edit its objective, preserve the actual tool objective verbatim and label the manager's authorized addendum separately; do not claim the tool objective was edited or create a second goal just to rename contiguous work.

For every PR targeting `main`, run the focused checks required by the JIT and report the exact head, review, and local validation before requesting the ready-for-review transition. Marking the PR ready starts the hosted `Django tests` and `Frontend checks`; it is not merge-queue admission. Then verify both checks are green on the exact current PR head SHA and report their URLs and SHA to the manager. Do not report the PR as ready for merge while required checks are absent, pending, skipped on a ready PR, or failing; if a check fails, diagnose and fix it in the same goal, then verify the rerun on the new head. A failure that also reproduces on the base still needs a fix; baseline reproduction diagnoses provenance but does not satisfy the required check. Draft PRs skip CI jobs, and converting back to draft cancels in-flight checks. When a PR is queued, GitHub reruns the required checks on its merge-group commit; the manager verifies those results before merge.

For a JIT, source change, or PR, own a fresh independent read-only subagent review of the exact plan or final source/PR head in your own session. Freeze and record the exact base/head/diff and scope before review. Keep the snapshot unchanged while the reviewer reads it.

If the reviewer finds actionable issues, fix them in your owned branch, run relevant validation, freeze the corrected exact head, and dispatch a fresh independent review. Repeat until the exact final head passes with no actionable findings. Keep the same goal active through this cycle. A running review, ordinary findings, or a pending repeat review are expected work, not blockers or reasons to assign a peer session. Never ask another session to review or fix routine work.

Before reporting a blocker, classify it as file overlap/merge order, a missing semantic contract, a user decision, or a shared resource. File overlap alone does not stop implementation: continue in your isolated worktree and let the serialized merge queue resolve textual conflicts. For a missing contract, name the exact operation or acceptance case that needs it and check whether the assigned goal can define, implement, and validate that contract in the same slice. If a broad roadmap-stage gate is blocking independent work, show the manager the separate deliverable that can proceed. If a real external dependency prevents progress, continue any safe authorized independent work; when none remains, provide a precise blocker handoff with the missing artifact/decision, responsible owner, clearing event, last verified checkpoint, exact branch/artifact state, and resource custody. Do not poll or sleep-loop.

## Keep the owner card and resources true

Use the stable card path `roadmap-coordination/sessions/session-N.md` for Session N, regardless of the roadmap stage assigned. Keep prior stage work as chronological sections within that card; do not rename the active card when the session changes stages.

Update your own card at meaningful goal, branch/head/base, PR, evidence, blocker, next-action, or resource changes. Record exact branch/worktree/base, goal status, PR/review/check state, latest evidence, active resources, next action and cleanup trigger. Update `resources.md` as required for shared leases. Do not use the owner card as a transcript and do not claim goal creation from a heading or chat acknowledgement.

Before using a shared model, database, port, run, or container, check ownership and follow the assigned JIT/runbook. Preserve exact run identities and data through the stated handoff trigger. Only clean the exact authorized resource after its evidence trigger.

### Git stash ownership and recovery

The stash stack is shared by linked worktrees in the same repository. Stash only your own changes from your verified worktree, and record the full object ID plus source worktree, branch, base/HEAD, purpose and file scope on your card. Do not treat `stash@{N}`, its message, author or recorded branch as ownership proof. Prefer an owner branch or commit for handoff.

Restore only after the owner confirms the exact object and asks for recovery. Inspect the object read-only, create a new clean owner-owned worktree at its recorded base, then `git stash apply <full-object-id>` there. Keep the original entry until the owner confirms recovery. Do not use `pop` or `stash branch` on shared entries, or `drop`, `clear`, prune, apply, rewrite, reset, clean or switch another owner's stash/checkout. On unclear provenance, conflicts or unexpected files, stop and hand off exact state; do not resolve or clean another owner's work.

Use the repository's [stash ownership and recovery JIT](../../plans/worktree-stash-ownership-and-recovery.md) for the full procedure and boundaries.

## Close the handoff

Report the exact artifact and source pin or base/head, hash, owner-owned review result, validation/evidence, limitations, remaining dependency, and resource state to the manager. Complete the goal at its stated handoff, including a precise blocker handoff when that is the authorized outcome. Do not claim unfinished implementation is complete. The manager verifies the handoff and decides PR queue admission/merge.

For assignment, dashboard reconciliation, shared records, and integration order, see the [manager loop skill](../manager-loop/SKILL.md) and the [coordination guide](../../coordination/README.md).
