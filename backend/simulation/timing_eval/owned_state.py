"""Exclusive working-state prototype for timing evaluation only."""


class OwnedWorkingState(dict):
    """A single-owner root whose whole-world clone requests transfer ownership.

    Callers must first make one isolated deep copy, then ensure no snapshot,
    decision context, or concurrent trial retains this root. Nested values are
    still copied normally when copied directly. This type is not used by the
    production worker or persisted snapshots.
    """

    def __init__(self, isolated_state):
        super().__init__(isolated_state)
        self.full_world_copy_elisions = 0

    def __deepcopy__(self, memo):
        memo[id(self)] = self
        self.full_world_copy_elisions += 1
        return self
