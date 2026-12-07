# Architecture Decision Records

This directory records durable decisions for Survival Simulator, including their context, alternatives and consequences. Records describe architectural choices; their status does not claim that the associated functionality is implemented. The design and implementation plan describe the first release's scope.

## Records

| ID | Decision | Status |
| --- | --- | --- |
| [0001](0001-use-a-django-react-and-mysql-stack.md) | Use Django, React and MySQL | Accepted |
| [0002](0002-use-jev-for-person-decisions.md) | Use Jev for person decisions within world rules | Accepted |
| [0003](0003-record-runs-for-replay-and-intervention.md) | Record runs for replay and intervention | Accepted |
| [0004](0004-direct-choices-and-evolving-relationship-weights.md) | Use direct Jev choices and evolve relationship importance from outcomes | Accepted |
| [0005](0005-seeded-family-identities-and-background.md) | Generate and record family identities and background | Accepted |

## Writing and changing decisions

Add a numbered Markdown record for a consequential decision that constrains architecture, interfaces or operations. Include its status, date, context, options, decision and consequences. Use the [template](template.md). A record is not an implementation checklist or test receipt.

When a decision changes, add a successor record that identifies what it supersedes; update the earlier record's status and link to the successor without rewriting the original reasoning. Update this index in the same change. Git history records implementation work.
