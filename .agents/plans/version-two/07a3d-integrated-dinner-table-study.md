# JIT plan: Integrated dinner table inventory comparison

- Status: proposed; exact-plan review and local inference resource check required before any run
- Roadmap: Stage 7a.3d, integrated dinner evidence after shared-party allocator implementation
- Code under study: `codex/dinner-table-mix-study-plan@aed4a46`, based on `main@8036ab4313f16da659493696192f488f88b8c71c`
- Related: [Stage 7a.3d plan](07a3d-party-aware-restaurant-seating.md), [table-mix controlled study](07a3d-dinner-table-mix-study.md), [shared-party allocation](07a3d-shared-party-table-allocation.md), [ADR-0041](../../../docs/decisions/0041-party-table-joining.md), [simulation invariants](../../../docs/v2/simulation-invariants.md)

## Purpose and limits

Compare a 6-seat control and two bounded candidate inventories in actual dinner-service engine runs, including opt-in party invitations, independent meal choices, table claims, preparation and release. Use the reviewed allocator branch as the code under study because it is not yet on `main`. This is evidence for the table-mix decision only. It does not complete the preserved Run 6 proof, establish calm-hotel acceptance, calibrate natural demand, or authorize changing the default inventory.

## Fixed design

| Arm | Table capacities | Total seats |
| --- | --- | ---: |
| Control | `(2, 4)` | 6 |
| Candidate A | `(2, 2, 2, 4)` | 10 |
| Candidate B | `(2, 2, 2, 2, 4)` | 12 |

- Run three paired seeds: `112613101`, `112613102`, `112613103`. Each seed uses a fresh 100-person storm-hotel run for each arm. Keep person count, bootstrap, provider profile, meal slots, preparation duration and all source code fixed; only table inventory changes. Use the same seed across all three arms in each pair. Rotate arm order by seed to reduce order effects: control/A/B, A/B/control, B/control/A.
- Preserve the existing simulation defaults: four meal-preparation slots and 900-second preparation duration. Record the actual values from each created run; abort before provider calls if the runs differ.
- Start at the normal live handoff at 18:00. Follow normal dinner service from 18:00 to 20:00 and allow the existing bounded one-hour post-close tail. Do not advance into a second meal window or require a 24-hour run. Stop sooner once all dinner EAT activities and their associated meal requests are terminal and no active restaurant table claim remains.
- Use the pinned local System One profile (`d1:3b`, verified Ollama `0.40.21`, model digest and template from the repository profile, context 16,384) only after provider readiness verifies those values. A readiness result of `not_loaded` is acceptable only when the endpoint still verifies the pinned model/profile; load it only after the lease is acquired. Before the first inference request, independently hash the actual `SYSTEM_ONE_TOKENIZER_PATH` file, or the documented LocalAppData default when unset, and require equality with `SYSTEM_ONE_VERIFIED_PROFILE.tokenizer_sha256`; record the resolved path and digest in the private run ledger. Require `fallback_ready: false`; any hosted fallback attempt is a stop. No provider, tokenizer, model, context or proxy configuration changes are permitted during a pair.
- Use one newly provisioned, isolated Git worktree/database/Compose project per run (nine total), each detached at `aed4a46`, under `C:\Users\hbart\.codex\worktrees\dinner-table-mix-<seed>-<arm>\survival-simulator`. Attach each created worktree to this chat. In each worktree, run `python tools/run.py install-deps --apply` before `python tools/run.py worktree-setup --apply`; retain its generated `.env` and ownership marker. Never point a run at the root checkout database or a preserved proof database. Preserve all nine run databases, logs and identifiers after execution. Do not remove their projects or volumes as part of closeout.
- Start Django for each worktree on the generated `DJANGO_PORT`. Verify `/api/health/` returns `schema: current` and that the endpoint resolves to that worktree's loopback `DB_PORT` and Compose project before creating a run. Use `POST /api/runs/` with exactly this shape, changing only the seed and table list per arm: `{"scenario":"storm_hotel","person_count":100,"seed":112613101,"provider":"system_one","meal_slot_capacity":4,"meal_preparation_seconds":900,"restaurant_table_capacities":[2,4]}`. The 10-seat run uses `[2,2,2,4]`; the 12-seat run uses `[2,2,2,2,4]`. Before resolving choices, inspect the response and `GET /api/runs/<id>/` to verify the run ID, seed, provider, 100-person count, meal settings, exact table rows and summed restaurant seat capacity.
- The shared inference lease is tracked in `Z:\_agent-scratch\survival-simulator\roadmap-coordination\resources.md`. Before each three-run seed pair, read the current resource ledger and owner cards, check the active main integration session, and verify the live configured d1 proxy/model process and GPU. If the ledger is stale, an owner is active, or resource state is uncertain, ask the owner to reconcile it and do not infer. Acquire an exclusive lease for this session before the first call in a pair; record the three run IDs, worktree/database/project identities, source SHA, start time, cap and release condition. Renew the row after every run and at each checkpoint. Do not let another session use local inference until the pair is complete and the lease is explicitly released. Release between seed pairs; never unload the model or change shared settings.

## Live procedure

