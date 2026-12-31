# 0096: Deliver hosted fallback credentials to application children from Windows Credential Manager

- Status: Accepted
- Date: 2026-12-31
- Supersedes: None
- Amends: [ADR-0074](0074-local-mcp-application-control.md)

## Context

The local application may use the OpenRouter hosted decision route as fallback when local System One cannot complete a choice. The API and durable Run worker are separate child processes in both the stable primary-checkout MCP lifecycle and linked-worktree startup. Credential forwarding previously depended on a caller-provided `OPENROUTER_API_KEY` environment variable. This made hosted fallback availability depend on which shell or MCP host launched the app and encouraged storing credentials in local `.env` files or MCP configuration.

The MCP stdio server must remain interactive, and the application lifecycle relies on stable API and worker command lines and process identities for safe adoption, restart, and shutdown. A wrapper that owns the child until exit or changes its command/process tree is not an acceptable credential-delivery boundary.

## Options considered

- Keep forwarding an ambient environment variable. This preserves process behavior but depends on host configuration and does not use the existing Windows Credential Manager entry.
- Wrap each API or worker process in a PowerShell credential helper. The installed helper buffers child output until exit and is unsuitable for the long-running API, worker, and interactive MCP stdio process; a wrapper would also change process ancestry and identity tracking.
- Retrieve the Windows generic credential inside the existing launcher and place it only in the scrubbed API or worker child environment. This uses the existing process boundary and native Credential Manager API, but the launcher transiently holds the decoded value in process memory while constructing the child environment.

## Decision

On Windows, when constructing an environment for `manage.py runserver` or `manage.py run_runtime_worker` and the selected `JEV_ROUTE` is exactly `openrouter`, the existing application launcher reads the generic Credential Manager target `openrouter:api` if neither an explicit `OPENROUTER_API_KEY` nor the shared `JEV_API_KEY` is present in the launcher's environment. An explicitly supplied provider key takes precedence. The credential is decoded according to the existing credential-store contract and supplied only in that child process environment. The MCP protocol process, unrelated Python commands, tests, profilers, migration and identity-probe commands, files, command lines, process records, and logs do not receive or persist it. The `.env` value is ignored for child delivery; credentials belong in Credential Manager.

The primary-checkout MCP lifecycle and linked-worktree Python command bus both use this same child-environment policy. Existing process commands and identity/adoption/shutdown contracts remain unchanged. A non-OpenRouter route never receives the OpenRouter credential. If the Credential Manager target is missing or unavailable, startup proceeds with the selected route and no OpenRouter key; local System One remains usable and provider readiness reports hosted fallback as unavailable. Readiness indicates configured credentials only and does not establish that a credential is valid against OpenRouter.

This is a Windows per-user credential convenience boundary, not isolation from another process running as the same user or an administrator. The launcher transiently holds plaintext in process memory while building the child environment; the child environment remains readable to same-user processes and administrators for the child lifetime. The repository does not claim reliable erasure of immutable Python strings or native Credential Manager buffers.

## Consequences

- Both normal startup paths can configure hosted fallback without copying the credential into `.env` or MCP client configuration.
- Missing credentials do not prevent local-only development or application startup.
- Verification must separately establish API and worker delivery and must not confuse readiness with credential validity.
- Tests must prove route scoping, command scoping, missing-key behavior, non-leakage, and unchanged lifecycle identity behavior.
