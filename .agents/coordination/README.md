# Parallel session coordination

The live board is `Z:/_agent-scratch/survival-simulator/roadmap-coordination/`. It is an operational workspace, not a second roadmap. The tracked [roadmap](../../docs/v2/roadmap.md) owns scope and dependencies; the board owns current session and resource custody. Update the board when ownership changes, not for every routine action. Keep credentials and private packet contents out of it.

The dashboard's `current-sessions.txt` roster uses `Session N | owner-card.md` entries. Keep the card filename exact and remove closed or superseded cards. Legacy filename-only entries remain readable but render with an unknown session label. The roadmap work-slice register is canonical for sub-slice assignment and goal handoff state; owner cards provide operational detail.

Every assignment uses both the session's actual Codex goal tool and its owner card. A card entry or chat acknowledgement is not a goal-tool goal. The manager sends the bounded objective; the owner calls `goals__get_goal` and `goals__create_goal` in their own thread, reports the tool result, then mirrors the real goal on their card. If creation is rejected because an unfinished goal exists, the owner reports its exact objective/status and tool error. Never mark an old goal complete or blocked just to make room. Until the tool state is cleared, continue only work already authorized by the existing goal; do not start the replacement assignment. The manager tells the user when the blocked goal needs user/system action and waits for the user to clear it.

For an unmerged local preview only, set `SURVIVAL_DASHBOARD_ROADMAP_SOURCE=checkout`; the page labels that source as a local, unmerged preview. The default remains the locally fetched `origin/main` roadmap.

## Start or join work

1. Read the current roadmap, `resources.md` and relevant files under `sessions/`. Check actual branch, PR and runtime state because a board entry may be stale.
2. Create or update your session card with purpose, owner/thread, branch and base, worktree, PR, files/interfaces, dependencies, next checkpoint and any preserved artifacts. Work in a separate worktree; never switch or clean another owner's checkout. Report overlapping files and contracts to the session manager, who sets integration order. Contact another owner directly only to resolve a concrete interface or blocking dependency.
3. Before using a shared inference endpoint, GPU, database, port or preserved run, inspect live state and the resource ledger. Record ownership when a resource needs coordination, with owner, scope and a clear release trigger. Use planned local inference when the roadmap question requires model behavior; do not skip useful local evidence solely to avoid a provider call. Follow the reviewed model/profile and run design, and do not add calls merely to demonstrate activity or confound scripted engine measurements. Do not serialize independent sessions merely because they share a resident local model: allow one in-flight inference request per session, check the exact model, model profile, effective context setting, and live callers before starting, and use ordinary planned decisions for local model loading when needed.

The user's standing authorization covers assigned tasks using configured local D1 for choice/scoring work and local Qwen for language generation. If a real planned task needs fallback, configured hosted Jev for D1 work and OpenRouter for Qwen language work are authorized when available. No separate per-call manager all-clear is needed. This authorization does not create an unplanned model task, and it does not override a task-specific explicit local-only comparison or other narrower provider constraint. A cold model may load through its ordinary planned request. Never issue synthetic warmups.

Attribute model activity separately in plans and reports: scripted choice decisions; each D1 and Jev attempt's provider/model, outcome, whether it won, elapsed time, and token usage when available; and Qwen language attempts' provider/model, outcome, winner, elapsed time, and token usage when available. Distinguish not invoked, not sent, failed, and successful calls. Scripted choice selection alone does not establish that language-generation tasks were disabled; follow the task's explicit capability scope and record any language calls independently. Do not combine these paths into one generic provider count. Preserve an uncertain owner or in-flight request until resolved.
4. Keep each PR focused on a substantive behavior, infrastructure or evidence milestone. Include the required plan, feature-map, roadmap and ADR updates with that milestone when they describe its scope or disposition; open a separate docs-only PR when it records a durable decision or unblocks dependent work. Do not merge concurrently: the merge coordinator admits one PR at a time after fresh review of its final head and required checks. After each merge, fast-forward the main checkout and have affected owners refresh/reconcile before their next integration. Work may continue in isolated branches while waiting in the queue.
5. Report intended changes to shared contracts or roadmap/feature-map rows to the session manager before editing. Refresh from the integration branch after another PR lands and reconcile, then review the final head.

## Communication

All project session-manager and cross-session Codex messages use **GPT-6 Luna with `medium` reasoning**. This is the only approved model/reasoning pair for coordination messages. Do not send `minimal` with GPT-6 Luna: the runtime rejects it as unsupported and the failed request can leave a session in `systemError`. Do not substitute another model or reasoning value for these messages. Set both fields explicitly on every message call; do not rely on inherited settings.

The message tool's `model` and `thinking` arguments configure the receiving turn. They are tool settings, not message content. Set `model: "gpt-6-luna"` and `thinking: "medium"` on every call; do not put model or reasoning headers in the visible body. The tool's `threadId` routes the message; do not add a visible `To:` line. The manager owns the roadmap queue, dependency order and main integration. Contact another owner directly only to resolve a concrete shared interface, overlapping change or blocking dependency; keep that exchange scoped to the decision needed, then report the resolution to the manager. Do not interrupt another session with FYI updates about merges or unrelated progress; the manager will notify affected owners when a base refresh or action is due.

## Reviews

Each session owner dispatches and owns a fresh read-only subagent review for its own exact JIT or source head. Do not route routine reviews through the session manager for dispatch. The owner freezes the reviewed files, records the exact commit and diff hash, and gives the reviewer the scope, base and relevant plan. Use GPT-6 Luna with `medium` reasoning for the review subagent. The reviewer reports findings against that exact snapshot and does not edit files or use runtime resources. If the head changes, the owner requests a new review. The owner resolves findings and obtains another exact-head review; the manager verifies the review evidence and decides PR queue admission. A manager-run review may add scrutiny, but does not replace the owning session's review.

