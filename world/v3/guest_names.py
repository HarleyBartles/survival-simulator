"""Stable, purpose-scoped first-hotel gender and guest-name draws."""

from collections.abc import Sequence

from faker import Faker

from world.v3.seeded_draws import stable_integer


_NAME_PURPOSE = "guest-full-name"
_GENDER_PURPOSE = "person-gender"


def gender_for(seed: int, person_code: str) -> str:
    """Draw an independent, stable 50/50 female or male gender for one person."""
    return ("female" if stable_integer(
        seed, person_code, _GENDER_PURPOSE, "profile", 2,
    ) == 0 else "male")


def guest_names_for(seed: int, guest_codes: Sequence[str]) -> dict[str, str]:
    """Return deterministic, distinct gender-matched names keyed by guest code.

    Each candidate uses its own Faker instance and a name-only stable draw.
    Sorting makes deterministic collision resolution independent of caller order.
    """
    names: dict[str, str] = {}
    used_names: set[str] = set()
    for guest_code in sorted(set(guest_codes)):
        for occurrence in range(1_000):
            identity = f"candidate-{occurrence}"
            faker = Faker("en_US")
            faker.seed_instance(stable_integer(
                seed, guest_code, _NAME_PURPOSE, identity, 1 << 64,
            ))
            gender = gender_for(seed, guest_code)
            candidate = faker.name_female() if gender == "female" else faker.name_male()
            if candidate.casefold() not in used_names:
                names[guest_code] = candidate
                used_names.add(candidate.casefold())
                break
        else:
            raise RuntimeError("guest name collision retry limit exceeded")
    return names
