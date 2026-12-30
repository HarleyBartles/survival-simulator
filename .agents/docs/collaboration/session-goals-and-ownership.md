# Session goals and ownership

## One owner, one actual goal

Every worker assignment is owned by one session. An assignment, active chat or owner-card heading is not a Codex goal. Before task-specific inspection or worktree creation, the owner calls the goal tool in their own thread. If no goal exists and the assignment is authorized, the owner creates one, verifies the returned status and objective, and records the result on their card. Do not create a second goal while an unfinished goal exists.

The goal tool is authoritative for active, blocked, paused and complete state. The owner mirrors verified status on their structured card; the manager does not duplicate routine goal/status transitions in the work-slice register, which tracks slice lifecycle, dependencies and evidence. If the goal tool refuses a transition, preserve the returned state and use only a supported recovery operation.

Use the goal tool's current blocked-status threshold: the same blocker must recur across at least three consecutive goal turns, including the original/user-triggered or automatic turns, with no meaningful progress. A cleared or revised blocker resets that count. This threshold governs setting the goal status to `blocked`; it is separate from the two-turn evidence threshold for the alternate blocker-handoff deliverable below.

## Assignment and owner card

Size goals around the complete authorized work slice. The assignment names a measurable deliverable, success and stop conditions, dependency owner and clearing event, file boundaries, resource limits, next checkpoint, and a blocker handoff package when applicable.

The owner card is `roadmap-coordination/sessions/session-N.md`, regardless of the roadmap stage. The owner maintains it as a concise chronological checkpoint record with exact goal result, branch/worktree/base, PR and review state, evidence, dependencies, resource custody and next action. It supplements live tool and repository state; it does not replace them.

For safe card edits, read the current file, build and validate a complete replacement in a temporary sibling, inspect the diff, then atomically replace the file. If an edit times out or leaves uncertain state, stop and recover from a verified copy or history. Do not silently recreate an empty or missing card.

## Handoff and completion

The worker owns implementation, applicable local validation, independent review and fixes, PR publication, and hosted-check repair until the exact PR head has fresh review approval and all four required hosted checks pass. Then the worker reports the exact PR/base/head, review, validation, all four check URLs and resource state to the manager for serialized integration. See [PR testing and integration](pr-testing-and-integration.md).

### Scope authority and PR integration

An active goal/JIT defines the work scope, acceptance criteria, and genuine stop conditions. A limit on behavior changes, Runs, provider/model calls, APIs, or resources is a scope limit; by itself it does not hold an otherwise successful PR in draft or require another user approval for integration.

For a standalone PR, the owner publishes a draft and makes the one-way ready-for-review transition once applicable local validation, fresh exact-head review, and required hosted checks pass. For a manager-assigned rolling batch, the owner instead delivers clean reviewed commits and an evidence-bearing handoff to the manager-owned accumulation PR; the owner does not create a per-batch PR. The manager independently verifies each batch, owns serialized integration, and requires fresh combined-head review and hosted checks before a main cut. A plan's blanket “do not mark ready” or “do not merge” wording is not a separate approval gate by itself. Keep a PR in draft when a current user instruction or explicit manager hold requires it, or when acceptance, review, checks, or a relevant unresolved product decision remains open. A JIT may exclude behavior or runtime work without holding a separately authorized documentation PR; any PR that includes excluded work still needs its own scope authorization.

Complete the goal only when its stated deliverable is achieved. A verified blocker handoff may be an alternate deliverable only when the goal includes it: after the same external blocker persists for two consecutive turns, progress has not cleared it, and no useful safe authorized work remains, report both observations, exhausted self-unblock options, responsible owner, exact clearing event, current artifacts/resources and a dependency-ready recommendation or idle recommendation. The roadmap work remains blocked. A cleared blocker or meaningful progress resets the consecutive count. This is separate from the goal tool's own threshold for assigning `blocked` status.

The manager verifies goal status and the handoff package before assigning replacement work. Do not mark implementation complete from a draft PR, card entry or chat assertion alone.

## Role entrypoints

- Managers: [manager-loop skill](../../skills/manager-loop/SKILL.md).
- Workers: [worker-session-goal skill](../../skills/worker-session-goal/SKILL.md).
- Shared entrypoint: [collaboration goal-loop skill](../../skills/collaboration-goal-loop/SKILL.md).
- Repeatable procedures: [collaboration playbooks](../../playbooks/collaboration/README.md).
