# JIT25: integrate the memory-evaluation harness with exact d1 Score admission

**Status:** implementation complete in the isolated PR worktree; the plan gate and fresh independent exact-tree review passed, and a draft PR to `main` is the next step. The plan gate passed at SHA `3B2AEB9F0A2DF07965D6831F7FED4C99CA9F02BA915CC8C7EABD8D707F0519E6`. The starting WIP inventory and source hashes below record that the package files were copied before the refreshed plan review; implementation continued from that preserved state after the gate. The original source branch, Runs 1-5, isolated database/container and study artifacts remain preserved and untouched. No database, simulation or provider/model calls were made.

**Integration instruction:** this JIT follows the user-approved post-cutover direction to refresh from `main` and use focused short-lived PRs into `main`. The current checked-out `AGENTS.md` at the pinned base also names `main` as the active target. This supersedes earlier v2-side-branch guidance that named `codex/version-2-simpy` before cutover.

## Goal and bounded question

Integrate the reusable, offline memory-evaluation harness into current `main`, then replace its conservative byte-only d1 Score admission decision with reproducible exact token accounting for the pinned d1/Ollama profile. Preserve UTF-8 byte bounds as diagnostics and as a legacy receipt format. This PR establishes an evaluation tool; it does not change simulation behavior, person knowledge, option generation, memory selection policy, or a choice outcome.

The immediate question is whether each reviewed Score request is safely inside the actual d1 row and request input ceilings, including cases where its conservative byte bound exceeds the ceiling. Live server acceptance and input usage remain unobserved by this slice.

## Current base and source

- Integration branch: `codex/memory-eval-exact-token-admission-20261213`, created from `origin/main@8518898094127efd4b790ff859fa64492e9e32f2` and fast-forward refreshed to `origin/main@22dc4a36ea0224da417dfbae8c81be74c60347bc`; current `AGENTS.md:14` says short-lived feature branches open PRs into `main`.
- Existing research source: preserved spike branch `codex/personal-knowledge-communication-spike-20261212` at `b5c1ce28fe274cc5435114b53af3aa41ec2efc99`; its reusable harness was introduced and refined by commits `b83c99e`, `0cea630`, `67015af`, `de4b6ca`, `4901226`, `48c253e`, `6f9d039`, and `b5c1ce2`.
- The research branch also contains unrelated accommodation and spike history. Do not merge it wholesale. Extract only the memory-evaluation package, its focused tests and user documentation; inspect each resulting file against current main before retaining it.
- Current-main v2 invariants require owner-scoped, source-linked evidence, actual state separate from personal knowledge, frozen requests, replayable decisions and model capability separated from route. This tooling must not weaken those boundaries.
- At refreshed `main@22dc4a3`, the feature map still marks person-specific knowledge/observation/belief as active v1 with owner-scoped evidence and source-linked corrections, while attention and staleness remain adaptation work; staff communication remains future. Current roadmap describes the failed 24-hour proof as preserved and requires fresh current-main provider/recovery proof. This offline tooling does not implement or unblock those simulation behaviors. The refreshed main commits did not touch the extracted harness files or provider contracts in scope.
- Before implementation, refresh from the exact current `origin/main`, because the main owner is updating the post-cutover roadmap and reproof plan. If the base changes, update this plan and obtain focused independent review again.

## In scope

