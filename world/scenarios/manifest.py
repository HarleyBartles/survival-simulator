"""Strict persisted identity evidence for resolved scenario presets."""

from pydantic import BaseModel, ConfigDict, StrictInt, StrictStr, field_validator

from world.scenarios.catalog import SCENARIO_NAMES, ScenarioPreset
from world.scenarios.contracts import ScenarioName


class ScenarioManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: StrictInt
    scenario_code: StrictStr
    definition_version: StrictStr

    @field_validator("schema_version")
    @classmethod
    def supported_schema_version(cls, value):
        if value != 1:
            raise ValueError("scenario manifest schema_version must be 1")
        return value

    @field_validator("scenario_code")
    @classmethod
    def supported_scenario_code(cls, value):
        if value not in SCENARIO_NAMES:
            raise ValueError("scenario manifest must use a supported scenario code")
        return value

    @field_validator("definition_version")
    @classmethod
    def non_empty_definition_version(cls, value):
        if not value or not value.strip():
            raise ValueError("scenario manifest definition_version must be non-empty")
        return value


def scenario_manifest_for_preset(preset: ScenarioPreset) -> dict:
    manifest = ScenarioManifest(
        schema_version=1,
        scenario_code=preset.code.value,
        definition_version=preset.version,
    )
    return manifest.model_dump(mode="json")


def scenario_manifest_payload(run) -> dict | None:
    if run.scenario_manifest is None:
        return None
    manifest = ScenarioManifest.model_validate(run.scenario_manifest)
    if manifest.scenario_code != run.scenario:
        raise ValueError("scenario_manifest scenario_code must match Run.scenario")
    return manifest.model_dump(mode="json")


def run_supports_first_hotel_hydration(run) -> bool:
    """Enable v3 hydration only from the Run's persisted recipe identity."""
    manifest = scenario_manifest_payload(run)
    if manifest is None or run.execution_version != "v3":
        return False
    return (manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
            and manifest["definition_version"] in {"2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"})


def run_supports_first_hotel_personal_thirst_profile(run) -> bool:
    """Enable seeded thirst profiles only for the current first-hotel definition."""
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and ((manifest["definition_version"] == "14"
              and run.bootstrap_ruleset == "v3.declared_hotel.v12")
             or run_supports_first_hotel_guest_meal_opportunities(run))
    )


def run_supports_first_hotel_meal_hydration(run) -> bool:
    """Enable a meal drink only for the current first-hotel definition."""
    return run_supports_first_hotel_personal_thirst_profile(run)


def run_supports_first_hotel_checkin(run) -> bool:
    """Enable scheduled arrivals for first-hotel definitions 3 onward."""
    manifest = scenario_manifest_payload(run)
    if manifest is None or run.execution_version != "v3":
        return False
    return (manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
            and manifest["definition_version"] in {"3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"})


def run_supports_first_hotel_meal_windows(run) -> bool:
    """Enable daily standard-meal service for first-hotel definitions 5 onward."""
    manifest = scenario_manifest_payload(run)
    if manifest is None or run.execution_version != "v3":
        return False
    return (manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
            and manifest["definition_version"] in {"5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"})


