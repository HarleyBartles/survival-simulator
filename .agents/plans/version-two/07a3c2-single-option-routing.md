# Post-Promotion Deterministic Single-Option Routing JIT Plan

**Status:** In progress

## Goal

When the System One provider chain receives a frozen packet with exactly one eligible option, it returns immediately before calling local d1 or hosted Jev. The answer matches the existing d1 contract with that option selected at probability 1.0, while evidence explicitly marks the engine's sole-option resolution and records no provider attempts. This prevents impossible provider calls and unnecessary hosted fallbacks while preserving the existing durable answer, causal decision event, boundary transaction, and replay behavior.

## Evidence and scope

Main-proof Run 1 (seed `846320130`) produced two cook packets at simulation time `64805`, each with one eligible `kitchen_preparation` task option. System One rejected both because its supported range is 2-26 choices, and Jev answered both. The packet contents establish a forced action, not a model judgment. Existing purposeful pressure deferrals and meal-seat waiting remain governed by their typed option rules; this plan does not invent a generic no-op or alter eligibility.

## Design

- Keep the frozen packet and its sole eligible option unchanged.
- Short-circuit `SystemOneWithJevFallback.choose` immediately after packet validation when the packet contains one option. Return the existing System One answer shape with the sole option at probability 1.0; record no provider attempts and mark `engine_sole_option` in the evidence.
- Leave the existing decision claim, persisted answer, causal event, atomic boundary-application path, concurrent resolve handling and recovery untouched.
- Multi-option packets and genuine provider failures retain current local System One and hosted Jev routing and fallback behavior.
- Show the deterministic source in the existing decision trace so it cannot be mistaken for a System One or Jev selection.

## Files

- `world/decision.py`: short-circuit the local/hosted provider chain before either provider call.
- `world/provider_catalog.py`: typed resolution-source evidence.
- `frontend/src/App.jsx`: display engine resolution in the decision trail.
- `world/test_decision.py`: change the singleton routing test to require the 100% d1-compatible answer and zero provider calls.
- `docs/v2/feature-map.md`: record the observed singleton failure and corrected behavior.
- `docs/v2/roadmap.md`: sequence the correction ahead of provider acceptance and correct the post-promotion status.
- This plan: close with exact-head review and current evidence.

## Acceptance

- A one-option packet entering the System One chain returns before either provider's `choose` method is called.
- The returned answer identifies System One, carries exactly one probability of 1.0, and the evidence marks engine sole-option resolution with an empty attempt list.
- The decision still persists and applies through the unchanged boundary path, producing the same causal event and mechanical outcome.
- Multi-option packets still use the configured provider and preserve the existing bounded fallback chain.
- The UI clearly distinguishes engine resolution from model selection.
- Fresh exact-head independent review is green. No provider-backed run is used to validate the single-option path.

## Constraints

- Preserve all isolated databases, containers, runs, and provider processes.
- Keep promotion-proof Run 2 ready and unadvanced until this correction is reviewed and merged.
- Do not claim calm-hotel acceptance from repository promotion or this targeted correction.
