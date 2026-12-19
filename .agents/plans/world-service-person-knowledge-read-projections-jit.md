# Person knowledge read projections extraction JIT

## Status, target base, and scope

This is a behavior-preserving implementation JIT for one persistence-backed people/knowledge projection family. The repository-wide inventory remains the 2026-12-19 audit against `main@353674406c05616a59d072d11ce016cc87655b20`; this slice targets the manager's shared integration branch at exact `codex/repo-decomposition-integration@c54e03bf4056caeedaf4ad11c70672cbad9ff3b4`. That base includes the scenario roster extraction, the refreshed source inventory, Session 3's staff-work payload module, and Session 1's scenario bootstrap event assembler. The parent is [repository-source-decomposition-plan.md](repository-source-decomposition-plan.md).

This JIT covers only the ORM-backed owner-scoped evidence and notice-interpretation read helpers named below. It changes no simulation behavior, evidence rows, schema, HTTP routes, response keys, packet fields, query semantics, API errors, provider/model behavior, RunRuntime ownership, or transaction boundaries. It does not authorize study execution, live Runs, or provider/model calls.

The prior exact-plan review was on 6f26c67f and does not carry forward. Session 3's mapper extraction is now integrated. The refreshed plan targets exact integration head c54e03bf. Session 3 has identified a provisional top-level `world.services` import hunk near `world.provider_attempt_history` for the four advance-provider-work helpers, now in `world/advance_provider_work.py`. This slice will instead add a separate compatibility import at the existing module tail, after the staff-work and person-history exports; do not reorder, combine, or edit either neighboring block. Session 1's event-assembly commit changes scenario/bootstrap files only; it does not change the selected read-helper contracts. Confirm import separation with the manager and Session 3's lifecycle/decision audit before source edits. Do not edit source or tests until the refreshed exact-plan review passes and import-hunk ownership is explicit.

## Custody and completed boundaries

Keep the repository-wide parent plan. It covers mixed, incomplete service, model, frontend, tooling and test decomposition.

PR #317's person-history payload helpers already live in `world/person_history_payloads.py` and are re-exported by `world.services`. PR #325's pure `project_knowledge` and `project_understanding` functions already live in `world/knowledge_projection.py` and remain re-exported by `world.rules`. Those completed child JITs were retired at integration commit 6f26c67f; do not recreate or combine their pure/presentation scopes here.

## Source responsibility and dependency map

The selected source is a set of read-only helpers in `world/services.py`:

- `_knowledge(person, as_of)` reads at most 30 rows for one owner and converts them to `EvidenceRecord` values in chronological order.
- `_knowledge_for_people(run, people, as_of)` performs one owner-partitioned window query, filters by logical `learned_at`, and returns each owner's newest 30 records in chronological order.
- `_current_evidence_for_people(run, people, as_of)` returns all non-superseded `world/status` evidence tied at the latest effective time for each owner/fact, considering only corrections learned by the requested boundary.
- `_evidence_record(owner_code, item)` preserves source-event sequence and correction provenance, and rejects a correction whose target differs in run, owner, subject kind, subject code, or predicate.
- `_notice_interpretations_for_people(run, people, as_of)` pages per-owner candidates, validates the complete same-owner read/post chain, drops malformed, failed, invalid, and future evidence, and returns at most 30 valid guest beliefs.
- `_validated_notice_interpretation(...)` validates the read event, owner, time, reception location, board identity, post chronology, typed or legacy post shape, and redaction of notice text from the event payload.

The new persistence-specific module is `world/service_domains/person_knowledge_reads.py`, with a small `world/service_domains/__init__.py`. It may depend on Django ORM expressions, `world.models`, `world.knowledge`, and the existing notice/catalog identifiers in `world.codex`. It must not import `world.services`, `world.rules`, API views, providers, or the simulation engine. Keep the dependency direction one-way: service orchestration calls the read module; the read module does not call back into orchestration. `world.staff_work_payloads` now owns the two staff mapper bodies, and `world.services` imports/re-exports those names in a trailing compatibility block. This slice must not move or rewrite that body or import block. Once the two neighboring compatibility imports are confirmed unchanged, add the six read-helper exports as a separate import after the existing bottom compatibility exports. Existing in-module callers can continue resolving those module globals after import completes.

Preserve the legacy `world.services` lookup names by importing/re-exporting the moved helpers from its compatibility surface. Existing tests import these functions from `world.services`, and current production callers resolve them there. Static patch-target search on this exact source found no `patch("world.services.<moved helper>")` use. Keep caller expressions and monkeypatch lookup in `world.services` unchanged so call-site patches to the batch helpers continue to work.

Current caller ownership remains in place:

- `freeze_decisions` owns the existing atomic Run lock and calls the batch evidence and notice readers while assembling decision inputs. Keep packet assembly and transaction ownership in `world.services`.
- `serialize_person` owns the person-detail API aggregation and calls the raw evidence and current-claim readers before rendering existing JSON fields.
- A reception completion path reads a staff member's current evidence before composing its existing response. Preserve its current Run/Boundary transaction and lock context.
- `world.views` remains the HTTP boundary; `world.history_views` and `world/person_history_payloads.py` remain the history response boundary.