1. Provision three isolated projects for the next paired seed, one per arm. In each, create the detached code-pinned worktree, attach it to this chat, run `install-deps` and `worktree-setup`, and record the generated ownership manifest, DB/project/API-port identity, source SHA and seed in the scratch ledger.
2. Start each worktree's Django API, verify its health and DB/project identity, create the run through `POST /api/runs/` as specified above, and record each returned run ID. Inspect each run's exact tables and configuration before resolving decisions; abort the pair on any mismatch.
3. Check the resource ledger and owner cards, reconcile any stale row with the owner, verify live local d1/GPU state and acquire the exclusive lease for this pair. Query `/api/decision-providers/` in every isolated API. Confirm the exact pinned profile (`ready` or verified `not_loaded` cold start), `fallback_ready: false`, and no competing local-model lease. If any condition is uncertain, do not start inference.
4. Resolve and advance through the normal frozen boundaries one at a time. After each batch, inspect the exact packet IDs and option counts, chosen outcomes and provider-attempt records, then inspect new engine events, meal requests, per-table active claims and plan cutoff state. Preserve raw databases; the scratch ledger should contain run/seed/inventory and event summaries, not secrets or unrestricted private packets.
5. Continue only while dinner work is progressing. Never bypass a pending frozen boundary or alter a saved choice. Do not stop merely because wait or expiry counts are high; inspect the causal trace and record these as outcomes unless they reveal a concrete invariant failure.
6. At each stop point, record simulation time, last boundary and reason. Preserve incomplete runs exactly as they stand. Before proceeding to another arm, verify the current run's terminal dinner activities, meal requests and table claims and record any unfinished work.
7. After all three arms in the pair settle or hit a stop, wait until no local inference request is in flight, update the resource ledger with exact end state and release the lease. Retain every worktree, database, Compose project and volume for later audit.

## Stop conditions

Stop the current run immediately and preserve it if any of the following occurs:

- provider profile drift, local d1 failure, any hosted fallback attempt, context/choice-limit failure, invalid answer, or unresolved provider request;
- a same-owner packet/choice repeats without a decision-relevant state change, a frozen decision cannot progress, or the trace shows a concrete no-progress loop;
- an order has no matching active table claim, a claim is duplicated or assigned outside the configured inventory, a joined cohort is partial, a nonmember/stranger is seated, or a table remains claimed after all cohort meal activities are terminal;
- a persisted cutoff fails to match its source activity's established queue arrival, or a same-advance route arrival lacks matching arrival evidence;
- database, migration, replay, restart, or provider recovery behavior differs from the reviewed code contract; or another session needs the shared database/model resource.

Do not auto-suppress repeated choices. A repeated choice with changed decision-relevant context is not by itself a stop; inspect the packet and outcome. If a stop condition fires, do not continue to the next arm until the issue is diagnosed and the plan/source review is refreshed.

## Measurements

For every run, capture:

- actual run configuration, seed, code and schema revisions, provider profile/readiness, simulation start/stop times, wall duration and persisted row count;
- guest cohort-size roster, initiated plans, invitation accept/decline outcomes, each member's independent meal selection, timely arrivals, size-3 joins, table assignments and completed/released joins;
- number of arriving diners and parties, first arrival through seat, mean/p95/max seat wait, seated/unseated/expired counts, service-window close outcomes and post-close tail;
- meals ordered, prepared, served, cancelled or failed; mean/p95/max preparation wait; meals completed by close and by tail deadline;
- per-table occupied duration, seat utilization and table-count utilization over the dinner window; active claim count and release time;
- decision packets/calls, local attempts, fallback attempts, sole-option engine resolutions, unresolved/failing requests, and any observed repeat/no-progress symptoms.

Keep results paired by seed. Compare the table-mix trade-off, including seat waits and unmet demand against additional idle capacity and utilization. Report the party-sharing funnel separately. If no naturally selected accepted party of three reaches two 2-tops in a given arm, say the joined-table comparison is insufficient; do not infer it from constructed tests. Three paired seeds are an initial bounded comparison, not calibration. Do not select a production default unless the evidence clearly distinguishes the candidates; otherwise state what additional dinner evidence is needed.

## Budget and custody

- Maximum wall-clock budget: 360 minutes for the nine-run study; maximum 400 local decision attempts total. Stop and preserve the study if either cap is reached; do not silently extend it.
- No paid or hosted inference is authorized. Model failure does not authorize fallback, retry with another provider, or profile changes.
- Preserve Runs 1-6 and their databases untouched. Never reuse, clear, resume, migrate or import from any prior proof database.
- Keep raw packets, run DBs and full logs in isolated local custody. Publish only bounded aggregate results and exact run identifiers after review; do not commit provider secrets or full person-level packet data.

## Closeout gate

After all nine runs or a documented stop, review the complete paired evidence and the pathology log. Update the Stage 7a.3d design, feature map, roadmap and JIT with the bounded result and remaining work. Obtain fresh independent review of the exact source and evidence, then open or update a draft PR to `main`. Merge only after that review and all required repository checks are green. Keep the inventory default unchanged if evidence is sparse, contradictory, or fails the party-sharing funnel.
