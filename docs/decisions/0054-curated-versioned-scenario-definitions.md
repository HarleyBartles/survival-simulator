# ADR-0054: Define curated, versioned simulation scenarios in code

- Status: Accepted
- Date: 2026-12-18
- Supersedes: None
- Amends: [ADR-0003](0003-record-runs-for-replay-and-intervention.md), [ADR-0018](0018-typed-codex-catalog.md), and [ADR-0051](0051-first-class-sandbox-settings.md)
- Amended by: [ADR-0085](0085-v3-seeded-thirst-profile-and-meal-hydration.md), [ADR-0086](0086-v3-guest-meal-opportunities.md), [ADR-0087](0087-v3-public-origin-guest-meal-journeys.md), [ADR-0088](0088-v3-staff-pre-hunger-meal-opportunities.md), [ADR-0089](0089-v3-seeded-guest-names.md), and [ADR-0090](0090-v3-seeded-staff-names.md)

## Context

Scenario selection currently uses stable string codes, hand-built setup metadata, and scenario-specific validation and construction branches. The codes include ordinary product setup, controlled experimental/study configurations, injected diagnostic cases, and profiler-only inputs. Treating every accepted code as an ordinary setup option makes the setup surface expose implementation fixtures and study arms. Persisting a seed alone also cannot identify a historical recipe after scenario or generation code changes.

The first release needs a small stable contract that supports repeatable product presets and later study composition without a database-authored language. It must preserve old scenario codes and generated historical state, keep typed Sandbox fields distinct, and ensure matched study arms can share random streams where their design requires it.

## Options considered

- Keep hand-built lists and scattered special cases. This avoids new abstractions now, but visibility and setup metadata can drift from accepted codes.
- Store scenario definitions in the database or add a generic factor language. This enables runtime authoring, but adds schema, validation, execution and compatibility machinery without a demonstrated product requirement.
- Use curated code-authored typed definitions with stable existing codes and explicit visibility. This reuses the existing validation stack, makes purpose explicit, and can be introduced before Run persistence changes.

## Decision

Define scenarios as curated, code-authored, immutable, versioned presets. Each definition uses an existing stable scenario code and declares only typed options it supports. Do not introduce a generic DSL, arbitrary composition, or executable scenario definitions loaded from the database.

Classify definitions by purpose and setup visibility. Ordinary setup shows product presets only. Study and fixture/diagnostic definitions remain available through their explicit existing tooling or creation paths but are hidden from ordinary setup. Preserve all existing scenario codes and the meaning of existing Runs.

Keep Sandbox settings as separately named typed Run inputs under ADR-0051; they are not scenario factors or a generic settings bag. Definition version identifies the recipe; bootstrap/generation ruleset version identifies the realization procedure. New v3 first-hotel Runs pin the recipe version in `scenario_manifest`. Historical Runs without evidence for a specific definition version must be displayed as unversioned, never assigned the current catalog version by inference.

Matched study arms share the common random streams required by their pairing design. Stream changes and study-arm persistence belong to separately reviewed generation/study work; this decision does not change current RNG behavior or authorize a study Run.

## Consequences

- Setup metadata and scenario purpose have one typed, reviewable source. The former v2 scenario-configuration endpoint has been removed; the v3 setup endpoint exposes the declared first-hotel identity and effective v3 settings.
- Existing codes, scenario construction and Run history remain compatible. New v3 `first_hotel` Runs pin their catalog definition version. Definition version `2` explicitly offers ordinary water in existing indoor locations and seeds each person's owner-scoped knowledge only for sources known to their role, linked to a baseline scenario event. Version `1` and unversioned Runs retain their existing behavior; catalog adoption does not reinterpret old Runs.
- Generation-stream changes, richer setup controls and study adoption remain sequenced follow-up work with their own JITs and behavior evidence.
- Pydantic validates structure, but existing domain validation and database constraints remain authoritative for scenario-specific invariants.
- Curated code authorship limits runtime flexibility. That is an intentional cost until a concrete product requirement justifies user-authored composition.
