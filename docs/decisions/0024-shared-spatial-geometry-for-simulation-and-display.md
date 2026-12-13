# ADR-0024: Derive spatial simulation and display from shared geometry

- Status: Accepted
- Date: 2026-12-10
- Supersedes: None
- Amends: None

## Context

V2 currently routes people through a graph of hotel locations and exposes planned routes, while the React map renders the hotel. Future movement, perception and encounters need to agree with visible walls, openings, obstacles and positions. Separate simulation and display maps could show people moving through barriers or reveal visibility that the world rules deny.

The detailed representation is not yet selected. A grid, walkable-point graph and navigation mesh have different costs for movement, perception, editing, runtime and memory; choosing one without a bounded comparison would be premature.

## Options considered

- Keep independent simulation and display geometry. This is easy to prototype, but creates two sources of truth and allows visible routes or sight lines to disagree with the engine.
- Select a grid, navigation mesh or point graph now. This creates a unified model, but commits before the hotel workload and authoring costs have been measured.
- Define one scenario geometry as the source for spatial simulation and rendering, then compare candidate walkable representations behind that shared geometry. This preserves agreement while leaving data structures and libraries open to evidence.

## Decision

Scenario-authored geometry is the shared source of truth for simulation and display. It defines floors, spaces, walls, openings, doors, stairs, obstacles and walkable areas. Rendering derives its map and occupancy placement from this geometry; movement and perception use it to determine feasible routes and what can be seen or heard.

Keep the current location graph as the broad routing layer until a prototype demonstrates the value of replacing or extending it. Compare a grid, walkable-point graph and navigation mesh in a bounded lounge/bar/corridor/corner scenario. Do not select a spatial library, coordinate resolution, perception threshold or full-hotel geometry in this ADR. Display scale and zoom do not change simulated distance. Physical barriers, access permissions and social conventions remain separate rules.

The calm-hotel roadmap now includes the bounded spatial prototype and ordinary movement and interaction work. Use evidence and actual dependencies to decide its scope and sequence; the earlier cutover sequencing is superseded by the roadmap revision, while the shared-geometry decision remains in force.

## Consequences

- A wall, door or obstacle cannot be authored differently for rendering and simulation.
- Positions at intermediate times derive from recorded movement segments and shared coordinates; a future route is not treated as observed movement.
- The prototype must compare behavior, authoring effort, runtime and memory before selecting a representation or widening scope.
- Perception, sound attenuation and attention need explicit rules and person-specific observations; geometric exposure alone does not require a Jev decision.
- This decision constrains geometry ownership, not a particular database schema, rendering library, navigation package or implementation schedule.
