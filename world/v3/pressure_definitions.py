"""Project scenario pressure defaults with a person's persisted profile."""

from world.codex import PRESSURE_DEFINITIONS, PressureName
from world.models import Person
from world.v3.thirst import tolerance_for


def pressure_definitions_for_person(person: Person):
    definitions = dict(PRESSURE_DEFINITIONS)
    if (person.hunger_tolerance is not None
            and person.hunger_growth_per_hour is not None):
        definitions[PressureName.HUNGER] = definitions[PressureName.HUNGER].model_copy(
            update={
                "offers_at": float(person.hunger_tolerance),
                "growth_per_hour": float(person.hunger_growth_per_hour),
            },
        )
    if (person.fatigue_tolerance is not None
            and person.fatigue_growth_per_hour is not None):
        definitions[PressureName.FATIGUE] = definitions[PressureName.FATIGUE].model_copy(
            update={"offers_at": float(person.fatigue_tolerance),
                    "growth_per_hour": float(person.fatigue_growth_per_hour)},
        )
    if person.thirst_growth_per_hour is not None:
        definitions[PressureName.THIRST] = definitions[PressureName.THIRST].model_copy(
            update={"offers_at": float(tolerance_for(person)),
                    "growth_per_hour": float(person.thirst_growth_per_hour)},
        )
    return definitions
