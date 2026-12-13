# Parallel session coordination

The live board is `Z:/_agent-scratch/survival-simulator/roadmap-coordination/`. It is an operational workspace, not a second roadmap. The tracked [roadmap](../../docs/v2/roadmap.md) owns scope and dependencies; the board owns current session and resource custody. Update the board when ownership changes, not for every routine action. Keep credentials and private packet contents out of it.

## Start or join work

1. Read the current roadmap, `resources.md` and relevant files under `sessions/`. Check actual branch, PR and runtime state because a board entry may be stale.
2. Create or update your session card with purpose, owner/thread, branch and base, worktree, PR, files/interfaces, dependencies, next checkpoint and any preserved artifacts. Work in a separate worktree; never switch or clean another owner's checkout. Coordinate overlapping files and contracts directly, then agree who integrates first.
3. Before using a shared inference endpoint, GPU, database, port or preserved run, inspect live state and the resource ledger. Record ownership when a resource needs coordination, with owner, scope and a clear release trigger. Do not serialize independent sessions merely because they share a resident local model: allow one in-flight inference request per session, check exact model/profile and live callers before starting, and use ordinary planned decisions for local model loading when needed. Never issue synthetic warmups or hosted fallback without plan authorization. Preserve an uncertain owner or in-flight request until resolved.
4. Keep each PR focused on a substantive behavior, infrastructure or evidence milestone. Include the required plan, feature-map, roadmap and ADR updates with that milestone when they describe its scope or disposition; open a separate docs-only PR when it records a durable decision or unblocks dependent work. Do not merge concurrently: the merge coordinator admits one PR at a time after fresh review of its final head and required checks. After each merge, fast-forward the main checkout and have affected owners refresh/reconcile before their next integration. Work may continue in isolated branches while waiting in the queue.
5. Coordinate changes to shared contracts or roadmap/feature-map rows before editing. Refresh from the integration branch after another PR lands and reconcile, then review the final head.

## Communication

Send routine progress, blockers, PR readiness, merge requests and resource closeout to the session manager, not to every other active session. The manager owns the roadmap queue, dependency order and main integration. Contact another owner directly only to resolve a concrete shared interface, overlapping change or blocking dependency; keep that exchange scoped to the decision needed, then report the resolution to the manager. Do not interrupt another session with FYI updates about merges or unrelated progress; the manager will notify affected owners when a base refresh or action is due.

## Checkpoints and closeout

Record meaningful changes, stops, discovered blockers and exact resource custody on the owner card; update `resources.md` when acquiring or releasing a lease. State one measurable next checkpoint and what event ends the resource need. Avoid indefinite “preserve for future reference” claims: retain only evidence required by the active plan, and remove disposable run resources after result review/hand-off at the stated trigger. Keep links to existing evidence and exact run identities rather than copying private data. Do not infer completion from a missing process or an idle session.

At closeout, record the delivered PR and merge SHA or remaining branch/patch, tests or evidence and limitations, remaining work and dependencies, artifact locations and custody, and the final status of each shared resource. Explicitly release owned leases only after in-flight work has ended. Mark the card closed. Future sessions may use the handoff and Git history without expecting the closed owner to remain available. If another owner is active, send the relevant handoff once; a closed session need not receive routine updates.

Preserve user-owned runs and artifacts. A new session must establish its own scoped authorization and use the repository's local simulation operations runbook before modifying or cleaning data. When the board and live state disagree, reconcile them before using the shared resource.
