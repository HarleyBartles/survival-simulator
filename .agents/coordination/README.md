# Collaboration records and routing

This directory documents where live collaboration state is stored. It is an index, not a second policy manual. Read the concern document or playbook for the task at hand.

## Live shared records

The operational board is `Z:/_agent-scratch/survival-simulator/roadmap-coordination/`. It is shared state outside Git, not the product roadmap. Durable scope and dependencies live in the [agent-owned v2 roadmap](../roadmaps/version-two/roadmap.md). It contains:

- `current-sessions.txt`: roster and current owner-card paths.
- `work-slices.md`: manager-reconciled session assignments, goal states and handoffs.
- `manager-queue.md`: ad hoc work owned by the session manager.
- `design-questions.md`: open product decisions and reviewed working defaults.
- `resources.md`: resource leases, ownership and cleanup evidence.
- `sessions/session-N.md`: chronological owner checkpoint cards.

Use `SURVIVAL_COORDINATION_ROOT` only when the dashboard or procedure explicitly points to another coordination root. Keep credentials and private decision packets out of shared records.

## Read the collaboration documents

The [collaboration documents](../docs/collaboration/README.md) identify the canonical policy for goals, dependencies, shared records, thread routing, resources and PR integration. The [playbooks](../playbooks/collaboration/README.md) provide repeatable end-to-end procedures that combine those documents with the relevant role skills and live state.

## Dashboard

From the repository root, run `python tools/roadmap_dashboard.py --serve --port 8876` and open `http://127.0.0.1:8876`. The dashboard renders the locally fetched roadmap plus the live shared records above. It does not query goal tools, GitHub or `origin/main` on each page refresh. Follow the [shared records and dashboard guide](../docs/collaboration/shared-records-and-dashboard.md) before interpreting or editing dashboard data.
