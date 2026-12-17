# Jev context-ranking and batching prototype

**Status:** Historical V1 experiment design, not an active V2 implementation direction. Its completed evaluation found excessive grouped-Choice divergence and did not establish privacy or production-efficiency benefits; live grouped decisions remain disabled. See the [durable evaluation record](../research/version-two/jev-context-ranking-and-batching-evaluation.md) and [V1-to-V2 disposition](../research/version-two/first-version-audit.md). Reopening this question requires a fresh source-specific JIT and new evidence.

## Purpose and scope

This next iteration has two tracks: implement Jev context ranking for new live decision boundaries, and evaluate grouped decisions offline. Test whether rating a broad set of a person's available context and forwarding the highest-ranked items to the action decision improves relevance, and whether batching independent rating and decision questions reduces boundary resolution time or cost while retaining useful individual behavior and personal knowledge. Use recorded decision packets and the current worker as the baseline for the offline batching comparison.

The context-ranking layer operates only at new live decision boundaries. Its Score response, selected candidate IDs, model identity and exact Choice packet must be persisted so replay uses recorded decisions and never re-calls Jev. The grouped-call prototype remains an offline evaluation: it does not change simulation state, replay decisions into a run, or enable live batching. Its possible outcomes are to adopt a bounded batching approach later, revise and evaluate again, or retain individual calls.

## Existing decision boundary

The engine freezes the state and generates feasible typed choices for each eligible person at a boundary. Jev chooses among those choices. A person's packet includes their own profile, perceptions, relationships, needs, intentions, activity, history and decision reasons. All answers at that boundary are resolved against the frozen state; one person's answer cannot be an input to another question in the same boundary.

The existing client sends one person-specific state and one named choice question per request. The worker already makes individual calls concurrently. The experiment compares against that concurrent baseline, not a sequential approximation. Official OpenRouter documentation describes `score` questions on its Decisions API, and a feasibility spike verified that the current OpenRouter Jev 1.13 route accepts a `Score` for each of 206 candidate history records and can feed a later `Choice` on the same route. TypeSafe direct 1.14 was also exercised. The current client still implements `Choice` only and its conservative serialized-body guard rejects the large ranking request used in the spike. Recheck provider contracts, guard limits and model IDs before planning begins.

## Jev-ranked context

Build addressable context candidates from all of the person's frozen, knowledge-bounded context that is not required in the decision envelope. Project nested values generically into stable candidate records with kind/path, source/provenance and time where available. This should not need an expanding switch of relevance rules to decide that, for example, a particular need, relationship, activity or history item is worth sending. The engine's code enforces only the person-knowledge boundary, privacy boundary, stable identity, and the hard provider request-size limit. The small mandatory envelope is person identity, current physical situation, current clock, decision reasons, active concerns, and the engine-generated options. Hidden world facts and other people's private context are never candidates for that person.

Ask one `Score` question per candidate, using the same ordered relevance rubric and the decision envelope. The question instruction must identify its candidate because question IDs are not shown to Jev. A single request can evaluate these independent questions in parallel; sort the returned scalar scores in code, then break ties by newest source time and stable candidate ID. Preserve confidence and the probability distribution, but do not sort by confidence, omit low-confidence items, or use a hand-written fallback relevance order. Deterministically chunk by the configured serialized request budget and rate every candidate; an item too large to submit by itself is a visible decision failure. Keep the top 20 optional candidates alongside the mandatory decision envelope for the later action `Choice` call.

Jev questions in one request are independent. A rating question cannot feed its result to a decision question in that same request. The rate-then-decide path therefore has two phases: a `Score` request, followed by a `Choice` request with the selected context. Include the repeated decision envelope, extra call latency, input-token usage and cost in comparisons. When grouped, include separately labelled candidate sets and question IDs for each person; use recorded shared-observation evidence for any shared facts and inspect for private-context influence.

The feasibility spike successfully scored 206 history records from one frozen person's state in one OpenRouter Jev 1.13 request and used the highest-ranked 20 in a following `Choice` request. The action answer was valid and matched the saved action for this sample. This establishes API feasibility for that sample, not relevance quality or general context capacity. The sample exceeded this repository's current conservative request-size guard, so the next implementation must update that path only after confirming provider limits and use deterministic chunking when required. Chunking must eventually score every candidate in the bounded inventory; it must not silently discard lower-ranked context before rating.

## Group selection

Select decisions already due at the same frozen boundary that personally observed the same identifiable recorded event. Presence in the same room alone is insufficient. Only group independent questions whose answers are valid against the same frozen state. Do not wait for additional people to become eligible.

Begin with groups of at most five. Sort eligible groups and people deterministically by stable event and request IDs, split larger groups deterministically, and leave unmatched or oversized packets as individual calls. A person eligible through multiple shared events appears in at most one group: select the first qualifying event in stable ID order. Record membership and the event used. Keep the permitted request size within the current client's configured context budget; if a group exceeds it, split deterministically and eventually use individual calls. An individual packet exceeding the budget must fail visibly, as in the existing path.

For evaluation, additionally form groups of two and ten when suitable recorded boundaries exist. Ten is an experimental condition, not a proposed initial production limit.

## Packet and knowledge boundaries

The grouped request has a shared section, an explicitly labelled section for each person, and one named choice question for each person with that person's original option IDs and labels. Each question explicitly identifies its subject and directs Jev to use the shared facts and that subject's section. Preserve the entire person-specific information needed for the decision, including active concerns and reasons; do not remove it merely to fit a batch.

Only facts explicitly present and equivalent in every member's recorded context may be moved into the shared section. Match structured facts conservatively, including their source and time when relevant. Differing or ambiguous facts remain in individual sections. A shared event can be perceived differently: the common event may be shared while a sighting or report available to only one person stays in that person's section. Do not derive shared facts from world truth or from one person's packet alone.

