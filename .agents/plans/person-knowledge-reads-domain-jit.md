# Person knowledge read adapter domain JIT

## Authority and exact base

This just-in-time plan is for the active Session 4 people/history decomposition slice on the manager-owned rolling PR #360. The exact source base is PR #360 head `d5c3f0dc1c1bae4181af0a76a385e31dff460572`, based on main `a532f7ee73a948fc83c2aeb7ef3d65a41eef188c`. This base includes the housekeeping-owned room-visit projection move. The four commits since the prior `632f0bb4` base update other JIT custody/status wording only; source, callers, tests and the selected compatibility-import hunk are unchanged. Refresh this plan and the source/import map if the rolling head advances before the implementation candidate is frozen.

## Source map and boundary

At the exact base, `world/service_domains/person_knowledge_reads.py` contains six owner-scoped ORM/read-adapter helpers: `_knowledge`, `_knowledge_for_people`, `_current_evidence_for_people`, `_notice_interpretations_for_people`, `_validated_notice_interpretation`, and `_evidence_record`. The module reads Evidence and notice persistence, applies owner and logical-time filters, validates source-linked notice-read chains, and converts persistence rows into existing `world.knowledge` value contracts. This is a person-owned read responsibility and belongs beside the existing person detail projection at `world/people/knowledge_reads.py`.

`world/people/projections.py` directly imports `_knowledge` and `_current_evidence_for_people` from the service-domain module. Update that import to the new people-owned module. `world/services.py` imports all six helpers in its bottom compatibility block. Change only its source path and retain the exact exported names so existing service-body global lookups and callers continue to work. The services block is a distinct import hunk; Session 2 confirms the hunk is unclaimed, while its active service edits remain confined to `_apply_boundary` co-allocation choice setup/branch and post-`DECISION_APPLIED` grant finalization.

`world/service_domains/tests/test_person_knowledge_reads.py` owns `NoticeInterpretationProjectionTests`, five behavior tests covering query batching, per-owner limits/privacy, source-chain validation, source-post text matching, and staff empty projections. Move the existing behavior suite to `world/people/tests/test_knowledge_reads.py` and update its direct helper import to the people-owned module. Keep `freeze_decisions` imported from `world.services` because that test exercises its integration contract. Existing `world/people/tests/test_person_detail.py` and `world/test_notice_distribution.py` imports from `world.services` remain valid compatibility consumers and need no edits.

## Scope

- Move the six existing helper implementations unchanged to `world/people/knowledge_reads.py`.
- Update the direct people-projection import and the legacy service compatibility import path.
- Move the existing notice interpretation test module to the People test package, retaining every assertion and test name.
- Keep type/value contracts and pure knowledge policy in `world.knowledge`; keep person-detail serialization in `world.people.projections`; keep decision orchestration and Run transaction ownership in `world.services`.
- Do not change routes, HTTP request/response behavior, query filters/order/limits, logical-time behavior, evidence validation, models, migrations, APIs, decision behavior, or provider behavior. Add no shape-only test and no test whose only assertion is that a file/import moved.

## Compatibility and invariants

- Preserve `world.services._knowledge`, `_knowledge_for_people`, `_current_evidence_for_people`, `_notice_interpretations_for_people`, `_validated_notice_interpretation`, and `_evidence_record` as the same callable implementations through the existing compatibility block.
- Preserve caller-owned person/run scoping, the latest-30 raw-evidence cap, current-claim correction filtering and effective-time ranking, notice interpretation ownership and source-chain validation, logical-time cutoffs, deterministic ordering, and batched query behavior.
- Preserve the existing `world.knowledge` types and policies. No change to `Evidence` schema, app registration, migrations, URLconf, routes, or API payloads.

## Validation and review

- Run the moved `NoticeInterpretationProjectionTests` and the affected person-detail/notice API behavior tests using the owner worktree's configured test setup.
- Run repository-required Django validation for the final Python source candidate. Run `manage.py check`, compileall, and diff-check; run Ruff on the moved module and changed imports and compare any `world/services.py` findings with the exact base.
- Scan tracked Python sources/tests to confirm there are no stale imports of `world.service_domains.person_knowledge_reads` and that all six historical `world.services` names remain available.
- Obtain fresh independent exact-plan review before source/test edits, then fresh exact-diff review on the final frozen implementation candidate. Fix findings and revalidate/re-review before handoff.

## Stop conditions

Stop and refresh review if the move requires changing owner/privacy rules, evidence policy, query semantics, service transaction/decision ownership, model/app registration, migrations, public APIs, or if the compatibility names cannot remain bound to the same implementations. Do not create a separate PR; hand off the reviewed owner commit for manager integration into rolling PR #360.

## Artifact custody

Keep this JIT through its completing rolling PR. The repository-wide decomposition plan remains active and mixed-scope. Keep the completed room-visit projection JIT tracked through PR #360, which contains both that JIT and its implementation; do not retire it before the completing PR is integrated.
