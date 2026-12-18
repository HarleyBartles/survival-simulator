# Shared records and dashboard

## Operational board

The default coordination root is `Z:/_agent-scratch/survival-simulator/roadmap-coordination/`. It is an operational workspace outside Git, not another product roadmap. Use `SURVIVAL_COORDINATION_ROOT` only when the task explicitly names another root. Keep credentials and private decision packets out of shared records.

- `current-sessions.txt`: current session roster and card paths.
- `work-slices.md`: manager-maintained slice lifecycle, dependencies and evidence; current owner/goal status belongs to session cards.
- `manager-queue.md`: manager-owned ad hoc work, separate from worker goals.
- `design-questions.md`: open questions and reviewed recommendations.
- `resources.md`: exceptional shared-resource coordination and retained-resource custody. It is not a reservation board for routine per-worktree environments; historical entries do not reserve resources or block independent work.
- `sessions/session-N.md`: owner-maintained chronological checkpoint cards.

The tracked roadmap owns durable scope and dependencies. The manager updates `work-slices.md` when slice lifecycle, persistent dependencies or evidence change, not for every owner goal/status transition. Owners update their own current status on cards. The manager queue is not inferred from worker cards; update each source at meaningful changes to its owned fields, not every operational micro-step.

The goal tool remains authoritative for actual goal state. Owner cards report the owner's structured current status and notes; the manager maintains work-slice lifecycle/dependency/evidence and manager queue follow-through. Routine goal/status updates do not require duplicated work-slice edits. The dashboard must not use work-slice rows to override current owner status. It reports owner-card freshness and keeps missing/malformed status unknown, while warning on explicit disagreement. The manager verifies current goal/branch/PR state live before consequential actions. See the [manager, session and dashboard operating model](manager-session-dashboard-operating-model.md) for field ownership, migration and the view contract.

For a product decision, ask the user in chat before recording it. Put the concrete question, relevant context/evidence, viable options, recommendation, and the ten-minute response deadline in the `Waiting for response` table in `design-questions.md`. Keep it visible until the user answers or the deadline passes. If answered, carry the decision into the relevant JIT, roadmap, ADR or feature map, then remove the waiting row. If unanswered at the deadline, move it to the `Open questions` table with its recommendation and consequence. That recommendation is a revisable working default only; it is not user approval or implementation authorization. Reconcile the register after either outcome, and check it at the start of every manager-loop turn, including after context compaction or handoff.

## Dashboard contract

Start the React frontend with `npm --prefix frontend run dev`, open its local Vite URL and select Dashboard. The React view requests the DEBUG-only, loopback-only `GET /api/manager-dashboard/` endpoint, which returns an allowlisted snapshot of the fetched `origin/main` roadmap and current coordination records. The browser never reads shared files or parses Markdown; the endpoint does not read the resource ledger or query goal tools, threads or GitHub. It polls the snapshot every 30 seconds and exposes source freshness and warnings. Verify current source revisions and owner state before consequential decisions.

The Sessions page shows every rostered owner, including idle owners. A missing or malformed owner status means unknown, not idle. A legacy card without the structured block shows `unknown` with neutral `Legacy card - status not reported` text and no warning/failure. At rollout the manager contacts currently active legacy-card owners once, tracks those requests in one manager-queue item, and closes it when each owner updates their own card or is verified no longer active/rostered. Remaining rostered legacy cards stay unknown without recurring warnings. A malformed present block does warn. A valid idle card remains visible. Keep slice lifecycle and goal status distinct; a completed goal may have a handed-off slice while its PR awaits manager integration.

## Table schemas

The current `work-slices.md` schema has seven cells: Slice ID, Stage, Sub-slice, Slice status, Dependency / clears when, Evidence, Verified at (UTC). Slice status is one of `todo`, `active`, `blocked`, `handed off`, or `merged`; `blocked` means a slice-level dependency prevents the slice, not that an owner's temporary task is blocked. A reviewed PR can remain `handed off` after the owner's goal is complete/idle; mark it `merged` only after verified main integration. During rollout the dashboard also reads the legacy eleven-cell form, but duplicated goal/current-status/owner fields are historical snapshot data only. Preserve old rows in a read-only legacy section; do not ask the manager to refresh them on every owner status transition.

`manager-queue.md` keeps its seven existing cells and adds an optional eighth `Roadmap / PR association` cell. Use `stage=<stage-id|cross-stage|none>; pr=<positive-number[,positive-number...]|none>`, for example `stage=6; pr=318`, `stage=cross-stage; pr=318`, `stage=6; pr=none`, or `stage=none; pr=318`; stage IDs are the numeric prefix of a roadmap Stage cell (for example, `6` from `6. Staff capacity`) and must exist there, and listed PR numbers share the association. If a queue item spans stages, use `cross-stage`. If the same PR has conflicting explicit stage associations in current queue rows, flag each affected row and place them in unassigned work until the manager reconciles the metadata. The `|` character is not part of a cell value. Readers accept the legacy six-cell and existing seven-cell forms; missing metadata means unassociated. Invalid explicit metadata is visible under unassigned manager work with a warning and is never guessed. Status remains one of `active`, `queued`, `blocked`, or `done`. Rows are ordered by the manager's next priority and hold manager-owned follow-through only, not worker implementation tasks. `active` means the manager is working on it now; use `queued` for valuable work that is not current, including a response-window wait; `blocked` names the external condition and clearing event; `done` records concise result/evidence and remains as collapsed history. `waiting` is not valid. Keep next action and clearing condition in their own columns.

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
