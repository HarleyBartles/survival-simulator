# ADR-0026: Use local System One first with hosted Jev fallback

- Status: Accepted
- Date: 2026-12-10
- Supersedes: None
- Amends: [ADR-0002](0002-use-jev-for-person-decisions.md), [ADR-0003](0003-record-runs-for-replay-and-intervention.md)
- Amended by: [ADR-0057](0057-durable-provider-submission-history-and-ambiguous-recovery.md)

## Context

The v2 hotel relies on one provider call for each frozen person decision. Hosted Jev works, but makes a long run dependent on network availability, provider latency and per-call cost. A local d1 System One endpoint can run on the user's RTX 3060 with 12 GB of GPU memory. The local path was exercised outside production code, including a 100-person initial wave with 90 valid, applied decisions and no errors.

That wave took 176.4 seconds sequentially, with a 2.07 second median and 2.92 second maximum request. The largest input used 15,380 tokens against a configured 16,384-token context. Four earlier sample decisions differed from hosted Jev on two choices; this is not evidence of either provider's quality. The results show an adapter path and one initial-wave capacity result, not sustained throughput, durable recovery or behavioral equivalence. The installed Ollama 0.32.1 did not expose the required System One endpoint; a separate Ollama 0.40.21 instance did.

After integration, a fresh 100-person run (seed 846320119) froze 85 initial decisions. All 85 were applied once and started an activity in 151.6 seconds. System One won 73; 12 had more choices than its supported 2-26 range and were answered by Jev using the same frozen packet. Successful local requests reported 6,638-14,102 input tokens (median 11,568) under the verified 16,384-token context. One fallback decision was inspected in the live UI and showed both ordered attempts and provider usage. This single initial wave demonstrates routing and operator visibility for this case, not fallback quality, full-day throughput or population behavior.

## Options considered

- Keep hosted Jev as the only provider. This avoids local model setup but retains network, cost and hosted-capacity dependence.
- Use local System One only. This avoids hosted calls during normal operation but leaves decisions unavailable when local inference is absent, over capacity, beyond context limits or unable to return a valid answer.
- Use local System One by default and hosted Jev as an explicit fallback. This adds provider selection, context admission and attempt recording, while preserving an operational path when local inference cannot complete a valid decision.

## Decision

New runs use local d1 System One as the default decision provider. Hosted Jev is the fallback when local inference is unavailable or cannot produce a valid typed answer under the bounded local retry policy. The runtime must expose and record which provider and model handled each request, including fallback attempts.

Both providers receive the same frozen, person-scoped decision packet and choice set. Do not silently truncate, summarize or rebuild the packet to fit a provider. Admission must account for the provider's configured context capacity and reserved output tokens; a context rejection may be routed to hosted Jev only if that exact packet fits the hosted guard. Otherwise keep the request visibly failed for recovery. Validate provider output against the existing typed choice contract before applying it. Apply one valid answer at most once; persist provider attempts and the winning answer so replay never calls either provider again.

The local profile is fail-closed and pins the server version, model digest, System One template hash, tokenizer revision and digest, context length and reserved output. The application renders the exact System One prompt and counts it with that pinned tokenizer before inference; it does not infer safe admission from request bytes or post-call token usage. The provider readiness endpoint reports local availability separately from database/schema health. A run stores its selected provider, so changing the selector applies only to later runs.

Local and hosted output need not match. Their choices are not treated as a quality-equivalence test. The local System One path is a provider adapter within the existing engine/Jev decision boundary, not authority to change options, mechanics, state or outcomes. SLM-generated context summaries remain separate research and are not part of this runtime path.

## Consequences

Local inference becomes the normal provider path but requires a supported System One endpoint, model and context configuration. Setup and readiness must identify unsupported local versions and make the configured model/context visible. Near-capacity requests require explicit token admission that reserves response space; the one-wave result is not a sustained-run guarantee.

Fallback preserves decision availability but may incur hosted latency and cost, and sends the same person-scoped information to hosted Jev. Operators must be able to see when that happened. Provider choice and attempts become part of the durable request history and recovery contract. Validation must exercise local success, context refusal, unavailable local endpoint, invalid output, fallback, restart and replay without assuming the two providers make identical choices.

The integrated 100-person initial wave and its limitations are recorded in the feature map and stage 7a.2 plan. The verified provider contract is based on the [pinned System One request documentation](https://github.com/ollama/ollama/blob/v0.40.21/docs/capabilities/decision.mdx), [Ollama 0.40.21 handler](https://github.com/ollama/ollama/blob/v0.40.21/server/routes.go), and [revision-pinned d1 tokenizer](https://huggingface.co/LiquidAI/d1-3B/blob/da1fe36a861f24690f27f622dca1d8688503d113/tokenizer.json). The tokenizer file is downloaded locally and not redistributed by the repository.
