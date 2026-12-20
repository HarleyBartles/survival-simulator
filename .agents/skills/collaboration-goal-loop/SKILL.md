---
name: collaboration-goal-loop
description: Use when entering parallel Survival Simulator work and selecting the manager or worker workflow.
---

# Collaboration goal loop

Use this shared entrypoint when coordination, session assignments or parallel work is involved.

## Route by role and task

- Session management, roadmap grooming, dashboard status, resource coordination or PR integration: follow the [manager-loop skill](../manager-loop/SKILL.md).
- An assigned worker goal, implementation, validation, review, PR ownership or handoff: follow the [worker-session-goal skill](../worker-session-goal/SKILL.md).
- For shared policies and current-record locations, use the [collaboration document index](../../docs/collaboration/README.md).
- For a repeatable end-to-end task, select a [collaboration playbook](../../playbooks/collaboration/README.md).

## Apply shared policy

The goal tool owns actual goal state. The owner creates/verifies their goal and maintains the owner card; the manager reconciles slice lifecycle, dependencies and evidence in the work-slice register and owns serialized integration. Routine goal/status transitions are not duplicated in that register. File overlap alone is merge order, not a blocker. Use the standalone owner PR lane unless the manager explicitly assigns a rolling batch; in that lane, owners hand off clean reviewed commits and relevant validation to the manager-owned accumulation PR. Use [session goals and ownership](../../docs/collaboration/session-goals-and-ownership.md#scope-authority-and-pr-integration) and [PR testing and integration](../../docs/collaboration/pr-testing-and-integration.md) for the exact lane.

Read the detailed concern document at the task trigger. Do not copy its full policy into another skill or playbook; update the canonical source and its route when policy changes.
