# ADR-0018: Validate shared simulation vocabulary with Pydantic catalog models

- Status: Accepted
- Date: 2026-12-09
- Supersedes: None
- Amends: [ADR-0017](0017-structured-jev-state-and-grounded-option-criteria.md)

## Context

ADR-0017 established a structured Jev packet with canonical scale meanings, while explicitly leaving the full codex schema and eligibility model open. The initial v2 catalog had dictionary-shaped pressure, activity, setting, trait and condition definitions. Those definitions drive both engine choices and the information supplied to Jev, so misspelled identifiers or invalid ranges could silently remove choices or make the provider interpret a value differently from the engine.

The application already uses Pydantic to validate its packet boundary. A second schema or general-purpose rule engine would add another vocabulary and dependency before the model requires one.

## Options considered

- Keep dictionaries and validate identifiers and ranges in scattered functions. This is lightweight initially, but duplicates schema rules and makes it easier for the engine, packet and codex endpoint to diverge.
- Add a separate schema or rules package. This could offer broader modeling capabilities, but duplicates existing Pydantic validation and does not yet solve a demonstrated requirement that Pydantic cannot express.
- Define shared Pydantic catalog models and serialize the same validated definitions into engine packets and the codex endpoint. This centralizes structural and scalar validation using an existing dependency, while leaving semantic eligibility rules in explicit engine code.

## Decision

Use Pydantic models as the validated source for the initial pressure, activity, setting, trait and condition catalog definitions. Keep their stable identifiers in enums and use explicit bounded scalar types, endpoint meanings, time units, and signed activity effects. Serialize catalog values from the same model instances wherever they cross an API boundary.

Keep deterministic option eligibility in the engine: an activity must be declared at an offered location, supported by the actor's current pressure, permitted by role and party access, and reachable under the existing caller contract. Unknown catalog identifiers are configuration errors. Jev chooses only among those eligible options.

This decision covers the initial catalog and packet/API serialization. It does not settle a generic policy engine, dynamic facilities/resources, typed historical knowledge, activity/task lifecycle composition, or future migration away from Pydantic. Revisit the library choice if measured requirements show that it cannot express or validate the growing model efficiently.

## Consequences

Catalog ranges and identifiers fail at validation instead of disappearing as plausible but incomplete options. Jev and the codex endpoint receive definitions derived from the same validated data as engine eligibility. The existing dependency is reused without new package cost. Eligibility still requires explicit engine logic and behavioral tests; typed models do not prove that a concept is well-defined or that a choice is behaviorally appropriate. The provider contract version must change when supplied catalog meaning or shape changes.
