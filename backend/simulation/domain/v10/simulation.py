"""Version-ten simulation wrapper, extended with explicit room access."""

from ..v9.simulation import evolve_moment_v9


def evolve_moment_v10(snapshot, decisions):
    return evolve_moment_v9(snapshot, decisions)
