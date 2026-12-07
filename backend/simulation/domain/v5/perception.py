"""Version-5 person context: version-4 perception plus its Jev-facing scales."""

from ..v4.perception import perceive_v4
from .person_state import normalize_person_context


def perceive_v5(state, person_id):
    return normalize_person_context(perceive_v4(state, person_id), state)