1. Retain and inspect the already copied offline evaluation package from exact research-branch source commit `b5c1ce28fe274cc5435114b53af3aa41ec2efc99`: `tools/memory_eval/{__init__.py,cli.py,context_admission.py,contracts.py,packets.py,run_manifest.py,runner.py,scoring.py,selectors.py,token_costs.py,README.md}` and `tools/test_memory_eval.py`. Current file hashes are compared against the source inventory below; only the documented exact-token constants/imports may differ before implementation. Adapt only after current-main import/API review.
2. Add a versioned exact-token Score admission receipt and validator. Recompute the receipt from ordered request bodies before opening the attempt ledger or issuing any provider request.
3. Preserve v1 byte-bound receipts and emit their values as diagnostics; do not silently reinterpret an old byte receipt as exact-token approval.
4. Bind the exact request file and per-call bodies/hashes; approved JIT; d1 model/profile and context/reserve; local tokenizer-file SHA-256 and `tokenizers` package version; supported Score set sizes; exact Ollama source commit object and native source-file SHA-256 values for request parsing, set sizing, prompt rendering/row assembly, tokenizer loading/encoding and input-token accounting; per-row counts; per-request row-count sums; 16,383-token limits; and byte-bound comparison.
5. Keep the existing live profile verification before the first POST, one attempt per call ID, local-only inference, no retry, no Jev fallback, existing frozen-output parsing and separately gated Choice stage.
6. Add focused package documentation describing receipt versions, how to regenerate and verify exact counts, supported profile/source pins, ceilings, byte diagnostics and the fact that exact local token counts do not prove live server acceptance.
7. Correct the copied runner's stale endpoint restriction. For this pinned local d1 harness, accept only direct Ollama at `http://127.0.0.1:11434`; explicitly reject the private proxy endpoint `127.0.0.1:11537`, other ports/hosts, credentials, paths and query strings. Keep the endpoint explicit in execution instructions and never infer it from an ignored `.env` file.
8. Disable ambient HTTP proxy discovery on every harness HTTPX client (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, and related environment settings) so an accepted loopback URL cannot be routed through an unrelated proxy. Preserve an injectable mock transport for offline tests; do not make live calls in this PR.
9. Provide an offline receipt builder and `score-admission` CLI command for frozen batch artifacts. It computes the raw artifact SHA-256 and a canonical digest over ordered call IDs and body hashes, emits a versioned receipt and reusable manifest binding, and writes atomically outside the repo without overwrite. Add an optional `score_context_admission` field to frozen manifests only when supplied, so existing manifest hashes remain stable. Pin the accepted Ollama source commit/file hashes in reviewed code and compare them with the receipt; do not fetch source at runner time.

   Define the ordered request-set digest as SHA-256 of `run_manifest.canonical_json` over the ordered list `[{'call_id': id, 'request_sha256': sha256(request_json.encode('utf-8'))}, ...]`. `canonical_json` is compact, key-sorted, UTF-8 JSON with `ensure_ascii=False`, separators `(',', ':')`, and no trailing newline; list order is the frozen batch order. The manifest binding includes receipt path, raw receipt-file SHA-256, canonical receipt self-hash, absolute request-artifact path, raw request-artifact SHA-256, request-set digest and approved JIT SHA-256. The runtime validator reads that exact request artifact before the ledger, checks its raw hash and parsed ordered `requests` against the submitted batch IDs/body strings/body hashes, then recomputes the canonical request-set digest. Both artifact paths must resolve outside the repository. The receipt contains the same request/JIT values, but no final-manifest hash; thus the frozen manifest links to the receipt in one direction without a hash cycle. The receipt self-hash uses the same canonical JSON bytes with its own `receipt_sha256` field omitted; the outer receipt hash covers the exact saved bytes.

## Out of scope

- No production simulation, Django model, migration, decision packet, option generation, evidence projection, communication behavior or roadmap-stage implementation.
- No Run 5 retry/advance, source database reads or writes, API initialization, provider readiness probes, Ollama calls, model load/unload or shared setting changes in this PR.
- No selector/rubric/context/fixture tuning and no target answer (read, eat, defer or otherwise).
- No hosted fallback, retry behavior, batch-size expansion or change to the existing 14-call JIT22 Score cap.
- No results or development receipt committed to the repository.

## Acceptance criteria

- The exact source files restored from the research branch are identified in the PR diff and are consistent with current main; no accommodation or unrelated behavior files are included.
- Exact admission recomputes from submitted bytes and rejects a modified request body/hash, tokenizer hash, source binding, receipt row count, supported set size, or profile before opening the ledger or making a provider call.
- A request whose exact rows fit within the ceilings is admitted even when its conservative byte upper bound exceeds the ceiling, while the byte values remain visible as diagnostics.
- An exact row count or request-sum count of 16,384 is rejected for the corresponding limit reason. Every supported packing size must satisfy both the per-row ceiling and the summed-request ceiling.
- Receipt output is atomically installed without replacement. Concurrent builders targeting one receipt path cannot overwrite one another, and a deterministic race test covers the conflict.
- The offline builder binds the absolute raw request artifact path and hash, recomputable ordered request-set digest, per-call hashes, exact packing results, pinned profile/tokenizer/runtime/source metadata and the manifest binding. The validator reads and verifies the bound raw request file, compares its ordered parsed requests with submitted bodies and hashes, recomputes the ordered digest and every exact token row/sum before ledger access; source pins are checked against fixed reviewed constants with no runtime network access.
- Tests reproduce the ordered request-set digest independently from the frozen batch order, verify the raw request artifact byte hash and exact parsed batch binding, verify the manifest-to-receipt hashes without a cycle, and prove a manifest frozen without the optional binding omits the field and retains the legacy canonical hash contract.
- Existing v1 byte receipts remain recognizable and cannot authorize exact-token admission.
- A negative test is mutation-proved: deliberately weaken one exact limit or binding, run the focused case to confirm it fails for the intended reason, restore the implementation and show the focused suite passing. Do not leave the deliberate mutation in the branch.
- The runner accepts the pinned direct local endpoint `http://127.0.0.1:11434` and rejects `http://127.0.0.1:11537` and all non-loopback/malformed URL variants (scheme, alternate host/IP, port, credentials, path/root slash, query, fragment) before reading request artifacts, opening the attempt ledger or making a request. The rejection matrix exercises the public runner boundary with unreadable artifact/ledger sentinels and proves the endpoint error occurs first.
- All harness clients set `trust_env=False`. A focused offline transport test sets ambient proxy variables to a local trap and proves an explicitly accepted loopback target uses the injected direct transport without connecting to the trap; the test performs no external/provider call.
- No request or evidence content is printed by validation failures. No test asserts only current code shape or an outcome that multiple paths could produce.
- A fresh independent plan review passes before implementation; a fresh independent exact-tree review and required checks pass before PR merge. Do not run the full gate locally; report unavailable required checks honestly.

## Execution sequence and gates

