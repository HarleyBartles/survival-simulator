# Parallel session coordination

The live board is `Z:/_agent-scratch/survival-simulator/roadmap-coordination/`. It is an operational workspace, not a second roadmap. The tracked [roadmap](../../docs/v2/roadmap.md) owns scope and dependencies; the board owns current session and resource custody. Update the board when ownership changes, not for every routine action. Keep credentials and private packet contents out of it.

## Start or join work

1. Read the current roadmap, `resources.md` and relevant files under `sessions/`. Check actual branch, PR and runtime state because a board entry may be stale.
2. Create or update your session card with purpose, owner/thread, branch and base, worktree, PR, files/interfaces, dependencies, next checkpoint and any preserved artifacts. Work in a separate worktree; never switch or clean another owner's checkout. Report overlapping files and contracts to the session manager, who sets integration order. Contact another owner directly only to resolve a concrete interface or blocking dependency.
3. Before using a shared inference endpoint, GPU, database, port or preserved run, inspect live state and the resource ledger. Record ownership when a resource needs coordination, with owner, scope and a clear release trigger. Use planned local inference when the roadmap question requires model behavior; do not skip useful local evidence solely to avoid a provider call. Follow the reviewed model/profile and run design, and do not add calls merely to demonstrate activity or confound scripted engine measurements. Do not serialize independent sessions merely because they share a resident local model: allow one in-flight inference request per session, check exact model/profile and live callers before starting, and use ordinary planned decisions for local model loading when needed. Never issue synthetic warmups or hosted fallback without plan authorization. Preserve an uncertain owner or in-flight request until resolved.
4. Keep each PR focused on a substantive behavior, infrastructure or evidence milestone. Include the required plan, feature-map, roadmap and ADR updates with that milestone when they describe its scope or disposition; open a separate docs-only PR when it records a durable decision or unblocks dependent work. Do not merge concurrently: the merge coordinator admits one PR at a time after fresh review of its final head and required checks. After each merge, fast-forward the main checkout and have affected owners refresh/reconcile before their next integration. Work may continue in isolated branches while waiting in the queue.
5. Report intended changes to shared contracts or roadmap/feature-map rows to the session manager before editing. Refresh from the integration branch after another PR lands and reconcile, then review the final head.

## Communication

All project session-manager and cross-session Codex messages use **GPT-6 Luna with `medium` reasoning**. This is the only approved model/reasoning pair for coordination messages. Do not send `minimal` with GPT-6 Luna: the runtime rejects it as unsupported and the failed request can leave a session in `systemError`. Do not substitute another model or reasoning value for these messages. Set both fields explicitly on every message call; do not rely on inherited settings.

The message tool's `model` and `thinking` arguments configure the receiving turn. They are tool settings, not message content. Set `model: "gpt-6-luna"` and `thinking: "medium"` on every call; do not put model or reasoning headers in the visible body. Keep routine updates addressed to the session manager. The manager owns the roadmap queue, dependency order and main integration. Contact another owner directly only to resolve a concrete shared interface, overlapping change or blocking dependency; keep that exchange scoped to the decision needed, then report the resolution to the manager. Do not interrupt another session with FYI updates about merges or unrelated progress; the manager will notify affected owners when a base refresh or action is due.

## Reviews

Each session owner dispatches and owns a fresh read-only subagent review for its own exact JIT or source head. Do not route routine reviews through the session manager for dispatch. The owner freezes the reviewed files, records the exact commit and diff hash, and gives the reviewer the scope, base and relevant plan. Use GPT-6 Luna with `medium` reasoning for the review subagent. The reviewer reports findings against that exact snapshot and does not edit files or use runtime resources. If the head changes, the owner requests a new review. The owner resolves findings and obtains another exact-head review; the manager verifies the review evidence and decides PR queue admission. A manager-run review may add scrutiny, but does not replace the owning session's review.

```text
To: <session manager or specific owner for a concrete interface/blocker>
Purpose: <one sentence>
Current state: <branch/worktree/PR or evidence checkpoint>
Request or decision: <one clear action, question, or information>
Boundary: <scope, dependency, resource, or no-action gate>
Next checkpoint: <measurable result and when to report it>
```

