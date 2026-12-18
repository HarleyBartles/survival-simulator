# Owner-isolated test database

## Use when

A Django test needs an isolated MySQL helper instead of a shared or local application database.

## Compose

- Owner procedure: [worker-session-goal skill](../../skills/worker-session-goal/SKILL.md).
- Runtime procedure: [local simulation operations skill](../../skills/local-simulation-operations/SKILL.md) and its linked schema/run lifecycle.
- Canonical resource policy: [owner-isolated resources and cleanup](../../docs/collaboration/owner-isolated-resources-and-cleanup.md).
- Identity source: the exact target worktree's generated `.env` and ownership marker.

The assigned test owner decides whether a database-backed test needs this helper and may set up and use an ordinary owner-isolated helper as part of the active goal. No manager clearance, shared reservation, or resource ledger entry is needed for routine work. Verify that the marker, `.env`, Compose project and allocated ports all describe this worktree before starting it. Never use another worktree's database or share a test schema with another runner.

## Steps

1. Decide whether a database-backed test is required. Use a DB-free test where it proves the contract; do not provision a helper for convenience alone.
2. Read the runtime skill/runbook. In the exact target worktree, run the named bootstrap command and check that the generated environment identifies that worktree. Do not copy identities or credentials from another checkout.
3. Start only the Compose project named by that worktree's marker. Verify its container, volume, network and ports match the marker before using the database. If the exact project already exists, inspect only that project and determine whether it is the same work's active environment or stale owner-owned state.
4. Run one top-level test command at a time against the helper. Django's supported `--parallel` workers are within that command and use their own clone schemas. A setup/clone failure is not behavioral test evidence. Confirm your runner is stopped before retrying or removing its helper.
5. Capture the evidence required by the goal. Stop processes started for the work and remove only this worktree's disposable project using the named cleanup command.
6. Verify this worktree's container, volume, network, ports and test processes are gone. Preserve only resources the goal needs after handoff; record that retained state and its owner/cleanup trigger in the appropriate record.

## Real shared-resource exceptions

The manager may schedule a single-run window when observed shared-resource pressure requires it or a measurement needs isolation from concurrent activity. That exception does not apply to ordinary independent test helpers or routine in-scope Runs/provider calls. For a concrete identity collision, startup error, or actual host pressure, report the exact resource and continue unrelated work.

Never drop a schema while a runner may be using it, remove another worktree's project, or use broad Docker/database cleanup. Follow the [owner-isolated resource policy](../../docs/collaboration/owner-isolated-resources-and-cleanup.md) when a real cross-session conflict occurs.
