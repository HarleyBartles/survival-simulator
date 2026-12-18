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
| Actual goal status | Goal tool in the owning session | Never infer a goal-tool result from a card, thread, branch or PR. The owner reports the verified result on their card. |
| Current session status and notes | Owner-maintained `sessions/session-N.md` card | Parse only the card's explicit structured current-status block. Show missing or malformed status as unknown. Show its owner-reported verification time and freshness. |
| Roadmap scope, stage purpose, sequencing and durable dependencies | Tracked version-two roadmap on fetched `origin/main` | Stages are ordered by the roadmap. Do not infer scope or status from a branch, PR, card prose or file name. |
| Work-slice identity, roadmap association, lifecycle, dependency and evidence | Manager-maintained `work-slices.md` | Preserve it as the slice lifecycle/dependency register. Update it on slice lifecycle, dependency or evidence changes, not every owner goal/status change. It may be compared with owner cards to flag an explicit identity/association mismatch, but never overrides owner-reported status. |
| Manager-owned PR, integration and follow-through | Manager-maintained `manager-queue.md` | Display queue items and their explicit roadmap/PR association metadata. Old rows without metadata remain visible as unassociated. Do not derive PR state from cards or GitHub in the dashboard. |
| Open decisions | `design-questions.md` | Show explicit questions and recommendation; do not treat an unanswered recommendation as approval. |
| Hosted PR, review and check state | GitHub PR and check state, verified live by the responsible owner/manager | Queue references and next action are displayed as manager-reported information, not live GitHub state. Consequential integration actions require a fresh live check. |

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
- `PR`: `none` or `#<number>` with exact `base=<40-hex SHA>` and `head=<40-hex SHA>` when applicable; the dashboard may construct only the repository's canonical PR URL from the validated number;
- `Blocker` and `Clears when`, or `none`;
- `Verified at (UTC)`: ISO-8601 UTC timestamp;
- `Notes`: concise owner notes and evidence references.

Keep prior checkpoints as chronological history. The active status block has one schema and one timestamp; malformed or duplicated required fields make status unknown and produce a safe warning. A rostered card without the block is a legacy-format card: show status as unknown with a neutral `Legacy card - status not reported` label, not a parser warning or failure. At rollout, the manager checks the live roster/goal state once, asks each currently active owner to add the block in their own card by their next meaningful checkpoint, and tracks only those one-time requests in a manager-queue rollout item. The manager closes that item when each contacted owner has added a valid block or live verification shows they are no longer active/rostered. Do not edit another owner's card. Legacy cards that remain rostered later still show unknown with the neutral label; they do not keep a warning or an open migration failure. Do not parse arbitrary historical prose to fill missing fields. `Session status: idle` is distinct from `Goal status: complete` or `none`; an owner with no current goal remains rostered and explicitly reports idle. An unknown/missing status is never treated as idle.

The manager asks an owner to repair a stale or malformed card. The manager verifies live goal, branch/worktree and PR state before consequential assignment, pause, completion or integration decisions. Card freshness is the owner-reported UTC verification timestamp; filesystem modification time may be shown as source metadata but is not proof that status was verified. The manager assesses whether a card needs refresh from its timestamp and current operational context; this model does not invent an automatic expiry threshold.

## Assignment, handoff and queue lifecycle

- The manager updates `work-slices.md` when slice lifecycle, dependency or evidence changes. `blocked` describes a slice-level dependency that prevents the slice; an owner's temporary blocker belongs on their card. Owners update their own goal status, current work and checkpoint on their cards; these routine owner status changes do not require a duplicate work-slice edit.
- A reviewed PR awaiting integration means the owner goal is complete and the session is idle. Keep the work-slice lifecycle at `handed off` until the manager verifies integration; use the manager queue for the PR and integration next action.
- Mark the work-slice `merged` only after main integration is verified. Keep the verified evidence SHA and UTC time in its existing fields.
- Queue rows contain manager-owned follow-through only, including review, user decisions, integration and dashboard maintenance. They do not replace worker assignments or worker next actions. The existing seven-cell schema gains an optional eighth `Roadmap / PR association` cell with the grammar `stage=<stage-id|cross-stage|none>; pr=<positive-number[,positive-number...]|none>`; examples are `stage=6; pr=318`, `stage=cross-stage; pr=318`, `stage=6; pr=none`, and `stage=none; pr=318`. Stage IDs are the numeric prefix of a roadmap Stage cell (for example, `6` from `6. Staff capacity`) and must exist there. All listed PR numbers share the declared stage association; if a queue item spans stages, use `cross-stage`. If the same PR has conflicting explicit stage associations in current queue rows, flag each affected row and place those rows in unassigned work until the manager reconciles the metadata. `stage=none` and omitted metadata both mean unassociated, with the explicit value useful for new rows. Readers continue to accept legacy six-cell and existing seven-cell forms. Rows without valid metadata remain visible in `Unassigned manager work`; malformed nonempty metadata also gets a source-labeled warning and is never guessed.
- Reorder the queue when urgency, dependencies or new user input changes the manager's next action. Preserve the existing fields/status values and accept six-, seven- and eight-cell forms during rollout.
- After a merge, reconcile main, work-slice lifecycle, queue, owner card and dashboard revision. Do not mark merged based only on a ready PR, green checks or owner-card statement.

