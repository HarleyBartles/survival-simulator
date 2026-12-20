# Retire a completed planning artifact

## Use when

An audit or merge confirms that a plan, specification, checkpoint or roadmap is complete, superseded or no longer useful as live repository guidance.

## Compose

- Manager procedure: [manager-loop skill](../../skills/manager-loop/SKILL.md).
- Canonical policy: [session goals and ownership](../../docs/collaboration/session-goals-and-ownership.md) and the current repository roadmap/feature map.
- Subscription and certification: [Completed Artifact Custody](../../contracts/standards-certification.md#completed-artifact-custody), pinned in [`operating-standards.json`](../../contracts/operating-standards.json). When available, also use the pinned `completing-planning-artifacts` skill.
- Live truth: full artifact content, current source, merged PR/main, inbound links, roadmap rows and active owner plans.

## Steps

1. In the completing slice, promote durable decisions and findings in the completing PR and keep the artifact tracked through merge. Do not retire a branch-only artifact.
2. At the first substantive commit of the successor slice, refresh from current `main` and read each in-scope artifact in full. Confirm the artifact and its promoted durable content are both present in that base. If either is missing, preserve the artifact and resolve the missing merge or promotion before retiring it. If no successor slice has started, a completed artifact may remain tracked without live authority.
3. Classify the whole scope from current repository evidence, not filename, age, status field or completion marker. Confirm remaining deliverables, decisions, unresolved work, dependencies and useful context.
4. Search for inbound links and duplicate claims. Separate durable decisions, current/future executable work, historical research and completed procedural detail. The successor slice performs retirement and link cleanup; it does not substitute unmerged promotion for the completing-slice work.
5. Recheck linked plans, PRs, roadmap rows and active owner plans. Preserve future, mixed, active, uncertain or useful source artifacts. Explicitly record abandonment before treating an artifact as complete.
6. For an eligible artifact, remove or move it to the established archive and update indexes and inbound links in the first substantive commit of the successor slice. For the current user-authorized plan backlog, the focused custody sweep may be a cleanup-only PR and is itself the successor slice. It must use a merged base containing the plan and promoted durable content, preserve unresolved scope, and pass the same independent review and hosted checks as other PRs.
7. Run local Markdown link checks and an exact diff review. Report the scoped inventory, promotions already present in the base, retirements, preserved future/mixed/uncertain items and evidence.

## Stop condition

Retire only when durable content has an explicit canonical home and no live plan depends on the artifact. If its status or remaining value is uncertain, preserve it and record the exact evidence needed to resolve it.
