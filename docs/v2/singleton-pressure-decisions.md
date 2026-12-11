# Singleton pressure decisions

## Problem and evidence

The local Ollama System One Choice endpoint accepts 2-26 candidates. In live 100-person runs 178 and 179, all 15 and 23 hosted fallbacks respectively were caused by a packet with exactly one eligible option. Every inspected singleton was a pressure-backed eat, drink-water or rest activity. The frozen packets did not represent provider failure, context overflow or an excessive option list. See [the Stage 7a.2a acceptance record](../../.agents/plans/version-two/07a2a-live-personal-activity-history.md).

A one-option activity packet is not evidence that a person is physically compelled to perform the activity. `offers_at` makes an activity eligible; it does not define compulsion. Silently dropping the option or having the engine select it would hide that modeling gap and could turn ordinary hunger, thirst or fatigue into uniform behavior.

## Decision

When exactly one pressure-backed activity is eligible and there is no other choice, give the person a second, purpose-specific option: defer addressing that pressure until a scheduled review. This is not a generic wait or no-op. It names the pressure, the time when the person will reconsider, and the person's repeated deferrals. Choosing it leaves current location and work/activity state unchanged. The engine records the deferral and schedules one owner-specific review event. Other events do not prematurely re-offer the deferred pressure activity.

Review intervals start at 15 simulated minutes and double after each repeated deferral, capped at four simulated hours. Keep these policy values in one typed codex definition and include their meaning in the frozen packet. They are provisional starting values, not calibrated patience or psychology. Pressure continues to evolve under the existing deterministic rules. At review time, the person receives the activity and deferral choices again if the activity remains eligible; if pressure has fallen below its offer threshold, clear the deferral without a decision. Choosing an activity clears that pressure's deferral.

Only add the deferral choice to the observed pressure-activity singleton case. Do not synthesize alternatives for staff task acceptance, consent, access or other interaction choices. Those choices require their own purpose and outcome. Keep engine eligibility authoritative and pass both grounded options to the configured decision provider, so normal runs can use local System One without hosted fallback for this case.

## State, causality and recovery

Persist each active pressure deferral on its owner, with pressure code, due simulation time and repeat count. Include it in the person's frozen state and decision inspection. The engine schedules and emits a typed review-due event; it does not wake other people. Applying the deferred choice, clearing a deferral after the pressure recedes, or choosing the activity must commit atomically with its decision boundary and emitted event. Provider latency must not change the review time. Restart and recorded-choice replay must reproduce the same review and resulting choices without another provider call for an already saved answer.

Display the selected option and provider outcome distinctly. A deferral chosen by local System One is a provider decision; a review event is a mechanical trigger. Do not fabricate a provider winner for engine work or imply that a passive deferral review was a person decision.

## Validation and limits

Prove that the previously observed singleton packet becomes a two-option frozen packet, that local System One receives both exact options, and that a validated local answer is applied once. Exercise both act and defer, backoff, intervening unrelated events, pressure receding, simultaneous review times, process recovery, replay, and cases that must not receive a deferral option. Compare provider fallbacks and decision counts on a bounded live run against the two recorded singleton baselines. Review representative choices at lower and higher pressure; do not claim calibration from a small run. The deferral policy should be revisited if repeated deferrals or extra decision volume harm behavior or throughput.
