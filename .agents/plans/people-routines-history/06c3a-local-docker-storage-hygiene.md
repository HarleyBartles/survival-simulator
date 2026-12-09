# 6c.3a Local Docker storage hygiene

## Goal

Recover space consumed by the simulator's stale local MySQL data and binary logs, prevent disposable development MySQL from generating unbounded binary logs, bound retained terminal simulation runs, and relocate Docker Desktop's data disk from C: to D: without deleting other Docker volumes.

## Evidence and scope

- Docker Desktop stores its WSL disk at `%LOCALAPPDATA%\Docker\wsl\disk\docker_data.vhdx`, about 401 GiB. C: had about 20 GB free; D: reports 16 TB total and about 3.18 TB free at the start of relocation. D: is the chosen USB HDD destination.
- Docker reported the simulator MySQL volume at about 388 GB. `/var/lib/mysql` accounted for about 362 GB, while the `survival` schema directory accounted for about 1.3 GB.
- The server had binary logging enabled with 30-day expiry and 359 binary logs before cleanup. A sample log contained repeated row updates to `test_survival.simulation_simulationrun` with roughly 2.3 MB row events and writes/updates to `test_survival.simulation_moment`; this is consistent with repeatedly logging full JSON test snapshots. MySQL 8.4 enables binary logging by default.
- `SHOW REPLICA HOSTS`/`SHOW REPLICA STATUS` returned no replicas; the local Compose configuration has no backup or replica consumer. All three application runs were stopped, with 124 moments, 1,412 decisions, 124 checkpoints and 2,994 events.
- Clearing all three disposable run trees and purging binary logs through MySQL reduced `/var/lib/mysql` from 363 GB to 2.4 GB. The simulator run tables now contain no rows. Docker Desktop now uses `D:\DockerEngineStorage\DockerDesktopWSL`; offline compaction reduced the active VHDX from 430,681,620,480 bytes (about 401 GiB) to 44,498,419,712 bytes (about 41.4 GiB).
- Preserve other Docker projects and named volumes, especially `rooms_mostly_pit_mysql_data`; do not run broad Docker prune commands. The user has authorized clearing old simulation runs.

## Decision

For this local disposable simulator database, disable MySQL binary logging because the stack has no replica or point-in-time-recovery consumer. Configure a soft terminal-run retention target of the five newest completed/stopped runs plus their required fork ancestors; never delete nonterminal runs or a parent still referenced by a retained child. Very deep fork ancestry can exceed five terminal rows, so the storage thresholds remain necessary. Clear current stale simulator runs and unneeded binary logs, then move Docker Desktop's disk image to `D:\DockerEngineStorage` using Docker Desktop Settings. Keep unrelated images, containers and volumes intact.

This implements [ADR-0014](../../../docs/decisions/0014-bound-local-mysql-logs-and-run-history.md).

## Implementation plan

### Task 1: Confirm the storage breakdown and safety boundary

- [x] Inspect the MySQL binary-log sequence and representative events to confirm their source and rate; inspect run-tree status and schema/table sizes without printing credentials.
- [x] Confirm no replica, backup consumer or point-in-time-recovery requirement exists for the local simulator DB; inventory every Docker container and volume that must survive the move.

### Task 2: Clear stale simulator data and stop log growth

- [x] Delete all existing simulator run trees (all current runs are disposable test runs), preserving schema and migrations.
- [x] Purge binary logs through MySQL's supported SQL operation, after confirming Task 1's safety condition. Never delete files under `/var/lib/mysql` directly.
- [x] Update `compose.yaml` to disable binary logging for this local MySQL service. Restart only the simulator database and verify `log_bin=OFF` and no new binary-log sequence grows during an idle observation window.

### Task 3: Bound future terminal-run accumulation

- [x] Add a small retention operation that preserves the five most recent completed/stopped runs, never considers active/paused/failed runs, removes child runs before parents, and safely skips a parent that still has a retained child.
- [x] Apply retention when a run is created and after it becomes completed or stopped. Schedule post-transition cleanup after commit so it does not hold the transitioning run's row lock while pruning; cleanup errors are logged without changing a committed run's status. Add behavior tests proving the five-run target is applied after stop, normal completion and stop-after-worker-failure, while required ancestors and cascading run details remain preserved. Explicitly test/document that ancestry can exceed the target.
- [x] Document how to inspect and invoke retention without including data-dump receipts or credentials.

