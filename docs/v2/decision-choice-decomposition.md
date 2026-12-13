# Activity and destination choice decomposition

Status: research-backed Stage 4 design candidate, not an implementation plan. The existing choice contract remains authoritative until a fresh JIT and reviewed experiment establish a replacement.

## Current contract

Current `DecisionOption` is a joint feasible alternative: it includes the activity code, intention, setting, and when relevant a target location. `world/decision.py` sends every such option as a typed System One `choice` criterion with its own description. The returned distribution is therefore over the joint alternatives, not a standalone distribution over actions or locations.

This handles interactions directly: `read@lobby` and `read@room` can compete independently, and an unavailable action-location pair is omitted by the engine. It also means an intention with more eligible destinations may accumulate more marginal probability simply because it appears in more joint options. That is not necessarily an error; it is a measurable property of the current option representation.

## Decision candidates

Compare these without changing production behavior:

1. **Joint feasible choice (current control):** D1 selects one `activity@setting/target` pair from the engine-filtered set.
2. **Action then destination:** the first decision chooses an activity or intention; a second decision sees only destinations that currently support it. This makes the second question conditional on the first answer, so it requires a second model call or a separately designed single-pass protocol. It adds latency, call count, a new frozen decision/evidence boundary and a recovery case when no destination remains feasible.
3. **Joint distribution decomposed analytically:** derive action marginals and destination conditionals from the existing joint probability vector. This is a no-extra-call diagnostic/control, not a new model response. A downstream rule must still specify how to use the conditional distribution.
4. **Separate action and destination questions over the same state:** use only as an explicit independent-factor baseline. Questions in one System One request share a state, but a destination answer is not automatically conditioned on the sibling action answer; an inconsistent pair requires a deterministic, measured reconciliation rule. Do not assume independent distributions preserve the original joint preference.

The initial recommendation is to treat the action distribution as a **soft preference distribution**, not a binding first-stage commitment, and to preserve the original joint probabilities as evidence. Compare any conditional destination choice against both the current joint-choice control and a no-extra-call analytic decomposition. Only a truly consequential intermediate activity or new information event should turn an intention into a committed action.

## Research basis

Needs-based game AI commonly combines agent needs with actions advertised by objects and situations, so feasible affordances and their effects form the candidate set. This is a natural fit for keeping engine eligibility separate from model choice. That literature also emphasizes globally tuning the needs/scoring relationship carefully; it does not establish that hierarchical choice is better for our option set. Research on affordances likewise supports using world properties to constrain or bias feasible actions, not inventing destinations after selection.

System One exposes typed choice distributions and ordered scores. A distribution over named options depends on the prompt and candidate set; repeated agreement does not prove that its mass is calibrated or that aggregation across differently sized groups is fair. Research for this project already observed three real packets where marginalizing the joint distribution provides an analytical action distribution, while synthetic destination scores showed that the carry-over policy is still underdefined. No second call or behavioral gain has been tested.

Sources:

- Robert Zubek, [Needs-based AI](https://robert.zubek.net/publications/Needs-based-AI-draft.pdf), on competing needs and situation/object-advertised action/reward alternatives.
- [Building Affordance Relations for Robotic Agents: A Review](https://ijcai.org/proceedings/2021/590), on representing relations among agent, action, object and effects.
- Ollama, [System One decision protocol](https://github.com/ollama/ollama/blob/main/docs/capabilities/decision.mdx), on typed choice/score outputs and candidate probabilities.
- Local offline analysis: `Z:\_agent-scratch\survival-simulator\roadmap-coordination\research\2026-12-13-intention-place-spike.md` and `intent-place-packets.json`. It used three real frozen choice packets and analyst-selected synthetic destination scores; it made no model calls and no quality claim.

## Bounded falsifiable study

Start with constructed frozen packets that vary one dimension at a time: action count, destinations per action, feasibility/access, person need/profile, history and one action's availability. Include paired cases where the same action has one versus several valid locations so destination multiplicity is visible. Preserve option descriptions and order in the control, then separately test order permutations.

Measure:

- selected feasible pair and valid-action rate;
- action marginal and destination conditional distributions, with option-count effects reported;
- task-specific preference adjudication and whether a two-step choice improves it over joint choice;
- identical-input agreement, option-order sensitivity and one-factor sensitivity;
- number of calls, input tokens, latency, GPU memory/residency and retry/failure behavior;
- causal history, restart/reconstruction, replay and fallback when the selected action loses all eligible destinations.

Use a small offline derivation first, then a reviewed local-model JIT if the policy question remains. Do not tune cue wording against one selected answer, normalize group mass without a defined target, inject random tie-breaking, or call the model for a destination that the engine already knows is infeasible. Keep any extra call on explicit choice boundaries; do not create a per-person reasoning loop at every simulation pulse.

## Questions to settle before implementation

1. Is first-stage action choice a commitment or a soft distribution used to choose among feasible pairs?
2. If an action has more feasible destinations than another, should total action preference be invariant to destination count, or can those destinations each provide independent value?
3. Can the second decision use new information from travel or arrival, giving the extra boundary a simulation purpose, or is it only a decomposition of one existing choice?
4. What deterministic recovery applies if the selected action has no feasible destination by the time the second decision is made?

No implementation or live-provider experiment is authorized by this candidate alone. Coordinate with Stage 3 for person knowledge/evidence semantics and Stage 4 for action/location capabilities; use the shared local-model gate before inference.
