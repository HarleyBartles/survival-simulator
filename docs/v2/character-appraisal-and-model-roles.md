# Character appraisal and local model roles

Status: research-backed Stage 5 design candidate, not an implementation plan. Current main has no happiness, satisfaction or hotel-loyalty state, and no generic D1 appraisal call. Any behavior change needs a fresh JIT, exact source review and an explicit state/replay design.

## Product direction

The simulation should keep the cause and mechanical result authoritative in the engine, while allowing a person-specific interpretation of consequential events. A missed meal can leave hunger unmet under existing need mechanics and may also disappoint the guest because of their own hunger, expectation, knowledge, wait investment and attribution of responsibility. Do not apply the same flat penalty to everyone or infer private feelings from the shared close event alone.

Keep three concepts distinct:

- **Need pressure:** hunger, thirst, fatigue, recreation and danger continue to follow explicit time and activity mechanics.
- **Episode satisfaction or mood:** a short-lived appraisal of a specific event, potentially informed by what this person knew and expected.
- **Hotel loyalty:** a longer-lived relation to this hotel. The first intended downstream effect is likelihood of returning or recommending it. Its persistence, accumulation, decay and recovery across stays need design before adding a scalar.

## Model responsibilities to evaluate

| Component | Candidate responsibility | Authority boundary |
| --- | --- | --- |
| Simulation engine | Determine eligible options, event order, service facts, need effects, replay and deterministic state transitions. | Sole authority for what happened and what numerical state changes are committed. |
| D1 / System One | Select among feasible typed choices; in a separate appraisal task, rate a bounded typed outcome such as disappointment, expectation-met, responsibility attribution or insufficient evidence. | Never writes arbitrary stats. Do not interpret its option weights as calibrated need strength or truth probability without task-specific calibration. |
| Qwen | Turn already-grounded facts and typed decisions into source-cited character-facing language; optionally assess the same frozen facts blind to D1's result in an offline comparison. | Generated prose is not factual memory. A post-hoc explanation that sees D1's answer is not independent corroboration and cannot override D1 or engine state. |

Use each model only where its output adds a distinct value. D1 is the candidate for low-token finite decisions and ratings. Qwen is the candidate for readable expression and language-sensitive interpretation. Qwen should not be called on every ordinary simulation decision. For a consequential event, first test whether deterministic appraisal is sufficient; then measure the incremental quality, latency and load of D1 appraisal. Invoke Qwen only for a real language task or a deliberately measured evaluation arm.

The candidate tandem flow is:

1. The engine records a source event and the affected person's experienced outcome with only facts that person could know.
2. A deterministic rubric produces a baseline appraisal. A separate D1 arm receives the same frozen owner-scoped facts and returns a typed appraisal plus cited fact identifiers or `insufficient_evidence`.
3. The engine validates the typed result and applies only an explicitly reviewed deterministic mapping. If the protocol permits, ask several related named questions about the same frozen state in one D1 request rather than paying for one request per appraisal field. Current application wiring is choice-focused, so a JIT must prove the supported typed contract before implementation. Invalid, unsupported or unavailable output leaves appraisal-derived state unchanged; existing need mechanics still proceed.
4. Qwen may render a concise explanation from the typed appraisal and cited known facts. Validate each claim against those facts; store the text as generated explanation, not as evidence that the explanation is true.
5. For corroboration evaluation, save Qwen's same-rubric judgment before revealing D1's answer. A second answer-aware Qwen pass may explain D1's result, but label it as explanation, not independent verification.

## Candidate experiments

### A. Known service opening and staged choice

Use the separate candidate in [meal service design](meal-service-design.md): checked-in guests know the schedule; compare 60, 30 and 15 minutes to opening, varying the existing patience scalar and cue strength. No meal order, seat claim or food exists before opening; the existing seat-queue timeout remains for an unknown wait after opening. A follow-on choice-architecture experiment may compare joint `activity@place` options with a two-step action-then-place decision. If the first step chooses an action that is unavailable at a destination, the second step should rank only feasible destinations and must not turn the first-stage weights into objective probabilities. Preserve the first-stage distribution as conditional, provenance-tagged evidence and compare against a joint-choice baseline.


For both experiments, the d1 model's published design is a typed choice/rating interface, but near-determinism is a hypothesis about our pinned model, template and packet, not a guarantee. The model card describes one-forward-pass typed decisions without generated output tokens; Ollama exposes typed choice and ordered score questions, and notes answers can vary by model/configuration. Neither the returned scores nor exact-repeat agreement proves calibrated probabilities or real preference. The local application adapter currently uses choice packets and has no request seed/temperature control, so test the exact local model/template/runtime with sequential exact-input repeats, option-order permutations, prompt paraphrases, one-factor profile/knowledge changes, option-set changes and held-out adjudication. A separate benchmark's no-seed observation was for the hosted Jev API it evaluated, not proof about this local Ollama deployment. The Stage 5 wait matrix is a sensitivity study, not prompt calibration.

