"""Shared personal-use eligibility for locations reserved as sleeping rooms."""


def personal_room_use_allowed(*, role, party_code, location, personal_room_code=None):
    """Return whether a person may choose personal amenities in this location."""
    if location.get("sleeping_capacity") is None:
        return True
    assigned_party = location.get("party_code")
    if role == "guest":
        return bool(party_code and assigned_party and party_code == assigned_party)
    return role == "staff" and personal_room_code == location.get("id")
