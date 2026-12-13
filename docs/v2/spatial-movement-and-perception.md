# Spatial movement and perception design

Status: agreed direction for future v2 work; implementation choices and numeric parameters require a bounded prototype and a just-in-time plan. Proposed sound/barrier, door/key action and action-selection comparisons are tracked as calm-hotel stage 4 sub-studies in [spatial interaction and action selection](spatial-interaction-and-action-selection.md). They remain evaluations and do not select production geometry or an action framework.
Architecture: see [ADR-0024](../decisions/0024-shared-spatial-geometry-for-simulation-and-display.md) for the accepted shared-geometry boundary; the walkable representation and perception parameters remain open.

## Purpose and scope

Make the simulated and displayed hotel agree on where people can move, what they can see and hear, and how much time separates an observation from an encounter. Start with a calm lounge, bar and adjoining corridor. The existing room/connection graph remains the broad routing model; trial local geometry within spaces. Compare a grid, walkable-point graph and suitable navigation mesh rather than adopting a resolution or library in advance. Stairs align on the floor plan and connect corresponding points.

## Spatial truth and movement

- Define shared scenario geometry for floors, spaces, walls, obstacles, doors, stairs and walkable areas. Rendering derives from the same geometry as simulation. Capacity must fit occupants visibly; display scale and zoom do not change simulated distances.
- A person occupies a space and has a position within it. A planned route crosses spaces through actual doorways. A movement segment records start and end positions, start time and expected arrival time, so position at an intermediate simulated time can be derived. Record completed and interrupted segments and actual outcomes; never present a future route as an observed journey.
- Schedule meaningful arrivals, visibility changes and other relevant events rather than persisting every grid step or asking Jev at every step. Preserve logical time, deterministic ordering and accurate interpolation across restart. A blocked route stops the person at their reached position; recalculate feasibility and offer a fresh decision only where meaningful alternatives exist. Define exact same-time barrier and arrival ordering in the JIT plan.
- Physical barriers, access permissions and social conventions are distinct. A locked door is a physical restriction; a staff-only bar area is normally avoided by guests because of convention and ordinary purpose. In danger, a person may consider crossing a convention if a physically feasible route exists. Record what they know and choose, and make later access changes possible without bypassing walls.

## Perception and knowledge

Exposure, attention, observation and response are separate. The engine first determines geometric visibility or audibility. Deterministic, explainable initial attention rules cover obvious cases, such as a person in a clear corridor or a nearby loud call. Record only what the observer could perceive, with time and source; a sound behind a closed door does not reveal a hidden attacker. A meaningful observation can create eligible choices for Jev, while passive notices do not automatically wake a decision. A crowded room or distraction can later modify attention, with evidence and profiling before broadening it.

Walls and closed doors block vision; open doors permit it when geometry allows. Large fixtures can block movement and sight according to declared properties. Sound follows a separate simple attenuation model: doors and walls may muffle rather than erase it. Exact ranges, attention thresholds, light propagation and obstacle heights are prototype parameters, not settled facts. Zombie senses are specified in the companion [hotel outbreak and encounters design](hotel-outbreak-and-encounters.md).

## Prototype and exit

Model the lounge, public and staff sides of the bar, staff entrance, adjoining corridor and a corner. Demonstrate routes around obstacles and through openings, positions at intermediate times, sight gained and lost at a corner, muffled sound, a normally respected staff convention and a physically feasible exceptional crossing. Include a blocked route, restart and playback against recorded segments. Compare candidate spatial representations for behavior, implementation effort, runtime and memory, including a representative 100-person hotel workload and a longitudinal diagnostic. Inspect the visual plan against engine geometry. Document limitations and select or refine the representation from evidence; do not extrapolate prototype performance to an overnight run.

Calm-hotel cutover does not require full spatial coverage. Bring forward only geometry demonstrably necessary for reception or the cutover gate. Refresh the design, invariants, applicable ADRs and plan against the then-current implementation.
