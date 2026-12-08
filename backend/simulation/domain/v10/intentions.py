"""Version-ten choices extend the current family and routine options."""

from ..v9.intentions import available_decisions_v9


def available_decisions_v10(state, person_id):
    return available_decisions_v9(state, person_id)
