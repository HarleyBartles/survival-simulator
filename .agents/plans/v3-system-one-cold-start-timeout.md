# V3 System One Cold-Start Timeout Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task.

**Goal:** Let the default local System One provider finish a cold model load and decision request before recording an ambiguous timeout.

**Architecture:** Keep provider choice, prompt admission, HTTP submissions and durable ambiguity handling unchanged. Increase only System One's bounded per-attempt decision request timeout from 10 seconds to 60 seconds, then verify that the configured request timeout reaches the HTTP client.

**Tech Stack:** Python, Django, httpx, Ollama System One adapter.

**Execution Strategy:** `manual` - this is one provider configuration defect with an existing typed request path and focused test seam.

**Spec:** [ADR-0026](../../docs/decisions/0026-local-system-one-with-hosted-jev-fallback.md) and [ADR-0057](../../docs/decisions/0057-durable-provider-submission-history-and-ambiguous-recovery.md).

## Global Constraints

- Keep the verified model, tokenizer, template, context and output-reserve profile unchanged.
- Keep the configured maximum number of attempts unchanged.
- Never retry or fall back after an ambiguous provider POST; use a new Run for validation after a failed attempt.
- Keep network/model work outside database transactions and provider attempt rows durable.

## Review Focus

- The request-level timeout changes for System One only; Jev and Ollama language-task timeouts keep their existing behavior.
- A local timeout remains ambiguous and is not reclassified as a safe retry.
- New Runs persist the same provider and setting defaults; no Run or saved attempt is edited to change its provider.

### Task 1: Extend the cold local request bound

**Files:**
- Modify: `world/provider_catalog.py`
- Test: `world/test_decision.py`
- Modify: `.agents/runbooks/local-simulation-schema-and-runs.md`

**Interface:** Keep `DecisionProviderDefinition.per_attempt_timeout_seconds` as the sole System One request timeout source; set the catalog value to 60 seconds.

- [x] Add a focused test that inspects the timeout passed to the System One inference request and expects 60 seconds.
- [x] Run the new test before changing the catalog and confirm it fails because the request still receives 10 seconds.
- [x] Change only the System One catalog timeout to 60 seconds and document the bound in the provider setup runbook.
- [x] Run provider selection and System One adapter tests, then verify a new Run can submit and save a real local answer without changing the ambiguous Run's source or submission.

## Stop Conditions

- Do not retry Run 7's ambiguous provider submission or reuse its frozen decision.
- Stop live provider validation if Ollama no longer matches the pinned profile or the new request becomes ambiguous; preserve the Run and submission evidence.
