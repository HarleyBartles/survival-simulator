# Stage 6 run provenance and immutable envelope JIT

Status: plan-only JIT refreshed against exact current `main@6e6f02104d0f715037794ecd3c55c2872f06cd38`. This defines the next bounded implementation slice after profiler Step 1 merged in PR #320. It authorizes no source or test changes, schema/API/dependency changes, database helper, Run, study arm, provider/model call, or runtime resource. It does not authorize execution of the roster-first capacity study.

## Purpose and boundary

The [roster-first capacity study JIT](06e-roster-first-capacity-study-jit.md) requires reproducible inputs and trustworthy, run-scoped evidence before any study arm. The [profiler and per-Run evidence interface JIT](06e-profiler-evidence-interface-jit.md) records the remaining sequence. This slice establishes an external immutable envelope for source and schema provenance, a pre-create intent, and a verified binding to one persisted Run. It does not reconcile provider execution or produce/link meal and housekeeping outcomes. Those remain separate gates and future envelope record types.

Keep the envelope outside the application database and outside the source checkout. It records allowlisted, aggregate-only facts. Do not store staff/person names, database person IDs, stable staff or supervisor codes, raw API responses, decision IDs, prompts, packets, choices, answers, provider content, or profiler decision-observation JSONL. A Run ID is the binding key; roster evidence is limited to aggregate counts by typed job, schedule, and reporting category. Never treat an expected provider profile or requested route as proof of the actual route.

## Exact-main source audit

Audit base: `6e6f02104d0f715037794ecd3c55c2872f06cd38`.

- `world/management/commands/profile_longitudinal_run.py` captures `git rev-parse HEAD`, a boolean from `git status --porcelain`, the profiler file SHA-256, and `Run.bootstrap_ruleset` in the summary. It does not capture the Git tree ID, an applied-migration receipt, or a per-Run immutable manifest. `bootstrap_ruleset` identifies initialization behavior and is not database schema provenance.
- The command posts `/api/runs/`, validates the create response, reads `/api/runs/{id}/`, checks the persisted ORM configuration, then starts profile actions. PR #320 added the capacity-study input path and aggregate-only roster verification. Exact person-code comparisons are transient; saved verification uses only aggregate categories and status.
- `world/middleware.py::pending_migrations` builds Django's migration graph and returns the forward migration plan from graph leaves. The middleware blocks simulation API requests when the check fails or migrations are pending. It does not persist the database's applied migration list in a Run artifact and does not fingerprint physical database DDL.
- `world/models.py::Run` persists scenario, guest point, seed, resolved schedule, provider selector and Sandbox settings. It persists `bootstrap_ruleset`, but no source commit/tree or schema receipt.
- `DecisionRequest.provider_evidence` and `attempt_count` retain typed evidence for an individual decision, but evidence is mutable with subsequent resolve activity. `AdvanceProviderWork` is keyed by Run and source revision for boundary provider work; it is not a complete per-decision attempt ledger. `world/provider_diagnostics.py` writes only sanitized Jev fallback chains to a bounded rotating log, can drop entries, and is not authoritative complete history. The profiler JSONL also carries person-level decision observations and cannot be linked or copied into this privacy-safe envelope.
- `world/test_profile_longitudinal_run.py` uses synthetic API payloads, patched client/ORM access and temporary output directories. Add tests for deterministic receipts, refusal of dirty or incomplete source/schema state, exclusive no-overwrite writes, create-response ambiguity, exact binding, and no person identity in persisted envelope data. Tests must prove the behavior through the profile command/receipt boundary, not only a hash helper.
- Meal and housekeeping extraction have their own JITs and denominators. Envelope records may identify their output by Run ID, extractor/schema version, cohort or horizon, relative path and digest only after those extractors deliver reviewed aggregate-only artifacts. This slice creates no placeholder that can be mistaken for a completed artifact.

