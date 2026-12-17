# React frontend architecture and TypeScript cleanup

## Purpose and authority

This plan records the user's approved frontend architecture and an implementation sequence for a future assigned session. It is a planning brief, not permission to start implementation. At execution time, the assigned owner must refresh it against current `main`, current frontend code, current dependency APIs and the concrete assignment, then obtain the repository's required JIT review before changing source or dependencies.

The design discussion used `main@54d3ef53720078a0b83f80f4d3ef3f8d537731e2` as its source snapshot. That snapshot had a large `App.jsx` combining the simulation shell, API calls, run and playback state, polling/advance behavior and several screen components; a separate dashboard area; JavaScript and Node's built-in test runner; and no React Router, TanStack Query, styled-components, TypeScript compiler or React component testing stack. These are orientation notes only. Reconfirm all paths and package state at execution.

## Approved architecture

- **Application structure:** use a lightweight feature-oriented layout. `app/` owns application bootstrap, long-lived providers, the route table and persistent simulation shell. `pages/` owns whole screens, initially Simulation and Manager Dashboard. `features/` owns substantial user capabilities and their behavior. `shared/` holds only components, API contracts and utilities with real cross-feature use. Do not add `widgets/` or `entities/` without a concrete need. Keep the hotel map within the simulation page until its responsibilities or reuse justify extraction.
- **Component ownership:** a component owns its markup and internal visual contract. A parent composes children and controls their placement, not their internal rendering. Use typed props and semantic variants when a parent needs a child to render differently. Use React's `style` prop only for exceptional one-off styling. Styled-only props must not leak to the DOM.
- **Styling:** use styled-components for component and global styling. Do not author CSS files under frontend source. Put reset/theme setup in the application-level styled-components theme/global-style arrangement. Do not use parent selectors to reach into child internals.
- **Routing:** use React Router declarative routing for `/` (Simulation) and `/dashboard` (Manager Dashboard). Keep the application shell, active run state and playback controller mounted while the route changes; navigation must not stop, duplicate or accelerate simulation work. Do not create per-run routes in this slice. Refresh deployment/dev-server fallback behavior at execution and keep route behavior working in the supported local serving mode.
- **Server state and playback:** use TanStack Query for API-backed reads, cache state and mutation reconciliation. Keep one playback controller responsible for serializing `advance` and `resolve`; route changes and query observers must not create duplicate simulation pollers or concurrent boundary mutations. Disable automatic retries for non-idempotent simulation mutations unless a separately reviewed idempotency contract makes retries safe. Reconcile query data after mutation results rather than layering a second poller over the same run.
- **TypeScript:** convert all authored frontend application source and tests under `frontend/src` to `.ts`/`.tsx`. Use `interface` for object-shaped props and API contracts; use `type` for unions, compositions and discriminated variants. Enable strict type checking and run `tsc --noEmit` as an explicit check, separate from Vite's transpile/build step. Avoid broad `any` escape hatches; model unknown API data at the boundary and narrow it.
- **Testing:** replace the hand-built Node-only React test approach with Vitest, React Testing Library, `user-event` and jsdom. Use one frontend test runner for pure utilities and rendered React behavior. Assert user-visible behavior and important negative guarantees; avoid snapshots and exact-shape/change-detector tests. Include route navigation, dashboard source/warning parity, persistent shell/playback behavior, and API query/mutation behavior.
- **API contracts:** begin with manually typed request/response contracts beside the API client functions. OpenAPI generation is a separate future roadmap item and is not a prerequisite or part of this cleanup.

## Implementation sequence

The assigned session may adjust task order after the execution-time source review, while preserving the approved boundaries above.