### Task 4: Move and validate Docker Desktop storage

- [x] Stop containers cleanly and use Docker Desktop Settings > Resources > Advanced > Disk image location to move the image to `D:\DockerEngineStorage\DockerDesktopWSL`.
- [x] Let Docker Desktop finish the move and restart. Confirm the simulator MySQL container and named volume are present, the simulator DB contains no old runs, and `log_bin` is off. Rooms test and PIT MySQL containers remain present and stopped as before.
- [x] With Docker stopped and its VHDX detached, compact the moved VHDX using Windows DiskPart. It shrank from 401 GiB to 41.4 GiB. Do not use Docker prune to force compaction.
- [x] Start Docker Desktop again and confirm the simulator database, retained Docker volumes and database connection. Run the migration check; compare C:/D: free space before and after and record the measured results below.
- [x] Remove the stale pre-cleanup duplicate. The user removed the obsolete Docker storage folder and emptied D:'s Recycle Bin after verification found the 430,681,620,480-byte VHDX there. The active image remains at `D:\DockerEngineStorage\DockerDesktopWSL`.

### Task 5: Add ongoing storage visibility and close out

- [x] Document a lightweight monthly check of Docker volume usage, simulator schema size, run count and C:/D: free space. Investigate if the simulator MySQL volume exceeds 10 GB, C: falls below 50 GB free or the D: Docker drive falls below 500 GB free.
- [x] Keep the disk image on D: only while the drive remains connected with a stable letter; document the HDD performance and availability trade-off.
- [x] Run the focused retention/API/lifecycle/worker/replay/ownership tests after the database move and terminal-transition retention fix; confirm Compose configuration, migration state and `git diff --check`.
- [x] Update this plan and the roadmap with measured outcomes and checkbox progress.
- [x] Obtain the fresh PR review and merge the repository changes in PR #32. At that point, the old pre-cleanup VHDX deletion was still awaiting approval; the later reconciliation and user deletion are recorded in Task 6.

### Task 6: Reconcile residual Docker storage

- [x] Confirm Docker is still using `D:\DockerEngineStorage\DockerDesktopWSL`; the active VHDX is 44,498,419,712 bytes (41.4 GiB). The old `D:\DockerData\DockerDesktopWSL\disk\docker_data.vhdx` is 430,681,620,480 bytes (401 GiB) and is not the active Docker disk.
- [x] Remove reclaimable builder cache with `docker builder prune --all --force`. Docker now reports zero build-cache bytes. This frees space inside Docker's data disk, but does not compact the active host VHDX.
- [x] Record current capacity: C: has 450.0 GB free, D: has 3.56 TB free and E: has 3.93 TB free. `docker system df` reports 26 images (5.10 GB, 3.55 GB reclaimable), 70 volumes (34.81 GB, 15.17 GB reclaimable), and no build cache.
- [x] Verify the old 430,681,620,480-byte VHDX is absent from obsolete paths and D:'s Recycle Bin. The configured 44,797,263,872-byte active image remains at `D:\DockerEngineStorage\DockerDesktopWSL\disk\docker_data.vhdx`.
- [x] Preserve unlinked volumes with unverified owners. Docker reports 15.17 GB reclaimable across these volumes; no unrelated or unknown volume was deleted. Revisit only after a reliable owner inventory exists.
- [x] Verify the Docker engine responds, the simulator MySQL container is healthy with `log_bin=OFF`, and D: free space is 3,719.5 GiB, up 401.1 GiB from 3,318.4 GiB before the Recycle Bin was emptied. Update this plan and the roadmap with the measured result.

## Acceptance

- C: regains space by moving the Docker disk image, and the moved image gives back unused host blocks where the VHDX format and Windows compactor allow it, without losing other projects' Docker volumes.
- Simulator binary logs no longer grow in this local environment; the database schema and migrations still work.
- Existing test runs and all attached run records are cleared; future terminal run history targets five recent runs while preserving in-progress work and referenced parents. Deep fork ancestry can exceed five, and the monthly volume threshold provides visibility rather than a hard row-count cap.
- The cleanup and move are repeatable from documented steps, and measured storage checks confirm the result.
- Residual cleanup is complete after the stale duplicate is physically removed and volume ownership is respected. Unlinked volumes with unknown owners remain preserved; no broad volume prune is part of this plan.

