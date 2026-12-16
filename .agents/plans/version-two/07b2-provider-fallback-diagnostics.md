# Stage 7b.2: Persistent provider-fallback diagnostics

Status: Implementation merged through [PR #123](https://github.com/HarleyBartles/survival-simulator/pull/123) at `main@4a8258e8f38ed6b1ca478e4c1e55a7490d8baac7`; fresh exact-head independent review passed at `f0e20950136f0c38f912d52f810c125781d9f988`. The JIT plan passed independent review at `fa0a7a748ad54d291a1fc22e769326d674972259`; topology wording was clarified in `c62182a2a1b07f933c5e2e27e592f9562f292a37`. This is an operational diagnostic slice, not a simulation behavior or decision-loop policy change.

## Goal

When the configured local System One provider reaches the Jev provider stage, or the full provider chain fails, retain enough bounded, privacy-safe evidence to diagnose the provider path after disposable run data is deleted. A Jev attempt may fail during configuration or credential validation before any outbound hosted request. A diagnostic write must never change the provider answer, retry/fallback behavior, decision persistence, simulation time, or outcome.

## Scope and exclusions

- Observe only `SystemOneWithJevFallback` chains that reached the Jev provider stage after local attempts. Record successful fallback and terminal chain failure, including provider-initialization failures from invalid configuration or missing credentials that make no outbound hosted request.
- Preserve the ordered provider attempts, safe outcome/error categories, provider/model identifiers, bounded elapsed time and token counts, and a bounded choice result summary.
- Use an ignored worktree-local diagnostic file with bounded rotation and a read-only operator inspection command that does not require a live simulation run or database query.
- Do not log ordinary local success, direct Jev, scripted provider, or engine-singleton resolution.
- Do not store frozen packets, prompt/instructions, explanations, evidence, names, person IDs, unrestricted exception text, credentials, probabilities, or arbitrary provider response fields.
- Do not alter provider selection, retry/fallback behavior, frozen packet contracts, world events, simulation behavior, database schema, or run lifecycle.
- Use mocked provider tests only. Do not run or inspect simulation runs/databases and do not make local or hosted model calls.

## Evidence and source seams

- `world/decision.py::SystemOneWithJevFallback.choose` owns the provider-chain boundary and has ordered `ProviderAttempt` values on both success and failure paths. Emit diagnostics only once the local attempts have exhausted and the Jev attempt has completed or failed.
- The existing provider-chain deadline encloses provider work. Refactor the public `choose` into a thin wrapper around an inner timed operation, then emit the fallback diagnostic only after that operation has returned or raised outside the `asyncio.timeout` scope. Preserve the exact answer or exception. The result path must not await diagnostic I/O or have a cancellation point after provider completion; enqueue only a sanitized bounded record to a background writer.
- `world/provider_catalog.py` supplies typed provider/outcome evidence. `error_code` is free-form and is intentionally omitted. Diagnostic outcome categories derive only from typed `ProviderAttemptOutcome` values; unknown or malformed outcomes normalize to `unavailable`.
- `world/services.py::_resolve_one` stores evidence with the disposable decision row. The new file is deliberately outside run/database cleanup so the provider-chain record survives deletion.
- `world/test_decision.py` already uses `SimpleTestCase` and exercises the wrapper with mocked providers. Add focused tests at the provider boundary and for the diagnostic formatter/writer without creating a simulation run or database.
- `.agents/research/version-two/decision-loop-observability.md` concerns durable loop alerts and pause policy. This JIT does not implement or imply either.

## Diagnostic record contract

One JSON object per completed fallback chain, with a schema version and UTC timestamp. The entry may contain:

- an opaque request identifier and simulation logical time, if available without opening a database;
- ordered attempts with provider code, a model identifier normalized against a strict known-model allow-list (otherwise `unknown`), typed outcome and its normalized category, elapsed milliseconds, and token counts;
- winner provider/model on success, plus an outcome flag distinguishing fallback answered from fallback chain failed;
- option count and a safe selected-option summary derived only by matching the selected option ID against the packet's typed option list, then mapping that option type to a fixed generic label; never serialize the packet's free-form label, kind string, ID, or reason;
- record truncation/normalization flags where applicable.

Bound every string and collection, serialize compact JSON, and cap each line at 8 KiB. Missing or malformed optional fields become fixed allow-listed values (`unknown` for model/provider identifiers and `unavailable` for outcomes); they must not trigger logging of raw values. Do not include run ID, person ID/name, packet text, provider error messages, probabilities, or secret-bearing configuration.

The writer is best-effort: filesystem, serialization, permission, or rotation errors are caught and reported by the background worker as a fixed generic warning. Queue saturation drops records and signals the same coalesced warning. Never log the exception text or diagnostic payload. No file or warning-handler I/O may delay the provider result or error.

## Storage and inspection

- Default file: `<repository>/.local/diagnostics/provider-fallbacks.jsonl`, outside run-owned data and covered by `.gitignore`.
- Use bounded rotating storage (initial target: 1 MiB current file plus three backups). Retention bounds are constants with tests; no environment variable may redirect this file to an arbitrary path in the first slice.
- Bound the in-memory background writer queue (initial target: 64 sanitized records). If full, drop the new diagnostic and signal a coalesced fixed generic warning for the worker to emit; the decision path must not call a potentially blocking log handler.
- Do not create directories or open the file until the first fallback event.
- Add a read-only Django management command that reads newest records from the file, validates the schema, and prints a bounded number in safe JSON/text. It must work when the run database is absent/unavailable and must not create, migrate, or query a database.
- Document the path, rotation, record fields, privacy exclusions, inspection command, and the limit that the file describes provider-chain completion, not whether a later database write or world outcome succeeded.
- The documented supported local topology is one Django `runserver` process per worktree (`README.md`); its request threads share Python logging handler locks. Use standard `RotatingFileHandler` for this topology and explicitly document that multiple Django processes sharing one worktree-local diagnostics path are unsupported because rotation is not cross-process safe. Do not add a dependency or introduce a database for diagnostics without a separate design/review.

## Implementation sequence and acceptance

### 1. Freeze and review this plan

- Confirm exact base/head and clean isolated branch.
- Independently review this plan for source seam, privacy, boundedness, failure semantics, and database-free inspection.
- Resolve Important/Critical findings before implementation; record accepted minor limitations here.

### 2. Add failing focused contract tests

- Mock two failing local attempts followed by successful Jev fallback; assert exactly one safe diagnostic with ordered attempt outcomes and a bounded generic selected-option summary.
- Mock local failure followed by Jev failure; assert terminal failure is recorded and the same provider error/evidence is returned.
- Make the diagnostic writer block longer than both the provider-chain deadline and a shorter outer `asyncio.wait_for` deadline after a mocked Jev response completes; assert the completed answer returns unchanged without waiting for the writer.
- Assert local success, direct Jev/scripted paths, and engine-singleton resolution produce no fallback record.
- Pass labels, reasons, names, IDs, probabilities, arbitrary error text, secret-like values, and arbitrary/credential-looking model strings through synthetic packets/errors; assert none appear in stored bytes or inspection output. Assert known model identifiers survive and unknown/custom strings become `unknown`.
- Force a diagnostic write failure; prove the original success/failure result is unchanged and only a fixed warning is emitted.
- Prove rotation bounds retained files/bytes and preserves recent records; prove line length/string/list limits.
- Prove inspection works with a nonexistent or unavailable database and does not initialize Django database access.
- Invoke the management command with system checks disabled (`requires_system_checks = []`, plus migration checks disabled) and patch database connection acquisition/query execution to fail if touched; assert inspection still succeeds with a nonexistent database configuration.
- Create a temporary diagnostic file outside a temporary disposable-run directory, remove the run directory with the same filesystem operation the lifecycle uses, and prove inspection still diagnoses the provider chain from retained log data.
- Mutation proof: temporarily remove the fallback writer invocation or bypass the privacy-safe formatter, run the targeted assertion and observe a failure, then restore the implementation before proceeding.

### 3. Implement the smallest shared diagnostic boundary

- Add a pure diagnostic formatter/writer module with an injectable path/handler for tests and a fixed production path.
- Hook it at the completed fallback success/failure boundary in `SystemOneWithJevFallback`; avoid duplicating logs across retry/error propagation layers.
- Add the management command, ignore rule, and operator documentation.
- Make the management command explicitly opt out of DB-capable Django system/migration checks and test the no-connection contract.
- Keep the code paths for provider choice and error propagation byte-for-byte equivalent in meaning.

### 4. Validate and review

- Run focused mocked-provider tests, formatter/writer tests, inspection-command tests, formatting/lint checks relevant to touched files, and `git diff --check`.
- Confirm no DB, run, provider, or inference access occurred. Do not run the full gate locally; repository pre-commit runs it.
- Request fresh independent exact-head review after code changes; fix all Important/Critical findings and repeat review after any material revision.
- Publish a focused draft PR to `main`. Merge only after fresh independent review and required checks are green, then fast-forward the main checkout and verify the merged head.

## Risks and explicit limitations

- The file is machine-local diagnostic evidence, not canonical audit history or proof that a decision was committed/applied.
- A process crash between provider completion and file flush may lose queued entries; queue overload may drop new entries. Keep the queue bounded and make a best-effort append/flush, but do not block or alter simulation mechanics for diagnostics.
- Rotation can discard older entries by design. The selected bounds should retain enough recent fallback events for operator diagnosis without unbounded growth.
- Generic option summaries improve aggregate diagnosis but intentionally cannot reveal exact choice wording or private context.
- Multi-process deployment remains unsupported for a shared worktree-local diagnostics path. If the serving topology later uses multiple Django processes for one checkout, add a separately reviewed cross-process rotation/locking design before enabling it.

## Coordination

- Worktree: `C:\Users\hbart\.codex\worktrees\stage-7b2-fallback-diagnostics\survival-simulator`.
- Branch: `codex/stage-7b2-fallback-diagnostics`.
- Base: `main@7af92928f2d4547bc2d1d9a64d8630bbc2a6151f`.
- Do not edit `.agents/roadmaps/version-two/roadmap.md` or `.agents/roadmaps/version-two/feature-map.md` until the Stage 7 roadmap owner confirms the exact insertion and sequencing wording. The final PR should include only coordinated documentation deltas.
- No access to Session 1's worktree, runs, databases, containers, or inference lease.
