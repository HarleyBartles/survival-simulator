# Provider fallback diagnostics

The local `SystemOneWithJevFallback` provider chain writes one bounded record
when it reaches the Jev provider stage after local System One attempts. The Jev
stage can fail while validating configuration or credentials before any
outbound hosted request is made. Records cover a completed Jev answer or a terminal
provider-chain failure. Local-only success, direct Jev calls, scripted
decisions and engine sole-option decisions do not write records.

## Location and retention

The ignored worktree-local file is:

```text
.local/diagnostics/provider-fallbacks.jsonl
```

It is created on the first recorded Jev-stage attempt only. Rotation retains a
current file up to 1 MiB and three numbered backups. Each compact JSON line is
limited to 8 KiB. Rotation may discard older entries. The standard rotating
handler is thread-safe for the documented one-Django-`runserver`-process-per-
worktree topology. Multiple Django processes sharing one worktree path are
unsupported because this rotation does not coordinate across processes.

The decision path formats a privacy-filtered record and submits it to a
single-process background writer. Its in-memory queue holds at most 64 records;
when full, a new diagnostic is dropped and a coalesced fixed generic warning is
emitted by the background worker. Provider answers do not wait for file I/O,
queue pressure, or warning-handler I/O.

## Inspecting records

From the repository root, run:

```powershell
python manage.py provider_fallback_diagnostics --limit 20
```

`--limit` accepts values from 1 through 100. The command reads only the local
file. It disables Django system and migration checks and does not open the
simulation database. An absent file prints an empty list.

Each record includes a schema version, UTC time, a short hash of the opaque
request identifier, simulation logical time, fallback cause category, ordered
provider attempts, allow-listed provider/model labels, bounded elapsed time and
token counts, winner or failure status, option count, and a generic selected
option category when one can be matched safely. Unknown/custom model names are
shown as `unknown`.

Records deliberately omit people and run identifiers, packet content, option
IDs/labels/reasons, prompt text, probabilities, raw error messages, credentials
and arbitrary provider response fields. Treat the file as local diagnostic
material and do not copy it into shared evidence without a separate privacy
review.

## Interpretation and limits

The record describes provider-chain completion only. It does not prove that the
answer was subsequently persisted, accepted by the engine, or applied as a
world outcome. A process crash before the append can lose queued records; an
overloaded queue can drop new records. Diagnostic I/O is best-effort and does
not alter a provider result. Use run and decision evidence separately when
diagnosing later persistence or simulation mechanics.
