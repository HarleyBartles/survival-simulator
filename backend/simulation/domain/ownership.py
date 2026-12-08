"""Explicit ownership operations for one run's mutable working state."""

from copy import deepcopy


class OwnedSimulationState(dict):
    """A mutable root with one active owner, detached from its frozen source."""

    def __init__(self, isolated_state):
        super().__init__(isolated_state)
        self.transition_clone_elisions = 0

    @classmethod
    def from_snapshot(cls, snapshot):
        """Create an isolated working root from caller-owned or persisted state."""
        return cls(deepcopy(snapshot))


def transition_state(state):
    """Copy ordinary state; reuse only a root explicitly owned by this run."""
    if isinstance(state, OwnedSimulationState):
        state.transition_clone_elisions += 1
        return state
    return deepcopy(state)
