# V3 MCP Coherent Choice Snapshot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let MCP callers bind a new generic choice-resolution command to the coherent Run and decision-state snapshot they inspected, and return a typed refresh-required result if that snapshot has changed.

**Architecture:** `get_run` already reads under the Run row lock; extend its projection with `decision_state_version` so the existing `revision` and new field describe the same snapshot as availability. Add an optional all-or-nothing expected version pair to generic `resolve_run`, check it inside the existing locked command admission before creating a command, and keep the durable command payload empty so worker dispatch and same-key receipt retries are unchanged. Definite stale rejection creates no command; callers refresh and use a new idempotency key for a new intent, while ambiguous submission retries preserve the original key and token pair.

**Tech Stack:** Django, MySQL transactions, Python MCP adapter, Django `TestCase` and `TransactionTestCase`.

**Execution Strategy:** `executing-plans` - one owner can implement and verify this narrow API/MCP contract sequentially; final independent exact-head review remains required.

**Spec:** [.agents/specs/v3-local-mcp-run-inspection.md](../specs/v3-local-mcp-run-inspection.md), with the locked snapshot and stale-admission contract in ADR-0082.

## Global Constraints

- MCP remains a thin adapter over existing API and durable Run command paths.
- Existing clients may omit both expected snapshot fields and retain current behavior.
- `RunCommand` payload remains empty for generic resolve so worker command dispatch is unchanged.
- Same-key accepted-command retries return the original durable receipt before revalidating current state.
- Ambiguous submissions reconcile or retry using the same idempotency key and identical request.
- Choice-state mutations and projections follow the Run-first lock protocol in ADR-0060.

## Review Focus

- A decision-state-only update changes `decision_state_version` without changing revision; stale callers must still be detected.
- A partially supplied or malformed snapshot pair must be rejected before any command is created.
- A changed coherent pair must return a typed stale result without enqueuing work; a matching pair with no choice keeps `no_pending_boundary`.
- A same-key retry after state changes must return its original receipt, including after an ambiguous API response.
- Concurrent snapshot projection and Run-first writers must not return a mixed pair/availability view.

---

### Task 1: Pin the API snapshot and locked resolve contract

**Files:**
- Modify: `world/runs/views.py`
- Modify: `world/runs/mcp_projection.py`
- Modify: `docs/api/openapi.yaml`
- Test: `world/test_run_runtime_commands.py` or the focused Run API test module identified during execution

**Interfaces:**
- `mcp_run_summary(run)` adds integer `decision_state_version`.
- Generic `POST /api/runs/<id>/resolve/` accepts either `{}` or exactly `{expected_revision, expected_decision_state_version}`.
- A mismatch raises `DecisionError("stale_snapshot", ...)` inside locked admission before command creation.

- [x] Write failure-first tests for decision-state-only staleness, a matching snapshot with no choice, and rejected malformed/partial pairs.
- [x] Run those tests and confirm they fail for the missing field/admission behavior.
- [x] Add the version to the locked projection and validate/compare the optional pair through the existing `submit_run_command` validation callback. Keep stored generic command payload `{}`.
- [x] Run the focused API and command-admission tests.

### Task 2: Carry the coherent pair and typed stale outcome through MCP

**Files:**
- Modify: `world/mcp/api.py`
- Modify: `world/mcp/server.py`
- Test: `world/test_mcp_server.py`

**Interfaces:**
- `SimulationApi.resolve_run(run_id, idempotency_key, *, expected_revision=None, expected_decision_state_version=None)` forwards both optional values in the same POST.
- MCP `resolve_run` exposes both optional integer fields and returns `status: "stale_snapshot"`, `complete: false`, and `refresh_required: true` for that definite API rejection.

- [x] Add failing MCP tests for token forwarding, partial pair validation, typed stale result, and same-key ambiguous retry retaining the identical token pair.
- [x] Confirm the tests fail for the expected contract gaps.
- [x] Implement the typed API adapter/server flow without changing behavior for clients that omit both fields.
- [x] Verify API error handling does not query/retry a definite stale response and unknown reconciliation retains the original idempotency key.
- [x] Run focused MCP server/API tests.

### Task 3: Pin snapshot coherence, documentation, and architecture

**Files:**
- Modify: `world/test_mcp_server.py` and/or a focused Django transaction test module
- Create: `docs/decisions/0082-v3-mcp-coherent-choice-snapshots.md`
- Modify: `docs/decisions/README.md`
- Modify: `docs/api/openapi.yaml`
- Modify: `.agents/specs/v3-local-mcp-run-inspection.md`
- Modify: `.agents/runbooks/local-mcp-run-inspection.md`

- [x] Add an independent-connection concurrency test demonstrating that the locked snapshot and Run-first choice writer cannot interleave.
- [x] Add ADR-0082 and update the decision index with the accepted coherent pair, legacy omission behavior, stale rejection, idempotency and refresh procedure.
- [x] Update the API OpenAPI contract, MCP spec and runbook to document same-snapshot fields, optional all-or-nothing token use, definite stale refresh/new intent, and same-key retry after ambiguous outcomes.
- [x] Run the repository-required checks. The complete Django suite passed 593 tests, and the post-review targeted rerun passed 4 tests.
- [x] Inspect the exact final diff, request fresh independent review, address findings, and repeat review/checks on the final head before integration.

## Stop Conditions

- Do not change simulation choice or worker semantics.
- Do not add migrations or persistent token state.
- If the locked projection cannot establish a coherent pair under the repository's Run-first writer protocol, stop and document the gap rather than emitting a potentially mixed token.
- If a meaningful stale distinction cannot be made without changing durable command idempotency, keep the existing safe caller procedure and revise the plan before broadening scope.
