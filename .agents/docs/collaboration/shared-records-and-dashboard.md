# Shared records and dashboard

## Operational board

The default coordination root is `Z:/_agent-scratch/survival-simulator/roadmap-coordination/`. It is an operational workspace outside Git, not another product roadmap. Use `SURVIVAL_COORDINATION_ROOT` only when the task explicitly names another root. Keep credentials and private decision packets out of shared records.

- `current-sessions.txt`: current session roster and card paths.
- `work-slices.md`: current sub-slice owner, goal state, handoff, dependency and evidence.
- `manager-queue.md`: manager-owned ad hoc work, separate from worker goals.
- `design-questions.md`: open questions and reviewed recommendations.
- `resources.md`: exceptional shared-resource coordination and retained-resource custody. It is not a reservation board for routine per-worktree environments; historical entries do not reserve resources or block independent work.
- `sessions/session-N.md`: owner-maintained chronological checkpoint cards.

The tracked roadmap owns durable scope and dependencies. The manager updates `work-slices.md` from verified goal, card, branch, PR and live work. The manager queue is not inferred from worker cards. Update shared state at meaningful assignment, handoff, blocker, resource or PR transitions, not every operational micro-step.

The goal tool remains authoritative for actual goal state. Owner cards report the owner's structured current status and notes; the manager reconciles the work-slice register. The dashboard must not use the work-slice register to override current owner status. It reports owner-card freshness and keeps missing or malformed status unknown, while warning on explicit disagreement among records. The manager verifies current goal/branch/PR state live before consequential actions. See the [manager, session and dashboard operating model](manager-session-dashboard-operating-model.md) for the complete field ownership and view contract.

For a product decision, ask the user in chat before recording it. Put the concrete question, relevant context/evidence, viable options, recommendation, and the ten-minute response deadline in the `Waiting for response` table in `design-questions.md`. Keep it visible until the user answers or the deadline passes. If answered, carry the decision into the relevant JIT, roadmap, ADR or feature map, then remove the waiting row. If unanswered at the deadline, move it to the `Open questions` table with its recommendation and consequence. That recommendation is a revisable working default only; it is not user approval or implementation authorization. Reconcile the register after either outcome, and check it at the start of every manager-loop turn, including after context compaction or handoff.

## Dashboard contract

Start the React frontend with `npm --prefix frontend run dev`, open its local Vite URL and select Dashboard. The React view requests the DEBUG-only, loopback-only `GET /api/manager-dashboard/` endpoint, which returns an allowlisted snapshot of the fetched `origin/main` roadmap and current coordination records. The browser never reads shared files or parses Markdown; the endpoint does not read the resource ledger or query goal tools, threads or GitHub. It polls the snapshot every 30 seconds and exposes source freshness and warnings. Verify current source revisions and owner state before consequential decisions.

The Sessions page shows every rostered owner, including idle owners. A missing or malformed owner status means unknown, not idle. A valid idle card remains visible. Keep slice lifecycle and goal status distinct; a completed goal may have a handed-off slice while its PR awaits manager integration.

## Table schemas

`work-slices.md` has eleven cells in this order: Slice ID, Stage, Sub-slice, Slice status, Current goal, Goal status, Assigned session, Owner card, Evidence, Blocker / clears when, Verified at (UTC). Slice status is one of `todo`, `active`, `blocked`, `handed off`, or `merged`. Goal status is one of `unassigned`, `assigned`, `active`, `blocked`, `complete`, or `idle`. A reviewed draft can be `handed off` while the goal is `complete`; mark the slice `merged` only after main integration. Preserve all cells as manager reconciliation data; dashboard status is sourced from the owner card, with explicit mismatches reported as warnings.

`manager-queue.md` has seven cells in this order: ID, status, work item, why it matters, next action, clears when, verified time. Status is one of `active`, `queued`, `blocked`, or `done`. With leading and trailing delimiters, each data row has eight pipe characters. Never include a raw pipe inside a cell. Rows are ordered by next priority and hold manager-owned follow-through only, not worker implementation tasks. `active` means the manager is working on it now; use `queued` for valuable work that is not current, including a response-window wait; `blocked` names the external condition and clearing event; `done` records concise result/evidence and remains as collapsed history. `waiting` is not a valid status. At turn start and after context changes, read the queue before choosing manager work. Keep next action and clearing condition in their own columns.

Before saving an edited table, check every row against its header and schema. After a shared-record edit, load the Sessions and Stages dashboard views and confirm the intended rows render with no warning. Repair a parser warning in the same manager checkpoint. When a new repeatable parser error appears, update the relevant dashboard and coordination guidance so the cause is prevented in later edits.

When editing these Markdown tables from PowerShell, use a PowerShell here-string piped to `python -` for structured parsing/writes:

```powershell
@'
from pathlib import Path

path = Path("roadmap-coordination/manager-queue.md")
print(path.read_text(encoding="utf-8"))
'@ | python -
```

Keep the closing `'@` on its own line. `python - <<'PY'` is Bash heredoc syntax and fails when pasted into PowerShell. For a short expression, `python -c "..."` is also suitable.

## After integration

After a PR merge, fetch and fast-forward the dedicated main checkout. Reconcile shared operational assignments and any durable roadmap/feature-map/resource evidence affected by the merge. Then verify the dashboard shows the new fetched revision and the expected assignments.

Use the [assign and unblock a session playbook](../../playbooks/collaboration/assign-and-unblock-session.md) when a queue item becomes an assignment or a live blocker needs triage. For a session handoff, use [session goals and ownership](session-goals-and-ownership.md).
