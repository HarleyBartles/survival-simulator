# Owner-isolated resources and cleanup

This is the canonical policy for session-owned resources. It supersedes older collaboration or planning text that asks an owner to obtain a session resource lease, reserve routine resources in the shared ledger, or get manager clearance for ordinary in-scope setup, tests, Runs, or configured provider/model calls. The active goal/JIT still defines what work is in scope. Application-level claims, Run ownership, and the manager-coordinated single-run exception below are separate concerns.

## Default: each session owns its environment

Sessions run ordinary work in their own isolated worktree and the environment generated for that worktree. They may provision, use and clean those resources as needed for their active goal. There are no session resource leases, routine manager approvals, shared reservations, or global one-runner schedule for owner-isolated resources.

Use the repository's worktree setup and cleanup commands. The generated ignored `.env` and ownership marker identify the environment for that exact worktree. Do not copy credentials or resource identifiers from another checkout. Before starting a helper, compare its marker and environment with the Compose project it is about to start. This is an identity check for your own environment, not a request to the manager or a wait for other sessions.

Keep independent work independent. A database helper, API process, run, provider request, or model use owned by another isolated worktree is not a reason to stop. Do not enter, inspect, reuse, or clean another session's private state. Do not check the global ledger to reserve ordinary ports or databases. The helper chooses per-worktree identities; if startup reports a concrete collision, resolve it within your own environment or report the exact conflict.

Run one top-level test command at a time against a helper's test schema. Django's supported parallel workers may create their own clone schemas within that command. A test setup or clone failure is not a behavioral test result. Confirm your own test process has stopped before retrying or removing your helper.

## Clean up your own work

When the work is complete, stop processes you started and remove disposable resources created for the worktree with the named exact-worktree cleanup procedure. Verify that your own container, volume, network and listeners are gone. Preserve evidence, databases, runs, or services only when the goal calls for retaining them; record their owner, purpose, current state and next cleanup trigger in the appropriate owner card or shared record. Never use broad Docker/database cleanup and never remove another owner's or preserved state.

At handoff and goal closeout, the owner verifies its exact project and reports either successful cleanup or a concrete retention reason, data classification and finite recheck/release event. A prior cleanup receipt does not prove current absence if the project can be recreated. The manager may compare live Compose projects with current owner cards and the short retained-resource list at a handoff or main-cut checkpoint. This is read-only reconciliation: unmatched or uncertain projects are routed to their likely owner, and the manager does not inspect another owner's private environment or delete resources from a dashboard/list. The owner performs any cleanup of its exact confirmed disposable project through the named helper and verifies the postcondition.

## Manager-managed exceptions

The manager coordinates an explicit single-run window only when there is an evidenced shared-resource pressure that requires limiting concurrent work, or when a measurement needs isolation from concurrent activity to be valid. The manager records the affected shared resource, reason, participants, and start/stop condition. This is scheduling for a real shared constraint, not a permission gate for a session's own environment or normal in-scope Run/provider work.

Coordinate with the manager if an operation will consume or change a resource actually shared across sessions, causes observed unusual host pressure, changes shared credentials/access, or crosses an explicit user/product boundary. Report the evidence and the smallest operation affected. Do not wait on a general all-sessions resource lock.

An active goal authorizes ordinary tests, local app work, bounded Runs and configured provider/model calls within its scope. A goal or explicit user/product instruction may still exclude an operation; this policy does not widen the assigned scope.

## Separate application concepts

The application may use time-bounded claims for provider requests or fenced Run ownership as part of simulation correctness and recovery. Those are application data and runtime protocols, not session resource assignments. Do not confuse an application claim timeout with allocating a database, port, model, or process to a session.

## Related procedures

- [Local simulation operations](../../skills/local-simulation-operations/SKILL.md) for worktree bootstrap, Django tests, local API/Run work and exact-worktree cleanup.
- [Owner-isolated test database](../../playbooks/collaboration/owner-isolated-test-database.md) for Django test helper setup, execution and cleanup.
- [Parallel work and unblocking](parallel-work-and-unblocking.md) for dependency and real shared-resource conflicts.
- [Session goals and ownership](session-goals-and-ownership.md) for owner cards and handoff records.
