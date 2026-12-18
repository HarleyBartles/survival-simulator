# Collaboration records and routing

This directory documents where live collaboration state is stored. It is an index, not a second policy manual. Read the concern document or playbook for the task at hand.

## Live shared records

The operational board is `Z:/_agent-scratch/survival-simulator/roadmap-coordination/`. It is shared state outside Git, not the product roadmap. Durable scope and dependencies live in the [agent-owned v2 roadmap](../roadmaps/version-two/roadmap.md). It contains:

- `current-sessions.txt`: roster and current owner-card paths.
- `work-slices.md`: manager-maintained slice lifecycle, dependencies and evidence; owner cards carry current session/goal status.
- `manager-queue.md`: ad hoc work owned by the session manager.
- `design-questions.md`: open product decisions and reviewed working defaults.
- `resources.md`: exceptional shared-resource coordination and retained-resource custody. Routine per-worktree environments are owner-managed and are not scheduled in this ledger.
- `sessions/session-N.md`: chronological owner checkpoint cards.

Use `SURVIVAL_COORDINATION_ROOT` only when the dashboard or procedure explicitly points to another coordination root. Keep credentials and private decision packets out of shared records.

## Read the collaboration documents

The [collaboration documents](../docs/collaboration/README.md) identify the canonical policy for goals, dependencies, shared records, thread routing, resources and PR integration. The [manager/session/dashboard operating model](../docs/collaboration/manager-session-dashboard-operating-model.md) defines the distinct ownership of owner cards, the manager's work-slice reconciliation register and queue, and dashboard presentation. The [playbooks](../playbooks/collaboration/README.md) provide repeatable end-to-end procedures that combine those documents with the relevant role skills and live state.

## Dashboard

Start the React frontend with `npm --prefix frontend run dev`, open its local Vite URL and choose Dashboard. The React view gets an allowlisted JSON snapshot from the DEBUG-only, loopback-only `GET /api/manager-dashboard/` endpoint. It reads fetched `origin/main` and the shared coordination records, including source freshness and warnings, and never reads `resources.md`. It refreshes the snapshot every 30 seconds without navigating or mutating simulation state. Follow the [shared records and dashboard guide](../docs/collaboration/shared-records-and-dashboard.md) before interpreting or editing dashboard data.
