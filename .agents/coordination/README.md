# Parallel session coordination

The live board is `Z:/_agent-scratch/survival-simulator/roadmap-coordination/`. It is an operational workspace, not a second roadmap. The tracked [roadmap](../../docs/v2/roadmap.md) owns scope and dependencies; the board owns current session and resource custody. Update the board when ownership changes, not for every routine action. Keep credentials and private packet contents out of it.

## Start or join work

1. Read the current roadmap, `resources.md` and relevant files under `sessions/`. Check actual branch, PR and runtime state because a board entry may be stale.
2. Create or update your session card with purpose, owner/thread, branch and base, worktree, PR, files/interfaces, dependencies, next checkpoint and any preserved artifacts. Announce overlapping ownership to other active owners and agree a merge order. Work in a separate worktree; never switch or clean another owner's checkout.
3. Before using a shared inference endpoint, GPU, database, port or preserved run, check live state and the resource ledger. Record an exclusive lease with owner, scope, resources and release condition; verify the lease again before starting. Preserve an uncertain owner or in-flight request until resolved. A resident model alone does not prove an active inference request.
4. Coordinate changes to shared contracts or roadmap/feature-map rows before editing. Refresh from the integration branch after another PR lands and reconcile, then review the final head.

## Checkpoints and closeout

Record meaningful changes, stops, discovered blockers and exact resource custody on the owner card; update `resources.md` when acquiring or releasing a lease. Keep links to existing evidence and exact run identities rather than copying private data. Do not infer completion from a missing process or an idle session.

At closeout, record the delivered PR and merge SHA or remaining branch/patch, tests or evidence and limitations, remaining work and dependencies, artifact locations and custody, and the final status of each shared resource. Explicitly release owned leases only after in-flight work has ended. Mark the card closed. Future sessions may use the handoff and Git history without expecting the closed owner to remain available. If another owner is active, send the relevant handoff once; a closed session need not receive routine updates.

Preserve user-owned runs and artifacts. A new session must establish its own scoped authorization and use the repository's local simulation operations runbook before modifying or cleaning data. When the board and live state disagree, reconcile them before using the shared resource.
