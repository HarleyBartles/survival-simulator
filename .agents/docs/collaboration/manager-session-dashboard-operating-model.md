# Manager, session and dashboard operating model

## Purpose and priorities

The Session Manager keeps work moving across independent owners while preserving a reliable view of what is happening. The manager applies judgment to urgency and balances these priorities:

1. Keep sessions productively assigned to useful, authorized work.
2. Move completed work through integration.
3. Resolve decisions that block product or implementation work.
4. Keep the manager queue and dashboard current enough to guide the next action.

These priorities are not a fixed automatic ranking. The manager considers urgency, dependencies, user impact, available capacity and the clearing event for each item. Queue order communicates the current next priority, not a promise that the first row is always acted on before urgent events.

Assign cohesive end-to-end slices with a concrete deliverable, acceptance evidence, scope boundary, dependencies, stop conditions and next checkpoint. A file overlap usually determines merge order; it does not by itself block independent work. Each owner maintains and completes its own goal, review, fixes, pull request and hosted checks. A fresh-context independent subagent review belongs inside the owner's goal; a second session is not assigned only to review or fix another owner's change.

## Sources of truth and custody

| Information | Owner and canonical source | Dashboard use |
| --- | --- | --- |
| Actual goal status | Goal tool in the owning session | Never infer a goal-tool result from a card, thread, branch or PR. The card and work-slice register mirror the owner's reported checkpoint and manager reconciliation. |
| Current session status and notes | Owner-maintained `sessions/session-N.md` card | Parse only the card's explicit structured current-status block. Show missing or malformed status as unknown. Show its owner-reported verification time and freshness. |
| Roadmap scope, stage purpose, sequencing and durable dependencies | Tracked version-two roadmap on fetched `origin/main` | Stages are ordered by the roadmap. Do not infer scope or status from a branch, PR, card prose or file name. |
| Work-slice assignment, lifecycle, dependency and evidence | Manager-maintained `work-slices.md` | Preserve it as the reconciliation register. It may be compared with owner cards to flag a known mismatch, but it does not override owner-reported current status or fabricate a live state. |
| Manager-owned PR, integration and follow-through | `manager-queue.md` | Display current PR and manager follow-through from queue rows. Do not derive PR state from cards or GitHub in the dashboard. |
| Open decisions | `design-questions.md` | Show explicit questions and recommendation; do not treat an unanswered recommendation as approval. |
| Hosted PR, review and check state | GitHub PR and check state, verified live by the responsible owner/manager | The manager queue is the dashboard's PR display source. Consequential integration actions require a fresh live check of GitHub state. |

The dashboard is a read-only view of these records, not an authority for assignment, goal state, integration, resource custody or product decisions. It must display source provenance and freshness, preserve unknown when data is missing or malformed, and flag conflicts only where two available sources explicitly disagree. It must not choose a winner by guessing.

## Owner card checkpoint contract

The owner updates the card at meaningful changes: goal creation or transition, start or completion of a slice, next action change, blocker or clearing event, branch/worktree/PR change, review/check handoff, or idle transition. Do not write a heartbeat after every tool call.

Each current checkpoint uses exactly one `## Current checkpoint (dashboard)` section with these required single-line fields:

- `Session status`: `working`, `blocked`, `idle`, or `unknown`;
- `Goal status`: verified goal-tool state `active`, `blocked`, `paused`, `complete`, or `none`, or `unknown` if not verified;
- `Goal`: concise current goal or `none`;
- `Stage`: explicit roadmap stage ID, `cross-stage`, or `none`;
- `Slice`: explicit work-slice ID or `none`;
- `Current work` and `Next action`;
- `Branch` and `Worktree` identity (use a short worktree identity, not an absolute local path);
- `PR`: explicit URL/number with exact base/head when applicable, or `none`;
- `Blocker` and `Clears when`, or `none`;
- `Verified at (UTC)`: ISO-8601 UTC timestamp;
- `Notes`: concise owner notes and evidence references.

Keep prior checkpoints as chronological history. The active status block has one schema and one timestamp; missing, duplicated or malformed required fields make the status unknown and produce a safe warning. Do not parse arbitrary historical prose to fill a missing field. `Session status: idle` is distinct from `Goal status: complete` or `none`; an owner with no current goal remains rostered and explicitly reports idle. An unknown/missing status is never treated as idle.