1. **Refresh and inventory.** Fetch and fast-forward the assigned main checkout; inspect current `AGENTS.md`, ADR index and relevant ADRs, frontend source/tests/package lock, entrypoint and Vite/Django serving configuration, API endpoints and dashboard endpoint. Record the current component/state/API boundaries and identify route-persistence risks. Revise this plan and obtain exact-base review before implementation.
2. **Establish the toolchain.** Add TypeScript, type declarations required by current packages, styled-components, React Router, TanStack Query, Vitest, Testing Library, user-event and jsdom at compatible versions. Add strict typecheck, test, lint and build scripts. Keep lockfile reproducible. Replace only obsolete frontend test harness wiring; preserve meaningful coverage while removing tautological or change-detector tests.
3. **Define the application shell and routes.** Introduce the route table and persistent shell/providers. Add Simulation and Manager Dashboard page boundaries. Prove that navigating between pages leaves the existing run/playback lifecycle under exactly one owner and that the dashboard does not issue simulation mutations.
4. **Separate by responsibility.** Move shared infrastructure to `app/` or `shared/`, screen composition to `pages/`, and coherent user interactions to `features/`. Extract from the current monolithic app only where ownership becomes clearer; avoid mechanical file splitting that leaves state and effects coupled. Keep the hotel map page-owned unless the refreshed evidence justifies a boundary change.
5. **Move API state and styling.** Put API access behind typed client functions and TanStack Query. Centralize the single playback mutation controller and cache reconciliation. Convert authored styling to styled-components, including global theme/reset, and remove source CSS files once equivalent behavior is covered.
6. **Convert source and tests to TypeScript.** Convert all authored `.js`, `.jsx` and test files under `frontend/src` to `.ts` or `.tsx`; resolve strict type errors at their ownership boundaries rather than suppressing them globally.
7. **Verify and document.** Run typecheck, the complete frontend test suite, lint and production build. Exercise Simulation-to-Dashboard-to-Simulation navigation with an active run and verify no duplicate or unexpected `advance`/`resolve` calls, preserved run/playback state, and dashboard source/freshness/warning parity. Perform an ADR start/end review and update accepted decisions only if implementation exposes a durable architectural decision not covered by existing ADRs.

## Acceptance

- The assigned session's refreshed plan and independent review define the exact current source/package migration scope before implementation.
- Source is organized by application shell, page, feature and genuinely shared responsibility, with no speculative layers.
- All authored frontend source and tests use `.ts`/`.tsx`; strict typecheck, frontend tests, lint and production build pass.
- Styled-components owns authored frontend styling; no authored CSS files remain under `frontend/src`.
- React Router serves Simulation and Manager Dashboard at `/` and `/dashboard`; switching routes preserves the active run and single playback owner.
- TanStack Query owns API-backed server state; simulation mutations remain serialized and non-idempotent mutation retries are disabled absent an explicit safe contract.
- The dashboard remains read-only with respect to simulation actions and retains the existing source freshness and warning behavior.
- Tests cover rendered behavior and critical negative guarantees without snapshots or exact-code-shape assertions.
- OpenAPI is not introduced by this slice. Its separate roadmap item receives a JIT plan only when assigned.

## Refresh-time decisions to verify

At execution, verify package compatibility and current versions, exact URL/API paths, existing data ownership, whether Vite/Django already serve client-side fallback routes, how active-run playback is currently scheduled, dashboard parser/endpoint parity, and which existing tests are useful behavior tests. Change the implementation sequence if the code has moved, but bring any change to the approved architecture or user-visible behavior back for a decision before implementing it.

## Design references

- [React Router modes](https://reactrouter.com/start/modes) and [declarative navigation](https://reactrouter.com/start/declarative/navigating)
- [TanStack Query polling](https://tanstack.com/query/latest/docs/framework/react/guides/polling)
- [styled-components tooling](https://styled-components.com/docs/tooling) and [transient props](https://styled-components.com/docs/api#transient-props)
- [Vitest environments](https://vitest.dev/guide/environment) and [React Testing Library](https://testing-library.com/docs/react-testing-library/intro/)
- [Feature-Sliced Design layers](https://feature-sliced.design/docs/reference), used as a vocabulary reference only; this plan deliberately adopts a smaller structure.
