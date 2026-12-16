# Stage 7 documentation closeout: repeated-input signal

**Goal:** Record the shipped scope and limits of the Stage 7 visible repeated-input signal in the live roadmap and feature map.

**Base:** `main@3d37ecbe4a5203f14e27a694c91c446937f62e05`, which includes merged PR #155 and its independently reviewed implementation.

**Scope:** Update only the Stage 7 row in `.agents/roadmaps/version-two/roadmap.md` and the Decision-loop observability row in `.agents/roadmaps/version-two/feature-map.md`. Preserve the broader Stage 7 work as pending. State that PR #155 surfaces a read-only exact-packet repeat signal for a current non-applied decision after the owner's prior applied decision at the same simulation time. State that it does not establish a lack of world effect, futility, a behavioral loop or a no-progress action family, and does not pause or suppress decisions. Retain the constructed-only nature of PR #141's offline study and the distinct boundaries of recorded-event playback.

**Evidence and constraints:** Source disposition is PR #155, merged at `3d37ecbe4a5203f14e27a694c91c446937f62e05`. Its focused test/build results and independent review are recorded in the PR and `.agents/plans/version-two/07d3-visible-repeat-input-signal.md`. This is a docs-only closeout. Do not change source, tests, schema, runs, databases, providers, UI behavior, or any other roadmap/feature-map row. Do not describe Stage 7 or alert policy as complete.

**Coordination:** Stage 1 confirmed its active dinner work is run-only with no roadmap/feature-map edits; this closeout does not touch its runs or providers. Stage 2 has received the PR #155 merge notice and plans to refresh before its service integration; its current source work is separate from these docs rows. Recheck current cards and main before editing.

**Validation:** Confirm the current main base and exact Stage 7/feature-map rows. After the two edits, run Markdown/link checks available in the repository, `git diff --check`, and verify the PR diff contains only this plan and the two intended rows. Obtain fresh independent exact-head review and required checks before merging the docs PR.

**Acceptance:** Main roadmap and feature map describe the runtime signal accurately, preserve its evidentiary limits, and leave remaining Stage 7 work visibly pending. No claim is made that real action loops were identified or that hotel-day acceptance is complete.
