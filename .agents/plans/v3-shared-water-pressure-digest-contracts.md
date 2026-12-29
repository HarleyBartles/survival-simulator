# V3 Shared Water, Pressure and Digest Contracts Plan

> **For agentic workers:** Use the native, session-owner execution lane: implement these bounded consolidations in this session, then obtain a fresh independent whole-change review.

**Goal:** Remove three evidenced v3 helper ownership seams without changing eligibility, packet meaning, stored digests, or action-time revalidation.

**Architecture:** Water owns its physical source setting and accessibility rules; person-scoped evidence selection remains in choice generation. A shared v3 pressure projection returns scenario definitions with the current person's persisted thresholds and growth rates. A shared canonical JSON digest preserves the existing presentation and belief byte contract. The decision-packet fingerprint remains distinct because it omits `request_id` and uses ASCII escaping.

**Execution Strategy:** `manual` - the helpers are small, but their callers cross choice, communication, water-execution and persisted presentation/belief paths; keep the contract and replacements coordinated.

## Scope and contracts

- A water source is physically eligible only when it offers `drink_water`, role access permits the person, and private guest rooms belong to that guest. Keep source knowledge owner-scoped in choices. Recheck physical eligibility when local drinking starts and when a travelled journey arrives.
- Pressure packet definitions begin from `PRESSURE_DEFINITIONS`; override hunger and fatigue only when both saved rate and tolerance exist, and override thirst only when a saved rate exists, using the existing tolerance fallback. Reception packets use the receptionist's profile.
- Canonical presentation/belief JSON digests keep sorted keys, compact separators, UTF-8 encoding with `ensure_ascii=False`, and all supplied keys including generated request IDs. Existing saved digests must remain byte-for-byte compatible.
- `world.decision_packet_fingerprint` has a different contract: it omits generated `request_id` and uses `ensure_ascii=True`. Keep it separate unless tests prove the semantic distinction can be represented without changing its output.
- Do not add generic eligibility registries, knowledge behavior, new pressure semantics, digest versioning, or migration/data changes.

## Review focus

- Private room ownership and role/activity gates are identical in choice generation, local drink start and travel arrival; owner-known source evidence remains a separate prerequisite.
- The receptionist response packet reflects her persisted pressure profile, not a guest's profile or global defaults.
- Moving the digest does not change any stored or compared presentation/input digest, and does not silently unify the distinct decision-packet fingerprint contract.

### Task 1: Move water-source physical eligibility into the water domain

**Files:** `world/v3/water.py`, `world/v3/choices.py`, water tests in `world/v3/tests.py`.

- [ ] Move the water-specific setting projection and physical accessibility rule to public water-owned helpers.
- [ ] Update choice generation and validation to use those helpers while retaining owner-scoped evidence filtering and route checks in choices.
- [ ] Keep local drink-start and travel-arrival revalidation in water execution, calling the same water-owned rule.
- [ ] Exercise local offering changes, private-room ownership, role access, owner knowledge and route revalidation with the existing focused water tests plus a direct helper test where current coverage has a real gap.

### Task 2: Share person-specific pressure-definition projection

**Files:** new `world/v3/pressure_definitions.py`, `world/v3/choices.py`, `world/v3/reception_communication.py`, and focused packet tests.

- [ ] Move the current person-profile projection to `pressure_definitions_for_person(person)` and replace private cross-module imports.
- [ ] Keep all existing packet producers' call coverage and add a reception-response assertion for the receptionist's own hunger, fatigue and thirst profile values.

### Task 3: Share the presentation/belief canonical JSON digest contract

**Files:** new `world/v3/fingerprints.py`, `world/v3/presentation.py`, `world/v3/beliefs.py`, digest-related tests.

- [ ] Add `canonical_json_digest(value)` with the current presentation serialization and SHA-256 behavior.
- [ ] Replace presentation's private `_packet_digest` and beliefs' duplicate digest calculation with the shared helper; update test consumers to use the shared contract.
- [ ] Add a stable digest assertion that covers key-order independence, UTF-8 Unicode and request-id inclusion. Leave `world.decision_packet_fingerprint` unchanged and document the distinct semantics in this plan.

### Task 4: Validate, review and integrate

- [ ] Run focused water, reception, presentation/belief and digest tests, Django checks and migration-state validation, then the full Django suite.
- [ ] Confirm no v3 runtime code imports the moved private water, pressure or packet-digest helpers.
- [ ] Confirm no ADR or feature-map change is needed for these behavior-preserving extractions; update the roadmap's active plan link.
- [ ] Obtain fresh independent exact-head review, pass all four required hosted checks, merge, fast-forward main, and verify root MCP status and Run inventory.

## Stop conditions

- Stop if the water helper would absorb owner knowledge, route feasibility, action choice or operation lifecycle.
- Stop if receptionist pressure projection needs different values or semantics from the shared person-specific projection.
- Stop if the current digest consumers require different serialized bytes; keep distinct helpers and document why rather than adding a broad configurable hashing framework.
