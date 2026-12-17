# `world/rules.py` knowledge projection extraction JIT

## Purpose and authority

This is a plan-only, behavior-preserving follow-up to the repository decomposition audit. It is grounded in exact current `main@43e31069401c23eb6448e3121fa24aee08ca1d2a` (2026-12-17). It authorizes no implementation, test behavior edits, database/API/Run/provider/model calls, or runtime/resource work. Implementation requires a separate assigned goal and a refresh against its exact base.

The parent audit remains at [repository-source-decomposition-plan.md](repository-source-decomposition-plan.md). The repository uses [Completed Artifact Custody](../contracts/standards-certification.md#completed-artifact-custody): retain both the parent and this child plan through the implementing PR; classify them again at the next substantive successor slice.

## Decision

There is one cohesive pure projection boundary worth a later implementation JIT: move `project_knowledge`, `project_understanding`, and their private scalar canonicalizer `json_value` from `world/rules.py` to a knowledge-projection module. Keep compatibility imports from `world.rules`, and leave all packet and option orchestration where it is.

Do not extract a `build_options` option family in this slice. At this base, `build_options` spans lines 550-1477 and assembles manager notice distribution, interruption and reception contexts, staff accommodation, meal-seat waiting, reachable location activities, notice-reading, staff and room-visit work, party-meal choices, and pressure deferral. Its output sequence follows these ordered phases, sorted inner collections, and list inputs; its terminal reception-wait filtering and singleton pressure-deferral rules depend on the complete option set. Pulling one family out safely needs a narrower provider/context contract and behavior/order proof. The current evidence does not justify choosing that interface or moving policy into `build_packet`.

The selected projection is independent of decision eligibility and ADR-0049 phase composition. It accepts owner-scoped evidence and a simulation-time boundary, applies current evidence/correction policy, and returns existing Pydantic projection values. It uses no ORM, transaction, Run mutation, or provider. Keep its resolution and visibility behavior unchanged.

## Source and ownership map

- `world/rules.py:393-403`, `project_knowledge`, validates evidence records, filters to the owner and `learned_at <= as_of`, excludes `notice_observation`, sorts by `(learned_at, source, subject_id, predicate)`, keeps the latest 30, and removes owner/evidence/correction identifiers from the returned `KnownEvidence` values.
- `world/rules.py:406-461`, `project_understanding`, filters by owner and learning time, orders records including `evidence_id`, removes sources superseded by explicit corrections, applies only declared `CLAIM_POLICIES` with `LATEST_EFFECTIVE_TIME`, retains simultaneous conflicts as disputed, and preserves contributing source citations.
- `world/rules.py:464-466`, `json_value`, serializes structured claim values with sorted keys and compact separators for stable conflict comparison.
- `world/rules.py:1480-1667`, `build_packet`, invokes both projections while constructing the owner packet. It separately validates packet contracts, builds the legacy option list, and in phase-aware mode derives an intention/action composition and frozen envelope. This orchestration and its ordering stay in `rules.py`.
- `world/services.py:112-113` imports `project_understanding` from `world.rules`; it also calls the same projection for a history/read response at line 9224. Preserve that compatibility path. `build_packet` must continue resolving the imported names through `world.rules`.
- `world/knowledge.py` owns `EvidenceRecord`, `EvidencePredicate`, `CLAIM_POLICIES`, `ClaimPredicate`, `ClaimResolution`, `EvidenceCitation`, `KnownEvidence`, `KnownUnderstanding`, and `UnderstandingStatus`. The proposed module should depend on these types and policies, not on service or persistence modules.
- `world/decision_composition.py` owns the generic registered candidate/action composition. `rules.py` registers domain data/providers in `DOMAIN_CATALOG` and its `_build_domain_catalog` section; do not move or alter those registrations, eligibility handlers, adapters, or compatibility option logic.

`rules.py` contains no database, transaction, lock, save/update, or random-state operations. Its projections are deterministic; the sort keys above, stable JSON encoding, the latest-30 bound, and the `sources[0]` representative when serialized values agree must remain unchanged. No option order is implicated by moving these projection functions alone, but the implementing diff must confirm that `build_options` is untouched.

## Compatibility and risk controls

The implementation target is `world/knowledge_projection.py` (or a name approved by a fresh implementation review). It will import the existing evidence types and claim policy from `world.knowledge`. `world.rules` will import/re-export the three existing names so current imports and packet construction keep working. `world.services` callers and `world.test_rules` imports remain unchanged.

No new generic projection framework, policy registration layer, schema field, serialized value, provider contract, or ADR change is needed. ADR-0049 remains controlling: registered domain providers own candidate eligibility; the central phase composer remains generic. This move affects neither candidate creation nor intention/action phases. ADR-0018's supplied codex serialization remains unchanged.

The main risks are import cycles, changed boundary filtering, correction/source ordering, and accidentally changing packet or history output. The module dependency must remain one-way (`knowledge_projection` to `knowledge`); `rules` may depend on both. If another consumer requires importing the new module from `knowledge.py`, or the move requires changing claim/evidence semantics, stop and obtain design review before implementation.

## Existing behavior coverage and implementation validation

Current falsifiable coverage exists in `world/test_rules.py`:

- `NoticeInterpretationOptionIsolationTests.test_notice_projection_reaches_packet_without_changing_eligible_options` verifies packet delivery and that notice projection does not alter eligible options.
- `PersonalUnderstandingTests` covers same-value source combination, simultaneous conflict, latest effective status, future-learned evidence, explicit correction, correction chains, absence of undeclared freshness, and undeclared facts remaining only in the evidence ledger.
- `world/test_rules.py` also verifies owner-filtered evidence and the 30-record projection bound in its knowledge projection tests.
- `world/test_api.py` covers the serialized owner-specific `known_understanding` projection for decision/history responses.

The implementation slice should first confirm the existing coverage against its exact base. Do not add a test solely to assert the new module or import shape. Preserve `world.rules` compatibility by exercising the existing imports/callers through the focused behavior suite. Run the focused `world.test_rules` projection/packet group and relevant API projection tests, then the repository-required backend suite and exact diff checks. If a real behavior-contract gap appears during the move, stop and propose the smallest falsifiable test before changing behavior.

Acceptance:

1. All three helpers reside in the knowledge-projection module with no semantic edits.
2. Existing imports from `world.rules` resolve to the same helper behavior; `world.services` does not need a caller change.
3. Existing projection, packet, and API behavior tests pass; serialized fields and ordering remain unchanged.
4. `build_options`, `build_packet` phase composition, domain catalog registration, provider calls, database writes, and transactions have no behavior or ownership changes.
5. Fresh exact-head review confirms the dependency direction and compatibility surface; hosted required checks pass.

## Reopen trigger for the broader option-provider audit

Reopen a separate `build_options` provider slice only when one identified option family has (a) a typed owner-scoped input context that is already available without new persistence or product semantics, (b) a distinct existing behavior test group that can assert its eligibility and negative cases, and (c) an extraction boundary that preserves the full option sequence and the shared terminal filtering/deferral behavior. Record the exact family, arguments, test class, and before/after ordered option IDs in that future JIT. If any criterion requires a new candidate/action contract or changes ADR-0049, return for design review instead of extending this JIT.
