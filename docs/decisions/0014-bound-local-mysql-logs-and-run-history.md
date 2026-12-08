# ADR-0014: Bound disposable local MySQL and simulation history

- Status: Accepted
- Date: 2026-12-08
- Supersedes: None
- Amends: None

## Context

The local Docker Desktop disk reached about 400 GB while C: had about 20 GB free. The simulator's named MySQL volume accounted for about 388 GB; MySQL's `survival` schema accounted for about 1.3 GB, while roughly 362 GB of `/var/lib/mysql` was dominated by hundreds of binary logs. The local database had MySQL 8.4 binary logging enabled with the default 30-day expiration. This local development service has no replica or point-in-time-recovery consumer. Simulation runs are disposable test data, but their moments, events, decisions and snapshots can accumulate. Deleting files inside a dynamically expanding Docker VHDX may not shrink its host-side allocation automatically.

## Options considered

- Keep MySQL's default binary logging and 30-day retention. This preserves replication/PITR capability that the local stack does not use and permits a large write burst to consume the disk before age-based expiry.
- Keep binary logs with a shorter expiry. This still writes large logs during a burst and has no local replica or restore use case.
- Disable binary logs for the disposable local simulator database and retain a bounded number of terminal simulation runs. This removes unused write amplification and bounds stored test history, at the cost of local replication/PITR and older run browsing.
- Enforce a strict five-terminal-row cap by detaching a retained fork from expired parents. This gives a stronger row bound but discards part of the fork ancestry.
- Keep the five newest terminal runs plus their parent ancestry. This preserves fork provenance but allows deep lineage to retain more rows than the target.
- Leave Docker Desktop's disk image on C: and rely on database-level cleanup. This keeps storage fast but leaves the constrained system drive hosting the whole Docker data image, which may stay large after internal deletions.
- Move the Docker data image using Docker Desktop's supported location setting to the spacious D: drive. This preserves Docker's containers and volumes, while accepting slower external HDD I/O and dependence on a stable, connected drive.
- Prune or recreate the whole Docker store to force space reclamation. This risks unrelated project images, containers and volumes, so it is outside this cleanup.

## Decision

Disable MySQL binary logging in the repository's local simulator Compose service. Enforce retention at run creation and after terminal transitions, keeping the five newest completed or stopped runs plus any ancestors needed by those retained forks. Never delete a nonterminal run or a parent still referenced by a retained child. This is a soft target: a deep fork chain can leave more than five terminal rows, so the storage inspection threshold remains necessary. Developers may explicitly clear all disposable runs when required. This decision applies only to the local development Compose database; it does not prescribe production database logging or backup policy.

Move Docker Desktop's data disk to the user's D: drive using Docker Desktop's supported disk-image location setting. After a verified move and cleanup, compact its detached, dynamically expanding VHDX with Windows DiskPart when the host file remains disproportionately large; measure the result and do not assume compaction will reclaim every freed guest block. Do not delete or prune unrelated containers, images or volumes as part of simulator cleanup.

## Consequences

Local runs no longer produce replication logs, so point-in-time recovery and replica setup are unavailable from this database. Ordinary terminal history targets the five newest runs, with additional terminal ancestors retained to preserve fork provenance; deep fork ancestry is not a hard storage bound and must be monitored. The D: USB HDD provides ample capacity but slower database I/O and requires a stable drive letter and connection. VHDX compaction requires the disk to be detached or read-only and may not shrink it when blocks remain allocated. Storage checks should distinguish MySQL schema growth, binary logs, Docker's internal free space and host VHDX size.