## Execution evidence

- Before cleanup the local MySQL server had `log_bin=ON`, `binlog_expire_logs_seconds=2592000`, and 359 binary logs totaling roughly 360 GB. There were no replica hosts or replica status, and no local backup/PITR consumer was configured.
- `SHOW BINLOG EVENTS` showed test-database row changes, including repeated 2.3 MB `Update_rows` events for `test_survival.simulation_simulationrun` and writes/updates of the test `simulation_moment` table. This points to repeatable Django test-database setup and snapshot updates as the dominant binary-log source, not a 360 GB live application schema.
- The `survival` schema occupied about 801.5 MB by `information_schema` estimates: checkpoints 358.5 MB, moments 349.5 MB, decisions 73.7 MB, and all other tables about 20 MB. Three stopped disposable runs held 124 moments/checkpoints, 1,412 decisions and 2,994 events.
- Deleted those three runs through Django's ORM (all cascade children removed), then used `FLUSH BINARY LOGS` and `PURGE BINARY LOGS TO` the current log name. `/var/lib/mysql` dropped from 363 GB to 2.4 GB; the logs were not deleted directly from disk.
- Added `--skip-log-bin` to the local Compose service. After recreation MySQL reported `log_bin=OFF`; the only remaining log files are the old 181-byte server-start log and its index, unchanged through the focused tests.
- Run retention's first RED check failed because an old stopped run was still present after creating a new run. The implementation now removes terminal runs beyond the newest five, with cascades; it preserves nonterminal statuses and catches `ProtectedError` when a retained child still needs its parent. Targeted API/lifecycle and retention tests: 33 passed.
- Docker Desktop 4.102.0 moved the engine through Settings to `D:\DockerEngineStorage\DockerDesktopWSL`. C: free space increased from 19.5 GB (18.1 GiB) to 419.2 GiB. DiskPart compacted the detached active VHDX from 430,681,620,480 bytes (about 401 GiB) to 44,498,419,712 bytes (about 41.4 GiB). D: free space rose from 2.89 TiB at compaction start to 3.24 TiB after compaction. The old `D:\DockerData\DockerDesktopWSL\disk\docker_data.vhdx` was identified as a 401 GiB duplicate last written before the new cleaned image was moved. This was the initial relocation state; its later removal is recorded below.
- After moving, the simulator MySQL container was recreated and became healthy on port 33316. Docker reports `log_bin=OFF`, `/var/lib/mysql` is 2.4 GiB, and the simulation run table has zero rows. The `survival` schema is about 801.5 MiB by `information_schema`; the reusable `test_survival` schema has about 0.5 MiB of table data but retains 932 MiB of `.ibd` file allocation from previous test snapshots. `pytest.ini` uses `--reuse-db`, so the test schema persists after rows are cleared. `docker system df` reports 34.81 GB across all named volumes, including other projects; those volumes were preserved. After the retention transition and cleanup-failure tests, including a deep-fork case that retains eight terminal rows around a five-run target, the focused ownership, worker/replay, retention, lifecycle, API and roadmap selection passed (64 tests in 54.95 seconds). Compose configuration, migration check and `git diff --check` also passed after the fixes.
- Microsoft's Hyper-V `Optimize-VHD` cmdlet is not installed. Docker Desktop was shut down cleanly, all Docker processes exited, and WSL reported no running distributions before offline compaction. DiskPart completed successfully; Docker Desktop restarted afterward. The simulator MySQL container is healthy, reports `log_bin=OFF`, keeps the same named volume, and has zero run rows. The Rooms test and PIT named volumes are also present. On 2026-12-09 the user removed the obsolete Docker storage folder and emptied D:'s Recycle Bin; verification found no stale VHDX in obsolete paths or the Recycle Bin. D: free space rose from 3,318.4 GiB to 3,719.5 GiB. The active image remains 41.72 GiB under `D:\DockerEngineStorage\DockerDesktopWSL`. Unlinked volumes with unknown owners remain preserved.

## Review focus

- Binary logging is disabled only for the disposable local simulator database, not silently for any production database.
- Run retention cannot delete a running/paused/failed run or break a retained fork's protected parent reference.
- Docker relocation does not prune or replace unrelated named volumes.
- The documented figures distinguish MySQL database rows, binary logs, Docker's internal filesystem and the host VHDX file.

