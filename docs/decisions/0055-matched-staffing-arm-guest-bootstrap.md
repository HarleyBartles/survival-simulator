# ADR-0055: Keep guest bootstrap history matched across staffing arms

- Status: Accepted
- Date: 2026-12-18
- Supersedes: None
- Amends: [ADR-0054](0054-curated-versioned-scenario-definitions.md)

## Context

ADR-0054 requires matched study arms to share the common random streams their pairing design needs. In the Stage 6 capacity study, baseline and Cook-treatment arms use the same seed and guest point, but the additional pre-live Cooks can service guest meal orders during bootstrap. The mixed-population bootstrap can therefore change guest starting pressures, location, intention and generated history based on the staffing treatment before the live observation boundary. Matching guest profile draws alone does not isolate the staffing comparison.

The user requires matched staffing arms to have identical persisted guest starting state and history. The treatment staff must still retain their own generated state and history, and ordinary scenario behavior must remain unchanged.

## Options considered

- Keep one mixed-population bootstrap and accept treatment-dependent guest state/history. This preserves current pre-live staff service but confounds the matched guest baseline with the staffing treatment.
- Remove staff from bootstrap and construct staff state at the live boundary. This would omit existing staff lead-up history and require fabricated or separately designed state.
- Run guest and staff populations through separate bootstrap lanes for the capacity-study scenario, then merge their persisted facts and histories. This preserves both populations' generated histories while preventing treatment staff from changing the guests' pre-live state.

## Decision

For the `capacity_study` scenario, generate the guest bootstrap from guest profiles only and generate staff bootstrap from the complete arm-specific staff roster in a separate lane, using the same seed and resolved scenario inputs. Persist all guest and staff states and histories. The guest starting state and guest history must be identical across matched staffing arms when the guest inputs and seed are identical. Preserve each arm's treatment-specific staff state and history.

The separate lanes do not create pre-live guest-staff interactions or causal links between the populations. Guests do not receive staff service before the live observation boundary through this bootstrap path. Other scenarios retain their existing mixed-population bootstrap behavior. The capacity-study bootstrap procedure must have its own `Run.bootstrap_ruleset` identity; scenario definition identity remains separate. This decision does not change the RNG algorithms or authorize a capacity-study Run.

## Consequences

- The capacity-study bootstrap must merge two population outputs without key collisions or stale causal, payload, or Evidence references. It must preserve the existing history coverage contract and all person-attributed events and Evidence.
- Matching applies to persisted guest profile, state and history facts, not database IDs, event sequence numbers, or staff state.
- Ordinary scenarios and historical Runs keep their existing bootstrap ruleset and recorded history semantics.
- The capacity-study comparison now excludes pre-live guest service from treatment staff. Any study requiring pre-live cross-population service needs a different explicitly reviewed pairing design.
- The implementation is present in `world/scenario.py` and covered by `world/scenarios/tests/test_capacity_study_scenario.py`, including matched baseline/Cook pairs at 60 and 80 guests and bootstrap-ruleset compatibility. This confirms the bootstrap contract only; it is not evidence from an executed capacity study and grants no Run or provider authorization.
- Preserve distinct staff and guest bootstrap histories, remap all persisted event and Evidence references across the merged lanes, and leave ordinary scenario initialization unchanged.