### B. Missed-service appraisal and D1/Qwen tandem

Start with constructed, source-grounded cases and later confirm useful cases from a safe completed run: expected service served; guest waits but misses normal close; hotel-caused early closure; guest arrives after known close; repeated failure after a prior recovery; and a no-failure control. Vary one factor at a time: hunger severity, known schedule, committed wait, guest- versus hotel-controlled cause, prior event history and recovery.

Compare (1) deterministic typed appraisal only, (2) D1 typed appraisal with deterministic engine mapping, (3) D1 appraisal plus Qwen-generated grounded explanation, (4) blind Qwen appraisal saved before seeing D1's answer, and (5) answer-aware Qwen explanation explicitly marked non-independent. Repeat identical D1 packets sequentially to measure local variation, then change one relevant and one irrelevant fact to test sensitivity. Do not average away disagreements.

Score typed validity, source support, repeatability, relevant-factor sensitivity, irrelevant-factor stability, disagreement against blind adjudication, latency/tokens/model calls, model-load/swap cost and replay fidelity. Human or deterministic adjudication should assess claim grounding without seeing model identity where feasible. Agreement between two models is not a gold label. A Qwen explanation that repeats D1's answer is useful only if it remains source-grounded and readable; it cannot substantiate the appraisal on its own. Keep D1 on frozen choice/appraisal work and call Qwen only when a language task is actually consumed or in an explicit evaluation arm. Do not generate prose at every simulation boundary. If the GPU cannot hold both models efficiently, compare lazy sequential loading with any retained-resident strategy before selecting a production pattern.

## Research basis and limitations

- Liquid AI describes d1-3B as a decision model that returns typed answers in one forward pass with zero output tokens. Treat this as a protocol/model-design claim; evaluate quality and calibration on our domain.
- Ollama's System One implementation derives a normalized score distribution across candidate choices. Scores depend on the frozen prompt and candidate set; they are not automatically calibrated probabilities of human preference.
- Appraisal models commonly relate emotional response to an agent's goals and interpretation of its environment. This supports including owner-known expectations and consequences, not applying a universal event penalty.
- Research on LLM judges and generated explanations reports position/order vulnerability, self-preference and imperfect faithfulness. Blind assessment, claim-level grounding and explicit separation of explanation from evidence address these limits.
- Colony/life simulation references such as RimWorld and The Sims demonstrate useful separations among needs, circumstance-linked mood/thought effects and persistent relationships, but do not justify our hotel-specific values or formulas.

Sources:

- Liquid AI, [d1-3B model card](https://huggingface.co/LiquidAI/d1-3B).
- Ollama, [System One decision-model implementation](https://github.com/ollama/ollama/blob/main/decision/systemone.go) and [decision protocol documentation](https://github.com/ollama/ollama/blob/main/docs/capabilities/decision.mdx).
- Marsella and Gratch, [A domain-independent framework for modeling emotion](https://www.sciencedirect.com/science/article/pii/S1389041704000142); [computational approaches to artificial emotion review](https://www.frontiersin.org/journals/robotics-and-ai/articles/10.3389/frobt.2016.00021/full).
- [Judging the Judges](https://aclanthology.org/2025.gem-1.33.pdf); [Should We Be Going MAD?](https://openreview.net/pdf?id=CrUmgUaAQp); [Measuring the Faithfulness of Large Language Model Explanations](https://openreview.net/pdf/dfee5af132b4eeff870c0be7a0d60d3f0325d742.pdf).
- [RimWorld mood and needs](https://rimworldwiki.com/wiki/Mood); EA, [The Sims 4 players guide](https://cdn-assets-ts4.pulse.ea.com/Guide/TheSims4_PlayersGuide_ENGLISH.pdf#page=5).

## Design questions for a future JIT

1. Is satisfaction a transient mood, an episode record, or both, and what are the observable downstream effects?
2. How does loyalty persist, accumulate, decay or recover across stays before a return/recommendation choice exists?
3. Which appraisal outputs are useful enough to justify a D1 call, and should deterministic appraisal remain the production baseline?
4. What minimum evidence and confidence policy permits a typed appraisal, and when must it abstain?
5. Which Qwen language task helps the simulation: a guest-facing expression, staff communication, or offline explanation quality? Which can run without adding routine latency?
6. Which real simulation evidence should replace constructed cases, and what isolated local-model slot is available for the measured spike?

No model-call spike or production integration is authorized by this design note. Stage 5 should first finish the exact meal-wait mechanics and Stage 1/3 outcome traceability dependency; use the shared workload gate for any local inference evaluation.
