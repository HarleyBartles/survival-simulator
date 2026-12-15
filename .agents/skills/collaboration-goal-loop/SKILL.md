---
name: collaboration-goal-loop
description: Use when entering parallel Survival Simulator work and selecting the manager or worker workflow.
---

# Collaboration goal loop

This is the shared entrypoint for parallel Survival Simulator work. Use the [manager loop](../manager-loop/SKILL.md) when coordinating sessions, roadmap work, dashboard state, resources, or PR integration. Use the [worker session goal](../worker-session-goal/SKILL.md) when carrying out an assigned goal. The [coordination guide](../../coordination/README.md) defines shared records and repo workflow.

## Shared rules

- The goal tool is authoritative for whether a thread has an active, blocked, paused, or completed goal. A chat assignment, owner-card entry, or thread activity indicator does not create or prove a goal.
- Goal creation requires explicit user, system, or developer authorization. The owner calls the goal tool in their own thread and reports the actual result.
- Keep each goal achievable, but size it to the complete authorized work slice rather than a tiny milestone. When ready and authorized, one goal normally spans exact-main JIT refresh, implementation, relevant validation, the owner's independent subagent review/fix/re-review cycle until green, and a draft PR handoff. Do not stop at a JIT, publication, sync, or pending-review milestone when contiguous implementation remains available. Planning-only goals are appropriate only for an explicitly requested plan/audit or a genuine external decision/dependency; record the owner and clearing event. Review and ordinary fixes stay inside the same owner goal; do not ask peer sessions to review or fix routine changes.
- File overlap alone is merge-order work, not a blocker. Before leaving a session idle or reporting blocked, identify the exact operation or acceptance case that lacks a semantic contract, decision, or shared resource, and check whether the authorized owner can produce that contract inside the same goal. If a broad roadmap-stage gate holds back independent work, ask the manager to split or untangle the dependency. Do not create owner goals solely for merge receipts or other brief administration.
- The owner maintains their card and performs the owner-owned review cycle. The manager assigns work, reconciles shared status, controls serialized PR integration, and verifies handoffs.
- For PRs targeting `main`, the owner runs the JIT's focused checks and reports the exact head, fresh review, and local validation before asking for a ready-for-review transition. Marking a PR ready starts the required hosted `Django tests` and `Frontend checks`; it is not merge-queue admission. Both checks run again on the merge-group commit. After PR CI runs, the owner verifies both checks on the exact current head and reports their check URLs and SHA. The manager verifies the live head and results independently; a chat/card assertion is a pointer to verify, not a substitute. Do not admit or merge a PR whose required checks are absent, pending, skipped on a ready PR, or failing. Draft PRs skip jobs, and converting back to draft cancels in-flight checks.
- Check current goal-tool recovery capabilities when a goal is blocked. Follow the tool's available operation; do not present current tool limits as a permanent product policy.
- Cross-session Codex messages use `model: "gpt-6-luna"` and `thinking: "medium"` in tool arguments.
- Before a cross-session message, refresh the live Codex session/thread list and map the intended session title/number and owner to its current exact thread ID. Read the target thread metadata to confirm its title and ID, then send only to that verified ID and confirm the send result names the intended destination. Do not infer a recipient from a roadmap stage, owner-card filename, session number alone, stale message, or copied thread ID. If the recipient is ambiguous, route the question to the verified manager thread or ask; do not guess. Send peer messages only for a concrete assigned dependency or handoff. Routine progress goes to the manager thread.

Read the role-specific skill for the steps and responsibility boundaries.