```text
Purpose: <one sentence>
Current state: <branch/worktree/PR or evidence checkpoint>
Request or decision: <one clear action, question, or information>
Boundary: <scope, dependency, resource, or no-action gate>
Next checkpoint: <measurable result and when to report it>
```

When using the Codex thread message tool, pass `model: "gpt-6-luna"` and `thinking: "medium"` explicitly as tool arguments; Luna also supports `none`, `low`, `high`, `xhigh` and `max`, but coordination policy requires `medium`. The tool schema may list `minimal` generically, but Luna rejects it. Do not put these settings in the visible message body. If the tool rejects the pair, stop and report the exact error to the user; do not retry with `minimal` or silently fall back to another pair.

## Bounded session goals

Set one goal per achievable handoff, not one long-running goal for an entire roadmap stage. State its success condition and stop condition up front. Success can be a current-main JIT that passed its owner's exact review, or a validated PR with a fresh owner-owned review ready for manager queue admission. The owner reports the exact artifact, base/head, review and validation evidence; the manager owns queue admission and merge. A PR-ready goal is complete at that handoff, even while the PR awaits its merge slot. Include a blocker-handoff closeout as a valid terminal outcome: if a dependency prevents the planned deliverable, record the exact blocker, what event clears it, the last verified checkpoint, artifact and resource state, then complete that handoff goal and idle. Do not mark an unmet implementation deliverable complete; the completed objective in that case is the blocker handoff itself.

### Goal-tool adoption is required

The manager's chat assignment and the owner's card entry are supporting records. They do not create a Codex goal. In the receiving session's own thread, the owner must:

1. Call `goals__get_goal` and inspect the current objective and status.
2. If no unfinished goal exists, call `goals__create_goal` with the bounded assignment and report the successful tool result to the manager.
3. If an unfinished goal exists, do not create a parallel goal and do not change its status dishonestly. Continue or close that objective according to its real success/blocker criteria, then create the next bounded goal when the tool permits. If the old goal appears stale or incompatible with current authorization, report its exact objective/status and the tool error to the manager for disposition.
4. Mirror the created goal in the owner card with a short, dated entry and return both the tool result and card hash.

The manager verifies the goal-tool result, owner-card mirror, and live thread state. “Understood,” “will do,” a `Goal:` card heading, or an active thread status alone does not prove that the goal was set. If the thread goes idle before the assigned handoff, check the goal tool and card. If a goal is blocked, give the user/system the exact blocker and wait for clearance; the owner must not create or act on a replacement assignment until the goal is cleared and a new goal is set. If the goal is absent, ask the owner to create it before counting the assignment as active.

Session owners are not permanently assigned to one roadmap stage. The manager uses the four session slots to advance valuable, independent roadmap work in parallel, assigning a free session a bounded goal outside its usual stage when dependencies and file/resource ownership allow. Keep the PR integration queue serialized and avoid overlapping edits to shared seams. When a dependency blocks the next slice, record the exact blocker, the event that clears it, the last verified checkpoint, and resource state on the owner card. If no useful non-overlapping task remains, complete the blocker-handoff outcome described above and leave the session idle; do not poll, sleep-loop, or repeatedly ask the manager. The manager monitors the dependency and sends one resume prompt with new evidence and a new bounded goal when the dependency clears.

## Checkpoints and closeout

Record meaningful changes, stops, discovered blockers and exact resource custody on the owner card; update `resources.md` when acquiring or releasing a lease. State one measurable next checkpoint and what event ends the resource need. Avoid indefinite “preserve for future reference” claims: retain only evidence required by the active plan, and remove disposable run resources after result review/hand-off at the stated trigger. Keep links to existing evidence and exact run identities rather than copying private data. Do not infer completion from a missing process or an idle session.

At closeout, record the delivered PR and merge SHA or remaining branch/patch, tests or evidence and limitations, remaining work and dependencies, artifact locations and custody, and the final status of each shared resource. Explicitly release owned leases only after in-flight work has ended. Mark the card closed. Future sessions may use the handoff and Git history without expecting the closed owner to remain available. If another owner is active, send the relevant handoff once; a closed session need not receive routine updates.

Preserve user-owned runs and artifacts. A new session must establish its own scoped authorization and use the repository's local simulation operations runbook before modifying or cleaning data. When the board and live state disagree, reconcile them before using the shared resource.

A roadmap stage may require several handoffs, but they are separate manager-assigned bounded goals, such as refreshing a JIT, implementing its reviewed scope, or preparing an exact-head reviewed PR. The owner is responsible only for the current goal through its stated handoff; the manager owns PR queue admission and merge. A PR-ready goal closes when the reviewed PR is handed to the manager, even if it waits in the queue. After closeout, the manager assigns the next useful goal based on dependencies and available session capacity. A merged slice does not by itself close an unfinished roadmap stage.

## Design Q&A while the user is away

Ask the user in chat before putting a product-design question on the dashboard. Record its ask time and response deadline in `Z:/_agent-scratch/survival-simulator/roadmap-coordination/design-questions.md` so it survives context changes; keep waiting questions off the dashboard for ten minutes. If the user answers first, carry the decision into the owning JIT/design/roadmap/ADR and tell the owner. If there is no answer after ten minutes, move the question into the file's four-column open table; the recommendation is the working default, and the owner proceeds until the user changes direction. When the user later overrides a recommendation, update the owning artifacts and remove the open row.