When using the Codex thread message tool, pass `model: "gpt-6-luna"` and `thinking: "medium"` explicitly as tool arguments; Luna also supports `none`, `low`, `high`, `xhigh` and `max`, but coordination policy requires `medium`. The tool schema may list `minimal` generically, but Luna rejects it. Do not put these settings in the visible message body. If the tool rejects the pair, stop and report the exact error to the user; do not retry with `minimal` or silently fall back to another pair.

## Bounded session goals

Set one goal per achievable handoff, not one long-running goal for an entire roadmap stage. State its success condition and stop condition up front. Success can be a current-main JIT that passed its owner's exact review, or a validated PR with a fresh owner-owned review ready for manager queue admission. The owner reports the exact artifact, base/head, review and validation evidence; the manager owns queue admission and merge. A PR-ready goal is complete at that handoff, even while the PR awaits its merge slot. Include a blocker-handoff closeout as a valid terminal outcome: if a dependency prevents the planned deliverable, record the exact blocker, what event clears it, the last verified checkpoint, artifact and resource state, then complete that handoff goal and idle. Do not mark an unmet implementation deliverable complete; the completed objective in that case is the blocker handoff itself.

Session owners are not permanently assigned to one roadmap stage. The manager uses the four session slots to advance valuable, independent roadmap work in parallel, assigning a free session a bounded goal outside its usual stage when dependencies and file/resource ownership allow. Keep the PR integration queue serialized and avoid overlapping edits to shared seams. When a dependency blocks the next slice, record the exact blocker, the event that clears it, the last verified checkpoint, and resource state on the owner card. If no useful non-overlapping task remains, complete the blocker-handoff outcome described above and leave the session idle; do not poll, sleep-loop, or repeatedly ask the manager. The manager monitors the dependency and sends one resume prompt with new evidence and a new bounded goal when the dependency clears.

## Checkpoints and closeout

Record meaningful changes, stops, discovered blockers and exact resource custody on the owner card; update `resources.md` when acquiring or releasing a lease. State one measurable next checkpoint and what event ends the resource need. Avoid indefinite “preserve for future reference” claims: retain only evidence required by the active plan, and remove disposable run resources after result review/hand-off at the stated trigger. Keep links to existing evidence and exact run identities rather than copying private data. Do not infer completion from a missing process or an idle session.

At closeout, record the delivered PR and merge SHA or remaining branch/patch, tests or evidence and limitations, remaining work and dependencies, artifact locations and custody, and the final status of each shared resource. Explicitly release owned leases only after in-flight work has ended. Mark the card closed. Future sessions may use the handoff and Git history without expecting the closed owner to remain available. If another owner is active, send the relevant handoff once; a closed session need not receive routine updates.

Preserve user-owned runs and artifacts. A new session must establish its own scoped authorization and use the repository's local simulation operations runbook before modifying or cleaning data. When the board and live state disagree, reconcile them before using the shared resource.

A roadmap stage may require several handoffs, but they are separate manager-assigned bounded goals, such as refreshing a JIT, implementing its reviewed scope, or preparing an exact-head reviewed PR. The owner is responsible only for the current goal through its stated handoff; the manager owns PR queue admission and merge. A PR-ready goal closes when the reviewed PR is handed to the manager, even if it waits in the queue. After closeout, the manager assigns the next useful goal based on dependencies and available session capacity. A merged slice does not by itself close an unfinished roadmap stage.

## Design Q&A while the user is away

Ask the user in chat before putting a product-design question on the dashboard. Record its ask time and response deadline in `Z:/_agent-scratch/survival-simulator/roadmap-coordination/design-questions.md` so it survives context changes; keep waiting questions off the dashboard for ten minutes. If the user answers first, carry the decision into the owning JIT/design/roadmap/ADR and tell the owner. If there is no answer after ten minutes, move the question into the file's four-column open table; the recommendation is the working default, and the owner proceeds until the user changes direction. When the user later overrides a recommendation, update the owning artifacts and remove the open row.
