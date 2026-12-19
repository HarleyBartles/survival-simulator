"""Build ordered profile and bootstrap inputs from scenario-owned seeded state."""

from world.codex import StaffJobName, TraitName
from world.meal_capacity import seeded_cooking_skill
from world.models import Person


def build_scenario_bootstrap_inputs(*, parties, profile_roster, locations, layout_connections,
                                    profile_rng, fake, seed, ratio_scenario,
                                    capacity_study_scenario, public_locations, meal_window_items):
    """Assemble the ordered profiles and environment payloads used by bootstrap.

    ``profile_rng`` and ``fake`` are the caller-owned, already-seeded objects.
    This function consumes their state in the same guest-then-staff order as the
    scenario constructor did before extraction.
    """
    profiles = []
    guest_number = 1
    for party in parties:
        for _ in range(party["size"]):
            gender = profile_rng.choice(["female", "male", "nonbinary"])
            first_name = (fake.first_name_female() if gender == "female" else
                          fake.first_name_male() if gender == "male" else fake.first_name())
            traits = {name: round(profile_rng.uniform(0.1, 0.95), 3)
                      for name in ("composure", "risk_tolerance", "patience", "social_preference")}
            profiles.append({"code": f"guest-{guest_number:03}", "party_code": party["code"],
                             "name": f"{first_name} {party['surname']}", "role": Person.Role.GUEST,
                             "job_code": None, "supervisor_code": None,
                             "age": profile_rng.randint(18, 78), "gender": gender,
                             "room_code": party["room"], "traits": traits,
                             "known_location_codes": sorted(
                                 {location.code for location in locations.values()
                                  if Person.Role.GUEST in location.known_to_roles}
                                 | {party["room"]}),
                             "bootstrap_public_locations": public_locations})
            guest_number += 1

    for member in profile_roster:
        gender = (profile_rng.choice(["female", "male", "nonbinary"])
                  if ratio_scenario or capacity_study_scenario else member.gender)
        name = (fake.name_female() if gender == "female" else
                fake.name_male() if gender == "male" else fake.name())
        traits = {trait: round(profile_rng.uniform(0.1, 0.95), 3)
                  for trait in ("composure", "risk_tolerance", "patience", "social_preference")}
        if member.job_code == StaffJobName.COOK:
            traits[TraitName.COOKING_SKILL.value] = float(seeded_cooking_skill(seed, member.code))
        profiles.append({"code": member.code, "party_code": "", "name": name, "role": Person.Role.STAFF,
                         "job_code": member.job_code.value, "schedule_code": member.schedule_code.value,
                         "supervisor_code": member.supervisor_code,
                         "age": profile_rng.randint(24, 62), "gender": gender,
                         "post_code": member.post_code, "traits": traits,
                         "known_location_codes": sorted(
                             {location.code for location in locations.values()
                              if Person.Role.STAFF in location.known_to_roles}
                             | {member.post_code}),
                         "bootstrap_public_locations": public_locations})

    profile_inputs = [{**profile, "traits": profile["traits"]} for profile in profiles]
    bootstrap_locations = [
        {"code": location.code, "name": location.name, "activities": location.activities,
         "capacities": location.capacities, "access_roles": location.access_roles,
         "known_to_roles": location.known_to_roles,
         "party_code": location.party_code or None, "setting": location.setting,
         "sleeping_capacity": location.sleeping_capacity}
        for location in locations.values()
    ]
    bootstrap_connections = (
        [{"origin": origin, "destination": destination, "travel_seconds": duration}
         for origin, destination, duration in layout_connections]
        + [{"origin": destination, "destination": origin, "travel_seconds": duration}
           for origin, destination, duration in layout_connections]
    )
    return {
        "profiles": profiles,
        "profile_inputs": profile_inputs,
        "bootstrap_locations": bootstrap_locations,
        "bootstrap_connections": bootstrap_connections,
        "meal_windows": tuple((name.value, (item.start_seconds, item.end_seconds))
                              for name, item in meal_window_items),
    }