Relevant accepted decisions do not conflict with an external provenance envelope. ADR-0003 requires version-aware run recovery/replay; ADR-0026 requires durable provider attempts and winning answers; ADR-0038 governs retry of ambiguous boundary-provider work; ADR-0043 and ADR-0051 make resolved schedules and effective Run settings persisted, immutable inputs. These decisions support retaining evidence but do not specify a source/schema envelope, complete attempt ledger, or external artifact store. The migration receipt below is explicitly a Django migration-state receipt, not proof of physical DDL or replay compatibility. If the product requires a physical DDL fingerprint or byte-for-byte replay guarantee, stop for a separate contract decision rather than claiming this receipt proves it.

## First bounded implementation slice

Implement only the source/migration receipt and intent-to-Run binding in the profiler path. Do not implement provider-attempt reconciliation or aggregate artifact links in this slice.

### Source and migration receipt

Before any Run POST:

1. Capture the exact repository commit and Git tree ID, plus tracked and untracked worktree cleanliness. A dirty, untracked, unreadable, unresolved commit/tree, or otherwise unverifiable source state blocks the study profile before Run creation. A detached HEAD is acceptable when its commit and tree resolve and the worktree is clean. Keep the profiler's own file digest as an additional file-level check; do not substitute it for the whole-tree identity.
2. Read Django's applied migration recorder rows for the configured database alias, sort by app label and migration name, and compare against the current migration graph's forward plan. Record the non-secret logical alias name, migration names and a deterministic digest, the database engine vendor, whether the history is consistent, and whether any migrations are pending. Do not include database host, database name, username, password, or connection string.
3. Require consistent history and no pending migrations. Label this value `applied_migration_receipt`, not `schema_fingerprint`. Do not inspect or hash database table contents. Do not imply that matching recorder rows detect manual DDL drift.

Canonicalize the allowlisted receipt as UTF-8 JSON with stable key/list ordering and calculate SHA-256 over the canonical bytes, excluding the digest field itself. Keep timestamps and absolute machine paths out of the deterministic payload. If the source or migration state cannot be read, fail closed before Run creation; do not substitute `bootstrap_ruleset` or a partial receipt.

### Append-only external envelope records

Use an explicit envelope directory under the profiler's chosen output root, with the root outside the repository. Each record is a canonical JSON object written exclusively (create-new semantics), contains its schema version, record type and prior-record digest where applicable, and is immutable after creation. Never overwrite a colliding envelope path. The initial implementation creates only these records:

1. `intent`: before POST, bind a digest of the allowlisted privacy-safe capacity-study config projection, guest point, seed, aggregate roster/reporting counts, fully resolved schedule, allowlisted effective Sandbox settings, source receipt digest and applied-migration receipt digest. Derive the config digest with per-person roster values excluded and the roster contribution replaced by its aggregate projection. Do not include per-person roster values or a hash of the raw roster; exact code-level validation remains transient in the ORM comparison.
2. `run-binding`: after POST, detail GET, and the existing read-only ORM verification succeed, but before the first `/resolve/` or `/advance/`, bind the exact Run ID and persisted response/ORM verification status to the intent digest. Persist only the allowlisted aggregate config projection and verification status. Any mismatch writes no successful binding and causes no profile action.

Capture the intent before POST so provenance is tied to the creation attempt. If POST completion is ambiguous or a response cannot be verified, do not retry POST automatically and do not create a second Run; preserve the unmatched intent and stop for an explicitly reviewed reconciliation. The envelope does not make the Run API idempotent.

The profile's regular pulse JSONL and summary are not the envelope. They may retain existing local profiling fields, but the new envelope must not link person-level JSONL as study evidence. If a user-selected output root is inside the checkout, reject it for capacity-study envelope creation before POST. Keep ordinary profiler scenarios' existing output and behavior unchanged.

## Deferred envelope evidence gates

These are separate bounded slices after this one and must consume exact merged contracts. Do not include their implementation in the first slice.

