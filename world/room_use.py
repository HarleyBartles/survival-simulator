"""Shared personal-use eligibility for locations reserved as sleeping rooms."""


def personal_room_use_allowed(*, role, party_code, location):
    """Return whether a person may choose personal amenities in this location."""
    if location.get("sleeping_capacity") is None:
        return True
    assigned_party = location.get("party_code")
    return (role == "guest" and bool(party_code) and bool(assigned_party)
            and party_code == assigned_party)
