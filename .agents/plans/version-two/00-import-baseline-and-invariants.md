# Plan 00: Import v2 baseline and establish invariants

Status: complete; PR #44 merged into `codex/version-2-simpy` as `d5f2aef`. It imported the SimPy baseline and invariants and included the pull-forward boundary correctness work in [Plan 01](01-boundary-completeness-and-decision-recovery.md).

## Objective

Import the reviewed SimPy hotel application into the v2 repository as its new source baseline, exclude generated/local data and committed secrets, establish frequently read contributor guidance and governing model invariants, and align the feature map and roadmap with the imported code. This plan does not claim the simulation loop is correct or authorize later roadmap stages.

## In-scope files and outcomes

- Import the Django app, migrations, frontend source and lockfile, compose file, setup docs and prototype tests from `Z:/_agent-scratch/survival-simulator/simpy-prototype`.
- Exclude `node_modules`, `dist`, Python caches, local databases, logs, virtual environments, `.env` and generated runs.
- Remove hard-coded Django secret and use explicit local environment configuration. Preserve loopback-only operation and label auth/CSRF limits clearly.
- Add root contributor guidance pointing every model change at the invariant, feature map, JIT plan and relevant skill.
- Keep the detailed invariants in `docs/v2/simulation-invariants.md`; add the discoverable `simulation-modeling` skill; preserve ADR history.
- Update the v2 feature map to mark source as imported while keeping behavior unproven until acceptance evidence exists. Mark stage 0 accordingly and stage 1 first.
- Add source attributions/research links to the invariants doc.

## Acceptance evidence

- The v2 branch contains only the imported application source and intentionally retained v1 planning/ADR history; no generated caches, databases or local secrets are tracked.
- Setup instructions accurately identify services, ports, environment and local-only security boundary.
- Root agent entrypoint points to the model invariants and relevant workflow skills.
- Invariants cover engine/Jev responsibilities, drive/situation/condition-based choices, person-specific knowledge, logical time, same-time causality, frozen decisions/recovery, replay, efficiency, variation/sensitivity, causal explanation, vocabulary governance and library evaluation.
- The feature map differentiates code presence from behavior proven; roadmap Stage 1 remains the first behavioral implementation gate.
- Fresh independent review of the PR is green, and no new architecture choice is recorded as Accepted without an explicit decision.

## Execution tasks

- [x] Copy only owned source and required project files from scratch.
- [x] Configure environment-driven Django secret and database values; add safe example configuration.
- [x] Review and document loopback/dev-only endpoints and CSRF/auth limitations.
- [x] Add root `AGENTS.md`, simulation invariants and simulation-modeling skill.
- [x] Update roadmap Stage 0 status and feature map paths/statuses.
- [x] Inspect imported file selection and verify generated/cache directories are excluded.
- [x] Perform repository-prescribed validation and get a fresh independent review before PR merge.
- [x] Merge PR #44 into `codex/version-2-simpy` and fast-forward the target checkout to `d5f2aef`.
