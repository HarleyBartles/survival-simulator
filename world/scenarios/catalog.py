"""Typed, code-authored presets for supported Run scenario codes."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, StrictStr

from world.scenarios.contracts import ScenarioName


ScenarioAudience = Literal["setup", "tooling"]
ScenarioPurpose = Literal["product", "study", "fixture", "profiler"]


class ScenarioPreset(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: ScenarioName
    version: StrictStr
    label: StrictStr
    purpose: ScenarioPurpose
    audiences: frozenset[ScenarioAudience]
    default: StrictBool = False
    person_count: StrictInt | None = None
    guest_count: StrictInt | None = None
    staff_count: StrictInt | None = None
    staff_room_count_options: tuple[StrictInt, ...] | None = None
    staff_room_time_sharing_supported: StrictBool | None = None
    default_staff_room_time_sharing_enabled: StrictBool | None = None
    staff_room_count_default: StrictStr | None = None
    staff_room_count_override_supported: StrictBool | None = None
    experimental: StrictBool = False
    schedule: StrictStr | None = None

    def configuration(self) -> dict:
        """Return the legacy API projection without catalog-only fields."""
        data = self.model_dump(mode="json", exclude={"version", "purpose", "audiences"})
        for name, value in tuple(data.items()):
            if value is None and name not in self.model_fields_set:
                data.pop(name)
        if "staff_room_count_options" in data:
            data["staff_room_count_options"] = list(data["staff_room_count_options"])
        return data


SCENARIO_CATALOG = (
    ScenarioPreset(
        code=ScenarioName.FIRST_HOTEL, version="22", label="First hotel",
        purpose="product", audiences=frozenset({"setup"}), default=True,
    ),
    ScenarioPreset(
        code=ScenarioName.STORM_HOTEL, version="1", label="Storm hotel", purpose="product",
        audiences=frozenset({"setup", "tooling"}), default=True,
        person_count=None, guest_count=None, staff_count=11,
    ),
    ScenarioPreset(
        code=ScenarioName.MANAGEMENT_COVERAGE_CONTROL, version="1",
        label="Management coverage - control", purpose="study", audiences=frozenset({"tooling"}),
        person_count=112, guest_count=100, staff_count=12,
        staff_room_count_options=(0, 6), staff_room_time_sharing_supported=True,
        default_staff_room_time_sharing_enabled=False,
        schedule="Manager 06:00-18:00; deputy 18:00-06:00",
    ),
    ScenarioPreset(
        code=ScenarioName.MANAGEMENT_COVERAGE_EXPERIMENTAL, version="1",
        label="Management coverage - experimental shifts", purpose="study",
        audiences=frozenset({"tooling"}),
        person_count=112, guest_count=100, staff_count=12,
        staff_room_count_options=(0, 6), staff_room_time_sharing_supported=True,
        default_staff_room_time_sharing_enabled=False, experimental=True,
        schedule="Manager 08:00-20:00; deputy 20:00-08:00",
    ),
    ScenarioPreset(
        code=ScenarioName.RATIO_STAFFED_HOTEL, version="1", label="Ratio-scaled roster",
        purpose="study",
        audiences=frozenset({"tooling"}), staff_room_count_default="ceil(staff_count/3)",
        person_count=None, guest_count=None, staff_count=None,
        staff_room_count_override_supported=True, staff_room_time_sharing_supported=False,
        experimental=True,
    ),
    ScenarioPreset(
        code=ScenarioName.INJECTED_LOCKED_RESTAURANT_ENTRANCE, version="1",
        label="Restaurant entrance secured and reopened", purpose="fixture",
        audiences=frozenset({"tooling"}),
        person_count=None, guest_count=None, staff_count=11, experimental=True,
    ),
    ScenarioPreset(
        code=ScenarioName.INJECTED_LOCKED_RECEPTION_DOOR, version="1",
        label="Reception corridor secured and reopened", purpose="fixture",
        audiences=frozenset({"tooling"}),
        person_count=None, guest_count=None, staff_count=11, experimental=True,
    ),
    ScenarioPreset(
        code=ScenarioName.INJECTED_BREAKFAST_REPORT, version="1",
        label="Injected breakfast report", purpose="fixture", audiences=frozenset(),
    ),
    ScenarioPreset(
        code=ScenarioName.INJECTED_RECEPTION_INQUIRY, version="1",
        label="Injected reception inquiry", purpose="fixture", audiences=frozenset(),
    ),
    ScenarioPreset(
        code=ScenarioName.CAPACITY_STUDY, version="1", label="Capacity study", purpose="profiler",
        audiences=frozenset(),
    ),
)

_PRESETS_BY_CODE = {preset.code.value: preset for preset in SCENARIO_CATALOG}
if len(_PRESETS_BY_CODE) != len(SCENARIO_CATALOG):
    raise RuntimeError("scenario catalog contains duplicate scenario codes")
if set(_PRESETS_BY_CODE) != {scenario.value for scenario in ScenarioName}:
    raise RuntimeError("scenario catalog must define every supported scenario code")

SCENARIO_NAMES = frozenset(_PRESETS_BY_CODE)


def resolve_scenario(code: str) -> ScenarioPreset | None:
    """Resolve a persisted/API scenario code without accepting aliases."""
    if not isinstance(code, str):
        return None
    return _PRESETS_BY_CODE.get(code)


def scenarios_for_audience(audience: ScenarioAudience) -> list[dict]:
    return [preset.configuration() for preset in SCENARIO_CATALOG if audience in preset.audiences]
