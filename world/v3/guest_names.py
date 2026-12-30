"""Stable, purpose-scoped first-hotel gender and guest-name draws."""

from collections.abc import Mapping, Sequence

from faker import Faker

from world.v3.seeded_draws import stable_integer


_NAME_PURPOSE = "guest-full-name"
_STAFF_NAME_PURPOSE = "staff-full-name"
_GENDER_PURPOSE = "person-gender"


def gender_for(seed: int, person_code: str) -> str:
    """Draw an independent, stable 50/50 female or male gender for one person."""
    return ("female" if stable_integer(
        seed, person_code, _GENDER_PURPOSE, "profile", 2,
    ) == 0 else "male")


def guest_names_for(seed: int, guest_codes: Sequence[str]) -> dict[str, str]:
    """Return the existing deterministic guest-name mapping for a Run seed."""
    codes = sorted(set(guest_codes))
    return person_names_for(
        seed, {code: gender_for(seed, code) for code in codes}, purpose=_NAME_PURPOSE,
    )


def staff_names_for(seed: int, staff_genders: Mapping[str, str]) -> dict[str, str]:
    """Return deterministic staff names without consuming guest-name draws."""
    return person_names_for(seed, staff_genders, purpose=_STAFF_NAME_PURPOSE)


def person_names_for(seed: int, genders_by_person_code: Mapping[str, str], *,
                     purpose: str) -> dict[str, str]:
    """Generate distinct full names from explicit code/gender inputs and a named purpose."""
    unsupported = {
        person_code: gender for person_code, gender in genders_by_person_code.items()
        if gender not in {"female", "male"}
    }
    if unsupported:
        raise ValueError("person names require an explicit female or male gender")
    names: dict[str, str] = {}
    used_names: set[str] = set()
    for person_code in sorted(genders_by_person_code):
        for occurrence in range(1_000):
            identity = f"candidate-{occurrence}"
            faker = Faker("en_US")
            faker.seed_instance(stable_integer(
                seed, person_code, purpose, identity, 1 << 64,
            ))
            gender = genders_by_person_code[person_code]
            candidate = faker.name_female() if gender == "female" else faker.name_male()
            if candidate.casefold() not in used_names:
                names[person_code] = candidate
                used_names.add(candidate.casefold())
                break
        else:
            raise RuntimeError("person name collision retry limit exceeded")
    return names
