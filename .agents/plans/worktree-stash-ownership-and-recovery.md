# JIT: shared Git stash ownership and safe recovery

**Status:** Documentation JIT; exact-main source and tooling audit only before the guidance edit.
**Base:** `main@ce35691f90365fdefe9d458b23c94438c175a3db`.
**Goal:** Establish a safe rule for session-owned changes saved with Git stash in a repository that has concurrent linked worktrees, and document the manager queue's parser-grounded status vocabulary. Publish only the minimal collaboration and role guidance in this JIT.

## Verified behavior and current gap

The current collaboration README and worker-session skill require isolated worktrees and say not to switch or clean another owner's checkout, but do not explain that the stash stack is shared across linked worktrees or give a safe recovery sequence. A repository-wide search found no current stash-operation guidance.

This assignment uses a new worktree at `C:\Users\hbart\.codex\worktrees\stage2-stash-isolation-guidance\survival-simulator` on branch `codex/stash-ownership-recovery`, based on the exact commit above. Read-only `git rev-parse --git-common-dir` and `git rev-parse --git-path refs/stash` in that worktree resolve to `Z:/survival-simulator/.git` and `Z:/survival-simulator/.git/refs/stash`; the same commands in the root checkout resolve to the same common repository and stash-ref path. This proves the linked worktree does not have an independent stash list. No stash command was run. The root checkout's untracked `frontend/vite.run4.config.js` was observed and preserved.

This PR refresh compared `main@3cf03e8c879f1d65698575965f2635a2544c70de..main@ce35691f90365fdefe9d458b23c94438c175a3db`. The intervening PR #259 adds the Stage4 historical replay JIT and changes the feature map and frontend playback files; it does not change stash/worktree behavior, the manager queue parser, or any of the four files in this PR. The parser-grounded queue rule and stash recovery evidence therefore remain current at this exact base.

Git's documentation confirms the operational distinction: `stash apply` applies changes without removing the entry; `stash pop` applies and removes it on success; `stash branch` applies the entry on a new branch and then drops a named stash on success; `drop` removes one entry and `clear` removes the list. Stash listing provides the former branch and a short description, which help inspection but do not identify the current owner. The official [git-stash manual](https://git-scm.com/docs/git-stash) and [git-worktree manual](https://git-scm.com/docs/git-worktree) describe these effects and which refs are shared across worktrees.

## Proposed ownership rule

- A stash is repository-scoped shared recovery state, not private to the worktree that created it. The `stash@{N}` index is a changing list position, not a stable identity or ownership claim.
- A session may create a stash only from its own verified worktree and only for its own changes. Before stashing, record the worktree path, branch, exact HEAD/base, purpose and intended file scope. Immediately record the full stash object ID in that owner's card or the manager resource ledger. Prefer a short-lived owner branch or commit for cross-session handoff; do not use a shared stash as a handoff channel.
- Do not infer ownership from stash message, recorded source branch, author, list position or file names. If the exact object, originating worktree, owning session and intended scope are not confirmed by the owner or manager, treat the entry as unowned and do not apply, pop, branch, drop, clear, rewrite or prune it.

## Non-destructive recovery sequence

