# Agent plans

The repository has one delivery roadmap: [`../roadmaps/version-two/roadmap.md`](../roadmaps/version-two/roadmap.md). All plan files live directly in this directory; do not create plan subfolders. Plans are bounded just-in-time specifications, not parallel roadmaps or a second status system.

Keep a plan here while its work is active, future, mixed-scope, or explicitly uncertain. Before execution, refresh it against the current source and assignment, and obtain the required review.

Older plans still present in the directory are cleanup candidates, not evidence of active work. Verify their delivery and any remaining scope against the current master roadmap, merged code and PR state before using or retiring them.

After a plan is fully delivered or explicitly abandoned:

1. Verify the outcome against merged code, tests, and the accepted decision record.
2. Promote durable product or architecture decisions to `docs/` or an accepted ADR; promote reusable research and measurement findings to `.agents/research/`; update the single master roadmap only when its sequence, dependency, or future-work disposition changed.
3. Remove the completed plan from the working tree once its durable value is represented. Git history is the provenance archive; do not keep completed plans as live-looking records or create duplicate archives by default.

Keep plans with remaining, conditional, mixed, or unresolved work until each part has a clear disposition. Do not retire a plan merely because one PR shipped if its stated scope is broader or it still carries an active dependency.
