# Collaboration playbooks

Use these repeatable workflows when the situation matches. Each playbook combines role skills, canonical collaboration documents and live state; the skills remain the capability/role entrypoints and the documents remain the policy source.

| Workflow | Use when | Procedure |
| --- | --- | --- |
| Assign and unblock a session | Turning a queued item into owner work, or resolving a reported dependency | [Assign and unblock](assign-and-unblock-session.md) |
| Owner PR to green | Preparing, publishing and owning a PR through passing required CI | [Owner PR to green](owner-pr-to-green.md) |
| Serialized PR integration | Verifying and merging one green PR, then reconciling main and dashboard state | [Serialized integration](serialized-pr-integration.md) |
| Owner-isolated test database | Provisioning and closing a Django/MySQL test helper owned by one worktree | [Test database](owner-isolated-test-database.md) |
| Retire completed planning artifacts | Promoting durable content and retiring completed plans/specs/roadmaps | [Planning artifact retirement](retire-completed-planning-artifact.md) |

Do not use a playbook as live truth. Refresh the repository, owner, PR, goal, board and resource state named by its steps before acting.