1. **Provider identity and attempt reconciliation.** Establish expected profile pins separately from verified runtime receipts. Reconcile every successful, failed and fallback attempt from authoritative per-invocation evidence for the exact Run. The current mutable `DecisionRequest.provider_evidence`, bounded fallback log and profiler pulse counters do not prove complete immutable history. Honor ADR-0026 and ADR-0038: never retry an ambiguous request automatically. If the no-retry study protocol cannot be proven with current evidence, stop and propose a separately reviewed attempt-history prerequisite before any study Run. Never claim zero attempts when evidence coverage is incomplete.
2. **Aggregate artifact links.** After the meal and housekeeping extractors ship, bind each applicable aggregate artifact using Run ID, extractor/schema version, declared denominator/cohort/horizon, canonical relative path and SHA-256. Verify path containment and digest before linking. Do not calculate, copy or reinterpret extractor outcomes in the profiler. Missing, incomplete or mismatched artifacts block study interpretation; they are not zero outcomes.
3. **Study manifest and arm identity.** The frozen arm, matched-seed pair, counterbalanced execution order and finite budgets remain governed by the roster-first plan and a future execution JIT. Do not infer arm/order from Run configuration, and do not treat this envelope plan as execution authorization.

Keep provider/model/profile/tokenizer claims, actual route/attempt counts, terminal horizon, and artifact-link status separate in the data model. A requested provider selector is a Run input, not actual route evidence. Each future record must be append-only and carry explicit `verified`, `mismatch`, `unavailable`, or `incomplete` status where applicable. Never silently omit a failed gate or convert unavailable evidence to zero.

## Dependencies and sequence

Completed-artifact custody classification on this successor base: the profiler parent and roster-first study plan are still active and mixed-scope, so preserve both. PR #320 completed the profiler-input/config-readback slice only; it did not deliver the broader profiler evidence interface. `06e-capacity-study-prerequisites-implementation-jit.md` records the completed PR #307 configuration slice but also contains unimplemented future provider and aggregate requirements, so its governed scope remains mixed/uncertain and it is preserved. This JIT routes the next source/migration-envelope slice without retiring or superseding those artifacts.

1. PR #320 is merged and its Step 1 capacity-study input/response/ORM verification and no-identity saved projection are already in current main.
2. Implement this source/migration receipt plus intent and Run binding without changing Django schema/API or domain contracts.
3. Independently review the resulting external artifact contract and code. If required fields cannot be sourced without a new persistence/API contract, stop and request that specific contract rather than broadening the slice.
4. Separately deliver authoritative provider/attempt evidence and the meal/housekeeping aggregate extractors, then refresh this JIT and the roster-first execution plan against their exact merged contracts.
5. Only a separately assigned and reviewed future execution goal may evaluate all study gates and authorize a finite study arm. This JIT authorizes no Run or arm.

## Falsifiable acceptance for the future implementation slice

- A source receipt records exact commit/tree identity and deterministically changes when a tracked source file changes; untracked/modified source blocks before POST.
- A migration receipt records sorted applied migration identities and is accepted only when history is consistent and the current graph has no pending forward migrations. Tests show it does not label this receipt a physical schema fingerprint.
- Repeated canonicalization of the same allowlisted receipt yields byte-identical JSON and digest; changing one recorded source/migration item changes the digest.
- The `intent` record exists before the create POST. A profile with no successful ORM verification cannot produce a successful `run-binding` or issue resolve/advance.
- A successfully bound Run record contains the exact Run ID and only privacy-safe aggregate input/config values. Synthetic staff and supervisor codes, names, person IDs, raw payloads and decision data do not appear anywhere in the envelope bytes.
- Existing ordinary scenarios and validate-only behavior remain unchanged. Capacity-study validate-only remains GET-only and creates no Run, envelope intent, or output artifact.
- Existing profiler API/order tests and focused new tests pass. No test uses a real Run, provider/model call, or study arm.

## Stop conditions and limits

Stop before Run creation on dirty/unavailable source, inconsistent or pending migration history, output-root containment failure, existing envelope collision, config mismatch, or unverifiable provenance. Stop after an ambiguous create result without retry. Do not resolve/advance on any create/detail/ORM mismatch or failed binding. Do not invent a migration or physical-schema identity. A future requirement for full DDL fingerprinting, application-build attestation, authenticated/signed envelopes, general-purpose experiment manifests, API idempotency, immutable provider attempt history, or new Run fields requires a separately scoped design and review. Preserve the active parent and roster-first plans; this child does not supersede their study gates or status.
