# Stage 4b: Compact Jev context candidates

**Status:** Dry-run implementation complete in the current PR; paid behavior comparison is pending explicit approval. Refreshed against merged PR #8 at `3c9fc48`  
**Scope:** Offline frozen-boundary comparison and dry-run cost preflight only. Live simulation decisions remain on the current individual path. No paid Jev calls without approval of the displayed estimate.

## Goal

Reduce the bytes and Score packet fan-out used to rank a person's context while keeping Jev responsible for ranking candidates. Compare the current raw candidate list with compact representations on the same frozen v5 decision requests. Keep every engine-generated action, action ID and label unchanged in every arm.

The PR #8 preflight found 5,839 Score candidates and 95 Score packets for a representative 50-person boundary. Score request bodies were 5.58 MB versus 0.81 MB for 50 Choice packets. The merged context builder recursively turns most visible context values into candidates, and packet construction repeats candidate IDs in both the Score state and question instructions. Stage 4b measures those concrete sources of payload before deciding which compression is useful.

## Constraints

- Keep the existing `build_rankable_context` output and live `JevClient.rate_ranked_context` behavior as the raw baseline.
- Keep Score ranking Jev-backed. Do not add a hand-written relevance score, category priority table or per-decision relevance switch.
- Keep the decision envelope and its versioned person-state scale contract intact.
- Preserve ownership, source/provenance, event references, observed time and uncertainty for each person's evidence.
- Do not move a person's private knowledge, observations, concerns or history into another person's context.
- Preserve the complete engine-generated option list exactly across all context arms.
- Summarize history only inside the same person's frozen request. Keep current concerns, pending observations and recent events as individual candidates.
- Treat choice divergence as behavioral evidence, not correctness. Mechanical validity remains: the returned action must be one of that request's offered options.
- Keep source datasets, provider requests/responses and trial output outside Git.
- Do not send Jev requests in this implementation PR. Build and verify the dry-run, then request approval of a concrete paid preflight before any paid comparison.

## Candidate arms

1. **`raw_current`**: current recursive candidate projection and Score packet builder, unchanged.
2. **`compact_lossless`**: same envelope and same one-to-one factual candidates. Remove representation-only duplication (for example, a `path` repeated by the candidate ID, or record metadata repeated identically in both the top-level candidate fields and its `value`). Preserve all source facts and stable candidate-to-request mapping.
3. **`compact_history`**: `compact_lossless` plus per-person summaries for older repeated history records with the same explicit activity kind. A summary records count, first and last times, outcomes, locations and source event IDs. Never merge different activity kinds, people, observations or current concerns. Retain recent history records individually. The recency window is a plan parameter, not an implicit Jev relevance rule, and must be reported in every dry-run.

If the frozen data lacks enough repeated history to form summaries, report zero summaries and continue with the lossless comparison. Do not invent history or infer missing fields.

## Work plan

### 1. Add candidate transformation tests

- Use representative v5 request fixtures with nested profile facts, relationships, knowledge, history, pending observations, concerns and several available actions.
- Verify the raw builder remains byte-for-byte unchanged for the baseline.
- Verify `compact_lossless` preserves every non-duplicate fact, ownership, source, source kind, event/source ID, time, uncertainty and stable candidate mapping.
- Verify `compact_history` summarizes only older repeated records with the same kind for one person, retains the required aggregate fields and source event IDs, and leaves recent records and all non-history candidates separate.
- Include a two-person case with overlapping event kinds but different private facts; verify no summary contains the other person's facts.
- Verify all three candidate arms carry identical option IDs and labels in the decision envelope and resulting Choice request.
- Add a negative test that fails if options are filtered/reordered or if unrelated people/history are collapsed together.

### 2. Add a no-network per-boundary dry-run

