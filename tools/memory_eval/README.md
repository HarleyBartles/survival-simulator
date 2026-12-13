# Memory evaluation harness

This package compares experimental memory selectors against frozen v2 decisions. It does not change production selection or simulation behavior.

Imports and offline commands do not initialize Django, access the network, or write files. The local runners are explicit and require a loopback provider URL plus a scratch output directory.

## Case contract

Artifacts use `artifact_version: 1`, a family/run/owner, `as_of`, exact ordered options, the complete owner-visible candidate universe (maximum 30), and a frozen `score_state`. Each observed candidate has a positive `evidence_id`; each constructed candidate has an immutable `synthetic_source_id`. Corrections use `correction_of_id` or `correction_of_synthetic_source_id`. A complete same-owner/run/fact correction component is atomic.

`known_evidence` receives the selected subset projected through production `project_knowledge`. `known_understanding` is always projected from the full eligible owner ledger through production `project_understanding`. These packet fields are kept distinct in the artifact and output.

## Offline workflow

```powershell
python -m tools.memory_eval.cli validate CASE.json
python -m tools.memory_eval.cli score-plan CASE.json --output Z:\_agent-scratch\...\score-plan.json
python -m tools.memory_eval.cli select CASE.json SCORES.json G-v1
python -m tools.memory_eval.cli score-admission FROZEN-REQUESTS.json --approved-jit-sha256 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef --receipt-output Z:\_agent-scratch\...\score-admission.json
```

## Communication-case acquisition

`python -m tools.memory_eval.acquire_communication_cases` has a plan-only default. Its explicit `--execute`
mode creates at most four opt-in Stage 6a runs from the fixed seed list, uses a
scripted manager setup choice and a fixed notice-text fixture, and stops before
resolving each target guest choice. Acquisition sends no d1 or Qwen requests.
It verifies MySQL database identity, loopback host/port and current migrations,
and refuses to run if the named acquisition database already contains runs.
Raw packets and owner ledgers are written to the external scratch directory;
the hidden scenario event timeline is written separately for mechanical audit.

Review the JIT plan and exact acquisition script/source hashes before using
`--execute`. Run it as a module (do not invoke the file path directly, because
the package's `selectors.py` would shadow Python's standard-library module).
Configure the dedicated `knowledge_communication_spike_20261212`
database at `127.0.0.1:33350` and apply its migrations first. Do not point this
runner at the app database or a shared development run.

If a reviewed acquisition attempt stops because of a runner defect, preserve its
artifacts. Resume is a separate reviewed mode using
`--resume-existing --resume-manifest <prior-manifest>` and a new empty output
directory, plus the pinned runner-stop audit receipt via
`--resume-audit <runner-stop-audit.json>`. It accepts only the exact four prior run IDs/seeds and does not call
`create_run`; it refuses extra, incompatible, pending-boundary or already-posted
runs. Do not use resume mode until its JIT recovery plan and exact script pass
independent review.

If a reviewed resume itself stops after advancing runs, preserve both attempts
and do not reuse either output directory. A separately reviewed
`--continue-interrupted --state-checkpoint <receipt> --state-checkpoint-sha256
<hash>` mode can continue only the four existing runs whose exact current state,
code/database identity and preserved output hashes match that read-only receipt.
This mode uses a new empty output directory, at most 2,048 new advances, 64
retry-boundary resolutions and 64 consecutive no-time advances per run, the
existing 26-hour horizon and one shared 29-minute deadline. It stops a run that
keeps producing decision boundaries without simulated-time progress. A provider, decision or case-projection exception stops the
whole stage before the next seed and marks the attempt invalid. It does not
create runs, bypass claim leases, invoke a model provider or resolve the target
choice. It is not a generic recovery command; review the JIT and exact script
against the current receipt before use.

The selector constructs a production-tokenizer cost manifest against the empty-evidence baseline with full owner understanding retained. It measures each tentative selected subset with the production packet builder and hashes every tested subset. The local runners are library entry points in `tools.memory_eval.runner`; the only accepted Score endpoint is explicitly supplied as `http://127.0.0.1:11434`.

Before a native d1 Score stage can open its attempt ledger or send a request, it verifies an exact-token receipt against the raw frozen request-artifact bytes, ordered call IDs and body hashes, pinned model profile, tokenizer file/version and the reviewed Ollama source commit/file hashes. It then recomputes every row and request-sum count for all supported d1 set sizes (2 through 16). UTF-8 byte bounds remain diagnostic values and are not used as exact-token admission. The checked ceiling is 16,383 input tokens per row and per request sum. Receipt creation and validation are offline; exact local counts do not establish that a live server will accept a request or report identical usage. Live `d1:3b` digest, server version, System One template and context are still checked before the first Score POST. The runners keep exact request/response transcripts in the provided scratch directory, reject output paths inside the repository, record an attempt before sending, and never retry an attempted call. An ambiguous interrupted attempt requires a JIT decision before resuming untouched call IDs. All runner HTTP clients disable environment proxy discovery, and the harness rejects the private proxy endpoint at `127.0.0.1:11537`.

## Policies

- `D-v1`: fixed typed option-matching comparator.
- `S-v1`: record-first ranking with whole correction-component admission.
- `G-v1`: group-first ranking by maximum member score then newest member.
- `H-v1`: whole-group lexical-16 shortlist, then shared-score group ranking.
- `HR-v1`: H-v1 with a two-record correction reserve when either member scores at least 2.0.

Every bounded policy uses the same four-record and 1,500-token limits. The policy is experimental and must remain separately named from any future production selector.
