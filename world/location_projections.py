"""Read-only location snapshots shared by services and API output."""

from world.models import Person


def _location_state(location):
    return {"id": location.code, "name": location.name, "floor": location.floor,
            "x": float(location.x), "y": float(location.y),
            "activities": location.activities, "capacities": location.capacities,
            "occupant_capacity": location.occupant_capacity,
            "access_roles": location.access_roles or [Person.Role.GUEST, Person.Role.STAFF],
            "known_to_roles": location.known_to_roles,
            "party_code": location.party_code or None, "setting": location.setting,
            "designated_staff_bedroom": location.designated_staff_bedroom,
            "sleeping_capacity": location.sleeping_capacity}