- Read the existing frozen v5 evaluation dataset produced by the Stage 4a exporter; do not mutate or re-export stored runs as part of the candidate transformer.
- For each boundary/request and each arm, build the exact Score packets and report candidate count, packet count, maximum packets per person, serialized Score bytes, Choice bytes, estimated input tokens/cost and eligibility under the eight-packet per-person Score limit.
- Report summaries formed, source history records represented, and any excluded request with its reason.
- Assert deterministic output for identical frozen requests and configuration.
- Compare actions by exact ID and label before constructing any packet; refuse a mismatch.
- Report per-arm eligible/excluded requests and a common eligible subset across all arms. Compare costs on the matched subset so recovered context-limit coverage is not mistaken for lower per-request cost.
- Keep cost explicitly estimated from serialized request size and the current provider price. Include the assumption, attempt upper bound and estimated-cost guard in the dry-run plan.
- Dry-run and test paths must use a fail-on-call transport so they cannot contact Jev.

### 3. Add evaluation-only Jev variant plumbing

- Add an evaluation-only arm selector that supplies each compact representation to the existing Jev Score packet builder and maps returned ratings back to the source request. Do not change production callers; ordinary decisions continue to call the raw builder.
- Keep the frozen context, model, request options and boundary IDs matched across arms. A compact arm sends the same choices as raw; only candidate representation changes.
- Reuse Jev's one-score-per-candidate validation and valid-offered-option check for fake-transport Choice calls through each evaluation-only arm.
- This PR provides a dry-run CLI only and must not expose a paid switch. Paid comparison/analysis is a separate next step after reviewing the concrete estimate and receiving explicit user approval.

### 4. Verify and review

- Run focused candidate, packet, offline plan and analysis tests. Demonstrate the option-preservation negative test fails when the transformation is intentionally broken, restore it, then rerun green.
- Run `python manage.py check` and the regular backend suite serially. Keep the long population integration test outside that default suite.
- Run the offline dry-run against the Stage 4a frozen dataset if it remains available. Record only aggregate counts/estimates in the plan; keep raw data under scratch.
- Run `git diff --check`, create/update the PR, then obtain a fresh whole-PR subagent review at the exact final head.
- Merge only after the regular backend suite is green, exact-head review has no actionable findings, and the PR has a clean merge state. No paid Jev calls are part of this gate.

## Decision after dry-run

Proceed to a paid matched comparison only if the dry-run shows a material reduction in packet count or bytes without hitting context limits and the displayed estimate is acceptable to the user. Request approval with the concrete estimate and attempt cap. If only `compact_lossless` changes size slightly, do not add the history aggregation complexity. If history aggregation reduces cost, the paid comparison should include both compact variants and repeated raw baselines to distinguish transformation effects from model repeat variability. The dry-run planner must show both each arm's eligible workload and the common matched workload; only the latter supports a direct cost comparison.

## Current evidence and limitations

- PR #8 (`3c9fc48`) merged the frozen v5 dataset exporter, full-boundary dry-run/planner, grouped-policy trial harness and paired reports. Live grouping remains disabled.
- Local read-only preflight found 24 plannable boundaries across three runs; six of a 30-boundary sample exceeded the eight-packet context-rating limit. No provider calls were made.
- Context Score dominated request bytes in the representative boundary, but the current evidence does not establish how much a structured candidate format or history summarization will save.
- The `jev-latest` alias can move. Any future paid comparison must refresh the authenticated model identity, release information and pricing immediately before the approved run.

## Current dry-run outcome

The no-network command used 30 deterministically selected boundaries across four stopped runs, two repeats, and the five newest history entries retained individually. It found 740 requests eligible in all three arms; raw and lossless compact each excluded two additional requests, while compact history made those requests fit the eight-packet Score limit. Within the matched 740 requests, candidate count fell from 85,100 raw to 78,253 with compact history (8.0%); Score packets fell from 2,718 to 2,486 (8.5%). Estimated total Score-plus-Choice payload fell from 174.47 MB to 154.68 MB (11.3%). Lossless compaction alone reduced matched bytes to 165.10 MB (5.4%).

The three-arm matched estimate is $21.77 total for two repeats, up to 36,804 provider attempts; per arm the estimates are $7.68 raw, $7.27 lossless compact and $6.81 compact history. These use serialized bytes divided by three, three attempts, current TypeSafe input pricing and the 20 largest candidate records as a conservative Choice-size estimate. They are not invoices or hard provider-side caps. No Jev requests were sent, so choice divergence and score-selection overlap remain unknown. The aggregate plan is in `Z:\_agent-scratch\survival-simulator\compact-candidate-preflight-20261207-provenance\plan.json` and is not committed.
