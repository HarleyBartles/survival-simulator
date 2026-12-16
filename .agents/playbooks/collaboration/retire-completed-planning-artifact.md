# Retire a completed planning artifact

## Use when

An audit or merge confirms that a plan, specification, checkpoint or roadmap is complete, superseded or no longer useful as live repository guidance.

## Compose

- Manager procedure: [manager-loop skill](../../skills/manager-loop/SKILL.md).
- Canonical policy: [session goals and ownership](../../docs/collaboration/session-goals-and-ownership.md) and the current repository roadmap/feature map.
- Environment capability: when available, use the environment-provided completed-planning-artifact custody skill; do not assume it exists in every clone.
- Live truth: full artifact content, current source, merged PR/main, inbound links, roadmap rows and active owner plans.

## Steps

1. Read the artifact in full and classify its status from current repository evidence, not its filename or a completion marker. Confirm whether any deliverable, decision, unresolved work or useful context remains.
2. Search for inbound links and duplicate claims. Separate durable decisions, current/future executable work, historical research and completed procedural detail.
3. Promote remaining durable scope to its canonical owner: roadmap, feature map, ADR, invariant, or a still-active plan. Keep links and ownership clear. Do not move operational receipts into product documentation.
4. Recheck all linked plans, PRs and the current main revision. Preserve artifacts that are mixed, active, uncertain or needed as a source record.
5. For a confirmed completed artifact, remove it from the live repo or move it to the established archival location in the same focused PR as the promoted durable content. Update indexes and links; do not leave dead or misleading references.
6. Run local Markdown link checks and an exact diff review. Report the artifact inventory, promotions, retirements, preserved uncertainties and evidence.

## Stop condition

Retire only when durable content has an explicit canonical home and no live plan depends on the artifact. If its status or remaining value is uncertain, preserve it and record the exact evidence needed to resolve it.
