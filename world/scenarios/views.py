from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from world.api.http import _error
from world.capacity_study import capacity_study_configuration
from world.codex import (DEFAULT_MEAL_PREPARATION_SECONDS, DEFAULT_MEAL_SLOT_CAPACITY,
                         DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS)
from world.restaurant_tables import DEFAULT_RESTAURANT_TABLE_CAPACITIES
from world.scenario_catalog import scenarios_for_audience
from world.scenario import MAX_SUPPORTED_PERSON_COUNT
from world.scenario_contract import (DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
                                     DEFAULT_RECEPTION_SERVICE_CAPACITY,
                                     GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS,
                                     MEAL_PREPARATION_DURATION_OPTIONS_SECONDS,
                                     MEAL_SLOT_CAPACITY_VALUES, RECEPTION_SERVICE_CAPACITY_VALUES)


@require_http_methods(["GET"])
def scenario_configuration(request):
    audience = request.GET.get("audience", "setup")
    if audience not in {"setup", "tooling"}:
        return _error(ValueError("audience must be one of the supported scenario configuration audiences"))
    return JsonResponse({
        "population_guidance": (
            "person_count is total people. 112 is the current technical support ceiling for the "
            "opt-in coverage comparison, not a product population maximum."
        ),
        "scenarios": scenarios_for_audience(audience),
        "profiler_scenarios": [capacity_study_configuration(MAX_SUPPORTED_PERSON_COUNT)],
        "meal_slot_capacity_values": MEAL_SLOT_CAPACITY_VALUES,
        "meal_preparation_duration_seconds": MEAL_PREPARATION_DURATION_OPTIONS_SECONDS,
        "default_meal_slot_capacity": DEFAULT_MEAL_SLOT_CAPACITY,
        "default_meal_preparation_seconds": DEFAULT_MEAL_PREPARATION_SECONDS,
        "guest_room_cleaning_duration_seconds": GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS,
        "default_guest_room_cleaning_seconds": DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
        "reception_service_capacity_values": RECEPTION_SERVICE_CAPACITY_VALUES,
        "default_reception_service_capacity": DEFAULT_RECEPTION_SERVICE_CAPACITY,
        "default_staff_room_offer_response_seconds": DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS,
        "default_staff_room_count": 0,
        "default_staff_room_time_sharing_enabled": False,
        "default_restaurant_table_capacities": DEFAULT_RESTAURANT_TABLE_CAPACITIES,
    })