1. **Plan/base gate:** read the current main invariants, feature map, roadmap, relevant tool conventions and source package. Confirm latest main SHA and verify this isolated worktree contains only the enumerated JIT25 work-in-progress files, with no unrelated/user changes. Recompute source and destination hashes for all 12 files; inspect the exact-token constants diff. Obtain independent review of this exact plan and file manifest before making further code changes. If main advances first, refresh to that head and re-review.
2. **Source/contract gate:** independently reproduce the JIT23 offline token calculation against the exact frozen request artifact without opening Run 5 or emitting packet contents. Pin exact Ollama v0.40.21 commit object and native source hashes. Stop if source semantics or the pinned local tokenizer/profile cannot be reproduced.
3. **Implementation gate:** after this exact plan revision passes review, continue from the enumerated and source-hash-checked WIP already in this checkout; do not recopy files. Adapt only demonstrated current-main incompatibilities. Implement the exact receipt/recomputation contract; keep the behavioral scope limited to evaluation tooling.
4. **Focused validation:** run the harness’s existing focused suite plus the exact admission cases above. Demonstrate one intended negative failure through a temporary mutation, restore it, then rerun the focused suite. Preserve terminal results only as review evidence outside the repository; commit tests, not result receipts. Do not run the full local gate.
5. **PR gate:** inspect exact diff for unrelated files and secret/person data. Obtain fresh independent exact-head review and all required checks before merging a focused draft PR to `main`. Fix findings, refresh/review as needed, and keep the source spike branch and its dirty work untouched.
6. **Study gate after merge:** freeze a new JIT22 Score manifest against the merged code, bind its exact-token receipt and request artifact, and obtain independent exact-package review. Recheck provider profile, GPU and coordination cards immediately before any calls. If approved, run only the local d1 Score cap with no fallback/retry; independently review outputs before a separate Choice package gate. No larger study is authorized by this PR.

## Evidence and limits

The independently reviewed JIT23 offline diagnostic evaluated 14 frozen Score requests across 15 supported packing sizes. Maximum summed request usage was 7,085 tokens and maximum row usage was 5,218, under 16,383; conservative byte bounds reached 28,510 bytes per request and 21,172 bytes per row, so the byte-only guard rejects these exact-token-fitting requests. Live server usage has not been observed. The diagnostic's script ran before exact-script review; that procedural miss is retained and the later independent reproduction does not grant provider authorization.

Run 5 is preserved at its initial sim-64800 boundary after a local context-limit failure and a no-credential Jev fallback failure. This JIT does not inspect or retry it. Exact local token accounting is an admission calculation, not proof of server behavior, decision quality, semantic correctness or a population effect.

## Refreshed source-file checksum inventory

Computed after fast-forwarding this branch to `main@22dc4a36ea0224da417dfbae8c81be74c60347bc`. The following SHA-256 values identify the exact files on preserved source commit `b5c1ce28fe274cc5435114b53af3aa41ec2efc99` before adaptation. Eleven destination files match byte-for-byte. `context_admission.py` was deliberately adapted in this PR worktree only: its destination currently adds the exact-token profile constants/imports, while its source SHA remains the value below. The source worktree and branch are unchanged.

| Source file | SHA-256 |
|---|---|
| `tools/memory_eval/__init__.py` | `e82745b60cf761483fb46a43d2460720f2858dc1f785facd29a0c5854cb4ba7c` |
| `tools/memory_eval/cli.py` | `7930a5e46adc92781be6651e9f37ecf596f641f6c37f4d5e414ff339f16567cd` |
| `tools/memory_eval/context_admission.py` | `9804dd806811679fe72c53b7e834c0e5644197cb5428ef4e4bb81001389d6eef` |
| `tools/memory_eval/contracts.py` | `7e647d7eb73174b4599a921cb42bfacdbf7646801cf23e709f9640021a38200b` |
| `tools/memory_eval/packets.py` | `4dc4cfc0a2d8bd9f3d6f1179c32eaee0a6b90ca78652579ba958973ed5cd5176` |
| `tools/memory_eval/run_manifest.py` | `2ca469f128a7ca3df7a8a8b2358a153d1c2c25823967107364d73e4bcef6a1f0` |
| `tools/memory_eval/runner.py` | `e406f1ace5bd01753e6acc49ec12be080c413d04b5eb9241afb9b4a795e6e629` |
| `tools/memory_eval/scoring.py` | `07bdd060707e925f6f9e71fc186c66117d3f80b03b45910e741b683e7fbc18e6` |
| `tools/memory_eval/selectors.py` | `adf858ebba7e20dd587253737f13703d810e9df340cc926b788de2ddc9c99cf9` |
| `tools/memory_eval/token_costs.py` | `1293f2e00cc7a92b451ca71c7af19fdd6ac45b6a4f27a05c541ddd129a464cd5` |
| `tools/memory_eval/README.md` | `27bb40a57b5e51b965d924b666e955f9c03f9f094226bf1343096b06356b251a` |
| `tools/test_memory_eval.py` | `6b37a9b198d0ac4832e6bfc34b3f0595503c5d7d4376e5206a005685f92cc7a0` |