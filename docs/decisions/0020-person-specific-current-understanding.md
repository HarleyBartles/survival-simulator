# ADR-0020: Derive person-specific current understanding from explicit evidence

- Status: Accepted
- Date: 2026-12-09
- Supersedes: None
- Amends: [ADR-0019](0019-time-bounded-person-evidence.md)
- Amended by: [ADR-0027](0027-event-scoped-personal-evidence-identity.md)

## Context

ADR-0019 establishes an owner-scoped evidence ledger bounded by `learned_at` at each simulation decision. Raw reports can repeat, conflict or be corrected. Showing the latest row as truth would conflate arrival order with source reliability, while retaining only raw rows leaves Jev and operators to infer what a person currently understands. A correction must change the person's current view without rewriting what they knew at earlier decisions.

The current v2 scenario generates `world/status` evidence for the closed road. It does not generate last-known-person-location claims or a valid expiry rule. The first implementation should therefore cover this real fact type and keep future identity/staleness semantics open.

## Options considered

- Treat the newest learned row as current truth. This is compact, but silently resolves conflicting sources by arrival order and can confuse the time a claim describes with the time it was learned.
- Adopt a general truth-maintenance or RDF/provenance engine. This supports richer inference and cascading retraction, but the current model has one declared current-claim policy and does not need that machinery yet.
- Keep source evidence immutable, explicitly link a correction to the exact evidence it supersedes, and derive a person-scoped claim projection using a declared fact policy. Preserve disagreement and source/time provenance; do not assign truth or numeric confidence.

## Decision

Keep `Evidence` as the source ledger. New corrective evidence references the exact earlier evidence record it supersedes, and must share its run, owner, subject kind, subject and predicate. The earlier record remains stored and any frozen packet remains unchanged. Corrections are visible only when the owner has learned them by the packet boundary.

The first declared policy is `world/status`, resolved by the latest effective time the person has evidence for. Keep every eligible source tied at that effective time. If they assert one value, the view is `consistent`; if they assert different values, it is `disputed` with all alternatives visible. An explicit correction removes only its targeted evidence from the current projection and marks a remaining replacement `corrected`. Older time-scoped claims remain in the evidence ledger and are not treated as contradictions to the latest status. These labels describe the person's sources, not world truth.

Retrieve the person's latest 30 raw evidence rows independently from current claims, so unrelated activity history cannot evict a still-current status. Retrieve current claims as a person/run/as-of scoped batch, ranking only evidence not superseded by a visible correction and preserving all reports tied at the latest effective time. Frozen decision packets contain both the bounded evidence and a bounded `known_understanding` projection; person detail shows each separately.

Do not expire the road status without a scenario rule. Do not apply source ranking, arrival-order conflict resolution, arbitrary confidence, or generic time-to-live. Staleness for last-known sightings and identity beliefs belongs to the encounter-grounded design in stage 2c.3. Keep the current Django/MySQL/Pydantic design; defer a graph store, RDF and general truth-maintenance package unless multiple policies, inference dependencies or retraction paths justify them.

## Consequences

- Claims are explainable through source and simulation-time references. Explicit correction revises later understanding while preserving prior evidence and frozen decisions.
- The database gains a restricted self-reference from corrective evidence to the evidence it supersedes. A single source record cannot be deleted while a correction points to it. Writes and projection enforce same-run and same-owner scope. Whole-run purge behavior remains subject to the run lifecycle's aggregate cleanup path.
- Packet schema changes and requires a contract-version increment. Previous packet/run compatibility is not supported during v2 iteration.
- A separate batched current-claim query adds bounded query work. The latest-30 raw evidence cap remains intact; performance and packet size must be measured as additional fact policies are introduced.
- The claim policy registry remains deliberately small. New current fact types must define temporal resolution, disagreement, correction and any justified freshness semantics before they are included.