## Dashboard information architecture

### Stages

Stages is a roadmap-order overview. Each stage shows explicit purpose and stage-level status, plus a separately maintained concise `Next outcome` field. Purpose states what the stage covers; Next outcome states its next declared result. The roadmap owner maintains this field for every stage row when sequencing or the declared next result changes; every value is either a concise explicit outcome or literal `none`. `none` means no upcoming outcome is recorded and displays as “No upcoming outcome recorded”; never infer one from scope/status. Current active work is sourced from structured owner cards. Manager-queue items are associated with a stage only by valid explicit metadata. Older or new unassociated rows stay visible in “Unassigned manager work”, never silently dropped or assigned. Queue PR references are manager-reported and are not represented as live GitHub state. Completed stages are collapsed by default with scope/disposition available on expansion. Detailed owner state, notes and next action remain on Sessions.

The work-slice register remains available as slice lifecycle/dependency data and supports warnings for explicit slice ID or stage association conflicts with a card. Stage progress is sourced from cards, not register statuses. If explicit roadmap purpose, next outcome or status is missing/malformed, show unknown and a warning rather than infer it.

### Sessions

Sessions is the detail view for every rostered owner, including idle owners. It shows the structured owner-reported goal status, current work, next action, blocker/clearing event, owner notes and verification time. It shows branch/worktree/PR references when present as owner-reported information, clearly separated from live GitHub verification. Missing or invalid current status is unknown, never idle or complete. A legacy card without the new block gets an informational legacy label without a recurring parser warning; a malformed present block gets a warning.

The view also shows manager-queue work, open design questions, and a collapsed seven-field work-slice lifecycle/dependency register: Slice ID, Stage, Sub-slice, Slice status, Dependency / clears when, Evidence, and Verified at (UTC). Preserve existing eleven-field rows in a read-only legacy history section during migration; their duplicated Current goal, Goal status, Assigned session and Owner card values are not current status. Map live owner blockers into the card or manager queue, and retain ambiguous legacy blocker text in history until reconciled. The dashboard does not serialize the archived legacy table. A PR in the manager queue may coexist with an idle owner; it does not imply the owner is working. Explicit card/register or card/queue conflicts are labeled by source and never silently resolved.

### Freshness, warnings and privacy

The snapshot includes generation time, fetched roadmap revision and per-source freshness. Owner status freshness comes from the structured UTC checkpoint, not card-file modification time. Missing source, invalid schema, unrostered assignment, duplicate assignment, or explicit mismatch gets a safe warning. Do not hide the row or substitute a plausible value. Display the timestamp and elapsed freshness without classifying a readable timestamp as stale; the manager uses current context and urgency to decide when to ask the owner to refresh it. There is no automatic status expiry or fixed staleness threshold.

Keep the endpoint read-only, DEBUG-only, loopback-only and allowlisted. The browser consumes structured JSON and does not parse Markdown or read shared files. Do not serialize raw card bodies, resource records, secrets, credentials or unapproved local filesystem paths. PR and branch URLs are displayed only as explicit card/queue fields; the manager verifies live state before consequential use.

## Decisions intentionally not automated

The dashboard does not assign work, prioritize the queue, set goal state, decide whether an owner is blocked, infer goal-tool state, mark a PR integrated, or apply an automatic stale-card expiry. These actions require manager judgment and, where applicable, live source verification.