This arrangement is a prompt discipline, not a technical isolation boundary: the provider receives the entire combined state. The evaluation must investigate whether one person's private context influences another's answer.

For each group, retain the exact frozen input packets, constructed request, question-to-person mapping, options, response and model identity in evaluation artifacts. Identify the comparison mode and avoid counting a shared usage record once per person when reporting cost.

## Comparison conditions

Use the same refreshed, snapshot-derived person contexts and options in a four-condition Score/Choice factorial:

1. **Individual Score + individual Choice:** the current ranked individual path and primary baseline.
2. **Grouped Score + individual Choice:** batch only candidate ratings; retain separate person-specific action calls.
3. **Individual Score + grouped Choice:** rank each person's candidates in separate calls, then batch only the action choices.
4. **Grouped Score + grouped Choice:** batch both phases.

All modes retain the same candidate inventory, choices and labels. Grouped calls keep each full person-specific context separate and map every question back to its original person. Do not factor shared facts in this spike; it is a later independent treatment. These conditions isolate grouped Score, grouped Choice and their interaction. The request structure and wording differences must be documented. Do not infer equivalent quality merely because the API accepts multiple questions.

Live individual ranking is bounded to at most eight Score packets per decision. If packetization exceeds that limit, reject the decision with an explicit context-limit error before sending any Score request; do not silently omit context or fall back to a different decision path. The run's existing decision-failed state makes the limit visible for correction.

## Dataset and experimental procedure

Collect 30 to 50 groupable, committed boundaries across at least three independent runs. For this bounded spike, select one seeded, eligible two-person group per boundary with evidence that both people personally observed the same recorded event; unmatched people and other groups in that boundary are excluded and counted. Repeat each of the four conditions twice to estimate provider variation. Use the saved request for the prior-packet diagnostic baseline, but reconstruct ranking candidates only from that person's same-boundary v4 snapshot via the current perception function. Never treat the prior stored context as current full context, or reconstruct a person's perspective from later world state. If data cannot establish the full person snapshot or shared event, exclude it and report the gap rather than invent facts.

Use paired comparisons on the same people and options. Repeat individual and grouped calls for a subset to estimate within-mode variation. Alternate or randomize condition order with a recorded seed to reduce temporal provider effects, and record concurrency, timing, route and returned model version. Separate results when the provider reports different model versions; do not mix them as equivalent. Paid calls are explicit evaluation activity, never part of automated tests.

Add controlled perspective cases with known expected distinctions. For example, two people hear the same announcement but only one has received a road report. Swap who knows, reorder people, and add an unrelated person with conflicting information. Include cases involving danger, injury and close relationships. Preserve feasible options and make the knowledge distinction clear. Examine whether changes in another person's private context affect the subject's distribution or choice beyond the within-mode baseline. A discrepancy is a signal to inspect, not by itself proof of a leak.

## Evaluation and decision gates

Validate each response independently: exactly map every question ID to its person and candidate, require a typed `Score` for ranking and an offered `Choice` for decisions, and validate score bounds, probability distributions and options under the provider contract. Report missing, duplicate, malformed and extra answers and failed requests. The initial quality gate requires no invalid or missing answers in the evaluation; failures remain visible in the report, even if a retry succeeds.

Measure the proportion of matched person decisions choosing different options between conditions and compare it with disagreement between repeated individual calls. The provisional limit is at most five percentage points above the individual baseline. Report counts, uncertainty intervals and sample size, clustered by boundary so correlated people are not treated as independent observations. If uncertainty spans the limit, the result is inconclusive and needs more cases.

Use total variation distance over the same offered option IDs to compare probability distributions; compare grouped-versus-individual distances with the distribution of repeated individual distances. Report the distribution and inspect large shifts, including when the selected option stays the same. Inspect every discrepancy in sensitive scenarios and each suspected perspective leak. Reproducible evidence of private information influencing another person's choice blocks adoption pending investigation; absence of observed leaks is not proof of isolation.

Only after the quality gate passes, consider an approach worthwhile if it provides at least 20% lower end-to-end boundary wall time than concurrent individual calls, or at least 20% lower actual provider cost without materially increasing wall time. This offline evaluator does not run the production scheduler's complete boundary concurrently, so its per-unit timings cannot establish a batching benefit. Report the benefit as inconclusive unless a separate full-boundary scheduler measurement exists. Report input tokens, provider-reported usage and cost, call counts, errors and retries. Report the separate Score effect, Choice effect and their interaction, with boundary-clustered uncertainty. Do not generalize from one run.

## Failures and a possible future worker

The prototype records request-level and per-answer failures; it must not invent answers or silently discard failures. For a fair cost and latency comparison, report first attempts and retries separately as well as end-to-end totals.

If a later worker implementation is authorized, it may retry missing or invalid answers individually using the original frozen packet. Valid sibling answers must remain associated with their own requests, durable recovery must preserve the decision barrier, and no result may be applied until all required answers are valid. Record the actual route and evidence used for each answer. Provider failure remains visible under the existing failure policy. This is a future integration contract, not authorization to change the worker in the prototype.

## Acceptance and handoff

The design is satisfied when the offline evaluation can reproduce its grouping and packet construction from recorded inputs, demonstrates that knowledge boundaries and answer mappings can be checked, and produces a report with the quality and performance evidence above, including exclusions and limitations. The report recommends adoption, revision, or continued individual calls; it does not automatically enable batching.

Before planning, refresh this specification against the merged purposeful waiting implementation, available recorded data, provider limits and pricing. If the existing records lack the event links needed for selection, define a separate way to collect suitable evidence rather than treating room membership as proof of shared observation.
