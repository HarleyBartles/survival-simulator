# Disposable test database lease

## Use when

A Django test or local workflow needs an isolated MySQL helper rather than the shared/local database.

## Compose

- Owner procedure: [worker-session-goal skill](../../skills/worker-session-goal/SKILL.md).
- Runtime procedure: [local simulation operations skill](../../skills/local-simulation-operations/SKILL.md) and its linked schema/run lifecycle.
- Canonical policy: [resource leases and recovery](../../docs/collaboration/resource-leases-and-recovery.md).
- Live truth: resource ledger, exact owner worktree/manifest, process tree, Docker objects and ports.

The assigned test owner decides whether a database-backed test needs this helper and may provision an ordinary owner-isolated helper under the active goal without separate manager clearance. Record the bounded lease and exact manifest first. One test runner per helper schema remains mandatory; cleanup is limited to that verified helper. This procedure grants no study Run, provider/model or out-of-scope operation that the active goal or an explicit user/product boundary excludes.

## Steps

1. Decide whether a DB-backed test is actually required. Use a DB-free test where it proves the contract; do not provision a helper for convenience alone.
2. Read the runtime skill/runbook and resource ledger. Verify ownership and availability. Before provisioning, record owner/worktree, purpose, a bounded start/end window, cleanup trigger and expected identity scheme.
3. Generate the private helper marker/manifest without starting Compose. Record exact Compose project, database/user, expected container/volume/network and allocated ports in the ledger. Reconcile the manifest and verify exact project resources and ports are free before starting containers or issuing database queries. Do not inspect or clean another owner's project.
4. Run one test command at a time against the leased schema. A test database setup failure is not a behavior result. On clone collision, inspect the exact test process and schema owner before retrying; never race or drop an active test database.
5. Capture only the evidence required by the goal. Stop services and remove only the exact disposable project using the named cleanup command.
6. Verify exact container, volume, network, port and process absence, then record the cleanup receipt and actual end time in the resource ledger.

## Stop condition

Release only after the evidence trigger or hard lease deadline and exact absence checks. If ownership, manifest or cleanup scope differs, stop and reconcile rather than broadening deletion.