The manager asks an owner to repair a stale or malformed card. The manager verifies live goal, branch/worktree and PR state before consequential assignment, pause, completion or integration decisions. Card freshness is the owner-reported UTC verification timestamp; filesystem modification time may be shown as source metadata but is not proof that status was verified. The manager assesses whether a card needs refresh from its timestamp and current operational context; this model does not invent an automatic expiry threshold.

## Assignment, handoff and queue lifecycle

- The manager reconciles `work-slices.md` against the goal tool, owner card, branch/worktree and live PR as applicable.
- A reviewed PR awaiting integration means the owner goal is complete and the session is idle. Keep the work-slice lifecycle at `handed off` until the manager verifies integration; use the manager queue for the PR and integration next action.
- Mark the work-slice `merged` only after main integration is verified. Keep the verified evidence SHA and UTC time in its existing fields.
- Queue rows contain manager-owned follow-through only, including review, user decisions, integration and dashboard maintenance. They do not replace worker assignments or worker next actions.
- Reorder the queue when urgency, dependencies or new user input changes the manager's next action. Preserve the queue's existing seven-column schema and allowed statuses.
- After a merge, reconcile main, work-slice lifecycle, queue, owner card and dashboard revision. Do not mark merged based only on a ready PR, green checks or owner-card statement.

## Dashboard information architecture

### Stages

Stages is a roadmap-order overview. Each stage shows its explicit purpose and stage-level status from the fetched roadmap. The current-sequence table includes a dedicated concise `Purpose` cell, separate from detailed scope/dependencies; upcoming summaries use that purpose verbatim and do not invent or paraphrase priority. Current active work is sourced from structured owner cards. Manager-queue items, including PR/review/integration follow-through, are displayed from that source and are not represented as live GitHub status. Completed stages are collapsed by default with their scope and completed disposition still available on expansion. Detailed owner state, notes and next action remain on Sessions.

The work-slice register remains available as manager reconciliation data and supports warnings when it conflicts with an owner card. Stage progress must not be computed from a work-slice goal-status cell as a substitute for the current owner card. If the roadmap's explicit purpose or status is absent or malformed, display unknown and a warning rather than infer it from sub-slices.

### Sessions

Sessions is the detail view for every rostered owner, including idle owners. It shows the structured owner-reported goal status, current work, next action, blocker/clearing event, owner notes and verification time. It shows branch/worktree/PR references when present as owner-reported information, clearly separated from live GitHub verification. Missing or invalid card data is shown as unknown with a warning, not as idle or complete.

The view also shows manager-queue work, open design questions, and a collapsed work-slice reconciliation register from their respective sources. The register keeps its stage/sub-slice, lifecycle, manager-reconciled goal/owner, evidence, blocker/clearing, and verification fields accessible without making those fields the live owner-status source. A PR in the manager queue may coexist with an idle owner; it does not imply that the owner is still working. Known disagreement among the roster, card, work-slice register or queue is surfaced with the conflicting source labels and does not silently resolve status.

### Freshness, warnings and privacy

The snapshot includes generation time, fetched roadmap revision and per-source freshness. Owner status freshness comes from the structured UTC checkpoint, not card-file modification time. Missing source, invalid schema, unrostered assignment, duplicate assignment, or explicit mismatch gets a safe warning. Do not hide the row or substitute a plausible value. Display the timestamp and elapsed freshness without classifying a readable timestamp as stale; the manager uses current context and urgency to decide when to ask the owner to refresh it. There is no automatic status expiry or fixed staleness threshold.

Keep the endpoint read-only, DEBUG-only, loopback-only and allowlisted. The browser consumes structured JSON and does not parse Markdown or read shared files. Do not serialize raw card bodies, resource records, secrets, credentials or unapproved local filesystem paths. PR and branch URLs are displayed only as explicit card/queue fields; the manager verifies live state before consequential use.

## Decisions intentionally not automated

The dashboard does not assign work, prioritize the queue, set goal state, decide whether an owner is blocked, infer goal-tool state, mark a PR integrated, or apply an automatic stale-card expiry. These actions require manager judgment and, where applicable, live source verification.
