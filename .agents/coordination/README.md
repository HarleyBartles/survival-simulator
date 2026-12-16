# Parallel session coordination

The live board is `Z:/_agent-scratch/survival-simulator/roadmap-coordination/`. It is an operational workspace, not a second roadmap. Tracked scope and dependencies live in the [agent-owned v2 roadmap](../roadmaps/version-two/roadmap.md); current assignment state, manager follow-through, and resource custody live in the shared board. Keep credentials and private packet contents out of shared records.

## Shared records

- `current-sessions.txt` pairs a title with its owner card as `Session N | session-N.md`. The title and card belong to the session, not a stage.
- `sessions/session-N.md` is maintained by that session owner. It records the actual goal, branch/PR, checkpoints, evidence, dependencies, and owned resources. A card is not proof that a goal is active.
- `work-slices.md` is the manager-maintained dashboard register for worker assignments and handoffs. Its columns are Slice ID, Stage, Sub-slice, Slice status, Current goal, Goal status, Assigned session, Owner card, Evidence, Blocker / clears when, and Verified at (UTC). Slice status is `todo`, `active`, `blocked`, `handed off`, or `merged`; goal status is `unassigned`, `assigned`, `active`, `blocked`, `complete`, or `idle`. These are separate lifecycles.
- `manager-queue.md` contains manager-owned ad hoc follow-through, separate from worker goals. Its seven columns are ID, Status, Work item, Why it matters, Next action, Clears when, and Verified at (UTC). Status is `active`, `queued`, `blocked`, or `done`.
- `resources.md` records exact disposable-resource ownership, identity, lease, and cleanup receipt. Never copy an identity from another checkout or lease.
- `design-questions.md` records user-facing design questions and resolved decisions. The manager decides what is open and dashboard-visible.

The dashboard parses the two registers as pipe-delimited Markdown. Do not put a raw `|` inside a cell. A work-slice data row has 12 pipe characters (11 cells); a manager-queue data row has 8 pipe characters (7 cells). Count the row against its header before saving. After changing either register, inspect both Sessions and Stages views and repair any parser warning during the same checkpoint. The dashboard refresh does not fetch GitHub, query goal tools, or verify a PR.

## Role procedures

The [manager-loop skill](../skills/manager-loop/SKILL.md) is the procedure source for assignments, dependency triage, thread routing, queue grooming, dashboard reconciliation, reviews, CI, and serialized integration. The [worker-session-goal skill](../skills/worker-session-goal/SKILL.md) governs owner goals, implementation, validation, review, hosted CI, and handoff. The [collaboration-goal-loop skill](../skills/collaboration-goal-loop/SKILL.md) defines shared rules and routes to each role. Follow those skills rather than copying their procedures here.

Before any peer message, the sender must resolve the intended session title from the live roster, look up that exact title in a fresh thread list, read metadata with the returned ID, and send only when ID, title, and owner match. The exact same ID is used for read and send, and the send result must return it unchanged. Ordinary progress goes to the manager. Message a peer only for an authorized, concrete dependency handoff.

A routing check has two traces:

- Positive: a fresh list maps Session 2 / owner B to `thread-B`; metadata read and send both receive `thread-B`, metadata confirms Session 2, and send returns `thread-B`.
- Negative: a stale `thread-A` for Session 2 returns metadata for Session 1; abort before send and assert `send_calls == 0`. Never test the negative case by sending a live message.

## Shell note

In PowerShell, pass inline Python through a single-quoted here-string piped to `python -`; keep the closing `'@` on its own line. `python - <<'PY'` is Bash syntax and fails in PowerShell.
