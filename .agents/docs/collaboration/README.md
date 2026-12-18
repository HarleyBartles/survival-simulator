# Collaboration documents

These documents are the canonical shared reference for parallel work in this repository. Role skills route to the relevant concern. Playbooks combine these references, skills and live repository/session state into repeatable workflows.

| Concern | Read when |
| --- | --- |
| [Session goals and ownership](session-goals-and-ownership.md) | Assigning work, starting a goal, updating a session card, handing off or closing a goal |
| [Parallel work and unblocking](parallel-work-and-unblocking.md) | Planning concurrent work, assessing a dependency, deciding whether a session can proceed or is genuinely blocked |
| [Shared records and dashboard](shared-records-and-dashboard.md) | Editing the roster, work-slice register, manager queue, design questions or interpreting the dashboard |
| [Manager, session and dashboard operating model](manager-session-dashboard-operating-model.md) | Applying the agreed manager priorities, owner-card checkpoint contract, source ownership, handoff semantics or dashboard information architecture |
| [Thread routing and communication](thread-routing-and-communication.md) | Sending a cross-session message or routing a concrete dependency handoff |
| [Owner-isolated resources and cleanup](owner-isolated-resources-and-cleanup.md) | Setting up and cleaning a session-owned environment, or coordinating a real shared-resource constraint |
| [PR testing and integration](pr-testing-and-integration.md) | Validating, publishing, monitoring, handing off or merging a pull request |

## Source ownership

The goal tool owns actual goal status. Owner cards report verified checkpoints. The shared board owns current operational assignment and custody. The Git roadmap owns durable product scope and dependencies. The PR and its checks own publication and CI state. The dashboard displays those inputs and does not replace them.

Keep detailed policy in one concern document. Skills provide role entrypoints; playbooks provide task sequences. When a rule changes, update its canonical document and the affected route, rather than copying the full rule into every skill and playbook.
