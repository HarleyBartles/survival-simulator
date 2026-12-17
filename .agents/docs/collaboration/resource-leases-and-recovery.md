# Resource leases and recovery

## Owner authority and escalation

An active goal or explicit task authorization covers routine owner-isolated test helpers and normal bounded Run/provider operations within its scope. Those operations do not need an additional manager authorization. A lease is an ownership, identity, scheduling and cleanup record, not a permission request. The owner checks the live ledger and preflight, records exact identities and a finite window before setup, uses one runner per helper, and removes only the exact owned resources. Do not enter another owner's helper or state. Escalate only when the work needs unusual shared-resource pressure, affects another session, changes credentials/access, or crosses an explicit user/product boundary. A task that explicitly excludes a Run, provider/model call or helper remains excluded until that boundary changes.

## Before resource use

Read the [local simulation operations skill](../../skills/local-simulation-operations/SKILL.md) and its linked runbook when using local app, database, run, schema, container or cleanup workflows. Check the live resource state and `resources.md`; a card or prior lease does not prove a resource is free.

Before provisioning a disposable helper, record owner, worktree, purpose, bounded lease window and expected identity scheme. Generate its private marker/manifest without starting Compose, then record the exact project/database/user/container/volume/network identities and allocated ports before bootstrap. Verify the generated manifest matches the ledger and confirm the exact project resources/ports are free. Do not access another owner's helper. Use one test runner per helper and test schema.

## Test database failures

A clone or database setup failure is not a behavioral test result. After a collision, verify the exact process tree and schema ownership before retrying. Wait for a live runner. Reuse a compatible same-source schema only with the supported procedure. Do not drop a schema or remove a project volume to repair a collision without the authorized cleanup procedure. Record setup failure separately from test outcome.

## Cleanup

Clean only the exact owned disposable project after its recorded evidence trigger or hard deadline. Use the named cleanup procedure, then verify container, volume, network and ports are absent. Record the cleanup receipt and any missed deadline accurately. Never clean preserved run, API, evidence or other-session state as a side effect.

## Git recovery

Linked worktrees share refs and the stash stack. Prefer a branch/commit handoff. A stash is owned only when the full object ID, source worktree, branch, base and purpose have been verified. Apply only the owner's exact object in a new clean owner-owned worktree after explicit recovery request. Do not pop, drop, clear, prune or apply another owner's stash. On mismatch or unexpected files, stop and hand off the exact state.

## Procedure

Use the [disposable test database playbook](../../playbooks/collaboration/disposable-test-database.md) for a test-helper lease. For simulation endpoints and runs, follow the [local simulation operations skill](../../skills/local-simulation-operations/SKILL.md) and linked lifecycle runbook.