1. **Freeze the source checkout.** Do not switch branches, restore, reset, clean, stash or remove its worktree. Capture its path, branch, `HEAD`, `git status --porcelain=v2 --branch` and `git rev-parse --git-common-dir` as a read-only checkpoint. Confirm the owner from the live session/card/manager record; a stash label alone is insufficient.
2. **Identify one exact entry.** Have its owner or manager provide the full stash object ID and source worktree/branch/base. Inspect only that object with `git show --no-patch --pretty=fuller <oid>` and `git stash show --stat --include-untracked <oid>`. Do not paste sensitive patch content into shared coordination records. A failed identity or scope check means stop and return the exact mismatch.
3. **Create a separate recovery target.** In a fresh path owned by the same session, create a new branch/worktree from the confirmed base recorded as the stash's first parent (`<oid>^1`). Verify that path is new, its branch and base match the record, its `HEAD` is exact, and its status is clean before restoration. Never reuse or repair another owner's contaminated checkout.
4. **Restore without consuming the source.** Only after the owner explicitly requests restoration, apply the full object ID in that new recovery worktree. `apply` preserves the stash entry; do not use `pop` or `stash branch`, which can remove it after successful application. Do not request `--index` unless the owner explicitly needs the staged/unstaged split and accepts that conflicts can prevent index restoration. Verify the restored staged, unstaged and untracked file sets against the owner's recorded scope. Keep the original stash until the owner confirms recovery and independently decides whether to retire it.
5. **If conflicts or unexpected files appear, stop.** Preserve both the original entry and the isolated recovery worktree, record exact status/paths, and ask the owner/manager to choose the next action. Do not resolve another owner's changes, delete conflict files, drop a stash, or run broad `reset --hard`, `clean`, prune or cleanup commands.

**Explicit assignment boundary:** The preserved shared Stage 5 stash and contaminated Stage 4 checkout mentioned in the manager's assignment are not inspected, applied, moved, dropped, rewritten, cleaned or otherwise altered by this JIT or PR. A manager/owner may later give a separate exact recovery instruction.

## Manager queue validation rule

The manager-queue parser in `tools/roadmap_dashboard.py` defines the exact seven-column header at lines 34-35 and the accepted status set `{"active", "queued", "blocked", "done"}` at line 38. It accepts seven-cell rows (and temporarily parses legacy six-cell rows) at lines 188-212, normalizes status with `casefold()` at line 213, and rejects any other status at lines 220-221. The manager-loop skill already describes the seven-cell order at line 44 and the four statuses at line 60, but does not say which status to use while awaiting a response window.

Add one concise manager guidance rule: a response-window wait that remains valuable but is not current uses `queued`; `waiting` is invalid. Keep the seven-cell schema and exact status vocabulary together. This is an operational parser-compatibility rule, not a new queue state.

## Minimal docs change and checks

Update only:

1. `.agents/coordination/README.md` with the repository-level shared-stash ownership rule and safe recovery sequence.
2. `.agents/skills/worker-session-goal/SKILL.md` with the worker's short checklist: self-owned changes only, exact object/branch/worktree metadata, separate recovery worktree, apply versus consume distinction, and stop-on-conflict.
3. `.agents/skills/manager-loop/SKILL.md` with the parser-grounded seven-cell schema/status rule and explicit `queued` semantics for response-window waits.

Include this JIT in the same focused draft documentation PR. Do not edit `AGENTS.md`, other role skills, resource ledger, another owner's card, or any source/tests. The PR body must not identify or expose contents of the preserved Stage 5 stash or contaminated Stage 4 checkout.

Falsifiable documentation checks:

- The rendered guidance explicitly states that stash refs are shared across linked worktrees and an index such as `stash@{0}` is not ownership.
- It distinguishes the side effects of `apply`, `pop`, and `stash branch`, and prohibits a worker from consuming, rewriting or cleaning another owner's entry.
- Recovery requires exact owner confirmation, a full stash object ID, verified origin metadata, a new clean owner-owned worktree, explicit permission before apply, post-restore file-scope verification, and preservation of the source stash until owner closeout.
- The precise manager prohibitions for the Stage 5 stash and Stage 4 checkout remain intact; no command is executed against either.
- The manager guidance names exactly `active`, `queued`, `blocked`, and `done`; it says response-window waits use `queued` and `waiting` is invalid, consistent with the parser's case-folded validation.
- Run `git diff --check` and the repository's available Markdown lint/static check. Do not run application tests or runtime setup for this docs-only change.

After the JIT is frozen, obtain a fresh owner-owned GPT-6 Luna/medium exact-plan review. Fix and re-review any findings before editing the three guidance files. Freeze the final base/head/path set, run the listed docs checks, obtain a fresh exact-head review, and open one synchronized OPEN/DRAFT PR. Stop at that handoff; do not mark ready or merge.