def run_supports_first_hotel_guest_meal_opportunities(run) -> bool:
    """Enable informed guest meal opportunities for definitions 15 onward."""
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and ((manifest["definition_version"] == "15"
              and run.bootstrap_ruleset == "v3.declared_hotel.v13")
             or (manifest["definition_version"] == "16"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v14")
             or (manifest["definition_version"] == "17"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v15")
             or (manifest["definition_version"] == "18"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v16")
             or (manifest["definition_version"] == "19"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v17")
             or (manifest["definition_version"] == "20"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v18")
             or (manifest["definition_version"] == "21"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v19")
             or (manifest["definition_version"] == "22"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v20")
             or (manifest["definition_version"] == "23"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v21"))
    )


def run_supports_first_hotel_public_guest_meal_origins(run) -> bool:
    """Enable accessible public meal origins from definition 16 onward."""
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and ((manifest["definition_version"] == "16"
              and run.bootstrap_ruleset == "v3.declared_hotel.v14")
             or (manifest["definition_version"] == "17"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v15")
             or (manifest["definition_version"] == "18"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v16")
             or (manifest["definition_version"] == "19"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v17")
             or (manifest["definition_version"] == "20"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v18")
             or (manifest["definition_version"] == "21"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v19")
             or (manifest["definition_version"] == "22"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v20")
             or (manifest["definition_version"] == "23"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v21"))
    )


def run_supports_first_hotel_staff_meal_opportunities(run) -> bool:
    """Enable informed, pre-hunger staff meals from definition 17 onward."""
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and ((manifest["definition_version"] == "17"
              and run.bootstrap_ruleset == "v3.declared_hotel.v15")
             or (manifest["definition_version"] == "18"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v16")
             or (manifest["definition_version"] == "19"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v17")
             or (manifest["definition_version"] == "20"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v18")
             or (manifest["definition_version"] == "21"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v19")
             or (manifest["definition_version"] == "22"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v20")
             or (manifest["definition_version"] == "23"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v21"))
    )


def run_supports_first_hotel_staff_names(run) -> bool:
    """Enable generated staff display names from definition 19 onward."""
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and ((manifest["definition_version"] == "19"
              and run.bootstrap_ruleset == "v3.declared_hotel.v17")
             or (manifest["definition_version"] == "20"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v18")
             or (manifest["definition_version"] == "21"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v19")
             or (manifest["definition_version"] == "22"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v20")
             or (manifest["definition_version"] == "23"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v21"))
    )


def run_supports_first_hotel_staff_recreation(run) -> bool:
    """Enable staff boredom and role-aware reading from definition 20 onward."""
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and ((manifest["definition_version"] == "20"
              and run.bootstrap_ruleset == "v3.declared_hotel.v18")
             or (manifest["definition_version"] == "21"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v19")
             or (manifest["definition_version"] == "22"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v20")
             or (manifest["definition_version"] == "23"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v21"))
    )


def run_supports_first_hotel_wait_expiry_choice(run) -> bool:
    """Enable owner choice at occupied-table wait expiry for definition 21."""
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and ((manifest["definition_version"] == "21"
              and run.bootstrap_ruleset == "v3.declared_hotel.v19")
             or (manifest["definition_version"] == "22"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v20")
             or (manifest["definition_version"] == "23"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v21"))
    )


def run_supports_first_hotel_restaurant_lifecycle(run) -> bool:
    """Enable seated patience and prepared-meal continuation in definition 23."""
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and manifest["definition_version"] == "23"
        and run.bootstrap_ruleset == "v3.declared_hotel.v21"
    )


def run_supports_first_hotel_time_of_day_guest_fatigue(run) -> bool:
    """Enable seeded initial guest fatigue only for definition 21."""
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and ((manifest["definition_version"] == "21"
              and run.bootstrap_ruleset == "v3.declared_hotel.v19")
             or (manifest["definition_version"] == "22"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v20")
             or (manifest["definition_version"] == "23"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v21"))
    )


def run_supports_first_hotel_arrival_awareness(run) -> bool:
    """Enable seeded scheduled-arrival attention from definition 9 onward."""
    if run_supports_first_hotel_guest_meal_opportunities(run):
        return True
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and ((manifest["definition_version"] == "9"
              and run.bootstrap_ruleset == "v3.declared_hotel.v7")
             or (manifest["definition_version"] == "10"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v8")
             or (manifest["definition_version"] == "11"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v9")
             or (manifest["definition_version"] == "12"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v10")
             or (manifest["definition_version"] == "13"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v11")
             or (manifest["definition_version"] == "14"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v12"))
    )


def run_supports_first_hotel_direct_reception_communication(run) -> bool:
    """Enable pre-check-in reception communication from definition 10 onward."""
    if run_supports_first_hotel_guest_meal_opportunities(run):
        return True
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and ((manifest["definition_version"] == "10"
              and run.bootstrap_ruleset == "v3.declared_hotel.v8")
             or (manifest["definition_version"] == "11"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v9")
             or (manifest["definition_version"] == "12"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v10")
             or (manifest["definition_version"] == "13"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v11")
             or (manifest["definition_version"] == "14"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v12"))
    )


def run_supports_first_hotel_guest_tv_recreation(run) -> bool:
    """Enable provisional voluntary in-room TV recreation from definition 11."""
    if run_supports_first_hotel_guest_meal_opportunities(run):
        return True
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and ((manifest["definition_version"] == "11"
              and run.bootstrap_ruleset == "v3.declared_hotel.v9")
             or (manifest["definition_version"] == "12"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v10")
             or (manifest["definition_version"] == "13"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v11")
             or (manifest["definition_version"] == "14"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v12"))
    )


def run_supports_first_hotel_guest_recreation_growth(run) -> bool:
    """Enable provisional awake-time guest recreation growth from definition 12 onward."""
    if run_supports_first_hotel_guest_meal_opportunities(run):
        return True
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and ((manifest["definition_version"] == "12"
              and run.bootstrap_ruleset == "v3.declared_hotel.v10")
             or (manifest["definition_version"] == "13"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v11")
             or (manifest["definition_version"] == "14"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v12"))
    )


def run_supports_first_hotel_guest_reading(run) -> bool:
    """Enable voluntary guest reading from first-hotel definition 13 onward."""
    if run_supports_first_hotel_guest_meal_opportunities(run):
        return True
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and ((manifest["definition_version"] == "13"
              and run.bootstrap_ruleset == "v3.declared_hotel.v11")
             or (manifest["definition_version"] == "14"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v12"))
    )


def run_supports_off_duty_cook_volunteer(run) -> bool:
    """Enable voluntary off-duty cook work only for Runs pinned to the new ruleset."""
    manifest = scenario_manifest_payload(run)
    if manifest is None or run.execution_version != "v3":
        return False
    return (manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
            and run.bootstrap_ruleset in {"v3.declared_hotel.v2", "v3.declared_hotel.v3",
                                          "v3.declared_hotel.v4", "v3.declared_hotel.v5",
                                          "v3.declared_hotel.v6", "v3.declared_hotel.v7",
                                          "v3.declared_hotel.v8", "v3.declared_hotel.v9",
                                          "v3.declared_hotel.v10", "v3.declared_hotel.v11",
                                          "v3.declared_hotel.v12", "v3.declared_hotel.v13",
                                          "v3.declared_hotel.v14", "v3.declared_hotel.v15",
                                          "v3.declared_hotel.v16", "v3.declared_hotel.v17",
                                          "v3.declared_hotel.v18", "v3.declared_hotel.v19",
                                          "v3.declared_hotel.v20", "v3.declared_hotel.v21"})


def run_supports_v3_housekeeping_key_entry(run) -> bool:
    """Enable unanswered-knock key entry for first-hotel definitions 7 through 12."""
    if run_supports_first_hotel_guest_meal_opportunities(run):
        return True
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and ((manifest["definition_version"] == "7"
              and run.bootstrap_ruleset == "v3.declared_hotel.v5")
             or (manifest["definition_version"] == "8"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v6")
             or (manifest["definition_version"] == "9"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v7")
             or (manifest["definition_version"] == "10"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v8")
             or (manifest["definition_version"] == "11"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v9")
             or (manifest["definition_version"] == "12"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v10")
             or (manifest["definition_version"] == "13"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v11")
             or (manifest["definition_version"] == "14"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v12"))
    )


def run_supports_off_duty_reception_volunteer(run) -> bool:
    if run_supports_first_hotel_guest_meal_opportunities(run):
        return True
    manifest = scenario_manifest_payload(run)
    if manifest is None or run.execution_version != "v3":
        return False
    if manifest["scenario_code"] != ScenarioName.FIRST_HOTEL.value:
        return False
    return ((manifest["definition_version"] == "6"
             and run.bootstrap_ruleset == "v3.declared_hotel.v4")
            or (manifest["definition_version"] == "7"
                and run.bootstrap_ruleset == "v3.declared_hotel.v5")
            or (manifest["definition_version"] == "8"
                and run.bootstrap_ruleset == "v3.declared_hotel.v6")
            or (manifest["definition_version"] == "9"
                and run.bootstrap_ruleset == "v3.declared_hotel.v7")
            or (manifest["definition_version"] == "10"
                and run.bootstrap_ruleset == "v3.declared_hotel.v8")
            or (manifest["definition_version"] == "11"
                and run.bootstrap_ruleset == "v3.declared_hotel.v9")
            or (manifest["definition_version"] == "12"
                and run.bootstrap_ruleset == "v3.declared_hotel.v10")
            or (manifest["definition_version"] == "13"
                and run.bootstrap_ruleset == "v3.declared_hotel.v11")
            or (manifest["definition_version"] == "14"
                and run.bootstrap_ruleset == "v3.declared_hotel.v12"))


def run_supports_manager_directed_work(run) -> bool:
    """Enable engine-driven management work offers for supported first-hotel Runs."""
    if run_supports_first_hotel_guest_meal_opportunities(run):
        return True
    manifest = scenario_manifest_payload(run)
    return bool(
        manifest is not None and run.execution_version == "v3"
        and manifest["scenario_code"] == ScenarioName.FIRST_HOTEL.value
        and ((manifest["definition_version"] == "8"
              and run.bootstrap_ruleset == "v3.declared_hotel.v6")
             or (manifest["definition_version"] == "9"
                and run.bootstrap_ruleset == "v3.declared_hotel.v7")
            or (manifest["definition_version"] == "10"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v8")
             or (manifest["definition_version"] == "11"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v9")
             or (manifest["definition_version"] == "12"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v10")
             or (manifest["definition_version"] == "13"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v11")
             or (manifest["definition_version"] == "14"
                 and run.bootstrap_ruleset == "v3.declared_hotel.v12"))
    )