Do not move `serialize_run`, `serialize_person`, `freeze_decisions`, views, or history payload renderers in this slice. Do not move `_water_source_contexts_for_people`; it combines evidence with route and source-capability policy. Do not move `_notice_observations_for_people` or `_notice_audience_allows_owner`: the observation reader validates physical exposure provenance, and the audience helper is also used by notice persistence writers. Do not move any `_record_*`, `_persist_*`, or other writer. Do not touch Session 3's `_staff_task_payload` and `_staff_work_offer_payload` pair.

## Contracts to preserve

- **Owner privacy:** results are keyed only by requested person codes, each evidence row remains tied to its own owner, and staff receive no guest notice beliefs. No person's evidence, names, or private notice text may enter another person's projection.
- **Knowledge time:** every query respects `learned_at <= as_of`; preserve `effective_at` independently. Current claims consider only visible corrections and preserve all sources tied at the latest effective time.
- **Bounded evidence:** raw evidence remains capped at 30 per owner and is ordered as it is today. Notice belief retrieval must retain per-owner paging, invalid-candidate filtering before the 30-valid-item cap, descending read-event sequence ordering, and the existing older-item flag.
- **Causal/source provenance:** keep `Evidence.event`, corrected evidence, source-event sequence and notice read/post sequence checks intact. A stale or unrelated post/read chain remains excluded.
- **Query behavior:** preserve the one-query batch contract for `_knowledge_for_people` and `_current_evidence_for_people`, and the bounded owner-count scaling contract for notice interpretation pages.
- **Transactions and writes:** the moved module is read-only and opens no transaction. Do not wrap, relocate, or reorder any caller transaction, Run lock, boundary commit, event write, or provider attempt.
- **Compatibility:** `world.services` remains the same import and call surface. Public response keys, packet fields, ordering, serialized models, error behavior, and pagination are unchanged.

The governing accepted contracts are ADR-0019 (owner-scoped simulation knowledge time), ADR-0020 (explicit current understanding and corrections), ADR-0027 (event-scoped evidence identity), ADR-0048 (source-linked bounded history), ADR-0013 (detached projections from exclusively owned Run state), ADR-0018 (typed shared catalog/API values), and ADR-0049 (decision phase composition). This is structural only and requires no ADR or feature-map change.

## Existing behavior coverage and validation

No new test is selected: the move changes no behavior, and existing tests exercise the actual data/privacy/query contracts through the `world.services` compatibility imports. Do not add a module/import-shape test or a test that only pins file layout.

Relevant existing behavior coverage on this base includes:

- `world.test_api.HotelRunApiTests.test_candidate_evidence_batch_is_owner_scoped_time_bounded_and_capped`: one query, per-owner cap, chronological ordering, and future-evidence exclusion.
- `world.test_api.HotelRunApiTests.test_current_claim_batch_is_one_owner_scoped_as_of_query`: one query, owner scoping, and as-of bound.
- Person-detail tests for disputed claims, visible corrections without mutation of frozen packets, source-event provenance, and exclusion of future-learned evidence.
- `world.test_api.NoticeInterpretationProjectionTests`: query growth across 2/8 owners, valid-belief cap, guest-only visibility, malformed/wrong-reader/failed/future evidence rejection, and source-post text validation.
- `world.test_notice_distribution` and `world.test_services` exercise physical notice observation and evidence use. Their writer and observation helper code is excluded; retain them as compatibility coverage only where the moved batch reader is reached.

For the implementation, run the focused existing projection/notice tests on the exact post-Session-3 integration head, then the repository's required Django validation. The current repository contributor entrypoint says the pre-commit hook runs the full gate; use it rather than starting a separate full local gate. Run `git diff --check`, inspect import cycles and the exact service/test diff, and obtain a fresh independent exact-diff review before handing commit(s) to the manager. The manager owns consolidation on `codex/repo-decomposition-integration` and the combined PR checks.

## Stop conditions and acceptance

Stop and return to the manager if the extraction requires a service-module cycle, moving ORM query construction into callers, changing query count/order/limits, changing correction or notice validation, adding a persistence/API/schema contract, changing transaction/lock ownership, or editing the staff-work mapper pair. Do not broaden the slice to whole serializers or notice writers to make the module larger.

Acceptance:

1. The six named helpers move unchanged into `world/service_domains/person_knowledge_reads.py` and the package has no dependency on `world.services`.
2. Existing `world.services` imports and in-module callers continue to resolve the same helper names.
3. Existing behavior tests listed above pass on the refreshed exact integration head, including query-count and owner-privacy assertions.
4. Review confirms no change to API/packet shapes, event/evidence rows, transaction and lock scope, provider behavior, schema, routes, or migration graph.
5. A fresh exact-diff review passes, and the reviewed commit is handed to the manager for consolidation. No separate PR to main is created.

