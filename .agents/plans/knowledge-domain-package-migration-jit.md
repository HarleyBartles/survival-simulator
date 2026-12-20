# Knowledge domain package migration JIT

## Authority and exact source

This JIT is refreshed on owner branch `codex/s4-knowledge-domain-package` at exact manager integration head `776dea759cdc09f8450951b04126175ad10abb06`. The current merged `main` base remains `24f22bd1ce7190bb258e6068c2951d96e681beec`; PR #363 is the rolling accumulation target, and the manager owns its branch and integration. The previous person-detail history batch is present at this base.

## Source map and domain boundary

The knowledge domain contracts and pure semantics are currently split between `world/knowledge.py` (161 lines) and `world/knowledge_projection.py` (83 lines). `world/people/knowledge_reads.py` owns owner-scoped Evidence and notice-interpretation ORM reads (247 lines); the current repository decomposition plan explicitly keeps those read adapters under People. Person-detail composition now lives in `world/people/projections.py` and calls the people-owned read adapters.

Move only the contracts and pure projections into `world/knowledge/contracts.py` and `world/knowledge/projections.py`. Keep `world/knowledge/__init__.py` inert apart from explicit contract/enum exports required by existing `from world.knowledge import ...` consumers. Keep `world/knowledge_projection.py` as a compatibility facade for its current import path. Leave `world/people/knowledge_reads.py`, its test module, the People projection's read imports and the existing `world.services` compatibility exports in their current ownership. Update direct pure-projection imports in `world/rules.py` and `world/people/projections.py` to the new knowledge package. Do not move broad rules or person-detail integration tests.

Existing consumers of `world.knowledge` continue through the package initializer. The owner-scoped read adapters remain distinct in `world.people`, as assigned by the current decomposition plan. Do not change model/app labels, edit migrations, alter public JSON, or change query behavior. This creates a Python domain package within the existing `world` Django app, not a new Django app.

## Behavior and compatibility invariants

- Preserve exact owner, Run and simulation-time (`learned_at <= as_of`) scoping, caps, ranking, correction visibility, source/event mapping and ordering for evidence and notice interpretation.
- Preserve `EvidenceKind`, predicates, subject kinds, declared claim policy, all Pydantic model schemas, validation and serialized values.
- Preserve current-understanding resolution: keep all latest-effective-time sources, distinguish consistent/disputed/corrected, and never infer world truth or add freshness rules.
- Preserve legacy import names through `world.knowledge`, `world.knowledge_projection`, `world.people.knowledge_reads` and `world.services`; avoid eager imports in package initialization that could create a models/read cycle.
- No API shape, persistence, migration, model behavior or decision-packet change. ADR-0019, ADR-0020 and ADR-0027 remain authoritative; this move does not add a general truth-maintenance or provenance framework.

## Validation and review

Run `world.test_rules.PersonalUnderstandingTests`, `world.people.tests.test_knowledge_reads.NoticeInterpretationProjectionTests`, `world.people.tests.test_person_detail.PersonDetailApiTests`, and focused Run projection/API tests that serialize evidence for people. Include import-compatibility coverage through `world.knowledge` and `world.knowledge_projection`, and run Django system checks. Compile and lint changed modules, run `git diff --check`, then obtain fresh exact-diff review of the final commit. Existing behavior tests are the contract evidence; do not add import-shape or source-layout change-detector tests.

## Delivery

Commit the JIT and source/test migration on this owner branch for manager integration into the rolling PR. Do not edit or push the manager-owned branch, or create a per-batch PR. Preserve historical import compatibility and the current knowledge/query contracts. Keep the broad People/history decomposition goal active.
