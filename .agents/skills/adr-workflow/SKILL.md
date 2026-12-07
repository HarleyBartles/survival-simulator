---
name: adr-workflow
description: Use when making, proposing, reviewing, or changing an architectural decision in Survival Simulator; choosing or changing the application stack, database, API or provider boundary, snapshot or context semantics, persistence and replay model, engine-versus-Jev responsibilities, privacy boundary, deployment or operations model; updating a design, implementation plan, roadmap, or ADR; deciding whether a choice belongs in an ADR; or responding to requests to keep ADRs current. Also use before merging code that makes a durable architectural choice. Do not use for routine implementation details, cosmetic changes, or unaccepted brainstorming that has no decision or tracking commitment.
---

# ADR workflow

## Purpose

Keep the accepted architecture decisions in `docs/decisions/` aligned with the implementation, design, implementation plan, README and roadmap. An ADR records why a durable direction was chosen; it is not a task list, feature specification, brainstorm transcript or development receipt.

## Start with the repository record

1. Read `docs/decisions/README.md` and `docs/decisions/template.md`.
2. Read the relevant accepted and proposed ADRs, then inspect the owning code, design/specification, plan, roadmap and current PR. Do not assume an ADR matches current code merely because its status says Accepted.
3. Identify whether the user has chosen a durable direction, is asking to explore options, or is asking to implement an already accepted decision. Keep these states distinct.

## Decide whether an ADR is warranted

Write or update an ADR when a decision will constrain future architecture, interfaces or operations: stack and datastore, provider contracts, snapshot/context versioning, persistence and replay, ownership of facts or behavior, privacy and knowledge boundaries, or service/deployment lifecycle.

Do not add an Accepted ADR for a possibility raised during brainstorming. Preserve an unresolved idea in the relevant design or roadmap only when it has a clear next question or evaluation; label it proposed or exploratory and do not imply implementation approval. A Proposed ADR is appropriate only when the alternatives and decision boundary are concrete and the unresolved decision needs durable tracking.

If an accepted ADR already makes the decision, do not duplicate it. Update the design or plan to reference it, and amend the ADR only when the accepted decision itself needs clarification. For a new complementary decision, create a new ADR and use `Amends`. When a chosen direction replaces an accepted decision, create a successor ADR with `Supersedes`, mark the earlier ADR Superseded, and preserve its original reasoning.

## Update records together

For a new durable decision, first check whether a matching Proposed ADR already exists. If the user accepts that same direction, update its status and decision text rather than creating a duplicate; preserve the unresolved alternatives and rationale where useful.

For a new durable decision:

1. Add the next sequential `NNNN-title.md` using the template.
2. Record status, date, superseded/amended ADRs, context, realistic alternatives and trade-offs, the chosen direction and its boundaries, and resulting benefits and costs.
3. Update `docs/decisions/README.md` in the same change. If superseding a record, update its status and successor link there and in the earlier ADR without rewriting its original rationale.
4. Update each affected companion document only when the decision changes what that document owns: the design/specification for behavior and boundaries, the implementation plan for executable work and verification, the roadmap for sequencing/status or an explicit future evaluation, and the README for current user-facing setup or operation. Do not churn unrelated documents or copy the full ADR into each one.
5. Review the code and tests against the decision, run the requested focused checks, and keep the ADR status truthful. A Proposed decision stays Proposed until accepted; implementation does not silently convert unresolved brainstorming into architecture.

Keep closeout in the same PR when code implements a durable choice. Time pressure can shorten prose, but does not remove a necessary ADR, index update, successor link or alignment with the owning design and plan. If an unrelated proposal is still unsettled, keep it out of the implementation scope and record only an explicitly requested roadmap/design checkpoint.

## Which document owns what

| Document | Owns |
| --- | --- |
| ADR | Durable choice, rationale, alternatives, boundaries and consequences |
| Spec/design | Product behavior, domain rules, state and information boundaries, open design questions |
| Implementation plan | Concrete files, tasks, migration/cutover sequence, tests and gates |
| Roadmap | Dependency order, status and future research or evaluation checkpoints |
| README | Current setup, operation and user-facing implementation summary |

## Review before handoff

- The decision has explicit user acceptance or is visibly marked Proposed.
- The ADR is the next sequential record and follows the repository template.
- Existing decisions were checked for overlap; any replaced decision has a successor link and Superseded status.
- The ADR index and all affected design/plan/roadmap/README references agree with the actual state.
- Future ideas are not presented as accepted architecture, and implementation details are not misplaced in the ADR.
